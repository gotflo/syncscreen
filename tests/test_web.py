"""HTTP API and web interface (web.py), through the Flask test client."""
from __future__ import annotations

import os
import re

import pytest

from conftest import KEY, OTHER_KEY, build_web_env, json_body, signed, station_info, wait_for, wait_ready
from syncscreen import PROTOCOL_VERSION, __version__, auth
from syncscreen.host import SELF, HostLink
from syncscreen.network import PeerError
from syncscreen.web import check_name, host_name, monitor_list

LOCAL = {"REMOTE_ADDR": "127.0.0.1"}
LAN = {"REMOTE_ADDR": "192.168.1.50"}
PUBLIC = {"REMOTE_ADDR": "8.8.8.8"}
TAILSCALE = {"REMOTE_ADDR": "100.64.1.2"}
CHALLENGE = "0123456789abcdef0123456789abcdef"


def get(env, path, remote=LOCAL, key=None, **kwargs):
    headers = dict(kwargs.pop("headers", {}))
    if key:
        headers.update(signed("GET", path, b"", key))
    return env.client.get(path, environ_base=remote, headers=headers, **kwargs)


def post(env, path, data=None, remote=LOCAL, key=None, **kwargs):
    body = json_body({} if data is None else data)
    headers = dict(kwargs.pop("headers", {}))
    if key:
        headers.update(signed("POST", path, body, key))
    return env.client.post(path, data=body, content_type="application/json", environ_base=remote,
                           headers=headers, **kwargs)


# --- access from this PC -------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api/info", "/api/control", "/api/version", "/api/clock",
                                  "/api/recording/state", "/api/sessions"])
def test_local_requests_need_no_signature(web_env, path):
    assert get(web_env, path).status_code == 200


def test_version_endpoint(web_env):
    assert get(web_env, "/api/version").get_json() == {"version": __version__, "protocol": PROTOCOL_VERSION}


def test_info_endpoint(web_env):
    info = get(web_env, "/api/info").get_json()
    assert info["name"] == "PC-TEST" and info["protocol"] == PROTOCOL_VERSION
    assert info["monitors"][0]["index"] == 1


def test_control_state_endpoint(web_env):
    wait_ready(web_env.room)
    state = get(web_env, "/api/control").get_json()
    assert state["shown"] == "local#1" and state["session"] is None
    assert [s["id"] for s in state["stations"]] == ["local"]
    assert [s["id"] for s in state["sources"]] == ["local#1"]
    assert state["stations"][0]["selected"] == [1] and len(state["stations"][0]["monitors"]) == 2
    assert state["quality"] == "native" and state["qualities"] == ["native", "max", "1080p"]
    assert state["director"]["mode"] in ("off", "suggest", "auto") and state["host"] is None


def test_ipv6_loopback_is_local(web_env):
    assert get(web_env, "/api/info", remote={"REMOTE_ADDR": "::1"}).status_code == 200


# --- access from other stations ------------------------------------------------------------


def test_lan_without_signature_refused(web_env):
    response = get(web_env, "/api/info", remote=LAN)
    assert response.status_code == 401
    assert response.get_json()["error"] == "missing signature"


@pytest.mark.parametrize("path", ["/api/info", "/api/version", "/api/control"])
def test_lan_with_signature_accepted(web_env, path):
    assert get(web_env, path, remote=LAN, key=KEY).status_code == 200


def test_lan_signature_covers_query_string(web_env):
    path = f"/api/proof?challenge={CHALLENGE}"
    response = get(web_env, path, remote=LAN, key=KEY)
    assert response.status_code == 200
    # Signed for another query: refused.
    headers = signed("GET", "/api/proof?challenge=" + "f" * 32)
    response = web_env.client.get(path, environ_base=LAN, headers=headers)
    assert response.status_code == 401


def test_lan_with_other_key_refused(web_env):
    response = get(web_env, "/api/info", remote=LAN, key=OTHER_KEY)
    assert response.status_code == 401
    assert "key" in response.get_json()["error"]


def test_lan_replayed_request_refused(web_env):
    headers = signed("GET", "/api/info")
    assert web_env.client.get("/api/info", environ_base=LAN, headers=headers).status_code == 200
    replay = web_env.client.get("/api/info", environ_base=LAN, headers=headers)
    assert replay.status_code == 401 and replay.get_json()["error"] == "replayed request"


def test_lan_signed_post(web_env):
    response = post(web_env, "/api/control/switch", {"station": "local"}, remote=LAN, key=KEY)
    assert response.status_code == 200
    # The same headers with another body: refused.
    body = json_body({"station": "local"})
    headers = signed("POST", "/api/control/switch", body)
    response = web_env.client.post("/api/control/switch", data=json_body({"station": "other"}),
                                   content_type="application/json", environ_base=LAN, headers=headers)
    assert response.status_code == 401


def test_public_address_refused(web_env):
    assert get(web_env, "/api/info", remote=PUBLIC).status_code == 403
    assert get(web_env, "/api/info", remote=PUBLIC, key=KEY).status_code == 403


@pytest.mark.parametrize("address", ["::ffff:8.8.8.8", "2001:4860:4860::8888", "not-an-ip", ""])
def test_other_non_local_addresses_refused(web_env, address):
    assert get(web_env, "/api/info", remote={"REMOTE_ADDR": address}, key=KEY).status_code == 403


def test_tailscale_address_signed_accepted(web_env):
    assert get(web_env, "/api/info", remote=TAILSCALE, key=KEY).status_code == 200
    assert get(web_env, "/api/info", remote=TAILSCALE).status_code == 401


# --- DNS rebinding -------------------------------------------------------------------------


@pytest.mark.parametrize("host", ["evil.example.com", "evil.example.com:5000", "localhost.evil.com",
                                  "127.0.0.1.nip.io:5000"])
def test_foreign_host_header_refused(web_env, host):
    response = get(web_env, "/api/info", headers={"Host": host})
    assert response.status_code == 403
    assert response.get_json()["error"] == "host name refused"


@pytest.mark.parametrize("host", ["localhost", "localhost:5000", "LOCALHOST:5000", "127.0.0.1:5000",
                                  "192.168.1.10:5000", "[::1]:5000"])
