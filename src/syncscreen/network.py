"""Talking to other stations: HTTP calls, clock offset, files and discovery.

All stations must share the same key file. Requests between stations are
signed with it (see ``auth``); the key itself never travels on the network.
"""
from __future__ import annotations

import contextlib
import hmac
import json
import secrets
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from syncscreen import auth, clock

DISCOVERY_PORT = 50505
DISCOVERY_QUESTION = b"SYNCSCREEN_DISCOVERY_V1?"

# No proxy: stations talk directly on the local network.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def load_or_create_key(path: Path) -> str:
    """Read the shared key, or create a random one."""
    path = Path(path)
    if path.is_file():
        key = path.read_text(encoding="utf-8").strip()
        if key:
            return key
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(24)
    path.write_text(key + "\n", encoding="utf-8")
    return key


class PeerError(Exception):
    """A remote station could not be reached or refused the request.

    ``status`` is the HTTP status (None when unreachable) and ``data`` the
    JSON body of the refusal, so callers can act on details it carries."""

    def __init__(self, message: str, status: int | None = None, data: dict[str, Any] | None = None):
        super().__init__(message)
        self.status = status
        self.data = data or {}


class PeerClient:
    """HTTP client for the other stations, authenticated with the shared key."""

    def __init__(self, key: str):
        self.key = key

    def _request(self, address: str, path: str, data: Any = None,
                 headers: dict[str, str] | None = None) -> urllib.request.Request:
        body = None
        all_headers = dict(headers or {})
        if data is not None:
            body = json.dumps(data).encode("utf-8")
            all_headers["Content-Type"] = "application/json"
        method = "POST" if body is not None else "GET"
        all_headers.update(auth.sign(self.key, method, path, body or b""))
        return urllib.request.Request(f"http://{address}{path}", data=body, headers=all_headers, method=method)

    def verify_peer(self, address: str) -> None:
        """Make sure the remote station knows the key before trusting it."""
        challenge = secrets.token_hex(16)
        answer = self.call(address, f"/api/proof?challenge={challenge}", timeout=4)
        if not isinstance(answer, dict) or not hmac.compare_digest(str(answer.get("proof", "")),
                                                                   auth.proof(self.key, challenge)):
            raise PeerError("this station could not prove it has the shared key")

    @staticmethod
    def _http_error(exc: urllib.error.HTTPError) -> PeerError:
        if exc.code == 401:
            return PeerError("key refused: the key file must be identical on every station", 401)
        try:
            data = json.loads(exc.read())
            data = data if isinstance(data, dict) else {}
        except (ValueError, AttributeError, OSError):
            data = {}
        return PeerError(str(data.get("error") or f"HTTP error {exc.code}"), exc.code, data)

    def call(self, address: str, path: str, data: Any = None, timeout: float = 8.0) -> Any:
        """GET (no data) or JSON POST. Returns parsed JSON or raw bytes."""
        try:
            with _OPENER.open(self._request(address, path, data), timeout=timeout) as response:
                content = response.read()
                if response.headers.get_content_type() == "application/json":
                    return json.loads(content)
                return content
        except urllib.error.HTTPError as exc:
            raise self._http_error(exc) from None
        except (urllib.error.URLError, OSError) as exc:
            raise PeerError(f"unreachable ({getattr(exc, 'reason', exc)})") from None

    def open_stream(self, address: str, path: str, timeout: float = 6.0):
        """Open a streaming response (live preview). The caller closes it."""
        try:
            return _OPENER.open(self._request(address, path), timeout=timeout)
        except urllib.error.HTTPError as exc:
            raise self._http_error(exc) from None
        except (urllib.error.URLError, OSError) as exc:
            raise PeerError(f"unreachable ({getattr(exc, 'reason', exc)})") from None

    def measure_offset(self, address: str, samples: int = 12) -> tuple[float, float, float]:
        """Offset of the remote clock relative to ours, in seconds.

        Returns (offset, round_trip, measured_at). The sample with the shortest
        round trip is kept: it is the most accurate (Cristian's method)."""
        best: tuple[float, float, float] | None = None
        for _ in range(samples):
            t1 = clock.now()
            remote = self.call(address, "/api/clock", timeout=3)
            t2 = clock.now()
            middle = (t1 + t2) / 2
            sample = (float(remote["t"]) - middle, t2 - t1, middle)
            if best is None or sample[1] < best[1]:
                best = sample
        if best is None:
            raise PeerError("no clock measurement")
        return best

    def download(self, address: str, path: str, destination: Path,
                 progress: Callable[[int, int], None] | None = None, attempts: int = 8) -> int:
        """Download a file, resuming where it stopped after a network cut."""
        destination = Path(destination)
        partial = destination.with_name(destination.name + ".part")
        if partial.exists():
            partial.unlink()
        last_error: PeerError | None = None
        for attempt in range(attempts):
            done = partial.stat().st_size if partial.exists() else 0
            headers = {"Range": f"bytes={done}-"} if done else {}
            total = 0
            try:
                with _OPENER.open(self._request(address, path, headers=headers), timeout=30) as response:
                    if done and response.status != 206:
                        done = 0
                    total = done + int(response.headers.get("Content-Length") or 0)
                    with open(partial, "ab" if done else "wb") as out:
                        while True:
                            block = response.read(1 << 20)
                            if not block:
                                break
                            out.write(block)
                            done += len(block)
                            if progress:
                                progress(done, total)
                if total and done != total:
                    raise OSError(f"received {done} of {total} bytes")
                partial.replace(destination)
                return done
            except urllib.error.HTTPError as exc:
                last_error = self._http_error(exc)
                if exc.code in (401, 403, 404):
                    break
            except (urllib.error.URLError, OSError) as exc:
                last_error = PeerError(f"download interrupted ({getattr(exc, 'reason', exc)})")
            time.sleep(min(2 + attempt * 2, 10))
        raise last_error or PeerError("download failed")


def local_ip() -> str:
    """The address of this PC on the local network (best effort)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def answer_discovery(card: Callable[[], dict[str, Any]], port: int = DISCOVERY_PORT) -> None:
    """Answer stations that look for SyncScreen on the network."""

    def loop() -> None:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("", port))
        except OSError:
            return
        while True:
            try:
                data, sender = sock.recvfrom(1024)
                if data == DISCOVERY_QUESTION:
                    sock.sendto(json.dumps(card()).encode("utf-8"), sender)
            except OSError:
                time.sleep(0.5)

    threading.Thread(target=loop, name="discovery", daemon=True).start()


def discover(own_port: int, timeout: float = 1.5, port: int = DISCOVERY_PORT) -> list[dict[str, str]]:
    """Stations running SyncScreen on the local network."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind(("", 0))
    sock.settimeout(0.3)
    me = local_ip()
    targets = {"255.255.255.255"}
    if me.count(".") == 3:
        targets.add(me.rsplit(".", 1)[0] + ".255")
    for target in targets:
        with contextlib.suppress(OSError):
            sock.sendto(DISCOVERY_QUESTION, (target, port))
    found: dict[str, dict[str, str]] = {}
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            data, (host, _) = sock.recvfrom(4096)
            card = json.loads(data)
        except (TimeoutError, ValueError):
            continue
        except OSError:
            break
        station_port = int(card.get("port", 5000))
        if host in (me, "127.0.0.1") and station_port == own_port:
            continue
        address = f"{host}:{station_port}"
        found[address] = {"address": address, "name": str(card.get("name", host)),
                          "key_hint": str(card.get("key_hint") or "")}
    sock.close()
    return list(found.values())
