# promptpath: ignore-file (this file names providers on purpose)
"""Static scan: which AI providers does this code send prompts to?"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from . import providers as P
from .ui import c, table

SKIP_DIRS = {".git", "node_modules", "vendor", ".venv", "venv", "env", "__pycache__", "dist",
             "build", ".tox", ".mypy_cache", ".pytest_cache", "site-packages", ".next", "target"}
TEXT_EXT = {".py", ".ipynb", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".java", ".kt",
            ".rb", ".rs", ".cs", ".php", ".yaml", ".yml", ".json", ".toml", ".ini", ".cfg",
            ".conf", ".tf", ".sh", ".env", ".properties"}
MAX_BYTES = 1_000_000
IGNORE_MARKER = "promptpath: ignore-file"  # put this in a file to skip it

ENV_LINE = re.compile(r"""^\s*(?:export\s+)?["']?([A-Z][A-Z0-9_]*)["']?\s*[:=]\s*["']?([^"'\s#]*)""")
COMMENT = re.compile(r"^\s*(?:#|//|/?\*|--|;)")
BASE_URL_KEYS = re.compile(r"(?:BASE_URL|ENDPOINT|API_BASE|API_URL|HOST)$")


@dataclass
class Finding:
    file: str
    line: int
    provider: str
    kind: str      # endpoint | sdk | config
    detail: str
    zone: str
    hq: str
    status: str = ""


def _is_env_file(path: Path) -> bool:
    return path.name == ".env" or path.name.startswith(".env.") or path.suffix == ".env"


def _excluded(p: Path, root: Path, exclude: tuple[str, ...]) -> bool:
    rel = p.relative_to(root) if root in p.parents else p
    return any(rel.match(pat) or any(part == pat for part in rel.parts) for pat in exclude)


def iter_files(root: Path, exclude: tuple[str, ...] = ()):
    if root.is_file():
        yield root
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS
                       and not _excluded(Path(dirpath) / d, root, exclude)]
        for name in filenames:
            p = Path(dirpath) / name
            if _excluded(p, root, exclude):
                continue
            if p.suffix.lower() in TEXT_EXT or _is_env_file(p) or name == "Dockerfile":
                try:
                    if p.stat().st_size <= MAX_BYTES:
                        yield p
                except OSError:
                    continue


def scan_file(path: Path, root: Path) -> list[Finding]:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    if IGNORE_MARKER in text[:2000]:
        return []
    rel = str(path.relative_to(root)) if path != root and root in path.parents else path.name
    findings: list[Finding] = []
    seen: set[tuple[int, str, str]] = set()
    env_file = _is_env_file(path)

    def add(lineno: int, prov: P.Provider, kind: str, detail: str):
        key = (lineno, prov.id, kind)
        if key in seen:
            return
        seen.add(key)
        findings.append(Finding(rel, lineno, prov.id, kind, detail, prov.zone, prov.hq))

    for lineno, line in enumerate(text.splitlines(), 1):
        if COMMENT.match(line):
            continue
        for prov, endpoint_rx, sdk_rx in P.compiled():
            for rx in endpoint_rx:
                m = rx.search(line)
                if m:
                    add(lineno, prov, "endpoint", m.group(0))
            for rx in sdk_rx:
                m = rx.search(line)
                if m:
                    add(lineno, prov, "sdk", m.group(0).strip())
        m = ENV_LINE.match(line)
        if m and (env_file or path.suffix in {".yaml", ".yml", ".toml", ".ini", ".cfg", ".properties"}):
            key = m.group(1)
            for prov in P.PROVIDERS:
                if key in prov.env_keys:
                    add(lineno, prov, "config", f"{key} is set (value not shown)")

    # An SDK in a file that also sets a local base URL is redirected in code.
    if any(f.kind == "sdk" for f in findings) and any(f.provider == "local" for f in findings):
        for f in findings:
            if f.kind == "sdk" and f.zone != P.LOCAL:
                f.status = "redirected: local base_url in this file"
    return findings


