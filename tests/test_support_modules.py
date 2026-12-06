"""clock.py, winutil.py, ffmpeg.py and network.py."""
from __future__ import annotations

import io
import json
import socket
import time
import urllib.error

import pytest

from conftest import KEY, LIBX264
from syncscreen import clock, network, winutil
from syncscreen import ffmpeg as ffmpeg_mod
from syncscreen.network import PeerClient, PeerError

# --- clock ---------------------------------------------------------------------------------


def test_clock_follows_wall_clock_and_never_goes_back():
    first = clock.now()
    assert abs(first - time.time()) < 5
    values = [clock.now() for _ in range(1000)]
    assert all(b >= a for a, b in zip(values, values[1:], strict=False))
    assert values[0] >= first


def test_clock_from_perf():
    perf = time.perf_counter()
    now = clock.now()
    assert clock.from_perf(perf) == pytest.approx(now, abs=0.01)
    assert clock.from_perf(perf + 2.0) - clock.from_perf(perf) == pytest.approx(2.0)


# --- winutil -------------------------------------------------------------------------------


class FakeKernel32:
    def __init__(self, console_mode=0x01F7, fail=False):
        self.calls = []
        self.console_mode = console_mode
        self.fail = fail

    def __getattr__(self, name):
        def call(*args):
            if self.fail:
                raise OSError("boom")
            self.calls.append((name, args))
            if name == "GetConsoleMode":
                args[1]._obj.value = self.console_mode
                return 1
            return 1
        return call


@pytest.fixture
def fake_kernel(monkeypatch):
    kernel = FakeKernel32()
    monkeypatch.setattr(winutil, "IS_WINDOWS", True)
    monkeypatch.setattr(winutil, "_kernel32", lambda: kernel)
    return kernel


def test_keep_awake_flags(fake_kernel):
    winutil.keep_awake(True)
    winutil.keep_awake(False)
    assert fake_kernel.calls == [("SetThreadExecutionState", (0x80000003,)),
                                 ("SetThreadExecutionState", (0x80000000,))]


def test_priorities(fake_kernel):
    winutil.raise_thread_priority()
    winutil.raise_process_priority()
    names = [name for name, _ in fake_kernel.calls]
    assert names == ["GetCurrentThread", "SetThreadPriority", "GetCurrentProcess", "SetPriorityClass"]
    assert fake_kernel.calls[1][1][1] == 2 and fake_kernel.calls[3][1][1] == 0x8000


def test_disable_quick_edit(fake_kernel):
    winutil.disable_console_quick_edit()
    name, args = fake_kernel.calls[-1]
    assert name == "SetConsoleMode"
    assert args[1] & 0x0040 == 0 and args[1] & 0x0080


def test_winutil_swallows_os_errors(monkeypatch):
    monkeypatch.setattr(winutil, "IS_WINDOWS", True)
    monkeypatch.setattr(winutil, "_kernel32", lambda: FakeKernel32(fail=True))
    winutil.keep_awake(True)
    winutil.raise_thread_priority()
    winutil.raise_process_priority()
    winutil.disable_console_quick_edit()


def test_winutil_noop_elsewhere(monkeypatch):
    monkeypatch.setattr(winutil, "IS_WINDOWS", False)
    monkeypatch.setattr(winutil, "_kernel32", lambda: pytest.fail("must not be called"))
    winutil.keep_awake(True)
    winutil.raise_thread_priority()
    winutil.raise_process_priority()
    winutil.disable_console_quick_edit()


# --- ffmpeg discovery and encoder probe ------------------------------------------------------


def test_find_ffmpeg_env_variable(tmp_path, monkeypatch):
    exe = tmp_path / "my-ffmpeg.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("SYNCSCREEN_FFMPEG", str(exe))
    assert ffmpeg_mod.find_ffmpeg() == str(exe)


def test_find_ffmpeg_extra_dirs_before_path(tmp_path, monkeypatch):
    monkeypatch.delenv("SYNCSCREEN_FFMPEG", raising=False)
    monkeypatch.setenv("SYNCSCREEN_FFMPEG", str(tmp_path / "missing.exe"))  # ignored: not a file
    (tmp_path / "bin").mkdir()
    exe = tmp_path / "bin" / "ffmpeg.exe"
    exe.write_bytes(b"")
    assert ffmpeg_mod.find_ffmpeg([tmp_path / "nothing", tmp_path / "bin"]) == str(exe)


