"""Optional host station (host.py): designation, guard, broadcast, keeper and relay."""
from __future__ import annotations

import json
import threading
import time
import types

import cv2
import numpy as np
import pytest

from conftest import KEY, FakePeers, wait_for
from syncscreen import auth
from syncscreen import host as host_mod
from syncscreen.capture import LocalStation
from syncscreen.control import StationsUnavailable
from syncscreen.host import SELF, HostGuard, HostKeeper, HostLink, RemoteRoom, broadcast
from syncscreen.network import PeerClient, PeerError

HOST = "10.0.0.9:5000"


# --- HostLink ----------------------------------------------------------------------------


def test_link_without_host():
    link = HostLink(None)
    assert link.address is None and link.describe() is None
    assert link.is_host is False and link.remote is None
    assert link.matches("10.0.0.9", 5000) is False


def test_link_this_station_is_host():
    link = HostLink(None)
    link.set(SELF, "PC-A")
    assert link.is_host and link.remote is None
    described = link.describe()
    assert described["self"] is True and described["address"] is None and described["name"] == "PC-A"
    assert described["since"] == pytest.approx(time.time(), abs=5)
    assert link.matches("127.0.0.1", 5000) is False


def test_link_other_host_is_saved_and_reloaded(tmp_path):
    path = tmp_path / "data" / "host.json"
    link = HostLink(path)
    link.set(HOST, "PC-HOST")
    assert link.remote == HOST and not link.is_host
    assert link.describe() == {"self": False, "address": HOST, "name": "PC-HOST", "since": link.since}
    assert json.loads(path.read_text(encoding="utf-8"))["address"] == HOST
    again = HostLink(path)
    assert (again.address, again.name, again.since) == (HOST, "PC-HOST", link.since)
    assert again.matches("10.0.0.9", 5000) and again.matches("10.0.0.9", "5000")
    assert not again.matches("10.0.0.9", 5001)
    assert not again.matches("10.0.0.8", 5000)
    assert not again.matches(None, 5000) and not again.matches("10.0.0.9", None)
    again.clear()
    assert again.describe() is None
    assert HostLink(path).address is None


@pytest.mark.parametrize("content", ["not json", "[1, 2]", '{"address": 5}', '{"name": "x"}'])
def test_link_ignores_bad_files(tmp_path, content):
    path = tmp_path / "host.json"
    path.write_text(content, encoding="utf-8")
    assert HostLink(path).address is None


def test_link_survives_a_file_it_cannot_write(tmp_path):
    folder = tmp_path / "host.json"
    folder.mkdir()  # a folder where the file should be
    link = HostLink(folder)
    link.set(SELF, "PC")
    assert link.is_host


# --- HostGuard ------------------------------------------------------------------------------


class _Room:
    def __init__(self):
        self.started = []
        self.quality = "native"

    def start(self, shown=None, exclude=None):
        self.started.append((shown, exclude))
        return {"ok": True}


def test_guard_leaves_scheduled_recordings_to_the_host():
    room, link = _Room(), HostLink(None)
    guard = HostGuard(room, link)
    assert guard.quality == "native"
    assert guard.start("local#1", ["x"]) == {"ok": True}
    link.set(SELF, "PC")
    assert guard.start() == {"ok": True}
    link.set(HOST, "PC-HOST")
    with pytest.raises(RuntimeError, match="managed by the host PC-HOST"):
        guard.start()
    assert room.started == [("local#1", ["x"]), (None, None)]


# --- broadcast ------------------------------------------------------------------------------


def test_broadcast_returns_the_failures():
    peers = FakePeers()

    def answer(address, path, data):
        if address == "10.0.0.3:5000":
            raise PeerError("unreachable (timed out)")
        return {"ok": True}

    peers.answers["/api/host/assign"] = answer
    failed = broadcast(peers, ["10.0.0.2:5000", "10.0.0.3:5000"], "/api/host/assign", {"port": 5000})
    assert failed == {"10.0.0.3:5000": "unreachable (timed out)"}
    assert sorted(peers.calls) == [("10.0.0.2:5000", "/api/host/assign", {"port": 5000}),
                                   ("10.0.0.3:5000", "/api/host/assign", {"port": 5000})]
    assert broadcast(peers, [], "/api/host/assign", {}) == {}


