"""Shared fixtures and helpers for the SyncScreen test suite."""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from syncscreen import auth
from syncscreen import ffmpeg as ffmpeg_mod

KEY = "test-key-0123456789abcdef"
OTHER_KEY = "another-key-fedcba9876543210"
LIBX264 = next(entry for entry in ffmpeg_mod.ENCODERS if entry[0] == "libx264")

FFMPEG = ffmpeg_mod.find_ffmpeg()


def _ffprobe() -> str | None:
    found = shutil.which("ffprobe")
    if found:
        return found
    if FFMPEG:
        sibling = Path(FFMPEG).with_name("ffprobe" + Path(FFMPEG).suffix)
        if sibling.is_file():
            return str(sibling)
    return None


FFPROBE = _ffprobe()


def pytest_collection_modifyitems(config, items):
    if FFMPEG:
        return
    skip = pytest.mark.skip(reason="ffmpeg not found")
    for item in items:
        if "ffmpeg" in item.keywords:
            item.add_marker(skip)


# --- ffmpeg helpers ---------------------------------------------------------------------


@pytest.fixture(scope="session")
def ffmpeg_path() -> str:
    if not FFMPEG:
        pytest.skip("ffmpeg not found")
    return FFMPEG


@pytest.fixture
def x264_only(monkeypatch):
    """Every EncoderProbe created during the test only tries libx264 (CPU, no GPU)."""
    monkeypatch.setattr(ffmpeg_mod, "ENCODERS", [LIBX264])


def make_video(path: Path, size: str, seconds: float = 3, fps: int = 30, source: str | None = None) -> Path:
    """Small test video made with lavfi. Lossless luma so frame values survive."""
    lavfi = source or f"testsrc=size={size}:rate={fps}:duration={seconds}"
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", lavfi,
                    "-c:v", "libx264", "-preset", "ultrafast", "-qp", "0", "-pix_fmt", "yuv420p", str(path)],
                   check=True, capture_output=True)
    return path


def count_frames(path: Path) -> int:
    """Number of decoded video frames."""
    if FFPROBE:
        out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-count_frames",
                              "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(path)],
                             check=True, capture_output=True, text=True)
        return int(out.stdout.strip().strip(","))
    import cv2

    cap = cv2.VideoCapture(str(path))
    count = 0
    while cap.read()[0]:
        count += 1
    cap.release()
    return count


def video_size(path: Path) -> tuple[int, int]:
    import cv2

    cap = cv2.VideoCapture(str(path))
    try:
        return int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    finally:
        cap.release()


def luma_means(path: Path, crop: int = 64) -> np.ndarray:
    """Mean luma of a centered square of every frame, decoded by ffmpeg."""
    out = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(path),
                          "-vf", f"crop={crop}:{crop}:(iw-{crop})/2:(ih-{crop})/2,extractplanes=y",
                          "-pix_fmt", "gray", "-f", "rawvideo", "-"], check=True, capture_output=True)
    frames = np.frombuffer(out.stdout, dtype=np.uint8).reshape(-1, crop, crop)
    return frames.reshape(len(frames), -1).mean(axis=1)


# --- signing helpers ----------------------------------------------------------------------


def signed(method: str, path: str, body: bytes = b"", key: str = KEY) -> dict[str, str]:
    return auth.sign(key, method, path, body)


def json_body(data) -> bytes:
    return json.dumps(data).encode("utf-8")


# --- fake network client ----------------------------------------------------------------------


class FakeStream:
    """A host event stream: some states, then heartbeats until closed."""

    def __init__(self, states):
        self.states = list(states)
        self.closed = False

    def __iter__(self):
        for state in self.states:
            yield b"event: state\n"
            yield b"data: " + json.dumps(state).encode() + b"\n"
            yield b"\n"
        while not self.closed:
            time.sleep(0.05)
            yield b": heartbeat\n"

    def read1(self, size=-1):
        if self.closed:
            return b""
        self.closed = True
        return b"--frame\r\n"

    def close(self):
        self.closed = True


class FakePeers:
    """Stands in for PeerClient: records the calls and answers from a table.

    ``answers`` maps a path (without query) to a value, an exception to raise,
    or a function (address, path, data) giving the value."""

    def __init__(self, key=None):
        self.calls: list[tuple[str, str, object]] = []
        self.answers: dict[str, object] = {}
        self.states: list[dict] = []
        self.streams: list[FakeStream] = []
        self.info: dict | None = None

    def call(self, address, path, data=None, timeout=8.0):
        self.calls.append((address, path, data))
        answer = self.answers.get(path.split("?")[0], {"ok": True})
        if isinstance(answer, BaseException):
            raise answer
        if callable(answer):
            return answer(address, path, data)
        return answer

    def open_stream(self, address, path, timeout=6.0):
        self.calls.append((address, path, None))
        answer = self.answers.get(path.split("?")[0])
        if isinstance(answer, BaseException):
            raise answer
        stream = FakeStream(self.states)
        self.streams.append(stream)
        return stream

    def verify_peer(self, address):
        self.calls.append((address, "verify_peer", None))

    def measure_offset(self, address, samples=12):
        from syncscreen import clock

        return (0.0, 0.001, clock.now())

    def paths(self):
        return [path for _, path, _ in self.calls]


