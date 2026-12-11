"""promptpath: find out where your prompts go, then keep them home.

    promptpath scan [PATH]   which AI providers does this code talk to, and under whose law?
    promptpath up            run a local model with Thalamus in a kind cluster (no GPU)
    promptpath demo          ask a question in the browser: without vs with Thalamus
    promptpath try [PROMPT]  ask the local model something
    promptpath run -- CMD    run your app against the local model, then scan again
    promptpath serve         expose it on localhost (for apps you start yourself)
    promptpath down          delete the kind cluster
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="promptpath", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"promptpath {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="scan code and config for AI providers")
    p_scan.add_argument("path", nargs="?", default=".")
    p_scan.add_argument("--json", action="store_true", help="machine-readable output")
    p_scan.add_argument("--exclude", action="append", default=[], metavar="PATTERN",
                        help="skip a directory name or glob, e.g. --exclude tests (repeatable)")

    p_up = sub.add_parser("up", help="start a local model with Thalamus in kind")
    p_up.add_argument("--engine-image", help="override the vLLM CPU image (e.g. an arm64 tag)")
    p_up.add_argument("--timeout", type=int, default=25, help="minutes to wait for the model (default 25)")

    p_try = sub.add_parser("try", help="send a prompt to the local model")
    p_try.add_argument("prompt", nargs="*", help="the prompt (default: a short question)")
    p_try.add_argument("--url", help="use this OpenAI-compatible base URL instead of port-forwarding")
    p_try.add_argument("--port", type=int, default=8080)

    p_serve = sub.add_parser("serve", help="port-forward the local endpoint and print the env vars")
    p_serve.add_argument("--port", type=int, default=8080)

    p_demo = sub.add_parser("demo", help="open the interactive demo in your browser")
    p_demo.add_argument("--port", type=int, default=8765, help="port for the demo page")
    p_demo.add_argument("--no-browser", action="store_true")

    p_run = sub.add_parser("run", help="run your app against the local model, then scan again")
    p_run.add_argument("--port", type=int, default=8080)
    p_run.add_argument("--no-scan", action="store_true", help="don't scan again afterwards")
    p_run.add_argument("command", nargs=argparse.REMAINDER, help="-- your command")

    sub.add_parser("down", help="delete the kind cluster")

    args = parser.parse_args(argv)

    if args.cmd == "scan":
        from .scan import report, scan
        root = Path(args.path)
        if not root.exists():
            print(f"promptpath: {root} does not exist", file=sys.stderr)
            return 2
        return report(scan(root, tuple(args.exclude)), root.resolve(), as_json=args.json)

    from . import cluster
    if args.cmd == "up":
        return cluster.up(args.engine_image, args.timeout)
    if args.cmd == "try":
        prompt = " ".join(args.prompt) or "In one sentence: what is digital sovereignty?"
        return cluster.try_prompt(prompt, args.url, args.port)
    if args.cmd == "serve":
        return cluster.serve(args.port)
    if args.cmd == "demo":
        from .demo import run_demo
        return run_demo(args.port, 8080, not args.no_browser)
    if args.cmd == "run":
        cmd = args.command[1:] if args.command[:1] == ["--"] else args.command
        return cluster.run_app(cmd, args.port, not args.no_scan)
    if args.cmd == "down":
        return cluster.down()
    return 2


if __name__ == "__main__":
    sys.exit(main())
