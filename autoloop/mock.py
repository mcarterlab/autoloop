"""A stdlib, OpenAI-compatible stub endpoint — the mock model for tests and examples.

A clone must be runnable with **no model and no network**, so the loop can be
driven against a scripted endpoint instead of a real model server:

    python -m autoloop.watcher --root examples/succeed --mock examples/succeed/mock.py

`load_reply(path)` returns either a fixed string (a `.md`/`.txt` file) or the
`reply` callable from a `.py` file. The callable is handed the request body, so an
example can answer DIFFERENTLY once the failure verdict has been fed back — which
is how `examples/feedback` shows the verdict riding forward.

Nothing here reaches beyond loopback.
"""
from __future__ import annotations

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

USAGE = {"prompt_tokens": 10, "completion_tokens": 20}


def load_reply(path: str):
    """A fixed string from a text file, or the `reply`/`REPLY` from a Python file."""
    p = Path(path)
    if p.suffix != ".py":
        return p.read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("autoloop_example_mock", p)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load mock reply module: {p}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.reply if hasattr(module, "reply") else getattr(module, "REPLY", "")


class _Server(ThreadingHTTPServer):
    """A ThreadingHTTPServer that remembers how many calls it answered."""

    calls = 0
    allow_reuse_address = True


class MockModel:
    """A running stub endpoint. `base_url` is the OpenAI-compatible base."""

    def __init__(self, server: _Server):
        self._server = server
        self.port = server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}/v1"

    @property
    def calls(self) -> int:
        return self._server.calls

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def serve(reply) -> MockModel:
    """Start a stub on a free loopback port and return it. The caller stops it."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except Exception:  # a malformed body must not kill the stub
                body = {}
            server = self.server  # type: ignore[assignment]
            server.calls += 1
            text = reply(body) if callable(reply) else str(reply)
            payload = json.dumps({
                "choices": [{"message": {"role": "assistant", "content": text}}],
                "usage": USAGE,
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, fmt, *args):  # keep the loop's own output readable
            pass

    server = _Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return MockModel(server)