# --- HostKeeper -------------------------------------------------------------------------------


@pytest.fixture
def keeper(monkeypatch):
    peers = FakePeers()
    link = HostLink(None)
    link.set(SELF, "PC-HOST")
    now = [1000.0]
    monkeypatch.setattr(host_mod, "time", types.SimpleNamespace(monotonic=lambda: now[0], time=time.time))
    keeper = HostKeeper(link, peers, 5000, "PC-HOST", lambda: [])
    keeper.now = now
    return keeper


CARD = {"id": "10.0.0.2:5000", "name": "PC-B", "address": "10.0.0.2:5000", "local": False}


def test_keeper_tells_a_station_about_its_host(keeper):
    keeper.check(CARD, {"host": None})
    assert keeper.peers.calls == [("10.0.0.2:5000", "/api/host/assign", {"port": 5000, "name": "PC-HOST"})]
    keeper.now[0] += 5  # told less than 10 s ago: not again
    keeper.check(CARD, {"host": None})
    assert len(keeper.peers.calls) == 1
    keeper.now[0] += 6
    keeper.check(CARD, {})
    assert len(keeper.peers.calls) == 2


def test_keeper_does_nothing_when_not_host(keeper):
    keeper.link.clear()
    keeper.check(CARD, {"host": None})
    keeper.link.set(HOST, "OTHER")
    keeper.check(CARD, {"host": None})
    assert keeper.peers.calls == []


def test_keeper_skips_its_own_card(keeper):
    keeper.check({"id": "local", "name": "PC-HOST", "address": None, "local": True}, {"host": None})
    assert keeper.peers.calls == []


@pytest.mark.parametrize("known", [{"self": False, "address": "127.0.0.1:5000", "name": "OLD NAME"},
                                   {"self": False, "address": "10.0.0.50:5000", "name": "PC-HOST"}])
def test_keeper_station_already_managed_by_it(keeper, known):
    keeper.conflicts["10.0.0.2:5000"] = "old conflict"
    keeper.check(CARD, {"host": known})
    assert keeper.peers.calls == [] and keeper.conflicts == {}


@pytest.mark.parametrize(("known", "conflict"), [
    ({"self": True, "address": None, "name": "PC-B"}, "PC-B is itself a host"),
    ({"self": False, "address": "10.0.0.7:5000", "name": "PC-OTHER"}, "PC-B is managed by another host (PC-OTHER)"),
])
def test_keeper_reports_conflicts(keeper, known, conflict):
    keeper.check(CARD, {"host": known})
    assert keeper.peers.calls == []
    assert keeper.conflicts == {"10.0.0.2:5000": conflict}


def test_keeper_survives_an_unreachable_station(keeper):
    keeper.peers.answers["/api/host/assign"] = PeerError("unreachable (timed out)")
    keeper.check(CARD, {"host": None})
    assert len(keeper.peers.calls) == 1


# --- RemoteRoom with a fake network client ----------------------------------------------------


@pytest.fixture
def remote(tmp_path):
    station = LocalStation(tmp_path / "rec", None, name="PC-M", port=5000, synthetic=True)
    link = HostLink(None)
    room = RemoteRoom(link, FakePeers(), station)
    yield room
    room.close()


def host_state(**changes):
    state = {"this_station": {"name": "PC-HOST", "ip": "10.0.0.9", "port": 5000},
             "stations": [{"id": "local", "name": "PC-HOST", "address": None, "local": True},
                          {"id": "127.0.0.1:5000", "name": "PC-M", "address": "127.0.0.1:5000", "local": False},
                          {"id": "10.0.0.2:5000", "name": "PC-B", "address": "10.0.0.2:5000", "local": False}],
             "sources": [], "shown": "local#1", "session": None, "notice": None, "director": None}
    return state | changes