def test_local_host_header_accepted(web_env, host):
    assert get(web_env, "/api/info", headers={"Host": host}).status_code == 200


def test_computer_name_host_header_accepted(web_env):
    import socket

    name = socket.gethostname().lower()
    assert get(web_env, "/api/info", headers={"Host": f"{name}:5000"}).status_code == 200
    assert get(web_env, "/api/info", headers={"Host": f"{name}.local:5000"}).status_code == 200


def test_ipv6_host_header_without_port_accepted(web_env):
    """Regression: an IPv6 Host without a port used to be refused."""
    assert get(web_env, "/api/info", headers={"Host": "[::1]"}).status_code == 200


@pytest.mark.parametrize(("header", "name"), [
    ("[::1]:5000", "::1"), ("[::1]", "::1"), ("[fe80::1%25eth0]:80", "fe80::1%25eth0"), ("Host:5000", "host"),
    ("host", "host"), ("::1", "::1"), ("[::1", "[::1"), ("", ""), (None, "")])
def test_host_name(header, name):
    assert host_name(header) == name


# --- request format ------------------------------------------------------------------------


def test_post_without_json_refused(web_env):
    response = web_env.client.post("/api/control/switch", data="station=local", environ_base=LOCAL,
                                   content_type="application/x-www-form-urlencoded")
    assert response.status_code == 400 and response.get_json()["error"] == "JSON expected"
    response = web_env.client.post("/api/control/stop", data="{}", content_type="text/plain", environ_base=LOCAL)
    assert response.status_code == 400
    assert web_env.client.post("/api/control/stop", environ_base=LOCAL).status_code == 400


def test_post_body_too_large_refused(web_env):
    response = web_env.client.post("/api/control/switch", data=b"{" + b" " * 70000 + b"}",
                                   content_type="application/json", environ_base=LOCAL)
    assert response.status_code == 413


def test_unknown_route_is_json_404(web_env):
    response = get(web_env, "/api/nothing")
    assert response.status_code == 404 and "error" in response.get_json()


# --- names -----------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["session_20261206_101500", "PC-SIM.mp4", "a", "final.mp4"])
def test_check_name_accepts_simple_names(name):
    assert check_name(name) == name


@pytest.mark.parametrize("name", [None, "", "..", "../x", "a/b", "a\\b", "a..b", ".hidden", "x" * 200,
                                  "a b", "c:", "s/../../etc"])
def test_check_name_refuses_dangerous_names(name):
    with pytest.raises(ValueError):
        check_name(name)


def test_check_name_refuses_trailing_newline():
    """Regression: a final newline used to pass the name check."""
    with pytest.raises(ValueError):
        check_name("session\n")


@pytest.mark.parametrize(("value", "expected"), [([], []), ([1, "2"], [1, 2]), (list(range(16)), list(range(16)))])
def test_monitor_list(value, expected):
    assert monitor_list(value) == expected


@pytest.mark.parametrize("value", [None, 1, "1,2", {"a": 1}, list(range(17)), ["x"]])
def test_monitor_list_refuses(value):
    with pytest.raises(ValueError):
        monitor_list(value)


@pytest.mark.parametrize("path", [
    "/api/files/../secret/x.mp4", "/api/files/s1/..", "/api/files/s1/..%2Fsecret.txt",
    "/api/files/..%2Fsecret/x.mp4", "/api/files/a..b/x.mp4", "/api/files/s1/.%2E%2Fsecret.txt",
    "/api/files/s1%2F..%2F..%2Fsecret/x.mp4",
])
def test_file_download_refuses_traversal(web_env, path):
    secret = web_env.recordings.parent / "secret.txt"
    secret.write_text("secret", encoding="utf-8")
    (web_env.recordings / "s1").mkdir(exist_ok=True)
    response = get(web_env, path)
    assert response.status_code in (400, 404)
    assert response.data != b"secret"


def test_file_download(web_env):
    folder = web_env.recordings / "s1"
    folder.mkdir()
    (folder / "PC.mp4").write_bytes(b"0123456789")
    response = get(web_env, "/api/files/s1/PC.mp4")
    assert response.status_code == 200 and response.data == b"0123456789"
    assert "attachment" in response.headers["Content-Disposition"]
    partial = get(web_env, "/api/files/s1/PC.mp4", headers={"Range": "bytes=4-"})
    assert partial.status_code == 206 and partial.data == b"456789"
    assert get(web_env, "/api/files/s1/missing.mp4").status_code == 404


@pytest.mark.parametrize("session", ["../evil", "a/b", "..", "a..b", "x\\y", ""])
def test_recording_start_refuses_bad_session_names(web_env, session):
    response = post(web_env, "/api/recording/start", {"session": session})
    assert response.status_code == 400
    assert not (web_env.recordings.parent / "evil").exists()


@pytest.mark.parametrize("session", ["..", "a..b", "..%2F..%2Fx"])
def test_session_delete_refuses_bad_names(web_env, session):
    response = post(web_env, f"/api/sessions/{session}/delete")
    assert response.status_code in (400, 404)


# --- security headers ------------------------------------------------------------------------


@pytest.mark.parametrize(("path", "remote"), [("/", LOCAL), ("/api/info", LOCAL), ("/api/info", PUBLIC),
                                              ("/api/info", LAN), ("/api/nothing", LOCAL)])
def test_security_headers(web_env, path, remote):
    response = get(web_env, path, remote=remote)
    csp = response.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "unsafe-inline" not in csp
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Cache-Control"] == "no-store"


# --- proof of key ---------------------------------------------------------------------------


def test_proof_endpoint(web_env):
    response = get(web_env, f"/api/proof?challenge={CHALLENGE}")
    assert response.status_code == 200
    assert response.get_json() == {"proof": auth.proof(KEY, CHALLENGE)}
    assert response.get_json()["proof"] != auth.proof(OTHER_KEY, CHALLENGE)


@pytest.mark.parametrize("challenge", ["", "abc", "0123456789ABCDEF", "g" * 32, "0" * 129, "0123456789abcdef%0A"])
def test_proof_endpoint_refuses_invalid_challenge(web_env, challenge):
    response = get(web_env, f"/api/proof?challenge={challenge}")
    assert response.status_code == 400
    assert "proof" not in response.get_json()


