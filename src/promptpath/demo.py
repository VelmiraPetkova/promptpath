# promptpath: ignore-file (this file names providers on purpose)
"""`promptpath demo`: a local web page that shows where one prompt goes,
first to a US provider, then to Thalamus on your own machine."""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources

from . import cluster
from .ui import c, fail, ok

SAMPLE = """From: Sophie Laurent <sophie.laurent@example.eu>
Phone: +33 6 12 34 56 78
To: support@tulipshop.example (Amsterdam)

Hello,

I was charged twice for order NL-20481 (EUR 249.00) on my card ending in 4417.
Please refund one payment to my IBAN FR76 3000 6000 0112 3456 7890 189.

Because of a medical condition I need the replacement wheelchair cushion
delivered to 14 Rue des Lilas, 69003 Lyon before 20 December.

Thank you,
Sophie Laurent"""

EXAMPLE_QUESTION = "What does the customer want, and by when?"
SYSTEM = ("You are a support assistant. Answer the question about the customer email "
          "in one or two short sentences. Do not write a reply to the customer.")

OPENAI_URL = "https://api.openai.com/v1"
OPENAI_MODEL = "gpt-4o-mini"

PII_PATTERNS = [
    ("email address", r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    ("phone number", r"\+\d{2}(?:[ ]?\d){8,12}"),
    ("IBAN", r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b"),
    ("card digits", r"card ending in \d{4}"),
    ("home address", r"\d{1,4} (?:Rue|Rua|Calle|Via|Straße|Strasse|Street|Laan|Weg)[^,\n]*, \d{4,5} [A-Z][a-z]+"),
    ("health information", r"medical condition|wheelchair[\w ]*|diagnos\w+|prescription"),
]


GENERIC_MAILBOX = re.compile(r"(?:support|info|hello|contact|sales|noreply|no-reply|help)@", re.I)


def find_pii(text: str) -> list[dict]:
    """Spans of personal data. Names are taken from the 'From:' line and found everywhere."""
    spans: list[dict] = []
    m = re.search(r"^From:\s*([A-Z][\w'-]+(?: [A-Z][\w'-]+)+)", text, re.M)
    if m:
        for n in re.finditer(re.escape(m.group(1)), text):
            spans.append({"start": n.start(), "end": n.end(), "kind": "name"})
    for kind, rx in PII_PATTERNS:
        for n in re.finditer(rx, text):
            if kind == "email address" and GENERIC_MAILBOX.match(n.group(0)):
                continue
            spans.append({"start": n.start(), "end": n.end(), "kind": kind})
    spans.sort(key=lambda s: (s["start"], -s["end"]))
    merged: list[dict] = []
    for s in spans:  # drop spans nested in an earlier one
        if merged and s["start"] < merged[-1]["end"]:
            continue
        merged.append(s)
    return merged


def payload(text: str, question: str, model: str) -> dict:
    return {"model": model, "max_tokens": 120, "temperature": 0,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": f"Customer email:\n{text}\n\nQuestion: {question}"}]}


def post_chat(base: str, body: dict, api_key: str, timeout: int = 180) -> str:
    req = urllib.request.Request(f"{base}/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)["choices"][0]["message"]["content"].strip()


def thalamus_status() -> dict:
    """What Thalamus is running in the kind cluster, read live with kubectl."""
    info: dict = {"model": cluster.MODEL_NAME, "modelId": cluster.MODEL_ID, "phase": "unknown",
                  "pods": [], "gateway": "inference-gateway", "chart": cluster.THALAMUS_VERSION}
    res = cluster.kubectl("-n", cluster.NS, "get", "model", cluster.MODEL_NAME, "-o", "json",
                          check=False, quiet=True)
    if res.returncode == 0:
        info["phase"] = json.loads(res.stdout).get("status", {}).get("phase", "unknown")
    res = cluster.kubectl("-n", cluster.NS, "get", "pods", "-o", "json", check=False, quiet=True)
    if res.returncode == 0:
        for pod in json.loads(res.stdout).get("items", []):
            info["pods"].append({"name": pod["metadata"]["name"],
                                 "phase": pod.get("status", {}).get("phase", "")})
    return info


class Demo:
    def __init__(self, port: int):
        self.pf_port = port
        self.pf = None
        self.lock = threading.Lock()

    def local_base(self) -> str:
        with self.lock:
            if self.pf is None or self.pf.poll() is not None:
                self.pf_port = cluster._free_port(self.pf_port)
                self.pf = cluster._port_forward(self.pf_port)
        return f"http://localhost:{self.pf_port}/v1"

    def stop(self):
        if self.pf:
            self.pf.terminate()

    # ---- API
    def without(self, text: str, question: str, really_send: bool) -> dict:
        key = os.environ.get("OPENAI_API_KEY", "")
        has_key = bool(key) and key != "local"
        out = {"destination": "api.openai.com", "url": f"{OPENAI_URL}/chat/completions",
               "provider": "OpenAI", "hq": "United States",
               "law": "US law, including the CLOUD Act",
               "payload": payload(text, question, OPENAI_MODEL), "pii": find_pii(text),
               "hasKey": has_key, "sent": False, "answer": None}
        if really_send and has_key:
            t0 = time.time()
            try:
                out["answer"] = post_chat(OPENAI_URL, out["payload"], key, timeout=60)
                out["sent"] = True
                out["seconds"] = round(time.time() - t0, 1)
            except (urllib.error.URLError, KeyError, TimeoutError) as exc:
                out["error"] = str(exc)
        return out

    def with_thalamus(self, text: str, question: str) -> dict:
        out = {"destination": "localhost", "provider": "Thalamus (open source, NeoNephos ecosystem)",
               "hq": "your machine", "law": "yours",
               "payload": payload(text, question, cluster.MODEL_ID), "pii": find_pii(text)}
        try:
            base = self.local_base()
        except cluster.StepFailed as exc:
            out["error"] = f"{exc} Run 'promptpath up' first."
            return out
        out["url"] = f"{base}/chat/completions"
        out["thalamus"] = thalamus_status()
        t0 = time.time()
        try:
            out["answer"] = post_chat(base, out["payload"], "local")
            out["seconds"] = round(time.time() - t0, 1)
        except (urllib.error.URLError, KeyError, TimeoutError) as exc:
            out["error"] = f"the local model did not answer: {exc}"
        return out


def make_handler(demo: Demo):
    page = resources.files("promptpath").joinpath("demo.html").read_text(encoding="utf-8")
    page = page.replace("__SAMPLE__", json.dumps(SAMPLE)).replace("__QUESTION__", json.dumps(EXAMPLE_QUESTION))

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send(200, page.encode(), "text/html; charset=utf-8")
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length) or b"{}")
            text, question = data.get("text", SAMPLE), data.get("question") or EXAMPLE_QUESTION
            if self.path == "/api/pii":
                result = {"pii": find_pii(text)}
            elif self.path == "/api/without":
                result = demo.without(text, question, bool(data.get("send")))
            elif self.path == "/api/with":
                result = demo.with_thalamus(text, question)
            else:
                self._send(404, b"{}", "application/json")
                return
            self._send(200, json.dumps(result).encode(), "application/json")

        def log_message(self, *args):
            pass

    return Handler


def run_demo(port: int, model_port: int, open_browser: bool) -> int:
    demo = Demo(model_port)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(demo))
    except OSError as exc:
        fail(f"cannot open port {port}: {exc}. Try --port 8766")
        return 1
    url = f"http://localhost:{port}"
    ok(f"demo running at {c('bold', url)}  (Ctrl-C to stop)")
    if open_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        demo.stop()
    return 0