def _env_redirects(root: Path, exclude: tuple[str, ...] = ()) -> dict[str, str]:
    """Which providers are redirected to a local URL via environment or .env files."""
    redirects: dict[str, str] = {}
    sources = [("environment", dict(os.environ))]
    for p in iter_files(root, exclude):
        if _is_env_file(p):
            values = {}
            for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                m = ENV_LINE.match(line)
                if m:
                    values[m.group(1)] = m.group(2)
            sources.append((p.name, values))
    for source, values in sources:
        for key, value in values.items():
            if BASE_URL_KEYS.search(key) and P.is_local_url(value):
                prefix = key.split("_")[0].lower()
                pid = {"openai": "openai", "azure": "azure-openai", "anthropic": "anthropic",
                       "mistral": "mistral", "groq": "groq"}.get(prefix)
                if pid:
                    redirects[pid] = f"redirected: {key} -> {value}"
    return redirects


def scan(root: Path, exclude: tuple[str, ...] = ()) -> list[Finding]:
    root = root.resolve()
    findings: list[Finding] = []
    for path in iter_files(root, exclude):
        findings.extend(scan_file(path, root))
    redirects = _env_redirects(root, exclude)
    for f in findings:
        if f.kind in {"sdk", "config"} and f.provider in redirects and not f.status:
            f.status = redirects[f.provider]
    return findings


def effective_zone(f: Finding) -> str:
    return P.LOCAL if f.status.startswith("redirected") else f.zone


VERDICT = {
    P.US: ("US company: the CLOUD Act can reach it", "red"),
    P.EU: ("EU company", "yellow"),
    P.OTHER: ("non-EU company", "red"),
    P.LOCAL: ("stays in your perimeter", "green"),
}


def report(findings: list[Finding], root: Path, as_json: bool = False) -> int:
    if as_json:
        print(json.dumps([asdict(f) | {"effective_zone": effective_zone(f)} for f in findings], indent=2))
        return 0

    print(c("bold", f"\nWhere do the prompts in {root} go?\n"))
    if not findings:
        print("  No AI provider endpoints, SDKs or API keys found.")
        print(c("dim", "  (This scan only sees code and config. Browser and IDE assistants are not covered.)\n"))
        return 0

    rows = []
    for f in sorted(findings, key=lambda f: (f.file, f.line)):
        prov = P.by_id(f.provider)
        zone = effective_zone(f)
        verdict, color = VERDICT[zone]
        if zone == P.LOCAL and f.zone != P.LOCAL:
            verdict = f.status
        what = {"endpoint": f.detail, "sdk": f"SDK: {f.detail}", "config": f.detail}[f.kind]
        rows.append([f"{f.file}:{f.line}", prov.name, prov.hq, what, (verdict, color)])
    table(["Where", "Provider", "Operator HQ", "Evidence", "Verdict"], rows)

    groups: dict[tuple[str, str], set[str]] = {}
    for f in findings:
        if f.provider == "local" and any(g.file == f.file and g.kind == "sdk" for g in findings):
            continue  # the base_url line of an SDK call, shown with that SDK
        groups.setdefault((f.provider, effective_zone(f)), set()).add(f.file)
    print(c("bold", "\n  Providers your prompts reach\n"))
    outside = 0
    for (pid, zone), files in sorted(groups.items(), key=lambda kv: (kv[0][1] == P.LOCAL, kv[0][0])):
        prov = P.by_id(pid)
        n = f"{len(files)} file{'s' if len(files) != 1 else ''}"
        if zone == P.LOCAL:
            label = prov.name if pid == "local" else f"{prov.name} -> local endpoint"
            print(f"  {c('green', 'OK ')} {label:<38} {'your perimeter':<16} {n}")
        else:
            outside += zone != P.EU
            mark = c("yellow", "EU ") if zone == P.EU else c("red", "!! ")
            print(f"  {mark} {prov.name:<38} {prov.hq:<16} {n}")
    print(c("dim", "\n  Operator HQ decides which governments can demand the data, wherever the servers are."
                   "\n  This is an indicator for engineers, not legal advice."))
    moved = any(zone == P.LOCAL and pid != "local" for pid, zone in groups)
    if outside and moved:
        print(f"\n  {c('green', 'One provider moved home with a single environment variable.')}"
              f" The rest is your homework.\n")
    elif outside:
        print(f"\n  Next: {c('bold', 'promptpath up')} runs a model locally with Thalamus, "
              f"then {c('bold', 'promptpath run -- <your app>')}.\n")
    return 0