def test_remote_room_without_host(remote):
    with pytest.raises(RuntimeError, match="No host is designated"):
        remote.switch("local#1")
    state = remote.state()
    assert state["stations"] == [] and state["shown"] is None
    assert state["host"]["reachable"] is False and state["host"]["error"] == "connecting to the host"
    assert state["viewer"]["name"] == "PC-M" and state["viewer"]["port"] == 5000
    assert remote.session is None and remote.shown is None and remote.session_active() is False


@pytest.mark.parametrize(("call", "path", "data"), [
    (lambda r: r.start("local#2", ("10.0.0.2:5000",)), "/api/control/start",
     {"shown": "local#2", "exclude": ["10.0.0.2:5000"]}),
    (lambda r: r.start(), "/api/control/start", {"shown": None, "exclude": []}),
    (lambda r: r.stop(), "/api/control/stop", {}),
    (lambda r: r.switch("10.0.0.2:5000#2"), "/api/control/switch", {"source": "10.0.0.2:5000#2"}),
    (lambda r: r.mark("takeoff", source="voice"), "/api/control/marker",
     {"label": "takeoff", "source": "voice (PC-M)"}),
    (lambda r: r.validate(3, 2.0), "/api/control/validate", {"count": 3, "interval": 2.0}),
    (lambda r: r.add("10.0.0.5"), "/api/control/stations", {"address": "10.0.0.5"}),
    (lambda r: r.remove("10.0.0.5:5000"), "/api/control/stations/10.0.0.5:5000/remove", {}),
    (lambda r: r.remove("a b/c"), "/api/control/stations/a%20b%2Fc/remove", {}),
    (lambda r: r.set_monitors("local", ["1", 2]), "/api/control/stations/local/monitors", {"monitors": [1, 2]}),
    (lambda r: r.set_quality("1080p"), "/api/control/quality", {"quality": "1080p"}),
    (lambda r: r.set_cursor(False), "/api/control/cursor", {"cursor": False}),
    (lambda r: r.set_director("auto", min_on_air=5.0), "/api/control/director",
     {"mode": "auto", "settings": {"min_on_air": 5.0}}),
])
def test_remote_room_actions_go_to_the_host(remote, call, path, data):
    remote.link.set(HOST, "PC-HOST")
    remote.peers.answers[path] = host_state(shown="10.0.0.2:5000#1")
    result = call(remote)
    assert remote.peers.calls == [(HOST, path, data)]
    assert result["shown"] == "10.0.0.2:5000#1"
    assert result["host"] == {"self": False, "address": HOST, "name": "PC-HOST", "reachable": False,
                              "error": "connecting to the host"}
    assert [c["here"] for c in result["stations"]] == [False, True, False]


def test_remote_room_call_passes_other_answers_unchanged(remote):
    remote.link.set(HOST, "PC-HOST")
    remote.peers.answers["/api/schedule"] = {"entries": []}
    assert remote.call("/api/schedule") == {"entries": []}
    remote.peers.answers["/api/schedule/next"] = [1, 2]
    assert remote.call("/api/schedule/next") == [1, 2]


@pytest.mark.parametrize(("error", "kind", "message"), [
    (PeerError("PC-B: unreachable", 409, {"unavailable": ["10.0.0.2:5000"]}), StationsUnavailable, "PC-B"),
    (PeerError("A session is already running", 409, {"error": "A session is already running"}), RuntimeError,
     "already running"),
    (PeerError("unreachable (timed out)"), RuntimeError, "The host PC-HOST is unreachable: unreachable"),
    (PeerError("Unknown station", 400, {"error": "Unknown station"}), RuntimeError, "^Unknown station$"),
])
def test_remote_room_errors(remote, error, kind, message):
    remote.link.set(HOST, "PC-HOST")
    remote.peers.answers["/api/control/start"] = error
    with pytest.raises(kind, match=message) as caught:
        remote.start()
    assert not isinstance(caught.value, PeerError)
    if kind is StationsUnavailable:
        assert caught.value.ids == ["10.0.0.2:5000"]


