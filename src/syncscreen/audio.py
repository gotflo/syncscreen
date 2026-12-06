"""Sound recording: the sound of the screen and the sound around it.

"screen" is what the PC plays (the loopback of its default speakers): a
simulator, a video, an alarm. "mic" is the default microphone: the voices
and the room around the screen. Each source of a station goes into its own
FLAC file (lossless, readable even after a crash, and without the delay an
AAC encoder adds at the start: 21 ms, measured), timed by the station clock
like the videos. The final video mixes them on the same
timeline as the images (see ``compose``).

The ``soundcard`` library reads the sound: WASAPI on Windows, PulseAudio on
Linux, Core Audio on macOS (microphone only there: macOS gives no loopback).
"""
from __future__ import annotations

import contextlib
import json
import logging
import math
import queue
import subprocess
import threading
import time
import warnings
from pathlib import Path
from typing import Any

import numpy as np

from syncscreen import clock
from syncscreen.ffmpeg import ABOVE_NORMAL, NO_WINDOW

log = logging.getLogger(__name__)

SOURCES = ("screen", "mic")
RATE = 48000
CHANNELS = 2
# What the sound card keeps while this program is busy elsewhere (capturing
# 4K images, for example). Longer would only delay the stop.
BUFFER_SECONDS = 0.5
# Blocks of sound arrive a little after they were captured. The smallest
# delay over this window (about 100 blocks) is the true one.
WINDOW_SECONDS = 1.0
# A sudden change of that delay bigger than this is sound lost (or doubled):
# it is corrected at once so what follows stays in place.
GAP_SECONDS = 0.05
DEVICES_CACHE_SECONDS = 10.0

NO_DEVICE = {
    "screen": "No sound output to record on this PC",
    "mic": "No microphone on this PC",
}

_devices: tuple[float, dict[str, str | None]] | None = None
_devices_lock = threading.Lock()


def _soundcard() -> Any:
    """The soundcard module, or None when this PC has no sound system for it."""
    try:
        import soundcard
    except Exception as exc:  # noqa: BLE001 - missing library, or no PulseAudio on Linux
        log.info("Sound recording unavailable: %s", exc)
        return None
    # soundcard warns at each lost block; Timing measures and corrects them.
    warnings.filterwarnings("ignore", message="data discontinuity in recording")
    return soundcard


def find_device(source: str) -> Any:
    """The device that records ``source``, or None."""
    sc = _soundcard()
    if sc is None:
        return None
    try:
        if source == "screen":
            return sc.get_microphone(sc.default_speaker().id, include_loopback=True)
        if source == "mic":
            return sc.default_microphone()
    except Exception as exc:  # noqa: BLE001 - no such device here (macOS has no loopback)
        log.info("No device for %s sound: %s", source, exc)
    return None


def available(refresh: bool = False) -> dict[str, str | None]:
    """Name of the device for each source, None when there is none. Kept a
    few seconds: the stations are asked often."""
    global _devices
    with _devices_lock:
        if not refresh and _devices and time.monotonic() - _devices[0] < DEVICES_CACHE_SECONDS:
            return dict(_devices[1])
        found: dict[str, str | None] = {}
        for source in SOURCES:
            device = find_device(source)
            found[source] = (str(getattr(device, "name", "")) or source) if device is not None else None
        _devices = (time.monotonic(), found)
        return dict(found)


def check_sources(sources: Any) -> list[str]:
    """The sound sources asked for, in a fixed order; unknown ones are refused."""
    wanted = {str(x) for x in (sources or [])}
    unknown = sorted(wanted - set(SOURCES))
    if unknown:
        raise ValueError(f"Unknown sound source {', '.join(unknown)}: choose among {', '.join(SOURCES)}")
    return [x for x in SOURCES if x in wanted]


