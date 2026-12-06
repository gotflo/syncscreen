"""Optional Lab Streaming Layer (LSL) output.

Following the advice of Kothe et al. (2025) for video, frames stay in the
local MP4 file and only their time stamps travel over LSL. Each recording
station publishes one ``VideoFrames`` stream and the control room publishes
one ``Markers`` stream (switches, user markers, session start and stop).
LabRecorder stores them with the EEG, ECG or eye tracking streams, all on the
LSL clock, so every video frame can be placed on their time axis.

Frame stream: one sample per screen read, time-stamped with the instant the
screen was read. Its two channels are the index, in the video file, of the
first frame that shows this image, and the number of frames written for it
(more than one when capture fell behind and the image was repeated). Frame k
of the file therefore shows the image of the last sample whose first index
is at most k.

Marker stream: one string channel, with texts such as ``switch:<station>``,
``marker:<text>``, ``session_start:<name>`` and ``session_stop:<name>``.

Everything here is optional. Without pylsl or its native liblsl library, or
when the environment variable ``SYNCSCREEN_LSL`` is ``0``, the factories
return null streams that do nothing. No LSL error ever reaches the caller:
a failure is logged once, then ignored.
"""
from __future__ import annotations

import logging
import os
import socket
import threading
import time
from collections.abc import Callable, Sequence
from typing import Any, Protocol

from syncscreen import __version__

log = logging.getLogger(__name__)

ENV_SWITCH = "SYNCSCREEN_LSL"
FRAME_STREAM_TYPE = "VideoFrames"
MARKER_STREAM_TYPE = "Markers"
FRAME_CHANNELS = ("frame_index", "frame_count")
OFFSET_ROUNDS = 200
# Time left to connected inlets to receive the last samples before an outlet is destroyed.
CLOSE_LINGER = 0.5

_load_lock = threading.Lock()
_loaded = False
_pylsl: Any = None
_offset = 0.0
_offset_spread = float("inf")


# --- Library and clock ----------------------------------------------------------------

def _disabled_by_env() -> bool:
    return os.environ.get(ENV_SWITCH, "").strip().lower() in ("0", "false", "no", "off")


def _measure_offset(lsl_clock: Callable[[], float], rounds: int = OFFSET_ROUNDS) -> tuple[float, float]:
    """Offset ``lsl_clock() - time.perf_counter()`` and its uncertainty.

    Each round reads the LSL clock between two perf_counter readings. The
    round with the shortest bracket is kept: its midpoint is the best
    estimate of the perf_counter instant matching the LSL reading."""
    best_offset, best_spread = 0.0, float("inf")
    for _ in range(rounds):
        before = time.perf_counter()
        lsl_now = lsl_clock()
        after = time.perf_counter()
        if after - before < best_spread:
            best_offset, best_spread = lsl_now - (before + after) / 2, after - before
    return best_offset, best_spread


def _load() -> Any:
    """The pylsl module, loaded once, or None if it cannot be used."""
    global _loaded, _pylsl, _offset, _offset_spread
    with _load_lock:
        if _loaded:
            return _pylsl
        _loaded = True
        try:
            import pylsl  # type: ignore[import-not-found]

            if not pylsl.local_clock() > 0:
                raise RuntimeError("pylsl.local_clock() returned no time")
            _offset, _offset_spread = _measure_offset(pylsl.local_clock)
            _pylsl = pylsl
            log.info("LSL output available (liblsl %s), perf_counter to LSL offset %.6f s +/- %.1e s",
                     pylsl.library_version(), _offset, _offset_spread / 2)
        except ModuleNotFoundError as exc:
            if exc.name != "pylsl":
                log.warning("LSL output disabled, pylsl cannot be imported: %s", exc)
            else:
                log.debug("LSL output disabled: pylsl is not installed")
        except Exception as exc:  # noqa: BLE001 - pylsl raises RuntimeError or OSError when liblsl is missing
            log.warning("LSL output disabled, pylsl or its native library cannot be used: %s", exc)
        return _pylsl


def available() -> bool:
    """True if pylsl can be imported and its native library works.

    Also False when the environment variable ``SYNCSCREEN_LSL`` is 0, false,
    no or off, so a station can opt out even with pylsl installed."""
    if _disabled_by_env():
        return False
    return _load() is not None