def test_find_ffmpeg_on_path(monkeypatch):
    monkeypatch.delenv("SYNCSCREEN_FFMPEG", raising=False)
    monkeypatch.setattr(ffmpeg_mod.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    assert ffmpeg_mod.find_ffmpeg() == "/usr/bin/ffmpeg"


def test_find_ffmpeg_not_found(monkeypatch):
    import builtins

    monkeypatch.delenv("SYNCSCREEN_FFMPEG", raising=False)
    monkeypatch.setattr(ffmpeg_mod.shutil, "which", lambda name: None)
    real_import = builtins.__import__

    def no_imageio(name, *args, **kwargs):
        if name == "imageio_ffmpeg":
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_imageio)
    assert ffmpeg_mod.find_ffmpeg() is None


def test_encoder_probe_without_ffmpeg():
    probe = ffmpeg_mod.EncoderProbe(None)
    assert probe.wait(5) == (None, None)
    assert probe.ready


@pytest.mark.ffmpeg
def test_encoder_probe_skips_broken_encoder(ffmpeg_path):
    broken = ("broken", ["-c:v", "no_such_encoder_xyz"])
    probe = ffmpeg_mod.EncoderProbe(ffmpeg_path, candidates=[broken, LIBX264])
    assert probe.wait(60) == ("libx264", LIBX264[1])


@pytest.mark.ffmpeg
def test_encoder_probe_none_working(ffmpeg_path):
    probe = ffmpeg_mod.EncoderProbe(ffmpeg_path, candidates=[("broken", ["-c:v", "no_such_encoder_xyz"])])
    assert probe.wait(60) == (None, None) and probe.ready


def test_encoder_probe_missing_executable(tmp_path):
    probe = ffmpeg_mod.EncoderProbe(str(tmp_path / "no-ffmpeg.exe"), candidates=[LIBX264])
    assert probe.wait(30) == (None, None)


@pytest.mark.parametrize(("size", "base", "expected"), [
    ((1920, 1080), 40, 40),
    ((1280, 720), 40, 40),  # never below the base rate
    ((2560, 1440), 40, 61),
    ((3840, 2160), 40, 113),
    ((7680, 4320), 40, 150),  # ceiling
    ((0, 0), 40, 40),
])
def test_scaled_rate(size, base, expected):
    assert ffmpeg_mod.scaled_rate(base, *size) == expected


def test_scaled_rate_custom_ceiling():
    assert ffmpeg_mod.scaled_rate(50, 3840, 2160, ceiling=180.0) == 141
    assert ffmpeg_mod.scaled_rate(50, 7680, 4320, ceiling=180.0) == 180


def test_for_size_adjusts_rate_caps():
    nvenc = dict(ffmpeg_mod.ENCODERS)["h264_nvenc"]
    options = ffmpeg_mod.for_size(nvenc, 3840, 2160)
    assert options[options.index("-maxrate") + 1] == "113M"
    assert options[options.index("-bufsize") + 1] == "226M"
    assert nvenc[nvenc.index("-maxrate") + 1] == "40M"  # the table is left as it was
    same = ffmpeg_mod.for_size(nvenc, 1920, 1080)
    assert same == nvenc and same is not nvenc


def test_for_size_leaves_options_without_caps():
    assert ffmpeg_mod.for_size(LIBX264[1], 3840, 2160) == LIBX264[1]


def _option(options, flag):
    return options[options.index(flag) + 1]


def test_final_encoder_hardware():
    nvenc = ffmpeg_mod.final_encoder("h264_nvenc", 3840, 2160)
    assert _option(nvenc, "-c:v") == "h264_nvenc" and _option(nvenc, "-preset") == "p7"
    assert (_option(nvenc, "-cq"), _option(nvenc, "-maxrate"), _option(nvenc, "-bufsize")) == ("17", "141M", "282M")
    assert _option(ffmpeg_mod.final_encoder("h264_nvenc", 1920, 1080), "-maxrate") == "50M"
    qsv = ffmpeg_mod.final_encoder("h264_qsv", 1920, 1080)
    assert (_option(qsv, "-c:v"), _option(qsv, "-preset"), _option(qsv, "-global_quality")) == (
        "h264_qsv", "veryslow", "18")
    amf = ffmpeg_mod.final_encoder("h264_amf", 1920, 1080)
    assert (_option(amf, "-c:v"), _option(amf, "-qp_i"), _option(amf, "-qp_p")) == ("h264_amf", "16", "18")


