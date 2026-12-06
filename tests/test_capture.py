"""Capture helpers, synthetic source, recorder and local station (capture.py)."""
from __future__ import annotations

import json
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from conftest import LIBX264, count_frames, video_size
from syncscreen import capture
from syncscreen.capture import LocalStation, Recorder, SyntheticGrabber, frame_to_jpeg, safe_file_stem, target_size
from syncscreen.ffmpeg import EncoderProbe

# --- sizes and names ----------------------------------------------------------------------


@pytest.mark.parametrize(("screen", "expected"), [
    ((1920, 1080), (1920, 1080)),
    ((3840, 2160), (3840, 2160)),
    ((2560, 1440), (2560, 1440)),
    ((5120, 2880), (3840, 2160)),
    ((2160, 3840), (1214, 2160)),  # portrait 4K: height limited to 2160
    ((1080, 1920), (1080, 1920)),
    ((1365, 767), (1364, 766)),  # odd sides become even
    ((3440, 1440), (3440, 1440)),  # ultra-wide
    ((5120, 1440), (3840, 1080)),
])
def test_target_size_native(screen, expected):
    w, h = target_size(*screen)
    assert (w, h) == expected
    assert w % 2 == 0 and h % 2 == 0
    assert w <= 3840 and h <= 2160


@pytest.mark.parametrize(("screen", "expected"), [
    ((3840, 2160), (1920, 1080)),
    ((2560, 1440), (1920, 1080)),
    ((1080, 1920), (606, 1080)),
    ((1280, 720), (1280, 720)),
    ((3440, 1440), (1920, 802)),
])
def test_target_size_1080p_quality(screen, expected):
    assert target_size(*screen, *capture.QUALITIES["1080p"]) == expected


def test_qualities():
    assert capture.QUALITIES == {"native": (3840, 2160), "max": (3840, 2160), "1080p": (1920, 1080)}
    assert capture.DEFAULT_QUALITY == "native"


def test_target_size_never_below_two():
    assert target_size(1, 1) == (2, 2)
    assert target_size(10000, 3) == (3840, 2)


@pytest.mark.parametrize(("text", "expected"), [
    ("PC-SIM", "PC-SIM"),
    ("PC SIM 01", "PC_SIM_01"),
    ("../../etc/passwd", "etc_passwd"),
    ("a/b\\c:d*e?f", "a_b_c_d_e_f"),
    ("", "station"),
    ("///", "station"),
    ("__x__", "x"),
    (42, "42"),
])
def test_safe_file_stem(text, expected):
    stem = safe_file_stem(text)
    assert stem == expected
    assert "/" not in stem and "\\" not in stem and ".." not in stem


# --- synthetic grabber and JPEG -------------------------------------------------------------


def test_synthetic_grabber_frames():
    grabber = SyntheticGrabber(320, 240, label="TEST")
    assert (grabber.width, grabber.height, grabber.method) == (320, 240, "synthetic")
    first = grabber.grab()
    second = grabber.grab()
    assert first.shape == (240, 320, 4) and first.dtype == np.uint8
    assert not np.array_equal(first, second)
    assert first is not second


def test_synthetic_grabber_default_size():
    frame = SyntheticGrabber().grab()
    assert frame.shape == (720, 1280, 4)


def test_synthetic_grabber_flash_is_white():
    flashing = [False]
    grabber = SyntheticGrabber(64, 48, flashing=lambda: flashing[0])
    assert grabber.grab()[..., :3].mean() < 200
    flashing[0] = True
    assert (grabber.grab() == 255).all()


def test_frame_to_jpeg_downscales():
    data = frame_to_jpeg(SyntheticGrabber(1280, 720).grab(), width=640, quality=70)
    assert data[:2] == b"\xff\xd8" and data[-2:] == b"\xff\xd9"
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    assert image.shape == (360, 640, 3)


def test_frame_to_jpeg_keeps_small_frames():
    data = frame_to_jpeg(SyntheticGrabber(320, 240).grab(), width=640)
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    assert image.shape == (240, 320, 3)


