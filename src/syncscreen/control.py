"""Control room: drives the recording on several stations and assembles the final video.

A *source* is one screen of one station, named ``"<station_id>#<monitor>"``.
Each station records the screens chosen for it, each into its own file at
full quality. Screens can be added to or removed from a running recording,
on this PC or on any other station; a station that was not recording can
join, and one can leave. During recording only small commands travel on
the network. At stop, the controller downloads the other stations' files,
then joins pieces in switch order to make a single video.

Clock alignment: the offset between each station and the controller is
measured when it starts recording, every 15 seconds while recording, and at
stop. A line fitted through these measurements corrects the offset and its
slow drift.
"""
from __future__ import annotations

import json
import logging
import re
import socket
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from syncscreen import PROTOCOL_VERSION, audio, clock, compose, errors, lsl, validate
from syncscreen.capture import DEFAULT_QUALITY, FPS, QUALITIES, LocalStation
from syncscreen.director import DirectorLoop
from syncscreen.ffmpeg import final_encoder
from syncscreen.network import PeerClient, PeerError, local_ip

log = logging.getLogger(__name__)

ACTIVE_STATES = ("starting", "recording", "stopping", "downloading", "assembling")
MEASURE_EVERY = 15.0
MAX_DRIFT = 2e-4  # 200 parts per million
LOW_DISK_BYTES = int(1.5 * 1024 ** 3)
# Warn when the disk would be full within this time, at the rate it fills.
# A 4K screen of fast 3D fills about 30 GB per hour (measured).
LOW_DISK_SECONDS = 15 * 60
DISK_RATE_AFTER = 30.0  # seconds of recording before the rate is trusted
START_TIMEOUT = 45.0
STOP_TIMEOUT = 40.0
STOP_ATTEMPTS = 3
LOCAL = "local"
OffsetFn = Callable[[float], float]


def _saved_sound(data: Any, station_id: str) -> list[str]:
    """The sound chosen for a station, as saved with the stations list."""
    saved = data.get("sound", {}) if isinstance(data, dict) else {}
    try:
        return audio.check_sources(saved.get(station_id) if isinstance(saved, dict) else [])
    except ValueError:
        return []

class StationsUnavailable(RuntimeError):
    """Some stations could not take part. ``ids`` lets the interface offer to go on without them."""

    def __init__(self, message: str, ids: list[str]):
        super().__init__(message)
        self.ids = ids


def normalize_address(text: str | None, default_port: int = 5000) -> str:
    text = (text or "").strip().replace("http://", "").rstrip("/")
    if not text:
        raise ValueError("Empty address")
    if ":" not in text:
        text = f"{text}:{default_port}"
    host, port = text.rsplit(":", 1)
    if not re.fullmatch(r"[\w.\-]+", host) or not port.isdigit() or not 0 < int(port) < 65536:
        raise ValueError(f"Invalid address: {text}")
    return f"{host}:{int(port)}"


def source_id(station_id: str, monitor: int) -> str:
    return f"{station_id}#{int(monitor)}"


def split_source(source: str | None) -> tuple[str, int | None]:
    """``"10.0.0.2:5000#2"`` gives ``("10.0.0.2:5000", 2)``; a bare station id gives ``(id, None)``."""
    text = str(source or "")
    station, sep, monitor = text.rpartition("#")
    if not sep:
        return text, None
    if not monitor.isdigit():
        raise ValueError(f"Invalid source: {text}")
    return station, int(monitor)


def _resolve(host: str) -> str:
    try:
        return socket.gethostbyname(host)
    except OSError:
        return host


def fit_clock_offset(samples: list[tuple[float, float, float]]) -> tuple[OffsetFn, float]:
    """Fit offset(instant) through samples of (offset, round_trip, instant).

    Samples with a long round trip are less reliable: they are dropped or
    weigh less. The slope (drift) is bounded to 200 parts per million.
    Returns the offset function and the drift."""
    if not samples:
        return (lambda instant: 0.0), 0.0
    offsets = np.array([s[0] for s in samples], dtype=float)
    trips = np.array([s[1] for s in samples], dtype=float)
    instants = np.array([s[2] for s in samples], dtype=float)
    keep = trips <= trips.min() * 1.5 + 0.005
    offsets, trips, instants = offsets[keep], trips[keep], instants[keep]
    weights = 1.0 / np.maximum(trips, 0.001)
    if len(instants) < 3 or instants.max() - instants.min() < 60:
        mean = float(np.average(offsets, weights=weights))
        return (lambda instant: mean), 0.0
    origin_t = float(instants[0])
    slope = float(np.clip(np.polyfit(instants - origin_t, offsets, 1, w=weights)[0], -MAX_DRIFT, MAX_DRIFT))
    intercept = float(np.average(offsets - slope * (instants - origin_t), weights=weights))
    return (lambda instant: intercept + slope * (instant - origin_t)), slope


def to_controller_time(station_instant: float, offset: OffsetFn) -> float:
    """An instant of a station's clock expressed on the controller clock."""
    first = station_instant - offset(station_instant)
    return station_instant - offset(first)