# --- sessions ----------------------------------------------------------------------------------


def make_session(env, name="session_1", files=("PC.mp4",)):
    folder = env.recordings / name
    folder.mkdir()
    for file in files:
        (folder / file).write_bytes(b"x" * 10)
    return folder


def test_sessions_list(web_env):
    make_session(web_env, "session_1", ("PC.mp4", "final.mp4"))
    make_session(web_env, "session_2", ("notes.txt",))
    (web_env.recordings / "loose.mp4").write_bytes(b"x")
    items = get(web_env, "/api/sessions").get_json()
    assert [item["name"] for item in items] == ["session_1"]
    assert items[0]["final"] is True
    assert sorted(items[0]["files"], key=lambda f: f["name"]) == [{"name": "PC.mp4", "size": 10},
                                                                 {"name": "final.mp4", "size": 10}]


def test_session_delete_from_this_pc(web_env):
    folder = make_session(web_env)
    response = post(web_env, "/api/sessions/session_1/delete")
    assert response.status_code == 200 and response.get_json() == {"ok": True}
    assert not folder.exists()


def test_session_delete_refused_from_remote_even_signed(web_env):
    folder = make_session(web_env)
    for remote in (LAN, TAILSCALE):
        response = post(web_env, "/api/sessions/session_1/delete", remote=remote, key=KEY)
        assert response.status_code == 400
        assert "this station" in response.get_json()["error"]
    assert folder.exists()


def test_session_delete_refused_while_running(web_env, monkeypatch):
    folder = make_session(web_env)
    web_env.room.session = {"name": "session_1", "state": "recording"}
    response = post(web_env, "/api/sessions/session_1/delete")
    assert response.status_code == 400 and "running" in response.get_json()["error"]
    web_env.room.session = None
    monkeypatch.setattr(web_env.station, "recording", lambda: True)
    web_env.station.session = "session_1"
    response = post(web_env, "/api/sessions/session_1/delete")
    assert response.status_code == 400 and "still recording" in response.get_json()["error"]
    assert folder.exists()
    # Another session can go while this one records.
    other = make_session(web_env, "session_0")
    assert post(web_env, "/api/sessions/session_0/delete").status_code == 200
    assert not other.exists()


def test_session_open_only_from_this_pc(web_env, monkeypatch):
    opened = []
    monkeypatch.setattr(os, "startfile", lambda path: opened.append(path), raising=False)
    make_session(web_env)
    assert post(web_env, "/api/sessions/session_1/open", remote=LAN, key=KEY).status_code == 400
    assert opened == []
    assert post(web_env, "/api/sessions/session_1/open").status_code == 200
    assert opened == [web_env.recordings / "session_1"]
    assert post(web_env, "/api/sessions/a..b/open").status_code == 400
    assert len(opened) == 1


def test_session_open_without_startfile(web_env, monkeypatch):
    monkeypatch.delattr(os, "startfile", raising=False)
    make_session(web_env)
    response = post(web_env, "/api/sessions/session_1/open")
    assert response.status_code == 400 and "Windows" in response.get_json()["error"]


# --- pages --------------------------------------------------------------------------------------


def _inline_scripts(html: str) -> list[str]:
    return [tag for tag in re.findall(r"<script\b[^>]*>", html, flags=re.IGNORECASE) if "src=" not in tag.lower()]


@pytest.mark.parametrize(("path", "title"), [("/", "SyncScreen"), ("/program", "SyncScreen program"),
                                             ("/flash", "SyncScreen synchronization test")])
def test_pages_load_without_inline_script(web_env, path, title):
    response = get(web_env, path)
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "SyncScreen" in html and f"<title>{title}</title>" in html
    assert re.findall(r"<script\b", html, flags=re.IGNORECASE)
    assert _inline_scripts(html) == []
    assert not re.search(r"\son[a-z]+\s*=", html, flags=re.IGNORECASE)  # no inline event handler
    assert "javascript:" not in html.lower()


def test_static_files_served(web_env):
    for path in ("/static/app.js", "/static/app.css", "/static/icon.svg", "/static/program.js"):
        response = get(web_env, path)
        assert response.status_code == 200, path
        response.close()


# --- control room through the API -----------------------------------------------------------------


def test_control_switch_by_source(web_env):
    wait_ready(web_env.room)
    post(web_env, "/api/control/stations/local/monitors", {"monitors": [1, 2]})
    assert post(web_env, "/api/control/switch", {"source": "local#2"}).get_json()["shown"] == "local#2"
    # A bare station id means its first screen; the old "station" key still works.
    assert post(web_env, "/api/control/switch", {"station": "local"}).get_json()["shown"] == "local#1"
    assert post(web_env, "/api/control/switch", {"source": "local"}).get_json()["shown"] == "local#1"
    response = post(web_env, "/api/control/switch", {"source": "local#9"})
    assert response.status_code == 400 and "Unknown screen" in response.get_json()["error"]
    response = post(web_env, "/api/control/switch", {"source": "nope#1"})
    assert response.status_code == 400 and response.get_json()["error"] == "Unknown station"
    response = post(web_env, "/api/control/switch", {"source": "local#x"})
    assert response.status_code == 400 and "Invalid source" in response.get_json()["error"]


def test_control_monitors_selection(web_env):
    wait_ready(web_env.room)
    state = post(web_env, "/api/control/stations/local/monitors", {"monitors": [2, 1, 2]}).get_json()
    assert state["stations"][0]["selected"] == [1, 2]
    assert [s["id"] for s in state["sources"]] == ["local#1", "local#2"]
    assert [s["label"] for s in state["sources"]] == ["PC-TEST screen 1", "PC-TEST screen 2"]
    assert web_env.room.stations["local"]["selected"] == [1, 2]
    for bad in ([9], ["x"], "1", list(range(17)), None):
        response = post(web_env, "/api/control/stations/local/monitors", {"monitors": bad})
        assert response.status_code == 400, bad
    assert post(web_env, "/api/control/stations/nope/monitors", {"monitors": [1]}).status_code == 400
    # An empty selection is allowed before recording; starting then asks for a screen.
    assert post(web_env, "/api/control/stations/local/monitors", {"monitors": []}).status_code == 200
    response = post(web_env, "/api/control/start", {})
    assert response.status_code == 400 and "at least one screen" in response.get_json()["error"]


