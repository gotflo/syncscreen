"""Sound recording (audio.py): timing on the station clock, files, devices."""
from __future__ import annotations

import json
import subprocess
import time

import numpy as np
import pytest

from syncscreen import audio, clock

RATE = audio.RATE


def beep_times(ffmpeg: str, path, threshold: float = 0.3) -> list[float]:
    """Instants (s) where the beeps start in a sound file. A beep already
    going on at the start of the file is cut: it is left out."""
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-map", "a:0", "-f", "f32le", "-ac", "1",
                          "-ar", str(RATE), "-"], capture_output=True, check=True).stdout
    loud = np.abs(np.frombuffer(raw, np.float32)) > threshold
    onsets = np.flatnonzero(loud[1:] & ~loud[:-1]) + 1
    starts = [o for i, o in enumerate(onsets) if i == 0 or o - onsets[i - 1] > RATE // 10]
    if loud[: RATE // 500].any():
        starts = [o for o in starts if o > 0.06 * RATE]
    return [o / RATE for o in starts]


# --- choice of sources -------------------------------------------------------------------------


def test_check_sources_keeps_a_fixed_order():
    assert audio.check_sources(["mic", "screen", "mic"]) == ["screen", "mic"]
    assert audio.check_sources(None) == [] and audio.check_sources([]) == []


def test_check_sources_refuses_unknown():
    with pytest.raises(ValueError, match="Unknown sound source speakers"):
        audio.check_sources(["speakers"])


def test_available_without_sound_system(monkeypatch):
    monkeypatch.setattr(audio, "_soundcard", lambda: None)
    assert audio.available(refresh=True) == {"screen": None, "mic": None}
    assert audio.find_device("mic") is None


def test_available_names_the_devices(monkeypatch):
    class Device:
        def __init__(self, name):
            self.name = name

    monkeypatch.setattr(audio, "find_device", lambda source: Device(f"{source} device") if source == "mic" else None)
    assert audio.available(refresh=True) == {"screen": None, "mic": "mic device"}
    monkeypatch.setattr(audio, "find_device", lambda source: None)
    assert audio.available() == {"screen": None, "mic": "mic device"}  # kept a few seconds
    assert audio.available(refresh=True) == {"screen": None, "mic": None}


@pytest.mark.parametrize(("shape", "expected"), [((480,), (480, 2)), ((480, 1), (480, 2)), ((480, 6), (480, 2))])
def test_frames_always_have_two_channels(shape, expected):
    frames = audio._frames(np.ones(shape))
    assert frames.shape == expected and frames.dtype == np.float32 and frames.flags["C_CONTIGUOUS"]


# --- timing ----------------------------------------------------------------------------------


def feed(timing, start, seconds, block=480, delay=0.002, first_delay=None, drift=0.0):
    """Blocks of ``block`` samples captured from ``start``, each read
    ``delay`` s after its last sample. ``drift``: how much faster the sound
    card runs than the station clock. Returns the (pad, skip) answers."""
    answers = []
    count = int(seconds * RATE / block)
    for i in range(count):
        captured = start + (i + 1) * block / RATE / (1 + drift)
        late = first_delay if i == 0 and first_delay is not None else delay + (0.004 if i % 7 else 0.0)
        answers.append(timing.add(captured + late, block))
    return answers


def test_timing_dates_the_first_sample_by_the_soonest_block():
    timing = audio.Timing()
    assert timing.span() is None
    feed(timing, 100.0, 3.0, first_delay=0.040)
    # The first block came 40 ms late; the soonest ones 2 ms after capture.
    assert timing.start == pytest.approx(100.002, abs=1e-4)
    assert timing.corrections == 0 and timing.written == 3 * RATE
    start, end = timing.span()
    assert end - start == pytest.approx(3.0, abs=1e-3)


def test_timing_fills_lost_sound_with_silence():
    timing = audio.Timing()
    feed(timing, 100.0, 3.0)
    # 200 ms of sound never arrive (the program was too busy), then it goes on.
    answers = []
    for i in range(300):
        captured = 103.2 + (i + 1) * 480 / RATE
        answers.append(timing.add(captured + 0.002, 480))
    assert timing.corrections == 1
    assert sum(pad for pad, _ in answers) == pytest.approx(0.2 * RATE, abs=48)
    start, end = timing.span()
    assert end == pytest.approx(103.2 + 300 * 480 / RATE + 0.002, abs=1e-3)
    assert timing.written == pytest.approx((end - start) * RATE, abs=48)


def test_timing_removes_doubled_sound():
    timing = audio.Timing()
    feed(timing, 100.0, 3.0)
    now = 100.0 + 3.0 + 0.002
    timing.add(now, 9600)  # 200 ms more than the time that passed
    skipped = 0
    for i in range(300):
        _, skip = timing.add(now + (i + 1) * 480 / RATE, 480)
        skipped += skip
    assert timing.corrections == 1
    assert skipped == pytest.approx(9600, abs=48)


def test_timing_keeps_a_slow_clock_drift_for_the_assembly():
    """A sound card 100 millionths fast: no correction during the capture,
    the span tells it and the final video fits the sound to it."""
    timing = audio.Timing()
    answers = feed(timing, 100.0, 120.0, drift=100e-6)
    assert timing.corrections == 0 and all(answer == (0, 0) for answer in answers)
    start, end = timing.span()
    assert timing.written / (end - start) == pytest.approx(RATE * (1 + 100e-6), rel=2e-6)


# --- recorder with ffmpeg ----------------------------------------------------------------------


@pytest.mark.ffmpeg
def test_recorder_beeps_land_on_the_station_clock(tmp_path, ffmpeg_path):
    """The synthetic sound beeps at each whole second of the station clock:
    in the file, the beeps are where t0 says, to the tenth of a millisecond."""
    recorder = audio.AudioRecorder(ffmpeg_path, "mic", audio.SyntheticDevice())
    started = recorder.start(tmp_path / "s" / "PC_microphone.flac", session="s", station="PC")
    assert recorder.running and started["t0"] is not None and started["source"] == "mic"
    with pytest.raises(RuntimeError, match="already recorded"):
        recorder.start(tmp_path / "other.flac")
    time.sleep(3.2)
    assert recorder.state()["running"] and recorder.state()["seconds"] > 2
    info = recorder.stop()
    assert recorder.stop() == info and not recorder.running
    assert info["error"] is None and info["corrections"] == 0
    assert info["samples"] / RATE == pytest.approx(info["t_end"] - info["t0"], abs=0.01)
    assert json.loads((tmp_path / "s" / "PC_microphone.json").read_text(encoding="utf-8"))["t0"] == info["t0"]
    beeps = beep_times(ffmpeg_path, tmp_path / "s" / "PC_microphone.flac")
    first = int(info["t0"]) + 1 - info["t0"]
    expected = [first + k for k in range(int(info["duration"]) + 1)]
    assert len(beeps) >= 2
    for beep in beeps:
        assert min(abs(beep - e) for e in expected) < 0.001, (beep, expected)


@pytest.mark.ffmpeg
def test_recorder_without_device(tmp_path, ffmpeg_path, monkeypatch):
    monkeypatch.setattr(audio, "find_device", lambda source: None)
    with pytest.raises(RuntimeError, match="No microphone"):
        audio.AudioRecorder(ffmpeg_path, "mic").start(tmp_path / "m.flac")
    with pytest.raises(RuntimeError, match="No sound output"):
        audio.AudioRecorder(ffmpeg_path, "screen").start(tmp_path / "s.flac")


def test_recorder_without_ffmpeg(tmp_path):
    with pytest.raises(RuntimeError, match="ffmpeg is missing"):
        audio.AudioRecorder(None, "mic", audio.SyntheticDevice()).start(tmp_path / "m.flac")
    assert audio.AudioRecorder(None, "mic").stop() is None


@pytest.mark.ffmpeg
def test_recorder_reports_a_broken_device(tmp_path, ffmpeg_path):
    class Broken:
        name = "Broken mic"

        def recorder(self, **kwargs):
            raise RuntimeError("device unplugged")

    with pytest.raises(RuntimeError, match="device unplugged"):
        audio.AudioRecorder(ffmpeg_path, "mic", Broken()).start(tmp_path / "m.flac")


def test_synthetic_device_beeps_on_whole_seconds():
    with audio.SyntheticDevice().recorder() as rec:
        blocks = []
        until = time.perf_counter() + 1.2
        while time.perf_counter() < until:
            blocks.append(rec.record())
        end = clock.from_perf(time.perf_counter())
    sound = np.concatenate(blocks)
    assert sound.shape[1] == 2 and sound.dtype == np.float32
    assert 0.3 < np.abs(sound).max() <= 0.5  # a beep was heard
    assert end > 0