def test_list_monitors_synthetic_has_two_screens():
    monitors = capture.list_monitors(synthetic=True)
    assert [(m["index"], m["width"], m["height"], m["primary"]) for m in monitors] == [
        (1, 1280, 720, True), (2, 1024, 768, False)]


# --- local station without ffmpeg ----------------------------------------------------------


@pytest.fixture
def no_ffmpeg_station(tmp_path):
    return LocalStation(tmp_path / "rec", None, name="PC-X", port=5050, synthetic=True)


def test_station_info_and_preview(no_ffmpeg_station):
    station = no_ffmpeg_station
    station.encoder.wait(5)
    info = station.info()
    assert info["name"] == "PC-X" and info["port"] == 5050
    assert info["primary_monitor"] == 1 and info["ffmpeg"] is False
    assert info["encoder"] is None and info["encoder_ready"] is True
    assert info["qualities"] == ["native", "max", "1080p"]
    assert info["host"] is None
    assert info["recording"]["running"] is False and info["recording"]["monitors"] == []
    jpeg = station.preview(None, width=320)
    assert cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR).shape == (180, 320, 3)
    second = station.preview(2, width=256)
    assert cv2.imdecode(np.frombuffer(second, np.uint8), cv2.IMREAD_COLOR).shape == (192, 256, 3)
    assert station.info()["captures"] == {"1": "synthetic", "2": "synthetic"}
    station.host_info = lambda: {"role": "managed"}
    assert station.info()["host"] == {"role": "managed"}


def test_station_preview_stream(no_ffmpeg_station):
    stream = no_ffmpeg_station.preview_stream(1, width=320, fps=15)
    chunk = next(stream)
    assert chunk.startswith(b"--frame\r\nContent-Type: image/jpeg\r\n")
    stream.close()


def test_station_unknown_monitor(no_ffmpeg_station):
    with pytest.raises(ValueError):
        no_ffmpeg_station.grabber(7)


def test_station_primary_monitor_fallbacks(no_ffmpeg_station):
    station = no_ffmpeg_station
    assert station.primary_monitor() == 1
    assert station.primary_monitor([{"index": 3, "primary": False}, {"index": 4, "primary": False}]) == 3
    assert station.primary_monitor([]) == 1


def test_station_start_without_ffmpeg_fails(no_ffmpeg_station):
    station = no_ffmpeg_station
    with pytest.raises(RuntimeError, match="ffmpeg"):
        station.start("s1", [1])
    assert station.recording() is False
    assert station.session is None and station.records == []
    assert station.recording_state()["running"] is False


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"monitors": [1, 9]}, "Unknown monitor"),
    ({"quality": "8k"}, "Unknown quality"),
])
def test_station_start_refuses_bad_arguments(no_ffmpeg_station, kwargs, message):
    with pytest.raises(ValueError, match=message):
        no_ffmpeg_station.start("s1", **kwargs)
    assert no_ffmpeg_station.session is None


def test_station_orders_without_recording(no_ffmpeg_station):
    station = no_ffmpeg_station
    with pytest.raises(RuntimeError):
        station.stop()
    with pytest.raises(RuntimeError):
        station.stop("s1")
    with pytest.raises(RuntimeError):
        station.add_monitor("s1", 2)
    with pytest.raises(RuntimeError):
        station.remove_monitor("s1", 1)


def test_station_start_refused_when_disk_is_full(no_ffmpeg_station, monkeypatch):
    monkeypatch.setattr(capture, "MIN_FREE_BYTES", 1 << 62)
    with pytest.raises(RuntimeError, match="disk space"):
        no_ffmpeg_station.start("s1", [1])


def test_custom_grabber_factory(tmp_path):
    station = LocalStation(tmp_path, None, name="PC", synthetic=True,
                           grabber_factory=lambda m: SyntheticGrabber(64, 48, "x"))
    assert station.grabber(1).width == 64
    assert station.grabber(1) is station.grabber(1)
    assert station.grabber(2) is not station.grabber(1)