def test_control_quality(web_env):
    assert post(web_env, "/api/control/quality", {"quality": "1080p"}).get_json()["quality"] == "1080p"
    assert web_env.room.quality == "1080p"
    for bad in ({"quality": "8k"}, {}):
        response = post(web_env, "/api/control/quality", bad)
        assert response.status_code == 400 and "Unknown quality" in response.get_json()["error"]
    web_env.room.session = {"name": "s", "state": "recording"}
    try:
        response = post(web_env, "/api/control/quality", {"quality": "native"})
        assert response.status_code == 400 and "before recording" in response.get_json()["error"]
    finally:
        web_env.room.session = None
    assert web_env.room.quality == "1080p"


def test_control_director(web_env):
    state = post(web_env, "/api/control/director", {"mode": "suggest"}).get_json()
    assert state["director"]["mode"] == "suggest"
    state = post(web_env, "/api/control/director", {"settings": {"min_on_air": 5, "confirm": "0.5"}}).get_json()
    assert state["director"]["mode"] == "suggest"
    assert state["director"]["settings"]["min_on_air"] == 5.0 and state["director"]["settings"]["confirm"] == 0.5
    for bad in ({"mode": "crazy"}, {"settings": "fast"}, {"settings": {"nope": 1}}, {"settings": {"confirm": "x"}},
                {"settings": {"hysteresis": 0.5}}):
        assert post(web_env, "/api/control/director", bad).status_code == 400, bad
    assert web_env.room.director.state()["settings"]["min_on_air"] == 5.0


def test_control_add_refuses_invalid_and_own_address(web_env):
    assert post(web_env, "/api/control/stations", {"address": "bad host!"}).status_code == 400
    response = post(web_env, "/api/control/stations", {"address": "127.0.0.1:5000"})
    assert response.status_code == 400 and "this station" in response.get_json()["error"]
    response = post(web_env, "/api/control/stations", {"address": "localhost"})
    assert response.status_code == 400 and "this station" in response.get_json()["error"]


def test_control_remove_local_refused(web_env):
    assert post(web_env, "/api/control/stations/local/remove").status_code == 400


def test_control_stop_without_session(web_env):
    response = post(web_env, "/api/control/stop")
    assert response.status_code == 400 and "No recording" in response.get_json()["error"]


def test_control_start_without_ffmpeg_reports_unavailable(web_env):
    wait_ready(web_env.room)
    response = post(web_env, "/api/control/start", {"exclude": [], "shown": "local#1"})
    assert response.status_code == 409
    body = response.get_json()
    assert body["unavailable"] == ["local"] and "ffmpeg" in body["error"]
    assert web_env.room.session is None
    assert not web_env.station.recording()
    # Without the only station, nothing is left to record.
    response = post(web_env, "/api/control/start", {"exclude": ["local"]})
    assert response.status_code == 400 and "at least one screen" in response.get_json()["error"]


def test_control_start_exclude_must_be_a_list(web_env):
    assert post(web_env, "/api/control/start", {"exclude": "x"}).status_code == 400


def test_recording_stop_without_recording(web_env):
    assert post(web_env, "/api/recording/stop", {"session": "s1"}).status_code == 400
    assert post(web_env, "/api/recording/stop").status_code == 400


@pytest.mark.parametrize(("data", "message"), [
    ({"session": "s1"}, "ffmpeg"),
    ({"session": "s1", "monitors": [1, 2], "quality": "1080p", "fps": 500}, "ffmpeg"),
    ({"session": "s1", "monitors": [9]}, "Unknown monitor"),
    ({"session": "s1", "monitors": "1"}, "monitors must be a list"),
    ({"session": "s1", "quality": "8k"}, "Unknown quality"),
])
def test_recording_start_checks(web_env, data, message):
    response = post(web_env, "/api/recording/start", data)
    assert response.status_code == 400 and message in response.get_json()["error"]
    assert web_env.station.session is None


def test_recording_add_and_remove_without_recording(web_env):
    for action in ("add", "remove"):
        response = post(web_env, f"/api/recording/{action}", {"session": "s1", "monitor": 2})
        assert response.status_code == 400 and "No recording" in response.get_json()["error"]
        assert post(web_env, f"/api/recording/{action}", {"session": "a..b", "monitor": 2}).status_code == 400


def test_recording_add_and_remove_only_for_the_session_owner(web_env):
    web_env.station.controlled_by = "192.168.1.60:5000"
    for action in ("add", "remove"):
        path = f"/api/recording/{action}"
        response = post(web_env, path, {"session": "s1", "monitor": 2}, remote=LAN, key=KEY)
        assert response.status_code == 400 and "Only the control room" in response.get_json()["error"]
        owner = post(web_env, path, {"session": "s1", "monitor": 2}, remote={"REMOTE_ADDR": "192.168.1.60"}, key=KEY)
        assert owner.status_code == 400 and "No recording" in owner.get_json()["error"]
        local = post(web_env, path, {"session": "s1", "monitor": 2})
        assert local.status_code == 400 and "No recording" in local.get_json()["error"]


def test_recording_state(web_env):
    state = get(web_env, "/api/recording/state").get_json()
    assert state["running"] is False and state["monitors"] == [] and state["screens"] == []


def test_flash_endpoints(web_env):
    response = post(web_env, "/api/validate/flash", {"duration": 0.2})
    assert response.status_code == 200 and isinstance(response.get_json()["t"], float)
    assert web_env.station.flashing()
    stream = get(web_env, "/api/flash-events")
    assert stream.status_code == 200 and stream.mimetype == "text/event-stream"
    chunks = iter(stream.response)
    first = next(chunks)
    assert (first.decode() if isinstance(first, bytes) else first) == ": connected\n\n"
    web_env.station.flash(0.5)
    flash = next(chunks)
    assert (flash.decode() if isinstance(flash, bytes) else flash).startswith("event: flash\ndata: ")
    stream.close()


