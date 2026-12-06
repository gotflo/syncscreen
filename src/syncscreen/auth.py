"""Request signing between stations.

The shared key never travels on the network. Each request carries a
timestamp, a random nonce and an HMAC-SHA256 signature of the method, path,
query and body. A station accepts a request only if the signature matches,
the timestamp is recent and the nonce has not been seen before, which blocks
replays. Responses are not signed: on an untrusted network, run the stations
inside a VPN such as WireGuard or Tailscale.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time

HEADER_TIME = "X-SyncScreen-Time"
HEADER_NONCE = "X-SyncScreen-Nonce"
HEADER_SIGNATURE = "X-SyncScreen-Signature"
MAX_SKEW = 300.0  # seconds of wall-clock difference tolerated between stations


def _message(timestamp: str, nonce: str, method: str, path: str, body: bytes) -> bytes:
    digest = hashlib.sha256(body or b"").hexdigest()
    return "\n".join((timestamp, nonce, method.upper(), path, digest)).encode("utf-8")


def sign(key: str, method: str, path: str, body: bytes = b"", now: float | None = None) -> dict[str, str]:
    """Headers that authenticate one request."""
    timestamp = f"{(now if now is not None else time.time()):.3f}"
    nonce = secrets.token_hex(16)
    signature = hmac.new(key.encode("utf-8"), _message(timestamp, nonce, method, path, body), hashlib.sha256)
    return {HEADER_TIME: timestamp, HEADER_NONCE: nonce, HEADER_SIGNATURE: signature.hexdigest()}


def key_hint(key: str) -> str:
    """Short fingerprint of the key, sent in network search answers so a PC
    with another key is spotted before it is added. It cannot be turned back
    into the key."""
    return hmac.new(key.encode("utf-8"), b"syncscreen key hint", hashlib.sha256).hexdigest()[:12]


def proof(key: str, challenge: str) -> str:
    """Answer to a challenge, proving knowledge of the key without revealing it."""
    return hmac.new(key.encode("utf-8"), f"proof\n{challenge}".encode(), hashlib.sha256).hexdigest()


class Verifier:
    """Checks signed requests and remembers recent nonces."""

    def __init__(self, key: str, max_skew: float = MAX_SKEW):
        self._key = key.encode("utf-8")
        self.max_skew = max_skew
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def verify(self, method: str, path: str, body: bytes, headers, now: float | None = None) -> str | None:
        """None if the request is authentic, otherwise the reason it is refused."""
        timestamp = headers.get(HEADER_TIME, "")
        nonce = headers.get(HEADER_NONCE, "")
        signature = headers.get(HEADER_SIGNATURE, "")
        if not (timestamp and nonce and signature) or len(nonce) > 64:
            return "missing signature"
        expected = hmac.new(self._key, _message(timestamp, nonce, method, path, body), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            return "key refused: the key file must be identical on every station"
        try:
            sent = float(timestamp)
        except ValueError:
            return "invalid timestamp"
        current = now if now is not None else time.time()
        if abs(current - sent) > self.max_skew:
            return (f"clock difference too large ({current - sent:+.0f} s): "
                    "set both computers to the right time")
        with self._lock:
            for old, expiry in list(self._seen.items()):
                if expiry < current:
                    del self._seen[old]
            if nonce in self._seen:
                return "replayed request"
            self._seen[nonce] = current + 2 * self.max_skew
        return None