def test_station_flash(no_ffmpeg_station):
    station = no_ffmpeg_station
    assert station.flashing() is False
    assert not (station.grabber(1).grab() == 255).all()
    stamp = station.flash(0.0)  # raised to the 0.05 s minimum
    assert isinstance(stamp, float)
    assert station.flashing() is True
    assert (station.grabber(1).grab() == 255).all()
    time.sleep(0.1)
    assert station.flashing() is False


def test_station_flash_events(no_ffmpeg_station):
    station = no_ffmpeg_station
    events = station.flash_events()
    assert next(events) == ": connected\n\n"
    station.flash(10)  # capped at 2 s
    chunk = next(events)
    assert chunk.startswith("event: flash\ndata: ")
    remaining = float(chunk.split("data: ")[1])
    assert 1.5 < remaining <= 2.0
    events.close()
    assert station._flash_listeners == []


# --- recorder with ffmpeg -------------------------------------------------------------------


@pytest.fixture
def x264_probe(ffmpeg_path):
    probe = EncoderProbe(ffmpeg_path, candidates=[LIBX264])
    assert probe.wait(60) == ("libx264", LIBX264[1])
    return probe


@pytest.mark.ffmpeg
def test_cpu_encoder_records_large_screens_in_1080p(tmp_path, x264_probe):
    """libx264 cannot keep 30 images per second in 4K: it records at most in 1080p."""
    recorder = Recorder(x264_probe)
    started = recorder.start(tmp_path / "big.mp4", SyntheticGrabber(2560, 1440), fps=30, session="s", station="PC")
    try:
        assert (started["width"], started["height"]) == (1920, 1080)
        assert (started["screen_width"], started["quality"]) == (2560, "native")
    finally:
        recorder.stop()


def test_recorder_two_seconds(tmp_path, x264_probe):
    recorder = Recorder(x264_probe)
    path = tmp_path / "s1" / "PC.mp4"
    started = recorder.start(path, SyntheticGrabber(640, 360), fps=30, session="s1", station="PC", monitor=1)
    assert recorder.running and started["t0"] is not None
    assert (started["width"], started["height"], started["encoder"]) == (640, 360, "libx264")
    assert (started["quality"], started["screen_width"], started["screen_height"]) == ("native", 640, 360)
    with pytest.raises(RuntimeError, match="already running"):
        recorder.start(tmp_path / "other.mp4", SyntheticGrabber(64, 48))
    time.sleep(2.0)
    assert recorder.state()["running"] is True
    first = recorder.stop()
    second = recorder.stop()
    assert first == second
    assert recorder.running is False
    assert first["error"] is None
    assert 54 <= first["frames"] <= 66
    assert first["duration"] == pytest.approx(first["frames"] / 30)
    assert first["t_end"] == pytest.approx(first["t0"] + first["duration"])
    assert path.is_file() and path.stat().st_size > 0 and first["size"] == path.stat().st_size
    assert count_frames(path) == first["frames"]
    assert video_size(path) == (640, 360)
    sidecar = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    assert sidecar["frames"] == first["frames"] and sidecar["session"] == "s1"
    state = recorder.state()
    assert state["running"] is False and state["frames"] == first["frames"]


@pytest.mark.ffmpeg
def test_recorder_1080p_quality_scales_down(tmp_path, x264_probe):
    recorder = Recorder(x264_probe)
    path = tmp_path / "big.mp4"
    info = recorder.start(path, SyntheticGrabber(2560, 1440), fps=30, quality="1080p")
    assert (info["width"], info["height"]) == (1920, 1080)
    assert (info["screen_width"], info["screen_height"], info["quality"]) == (2560, 1440, "1080p")
    time.sleep(0.4)
    result = recorder.stop()
    assert result["error"] is None
    assert video_size(path) == (1920, 1080)
    assert count_frames(path) == result["frames"]