def clock_offset() -> tuple[float, float]:
    """``(offset, uncertainty)`` in seconds, with ``LSL time = perf_counter time + offset``.

    The uncertainty is half of the tightest bracket measured. Without pylsl
    the offset is 0 and the uncertainty infinite."""
    if not _loaded:
        _load()
    return _offset, _offset_spread / 2


def perf_to_lsl(perf_value: float) -> float:
    """Convert a ``time.perf_counter()`` reading to the LSL clock (``pylsl.local_clock()``).

    Why a constant offset is enough: both clocks are monotonic and read on
    the same machine. On Windows they even read the same counter. Python's
    ``perf_counter`` calls ``QueryPerformanceCounter()`` (see
    ``time.get_clock_info("perf_counter")``). ``pylsl.local_clock()`` calls
    liblsl's ``lsl_local_clock()``, which reads ``std::chrono::steady_clock``
    (liblsl ``src/common.cpp``), and Microsoft documents that its
    ``steady_clock`` wraps ``QueryPerformanceCounter``. The LSL documentation
    describes this clock as monotonic, counting seconds from an arbitrary
    origin, unrelated to the time of day. Both clocks therefore advance at
    the same rate and never jump: their difference stays fixed, close to 0,
    and the measured offset only absorbs the different origins. On Linux
    both use ``CLOCK_MONOTONIC``. Elsewhere the offset is measured anyway.

    The offset is measured once, when pylsl is loaded, from many crossed
    readings, keeping the tightest (see ``clock_offset``). Without pylsl the
    value is returned unchanged."""
    if not _loaded:
        _load()
    return perf_value + _offset


# --- Streams ---------------------------------------------------------------------------------

class FrameOutput(Protocol):
    """What the recorder needs: a real ``FrameStream`` or a ``NullFrameStream``."""

    enabled: bool
    name: str

    def push(self, first_frame_index: int, count: int, perf_time: float) -> None: ...

    def wait_for_consumers(self, timeout: float) -> bool: ...

    def close(self) -> None: ...


class MarkerOutput(Protocol):
    """What the control room needs: a real ``MarkerStream`` or a ``NullMarkerStream``."""

    enabled: bool
    name: str

    def push(self, text: str, perf_time: float | None = None) -> None: ...

    def wait_for_consumers(self, timeout: float) -> bool: ...

    def close(self) -> None: ...


def _require_pylsl() -> Any:
    pylsl = _load()
    if pylsl is None:
        raise RuntimeError("pylsl is not available")
    return pylsl


def _describe_channels(pylsl_info: Any, labels: Sequence[str], unit: str) -> None:
    channels = pylsl_info.desc().append_child("channels")
    for label in labels:
        channel = channels.append_child("channel")
        channel.append_child_value("label", label)
        channel.append_child_value("unit", unit)


class _Stream:
    """One pylsl outlet. Pushes never raise: the first failure is logged, later ones are ignored."""

    enabled = True
    _convert: Callable[[Any], Any] = float

    def __init__(self, pylsl: Any, info: Any) -> None:
        self._pylsl = pylsl
        self.name: str = info.name()
        self.source_id: str = info.source_id()
        self._lock = threading.Lock()
        self._failures = 0
        self._outlet: Any = pylsl.StreamOutlet(info)

    def _send(self, values: Sequence[Any], perf_time: float | None) -> None:
        with self._lock:
            if self._outlet is None:
                return
            try:
                sample = [self._convert(v) for v in values]
                stamp = self._pylsl.local_clock() if perf_time is None else perf_to_lsl(perf_time)
                self._outlet.push_sample(sample, stamp)
            except Exception:  # noqa: BLE001 - LSL must never interrupt the caller
                self._failures += 1
                if self._failures == 1:
                    log.exception("LSL stream %s: push failed, later failures will not be logged", self.name)

    def wait_for_consumers(self, timeout: float) -> bool:
        """Wait until an inlet (for example LabRecorder) is connected. False on timeout or failure."""
        outlet = self._outlet
        if outlet is None:
            return False
        try:
            return bool(outlet.wait_for_consumers(timeout))
        except Exception:  # noqa: BLE001 - LSL must never interrupt the caller
            return False

    def close(self) -> None:
        """Destroy the outlet. Later pushes do nothing. Calling it again does nothing."""
        with self._lock:
            outlet, self._outlet = self._outlet, None
        if outlet is None:
            return
        try:
            if outlet.have_consumers():
                time.sleep(CLOSE_LINGER)
        except Exception:  # noqa: BLE001 - LSL must never interrupt the caller
            log.debug("LSL stream %s: consumer check failed", self.name, exc_info=True)
        if self._failures:
            log.warning("LSL stream %s: %d samples could not be sent", self.name, self._failures)
        del outlet  # pylsl destroys the outlet when its last reference goes