@pytest.mark.parametrize(("name", "size", "preset"), [
    ("libx264", (1920, 1080), "medium"),
    ("libx264", (1280, 720), "medium"),
    ("libx264", (3840, 2160), "fast"),
    (None, (1920, 1080), "medium"),
    ("h264_videotoolbox", (2560, 1440), "fast"),
])
def test_final_encoder_cpu(name, size, preset):
    options = ffmpeg_mod.final_encoder(name, *size)
    assert _option(options, "-c:v") == "libx264"
    assert _option(options, "-preset") == preset and _option(options, "-crf") == "18"
    assert _option(options, "-pix_fmt") == "yuv420p"


@pytest.mark.ffmpeg
@pytest.mark.parametrize("size", [(320, 240), (3840, 2160)])
def test_final_encoder_cpu_options_run(ffmpeg_path, size):
    import subprocess

    w, h = size
    cmd = [ffmpeg_path, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
           f"color=c=gray:s={w}x{h}:r=30", "-frames:v", "3", *ffmpeg_mod.final_encoder("libx264", w, h),
           "-f", "null", "-"]
    assert subprocess.run(cmd, capture_output=True, timeout=60).returncode == 0


# --- network ---------------------------------------------------------------------------------


def test_load_or_create_key(tmp_path):
    path = tmp_path / "sub" / "key.txt"
    key = network.load_or_create_key(path)
    assert len(key) >= 32 and path.read_text(encoding="utf-8").strip() == key
    assert network.load_or_create_key(path) == key
    path.write_text("  shared-key  \n", encoding="utf-8")
    assert network.load_or_create_key(path) == "shared-key"
    path.write_text("\n", encoding="utf-8")
    regenerated = network.load_or_create_key(path)
    assert regenerated and regenerated != key


def test_peer_request_is_signed():
    client = PeerClient(KEY)
    request = client._request("10.0.0.2:5000", "/api/recording/start", {"session": "s1"})
    assert request.get_method() == "POST" and request.full_url == "http://10.0.0.2:5000/api/recording/start"
    headers = {k.title(): v for k, v in request.header_items()}
    from syncscreen import auth

    verifier = auth.Verifier(KEY)
    assert verifier.verify("POST", "/api/recording/start", request.data, {
        auth.HEADER_TIME: headers["X-Syncscreen-Time"], auth.HEADER_NONCE: headers["X-Syncscreen-Nonce"],
        auth.HEADER_SIGNATURE: headers["X-Syncscreen-Signature"]}) is None
    assert json.loads(request.data) == {"session": "s1"}
    get = client._request("10.0.0.2:5000", "/api/info", headers={"Range": "bytes=10-"})
    assert get.get_method() == "GET" and get.data is None and get.get_header("Range") == "bytes=10-"


def _http_error(code, body=b""):
    return urllib.error.HTTPError("http://x", code, "error", {}, io.BytesIO(body))


def test_http_error_messages():
    assert "key refused" in str(PeerClient._http_error(_http_error(401)))
    assert str(PeerClient._http_error(_http_error(400, b'{"error": "Unknown station"}'))) == "Unknown station"
    assert str(PeerClient._http_error(_http_error(500, b"not json"))) == "HTTP error 500"


def test_http_error_keeps_status_and_data():
    refused = PeerClient._http_error(_http_error(401))
    assert (refused.status, refused.data) == (401, {})
    body = {"error": "Stations unavailable", "unavailable": ["PC-B"]}
    busy = PeerClient._http_error(_http_error(409, json.dumps(body).encode()))
    assert (busy.status, busy.data) == (409, body)
    listed = PeerClient._http_error(_http_error(400, b"[1, 2]"))
    assert (str(listed), listed.status, listed.data) == ("HTTP error 400", 400, {})


def test_peer_error_defaults():
    error = PeerError("unreachable (timed out)")
    assert error.status is None and error.data == {}


def _closed_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_call_unreachable_station():
    with pytest.raises(PeerError, match="unreachable") as caught:
        PeerClient(KEY).call(f"127.0.0.1:{_closed_port()}", "/api/info", timeout=2)
    assert caught.value.status is None


def test_download_unreachable_station(tmp_path, monkeypatch):
    monkeypatch.setattr(network.time, "sleep", lambda s: None)
    with pytest.raises(PeerError, match="interrupted"):
        PeerClient(KEY).download(f"127.0.0.1:{_closed_port()}", "/api/files/s/x.mp4", tmp_path / "x.mp4",
                                 attempts=2)
    assert not (tmp_path / "x.mp4").exists()