class _ResizedGrabber(SyntheticGrabber):
    """Announces one size but delivers frames of another size."""

    def __init__(self, announced, delivered):
        super().__init__(*delivered)
        self.width, self.height = announced


@pytest.mark.ffmpeg
@pytest.mark.parametrize("delivered", [(321, 241), (330, 250)], ids=["odd-crop", "resize"])
def test_recorder_fits_frames_to_even_size(tmp_path, x264_probe, delivered):
    recorder = Recorder(x264_probe)
    path = tmp_path / "odd.mp4"
    info = recorder.start(path, _ResizedGrabber((321, 241), delivered), fps=30)
    time.sleep(0.4)
    result = recorder.stop()
    assert (info["width"], info["height"]) == (320, 240)
    assert result["error"] is None
    assert video_size(path) == (320, 240)
    assert count_frames(path) == result["frames"]


def test_recorder_stop_before_start_returns_none():
    assert Recorder(EncoderProbe(None)).stop() is None


# --- local station recording, several screens ------------------------------------------------


def _names(infos):
    return [Path(i["path"]).name for i in infos]


@pytest.mark.ffmpeg
def test_station_records_several_screens_and_changes_them_live(tmp_path, ffmpeg_path, x264_only):
    station = LocalStation(tmp_path / "rec", ffmpeg_path, name="PC A", synthetic=True)
    started = station.start("s1", [2, 1], controlled_by="10.0.0.2:5000")
    try:
        assert started["session"] == "s1"
        assert _names(started["recordings"]) == ["PC_A_screen1.mp4", "PC_A_screen2.mp4"]
        assert [(i["monitor"], i["width"], i["height"]) for i in started["recordings"]] == [
            (1, 1280, 720), (2, 1024, 768)]
        assert station.recording() and station.active_monitors() == [1, 2]
        assert station.controlled_by == "10.0.0.2:5000"
        with pytest.raises(RuntimeError, match="already running"):
            station.start("s2", [1])
        with pytest.raises(ValueError, match="already recorded"):
            station.add_monitor("s1", 1)
        with pytest.raises(ValueError, match="Unknown monitor"):
            station.add_monitor("s1", 5)
        with pytest.raises(RuntimeError):
            station.add_monitor("s2", 1)
        with pytest.raises(RuntimeError):
            station.remove_monitor("s2", 1)
        time.sleep(0.4)
        # Live removal: screen 2 stops, screen 1 goes on.
        removed = station.remove_monitor("s1", 2)
        assert removed["monitor"] == 2 and removed["frames"] > 0 and removed["t_end"] is not None
        assert station.active_monitors() == [1]
        with pytest.raises(ValueError, match="not being recorded"):
            station.remove_monitor("s1", 2)
        # The last screen cannot be removed: the recording must be stopped instead.
        with pytest.raises(ValueError, match="At least one screen"):
            station.remove_monitor("s1", 1)
        assert station.active_monitors() == [1]
        # Live addition: screen 2 comes back in a new file.
        again = station.add_monitor("s1", 2)
        assert _names([again]) == ["PC_A_screen2_part2.mp4"]
        # The last image of the first period lasts its whole time slot: the
        # second period may begin inside it, never earlier.
        assert again["t0"] >= removed["t_end"] - 1 / removed["fps"]
        state = station.recording_state()
        assert state["running"] and state["session"] == "s1" and state["monitors"] == [1, 2]
        assert len(state["screens"]) == 3
        time.sleep(0.4)
        with pytest.raises(RuntimeError):
            station.stop("s2")
        assert station.recording()
        stopped = station.stop("s1")
    finally:
        if station.recording():
            station.stop()
    assert stopped["session"] == "s1"
    assert sorted(_names(stopped["recordings"])) == [
        "PC_A_screen1.mp4", "PC_A_screen2.mp4", "PC_A_screen2_part2.mp4"]
    assert not station.recording() and station.controlled_by is None
    # Retried by a controller whose first answer was lost: same result.
    assert station.stop("s1") == stopped
    assert station.stop() == stopped
    for info in stopped["recordings"]:
        path = Path(info["path"])
        assert path.parent == tmp_path / "rec" / "s1"
        assert info["error"] is None
        assert count_frames(path) == info["frames"]
        assert video_size(path) == (info["width"], info["height"])
        assert path.with_suffix(".json").is_file()