def test_remote_room_reads_the_host_events(remote):
    remote.link.set(HOST, "PC-HOST")
    live = host_state(shown="10.0.0.2:5000#1", session={"name": "s1", "state": "recording"})
    lines = [b"event: state\n", b"data: " + json.dumps(live).encode() + b"\n", b"\n",
             b": heartbeat\n", b"event: other\n", b"data: {}\n", b"\n"]
    remote._read_events(iter(lines), HOST)
    state = remote.state()
    assert state["shown"] == "10.0.0.2:5000#1" and remote.shown == "10.0.0.2:5000#1"
    assert remote.session == {"name": "s1", "state": "recording"} and remote.session_active()
    assert [c["here"] for c in state["stations"]] == [False, True, False]
    # Events of an old host are not read.
    remote._read_events(iter([b"event: state\n", b'data: {"shown": "x"}\n', b"\n"]), "10.0.0.99:5000")
    assert remote.shown == "10.0.0.2:5000#1"


def test_remote_room_listens_to_the_host(remote):
    remote.peers.states = [host_state(shown="10.0.0.2:5000#2")]
    remote.link.set(HOST, "PC-HOST")
    remote.start_listening()
    assert wait_for(lambda: remote.state()["shown"] == "10.0.0.2:5000#2", 5)
    state = remote.state()
    assert state["host"]["reachable"] is True and state["host"]["error"] is None
    assert (HOST, "/api/events", None) in remote.peers.calls
    remote.link.clear()  # no host any more: the stream is dropped
    assert wait_for(lambda: remote.state()["host"]["error"] == "no host", 6)
    assert all(stream.closed for stream in remote.peers.streams)


def test_remote_room_reports_an_unreachable_host(remote):
    remote.peers.answers["/api/events"] = PeerError("unreachable (refused)")
    remote.link.set(HOST, "PC-HOST")
    remote.start_listening()
    assert wait_for(lambda: remote.state()["host"]["error"] == "unreachable (refused)", 5)
    assert remote.state()["host"]["reachable"] is False


def test_remote_room_decorate_leaves_other_values():
    room = RemoteRoom(HostLink(None), FakePeers(), types.SimpleNamespace(name="PC", port=5000, controlled_by=None))
    assert room.decorate([1, 2]) == [1, 2]
    assert room.decorate({"ok": True}) == {"ok": True}
    card = {"id": "x", "address": None}
    assert room.decorate({"stations": [card]})["stations"] == [{"id": "x", "address": None, "here": False}]


def _jpeg_shape(data):
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR).shape


def test_remote_room_previews(remote):
    remote.link.set(HOST, "PC-HOST")
    remote._latest = host_state()
    # This station: read here, without the host.
    assert _jpeg_shape(remote.preview("127.0.0.1:5000", 320, 2)) == (240, 320, 3)
    assert remote.peers.calls == []
    # Another station: asked to the host.
    remote.peers.answers["/api/control/stations/10.0.0.2:5000/preview"] = b"\xff\xd8image"
    assert remote.preview_source("10.0.0.2:5000#2", 320) == b"\xff\xd8image"
    assert remote.preview("10.0.0.2:5000", 200) == b"\xff\xd8image"
    assert [p for _, p, _ in remote.peers.calls] == [
        "/api/control/stations/10.0.0.2:5000/preview?width=320&monitor=2",
        "/api/control/stations/10.0.0.2:5000/preview?width=200"]
    remote.peers.answers["/api/control/stations/10.0.0.2:5000/preview"] = {"error": "no image"}
    with pytest.raises(RuntimeError, match="no image"):
        remote.preview("10.0.0.2:5000")


def test_remote_room_preview_streams(remote):
    remote.link.set(HOST, "PC-HOST")
    remote._latest = host_state()
    here = remote.preview_stream("127.0.0.1:5000", 320, 15, 1)
    assert next(here).startswith(b"--frame\r\nContent-Type: image/jpeg")
    here.close()
    relayed = list(remote.preview_stream("10.0.0.2:5000", 320, 5, 2))
    assert relayed == [b"--frame\r\n"]
    assert remote.peers.calls[-1] == (HOST, "/api/control/stations/10.0.0.2:5000/stream?width=320&fps=5&monitor=2",
                                      None)
    assert remote.peers.streams[-1].closed