def test_local_ip_is_an_address():
    import ipaddress

    ipaddress.ip_address(network.local_ip())


def test_answer_discovery_replies_with_card():
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    network.answer_discovery(lambda: {"name": "PC-D", "port": 5123}, port=port)
    client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    client.settimeout(0.5)
    try:
        reply = None
        for _ in range(20):
            client.sendto(network.DISCOVERY_QUESTION, ("127.0.0.1", port))
            try:
                reply, _ = client.recvfrom(4096)
                break
            except (TimeoutError, ConnectionResetError):
                # Windows reports "port unreachable" this way until the answering thread is listening.
                time.sleep(0.05)
                continue
        assert reply is not None
        assert json.loads(reply) == {"name": "PC-D", "port": 5123}
        client.sendto(b"something else", ("127.0.0.1", port))
        with pytest.raises(socket.timeout):
            client.recvfrom(4096)
    finally:
        client.close()


@pytest.mark.parametrize(("message", "code", "params"), [
    ("Unknown screen 9 on PC-V. Screens of PC-V: [1, 2]", "unknown_screen", {"monitor": "9", "name": "PC-V"}),
    ("Unknown screen 3 on 10.0.0.2:5000", "unknown_screen", {"monitor": "3", "name": "10.0.0.2:5000"}),
    ("Unknown monitor(s) [4] on PC-B", "unknown_screen", {"monitor": "[4]", "name": "PC-B"}),
    ("PC-B: key refused", "key_refused", {"name": "PC-B"}),
    ("something else", None, {}),
])
def test_error_codes(message, code, params):
    from syncscreen import errors

    assert errors.classify(message) == (code, params)
    assert errors.body(message) == {"error": message, "code": code, "params": params}


# --- full color (4:4:4) and sound notices ------------------------------------------------------


def test_final_encoder_full_color():
    nvenc = ffmpeg_mod.final_encoder("h264_nvenc", 3840, 2160, chroma="444")
    assert (_option(nvenc, "-profile:v"), _option(nvenc, "-pix_fmt"), _option(nvenc, "-cq")) == (
        "high444p", "yuv444p", "17")
    for name in ("libx264", "h264_qsv", "h264_amf", None):
        options = ffmpeg_mod.final_encoder(name, 1920, 1080, chroma="444")
        assert (_option(options, "-c:v"), _option(options, "-profile:v"), _option(options, "-pix_fmt")) == (
            "libx264", "high444", "yuv444p")
    assert _option(ffmpeg_mod.final_encoder("libx264", 3840, 2160, chroma="444"), "-preset") == "fast"


def test_full_color_encoders_follow_the_normal_ones():
    names = [name for name, _ in ffmpeg_mod.ENCODERS_444]
    assert names == ["h264_nvenc", "h264_nvenc", "libx264"]
    for _, options in ffmpeg_mod.ENCODERS_444:
        assert "high444p" in options or "high444" in options


@pytest.mark.ffmpeg
def test_encoder_probe_finds_the_full_color_options(ffmpeg_path):
    full = next(entry for entry in ffmpeg_mod.ENCODERS_444 if entry[0] == "libx264")
    probe = ffmpeg_mod.EncoderProbe(ffmpeg_path, candidates=[LIBX264],
                                    candidates_444=[("libx264", ["-c:v", "no_such_encoder_xyz"]), full])
    assert probe.wait(60) == ("libx264", LIBX264[1])
    assert probe.options_444 == full[1]


@pytest.mark.ffmpeg
def test_encoder_probe_without_full_color(ffmpeg_path):
    probe = ffmpeg_mod.EncoderProbe(ffmpeg_path, candidates=[LIBX264],
                                    candidates_444=[("h264_nvenc", ["-c:v", "h264_nvenc"])])
    probe.wait(60)
    assert probe.options_444 is None


@pytest.mark.parametrize(("text", "code", "params"), [
    ("Microphone not recorded on PC-B: no device found", "mic_missing", {"name": "PC-B"}),
    ("Screen sound not recorded on Salle 2: no device found", "screen_sound_missing", {"name": "Salle 2"}),
])
def test_sound_notices_have_codes(text, code, params):
    from syncscreen import errors

    assert errors.classify_notice(text) == (code, params)
