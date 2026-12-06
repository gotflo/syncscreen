"""Optional LSL output: frame and marker streams, clock conversion, null objects."""
from __future__ import annotations

import logging
import sys
import time
import types
import uuid
from itertools import pairwise
from typing import Any

import pytest

from syncscreen import __version__, lsl

needs_lsl = pytest.mark.skipif(not lsl.available(), reason="pylsl or its native library is not available")


def _station() -> str:
    return f"pytest-{uuid.uuid4().hex[:8]}"


def _connect(stream_name: str) -> Any:
    import pylsl

    infos = pylsl.resolve_byprop("name", stream_name, minimum=1, timeout=5.0)
    assert len(infos) == 1, f"LSL stream {stream_name} not found on this machine"
    inlet = pylsl.StreamInlet(infos[0], processing_flags=0, recover=False)
    inlet.open_stream(timeout=5.0)
    return inlet


def _pull(inlet: Any, n: int, timeout: float = 5.0) -> tuple[list[list[Any]], list[float]]:
    samples: list[list[Any]] = []
    stamps: list[float] = []
    deadline = time.monotonic() + timeout
    while len(samples) < n and time.monotonic() < deadline:
        chunk, chunk_stamps = inlet.pull_chunk(timeout=0.2)
        samples += chunk
        stamps += chunk_stamps
    return samples, stamps


def _channel_labels(desc: Any) -> list[str]:
    labels = []
    channel = desc.child("channels").child("channel")
    while not channel.empty():
        labels.append(channel.child_value("label"))
        channel = channel.next_sibling()
    return labels


# --- Without LSL ------------------------------------------------------------------------------

def test_null_streams_do_nothing(monkeypatch):
    monkeypatch.setenv(lsl.ENV_SWITCH, "0")
    assert not lsl.available()
    frames = lsl.open_frame_stream("PC-1", "session_x", "PC-1.mp4", 30, 1280, 720)
    markers = lsl.open_marker_stream("PC-1")
    assert isinstance(frames, lsl.NullFrameStream)
    assert isinstance(markers, lsl.NullMarkerStream)
    assert not frames.enabled and not markers.enabled
    frames.push(0, 1, time.perf_counter())
    frames.push("bad", None, None)  # type: ignore[arg-type]
    markers.push("switch:PC-1")
    markers.push("marker:start", time.perf_counter())
    assert frames.wait_for_consumers(0.01) is False
    assert markers.wait_for_consumers(0.01) is False
    frames.close()
    frames.close()
    markers.close()


@pytest.mark.parametrize("module", [None, types.SimpleNamespace(local_clock=lambda: 1 / 0)],
                         ids=["pylsl-missing", "liblsl-broken"])
def test_unusable_pylsl_gives_null_streams(monkeypatch, module):
    monkeypatch.delenv(lsl.ENV_SWITCH, raising=False)
    monkeypatch.setitem(sys.modules, "pylsl", module)
    monkeypatch.setattr(lsl, "_loaded", False)
    monkeypatch.setattr(lsl, "_pylsl", None)
    monkeypatch.setattr(lsl, "_offset", 0.0)
    monkeypatch.setattr(lsl, "_offset_spread", float("inf"))
    assert lsl.available() is False
    assert lsl.perf_to_lsl(12.5) == 12.5
    assert isinstance(lsl.open_frame_stream(None, None, "PC.mp4", 30, 640, 480), lsl.NullFrameStream)
    assert isinstance(lsl.open_marker_stream(None), lsl.NullMarkerStream)
    with pytest.raises(RuntimeError):
        lsl.FrameStream("PC", "s", "PC.mp4", 30, 640, 480)


# --- With LSL ---------------------------------------------------------------------------------

@needs_lsl
def test_perf_to_lsl_matches_local_clock():
    import pylsl

    offset, uncertainty = lsl.clock_offset()
    assert uncertainty < 1e-3
    if sys.platform == "win32":
        # Same QueryPerformanceCounter on both sides: the origins match.
        assert abs(offset) < 1e-3
    for _ in range(50):
        before = pylsl.local_clock()
        converted = lsl.perf_to_lsl(time.perf_counter())
        after = pylsl.local_clock()
        assert before - 1e-4 <= converted <= after + 1e-4