@pytest.mark.parametrize(("path", "message"), [
    ("/api/control/validate", "during a recording"),
    ("/api/control/marker", "while recording"),
    ("/api/mark-here", "No control room"),
    ("/api/schedule", "Scheduling is not available"),
])
def test_actions_that_need_a_recording_or_a_scheduler(web_env, path, message):
    response = post(web_env, path, {"label": "x"})
    assert response.status_code == 400 and message in response.get_json()["error"]


@pytest.mark.parametrize("path", ["/api/schedule", "/api/schedule/next"])
def test_schedule_without_scheduler(web_env, path):
    response = get(web_env, path)
    assert response.status_code == 400 and "Scheduling" in response.get_json()["error"]


def test_marker_from_unknown_station(web_env):
    response = post(web_env, "/api/control/marker-from", {"port": 5000, "label": "x"}, remote=LAN, key=KEY)
    assert response.status_code == 400 and "not a station" in response.get_json()["error"]


def test_show_this_pc_without_controller(web_env):
    response = post(web_env, "/api/show-this-pc")
    assert response.status_code == 400 and "control room" in response.get_json()["error"]


def test_switch_from_unknown_station(web_env):
    assert post(web_env, "/api/control/switch-from", {"port": 5000}, remote=LAN, key=KEY).status_code == 400


def test_previews(web_env):
    response = get(web_env, "/api/preview?width=320")
    assert response.status_code == 200 and response.mimetype == "image/jpeg"
    assert response.data[:2] == b"\xff\xd8"
    response = get(web_env, "/api/control/stations/local/preview?width=100")
    assert response.status_code == 200 and response.data[:2] == b"\xff\xd8"
    assert get(web_env, "/api/control/stations/nope/preview").status_code == 400
    response = get(web_env, "/api/control/stations/local/preview?width=256&monitor=2")
    assert response.status_code == 200 and response.data[:2] == b"\xff\xd8"


@pytest.mark.parametrize("path", ["/api/stream?fps=15&width=320", "/api/control/stations/local/stream?width=320",
                                  "/api/control/program?width=320&fps=25"])
def test_mjpeg_streams_first_frame(web_env, path):
    wait_ready(web_env.room)
    response = get(web_env, path)
    assert response.status_code == 200 and response.mimetype == "multipart/x-mixed-replace"
    chunk = next(iter(response.response))
    assert chunk.startswith(b"--frame\r\nContent-Type: image/jpeg")
    response.close()


def test_events_stream_first_message(web_env):
    response = get(web_env, "/api/events")
    assert response.status_code == 200 and response.mimetype == "text/event-stream"
    chunk = next(iter(response.response))
    chunk = chunk.decode() if isinstance(chunk, bytes) else chunk
    assert chunk.startswith("event: state\ndata: {")
    response.close()


# --- host -------------------------------------------------------------------------------------

HOST_IP = "192.168.1.60"
HOST_ADDRESS = f"{HOST_IP}:5000"
FROM_HOST = {"REMOTE_ADDR": HOST_IP}
B = "192.168.1.61:5000"


@pytest.fixture
def host_env(tmp_path, monkeypatch):
    """A station whose network calls all go to fake clients."""
    env = build_web_env(tmp_path, monkeypatch, fake_peers=True, link=HostLink(tmp_path / "host.json"))
    env.room_peers.answers["/api/info"] = lambda address, path, data: station_info(f"PC-{address[-6:-5]}")
    try:
        yield env
    finally:
        env.link.clear()
        env.room.close()


def calls_to(peers, path):
    return [(address, data) for address, p, data in list(peers.calls) if p.split("?")[0] == path]


def test_host_get_without_host(host_env):
    assert get(host_env, "/api/host").get_json() == {"host": None}


def test_designate_this_station(host_env):
    host_env.room.add(B)
    response = post(host_env, "/api/host/designate", {})
    assert response.status_code == 200
    assert host_env.link.is_host and host_env.link.name == "PC-TEST"
    assert calls_to(host_env.web_peers, "/api/host/assign") == [(B, {"port": 5000, "name": "PC-TEST"})]
    host = get(host_env, "/api/host").get_json()["host"]
    assert host["self"] is True and host["name"] == "PC-TEST" and host["conflicts"] == []
    assert get(host_env, "/api/control").get_json()["host"]["self"] is True
    assert get(host_env, "/api/info").get_json()["host"]["self"] is True
    # A station added later is told at once.
    response = post(host_env, "/api/control/stations", {"address": "192.168.1.62:5000"})
    assert response.status_code == 200
    assert ("192.168.1.62:5000", {"port": 5000, "name": "PC-TEST"}) in calls_to(host_env.web_peers,
                                                                                "/api/host/assign")
    # The host records for itself: other stations cannot start a recording on it.
    response = post(host_env, "/api/recording/start", {"session": "s1", "controller_port": 5000},
                    remote=FROM_HOST, key=KEY)
    assert response.status_code == 400 and "is the host" in response.get_json()["error"]
    # Release: every station is told, the designation is gone.
    response = post(host_env, "/api/host/release", {})
    assert response.status_code == 200
    assert {a for a, _ in calls_to(host_env.web_peers, "/api/host/unassign")} == {B, "192.168.1.62:5000"}
    assert host_env.link.address is None and get(host_env, "/api/host").get_json() == {"host": None}
    response = post(host_env, "/api/host/release", {})
    assert response.status_code == 400 and "No host" in response.get_json()["error"]


def test_designate_reports_stations_not_told(host_env):
    host_env.room.add(B)
    host_env.web_peers.answers["/api/host/assign"] = PeerError("unreachable (timed out)")
    assert post(host_env, "/api/host/designate", {"station": "local"}).status_code == 200
    assert host_env.link.is_host
    assert B in host_env.room.notice and "not yet known" in host_env.room.notice


def test_designate_refused_during_a_session(host_env):
    host_env.room.add(B)
    host_env.room.session = {"name": "s", "state": "recording"}
    try:
        for target in ("local", B):
            response = post(host_env, "/api/host/designate", {"station": target})
            assert response.status_code == 400 and "Not possible" in response.get_json()["error"]
        response = post(host_env, "/api/host/release", {})
        assert response.status_code == 400
    finally:
        host_env.room.session = None
    assert host_env.link.address is None


