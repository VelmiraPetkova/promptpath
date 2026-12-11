# promptpath: ignore-file (this file names providers on purpose)
"""Local Thalamus in a kind cluster: up, try, serve, down.

Every kubectl/helm call is pinned to the kind context, so the user's other
clusters are never touched.
"""
from __future__ import annotations

import json
import platform
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from importlib import resources

from .ui import c, fail, ok, step

CLUSTER = "promptpath"
CONTEXT = f"kind-{CLUSTER}"
NS = "thalamus"
THALAMUS_CHART = "oci://ghcr.io/cobaltcore-dev/charts/thalamus"
THALAMUS_VERSION = "v0.2.0"
MODEL_NAME = "smollm2-135m"
MODEL_ID = "HuggingFaceTB/SmolLM2-135M-Instruct"
DEFAULT_ENGINE_IMAGE = "docker.io/vllm/vllm-openai-cpu:v0.27.0"
POLL = 10


class StepFailed(RuntimeError):
    pass


def run(cmd: list[str], *, input: str | None = None, check: bool = True, quiet: bool = False) -> subprocess.CompletedProcess:
    if not quiet:
        print(c("dim", "    $ " + " ".join(cmd)), flush=True)
    res = subprocess.run(cmd, input=input, text=True, capture_output=True)
    if check and res.returncode != 0:
        raise StepFailed((res.stderr or res.stdout).strip())
    return res


def kubectl(*args: str, **kw) -> subprocess.CompletedProcess:
    return run(["kubectl", "--context", CONTEXT, *args], **kw)


def manifest(name: str) -> str:
    return resources.files("promptpath").joinpath("manifests", name).read_text(encoding="utf-8")


# ---------------------------------------------------------------- checks

def check_prereqs() -> None:
    step("Checking prerequisites")
    missing = [t for t in ("docker", "kind", "kubectl", "helm") if not shutil.which(t)]
    if missing:
        raise StepFailed(f"missing tools: {', '.join(missing)}. On macOS: brew install {' '.join(missing)}")
    ok("docker, kind, kubectl, helm found")
    res = run(["docker", "info", "--format", "{{.MemTotal}}"], check=False, quiet=True)
    if res.returncode != 0:
        raise StepFailed("Docker is not running. Start Docker Desktop (or OrbStack/Colima) and retry.")
    try:
        gib = int(res.stdout.strip()) / 2**30
        if gib < 8:
            print(c("yellow", f"  ! Docker has {gib:.1f} GiB RAM; the model needs about 6 GiB. Give Docker 8+ GiB if it fails."))
        else:
            ok(f"Docker has {gib:.1f} GiB RAM")
    except ValueError:
        pass
    if platform.machine().lower() in {"arm64", "aarch64"}:
        print(c("dim", "  i Apple Silicon / ARM detected. If the engine image fails to pull, rerun with\n"
                       f"    promptpath up --engine-image {DEFAULT_ENGINE_IMAGE}-arm64"))


# ---------------------------------------------------------------- up

def _cluster_exists() -> bool:
    res = run(["kind", "get", "clusters"], check=False, quiet=True)
    return CLUSTER in res.stdout.split()


def _model_ready() -> tuple[bool, str]:
    res = kubectl("-n", NS, "get", "model", MODEL_NAME, "-o", "json", check=False, quiet=True)
    if res.returncode != 0:
        return False, "pending"
    status = json.loads(res.stdout).get("status", {})
    ready = any(cnd.get("type") == "Ready" and cnd.get("status") == "True" for cnd in status.get("conditions", []))
    return ready, status.get("phase", "pending")


def _pull_problem() -> str | None:
    res = kubectl("-n", NS, "get", "pods", "-o", "json", check=False, quiet=True)
    if res.returncode != 0:
        return None
    for pod in json.loads(res.stdout).get("items", []):
        for cs in pod.get("status", {}).get("containerStatuses", []) or []:
            reason = (cs.get("state", {}).get("waiting") or {}).get("reason", "")
            if reason in {"ErrImagePull", "ImagePullBackOff", "InvalidImageName"}:
                return f"{pod['metadata']['name']}: {reason} for {cs.get('image')}"
    return None


def up(engine_image: str | None, timeout_min: int) -> int:
    try:
        check_prereqs()

        step(f"Creating kind cluster '{CLUSTER}'")
        if _cluster_exists():
            ok("already exists, reusing it")
        else:
            run(["kind", "create", "cluster", "--name", CLUSTER, "--wait", "120s"])
            ok("cluster created")

        step(f"Installing Thalamus {THALAMUS_VERSION} (operator + agentgateway)")
        run(["helm", "--kube-context", CONTEXT, "upgrade", "--install", "thalamus", THALAMUS_CHART,
             "--version", THALAMUS_VERSION, "--namespace", NS, "--create-namespace",
             "--wait", "--timeout", "10m"])
        ok("Thalamus installed")

        step("Creating the inference gateway")
        kubectl("apply", "-f", "-", input=manifest("gateway.yaml"))
        kubectl("-n", NS, "wait", "gateway/inference-gateway", "--for=condition=Programmed=True", "--timeout=180s")
        ok("gateway programmed")

        step(f"Deploying the model {MODEL_ID} (CPU, no GPU needed)")
        model = manifest("model-smollm2-cpu.yaml")
        if engine_image:
            model = model.replace(DEFAULT_ENGINE_IMAGE, engine_image)
        kubectl("apply", "-f", "-", input=model)

        print(c("dim", "    Downloading images and weights; the first run takes several minutes."), flush=True)
        deadline = time.time() + timeout_min * 60
        last = ""
        while time.time() < deadline:
            ready, phase = _model_ready()
            if ready:
                ok("model is Ready")
                break
            if phase != last:
                print(c("dim", f"    model phase: {phase}"), flush=True)
                last = phase
            problem = _pull_problem()
            if problem:
                raise StepFailed(f"image pull failed ({problem}).\n"
                                 f"    On Apple Silicon try: promptpath up --engine-image {DEFAULT_ENGINE_IMAGE}-arm64")
            time.sleep(POLL)
        else:
            raise StepFailed(f"model not Ready after {timeout_min} min. "
                             f"Inspect: kubectl --context {CONTEXT} -n {NS} get pods")
    except StepFailed as exc:
        fail(str(exc))
        return 1

    print()
    print(c("bold", "  A model is now running on this machine."))
    print(f"  Ask it something:      {c('bold', 'promptpath try')}")
    print(f"  Point your app at it:  {c('bold', 'promptpath serve')}\n")
    return 0