class Timing:
    """Keeps a sound file on the station clock.

    Each block of sound is read a little after it was captured, and that
    delay varies. The smallest delay over a window is the true one. At the
    first window it dates the first sample. Later, a sudden jump of it means
    sound was lost (silence is added) or doubled (sound is removed), so what
    follows stays in place. A slow change is the sound card's own clock
    running a little fast or slow: it is kept here, and the final video fits
    the whole sound to its measured span (see ``compose``)."""

    def __init__(self, rate: int = RATE, window: float = WINDOW_SECONDS, gap: float = GAP_SECONDS):
        self.rate = rate
        self.window = window
        self.gap = gap * rate
        self.start: float | None = None  # perf time of the first sample
        self.written = 0  # samples in the file
        self.corrections = 0
        self._base: float | None = None  # smallest lag of the last window, in samples
        self._low = math.inf
        self._window_end = 0.0
        self._skip = 0  # samples still to remove

    def add(self, now: float, frames: int) -> tuple[int, int]:
        """A block of ``frames`` samples read at ``now`` (perf counter).
        Returns (silence to write before it, samples to drop from its start)."""
        if self.start is None:
            self.start = now - frames / self.rate
            self._window_end = now + self.window
        skip = min(self._skip, frames)
        self._skip -= skip
        self.written += frames - skip
        # Sound still to remove counts as removed: a correction under way is
        # not seen as a new jump.
        lag = (now - self.start) * self.rate - (self.written - self._skip)
        self._low = min(self._low, lag)
        pad = 0
        if now >= self._window_end:
            if self._base is None:
                # The block read the soonest dates the first sample best.
                self.start += self._low / self.rate
                self._base = 0.0
            else:
                jump = self._low - self._base
                if abs(jump) > self.gap:
                    self.corrections += 1
                    if jump > 0:
                        pad = int(round(jump))
                        self.written += pad
                    else:
                        self._skip += int(round(-jump))
                else:
                    self._base = self._low  # follows the sound card's clock
            self._low = math.inf
            self._window_end = now + self.window
        return pad, skip

    def span(self) -> tuple[float, float] | None:
        """Perf times of the first and of the last sample."""
        if self.start is None:
            return None
        lag = self._base if self._base is not None else (0.0 if math.isinf(self._low) else self._low)
        return self.start, self.start + (self.written - self._skip + lag) / self.rate