def test_designate_another_station(host_env):
    host_env.room.add(HOST_ADDRESS)
    host_env.room.add(B)
    response = post(host_env, "/api/host/designate", {"station": HOST_ADDRESS})
    assert response.status_code == 200
    [(address, sent)] = calls_to(host_env.web_peers, "/api/host/become")
    assert address == HOST_ADDRESS
    assert {k: sent[k] for k in ("port", "name", "you")} == {"port": 5000, "name": "PC-TEST", "you": HOST_ADDRESS}
    # The new host gets the screens chosen here, the quality and the screen on air.
    assert [s["address"] for s in sent["stations"]] == [B]
    assert sent["caller_selected"] == host_env.room.stations["local"]["selected"]
    assert sent["quality"] == host_env.room.quality and "shown" in sent and "director" in sent
    assert sent["cursor"] is host_env.room.cursor
    # This station waits to be assigned by the new host.
    assert host_env.link.address is None
    for target in ("nope", "192.168.1.99:5000"):
        response = post(host_env, "/api/host/designate", {"station": target})
        assert response.status_code == 400 and "Unknown station" in response.get_json()["error"]


def test_become_host_when_asked_by_a_station(host_env):
    response = post(host_env, "/api/host/become", {"port": 5000, "stations": [B, "bad address!"]},
                    remote=FROM_HOST, key=KEY)
    assert response.status_code == 200 and response.get_json() == {"ok": True}
    assert host_env.link.is_host
    assert set(host_env.room.stations) == {"local", HOST_ADDRESS, B}
    assert {a for a, _ in calls_to(host_env.web_peers, "/api/host/assign")} == {HOST_ADDRESS, B}
    assert "bad address!" in host_env.room.notice and "not added" in host_env.room.notice


def test_become_host_only_from_another_station(host_env):
    response = post(host_env, "/api/host/become", {"port": 5000})
    assert response.status_code == 400 and "another station" in response.get_json()["error"]
    response = post(host_env, "/api/host/become", {"port": 5000, "stations": "x"}, remote=FROM_HOST, key=KEY)
    assert response.status_code == 400
    assert host_env.link.address is None


def assign(env, port=5000, remote=FROM_HOST):
    return post(env, "/api/host/assign", {"port": port, "name": "PC-HOST"}, remote=remote, key=KEY)


def test_assign_hands_the_station_over_to_the_host(host_env):
    response = post(host_env, "/api/host/assign", {"port": 5000, "name": "PC-HOST"})
    assert response.status_code == 400 and "another station" in response.get_json()["error"]
    host_env.room.session = {"name": "s", "state": "recording"}
    try:
        response = assign(host_env)
        assert response.status_code == 400 and "driving a recording" in response.get_json()["error"]
    finally:
        host_env.room.session = None
    assert assign(host_env).get_json() == {"ok": True}
    assert host_env.link.remote == HOST_ADDRESS and host_env.link.name == "PC-HOST"
    assert get(host_env, "/api/host").get_json()["host"] == {
        "self": False, "address": HOST_ADDRESS, "name": "PC-HOST", "since": host_env.link.since}


def host_view(**changes):
    state = {"this_station": {"name": "PC-HOST", "ip": HOST_IP, "port": 5000},
             "stations": [{"id": "local", "name": "PC-HOST", "address": None, "local": True},
                          {"id": "127.0.0.1:5000", "name": "PC-TEST", "address": "127.0.0.1:5000", "local": False}],
             "sources": [], "shown": "local#1", "session": None, "notice": None, "director": None}
    return state | changes


def test_managed_station_shows_and_drives_the_host_room(host_env):
    host_env.web_peers.states = [host_view(shown="127.0.0.1:5000#2")]
    assign(host_env)
    assert wait_for(lambda: get(host_env, "/api/control").get_json()["shown"] == "127.0.0.1:5000#2", 6)
    state = get(host_env, "/api/control").get_json()
    assert state["host"]["reachable"] is True and state["host"]["name"] == "PC-HOST"
    assert state["viewer"]["name"] == "PC-TEST"
    assert [c["here"] for c in state["stations"]] == [False, True]
    answer = host_view(shown="local#1")
    actions = [
        ("/api/control/switch", {"source": "local#1"}, {"source": "local#1"}),
        ("/api/control/stations/127.0.0.1:5000/monitors", {"monitors": [1, 2]}, {"monitors": [1, 2]}),
        ("/api/control/quality", {"quality": "1080p"}, {"quality": "1080p"}),
        ("/api/control/cursor", {"cursor": False}, {"cursor": False}),
        ("/api/control/director", {"mode": "auto"}, {"mode": "auto", "settings": {}}),
        ("/api/control/stop", {}, {}),
        ("/api/control/marker", {"label": "go"}, {"label": "go", "source": "control room (PC-TEST)"}),
        ("/api/host/designate", {"station": "local"}, {"station": "local"}),
    ]
    for path, data, relayed in actions:
        host_env.web_peers.answers[path] = answer
        response = post(host_env, path, data)
        assert response.status_code == 200, path
        assert response.get_json()["shown"] == "local#1", path
        assert calls_to(host_env.web_peers, path)[-1] == (HOST_ADDRESS, relayed), path
    # Nothing changed in this station's own control room.
    assert host_env.room.quality == "native" and host_env.room.director.state()["mode"] != "auto"
    assert host_env.room.cursor is True


def test_managed_station_reports_host_errors(host_env):
    assign(host_env)
    host_env.web_peers.answers["/api/control/start"] = PeerError("PC-B: unreachable", 409,
                                                                 {"unavailable": ["10.0.0.2:5000"]})
    response = post(host_env, "/api/control/start", {})
    assert response.status_code == 409 and response.get_json()["unavailable"] == ["10.0.0.2:5000"]
    host_env.web_peers.answers["/api/control/stop"] = PeerError("unreachable (timed out)")
    response = post(host_env, "/api/control/stop", {})
    assert response.status_code == 400 and "The host PC-HOST is unreachable" in response.get_json()["error"]


