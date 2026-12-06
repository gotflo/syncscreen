"""Optional host station.

Every station runs the same SyncScreen. Without a host, any station can
drive a recording from its own page. Once a station is designated host, the
other stations hand their control page over to it: same buttons, same live
state, but one control room is in charge of the stations, the recordings,
the schedule and the final video. A station managed by a host only accepts
recording orders from that host.

The designation is kept on disk and survives restarts. A station whose host
is unreachable can release it on its own, so nobody is ever locked out.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.parse
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from syncscreen.capture import LocalStation
from syncscreen.control import ACTIVE_STATES, StationsUnavailable, split_source
from syncscreen.network import PeerClient, PeerError, local_ip

log = logging.getLogger(__name__)

SELF = "self"


class HostLink:
    """Which station is the host: none, this one (``"self"``) or another one ("ip:port")."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.address: str | None = None
        self.name: str | None = None
        self.since: float | None = None
        # A host released here while it was unreachable: it may not take this
        # station back on its own when it returns, only by a new designation.
        self.released: dict[str, Any] | None = None
        self._lock = threading.Lock()
        self._load()

    def _load(self) -> None:
        if not self.path:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        if isinstance(data.get("address"), str):
            self.address, self.name, self.since = data["address"], data.get("name"), data.get("since")
        if isinstance(data.get("released"), dict):
            self.released = data["released"]

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"address": self.address, "name": self.name, "since": self.since,
                                       "released": self.released}), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            log.warning("Could not save the host designation", exc_info=True)

    @property
    def is_host(self) -> bool:
        return self.address == SELF

    @property
    def remote(self) -> str | None:
        """Address of the host when it is another station."""
        return self.address if self.address not in (None, SELF) else None

    def set(self, address: str, name: str | None) -> None:
        with self._lock:
            self.address, self.name, self.since = address, name, time.time()
            self.released = None
            self._save()

    def clear(self, unreachable: bool = False) -> None:
        """No host any more. ``unreachable``: the host could not be told, so
        it is remembered and refused if it comes back on its own."""
        with self._lock:
            if unreachable and self.remote:
                self.released = {"address": self.remote, "name": self.name, "at": time.time()}
            self.address = self.name = self.since = None
            self._save()

    def released_by(self, ip: str | None, port: int | None) -> bool:
        """Does a request come from a host released here while it was unreachable?"""
        if not self.released or ip is None or port is None:
            return False
        host, host_port = str(self.released["address"]).rsplit(":", 1)
        return ip == host and int(host_port) == int(port)

    def describe(self) -> dict[str, Any] | None:
        if self.address is None:
            return None
        return {"self": self.is_host, "address": self.remote, "name": self.name, "since": self.since}

    def matches(self, ip: str | None, port: int | None) -> bool:
        """Does a request come from the host?"""
        remote = self.remote
        if not remote or ip is None or port is None:
            return False
        host, host_port = remote.rsplit(":", 1)
        return int(host_port) == int(port) and ip == host


