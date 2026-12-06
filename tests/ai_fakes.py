"""Fakes for the AI tests: the demo control room and scheduler of
``syncscreen.ai.evaluate``, a scripted provider and a small local HTTP
server. No network beyond 127.0.0.1, no model, no paid call."""
from __future__ import annotations

import copy
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from syncscreen.ai.evaluate import JPEG, DemoRoom, DemoScheduler
from syncscreen.ai.evaluate import StationsUnavailable as Unavailable
from syncscreen.ai.providers import Provider, Reply

__all__ = ["JPEG", "FakeHttp", "FakeRoom", "FakeScheduler", "ScriptedProvider", "Unavailable"]

FakeRoom = DemoRoom  # this PC (2 screens) and PC-SIM (1 screen)
FakeScheduler = DemoScheduler


class ScriptedProvider(Provider):
    """Gives the replies it was given, and keeps what it was sent."""

    name = "scripted"
    model = "fake-model"
    local = True

    def __init__(self, replies: list[Reply], vision: bool = True) -> None:
        self.replies = list(replies)
        self.vision = vision
        self.sent: list[dict[str, Any]] = []

    def chat(self, system: str, history: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Reply:
        self.sent.append({"system": system, "history": copy.deepcopy(history), "tools": tools})
        return self.replies.pop(0)


class FakeHttp:
    """A tiny JSON server on 127.0.0.1. ``routes[(method, path)]`` is a function
    ``(body) -> (status, payload)`` or a list of them used in turn."""

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], Any] = {}
        self.requests: list[dict[str, Any]] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _serve(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw) if raw else None
                fake.requests.append({"method": self.command, "path": self.path, "body": body,
                                      "headers": dict(self.headers)})
                route = fake.routes.get((self.command, self.path))
                if isinstance(route, list):
                    route = route.pop(0) if route else None
                status, payload = route(body) if route else (404, {"error": "not found"})
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = _serve
            do_POST = _serve

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02},
                                       daemon=True)
        self.thread.start()

    def bodies(self, path: str) -> list[Any]:
        return [r["body"] for r in self.requests if r["path"] == path]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