class FrameStream(_Stream):
    """``VideoFrames`` outlet of one station's recording.

    Two double channels per sample: index in the video file of the first
    frame showing the image, and number of frames written for it. The time
    stamp is the instant the screen was read, on the LSL clock."""

    _convert = float

    def __init__(self, station: str, session: str, video_file: str, fps: float, width: int, height: int) -> None:
        pylsl = _require_pylsl()
        info = pylsl.StreamInfo(name=f"SyncScreen-{station}-frames", type=FRAME_STREAM_TYPE,
                                channel_count=len(FRAME_CHANNELS), nominal_srate=pylsl.IRREGULAR_RATE,
                                channel_format=pylsl.cf_double64, source_id=f"syncscreen-{station}-{session}")
        desc = info.desc()
        for key, value in (("video_file", video_file), ("session", session), ("station", station),
                           ("fps", fps), ("width", width), ("height", height),
                           ("syncscreen_version", __version__)):
            desc.append_child_value(key, str(value))
        _describe_channels(info, FRAME_CHANNELS, "frames")
        super().__init__(pylsl, info)

    def push(self, first_frame_index: int, count: int, perf_time: float) -> None:
        """Publish one screen read: frames ``first_frame_index`` to ``first_frame_index + count - 1``,
        read at ``perf_time`` (a ``time.perf_counter()`` value)."""
        self._send((first_frame_index, count), perf_time)


class MarkerStream(_Stream):
    """``Markers`` outlet of a control room: one string channel."""

    _convert = str

    def __init__(self, station: str) -> None:
        pylsl = _require_pylsl()
        info = pylsl.StreamInfo(name=f"SyncScreen-{station}-markers", type=MARKER_STREAM_TYPE,
                                channel_count=1, nominal_srate=pylsl.IRREGULAR_RATE,
                                channel_format=pylsl.cf_string, source_id=f"syncscreen-{station}-markers")
        desc = info.desc()
        desc.append_child_value("station", station)
        desc.append_child_value("syncscreen_version", __version__)
        _describe_channels(info, ("marker",), "")
        super().__init__(pylsl, info)

    def push(self, text: str, perf_time: float | None = None) -> None:
        """Publish ``text``, stamped at ``perf_time`` (a ``time.perf_counter()`` value) or now."""
        self._send((text,), perf_time)


class _NullStream:
    """Stands in for a stream when LSL is not available. Does nothing."""

    enabled = False
    name = ""
    source_id = ""

    def wait_for_consumers(self, timeout: float) -> bool:
        return False

    def close(self) -> None:
        return None


class NullFrameStream(_NullStream):
    def push(self, first_frame_index: int, count: int, perf_time: float) -> None:
        return None


class NullMarkerStream(_NullStream):
    def push(self, text: str, perf_time: float | None = None) -> None:
        return None


# --- Factories ---------------------------------------------------------------------------------

def _label(value: str | None, fallback: str) -> str:
    text = str(value).strip() if value is not None else ""
    return text or fallback


def open_frame_stream(station: str | None, session: str | None, video_file: str, fps: float,
                      width: int, height: int) -> FrameOutput:
    """A ``FrameStream``, or a ``NullFrameStream`` if LSL is unavailable or the outlet cannot be made.

    ``station`` defaults to the host name. Never raises."""
    if not available():
        return NullFrameStream()
    try:
        return FrameStream(_label(station, socket.gethostname()), _label(session, "session"),
                           str(video_file), fps, int(width), int(height))
    except Exception:  # noqa: BLE001 - recording goes on without LSL
        log.warning("LSL frame stream could not be opened, recording without it", exc_info=True)
        return NullFrameStream()


def open_marker_stream(station: str | None) -> MarkerOutput:
    """A ``MarkerStream``, or a ``NullMarkerStream`` if LSL is unavailable or the outlet cannot be made.

    ``station`` defaults to the host name. Never raises."""
    if not available():
        return NullMarkerStream()
    try:
        return MarkerStream(_label(station, socket.gethostname()))
    except Exception:  # noqa: BLE001 - the control room goes on without LSL
        log.warning("LSL marker stream could not be opened, continuing without it", exc_info=True)
        return NullMarkerStream()
