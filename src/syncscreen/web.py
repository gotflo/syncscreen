"""HTTP API and web interface of a station.

Security:
- only loopback, private and VPN (100.64.0.0/10) addresses are accepted;
- every request from another station must be signed with the shared key,
  which itself never travels on the network (see ``auth``);
- the Host header must be localhost, this PC's name or an IP address, which
  blocks DNS rebinding from malicious web pages;
- state-changing requests must be JSON, which browsers cannot send
  cross-origin without a preflight that this server never approves;
- deleting or opening a folder is only allowed from this PC;
- a station managed by a host only takes recording orders from that host;
- strict security headers (CSP without inline scripts, no framing).

When another station is the host, the control endpoints of this station act
on the host's control room (see ``host.RemoteRoom``): every page shows the
same live state, and every action is carried out by the host.
"""
from __future__ import annotations

import base64
import binascii
import contextlib
import ipaddress
import json
import logging
import os
import re
import shutil
import socket
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from flask import Flask, Response, jsonify, render_template, request, send_from_directory
from werkzeug.exceptions import HTTPException

from syncscreen import PROTOCOL_VERSION, __version__, auth, clock, errors
from syncscreen.capture import FPS, LocalStation
from syncscreen.control import LOCAL, ControlRoom, StationsUnavailable, source_id, split_source
from syncscreen.host import SELF, HostKeeper, HostLink, RemoteRoom, broadcast
from syncscreen.network import PeerClient, PeerError, discover

log = logging.getLogger(__name__)