@needs_lsl
def test_frame_stream_round_trip():
    import pylsl

    station = _station()
    stream = lsl.open_frame_stream(station, "session_test", f"{station}.mp4", 30, 1280, 720)
    assert isinstance(stream, lsl.FrameStream)
    assert stream.enabled
    assert stream.name == f"SyncScreen-{station}-frames"
    assert stream.source_id == f"syncscreen-{station}-session_test"
    inlet = None
    try:
        inlet = _connect(stream.name)
        info = inlet.info(timeout=5.0)
        assert info.type() == "VideoFrames"
        assert info.channel_count() == 2
        assert info.channel_format() == pylsl.cf_double64
        assert info.nominal_srate() == pylsl.IRREGULAR_RATE
        assert info.source_id() == stream.source_id
        desc = info.desc()
        assert desc.child_value("video_file") == f"{station}.mp4"
        assert desc.child_value("session") == "session_test"
        assert desc.child_value("station") == station
        assert (desc.child_value("fps"), desc.child_value("width"), desc.child_value("height")) == ("30", "1280", "720")
        assert desc.child_value("syncscreen_version") == __version__
        assert _channel_labels(desc) == ["frame_index", "frame_count"]
        assert stream.wait_for_consumers(5.0)

        sent = []
        base = time.perf_counter()
        first = 0
        for k in range(30):
            count = 3 if k % 7 == 3 else 1  # capture fell behind: the image fills several frames
            read_at = base + first / 30 + 0.004 * (k % 3)
            stream.push(first, count, read_at)
            sent.append((first, count, read_at))
            first += count
        samples, stamps = _pull(inlet, 30)
    finally:
        if inlet is not None:
            inlet.close_stream()
        stream.close()

    assert [(int(a), int(b)) for a, b in samples] == [(f, c) for f, c, _ in sent]
    assert stamps == pytest.approx([lsl.perf_to_lsl(t) for *_, t in sent], abs=1e-9)
    assert all(later > earlier for earlier, later in pairwise(stamps))
    assert abs(stamps[0] - pylsl.local_clock()) < 10.0


@needs_lsl
def test_marker_stream_round_trip():
    import pylsl

    station = _station()
    stream = lsl.open_marker_stream(station)
    assert isinstance(stream, lsl.MarkerStream)
    assert stream.name == f"SyncScreen-{station}-markers"
    inlet = None
    try:
        inlet = _connect(stream.name)
        info = inlet.info(timeout=5.0)
        assert info.type() == "Markers"
        assert info.channel_count() == 1
        assert info.channel_format() == pylsl.cf_string
        assert info.nominal_srate() == pylsl.IRREGULAR_RATE
        assert info.desc().child_value("station") == station
        assert stream.wait_for_consumers(5.0)

        texts = ["session_start:session_test"]
        texts += [f"switch:PC-{k % 3}" if k % 2 else f"marker:note {k} début" for k in range(1, 29)]
        texts += ["session_stop:session_test"]
        base = time.perf_counter()
        perf_times = [base + 0.05 * k for k in range(len(texts))]
        for text, perf in zip(texts, perf_times, strict=True):
            stream.push(text, perf)
        before = pylsl.local_clock()
        stream.push("marker:now")
        after = pylsl.local_clock()
        samples, stamps = _pull(inlet, 31)
    finally:
        if inlet is not None:
            inlet.close_stream()
        stream.close()

    assert [s[0] for s in samples] == [*texts, "marker:now"]
    assert stamps[:30] == pytest.approx([lsl.perf_to_lsl(p) for p in perf_times], abs=1e-9)
    assert all(later > earlier for earlier, later in pairwise(stamps[:30]))
    assert before <= stamps[30] <= after


@needs_lsl
def test_push_failures_never_raise_and_are_logged_once(caplog):
    stream = lsl.open_frame_stream(_station(), "session_test", "PC.mp4", 30, 640, 480)
    assert isinstance(stream, lsl.FrameStream)

    class BrokenOutlet:
        def push_sample(self, sample: Any, timestamp: float = 0.0) -> None:
            raise RuntimeError("outlet broken")

        def have_consumers(self) -> bool:
            raise RuntimeError("outlet broken")

        def wait_for_consumers(self, timeout: float) -> bool:
            raise RuntimeError("outlet broken")

    stream._outlet = BrokenOutlet()
    with caplog.at_level(logging.DEBUG, logger="syncscreen.lsl"):
        for k in range(5):
            stream.push(k, 1, time.perf_counter())
        stream.push("bad", None, None)  # type: ignore[arg-type]
        assert stream.wait_for_consumers(0.01) is False
        stream.close()
        stream.push(9, 1, time.perf_counter())
        stream.close()
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(errors) == 1
    assert any("6 samples could not be sent" in r.getMessage() for r in caplog.records)
