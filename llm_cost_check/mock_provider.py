"""A local stand-in for the OpenAI, Anthropic and Gemini APIs.

Each case is served under its own prefix, /case/<id>/, and answers with that
case's usage block in the provider's real response format. The official SDKs
are pointed at it, so the code path is the same as a live call, with no API
key and no cost.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .cases import CASES, Case

_BY_ID = {c.id: c for c in CASES}


def _openai(case: Case) -> dict:
    return {
        "id": f"chatcmpl-{case.id}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": case.model,
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}
        ],
        "usage": case.usage,
    }


def _anthropic(case: Case) -> dict:
    return {
        "id": f"msg_{case.id}",
        "type": "message",
        "role": "assistant",
        "model": case.model,
        "content": [{"type": "text", "text": "ok"}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": case.usage,
    }


def _gemini(case: Case) -> dict:
    return {
        "candidates": [
            {"content": {"role": "model", "parts": [{"text": "ok"}]}, "finishReason": "STOP", "index": 0}
        ],
        "usageMetadata": case.usage,
        "modelVersion": case.model,
    }


_BODIES = {"openai": _openai, "anthropic": _anthropic, "gemini": _gemini}


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 (http.server naming)
        length = int(self.headers.get("content-length") or 0)
        self.rfile.read(length)
        parts = self.path.split("/")  # ["", "case", "<id>", ...]
        case = _BY_ID.get(parts[2]) if len(parts) > 2 and parts[1] == "case" else None
        if case is None:
            self.send_error(404, f"no case for {self.path}")
            return
        body = json.dumps(_BODIES[case.provider](case)).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:  # keep the run output clean
        pass


def start(port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    """Start the server in a background thread. Returns it and its base URL."""
    server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"