class AudioRecorder:
    """Records one sound source into a FLAC file, timed by the station clock."""

    def __init__(self, ffmpeg: str | None, source: str, device: Any = None):
        self.ffmpeg = ffmpeg
        self.source = source
        self._device = device
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self._stderr: list[str] = []
        self._timing = Timing()
        self.info: dict[str, Any] | None = None
        self.running = False
        self.error: str | None = None

    def start(self, path: Path, session: str | None = None, station: str | None = None) -> dict[str, Any]:
        with self._lock:
            if self.running:
                raise RuntimeError("This sound is already recorded")
            if not self.ffmpeg:
                raise RuntimeError("ffmpeg is missing on this station")
            device = self._device if self._device is not None else find_device(self.source)
            if device is None:
                raise RuntimeError(NO_DEVICE.get(self.source, "No sound device"))
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            # No probing of the input (its format is given) and every packet
            # written at once: a crash loses only the last few milliseconds.
            cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-probesize", "32", "-analyzeduration", "0",
                   "-f", "f32le", "-ar", str(RATE), "-ac", str(CHANNELS), "-i", "-",
                   "-c:a", "flac", "-sample_fmt", "s16",
                   "-metadata", f"comment=SyncScreen session={session} station={station} sound={self.source}",
                   "-flush_packets", "1", "-f", "flac", str(path)]
            self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.PIPE, creationflags=NO_WINDOW | ABOVE_NORMAL)
            self._stderr = []
            threading.Thread(target=self._read_stderr, args=(self._proc,), daemon=True).start()
            self._stop.clear()
            self._timing = Timing()
            self.error = None
            self.info = {
                "session": session, "station": station, "file": path.name, "path": str(path),
                "source": self.source, "device": str(getattr(device, "name", "") or self.source),
                "rate": RATE, "channels": CHANNELS, "t0": None, "t_end": None, "samples": 0,
                "duration": 0.0, "corrections": 0,
            }
            ready = threading.Event()
            self.running = True
            self._thread = threading.Thread(target=self._loop, args=(device, ready), name=f"sound-{self.source}",
                                            daemon=True)
            self._thread.start()
        if not ready.wait(10) or self.error:
            error = self.error or "the sound did not start"
            self.stop()
            raise RuntimeError(error)
        return dict(self.info)

    def _read_stderr(self, proc: subprocess.Popen) -> None:
        try:
            if proc.stderr is None:
                return
            for line in iter(proc.stderr.readline, b""):
                self._stderr.append(line.decode(errors="ignore").rstrip())
                del self._stderr[:-20]
        except (OSError, ValueError):
            pass

    def _writer(self, blocks: queue.Queue) -> None:
        """Feeds ffmpeg on its own thread, so reading the sound card never waits."""
        if self._proc is None or self._proc.stdin is None:
            raise RuntimeError("ffmpeg is not running")
        pipe = self._proc.stdin
        while True:
            item = blocks.get()
            if item is None:
                return
            if self.error:
                continue
            try:
                pipe.write(item)
            except (OSError, ValueError) as exc:
                details = " | ".join(self._stderr[-3:])
                self.error = f"cannot write the sound to ffmpeg: {exc} {details}".strip()
                log.error(self.error)

    def _loop(self, device: Any, ready: threading.Event) -> None:
        if self.info is None:
            raise RuntimeError("sound recorder not started")
        blocks: queue.Queue = queue.Queue()
        writer = threading.Thread(target=self._writer, args=(blocks,), name="sound-writer", daemon=True)
        writer.start()
        timing = self._timing
        try:
            with device.recorder(samplerate=RATE, channels=CHANNELS, blocksize=int(RATE * BUFFER_SECONDS)) as rec:
                while not self._stop.is_set() and not self.error:
                    data = _frames(rec.record(numframes=None))
                    now = time.perf_counter()
                    if not len(data):
                        time.sleep(0.005)
                        continue
                    pad, skip = timing.add(now, len(data))
                    if pad:
                        blocks.put(bytes(pad * CHANNELS * 4))
                    if skip < len(data):
                        blocks.put(data[skip:].tobytes())
                    self.info["samples"] = timing.written
                    self.info["corrections"] = timing.corrections
                    if not ready.is_set():
                        self.info["t0"] = clock.from_perf(timing.start or now)
                        ready.set()
        except Exception as exc:  # noqa: BLE001 - reported to the user, the videos go on
            self.error = f"sound capture failed: {exc}"
            log.error("Sound recording interrupted: %s", self.error)
        finally:
            blocks.put(None)
            writer.join(30)
            ready.set()

    def stop(self) -> dict[str, Any] | None:
        with self._lock:
            if not self.running:
                return dict(self.info) if self.info else None
            self._stop.set()
        if self._thread:
            self._thread.join(15)
        proc = self._proc
        if proc is not None:
            with contextlib.suppress(OSError):
                if proc.stdin:
                    proc.stdin.close()
            try:
                proc.wait(30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(10)
        with self._lock:
            self.running = False
            info = self.info or {}
            span = self._timing.span()
            if span is not None:
                info["t0"], info["t_end"] = clock.from_perf(span[0]), clock.from_perf(span[1])
                info["duration"] = span[1] - span[0]
            info["samples"] = self._timing.written
            info["corrections"] = self._timing.corrections
            path = Path(info.get("path", ""))
            info["size"] = path.stat().st_size if path.is_file() else 0
            if proc is not None and proc.returncode not in (0, None) and not self.error:
                self.error = "ffmpeg: " + " | ".join(self._stderr[-3:])
            info["error"] = self.error
            with contextlib.suppress(OSError):
                path.with_suffix(".json").write_text(json.dumps(info, indent=2), encoding="utf-8")
            return dict(info)

    def state(self) -> dict[str, Any]:
        info = self.info or {}
        return {"running": self.running, "source": self.source, "file": info.get("file"),
                "device": info.get("device"), "seconds": round(info.get("samples", 0) / RATE, 1),
                "error": self.error}


def _frames(data: Any) -> np.ndarray:
    """Sound as float32 samples, CHANNELS per row."""
    data = np.asarray(data, dtype=np.float32)
    if data.ndim == 1:
        data = data.reshape(-1, 1)
    if data.shape[1] != CHANNELS:
        data = np.repeat(data[:, :1], CHANNELS, axis=1) if data.shape[1] < CHANNELS else data[:, :CHANNELS]
    return np.ascontiguousarray(data)


class SyntheticDevice:
    """A sound source for tests and demonstrations: a quiet tone, with a short
    beep at every whole second of the station clock, so the timing of the
    sound can be checked in the final video."""

    def __init__(self, name: str = "Synthetic sound", frequency: float = 440.0):
        self.name = name
        self.frequency = frequency

    @contextlib.contextmanager
    def recorder(self, samplerate: int = RATE, channels: int = CHANNELS, blocksize: int | None = None):
        yield _SyntheticRecorder(samplerate, channels, self.frequency)


class _SyntheticRecorder:
    def __init__(self, rate: int, channels: int, frequency: float):
        self.rate, self.channels, self.frequency = rate, channels, frequency
        self._next = time.perf_counter()
        self._sample = 0

    def record(self, numframes: int | None = None) -> np.ndarray:
        time.sleep(0.01)
        now = time.perf_counter()
        count = max(0, int((now - self._next) * self.rate))
        self._next += count / self.rate
        index = np.arange(self._sample, self._sample + count)
        self._sample += count
        tone = 0.05 * np.sin(2 * np.pi * self.frequency * index / self.rate)
        # A beep in the first 50 ms of every second of the station clock. Its
        # phase follows that clock too: the beeps of two sources at the same
        # instant add up in a mix, they never cancel out.
        instants = clock.from_perf(now) - (count - 1 - np.arange(count)) / self.rate
        within = instants % 1.0
        tone = np.where(within < 0.05, 0.5 * np.sin(2 * np.pi * 1000 * within), tone)
        return np.repeat(tone.astype(np.float32)[:, None], self.channels, axis=1)