@pytest.mark.ffmpeg
def test_station_rejoining_a_session_keeps_its_files(tmp_path, ffmpeg_path, x264_only):
    station = LocalStation(tmp_path / "rec", ffmpeg_path, name="PC", synthetic=True)
    first = station.start("s1", [1])
    time.sleep(0.2)
    station.stop("s1")
    second = station.start("s1", [1])
    time.sleep(0.2)
    stopped = station.stop("s1")
    assert _names(first["recordings"]) == ["PC_screen1.mp4"]
    assert _names(second["recordings"]) == ["PC_screen1_part2.mp4"]
    assert _names(stopped["recordings"]) == ["PC_screen1.mp4", "PC_screen1_part2.mp4"]
    # A new session starts from scratch.
    other = station.start("s2", [1])
    station.stop("s2")
    assert _names(other["recordings"]) == ["PC_screen1.mp4"]
    assert _names(station.stop()["recordings"]) == ["PC_screen1.mp4"]
    assert (tmp_path / "rec" / "s1" / "PC_screen1.mp4").is_file()


@pytest.mark.ffmpeg
def test_station_never_overwrites_an_existing_file(tmp_path, ffmpeg_path, x264_only):
    """A station named "final" no longer collides with final.mp4 either."""
    folder = tmp_path / "rec" / "s1"
    folder.mkdir(parents=True)
    (folder / "final_screen1.mp4").write_bytes(b"earlier recording")
    station = LocalStation(tmp_path / "rec", ffmpeg_path, name="final", synthetic=True)
    started = station.start("s1", [1])
    time.sleep(0.2)
    station.stop()
    assert _names(started["recordings"]) == ["final_screen1_part2.mp4"]
    assert (folder / "final_screen1.mp4").read_bytes() == b"earlier recording"
    assert not (folder / "final.mp4").exists()


@pytest.mark.ffmpeg
def test_station_start_rolls_back_when_a_screen_fails(tmp_path, ffmpeg_path, x264_only):
    def factory(monitor):
        if monitor["index"] == 2:
            raise RuntimeError("screen 2 is gone")
        return SyntheticGrabber(320, 240, "x")

    station = LocalStation(tmp_path / "rec", ffmpeg_path, name="PC", synthetic=True, grabber_factory=factory)
    with pytest.raises(RuntimeError, match="screen 2 is gone"):
        station.start("s1", [1, 2])
    assert not station.recording()
    assert station.session is None and station.records == []
    # After a first period, a failed rejoin keeps that period. The file of
    # the failed attempt stays on disk, so the next one gets a new part.
    first = station.start("s1", [1])
    assert _names(first["recordings"]) == ["PC_screen1_part2.mp4"]
    time.sleep(0.2)
    station.stop()
    with pytest.raises(RuntimeError, match="screen 2 is gone"):
        station.start("s1", [1, 2])
    assert not station.recording()
    assert station.session == "s1" and len(station.records) == 1
    assert _names(station.stop("s1")["recordings"]) == ["PC_screen1_part2.mp4"]


@pytest.mark.ffmpeg
def test_station_preview_uses_recording_frame(tmp_path, ffmpeg_path, x264_only):
    station = LocalStation(tmp_path / "rec", ffmpeg_path, name="PC", synthetic=True)
    station.start("s1", [2])
    try:
        recorder = station.active(2)
        assert recorder is not None and recorder.last_frame is not None
        assert station.active(1) is None
        jpeg = station.preview(2, width=256)
        assert cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR).shape == (192, 256, 3)
        assert station.info()["recording"]["running"] is True
    finally:
        station.stop()