class RemoteRoom:
    """The host's control room, seen from a managed station.

    It has the same methods as ``ControlRoom`` that the web page, the
    assistant and the scheduler use. The live state comes from the host's
    event stream, so a switch made anywhere shows everywhere at once."""

    def __init__(self, link: HostLink, peers: PeerClient, station: LocalStation):
        self.link = link
        self.peers = peers
        self.station = station
        self._latest: dict[str, Any] | None = None
        self._error: str | None = "connecting to the host"
        self._changed = threading.Condition()
        self._version = 0
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None

    # --- live state from the host ------------------------------------------------

    def start_listening(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stopped.clear()
            self._thread = threading.Thread(target=self._listen, name="host-events", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._stopped.set()

    def notify(self) -> None:
        with self._changed:
            self._version += 1
            self._changed.notify_all()

    def wait_change(self, seen: int, timeout: float) -> int:
        with self._changed:
            if self._version == seen:
                self._changed.wait(timeout)
            return self._version

    def _listen(self) -> None:
        while not self._stopped.is_set():
            address = self.link.remote
            if not address:
                self._latest, self._error = None, "no host"
                self._stopped.wait(1)
                continue
            try:
                response = self.peers.open_stream(address, "/api/events", timeout=15)
                try:
                    self._error = None
                    self._read_events(response, address)
                finally:
                    response.close()
                self._error = "the host closed the connection"
            except (PeerError, OSError, ValueError) as exc:
                self._error = str(exc)
            self.notify()
            self._stopped.wait(2)

    def _read_events(self, response: Any, address: str) -> None:
        event, data = None, []
        for raw in response:
            if self._stopped.is_set() or self.link.remote != address:
                return
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif not line:
                if event == "state" and data:
                    self._latest = json.loads("\n".join(data))
                    self.notify()
                event, data = None, []

    def _here(self, card: dict[str, Any]) -> bool:
        address = card.get("address")
        if not address:
            return False
        host, port = address.rsplit(":", 1)
        return int(port) == self.station.port and host in (local_ip(), "127.0.0.1", "localhost")

    def decorate(self, state: Any) -> Any:
        """The host's state, with this station marked as "here"."""
        if not isinstance(state, dict) or "stations" not in state:
            return state
        state = dict(state)
        state["stations"] = [dict(c, here=self._here(c)) for c in state.get("stations", [])]
        state["host"] = {"self": False, "address": self.link.remote, "name": self.link.name,
                         "reachable": self._error is None, "error": self._error}
        state["viewer"] = {"name": self.station.name, "ip": local_ip(), "port": self.station.port}
        state["controlled_by"] = self.station.controlled_by
        return state

    def state(self) -> dict[str, Any]:
        if self._latest is None:
            return self.decorate({"this_station": {"name": self.station.name, "ip": local_ip(),
                                                   "port": self.station.port},
                                  "stations": [], "sources": [], "shown": None, "session": None,
                                  "notice": None, "director": None})
        return self.decorate(self._latest)

    def session_active(self) -> bool:
        session = (self._latest or {}).get("session")
        return bool(session and session.get("state") in ACTIVE_STATES)

    @property
    def session(self) -> dict[str, Any] | None:
        return (self._latest or {}).get("session")

    def shown_source(self) -> str | None:
        return (self._latest or {}).get("shown")

    @property
    def shown(self) -> str | None:
        return self.shown_source()

    # --- actions, carried out by the host ------------------------------------------

    def _address(self) -> str:
        address = self.link.remote
        if not address:
            raise RuntimeError("No host is designated")
        return address

    def call(self, path: str, data: Any = None, timeout: float = 60.0) -> Any:
        """Any control request, made on the host."""
        try:
            result = self.peers.call(self._address(), path, data, timeout=timeout)
        except PeerError as exc:
            if exc.status == 409 and "unavailable" in exc.data:
                raise StationsUnavailable(str(exc), list(exc.data["unavailable"])) from None
            if exc.status is None:
                raise RuntimeError(f"The host {self.link.name or self.link.remote} is unreachable: {exc}") from None
            raise RuntimeError(str(exc)) from None
        return self.decorate(result)

    @staticmethod
    def _quote(station_id: str) -> str:
        return urllib.parse.quote(station_id, safe=":")

    def start(self, shown: str | None = None, exclude: list[str] | None = None) -> dict[str, Any]:
        return self.call("/api/control/start", {"shown": shown, "exclude": list(exclude or [])}, timeout=120)

    def stop(self) -> dict[str, Any]:
        return self.call("/api/control/stop", {}, timeout=180)

    def switch(self, source: str | None, by: str = "operator") -> dict[str, Any]:
        return self.call("/api/control/switch", {"source": source}, timeout=10)

    def mark(self, label: str | None, source: str = "control room") -> dict[str, Any]:
        return self.call("/api/control/marker", {"label": label, "source": f"{source} ({self.station.name})"},
                         timeout=10)

    def validate(self, count: int = 5, interval: float = 1.5) -> dict[str, Any]:
        return self.call("/api/control/validate", {"count": count, "interval": interval}, timeout=10)

    def add(self, address: str | None) -> dict[str, Any]:
        return self.call("/api/control/stations", {"address": address}, timeout=30)

    def remove(self, station_id: str) -> dict[str, Any]:
        return self.call(f"/api/control/stations/{self._quote(station_id)}/remove", {}, timeout=10)

    def set_monitors(self, station_id: str, monitors: list[int]) -> dict[str, Any]:
        return self.call(f"/api/control/stations/{self._quote(station_id)}/monitors",
                         {"monitors": [int(m) for m in monitors]}, timeout=120)

    def set_quality(self, quality: str) -> dict[str, Any]:
        return self.call("/api/control/quality", {"quality": quality}, timeout=10)

    def set_sound(self, station_id: str, sources: list[str]) -> dict[str, Any]:
        return self.call(f"/api/control/stations/{self._quote(station_id)}/sound",
                         {"sound": [str(x) for x in sources]}, timeout=10)

    def set_cursor(self, shown: Any) -> dict[str, Any]:
        return self.call("/api/control/cursor", {"cursor": shown}, timeout=10)

    def set_director(self, mode: str | None = None, **settings: float) -> dict[str, Any]:
        return self.call("/api/control/director", {"mode": mode, "settings": settings}, timeout=10)

    # --- images ----------------------------------------------------------------------

    def _card(self, station_id: str) -> dict[str, Any] | None:
        return next((c for c in (self._latest or {}).get("stations", []) if c["id"] == station_id), None)

    def preview(self, station_id: str, width: int = 640, monitor: int | None = None) -> bytes:
        card = self._card(station_id)
        if card and self._here(card):
            return self.station.preview(monitor, width)
        query = f"width={int(width)}" + (f"&monitor={int(monitor)}" if monitor is not None else "")
        image = self.peers.call(self._address(), f"/api/control/stations/{self._quote(station_id)}/preview?{query}",
                                timeout=5)
        if not isinstance(image, bytes):
            raise RuntimeError("The host sent no image")
        return image

    def preview_source(self, source: str, width: int = 640) -> bytes:
        station_id, monitor = split_source(source)
        return self.preview(station_id, width, monitor)

    def preview_stream(self, station_id: str, width: int = 640, fps: int = 10,
                       monitor: int | None = None) -> Iterator[bytes]:
        """Images of this station are read here; the others come from the host."""
        card = self._card(station_id)
        if card and self._here(card):
            return self.station.preview_stream(monitor, width, fps)
        query = f"width={int(width)}&fps={int(fps)}" + (f"&monitor={int(monitor)}" if monitor is not None else "")
        return self.relay(f"/api/control/stations/{self._quote(station_id)}/stream?{query}")

    def relay(self, path: str) -> Iterator[bytes]:
        response = self.peers.open_stream(self._address(), path, timeout=10)

        def generate() -> Iterator[bytes]:
            try:
                while True:
                    block = response.read1(65536)
                    if not block:
                        break
                    yield block
            finally:
                response.close()

        return generate()


class HostGuard:
    """This station's control room, as the scheduler sees it: while another
    station is the host, scheduled recordings are left to the host."""

    def __init__(self, room: Any, link: HostLink):
        self._room = room
        self._link = link

    def __getattr__(self, name: str) -> Any:
        return getattr(self._room, name)

    def start(self, shown: str | None = None, exclude: list[str] | None = None) -> dict[str, Any]:
        if self._link.remote:
            raise RuntimeError(f"This PC is managed by the host {self._link.name}: schedule recordings there")
        return self._room.start(shown, exclude)


def broadcast(peers: PeerClient, addresses: list[str], path: str, data: dict[str, Any],
              timeout: float = 5.0) -> dict[str, str]:
    """Send the same order to several stations at once; returns the failures."""
    errors: dict[str, str] = {}

    def send(address: str) -> None:
        try:
            peers.call(address, path, data, timeout=timeout)
        except PeerError as exc:
            errors[address] = str(exc)

    threads = [threading.Thread(target=send, args=(a,), daemon=True) for a in addresses]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout + 1)
    return errors


class HostKeeper:
    """On the host: makes sure every station of the control room knows it.

    A station that was off during the designation, or was added later, is
    told again as soon as it answers."""

    def __init__(self, link: HostLink, peers: PeerClient, port: int, name: str,
                 stations: Callable[[], list[dict[str, Any]]]):
        self.link = link
        self.peers = peers
        self.port = port
        self.name = name
        self.stations = stations
        self._told: dict[str, float] = {}
        self._refused: set[str] = set()
        self.conflicts: dict[str, str] = {}

    def reset(self) -> None:
        """A new designation: every station is told again."""
        self._told.clear()
        self._refused.clear()
        self.conflicts.clear()

    def check(self, card: dict[str, Any], info: dict[str, Any]) -> None:
        """Called each time a station's information arrives (every 2 seconds)."""
        if not self.link.is_host or card.get("local"):
            return
        address = card["address"]
        current = info.get("host") or {}
        if current.get("address") and (self._is_me(current["address"]) or current.get("name") == self.name):
            self.conflicts.pop(address, None)
            return
        if current.get("self"):
            self.conflicts[address] = f"{card['name']} is itself a host"
            return
        if current.get("address"):
            self.conflicts[address] = f"{card['name']} is managed by another host ({current.get('name')})"
            return
        if address in self._refused or time.monotonic() - self._told.get(address, 0.0) < 10:
            return
        self._told[address] = time.monotonic()
        try:
            self.peers.call(address, "/api/host/assign", {"port": self.port, "name": self.name}, timeout=4)
        except PeerError as exc:
            if "released" in str(exc):
                self._refused.add(address)
                self.conflicts[address] = f"{card['name']} released this host while it was unreachable"
            log.info("Could not tell %s about the host: %s", address, exc)

    def _is_me(self, address: str) -> bool:
        host, port = address.rsplit(":", 1)
        return int(port) == self.port and host in (local_ip(), "127.0.0.1", "localhost")