class ControlRoom:
    def __init__(self, station: LocalStation, recordings: Path, peers: PeerClient, ffmpeg: str | None,
                 peers_file: Path | None = None, director: bool = True):
        self.station = station
        self.recordings = Path(recordings)
        self.peers = peers
        self.ffmpeg = ffmpeg
        self._lock = threading.RLock()
        self._live = threading.Lock()  # one live screen change at a time
        self._disk_seen: dict[str, tuple[float, int]] = {}  # station: (time, free bytes) at the first look
        self._peers_file = peers_file
        self.stations: dict[str, dict[str, Any]] = {LOCAL: self._card(LOCAL, station.name, None)}
        self.order: list[str] = [LOCAL]
        self.shown: str | None = None
        self.shown_by = "operator"
        self.quality = DEFAULT_QUALITY
        self.cursor = True  # mouse pointer shown in the recordings
        self.session: dict[str, Any] | None = None
        self._notice: dict[str, Any] | None = None
        self._notice_id = 0
        self.host_state: Callable[[], dict[str, Any] | None] = lambda: None
        self.on_station_info: Callable[[dict[str, Any], dict[str, Any]], None] | None = None
        self.schedule_state: Callable[[], dict[str, Any] | None] = lambda: None
        self._stopped = threading.Event()
        self._changed = threading.Condition()
        self._version = 0
        self._markers = lsl.open_marker_stream(station.name)
        self._load_selection()
        self.director = DirectorLoop(fetch=lambda sid: self.preview_source(sid, 320), switch=self._auto_switch,
                                     stations=self._director_sources, shown=lambda: self.shown,
                                     on_change=self.notify)
        if director:
            self.director.start()
        threading.Thread(target=self._watch, name="control-watch", daemon=True).start()
        threading.Thread(target=self._restore_peers, name="control-restore", daemon=True).start()

    def close(self) -> None:
        self._stopped.set()
        self.director.stop()
        self._markers.close()
        self.notify()

    def notify(self) -> None:
        """Wake every real-time listener at once (see ``wait_change``)."""
        with self._changed:
            self._version += 1
            self._changed.notify_all()

    @property
    def notice(self) -> str | None:
        """Last message for the operator (English); the page gets it with a code to translate."""
        return self._notice["text"] if self._notice else None

    @notice.setter
    def notice(self, text: str | None) -> None:
        if not text:
            self._notice = None
            return
        code, params = errors.classify_notice(text)
        self._notice_id += 1
        self._notice = {"id": self._notice_id, "code": code, "text": text, "params": params}

    def wait_change(self, seen: int, timeout: float) -> int:
        """Block until the state changes after version ``seen``, or ``timeout``."""
        with self._changed:
            if self._version == seen:
                self._changed.wait(timeout)
            return self._version

    def _lsl_marker(self, text: str) -> None:
        try:
            self._markers.push(text)
        except Exception:  # noqa: BLE001 - LSL never stops a recording
            log.debug("LSL marker not sent", exc_info=True)

    # --- stations -------------------------------------------------------------

    @staticmethod
    def _card(station_id: str, name: str, address: str | None) -> dict[str, Any]:
        return {"id": station_id, "name": name, "address": address, "local": address is None,
                "monitors": [], "selected": None, "status": "connecting", "error": None,
                "offset": 0.0, "round_trip": 0.0, "encoder": None, "captures": {},
                "recording": None, "free_space": None, "version": None,
                "sound": [], "sound_devices": {},
                "lost": [], "fails": 0, "launched": 0.0, "rejoin": None}

    def _apply_info(self, card: dict[str, Any], info: dict[str, Any], asked: float | None = None) -> None:
        self._check_lost(card, info, asked)
        card["name"] = info["name"]
        card["version"] = info.get("version")
        card["monitors"] = info["monitors"]
        known = [m["index"] for m in info["monitors"]]
        if card["selected"] is None:
            card["selected"] = [info["primary_monitor"]]
        else:
            kept = [m for m in card["selected"] if m in known]
            if card["selected"] and not kept:
                kept = [info["primary_monitor"]]
                self.notice = f"A screen of {card['name']} is gone: its main screen is selected instead"
            card["selected"] = kept
        card["encoder"] = info["encoder"] if info["encoder_ready"] else "probing"
        card["captures"] = info.get("captures") or {}
        card["free_space"] = info.get("free_space")
        card["sound_devices"] = info.get("sound_devices") or {}
        rec = info["recording"]
        card["recording"] = rec
        if info.get("protocol") != PROTOCOL_VERSION:
            card["status"], card["error"] = "error", "different SyncScreen version on this station"
        elif not info["ffmpeg"]:
            card["status"], card["error"] = "error", "ffmpeg not found on this station"
        elif rec.get("error") and rec.get("running"):
            card["status"], card["error"] = "error", rec["error"]
        else:
            card["status"] = "recording" if rec["running"] else "ready"
            card["error"] = None

    def _check_lost(self, card: dict[str, Any], info: dict[str, Any], asked: float | None) -> None:
        """A station that recorded for this session and now does not (it was
        restarted, or its recording crashed): close its recordings with what
        was last seen, show another screen, and let it join again."""
        card["fails"] = 0
        s = self._recording_now()
        active = self._active(s, card["id"]) if s else []
        if not s or not active:
            card["lost"] = []
            return
        rec = info.get("recording") or {}
        if rec.get("running") and rec.get("session") == s["name"]:
            if card["lost"]:
                card["lost"] = []
                self.notice = f"{card['name']} is back in the recording"
            return
        if asked is None or asked < card["launched"] or self._live.locked():
            # The answer was asked before the recording started there, or a
            # screen change is under way (a station leaving stops on purpose).
            return
        seen = {x.get("file"): x for x in ((card.get("recording") or {}).get("screens") or [])}
        for rid, entry in list(s["recordings"].items()):
            if entry["station_id"] != card["id"] or entry.get("t_end") is not None:
                continue
            last = seen.get(entry.get("file")) or {}
            t0 = last.get("t0") or entry.get("t0")
            if not t0 or not last.get("frames"):
                s["recordings"].pop(rid)  # nothing usable was recorded
                continue
            entry.update(t0=t0, t_end=t0 + float(last.get("duration") or 0), frames=int(last["frames"]),
                         repeated=int(last.get("repeated") or 0), duration=float(last.get("duration") or 0),
                         error="recording lost: the station restarted or its capture stopped", lost=True)
        card["lost"] = []
        card["rejoin"] = active
        self.notice = f"{card['name']} lost its recording: it joins again"
        self._keep_shown_valid(s)
        self._journal(s)

    def _mark_unreachable(self, card: dict[str, Any], exc: Exception) -> None:
        unknown_key = isinstance(exc, PeerError) and (exc.status == 401 or "key refused" in str(exc))
        card["status"], card["error"] = ("key_refused" if unknown_key else "unreachable"), str(exc)
        card["fails"] = card.get("fails", 0) + 1
        with self._lock:
            s = self._recording_now()
            active = self._active(s, card["id"]) if s else []
            if not active or card["fails"] < 2:
                return
            if not card["lost"]:
                card["lost"] = active
                self.notice = f"{card['name']} stopped answering during the recording: another screen is shown"
            # Show a screen that still records, if there is one.
            if self.shown and split_source(self.shown)[0] == card["id"]:
                alive = [x for x in self._active_sources(s) if self.stations[split_source(x)[0]]["fails"] == 0]
                if alive:
                    self._set_shown(s, alive[0], "system")

    def _rejoin(self, card: dict[str, Any]) -> None:
        monitors, card["rejoin"] = card["rejoin"], None
        try:
            self.set_monitors(card["id"], monitors)
        except (RuntimeError, ValueError, PeerError, OSError) as exc:
            log.warning("Rejoin of %s failed: %s", card["name"], exc)
            self.notice = f"{card['name']} could not join the recording again: tick its screens to retry"

    def _watch(self) -> None:
        last_measure: dict[str, float] = {}
        while not self._stopped.is_set():
            for station_id in list(self.order):
                card = self.stations.get(station_id)
                if card is None:
                    continue
                try:
                    asked = time.monotonic()
                    if card["local"]:
                        info = self.station.info()
                    else:
                        info = self.peers.call(card["address"], "/api/info", timeout=2.5)
                        self._measure_periodically(station_id, card, last_measure)
                    with self._lock:
                        self._apply_info(card, info, asked)
                    if card.get("rejoin") and self._recording_now():
                        threading.Thread(target=self._rejoin, args=(card,), name="rejoin", daemon=True).start()
                    self._check_disk(card)
                    if self.on_station_info is not None:
                        try:
                            self.on_station_info(card, info)
                        except Exception:  # noqa: BLE001 - a hook never marks a station unreachable
                            log.warning("Station information hook", exc_info=True)
                except (PeerError, OSError, KeyError, ValueError) as exc:
                    self._mark_unreachable(card, exc)
            self.notify()
            self._stopped.wait(2)

    def _check_disk(self, card: dict[str, Any]) -> None:
        """Warn while recording when the disk will soon be full: below 1.5 GB,
        or below 15 minutes at the rate this station fills it."""
        free = card.get("free_space")
        if card["status"] != "recording" or free is None:
            self._disk_seen.pop(card["id"], None)
            return
        now = time.monotonic()
        since, first = self._disk_seen.setdefault(card["id"], (now, int(free)))
        rate = (first - free) / (now - since) if now - since >= DISK_RATE_AFTER else 0.0
        if free < max(LOW_DISK_BYTES, rate * LOW_DISK_SECONDS):
            self.notice = f"Low disk space on {card['name']}: {free / 1024 ** 3:.1f} GB left"

    def _measure_periodically(self, station_id: str, card: dict[str, Any], last: dict[str, float]) -> None:
        s = self.session
        in_session = bool(s and s["state"] == "recording" and station_id in s["stations"])
        if time.monotonic() - last.get(station_id, 0.0) < (MEASURE_EVERY if in_session else 20.0):
            return
        last[station_id] = time.monotonic()
        sample = self.peers.measure_offset(card["address"], samples=8 if in_session else 6)
        card["offset"], card["round_trip"] = sample[0], sample[1]
        if in_session and self.session is s and s["state"] == "recording":
            s["samples"].setdefault(station_id, []).append(sample)
            self._journal(s)

    # Selection and peers are kept on disk so a restart finds the same setup.

    def _load_selection(self) -> None:
        data = self._read_peers_file()
        selected = data.get("selected", {}) if isinstance(data, dict) else {}
        if isinstance(selected.get(LOCAL), list):
            self.stations[LOCAL]["selected"] = [int(m) for m in selected[LOCAL] if str(m).isdigit()]
        self.stations[LOCAL]["sound"] = _saved_sound(data, LOCAL)
        if isinstance(data, dict) and data.get("quality") in QUALITIES:
            self.quality = data["quality"]
        if isinstance(data, dict) and isinstance(data.get("cursor"), bool):
            self.cursor = data["cursor"]

    def _read_peers_file(self) -> Any:
        if not self._peers_file:
            return {}
        try:
            return json.loads(self._peers_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_peers(self) -> None:
        if not self._peers_file:
            return
        content = {
            "stations": [self.stations[i]["address"] for i in self.order if not self.stations[i]["local"]],
            "selected": {i: self.stations[i]["selected"] for i in self.order
                         if self.stations[i]["selected"] is not None},
            "sound": {i: self.stations[i]["sound"] for i in self.order if self.stations[i]["sound"]},
            "quality": self.quality,
            "cursor": self.cursor,
        }
        try:
            self._peers_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._peers_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(content, indent=1), encoding="utf-8")
            tmp.replace(self._peers_file)
        except OSError:
            log.warning("Could not save the stations list", exc_info=True)

    def _is_self(self, address: str) -> bool:
        host, port = address.rsplit(":", 1)
        return int(port) == self.station.port and _resolve(host) in ("127.0.0.1", local_ip())

    def _restore_peers(self) -> None:
        data = self._read_peers_file()
        # Older versions saved a plain list of addresses.
        addresses = data if isinstance(data, list) else data.get("stations", []) if isinstance(data, dict) else []
        selected = data.get("selected", {}) if isinstance(data, dict) else {}
        for address in addresses:
            try:
                address = normalize_address(address)
            except ValueError:
                continue
            if self._is_self(address):
                continue
            card = self._card(address, address, address)
            card["status"], card["error"] = "unreachable", "waiting for SyncScreen on this station"
            if isinstance(selected.get(address), list):
                card["selected"] = [int(m) for m in selected[address] if str(m).isdigit()]
            card["sound"] = _saved_sound(data, address)
            with self._lock:
                if address not in self.stations:
                    self.stations[address] = card
                    self.order.append(address)
        self.notify()

    def add(self, address: str | None) -> dict[str, Any]:
        address = normalize_address(address)
        if self._is_self(address):
            raise ValueError("This is the address of this station")
        info = self.peers.call(address, "/api/info", timeout=4)
        if info.get("protocol") != PROTOCOL_VERSION:
            raise ValueError(f"{info.get('name', address)} runs SyncScreen {info.get('version')}, "
                             "which is not compatible with this version: install the same version on every PC")
        self.peers.verify_peer(address)
        offset, round_trip, _ = self.peers.measure_offset(address)
        with self._lock:
            card = self.stations.get(address) or self._card(address, info["name"], address)
            card["offset"], card["round_trip"] = offset, round_trip
            self._apply_info(card, info)
            if address not in self.stations:
                self.stations[address] = card
                self.order.append(address)
            self._save_peers()
        self.notify()
        return card

    def remove(self, station_id: str) -> None:
        with self._lock:
            if station_id == LOCAL or station_id not in self.stations:
                raise ValueError("Unknown station")
            s = self.session
            if s and s["state"] in ACTIVE_STATES and station_id in s["stations"]:
                raise RuntimeError("This station takes part in the recording: remove its screens first, "
                                   "or wait until the video is ready")
            del self.stations[station_id]
            self.order.remove(station_id)
            if self.shown and split_source(self.shown)[0] == station_id:
                self.shown = None
            self._save_peers()
        self.notify()

    def _get(self, station_id: str | None) -> dict[str, Any]:
        card = self.stations.get(station_id or "")
        if card is None:
            raise ValueError("Unknown station")
        return card

    # --- screens and sources --------------------------------------------------------

    def _recording_now(self) -> dict[str, Any] | None:
        s = self.session
        return s if s and s["state"] == "recording" else None

    def _active(self, s: dict[str, Any] | None, station_id: str) -> list[int]:
        """Screens of a station recording in the session right now."""
        if not s:
            return []
        return sorted({r["monitor"] for r in s["recordings"].values()
                       if r["station_id"] == station_id and r.get("t_end") is None})

    def _active_sources(self, s: dict[str, Any] | None = None) -> list[str]:
        s = s if s is not None else self._recording_now()
        if not s:
            return []
        return [source_id(i, m) for i in self.order for m in self._active(s, i)]

    def _candidate_sources(self) -> list[str]:
        """Screens that can be shown: the recorded ones during a recording,
        otherwise the selected screens of the stations."""
        s = self._recording_now()
        if s:
            return self._active_sources(s)
        return [source_id(i, m) for i in self.order for m in (self.stations[i]["selected"] or [])
                if self.stations[i]["status"] != "unreachable"]

    def _default_monitor(self, card: dict[str, Any]) -> int:
        active = self._active(self._recording_now(), card["id"])
        if active:
            return active[0]
        if card["selected"]:
            return card["selected"][0]
        primary = next((m["index"] for m in card["monitors"] if m.get("primary")), None)
        return primary or (card["monitors"][0]["index"] if card["monitors"] else 1)

    def resolve_source(self, source: str | None) -> str:
        """A full source id from a source id or a bare station id."""
        station_id, monitor = split_source(source)
        card = self._get(station_id)
        if monitor is None:
            monitor = self._default_monitor(card)
        elif card["monitors"] and monitor not in [m["index"] for m in card["monitors"]]:
            raise ValueError(f"Unknown screen {monitor} on {card['name']}")
        return source_id(station_id, monitor)

    def shown_source(self) -> str | None:
        """The screen in the video now (the first available one if none was chosen)."""
        with self._lock:
            candidates = self._candidate_sources()
            return self.shown if self.shown in candidates else (candidates[0] if candidates else None)

    def label(self, source: str) -> str:
        station_id, monitor = split_source(source)
        card = self.stations.get(station_id)
        name = card["name"] if card else station_id
        if card and len(card["monitors"]) > 1 and monitor is not None:
            return f"{name} screen {monitor}"
        return name

    def set_monitors(self, station_id: str, monitors: list[int] | list[str]) -> dict[str, Any]:
        """Choose which screens of a station are recorded.

        Before a recording this is the selection. During a recording, screens
        are added or removed at once: a station not yet recording joins, and
        an empty list makes the station leave the recording. The video keeps
        showing something at every instant (see ``compose.plan``)."""
        wanted = sorted({int(m) for m in monitors})
        with self._live:
            with self._lock:
                card = self._get(station_id)
                known = [m["index"] for m in card["monitors"]]
                unknown = [m for m in wanted if known and m not in known]
                if unknown:
                    raise ValueError(f"Unknown screen {unknown} on {card['name']}")
                s = self._recording_now()
                if s is None:
                    if self.session_active():
                        raise RuntimeError("Wait until the final video is ready")
                    card["selected"] = wanted
                    self._save_peers()
                    self.notify()
                    return self.state()
                current = self._active(s, station_id)
                others = [x for x in self._active_sources(s) if split_source(x)[0] != station_id]
                if not wanted and not others:
                    raise ValueError("At least one screen must stay recorded: stop the recording instead")
                add = [m for m in wanted if m not in current]
                remove = [m for m in current if m not in wanted]
            errors = self._change_live(s, station_id, current, add, remove, wanted)
            with self._lock:
                card["selected"] = wanted or card["selected"]
                self._save_peers()
                self._keep_shown_valid(s)
                self._journal(s)
        self.notify()
        if errors:
            raise RuntimeError(" ; ".join(errors))
        return self.state()

    def _store(self, s: dict[str, Any], station_id: str, infos: list[dict[str, Any]]) -> None:
        for info in infos:
            s["recordings"][f"{station_id}/{info['file']}"] = {"station_id": station_id, **info}

    def _store_result(self, s: dict[str, Any], station_id: str, result: dict[str, Any]) -> None:
        """Keep what a station answered to start or stop: its videos, its
        sound files, and the sound it could not record."""
        self._store(s, station_id, result.get("recordings", []))
        sounds = s.setdefault("sounds", {})
        for info in result.get("sounds") or []:
            sounds[f"{station_id}/{info['file']}"] = {"station_id": station_id, **info}
        name = self.stations[station_id]["name"] if station_id in self.stations else station_id
        for source in result.get("sound_missing") or []:
            what = "Microphone" if source == "mic" else "Screen sound"
            self.notice = f"{what} not recorded on {name}: no device found"

    def _change_live(self, s: dict[str, Any], station_id: str, current: list[int], add: list[int],
                     remove: list[int], wanted: list[int]) -> list[str]:
        card = self.stations[station_id]
        name = s["name"]
        errors: list[str] = []
        if not wanted and not current:  # not recording there: only the selection changes
            return errors
        if add and not current:  # the station joins the recording
            try:
                sample = self._measure(station_id)
                result = self._launch(station_id, name, add)
                with self._lock:
                    self._store_result(s, station_id, result)
                    card["launched"] = time.monotonic()
                    if not card["local"]:
                        s["samples"].setdefault(station_id, []).append(sample)
                    if station_id not in s["stations"]:
                        s["stations"].append(station_id)
                self._lsl_marker(f"join:{card['name']}")
            except (PeerError, OSError, RuntimeError, ValueError, KeyError) as exc:
                errors.append(f"{card['name']}: {exc}")
            return errors
        for monitor in add:
            try:
                info = self._station_call(station_id, "add", name, monitor)
                with self._lock:
                    self._store(s, station_id, [info])
                self._lsl_marker(f"screen_on:{self.label(source_id(station_id, monitor))}")
            except (PeerError, OSError, RuntimeError, ValueError, KeyError) as exc:
                errors.append(f"{card['name']} screen {monitor}: {exc}")
        if not wanted:  # the station leaves the recording
            try:
                result = self._stop_station(station_id, name)
                with self._lock:
                    self._store_result(s, station_id, result)
                self._lsl_marker(f"leave:{card['name']}")
            except (PeerError, OSError, RuntimeError) as exc:
                errors.append(f"{card['name']}: {exc}")
            return errors
        for monitor in remove:
            try:
                info = self._station_call(station_id, "remove", name, monitor)
                with self._lock:
                    self._store(s, station_id, [info])
                self._lsl_marker(f"screen_off:{self.label(source_id(station_id, monitor))}")
            except (PeerError, OSError, RuntimeError, ValueError, KeyError) as exc:
                errors.append(f"{card['name']} screen {monitor}: {exc}")
        return errors

    def _station_call(self, station_id: str, action: str, session: str, monitor: int) -> dict[str, Any]:
        card = self.stations[station_id]
        if card["local"]:
            fn = self.station.add_monitor if action == "add" else self.station.remove_monitor
            return fn(session, monitor)
        return self.peers.call(card["address"], f"/api/recording/{action}",
                               {"session": session, "monitor": monitor}, timeout=START_TIMEOUT)

    def _keep_shown_valid(self, s: dict[str, Any]) -> None:
        """If the screen in the video stopped recording, show another one,
        on the same station if possible."""
        active = self._active_sources(s)
        if not active or self.shown in active:
            return
        station_id = split_source(self.shown)[0] if self.shown else None
        same = [x for x in active if split_source(x)[0] == station_id]
        self._set_shown(s, (same or active)[0], "system")

    def _set_shown(self, s: dict[str, Any] | None, target: str, by: str) -> None:
        """Put a screen on air (under the lock) and note it in the session."""
        self.shown, self.shown_by = target, by
        if s:
            s["switches"].append([clock.now(), target])
            self._journal(s)
            self._lsl_marker(f"switch:{self.label(target)}")

    def preview(self, station_id: str, width: int = 640, monitor: int | None = None) -> bytes:
        card = self._get(station_id)
        monitor = monitor if monitor is not None else self._default_monitor(card)
        if card["local"]:
            return self.station.preview(monitor, width)
        return self.peers.call(card["address"], f"/api/preview?monitor={int(monitor)}&width={int(width)}",
                               timeout=4)

    def preview_source(self, source: str, width: int = 640) -> bytes:
        station_id, monitor = split_source(source)
        return self.preview(station_id, width, monitor)

    def preview_stream(self, station_id: str, width: int = 640, fps: int = 10, monitor: int | None = None):
        """Live preview of one screen of a station, relayed for the control page."""
        card = self._get(station_id)
        monitor = monitor if monitor is not None else self._default_monitor(card)
        if card["local"]:
            return self.station.preview_stream(monitor, width, fps)
        response = self.peers.open_stream(
            card["address"], f"/api/stream?monitor={int(monitor)}&width={int(width)}&fps={int(fps)}")

        def relay():
            try:
                while True:
                    block = response.read1(65536)
                    if not block:
                        break
                    yield block
            finally:
                response.close()

        return relay()

    def set_quality(self, quality: str) -> dict[str, Any]:
        """Recording size for the next sessions: "native" (up to 4K) or "1080p"."""
        if quality not in QUALITIES:
            raise ValueError(f"Unknown quality: choose one of {', '.join(QUALITIES)}")
        with self._lock:
            if self.session_active():
                raise RuntimeError("The quality is chosen before recording")
            self.quality = quality
            self._save_peers()
        self.notify()
        return self.state()

    def set_sound(self, station_id: str, sources: list[str]) -> dict[str, Any]:
        """Sound recorded on a station in the next sessions: "screen" (what
        the PC plays), "mic" (the room around it), both or none."""
        wanted = audio.check_sources(sources)
        with self._lock:
            card = self._get(station_id)
            if self.session_active():
                raise RuntimeError("The sound is chosen before recording")
            card["sound"] = wanted
            self._save_peers()
        self.notify()
        return self.state()

    def set_cursor(self, shown: bool) -> dict[str, Any]:
        """Whether the next sessions show the mouse pointer in the recordings."""
        if not isinstance(shown, bool):
            raise ValueError("cursor must be true or false")
        with self._lock:
            if self.session_active():
                raise RuntimeError("The mouse pointer is chosen before recording")
            self.cursor = shown
            self._save_peers()
        self.notify()
        return self.state()

    # --- automatic director ---------------------------------------------------------

    def _director_sources(self) -> list[str]:
        s = self._recording_now()
        if s:
            return self._active_sources(s)
        return self._candidate_sources()

    def _auto_switch(self, source: str) -> Any:
        return self.switch(source, by="director")

    def set_director(self, mode: str | None = None, **settings: float) -> dict[str, Any]:
        if mode is not None:
            self.director.set_mode(mode)
        if settings:
            self.director.update_settings(**settings)
        self.notify()
        return self.state()

    # --- sessions -----------------------------------------------------------------

    def session_active(self) -> bool:
        return bool(self.session and self.session["state"] in ACTIVE_STATES)

    def _parallel(self, fn: Callable[[str], Any], station_ids: list[str]) -> tuple[dict[str, Any], dict[str, str]]:
        results: dict[str, Any] = {}
        errors: dict[str, str] = {}

        def run(station_id: str) -> None:
            try:
                results[station_id] = fn(station_id)
            except Exception as exc:  # noqa: BLE001 - each station's failure is reported
                errors[station_id] = str(exc)

        threads = [threading.Thread(target=run, args=(i,)) for i in station_ids]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return results, errors

    def _measure(self, station_id: str) -> tuple[float, float, float]:
        card = self.stations[station_id]
        if card["local"]:
            return (0.0, 0.0, clock.now())
        return self.peers.measure_offset(card["address"])

    def _launch(self, station_id: str, session: str, monitors: list[int]) -> dict[str, Any]:
        card = self.stations[station_id]
        quality = (self.session or {}).get("quality", self.quality)
        cursor = (self.session or {}).get("cursor", self.cursor)
        sound = ((self.session or {}).get("sound") or {}).get(station_id, card["sound"])
        if card["local"]:
            return self.station.start(session, monitors, FPS, quality=quality, cursor=cursor, sound=sound)
        return self.peers.call(card["address"], "/api/recording/start",
                               {"session": session, "monitors": monitors, "fps": FPS, "quality": quality,
                                "cursor": cursor, "sound": sound,
                                "controller_port": self.station.port, "controller_name": self.station.name},
                               timeout=START_TIMEOUT)

    def _journal(self, s: dict[str, Any]) -> None:
        """Write the session state to disk. If the controller crashes, this
        file is enough to rebuild the video."""
        try:
            folder = self.recordings / s["name"]
            folder.mkdir(parents=True, exist_ok=True)
            content = {k: s.get(k) for k in ("name", "started", "stopped", "switches", "stations", "recordings",
                                             "samples", "markers", "flashes", "sounds")}
            tmp = folder / "session_journal.json.tmp"
            tmp.write_text(json.dumps(content, indent=1), encoding="utf-8")
            tmp.replace(folder / "session_journal.json")
        except (OSError, TypeError, ValueError):
            log.exception("Session journal")

    def start(self, shown: str | None = None, exclude: list[str] | None = None) -> dict[str, Any]:
        """Start recording the selected screens of every station except
        ``exclude``. If a station cannot take part, nothing keeps recording
        and StationsUnavailable names the stations, so the user can retry
        without them."""
        excluded = set(exclude or [])
        with self._lock:
            if self.session_active():
                raise RuntimeError("A session is already running")
            plan = {i: list(self.stations[i]["selected"] or []) for i in self.order if i not in excluded}
            plan = {i: m for i, m in plan.items() if m}
            if not plan:
                raise ValueError("Choose at least one screen to record")
            busy = [self.stations[i]["name"] for i in plan if self.stations[i]["status"] == "recording"]
            if busy:
                raise RuntimeError("Already recording on " + ", ".join(busy) + ": stop it first")
            sources = [source_id(i, m) for i, monitors in plan.items() for m in monitors]
            wanted = None
            if shown:
                try:
                    wanted = self.resolve_source(shown)
                except ValueError:
                    wanted = None
            shown = wanted if wanted in sources else (self.shown if self.shown in sources else sources[0])
            name = datetime.now().strftime("session_%Y%m%d_%H%M%S")
            self.notice = None
            self.session = {"name": name, "state": "starting", "message": "Starting recordings",
                            "error": None, "progress": None, "started": None, "stopped": None,
                            "switches": [], "stations": list(plan), "recordings": {}, "samples": {},
                            "markers": [], "flashes": [], "quality": self.quality, "cursor": self.cursor,
                            "sound": {i: list(self.stations[i]["sound"]) for i in plan}, "sounds": {}}
        self.notify()
        station_ids = list(plan)
        offsets, errors = self._parallel(self._measure, station_ids)
        results: dict[str, Any] = {}
        if not errors:
            results, errors = self._parallel(lambda i: self._launch(i, name, plan[i]), station_ids)
            if errors:
                # Stop what started, and also the stations that may have started
                # after their answer was lost, so nothing keeps recording.
                self._parallel(lambda i: self._stop_station(i, name, attempts=1), station_ids)
        if errors:
            message = " ; ".join(f"{self.stations[i]['name']}: {e}" for i, e in errors.items())
            with self._lock:
                self.session = None
            self.notify()
            raise StationsUnavailable(message, list(errors))
        with self._lock:
            started = clock.now()
            s = self.session
            if s is None:
                raise RuntimeError("The session was cancelled")
            for station_id, result in results.items():
                self._store_result(s, station_id, result)
                if not self.stations[station_id]["local"]:
                    s["samples"][station_id] = [offsets[station_id]]
            s.update(state="recording", started=started, message="Recording", switches=[[started, shown]],
                     numbered=list(sources))
            self.shown, self.shown_by = shown, "operator"
            for station_id in results:
                self.stations[station_id]["launched"] = time.monotonic()
            self._journal(s)
        self._lsl_marker(f"session_start:{name}")
        self._lsl_marker(f"switch:{self.label(shown)}")
        self.notify()
        return self.state()

    def switch(self, source: str | None, by: str = "operator") -> dict[str, Any]:
        with self._lock:
            target = self.resolve_source(source)
            s = self._recording_now()
            if s and target not in self._active_sources(s):
                raise ValueError(f"{self.label(target)} is not being recorded: include this screen first")
            if target == self.shown:
                return self.state()
            self._set_shown(s, target, by)
        if by != "director":
            self.director.note_manual_switch(target)
        self.notify()
        return self.state()

    def mark(self, label: str | None, source: str = "control room") -> dict[str, Any]:
        """Common event marker, stamped on the controller clock. It lands in
        session.json, the exports and the LSL marker stream."""
        text = " ".join(str(label or "").split())[:200] or "marker"
        with self._lock:
            s = self._recording_now()
            if not s:
                raise RuntimeError("Markers can only be added while recording")
            s["markers"].append({"t": clock.now(), "label": text, "source": str(source)[:80]})
            self._journal(s)
        self._lsl_marker(f"marker:{text}")
        self.notify()
        return self.state()

    def validate(self, count: int = 5, interval: float = 1.5) -> dict[str, Any]:
        """Flash every recorded station at the same time, several times. Each
        trigger instant is noted on the controller clock (middle of the round
        trip, with half the round trip as uncertainty). After the recording,
        ``validate.analyze`` finds the flashes in the videos and measures the
        real end-to-end alignment."""
        count = min(max(int(count), 1), 20)
        interval = min(max(float(interval), 0.5), 10.0)
        with self._lock:
            s = self._recording_now()
            if not s:
                raise RuntimeError("The synchronization test runs during a recording")
            if s.get("validating"):
                raise RuntimeError("A synchronization test is already running")
            s["validating"] = True
            station_ids = [i for i in s["stations"] if self._active(s, i)]

        def flash_one(station_id: str, index: int) -> dict[str, Any]:
            card = self.stations[station_id]
            sent = clock.now()
            if card["local"]:
                self.station.flash()
            else:
                self.peers.call(card["address"], "/api/validate/flash", {"duration": 0.25}, timeout=3)
            received = clock.now()
            return {"flash": index, "station": station_id, "t": (sent + received) / 2,
                    "uncertainty": (received - sent) / 2}

        def run() -> None:
            try:
                for index in range(count):
                    results, _ = self._parallel(lambda i, n=index: flash_one(i, n), station_ids)
                    with self._lock:
                        s["flashes"].extend(results.values())
                    self._lsl_marker(f"flash:{index + 1}")
                    self._stopped.wait(interval)
                self.notice = f"Synchronization test: {count} flashes sent, measured after the recording"
            finally:
                s["validating"] = False
                self._journal(s)
                self.notify()

        threading.Thread(target=run, name="validate", daemon=True).start()
        self.notify()
        return self.state()

    def _station_at(self, ip: str, port: int) -> str:
        for station_id in self.order:
            card = self.stations[station_id]
            if card["local"]:
                continue
            host, card_port = card["address"].rsplit(":", 1)
            if int(card_port) == int(port) and ip in (host, _resolve(host)):
                return station_id
        raise ValueError(f"{ip}:{port} is not a station of this control room")

    def mark_from(self, ip: str, port: int, label: str | None) -> dict[str, Any]:
        """A remote station adds a marker (for example its operator pressed M)."""
        return self.mark(label, source=self.stations[self._station_at(ip, port)]["name"])

    def switch_from(self, ip: str, port: int, monitor: int | None = None) -> dict[str, Any]:
        """A remote station asks to be shown in the video (one of its recorded screens)."""
        station_id = self._station_at(ip, port)
        return self.switch(source_id(station_id, monitor) if monitor is not None else station_id)

    def _stop_station(self, station_id: str, session: str | None = None,
                      attempts: int = STOP_ATTEMPTS) -> dict[str, Any]:
        card = self.stations[station_id]
        if card["local"]:
            return self.station.stop(session)
        # If the network drops, ask again: stopping happens only once on the station.
        for attempt in range(attempts):
            try:
                return self.peers.call(card["address"], "/api/recording/stop",
                                       {"session": session, "controller_port": self.station.port},
                                       timeout=STOP_TIMEOUT)
            except PeerError as exc:
                if not str(exc).startswith("unreachable") or attempt == attempts - 1:
                    raise
                time.sleep(2)
        raise PeerError("unreachable")

    def stop(self) -> dict[str, Any]:
        with self._lock:
            s = self.session
            if not s or s["state"] != "recording":
                return self._stop_orphans()
            s.update(state="stopping", stopped=clock.now(), message="Stopping recordings")
        self._lsl_marker(f"session_stop:{s['name']}")
        self.notify()
        with self._live:  # let a screen change in progress finish first
            pass
        results, errors = self._parallel(lambda i: self._stop_station(i, s["name"]), list(s["stations"]))
        with self._lock:
            for station_id, result in results.items():
                self._store_result(s, station_id, result)
                self.stations[station_id]["status"] = "ready"
            for station_id in list(errors):
                # A station that left earlier already gave its final files.
                if not self._active(s, station_id):
                    errors.pop(station_id)
        if errors:
            self.notice = ("Could not stop " + ", ".join(self.stations[i]["name"] for i in errors)
                           + ": it may still be recording, press the red button again once it is back")
        final_samples, _ = self._parallel(self._measure, [i for i in results if not self.stations[i]["local"]])
        for station_id, sample in final_samples.items():
            s["samples"].setdefault(station_id, []).append(sample)
        self._journal(s)
        threading.Thread(target=self._finalize, args=(s, errors), name="finalize", daemon=True).start()
        self.notify()
        return self.state()

    def interrupted(self) -> list[str]:
        """Sessions stopped without their final video: the controller stopped
        (crash, power cut) while recording. Their journal is enough to assemble them."""
        if not self.recordings.is_dir():
            return []
        return sorted(f.name for f in self.recordings.iterdir()
                      if (f / "session_journal.json").is_file() and not (f / "session.json").is_file())

    def recover(self, name: str) -> dict[str, Any]:
        """Assemble an interrupted session from its journal. Recordings that
        never got their end are completed from the file each station wrote
        when it stopped; a station still recording that session is stopped."""
        folder = self.recordings / name
        journal = json.loads((folder / "session_journal.json").read_text(encoding="utf-8"))
        if (folder / "session.json").is_file():
            raise RuntimeError("This session already has its final video")
        with self._lock:
            if self.session_active():
                raise RuntimeError("A session is already running")
            s = {"name": name, "state": "stopping", "message": "Assembling the interrupted session",
                 "error": None, "progress": None, "started": journal.get("started"),
                 "stopped": journal.get("stopped"), "switches": journal.get("switches") or [],
                 "stations": journal.get("stations") or [], "recordings": journal.get("recordings") or {},
                 "samples": journal.get("samples") or {}, "markers": journal.get("markers") or [],
                 "flashes": journal.get("flashes") or [], "quality": self.quality,
                 "sounds": journal.get("sounds") or {}}
            self.session = s
        self.notify()
        threading.Thread(target=self._recover, args=(s,), name="recover", daemon=True).start()
        return self.state()

    def _recover(self, s: dict[str, Any]) -> None:
        errors: dict[str, str] = {}
        for station_id in {e["station_id"] for e in s["recordings"].values() if e.get("t_end") is None}:
            card = self.stations.get(station_id)
            rec = (card or {}).get("recording") or {}
            if card and rec.get("running") and rec.get("session") == s["name"]:
                try:
                    self._store_result(s, station_id, self._stop_station(station_id, s["name"]))
                except (PeerError, OSError, RuntimeError) as exc:
                    log.warning("Could not stop %s: %s", station_id, exc)
        for rid, entry in [*s["recordings"].items(), *(s.get("sounds") or {}).items()]:
            if entry.get("t_end") is not None:
                continue
            try:
                entry.update(self._final_info(s["name"], entry))
            except (PeerError, OSError, ValueError, KeyError) as exc:
                errors[rid] = f"end of the recording unknown: {exc}"
        self._finalize(s, errors)
        if s["state"] == "done":
            self.notice = f"Interrupted session {s['name']} assembled"
            self.notify()

    def _final_info(self, session: str, entry: dict[str, Any]) -> dict[str, Any]:
        """The information a station wrote next to a recording when it stopped."""
        name = Path(entry["file"]).with_suffix(".json").name
        card = self.stations.get(entry["station_id"])
        if entry["station_id"] == LOCAL or (card and card["local"]):
            info = json.loads(Path(entry["path"]).with_suffix(".json").read_text(encoding="utf-8"))
        else:
            info = self.peers.call(entry["station_id"], f"/api/files/{session}/{name}", timeout=10)
        if not isinstance(info, dict) or info.get("t_end") is None:
            raise ValueError("the station has no end for this recording")
        keys = ("t0", "t_end", "frames", "repeated", "duration", "samples", "corrections", "error")
        return {k: info[k] for k in keys if k in info}

    def _stop_orphans(self) -> dict[str, Any]:
        """After a controller crash, stations may still be recording: stop them.
        Their files stay in their own recordings folder."""
        orphans = [i for i in self.order if self.stations[i]["status"] == "recording"]
        if not orphans:
            raise RuntimeError("No recording in progress")
        results, errors = self._parallel(self._stop_station, orphans)
        names = ", ".join(self.stations[i]["name"] for i in results)
        self.notice = f"Recordings stopped on {names}, without assembly"
        if errors:
            self.notice += " ; failed: " + " ; ".join(errors.values())
        self.notify()
        return self.state()

    def _collect_source(self, s: dict[str, Any], folder: Path, info: dict[str, Any],
                        taken: set[str]) -> dict[str, Any]:
        """Bring one recording into the session folder and place it on the
        controller clock."""
        station_id = info["station_id"]
        card = self.stations.get(station_id, {})
        is_local = card.get("local", station_id == LOCAL)
        offset, drift = fit_clock_offset([] if is_local else s["samples"].get(station_id, []))
        name = info.get("station") or card.get("name") or station_id
        path = self._bring(s, folder, info, taken)
        samples = s["samples"].get(station_id, [])
        logical = source_id(station_id, info["monitor"])
        return {
            "name": name, "label": self.label(logical), "station_id": station_id, "logical": logical,
            "address": card.get("address"), "file": path.name, "path": str(path),
            "t0": to_controller_time(info["t0"], offset), "t_end": to_controller_time(info["t_end"], offset),
            "t0_station": info["t0"], "t_end_station": info["t_end"],
            "offset_start": offset(info["t0"]), "offset_end": offset(info["t_end"]),
            "drift_ppm": round(drift * 1e6, 2), "clock_samples": len(samples),
            "best_round_trip_ms": round(min((x[1] for x in samples), default=0.0) * 1000, 2),
            "frames": info["frames"], "repeated": info["repeated"], "capture": info["capture"],
            "encoder": info["encoder"], "width": info["width"], "height": info["height"],
            "chroma": info.get("chroma", "420"), "monitor": info["monitor"], "error": info.get("error"),
        }

    def _bring(self, s: dict[str, Any], folder: Path, info: dict[str, Any], taken: set[str]) -> Path:
        """The file of a recording, in the session folder: fetched from its
        station when it was recorded on another PC."""
        station_id = info["station_id"]
        card = self.stations.get(station_id, {})
        name = info.get("station") or card.get("name") or station_id
        if card.get("local", station_id == LOCAL):
            path = Path(info["path"])
        else:
            stem, suffix = Path(info["file"]).stem, Path(info["file"]).suffix or ".mp4"
            file_name, n = f"{stem}{suffix}", 2
            while (folder / file_name).exists() or file_name in taken:
                file_name, n = f"{stem}_{n}{suffix}", n + 1
            s.update(state="downloading", progress=0.0, message=f"Fetching {info['file']} from {name}")

            def report(done: int, total: int) -> None:
                s["progress"] = done / total if total else None
                s["message"] = f"Fetching {info['file']} from {name}: {done / 1e6:.0f} MB"

            path = folder / file_name
            self.peers.download(card.get("address") or station_id, f"/api/files/{s['name']}/{info['file']}",
                                path, report)
        taken.add(path.name)
        return path

    def _collect_sound(self, s: dict[str, Any], folder: Path, info: dict[str, Any],
                       taken: set[str]) -> dict[str, Any]:
        """Bring one sound file into the session folder and place it on the
        controller clock, like the videos."""
        station_id = info["station_id"]
        card = self.stations.get(station_id, {})
        is_local = card.get("local", station_id == LOCAL)
        offset, drift = fit_clock_offset([] if is_local else s["samples"].get(station_id, []))
        path = self._bring(s, folder, info, taken)
        return {
            "name": info.get("station") or card.get("name") or station_id, "station_id": station_id,
            "source": info.get("source"), "device": info.get("device"), "file": path.name, "path": str(path),
            "t0": to_controller_time(info["t0"], offset), "t_end": to_controller_time(info["t_end"], offset),
            "t0_station": info["t0"], "t_end_station": info["t_end"], "drift_ppm": round(drift * 1e6, 2),
            "samples": int(info["samples"]), "rate": int(info.get("rate") or audio.RATE),
            "corrections": int(info.get("corrections") or 0), "error": info.get("error"),
        }

    def _finalize(self, s: dict[str, Any], errors: dict[str, str]) -> None:
        folder = self.recordings / s["name"]
        sources: dict[str, dict[str, Any]] = {}
        summary: dict[str, Any] = {"name": s["name"], "fps": FPS, "controller": self.station.name,
                                   "format": 2, "switches_raw": s["switches"], "markers_raw": s["markers"],
                                   "stopped": s.get("stopped"),
                                   "flashes_raw": s["flashes"], "clock_samples": s["samples"],
                                   "errors": errors, "status": "incomplete"}
        message = "Video ready: final.mp4"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            taken: set[str] = set()
            for rid, info in s["recordings"].items():
                if info.get("t_end") is None or info.get("t0") is None:
                    errors[rid] = "recording not stopped properly"
                    continue
                if not info.get("frames"):
                    continue
                try:
                    sources[rid] = self._collect_source(s, folder, info, taken)
                except (PeerError, OSError, KeyError, TypeError, ValueError) as exc:
                    # One missing video must not cancel the others.
                    errors[rid] = f"video not retrieved: {exc}"
            summary["sources"] = {i: {k: v for k, v in src.items() if k != "path"} for i, src in sources.items()}
            if not sources:
                raise RuntimeError("No video retrieved: " + " ; ".join(errors.values()))
            sounds: dict[str, dict[str, Any]] = {}
            for rid, info in (s.get("sounds") or {}).items():
                if info.get("t_end") is None or info.get("t0") is None:
                    errors[rid] = "sound not stopped properly"
                    continue
                if not info.get("samples"):
                    continue
                try:
                    sounds[rid] = self._collect_sound(s, folder, info, taken)
                except (PeerError, OSError, KeyError, TypeError, ValueError) as exc:
                    errors[rid] = f"sound not retrieved: {exc}"
            summary["sounds"] = {i: {k: v for k, v in x.items() if k != "path"} for i, x in sounds.items()}
            if not self.ffmpeg:
                raise RuntimeError("ffmpeg not found: the final video cannot be assembled")
            s.update(state="assembling", progress=0.0, message="Assembling the final video")
            cut_plan = compose.plan(sources, s["switches"], FPS, stop=s.get("stopped"))
            labels = {src["logical"]: src["label"] for src in sources.values()}
            summary.update(
                video_start=cut_plan["start"], video_end=cut_plan["end"], video_duration=cut_plan["frames"] / FPS,
                switches=[{"t": t, "seconds": round(max(0.0, t - cut_plan["start"]), 3), "source": i,
                           "station": split_source(i)[0], "name": labels.get(i, self.label(i))}
                          for t, i in s["switches"]],
                segments=[dict(seg, name=sources[seg["station"]]["label"]) for seg in cut_plan["segments"]],
                markers=[dict(m, seconds=round(max(0.0, m["t"] - cut_plan["start"]), 3)) for m in s["markers"]],
            )

            def report_assembly(fraction: float, message: str) -> None:
                s["progress"], s["message"] = fraction, message

            size = compose.output_size(sources)
            chroma = compose.chroma_of(sources)
            encoder = final_encoder(self.station.encoder.name, *size, chroma=chroma)
            summary["output"] = {"width": size[0], "height": size[1], "encoder": encoder[1],
                                 "quality": s.get("quality"), "chroma": chroma}
            compose.render(cut_plan, sources, folder / "final.mp4", self.ffmpeg, report_assembly,
                           encoder=encoder, size=size, chroma=chroma, sounds=list(sounds.values()))
            summary.update(status="done", final="final.mp4")
            if summary["flashes_raw"]:
                s.update(progress=None, message="Measuring synchronization from the flashes")
                try:
                    summary["validation"] = validate.analyze(summary, folder, self.ffmpeg)
                except (OSError, RuntimeError, ValueError, KeyError) as exc:
                    summary["validation"] = {"error": str(exc)}
            message = "Video ready: final.mp4"
            if errors:
                message += f" ({len(errors)} recording(s) missing, see session.json)"
        except Exception as exc:  # noqa: BLE001 - reported in the interface
            log.exception("Session finalization")
            summary["failure"] = str(exc)
            s.update(state="failed", error=str(exc), message="The final video could not be made")
        finally:
            # session.json is written even after a failure: `syncscreen compose`
            # can then rebuild the video once the problem is fixed.
            try:
                (folder / "session.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
                if summary["status"] == "done":
                    (folder / "session_journal.json").unlink(missing_ok=True)
                    self._write_extras(folder)
            except OSError:
                log.exception("Writing session.json")
            if summary["status"] == "done":
                # Only now: whoever waits for "done" finds every file in place.
                s.update(state="done", progress=1.0, message=message)
            self.notify()

    @staticmethod
    def _write_extras(folder: Path) -> None:
        """Edit lists for video editors and the synchronization report.
        They are conveniences: a failure here never spoils the session."""
        from syncscreen import export, report

        for name, make in (("exports", export.export_all), ("report", report.write_report)):
            try:
                make(folder)
            except Exception:  # noqa: BLE001 - optional outputs
                log.warning("Could not write the %s of %s", name, folder.name, exc_info=True)

    # --- state for the interface ------------------------------------------------

    def state(self) -> dict[str, Any]:
        with self._lock:
            live = self._recording_now()
            s = self.session
            stations = []
            for station_id in self.order:
                c = self.stations[station_id]
                in_session = bool(s and s["state"] in ACTIVE_STATES and station_id in s["stations"])
                stations.append({k: c[k] for k in ("id", "name", "address", "local", "monitors", "status", "error",
                                                   "encoder", "captures", "recording", "free_space", "version")}
                                | {"here": c["local"], "selected": list(c["selected"] or []),
                                   "sound": list(c["sound"]), "sound_devices": dict(c["sound_devices"]),
                                   "active": self._active(live, station_id), "in_session": in_session,
                                   "lost": list(c["lost"]),
                                   "offset_ms": round(c["offset"] * 1000, 1),
                                   "round_trip_ms": round(c["round_trip"] * 1000, 1)})
            shown = self.shown_source()
            recording = set(self._active_sources(live)) if live else set()
            listed = self._candidate_sources()
            if live is not None and live.get("numbered") is not None:
                # During a recording, every screen recorded so far keeps its
                # number, so the number keys always reach the same screen.
                for sid in self._active_sources(live):
                    if sid not in live["numbered"]:
                        live["numbered"].append(sid)
                listed = [sid for sid in live["numbered"] if split_source(sid)[0] in self.stations]
            sources = []
            for number, sid in enumerate(listed, start=1):
                station_id, monitor = split_source(sid)
                sources.append({"id": sid, "station": station_id, "monitor": monitor, "number": number,
                                "name": self.stations[station_id]["name"], "label": self.label(sid),
                                "recording": sid in recording})
            session = None
            if s:
                started = s["started"]
                session = {
                    "name": s["name"], "state": s["state"], "message": s["message"], "error": s["error"],
                    "progress": s["progress"],
                    "duration": round(((s["stopped"] or clock.now()) - started) if started else 0, 1),
                    "switches": [{"seconds": round(t - started, 1), "source": i, "name": self.label(i)}
                                 for t, i in s["switches"]] if started else [],
                    "markers": [{"seconds": round(m["t"] - started, 1), "label": m["label"], "source": m["source"]}
                                for m in s["markers"]] if started else [],
                    "recordings": len(s["recordings"]),
                    "validating": bool(s.get("validating")),
                    "flashes": len({f["flash"] for f in s["flashes"]}),
                }
            result = {"this_station": {"name": self.station.name, "ip": local_ip(), "port": self.station.port},
                      "controlled_by": self.station.controlled_by, "stations": stations, "sources": sources,
                      "shown": shown, "shown_by": self.shown_by, "session": session,
                      "notice": dict(self._notice) if self._notice else None, "host": self.host_state(),
                      "quality": self.quality, "qualities": list(QUALITIES), "cursor": self.cursor,
                      "director": self.director.state()}
        # Outside the lock: the scheduler may be asking the control room something.
        result["schedule"] = self.schedule_state()
        return result