def test_managed_station_images(host_env):
    host_env.web_peers.states = [host_view()]
    assign(host_env)
    assert wait_for(lambda: len(get(host_env, "/api/control").get_json()["stations"]) == 2, 6)
    host_env.web_peers.answers["/api/control/stations/local/preview"] = b"\xff\xd8host image"
    response = get(host_env, "/api/control/stations/local/preview?width=320")
    assert response.status_code == 200 and response.data == b"\xff\xd8host image"
    before = len(host_env.web_peers.calls)
    here = get(host_env, "/api/control/stations/127.0.0.1:5000/preview?width=320&monitor=2")
    assert here.status_code == 200 and here.data[:2] == b"\xff\xd8" and here.data != b"\xff\xd8host image"
    assert not [p for _, p, _ in host_env.web_peers.calls[before:] if "preview" in p]
    program = get(host_env, "/api/control/program?width=320&fps=5")
    assert next(iter(program.response)) == b"--frame\r\n"
    program.close()
    assert (HOST_ADDRESS, "/api/control/program?width=320&fps=5", None) in host_env.web_peers.calls


def test_managed_station_schedule_is_kept_by_the_host(host_env):
    assign(host_env)
    host_env.web_peers.answers["/api/schedule"] = {"entries": [], "kept_by": "host"}
    assert get(host_env, "/api/schedule").get_json() == {"entries": [], "kept_by": "host"}
    assert post(host_env, "/api/schedule", {"name": "x"}).get_json() == {"entries": [], "kept_by": "host"}
    assert calls_to(host_env.web_peers, "/api/schedule") == [(HOST_ADDRESS, None), (HOST_ADDRESS, {"name": "x"})]


def test_managed_station_takes_recording_orders_only_from_its_host(host_env):
    assign(host_env)
    order = {"session": "s1", "controller_port": 5000}
    response = post(host_env, "/api/recording/start", order, remote=LAN, key=KEY)
    assert response.status_code == 400 and "managed by the host PC-HOST" in response.get_json()["error"]
    response = post(host_env, "/api/recording/start", order | {"controller_port": 5001}, remote=FROM_HOST, key=KEY)
    assert response.status_code == 400 and "managed by the host" in response.get_json()["error"]
    # The host itself passes the check (this station then lacks ffmpeg).
    response = post(host_env, "/api/recording/start", order, remote=FROM_HOST, key=KEY)
    assert response.status_code == 400 and "ffmpeg" in response.get_json()["error"]
    # The page of this PC too.
    response = post(host_env, "/api/recording/start", {"session": "s1"})
    assert response.status_code == 400 and "ffmpeg" in response.get_json()["error"]


def test_managed_station_stop_order_only_from_its_host(host_env, monkeypatch):
    assign(host_env)
    stopped = []
    monkeypatch.setattr(host_env.station, "stop", lambda session=None: stopped.append(session) or {
        "session": session, "recordings": []})
    response = post(host_env, "/api/recording/stop", {"session": "s1"}, remote=LAN, key=KEY)
    assert stopped == []
    assert response.status_code == 400 and "managed by the host" in response.get_json()["error"]


def test_release_by_this_station_when_the_host_is_unreachable(host_env):
    assign(host_env)
    host_env.web_peers.answers["/api/host/release"] = PeerError("unreachable (timed out)")
    response = post(host_env, "/api/host/release", {})
    assert response.status_code == 200
    assert host_env.link.address is None
    assert "released on this PC only" in host_env.room.notice
    assert response.get_json()["notice"]["text"] == host_env.room.notice
    assert response.get_json()["notice"]["code"] == "host_released_locally"
    assert calls_to(host_env.web_peers, "/api/host/release") == [(HOST_ADDRESS, {"port": 5000})]
    assert get(host_env, "/api/host").get_json() == {"host": None}


def test_release_of_a_managed_station(host_env):
    assign(host_env)
    response = post(host_env, "/api/host/release", {"port": 5000}, remote=LAN, key=KEY)
    assert response.status_code == 400 and "Only the host" in response.get_json()["error"]
    assert host_env.link.remote == HOST_ADDRESS
    response = post(host_env, "/api/host/release", {"port": 5000}, remote=FROM_HOST, key=KEY)
    assert response.status_code == 200 and host_env.link.address is None
    assert host_env.room.notice is None


def test_unassign(host_env):
    assign(host_env)
    response = post(host_env, "/api/host/unassign", {"port": 5000})
    assert response.status_code == 400
    response = post(host_env, "/api/host/unassign", {"port": 5000}, remote=LAN, key=KEY)
    assert response.get_json() == {"ok": False} and host_env.link.remote == HOST_ADDRESS
    response = post(host_env, "/api/host/unassign", {"port": 5001}, remote=FROM_HOST, key=KEY)
    assert response.get_json() == {"ok": False} and host_env.link.remote == HOST_ADDRESS
    response = post(host_env, "/api/host/unassign", {"port": 5000}, remote=FROM_HOST, key=KEY)
    assert response.get_json() == {"ok": True} and host_env.link.address is None


def test_designation_survives_a_restart(tmp_path, monkeypatch):
    path = tmp_path / "host.json"
    HostLink(path).set(SELF, "PC-TEST")
    env = build_web_env(tmp_path, monkeypatch, fake_peers=True, link=HostLink(path))
    try:
        assert get(env, "/api/host").get_json()["host"]["self"] is True
    finally:
        env.room.close()


# --- a host released while unreachable -----------------------------------------------------------


def test_host_released_while_unreachable_cannot_take_the_station_back(host_env):
    assign(host_env)
    host_env.web_peers.answers["/api/host/release"] = PeerError("unreachable (timed out)")
    assert post(host_env, "/api/host/release", {}).status_code == 200
    assert host_env.link.address is None and host_env.link.released["address"] == HOST_ADDRESS
    # The host comes back and tries to manage this station again on its own: refused.
    response = assign(host_env)
    assert response.status_code == 400
    assert response.get_json()["code"] == "host_released"
    assert host_env.link.address is None
    assert host_env.room._notice["code"] == "host_back"
    # Another host may still be designated, and a new designation lifts the refusal.
    assert assign(host_env, remote={"REMOTE_ADDR": "192.168.1.77"}).status_code == 200
    assert host_env.link.released is None