# --- full color and sound -------------------------------------------------------------------


@pytest.mark.ffmpeg
def test_max_quality_keeps_every_color(tmp_path, ffmpeg_path):
    from conftest import FFPROBE
    from syncscreen.ffmpeg import ENCODERS_444

    full = next(entry for entry in ENCODERS_444 if entry[0] == "libx264")
    probe = EncoderProbe(ffmpeg_path, candidates=[LIBX264], candidates_444=[full])
    probe.wait(60)
    recorder = Recorder(probe)
    started = recorder.start(tmp_path / "max.mp4", SyntheticGrabber(640, 360), fps=30, quality="max")
    time.sleep(0.5)
    info = recorder.stop()
    assert started["chroma"] == "444" and info["quality"] == "max" and info["error"] is None
    if FFPROBE:
        import subprocess

        pixels = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                 "stream=pix_fmt", "-of", "csv=p=0", str(tmp_path / "max.mp4")],
                                capture_output=True, text=True, check=True).stdout.strip()
        assert pixels == "yuv444p"


@pytest.mark.ffmpeg
def test_max_quality_without_full_color_encoder(tmp_path, ffmpeg_path):
    probe = EncoderProbe(ffmpeg_path, candidates=[LIBX264], candidates_444=[])
    probe.wait(60)
    recorder = Recorder(probe)
    started = recorder.start(tmp_path / "max.mp4", SyntheticGrabber(320, 240), fps=30, quality="max")
    recorder.stop()
    assert started["chroma"] == "420" and started["quality"] == "max"


@pytest.mark.ffmpeg
def test_station_records_its_sound(tmp_path, ffmpeg_path, x264_only):
    station = LocalStation(tmp_path, ffmpeg_path, name="PC-S", synthetic=True)
    assert station.info()["sound_devices"] == {"screen": "Synthetic screen", "mic": "Synthetic mic"}
    with pytest.raises(ValueError, match="Unknown sound source"):
        station.start("s1", [1], sound=["speakers"])
    started = station.start("s1", [1], sound=["mic", "screen"])
    try:
        assert [x["source"] for x in started["sounds"]] == ["screen", "mic"] and started["sound_missing"] == []
        assert [x["file"] for x in started["sounds"]] == ["PC-S_screen_sound.flac", "PC-S_microphone.flac"]
        assert [x["source"] for x in station.recording_state()["sounds"]] == ["screen", "mic"]
        time.sleep(1.0)
    finally:
        stopped = station.stop("s1")
    assert [x["file"] for x in stopped["sounds"]] == ["PC-S_screen_sound.flac", "PC-S_microphone.flac"]
    for info in stopped["sounds"]:
        assert info["t_end"] > info["t0"] and info["samples"] > 0 and info["error"] is None
        assert (tmp_path / "s1" / info["file"]).is_file()
        assert (tmp_path / "s1" / info["file"]).with_suffix(".json").is_file()
    assert station.recording_state()["sounds"] == []
    # The same session again (a station that left and came back): new parts.
    again = station.start("s1", [1], sound=["mic"])
    station.stop("s1")
    assert [x["file"] for x in again["sounds"]] == ["PC-S_microphone_part2.flac"]


@pytest.mark.ffmpeg
def test_station_goes_on_without_a_missing_microphone(tmp_path, ffmpeg_path, x264_only):
    class Broken:
        name = "Broken mic"

        def recorder(self, **kwargs):
            raise RuntimeError("no microphone plugged")

    station = LocalStation(tmp_path, ffmpeg_path, name="PC-S", synthetic=True, sound_factory=lambda s: Broken())
    started = station.start("s1", [1], sound=["mic"])
    try:
        assert started["sounds"] == [] and started["sound_missing"] == ["mic"]
        assert len(started["recordings"]) == 1 and station.recording()
    finally:
        station.stop("s1")