def station_info(name="PC-B", port=5000, monitors=2):
    """What /api/info of a ready remote station returns."""
    from syncscreen import PROTOCOL_VERSION

    mons = [{"index": i, "x": 0, "y": 0, "width": 1280, "height": 720, "primary": i == 1}
            for i in range(1, monitors + 1)]
    return {"name": name, "port": port, "version": "test", "protocol": PROTOCOL_VERSION, "monitors": mons,
            "primary_monitor": 1, "qualities": ["native", "1080p"], "captures": {}, "encoder": "libx264",
            "encoder_ready": True, "ffmpeg": True, "free_space": 10 ** 12, "host": None,
            "recording": {"running": False, "session": None, "monitors": [], "error": None}}


# --- web application ------------------------------------------------------------------------


class WebEnv:
    pass


def build_web_env(tmp_path, monkeypatch=None, fake_peers=False, link=None):
    """A station without ffmpeg, its control room and a Flask test client.

    With ``fake_peers``, every outgoing call of the web layer and of the
    control room goes to FakePeers objects instead of the network."""
    from syncscreen import web
    from syncscreen.capture import LocalStation
    from syncscreen.control import ControlRoom
    from syncscreen.network import PeerClient

    env = WebEnv()
    env.recordings = tmp_path / "recordings"
    env.recordings.mkdir(exist_ok=True)
    env.station = LocalStation(env.recordings, None, name="PC-TEST", port=5000, synthetic=True)
    env.web_peers = FakePeers() if fake_peers else None
    env.room_peers = FakePeers() if fake_peers else PeerClient(KEY)
    if fake_peers:
        monkeypatch.setattr(web, "PeerClient", lambda key: env.web_peers)
    env.room = ControlRoom(env.station, env.recordings, env.room_peers, None, director=False)
    env.link = link
    env.app = web.create_app(env.station, env.room, KEY, env.recordings, link=link)
    env.app.testing = True
    env.client = env.app.test_client()
    return env


@pytest.fixture
def web_env(tmp_path):
    env = build_web_env(tmp_path)
    try:
        yield env
    finally:
        env.room.close()


# --- in-process stations served over HTTP ----------------------------------------------------


class RunningStation:
    def __init__(self, root: Path, name: str, ffmpeg: str | None, key: str = KEY):
        from werkzeug.serving import make_server

        from syncscreen.capture import LocalStation
        from syncscreen.control import ControlRoom
        from syncscreen.network import PeerClient
        from syncscreen.web import create_app

        self.recordings = root / name / "recordings"
        self.recordings.mkdir(parents=True)
        self.station = LocalStation(self.recordings, ffmpeg, name=name, port=0, synthetic=True)
        self.room = ControlRoom(self.station, self.recordings, PeerClient(key), ffmpeg, director=False)
        self.app = create_app(self.station, self.room, key, self.recordings)
        self.server = make_server("127.0.0.1", 0, self.app, threaded=True)
        self.port = self.server.server_port
        self.station.port = self.port
        self.address = f"127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()
        self._closed = False

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.server.shutdown()
        self.server.server_close()
        self.room.close()
        if self.station.recording():
            self.station.stop()


def wait_for(predicate, timeout: float, interval: float = 0.1) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


def wait_ready(room, station_id: str = "local", timeout: float = 10.0) -> None:
    """Wait until the control room knows the screens of a station."""
    ok = wait_for(lambda: room.stations[station_id]["monitors"] and room.stations[station_id]["selected"] is not None,
                  timeout)
    assert ok, f"{station_id} never became ready"


def _finalizing() -> bool:
    return any(t.name == "finalize" and t.is_alive() for t in threading.enumerate())


def wait_session_end(room, timeout: float = 180.0) -> str:
    """Wait until the session is over and its files are written. The state
    turns "done" a little before session.json is written, so the assembly
    thread itself is awaited."""
    ok = wait_for(lambda: room.session is not None and room.session["state"] in ("done", "failed")
                  and not _finalizing(), timeout, 0.2)
    assert ok, f"session still {room.session and room.session['state']} after {timeout} s"
    return room.session["state"]


def assert_in_sync(cut_plan, sources, tolerance: int = 1):
    """Every video frame that falls inside a recording shows the frame that
    recording took at that instant (frames past the end are held)."""
    fps, start = cut_plan["fps"], cut_plan["start"]
    from syncscreen import compose

    for seg in cut_plan["segments"]:
        src = sources[seg["station"]]
        for k in range(seg["frames"]):
            instant = start + (seg["first_frame"] + k) / fps
            if not src["t0"] <= instant < src["t_end"]:
                continue
            shown = min(seg["source_frame"] + k, int(src.get("frames") or 10 ** 9) - 1)
            expected = compose.source_frame(src, instant, fps)
            assert abs(shown - expected) <= tolerance, (seg, k, shown, expected)