def test_orphan_message_checks_that_the_host_is_gone(host_env):
    assign(host_env)
    host_env.web_peers.answers["/api/version"] = {"version": "x"}
    response = post(host_env, "/api/host/orphan", {"host": HOST_ADDRESS}, remote=LAN, key=KEY)
    assert response.get_json() == {"ok": False} and host_env.link.remote == HOST_ADDRESS
    host_env.web_peers.answers["/api/version"] = PeerError("unreachable (timed out)")
    response = post(host_env, "/api/host/orphan", {"host": HOST_ADDRESS}, remote=LAN, key=KEY)
    assert response.get_json() == {"ok": True}
    assert host_env.link.address is None and host_env.link.released["address"] == HOST_ADDRESS
    # From this PC's own page it means nothing.
    assert post(host_env, "/api/host/orphan", {"host": HOST_ADDRESS}).status_code == 400


def test_become_applies_the_choices_of_the_caller(host_env, monkeypatch):
    calls = []
    monkeypatch.setattr(host_env.room, "add", lambda address: calls.append(("add", address)) or {"id": address})
    monkeypatch.setattr(host_env.room, "set_monitors", lambda sid, monitors: calls.append(("screens", sid, monitors)))
    monkeypatch.setattr(host_env.room, "set_quality", lambda q: calls.append(("quality", q)))
    monkeypatch.setattr(host_env.room, "set_cursor", lambda shown: calls.append(("cursor", shown)))
    monkeypatch.setattr(host_env.room, "switch", lambda source, by="operator": calls.append(("switch", source)))
    caller = "192.168.1.50:5000"
    response = post(host_env, "/api/host/become", {
        "port": 5000, "name": "PC-A", "you": "192.168.1.60:5000",
        "stations": [{"address": B, "selected": [1, 2]}], "caller_selected": [2], "your_selected": [1],
        "quality": "1080p", "cursor": False, "shown": "local#2"}, remote=LAN, key=KEY)
    assert response.status_code == 200, response.get_json()
    assert ("add", caller) in calls and ("add", B) in calls
    assert ("screens", caller, [2]) in calls and ("screens", B, [1, 2]) in calls and ("screens", "local", [1]) in calls
    assert ("quality", "1080p") in calls and ("cursor", False) in calls
    # The caller's own screen 2 is, on this host, the screen 2 of the caller.
    assert ("switch", f"{caller}#2") in calls
    assert host_env.link.is_host


def test_network_search_tells_when_the_key_differs(web_env, monkeypatch):
    import syncscreen.web as web

    same = auth.key_hint(KEY)
    monkeypatch.setattr(web, "discover", lambda port: [
        {"address": "192.168.1.70:5000", "name": "PC-SAME", "key_hint": same},
        {"address": "192.168.1.71:5000", "name": "PC-OTHER", "key_hint": auth.key_hint(OTHER_KEY)},
        {"address": "192.168.1.72:5000", "name": "PC-OLD", "key_hint": ""},
    ])
    found = get(web_env, "/api/control/discover").get_json()
    assert [(f["name"], f["key_ok"]) for f in found] == [("PC-SAME", True), ("PC-OTHER", False), ("PC-OLD", None)]
    assert all("key_hint" not in f for f in found)
    assert len(same) == 12 and KEY not in same


def test_low_disk_warning_follows_how_fast_the_disk_fills(web_env, monkeypatch):
    from syncscreen import control

    room = web_env.room
    clock = [1000.0]
    monkeypatch.setattr(control.time, "monotonic", lambda: clock[0])
    gb = 1024 ** 3
    card = {"id": "10.0.0.2:5000", "name": "PC-SIM", "status": "recording", "free_space": 20 * gb}
    room._check_disk(card)
    assert room.notice is None
    # 60 s later, 1 GB used: 1 GB a minute, so 15 minutes need 15 GB. 19 GB is enough.
    clock[0] += 60
    card["free_space"] = 19 * gb
    room._check_disk(card)
    assert room.notice is None
    # 6 more minutes at the same rate: 13 GB left, less than 15 minutes.
    clock[0] += 360
    card["free_space"] = 13 * gb
    room._check_disk(card)
    assert room.notice == "Low disk space on PC-SIM: 13.0 GB left"
    assert room.state()["notice"]["code"] == "low_disk"
    # Not recording: nothing to say, and the rate starts again next time.
    room.notice = None
    card["status"] = "ready"
    room._check_disk(card)
    assert room.notice is None and "10.0.0.2:5000" not in room._disk_seen


# --- sound -------------------------------------------------------------------------------------


def test_control_sound(web_env):
    state = post(web_env, "/api/control/stations/local/sound", {"sound": ["mic", "screen"]}).get_json()
    card = next(s for s in state["stations"] if s["id"] == "local")
    assert card["sound"] == ["screen", "mic"] and web_env.room.stations["local"]["sound"] == ["screen", "mic"]
    assert post(web_env, "/api/control/stations/local/sound", {}).get_json()["stations"][0]["sound"] == []
    response = post(web_env, "/api/control/stations/local/sound", {"sound": ["speakers"]})
    assert response.status_code == 400 and "Unknown sound source" in response.get_json()["error"]
    response = post(web_env, "/api/control/stations/nobody/sound", {"sound": ["mic"]})
    assert response.status_code == 400 and "Unknown station" in response.get_json()["error"]
    web_env.room.session = {"name": "s", "state": "recording"}
    try:
        response = post(web_env, "/api/control/stations/local/sound", {"sound": ["mic"]})
        assert response.status_code == 400 and "before recording" in response.get_json()["error"]
    finally:
        web_env.room.session = None


def test_sessions_list_the_sound_files(web_env):
    folder = web_env.recordings / "session_20260101_120000"
    folder.mkdir()
    for name in ("final.mp4", "PC_screen1.mp4", "PC_microphone.flac", "PC_microphone.json"):
        (folder / name).write_bytes(b"x")
    items = get(web_env, "/api/sessions").get_json()
    assert [f["name"] for f in items[0]["files"]] == ["final.mp4", "PC_microphone.flac", "PC_screen1.mp4"]