SAFE_NAME = re.compile(r"[\w\-][\w\-.]{0,120}")
# Seconds without news from the control room recording this PC before the
# recording may be stopped from elsewhere.
CONTROLLER_SILENCE = 10.0
# A voice command: about a minute of compressed audio, in base64.
VOICE_BODY_LIMIT = 17 * 1024 * 1024
VPN_RANGE = ipaddress.ip_network("100.64.0.0/10")  # carrier-grade NAT, used by Tailscale
MJPEG = "multipart/x-mixed-replace; boundary=frame"
CSP = ("default-src 'self'; img-src 'self' blob: data:; style-src 'self'; script-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


def _ip(text: str | None):
    try:
        return ipaddress.ip_address((text or "").split("%")[0])
    except ValueError:
        return None


def check_name(name: str | None) -> str:
    if not name or not SAFE_NAME.fullmatch(name) or ".." in name:
        raise ValueError("Invalid name")
    return name


def host_name(header: str | None) -> str:
    """Host header without its port, IPv6 brackets included: "[::1]:5000" gives "::1"."""
    text = (header or "").strip().lower()
    if text.startswith("["):
        return text[1:text.index("]")] if "]" in text else text
    return text.rsplit(":", 1)[0] if text.count(":") == 1 else text


def monitor_list(value: Any) -> list[int]:
    if not isinstance(value, list) or len(value) > 16:
        raise ValueError("monitors must be a list of screen numbers")
    return [int(m) for m in value]


class CurrentRoom:
    """The control room in charge right now: this station's own, or the host's."""

    def __init__(self, pick):
        self._pick = pick

    def __getattr__(self, name: str) -> Any:
        return getattr(self._pick(), name)


def create_app(station: LocalStation, room: ControlRoom, key: str, recordings: Path,
               link: HostLink | None = None, scheduler: Any = None) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
    app.config["JSON_SORT_KEYS"] = False
    hostname = socket.gethostname().lower()
    accepted_hosts = {"localhost", hostname, hostname + ".local"}
    peers = PeerClient(key)
    verifier = auth.Verifier(key)
    link = link or HostLink(None)
    remote = RemoteRoom(link, peers, station)
    remote.start_listening()
    keeper = HostKeeper(link, peers, station.port, station.name,
                        lambda: [c for c in room.stations.values() if not c["local"]])

    def host_state() -> dict[str, Any] | None:
        described = link.describe()
        if described and link.is_host:
            described["conflicts"] = sorted(keeper.conflicts.values())
        return described

    room.host_state = host_state
    if scheduler is not None:
        room.schedule_state = scheduler.state
    room.on_station_info = keeper.check
    station.host_info = link.describe

    def current() -> Any:
        return remote if link.remote else room

    shared_room = CurrentRoom(current)
    key_path = recordings.parent / "key.txt"
    # The PC recording this one: its name, and when it was last heard. A
    # recording whose control room has gone silent can be stopped from here.
    controller = {"name": None, "seen": 0.0}

    def controller_state() -> dict[str, Any] | None:
        owner = station.controlled_by
        if not owner:
            return None
        rec = station.recording_state()
        ago = time.monotonic() - controller["seen"]
        silent = ago > CONTROLLER_SILENCE
        return {"address": owner, "name": controller["name"] or owner, "silent": silent,
                "seen_ago": int(ago) if silent else 0, "monitors": rec.get("monitors") or [],
                "started": controller.get("started")}

    def page_state() -> dict[str, Any]:
        state = current().state()
        if isinstance(state, dict):
            state = dict(state, controller=controller_state(), key_path=str(key_path))
        return state

    def from_this_pc() -> bool:
        ip = _ip(request.remote_addr)
        return bool(ip and ip.is_loopback)

    def payload() -> dict[str, Any]:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def bounded(name: str, default: int, low: int, high: int) -> int:
        return min(max(request.args.get(name, default, type=int), low), high)

    def raw_path() -> str:
        raw = request.environ.get("RAW_URI") or request.environ.get("REQUEST_URI")
        if raw:
            return raw
        query = request.query_string.decode("latin-1")
        return request.path + (f"?{query}" if query else "")

    @app.before_request
    def guard():
        ip = _ip(request.remote_addr)
        if ip is None or not (ip.is_loopback or ip.is_private or ip.is_link_local or ip in VPN_RANGE):
            return jsonify(error="address outside the local network"), 403
        host = host_name(request.host)
        if host not in accepted_hosts and _ip(host) is None:
            return jsonify(error="host name refused"), 403
        if not from_this_pc():
            reason = verifier.verify(request.method, raw_path(), request.get_data(cache=True), request.headers)
            if reason:
                return jsonify(errors.body(reason)), 401
            owner = station.controlled_by
            if owner and owner.rsplit(":", 1)[0] == request.remote_addr:
                controller["seen"] = time.monotonic()
        if request.method == "POST" and not request.is_json:
            return jsonify(error="JSON expected"), 400
        return None

    @app.after_request
    def headers(response: Response) -> Response:
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.errorhandler(Exception)
    def on_error(exc: Exception):
        if isinstance(exc, HTTPException):
            return jsonify(error=exc.description, code=None, params={}), exc.code or 500
        if isinstance(exc, StationsUnavailable):
            names = [part.split(":", 1)[0].strip() for part in str(exc).split(" ; ")]
            return jsonify(error=str(exc), code="stations_unavailable", params={"names": ", ".join(names)},
                           unavailable=exc.ids), 409
        if isinstance(exc, LookupError):
            return jsonify(errors.body(str(exc))), 404
        if isinstance(exc, (ValueError, RuntimeError, PeerError)):
            return jsonify(errors.body(str(exc))), 400
        log.exception("Unexpected error")
        return jsonify(error="internal error, see the station log"), 500

    @app.get("/")
    def index():
        return render_template("index.html", version=__version__)

    @app.get("/program")
    def program_page():
        return render_template("program.html", version=__version__)

    @app.get("/flash")
    def flash_page():
        """Full-screen page for the synchronization test on real screens."""
        return render_template("flash.html", version=__version__)

    @app.get("/api/flash-events")
    def flash_events():
        return Response(station.flash_events(), mimetype="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @app.post("/api/validate/flash")
    def validate_flash():
        return jsonify(t=station.flash(float(payload().get("duration", 0.25))))

    # --- this station, as seen by the others ----------------------------------

    @app.get("/api/info")
    def info():
        return jsonify(station.info())

    @app.get("/api/clock")
    def read_clock():
        return jsonify(t=clock.now())

    @app.get("/api/proof")
    def prove():
        challenge = request.args.get("challenge", "")
        if not re.fullmatch(r"[0-9a-f]{16,128}", challenge):
            raise ValueError("Invalid challenge")
        return jsonify(proof=auth.proof(key, challenge))

    @app.get("/api/preview")
    def preview():
        monitor = request.args.get("monitor", type=int)
        return Response(station.preview(monitor, bounded("width", 640, 160, 1920)), mimetype="image/jpeg")

    @app.get("/api/stream")
    def stream():
        monitor = request.args.get("monitor", type=int)
        frames = station.preview_stream(monitor, bounded("width", 640, 160, 1280), bounded("fps", 10, 1, 15))
        return Response(frames, mimetype=MJPEG)

    def check_controller(port: Any) -> None:
        """A managed station only records for its host; a host records for itself."""
        if from_this_pc():
            return
        if link.is_host:
            raise RuntimeError(f"{station.name} is the host: recordings are started from its page")
        if link.remote and not link.matches(request.remote_addr, int(port or 0)):
            raise RuntimeError(f"{station.name} is managed by the host {link.name}: only it starts recordings here")

    @app.post("/api/recording/start")
    def recording_start():
        data = payload()
        session = check_name(data.get("session"))
        port = data.get("controller_port")
        check_controller(port)
        owner = f"{request.remote_addr}:{int(port)}" if port else None
        monitors = monitor_list(data.get("monitors") or [station.primary_monitor()])
        fps = min(max(int(data.get("fps") or FPS), 1), 60)
        quality = str(data.get("quality") or "native")
        sound = data.get("sound") if isinstance(data.get("sound"), list) else []
        cursor = data.get("cursor") is not False  # older controllers do not send it: shown
        result = station.start(session, monitors, fps, owner, quality=quality, sound=sound, cursor=cursor)
        name = data.get("controller_name")
        controller.update(name=str(name)[:64] if name else None, seen=time.monotonic(), started=clock.now())
        return jsonify(result)

    def check_session_owner() -> None:
        owner = station.controlled_by
        if owner and not from_this_pc() and owner.rsplit(":", 1)[0] != request.remote_addr:
            raise RuntimeError("Only the control room recording this station can change its screens")

    @app.post("/api/recording/add")
    def recording_add():
        data = payload()
        check_session_owner()
        return jsonify(station.add_monitor(check_name(data.get("session")), int(data.get("monitor", 0))))

    @app.post("/api/recording/remove")
    def recording_remove():
        data = payload()
        check_session_owner()
        return jsonify(station.remove_monitor(check_name(data.get("session")), int(data.get("monitor", 0))))

    @app.post("/api/recording/stop")
    def recording_stop():
        data = payload()
        session = data.get("session")
        if not from_this_pc():
            owner = station.controlled_by
            silent = time.monotonic() - controller["seen"] > CONTROLLER_SILENCE
            if owner is None:
                check_controller(data.get("controller_port"))
            elif owner.rsplit(":", 1)[0] != request.remote_addr and not silent:
                raise RuntimeError(f"{station.name} is recorded by {controller['name'] or owner}: "
                                   "only that control room stops it")
        return jsonify(station.stop(check_name(session) if session else None))

    @app.post("/api/key/open-folder")
    def key_open_folder():
        if not from_this_pc():
            raise RuntimeError("Only allowed from this station")
        opener = getattr(os, "startfile", None)
        if opener is None:
            raise RuntimeError("Opening a folder is only supported on Windows")
        opener(key_path.parent)
        return jsonify(ok=True, path=str(key_path))

    @app.get("/api/recording/state")
    def recording_state():
        return jsonify(station.recording_state())

    @app.get("/api/files/<session>/<file>")
    def file(session: str, file: str):
        return send_from_directory(recordings / check_name(session), check_name(file), as_attachment=True)

    @app.post("/api/show-this-pc")
    def show_this_pc():
        if not station.controlled_by:
            raise RuntimeError("No control room is driving this station right now")
        monitor = payload().get("monitor")
        data = {"port": station.port} | ({"monitor": int(monitor)} if monitor is not None else {})
        return jsonify(peers.call(station.controlled_by, "/api/control/switch-from", data, timeout=5))

    # --- control room ---------------------------------------------------------------

    @app.get("/api/control")
    def control_state():
        return jsonify(page_state())

    @app.get("/api/events")
    def events():
        """Real-time state push (Server-Sent Events). Actions such as a switch
        wake the stream at once; slower changes (timers, progress, station
        health) are picked up every half second. A heartbeat is sent at least
        every 5 seconds so the page can tell a dead link from a quiet one.
        On a station managed by a host, the host's state is passed on."""

        def generate() -> Iterator[str]:
            last = None
            last_sent = 0.0
            version = -1
            while True:
                active = current()
                state = json.dumps(page_state(), separators=(",", ":"))
                if state != last:
                    yield f"event: state\ndata: {state}\n\n"
                    last, last_sent = state, time.monotonic()
                elif time.monotonic() - last_sent > 5:
                    yield ": heartbeat\n\n"
                    last_sent = time.monotonic()
                version = active.wait_change(version, 0.5)

        return Response(generate(), mimetype="text/event-stream",
                        headers={"X-Accel-Buffering": "no"})

    @app.post("/api/control/stations")
    def control_add():
        result = current().add(payload().get("address"))
        if link.is_host and isinstance(result, dict) and result.get("address"):
            broadcast(peers, [result["address"]], "/api/host/assign", {"port": station.port, "name": station.name})
        return jsonify(page_state())

    @app.post("/api/control/stations/<station_id>/remove")
    def control_remove(station_id: str):
        current().remove(station_id)
        return jsonify(page_state())

    @app.post("/api/control/stations/<station_id>/monitors")
    def control_monitors(station_id: str):
        return jsonify(current().set_monitors(station_id, monitor_list(payload().get("monitors"))))

    @app.post("/api/control/stations/<station_id>/sound")
    def control_sound(station_id: str):
        sources = payload().get("sound")
        return jsonify(current().set_sound(station_id, sources if isinstance(sources, list) else []))

    @app.get("/api/control/stations/<station_id>/preview")
    def control_preview(station_id: str):
        monitor = request.args.get("monitor", type=int)
        image = current().preview(station_id, bounded("width", 480, 160, 1920), monitor)
        return Response(image, mimetype="image/jpeg")

    @app.get("/api/control/stations/<station_id>/stream")
    def control_stream(station_id: str):
        monitor = request.args.get("monitor", type=int)
        frames = current().preview_stream(station_id, bounded("width", 640, 160, 1280), bounded("fps", 10, 1, 15),
                                          monitor)
        return Response(frames, mimetype=MJPEG)

    @app.get("/api/control/program")
    def control_program():
        """Live program output: always the screen currently shown in the video.
        It follows switches in real time, so it can feed a second screen or OBS."""
        width = bounded("width", 1280, 320, 1920)
        fps = bounded("fps", 15, 1, 25)
        if link.remote:
            return Response(remote.relay(f"/api/control/program?width={width}&fps={fps}"), mimetype=MJPEG)

        def generate() -> Iterator[bytes]:
            period = 1.0 / fps
            while True:
                started = time.perf_counter()
                try:
                    shown = room.shown_source()
                    if shown is None:
                        raise ValueError("nothing to show")
                    jpeg = room.preview_source(shown, width)
                except (PeerError, ValueError, RuntimeError, OSError):
                    time.sleep(0.5)
                    continue
                yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                       + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
                time.sleep(max(0.0, period - (time.perf_counter() - started)))

        return Response(generate(), mimetype=MJPEG)

    @app.get("/api/control/discover")
    def control_discover():
        known = {c.get("address") for c in current().state().get("stations", [])}
        mine = auth.key_hint(key)
        found = []
        for item in discover(station.port):
            if item["address"] in known:
                continue
            hint = item.pop("key_hint", "")
            found.append(dict(item, key_ok=(hint == mine) if hint else None))
        return jsonify(found)

    @app.post("/api/control/start")
    def control_start():
        data = payload()
        exclude = data.get("exclude") or []
        if not isinstance(exclude, list):
            raise ValueError("exclude must be a list")
        shown = data.get("shown")
        return jsonify(current().start(str(shown) if shown else None, [str(x) for x in exclude]))

    @app.post("/api/control/switch")
    def control_switch():
        data = payload()
        return jsonify(current().switch(data.get("source") or data.get("station")))

    @app.post("/api/control/switch-from")
    def control_switch_from():
        data = payload()
        monitor = data.get("monitor")
        return jsonify(room.switch_from(request.remote_addr or "", int(data.get("port", 0)),
                                        int(monitor) if monitor is not None else None))

    @app.post("/api/control/stop")
    def control_stop():
        return jsonify(current().stop())

    @app.post("/api/control/validate")
    def control_validate():
        data = payload()
        return jsonify(current().validate(int(data.get("count", 5)), float(data.get("interval", 1.5))))

    @app.post("/api/control/marker")
    def control_marker():
        data = payload()
        return jsonify(current().mark(data.get("label"), source=str(data.get("source") or "control room")))

    @app.post("/api/control/marker-from")
    def control_marker_from():
        data = payload()
        return jsonify(room.mark_from(request.remote_addr or "", int(data.get("port", 0)), data.get("label")))

    @app.post("/api/control/quality")
    def control_quality():
        return jsonify(current().set_quality(str(payload().get("quality") or "")))

    @app.post("/api/control/cursor")
    def control_cursor():
        return jsonify(current().set_cursor(payload().get("cursor")))

    @app.post("/api/control/director")
    def control_director():
        data = payload()
        settings = data.get("settings") or {}
        if not isinstance(settings, dict):
            raise ValueError("settings must be an object")
        mode = data.get("mode")
        return jsonify(current().set_director(str(mode) if mode else None,
                                              **{str(k): float(v) for k, v in settings.items()}))

    @app.post("/api/mark-here")
    def mark_here():
        """From this station's own page: add a marker in the control room driving it."""
        if not station.controlled_by:
            raise RuntimeError("No control room is driving this station right now")
        return jsonify(peers.call(station.controlled_by, "/api/control/marker-from",
                                  {"port": station.port, "label": payload().get("label")}, timeout=5))

    # --- scheduled recordings (kept by the host when there is one) -------------------

    def planner() -> Any:
        if scheduler is None:
            raise RuntimeError("Scheduling is not available on this station")
        return scheduler

    def on_host(path: str, data: Any = None) -> Any:
        return remote.call(path, data, timeout=15)

    @app.get("/api/schedule")
    def schedule_state():
        return jsonify(on_host("/api/schedule") if link.remote else planner().state())

    @app.get("/api/schedule/next")
    def schedule_next():
        limit = bounded("limit", 5, 1, 50)
        return jsonify(on_host(f"/api/schedule/next?limit={limit}") if link.remote else planner().next_runs(limit))

    @app.post("/api/schedule")
    def schedule_add():
        if link.remote:
            return jsonify(on_host("/api/schedule", payload()))
        planner().add(payload())
        return jsonify(planner().state())

    @app.post("/api/schedule/<entry_id>")
    def schedule_update(entry_id: str):
        if link.remote:
            return jsonify(on_host(f"/api/schedule/{check_name(entry_id)}", payload()))
        planner().update(check_name(entry_id), payload())
        return jsonify(planner().state())

    @app.post("/api/schedule/<entry_id>/remove")
    def schedule_remove(entry_id: str):
        if link.remote:
            return jsonify(on_host(f"/api/schedule/{check_name(entry_id)}/remove", {}))
        planner().remove(check_name(entry_id))
        return jsonify(planner().state())

    # --- host -----------------------------------------------------------------------

    def other_stations() -> list[str]:
        return [c["address"] for c in room.stations.values() if not c["local"] and c["address"]]

    def become_host() -> None:
        if room.session_active():
            raise RuntimeError("Not possible while this station is recording a session")
        link.set(SELF, station.name)
        keeper.reset()
        failed = broadcast(peers, other_stations(), "/api/host/assign", {"port": station.port, "name": station.name})
        if failed:
            room.notice = ("Host set, but not yet known by " + ", ".join(failed)
                           + ": they will be told as soon as they answer")
        elif (room.notice or "").startswith("Host set"):
            room.notice = None
        room.notify()
        remote.notify()

    def remote_only(data: dict[str, Any]) -> str:
        if from_this_pc():
            raise RuntimeError("Only another station can send this")
        return f"{request.remote_addr}:{int(data.get('port') or 0)}"

    @app.get("/api/host")
    def host_get():
        return jsonify(host=host_state())

    @app.post("/api/host/designate")
    def host_designate():
        """Make a station the host: this one ("local") or one of the control room."""
        target = str(payload().get("station") or LOCAL)
        if link.remote:
            return jsonify(remote.call("/api/host/designate", {"station": target}, timeout=90))
        if target in (LOCAL, SELF):
            become_host()
            return jsonify(room.state())
        card = room.stations.get(target)
        if card is None or card["local"]:
            raise ValueError("Unknown station")
        if room.session_active():
            raise RuntimeError("Not possible during a recording")
        others = [{"address": c["address"], "selected": list(c["selected"] or [])}
                  for c in room.stations.values()
                  if not c["local"] and c["address"] and c["address"] != card["address"]]
        peers.call(card["address"], "/api/host/become", {
            "port": station.port, "name": station.name, "stations": others, "you": card["address"],
            "caller_selected": list(room.stations[LOCAL]["selected"] or []),
            "your_selected": list(card["selected"] or []), "quality": room.quality, "cursor": room.cursor,
            "director": (room.director.state() or {}).get("mode"), "shown": room.shown_source(),
        }, timeout=90)
        return jsonify(page_state())

    @app.post("/api/host/become")
    def host_become():
        """Asked by another station: become the host of its control room."""
        data = payload()
        caller = remote_only(data)
        entries = data.get("stations") or []
        if not isinstance(entries, list):
            raise ValueError("stations must be a list")
        # The screens chosen on the caller's page follow (older versions send bare addresses).
        wanted: dict[str, Any] = {caller: data.get("caller_selected")}
        for entry in entries[:32]:
            address = entry.get("address") if isinstance(entry, dict) else entry
            if address:
                wanted[str(address)] = entry.get("selected") if isinstance(entry, dict) else None
        problems = []
        for address, selected in wanted.items():
            try:
                card = room.add(address)
                if isinstance(selected, list) and selected:
                    room.set_monitors(card["id"], monitor_list(selected))
            except (PeerError, ValueError, RuntimeError) as exc:
                if "address of this station" not in str(exc):
                    problems.append(f"{address}: {exc}")
        mine = data.get("your_selected")
        with contextlib.suppress(ValueError, RuntimeError):
            if isinstance(mine, list) and mine:
                room.set_monitors(LOCAL, monitor_list(mine))
            if data.get("quality"):
                room.set_quality(str(data["quality"]))
            if isinstance(data.get("cursor"), bool):
                room.set_cursor(data["cursor"])
            if data.get("director"):
                room.set_director(str(data["director"]))
            shown = str(data.get("shown") or "")
            if shown:
                where, monitor = split_source(shown)
                where = {LOCAL: caller, str(data.get("you") or ""): LOCAL}.get(where, where)
                room.switch(source_id(where, monitor) if monitor is not None else where)
        become_host()
        if problems:
            room.notice = "Host set; some stations were not added: " + " ; ".join(problems)
        return jsonify(ok=True)

    @app.post("/api/host/assign")
    def host_assign():
        """Sent by the host: from now on it manages this station."""
        data = payload()
        address = remote_only(data)
        if room.session_active():
            raise RuntimeError(f"{station.name} is driving a recording: stop it before handing over to a host")
        if link.released_by(request.remote_addr, int(data.get("port") or 0)):
            name = link.released.get("name") or address
            if not (room.notice or "").startswith("The former host"):
                room.notice = f"The former host {name} is back: designate it again from its card to take it back"
                room.notify()
            raise RuntimeError(f"{station.name} released the host {name}: designate it again from this PC")
        link.set(address, str(data.get("name") or address)[:80])
        remote.start_listening()
        remote.notify()
        room.notify()
        return jsonify(ok=True)

    @app.post("/api/host/release")
    def host_release():
        """No host any more: every station drives recordings again."""
        if link.remote:
            if not from_this_pc() and not link.matches(request.remote_addr, int(payload().get("port") or 0)):
                raise RuntimeError("Only the host or this station's page can release the host")
            try:
                remote.call("/api/host/release", {"port": station.port}, timeout=15)
                link.clear()
            except (RuntimeError, PeerError) as exc:
                room.notice = f"The host was released on this PC only: {exc}"
                host = link.remote
                members = [c.get("address") for c in remote.state().get("stations", [])
                           if c.get("address") and c.get("address") != host and not c.get("here")]
                link.clear(unreachable=True)
                # The other PCs of that host are told too; each one checks
                # that the host is really gone before it lets go.
                broadcast(peers, [str(a) for a in members], "/api/host/orphan", {"host": host}, timeout=8)
        elif link.is_host:
            if room.session_active():
                raise RuntimeError("Not possible during a recording")
            broadcast(peers, other_stations(), "/api/host/unassign", {"port": station.port})
            link.clear()
        else:
            raise RuntimeError("No host is designated")
        room.notify()
        remote.notify()
        return jsonify(room.state())

    @app.post("/api/host/orphan")
    def host_orphan():
        """Sent by another PC of the same host, which found the host gone."""
        data = payload()
        remote_only(data)
        host = str(data.get("host") or "")
        if not host or link.remote != host:
            return jsonify(ok=False)
        try:
            peers.call(host, "/api/version", timeout=3)
            return jsonify(ok=False)  # the host answers here: keep it
        except PeerError:
            pass
        room.notice = f"The host was released on this PC only: {link.name or host} is unreachable"
        link.clear(unreachable=True)
        room.notify()
        remote.notify()
        return jsonify(ok=True)

    @app.post("/api/host/unassign")
    def host_unassign():
        data = payload()
        remote_only(data)
        if link.matches(request.remote_addr, int(data.get("port") or 0)):
            link.clear()
            room.notify()
            remote.notify()
            return jsonify(ok=True)
        return jsonify(ok=False)

    # --- sessions on this station -----------------------------------------------------

    @app.get("/api/sessions")
    def sessions():
        items = []
        if recordings.exists():
            for folder in sorted(recordings.iterdir(), reverse=True):
                if not folder.is_dir() or not SAFE_NAME.fullmatch(folder.name):
                    continue
                files = [{"name": f.name, "size": f.stat().st_size}
                         for f in sorted([*folder.glob("*.mp4"), *folder.glob("*.flac")],
                                         key=lambda f: f.name.lower())]
                exports = [f.name for f in sorted(folder.glob("session.*")) if f.suffix in (".edl", ".otio", ".fcpxml")]
                interrupted = (folder / "session_journal.json").is_file() and not (folder / "session.json").is_file()
                if files or interrupted:
                    items.append({"name": folder.name, "files": files, "final": (folder / "final.mp4").exists(),
                                  "report": (folder / "sync_report.html").exists(), "exports": exports,
                                  "interrupted": interrupted})
        return jsonify(items)

    @app.get("/sessions/<session>/report")
    def session_report(session: str):
        """The synchronization report of a session, shown in the browser. It
        is a static page with its own style and no script."""
        response = send_from_directory(recordings / check_name(session), "sync_report.html")
        response.headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'unsafe-inline'; "
                                                       "img-src data:; frame-ancestors 'none'")
        return response

    @app.post("/api/sessions/<session>/recover")
    def session_recover(session: str):
        """Assemble a session whose control room stopped while recording (it was this PC)."""
        name = check_name(session)
        if name not in room.interrupted():
            raise ValueError("This session was not interrupted")
        return jsonify(room.recover(name))

    @app.post("/api/sessions/<session>/rebuild-extras")
    def session_extras(session: str):
        """Write again the edit lists and the report (for example after `syncscreen compose`)."""
        folder = recordings / check_name(session)
        if not (folder / "session.json").is_file():
            raise ValueError("This session has no session.json")
        ControlRoom._write_extras(folder)
        return jsonify(ok=True)

    @app.post("/api/sessions/<session>/open")
    def session_open(session: str):
        if not from_this_pc():
            raise RuntimeError("Only allowed from this station")
        opener = getattr(os, "startfile", None)
        if opener is None:
            raise RuntimeError("Opening a folder is only supported on Windows")
        opener(recordings / check_name(session))
        return jsonify(ok=True)

    @app.post("/api/sessions/<session>/delete")
    def session_delete(session: str):
        if not from_this_pc():
            raise RuntimeError("Only allowed from this station")
        check_name(session)
        if room.session and room.session["name"] == session and room.session_active():
            raise RuntimeError("This session is running")
        if station.recording() and station.session == session:
            raise RuntimeError("This station is still recording this session")
        shutil.rmtree(recordings / session)
        return jsonify(ok=True)

    @app.get("/api/version")
    def version():
        return jsonify(version=__version__, protocol=PROTOCOL_VERSION)

    # --- assistant (this PC only) --------------------------------------------------------

    assistant_holder: dict[str, Any] = {}

    def get_assistant():
        if not from_this_pc():
            raise RuntimeError("The assistant can only be used from this station")
        if "assistant" not in assistant_holder:
            from syncscreen.assistant import Assistant

            assistant_holder["assistant"] = Assistant(shared_room, scheduler=scheduler)
        return assistant_holder["assistant"]

    def answer(run: Callable[[], Any]):
        """Run an assistant call; a missing model or voice gives 503 with what to install."""
        from syncscreen.assistant import AssistantUnavailable

        try:
            return jsonify(run())
        except AssistantUnavailable as exc:
            return jsonify(error=str(exc), code="assistant_unavailable", params={}), 503
        except ImportError as exc:  # pragma: no cover - optional dependency
            return jsonify(error=str(exc), code="assistant_unavailable", params={}), 503
        except Exception as exc:  # noqa: BLE001 - provider errors are shown to the user as is
            name = type(exc).__name__
            if name == "AuthenticationError" or "credentials" in str(exc).lower():
                return jsonify(error="Online model credentials missing: set ANTHROPIC_API_KEY, "
                                     "then restart SyncScreen", code="assistant_unavailable", params={}), 503
            if name in ("APIConnectionError", "APITimeoutError", "ConnectError", "ReadTimeout"):
                return jsonify(error="The model is unreachable: check that it is running",
                               code="assistant_unavailable", params={}), 503
            if name == "RateLimitError":
                return jsonify(error="The online model is busy: try again in a moment",
                               code="assistant_unavailable", params={}), 503
            if isinstance(exc, (ValueError, RuntimeError, PeerError)):
                raise
            log.exception("Assistant")
            return jsonify(error=f"Assistant error: {name}", code=None, params={}), 500

    def language() -> str | None:
        lang = payload().get("language")
        return str(lang)[:8] if lang else None

    @app.post("/api/assistant")
    def assistant_ask():
        get_setup().ensure_running()
        return answer(lambda: get_assistant().ask(str(payload().get("message", "")), language()))

    @app.post("/api/assistant/confirm")
    def assistant_confirm():
        return answer(lambda: get_assistant().confirm(bool(payload().get("answer")), language()))

    @app.get("/api/assistant/status")
    def assistant_status():
        get_setup().ensure_running()  # Ollama installed but stopped: start it
        return jsonify(get_assistant().status())

    @app.get("/api/assistant/tools")
    def assistant_tools():
        return jsonify(tools=get_assistant().tool_specs())

    @app.post("/api/assistant/tool")
    def assistant_tool():
        """One tool for an agent running on this PC (the MCP server, LangChain)."""
        data = payload()
        return jsonify(get_assistant().call_tool(str(data.get("name") or ""), data.get("arguments")))

    @app.post("/api/assistant/voice")
    def assistant_voice():
        """A voice command recorded by the page: transcribed on this PC, then asked."""
        from syncscreen.ai import voice

        get_assistant()  # this PC only, checked before the body is read
        request.max_content_length = VOICE_BODY_LIMIT
        data = payload()
        try:
            audio = base64.b64decode(str(data.get("audio") or ""), validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("The audio must be base64") from None
        if not audio:
            raise ValueError("No audio received")
        if data.get("ask", True):
            return answer(lambda: get_assistant().ask_audio(audio, language()))
        return answer(lambda: {"transcript": voice.transcribe(audio, language())})

    setup_holder: dict[str, Any] = {}

    def model_ready() -> None:
        """Called from the setup thread, outside any request: the assistant
        looks for its model again, if it was already created."""
        if "assistant" in assistant_holder:
            assistant_holder["assistant"].redetect()

    def get_setup():
        get_assistant()  # this PC only
        if "setup" not in setup_holder:
            from syncscreen.ai.setup import Setup

            setup_holder["setup"] = Setup(on_ready=model_ready)
        return setup_holder["setup"]

    @app.get("/api/assistant/setup")
    def assistant_setup_state():
        """Local AI on this PC: Ollama, installed models, the model suited to this PC."""
        return jsonify(get_setup().status())

    @app.post("/api/assistant/setup")
    def assistant_setup():
        """Install the local AI: Ollama if missing, then the model (in the background)."""
        model = payload().get("model")
        return jsonify(get_setup().install(str(model) if model else None))

    @app.post("/api/assistant/reset")
    def assistant_reset():
        get_assistant().reset()
        return jsonify(ok=True)

    return app