# ---------------------------------------------------------------- try / serve

def _free_port(preferred: int) -> int:
    for port in (preferred, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise StepFailed("no free local port")


def _port_forward(port: int) -> subprocess.Popen:
    if not shutil.which("kubectl"):
        raise StepFailed("kubectl not found. Install it and run 'promptpath up' first.")
    proc = subprocess.Popen(
        ["kubectl", "--context", CONTEXT, "-n", NS, "port-forward", "svc/inference-gateway", f"{port}:80"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    for _ in range(50):
        if proc.poll() is not None:
            raise StepFailed(f"port-forward exited: {proc.stderr.read().strip()}. Did you run 'promptpath up'?")
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return proc
        time.sleep(0.2)
    proc.terminate()
    raise StepFailed("port-forward did not open in time")


def _chat(base_url: str, prompt: str) -> str:
    body = json.dumps({"model": MODEL_ID, "max_tokens": 120,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(f"{base_url}/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.load(resp)
    return data["choices"][0]["message"]["content"].strip()


def try_prompt(prompt: str, url: str | None, port: int) -> int:
    proc = None
    try:
        if url:
            base = url.rstrip("/")
        else:
            port = _free_port(port)
            proc = _port_forward(port)
            base = f"http://127.0.0.1:{port}/v1"
        step("Sending a prompt to the local model")
        print(c("dim", f"    POST {base}/chat/completions"))
        print(f"\n  {c('cyan', 'you   >')} {prompt}")
        t0 = time.time()
        answer = _chat(base, prompt)
        print(f"  {c('green', 'model >')} {answer}\n")
        where = base if url else f"{MODEL_ID} in kind cluster '{CLUSTER}' on this machine"
        print(c("dim", f"  {time.time() - t0:.1f}s · served by {where}"))
        if not url or "localhost" in base or "127.0.0.1" in base:
            print(c("dim", "  The prompt never left your perimeter.\n"))
        return 0
    except (StepFailed, urllib.error.URLError, KeyError, TimeoutError) as exc:
        fail(f"request failed: {exc}")
        return 1
    finally:
        if proc:
            proc.terminate()


def serve(port: int) -> int:
    try:
        port = _free_port(port)
        proc = _port_forward(port)
    except StepFailed as exc:
        fail(str(exc))
        return 1
    base = f"http://localhost:{port}/v1"
    print(c("bold", f"\n  Local OpenAI-compatible endpoint: {base}\n"))
    print("  In another terminal, point your app at it:\n")
    print(c("cyan", f"    export OPENAI_BASE_URL={base}"))
    print(c("cyan", "    export OPENAI_API_KEY=local"))
    print(c("cyan", f"    export OPENAI_MODEL={MODEL_ID}"))
    print("\n  Then run your app, and scan again:  " + c("bold", "promptpath scan ."))
    print(c("dim", "\n  Press Ctrl-C to stop.\n"), flush=True)
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
    return 0


def run_app(command: list[str], port: int, rescan: bool) -> int:
    """Port-forward, run the user's command against the local model, then scan again."""
    import os

    if not command:
        fail("give a command after --, e.g.  promptpath run -- uv run --no-project --with openai support_bot.py")
        return 2
    try:
        port = _free_port(port)
        proc = _port_forward(port)
    except StepFailed as exc:
        fail(str(exc))
        return 1
    local = {"OPENAI_BASE_URL": f"http://localhost:{port}/v1", "OPENAI_API_KEY": "local",
             "OPENAI_MODEL": MODEL_ID}
    step("Running your app against the local model")
    for k, v in local.items():
        print(c("dim", f"    {k}={v}"))
    print(c("dim", "    $ " + " ".join(command)) + "\n", flush=True)
    try:
        code = subprocess.call(command, env={**os.environ, **local})
    except FileNotFoundError:
        fail(f"command not found: {command[0]}")
        code = 127
    finally:
        proc.terminate()
    if rescan:
        from pathlib import Path

        from .scan import report, scan
        os.environ.update(local)
        print()
        step("Scanning again, with your app pointed at the local model")
        report(scan(Path(".")), Path(".").resolve())
    return code


def down() -> int:
    step(f"Deleting kind cluster '{CLUSTER}'")
    res = run(["kind", "delete", "cluster", "--name", CLUSTER], check=False)
    if res.returncode == 0:
        ok("deleted")
        return 0
    fail(res.stderr.strip())
    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(up(None, 20))