def test_remote_room_relay_needs_a_host(remote):
    with pytest.raises(RuntimeError, match="No host"):
        remote.relay("/api/control/program")


# --- RemoteRoom against a fake host over HTTP -------------------------------------------------


class FakeHost:
    """A minimal host: an event stream and a few control routes, over real HTTP."""

    def __init__(self):
        from flask import Flask, Response, jsonify, request
        from werkzeug.serving import make_server

        self.received = []
        self.state = host_state(shown="local#1")
        self.closed = threading.Event()
        verifier = auth.Verifier(KEY)
        app = Flask("fake_host")

        def note(name):
            body = request.get_data()
            reason = verifier.verify(request.method, request.full_path.rstrip("?"), body, request.headers)
            self.received.append((name, json.loads(body or b"null"), reason))

        @app.get("/api/events")
        def events():
            note("events")

            def generate():
                yield "event: state\ndata: " + json.dumps(self.state) + "\n\n"
                while not self.closed.is_set():
                    time.sleep(0.1)
                    yield ": heartbeat\n\n"

            return Response(generate(), mimetype="text/event-stream")

        @app.post("/api/control/switch")
        def switch():
            note("switch")
            self.state = self.state | {"shown": request.get_json()["source"]}
            return jsonify(self.state)

        @app.post("/api/control/start")
        def start():
            note("start")
            return jsonify(error="PC-B: unreachable", unavailable=["10.0.0.2:5000"]), 409

        @app.post("/api/control/stop")
        def stop():
            note("stop")
            return jsonify(error="No recording in progress"), 400

        @app.get("/api/control/stations/<station_id>/preview")
        def preview(station_id):
            note("preview " + station_id)
            return Response(b"\xff\xd8from the host", mimetype="image/jpeg")

        self.server = make_server("127.0.0.1", 0, app, threaded=True)
        self.address = f"127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.closed.set()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake_host():
    host = FakeHost()
    yield host
    host.close()


def test_remote_room_relays_to_a_fake_host(tmp_path, fake_host):
    station = LocalStation(tmp_path / "rec", None, name="PC-M", port=5999, synthetic=True)
    link = HostLink(tmp_path / "host.json")
    link.set(fake_host.address, "FAKE-HOST")
    room = RemoteRoom(link, PeerClient(KEY), station)
    room.start_listening()
    try:
        assert wait_for(lambda: room.state()["shown"] == "local#1", 10)
        assert room.state()["host"]["reachable"] is True
        result = room.switch("10.0.0.2:5000#2")
        assert result["shown"] == "10.0.0.2:5000#2"
        assert result["host"]["name"] == "FAKE-HOST"
        with pytest.raises(StationsUnavailable) as caught:
            room.start()
        assert caught.value.ids == ["10.0.0.2:5000"]
        with pytest.raises(RuntimeError, match="^No recording in progress$"):
            room.stop()
        assert room.preview_source("10.0.0.2:5000#1", 320) == b"\xff\xd8from the host"
        names = [name for name, _, _ in fake_host.received]
        assert names[:1] == ["events"]
        assert {"switch", "start", "stop", "preview 10.0.0.2:5000"} <= set(names)
        # Every request reached the host signed with the shared key.
        assert all(reason is None for _, _, reason in fake_host.received)
        assert ("switch", {"source": "10.0.0.2:5000#2"}, None) in fake_host.received
    finally:
        room.close()
        link.clear()


def test_remote_room_with_a_host_that_went_away(tmp_path, fake_host):
    station = LocalStation(tmp_path / "rec", None, name="PC-M", port=5999, synthetic=True)
    link = HostLink(None)
    link.set(fake_host.address, "FAKE-HOST")
    fake_host.close()
    room = RemoteRoom(link, PeerClient(KEY), station)
    with pytest.raises(RuntimeError, match="The host FAKE-HOST is unreachable"):
        room.switch("local#1")
    room.start_listening()
    try:
        assert wait_for(lambda: "unreachable" in (room.state()["host"]["error"] or ""), 10)
    finally:
        room.close()
