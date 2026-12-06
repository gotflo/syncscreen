"""Screen capture and H.264 recording for the local station.

Capture uses Desktop Duplication (dxcam) on Windows when possible: it stays
smooth while a 3D application keeps the GPU busy. mss (GDI on Windows, X11 or
Quartz elsewhere) is the fallback. A synthetic source produces test frames
without any screen, for tests, CI and demos.

Frame k of a recording shows the screen at t0 + k / fps on the station clock.
When capture falls behind, the last frame is repeated so the video stays on
time. This is what lets several stations be aligned later.
"""
from __future__ import annotations

import contextlib
import inspect
import json
import logging
import queue
import re
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from syncscreen import audio, clock, lsl, pointer, winutil
from syncscreen.ffmpeg import ABOVE_NORMAL, NO_WINDOW, SOFTWARE_ENCODERS, EncoderProbe, for_size

log = logging.getLogger(__name__)

FPS = 30
MIN_FREE_BYTES = 3 * 1024 ** 3
QUEUE_FRAMES = 20
MAX_WIDTH, MAX_HEIGHT = 3840, 2160
# Recording size limits. "native" keeps every pixel of the screen up to 4K
# UHD; "max" also keeps the color of every pixel (4:4:4) when the encoder can,
# for sharp colored text, played with VLC or mpv; "1080p" suits a PC that is
# short of power or disk.
QUALITIES: dict[str, tuple[int, int]] = {"native": (MAX_WIDTH, MAX_HEIGHT), "max": (MAX_WIDTH, MAX_HEIGHT),
                                         "1080p": (1920, 1080)}
DEFAULT_QUALITY = "native"
SAFE_NAME = re.compile(r"[^\w\-]+")
SOUND_STEMS = {"screen": "screen_sound", "mic": "microphone"}  # file name of each sound source


def safe_file_stem(text: str) -> str:
    """A file name stem made only of letters, digits, '-' and '_'."""
    return SAFE_NAME.sub("_", str(text)).strip("_") or "station"


def target_size(width: int, height: int, max_width: int = MAX_WIDTH, max_height: int = MAX_HEIGHT) -> tuple[int, int]:
    """Recording size: the screen size, scaled down only to fit the limit, with even sides."""
    scale = min(1.0, max_width / width, max_height / height)
    w, h = int(width * scale), int(height * scale)
    return max(2, w - w % 2), max(2, h - h % 2)


# --- Monitors -------------------------------------------------------------------

def list_monitors(synthetic: bool = False) -> list[dict[str, Any]]:
    """Monitors as dicts: index, x, y, width, height, primary."""
    if synthetic:
        return [{"index": 1, "x": 0, "y": 0, "width": 1280, "height": 720, "primary": True},
                {"index": 2, "x": 1280, "y": 0, "width": 1024, "height": 768, "primary": False}]
    import mss

    with mss.mss() as sct:
        return [
            {"index": i, "x": m["left"], "y": m["top"], "width": m["width"], "height": m["height"],
             "primary": m["left"] == 0 and m["top"] == 0}
            for i, m in enumerate(sct.monitors) if i > 0
        ]


# --- Frame sources ----------------------------------------------------------------

_dxcam_cameras: dict[tuple[int, int], Any] = {}


def _dxcam_target(x: int, y: int) -> tuple[int, int] | None:
    """(device, output) of the dxcam output whose desktop position is (x, y).

    dxcam does not number outputs like mss, so they are matched by their
    position on the desktop, which both libraries share."""
    import dxcam  # type: ignore[import-not-found]

    outputs = getattr(dxcam, "__factory").outputs
    for d, device_outputs in enumerate(outputs):
        for o, output in enumerate(device_outputs):
            rect = output.desc.DesktopCoordinates
            if int(rect.left) == x and int(rect.top) == y:
                return d, o
    return None


def _dxcam_camera(device: int, output: int):
    import dxcam  # type: ignore[import-not-found]

    key = (device, output)
    if key not in _dxcam_cameras:
        camera = dxcam.create(device_idx=device, output_idx=output, output_color="BGRA")
        if camera is None:
            raise RuntimeError(f"dxcam could not open output {key}")
        _dxcam_cameras[key] = camera
    return _dxcam_cameras[key]


class Grabber:
    """Reads one monitor. Returns BGRA arrays of shape (height, width, 4)."""

    method = "none"
    width = 0
    height = 0
    cursor = True  # draw the mouse pointer, where the grabber can

    def grab(self) -> np.ndarray:  # pragma: no cover - interface
        raise NotImplementedError


class ScreenGrabber(Grabber):
    def __init__(self, monitor: dict[str, Any]):
        self.monitor = monitor
        self._lock = threading.Lock()
        self._mss = threading.local()
        self._camera = None
        self._copy = True
        self._failures = 0
        self._last: np.ndarray | None = None  # last screen image, a new array when the screen changes
        # Neither dxcam nor mss captures the pointer: it is drawn on top.
        self._pointer = pointer.Overlay(monitor, pointer.system_pointer())
        self.method = "mss"
        if winutil.IS_WINDOWS:
            try:
                target = _dxcam_target(monitor["x"], monitor["y"])
                if target is not None:
                    camera = _dxcam_camera(*target)
                    frame = None
                    for _ in range(100):
                        frame = camera.grab()
                        if frame is not None:
                            break
                        time.sleep(0.01)
                    if frame is None:
                        raise RuntimeError("no frame received")
                    self._camera = camera
                    # Recent dxcam versions already return a private copy.
                    self._copy = "copy" not in inspect.signature(camera.grab).parameters
                    self._last = np.array(frame, copy=True)
                    self.method = "dxcam"
            except Exception as exc:  # noqa: BLE001 - any dxcam failure falls back to mss
                log.warning("dxcam unavailable for monitor %s, using mss: %s", monitor["index"], exc)
                self._camera = None
        if self._last is None:
            self._last = self._grab_mss()
        h, w = self._last.shape[:2]
        self.width, self.height = w - w % 2, h - h % 2

    def _grab_mss(self) -> np.ndarray:
        import mss

        sct = getattr(self._mss, "sct", None)
        if sct is None:
            sct = mss.mss()
            self._mss.sct = sct
        m = self.monitor
        shot = sct.grab({"left": m["x"], "top": m["y"], "width": m["width"], "height": m["height"]})
        # A new buffer for every shot, writable: the pointer is drawn straight into it.
        return np.frombuffer(shot.raw, dtype=np.uint8).reshape(shot.height, shot.width, 4)

    def grab(self) -> np.ndarray:
        with self._lock:
            if self._camera is not None:
                try:
                    frame = self._camera.grab()
                    self._failures = 0
                except Exception:  # noqa: BLE001 - dxcam raises various COM errors
                    frame = None
                    self._failures += 1
                    if self._failures > 60:
                        log.warning("dxcam stopped responding, switching to mss")
                        self._camera = None
                        self.method = "mss"
                # None means the screen did not change: keep the previous frame.
                if frame is not None:
                    self._last = np.array(frame, copy=True) if self._copy else frame
            else:
                self._last = self._grab_mss()
            if self._last is None:
                raise RuntimeError("no screen image yet")
            return self._pointer.apply(self._last, self.cursor)


class SyntheticGrabber(Grabber):
    """Moving test pattern with a frame counter. No screen or GPU needed."""

    method = "synthetic"

    def __init__(self, width: int = 1280, height: int = 720, label: str = "SyncScreen",
                 flashing: Callable[[], bool] | None = None):
        self.width, self.height = width, height
        self.label = label
        self.flashing = flashing or (lambda: False)
        self._count = 0
        self._lock = threading.Lock()
        base = np.zeros((height, width, 4), dtype=np.uint8)
        base[..., 0] = np.linspace(80, 160, width, dtype=np.uint8)[None, :]
        base[..., 1] = np.linspace(40, 90, height, dtype=np.uint8)[:, None]
        base[..., 2] = 30
        base[..., 3] = 255
        self._base = base

    def grab(self) -> np.ndarray:
        with self._lock:
            self._count += 1
            if self.flashing():
                return np.full((self.height, self.width, 4), 255, dtype=np.uint8)
            frame = self._base.copy()
            x = (self._count * 8) % self.width
            frame[:, max(0, x - 20):x, :3] = 240
            cv2.putText(frame, f"{self.label}  {self._count:06d}", (40, self.height // 2),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.6, (255, 255, 255, 255), 3, cv2.LINE_AA)
            return frame


def frame_to_jpeg(frame: np.ndarray, width: int = 640, quality: int = 75) -> bytes:
    h, w = frame.shape[:2]
    if width and w > width:
        frame = cv2.resize(frame, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)
    bgr = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
    ok, data = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("JPEG encoding failed")
    return data.tobytes()


# --- Recorder -----------------------------------------------------------------------

class Recorder:
    """Records one grabber into an MP4 file, paced by the station clock."""

    def __init__(self, encoder: EncoderProbe):
        self.encoder = encoder
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self._stderr: list[str] = []
        self._size: tuple[int, int] = (0, 0)
        self._lsl: lsl.FrameOutput = lsl.NullFrameStream()
        self.grabber: Grabber | None = None
        self.info: dict[str, Any] | None = None
        self.running = False
        self.error: str | None = None
        self.last_frame: np.ndarray | None = None

    def start(self, path: Path, grabber: Grabber, fps: int = FPS, session: str | None = None,
              station: str | None = None, monitor: int | None = None,
              quality: str = DEFAULT_QUALITY) -> dict[str, Any]:
        with self._lock:
            if self.running:
                raise RuntimeError("A recording is already running on this station")
            encoder_name, options = self.encoder.wait()
            if not self.encoder.ffmpeg or not options:
                raise RuntimeError("ffmpeg or a working H.264 encoder is missing on this station")
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            limit = QUALITIES.get(quality, QUALITIES[DEFAULT_QUALITY])
            if encoder_name in SOFTWARE_ENCODERS:  # 4K would drop images on the CPU encoder
                limit = min(limit, QUALITIES["1080p"])
            w, h = target_size(grabber.width, grabber.height, *limit)
            self._size = (w, h)
            chroma = "420"
            if quality == "max" and self.encoder.options_444:
                options, chroma = self.encoder.options_444, "444"
            options = for_size(options, w, h)
            cmd = [self.encoder.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                   "-f", "rawvideo", "-pix_fmt", "bgra", "-video_size", f"{w}x{h}",
                   "-framerate", str(fps), "-i", "-",
                   *options, "-g", str(2 * fps),
                   "-metadata", f"creation_time={datetime.now(timezone.utc).isoformat(timespec='milliseconds')}",
                   "-metadata", f"comment=SyncScreen session={session} station={station}",
                   # Fragmented MP4: the file stays readable even after a crash.
                   # Half-second fragments: a crash loses about 1 s instead of 3.
                   "-movflags", "+frag_keyframe+empty_moov+default_base_moof", "-frag_duration", "500000",
                   str(path)]
            self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.PIPE, creationflags=NO_WINDOW | ABOVE_NORMAL)
            self._stderr = []
            threading.Thread(target=self._read_stderr, args=(self._proc,), daemon=True).start()
            self._stop.clear()
            self.error = None
            self.grabber = grabber
            self.info = {
                "session": session, "station": station, "file": path.name, "path": str(path),
                "monitor": monitor, "width": w, "height": h, "fps": fps, "quality": quality,
                "screen_width": grabber.width, "screen_height": grabber.height,
                "capture": grabber.method, "encoder": encoder_name, "chroma": chroma,
                "cursor": bool(getattr(grabber, "cursor", False)),
                "t0": None, "t_end": None, "frames": 0, "repeated": 0,
            }
            # LSL: the timestamp of every frame, so videos align with EEG and other streams.
            self._lsl = lsl.open_frame_stream(station, session, path.name, fps, w, h)
            ready = threading.Event()
            self.running = True
            self._thread = threading.Thread(target=self._loop, args=(fps, ready), name="recorder", daemon=True)
            self._thread.start()
        if not ready.wait(20) or self.error:
            error = self.error or "capture did not start"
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

    def _fit(self, frame: np.ndarray) -> np.ndarray:
        w, h = self._size
        fh, fw = frame.shape[:2]
        if (fh, fw) != (h, w):
            if fh - h in (0, 1) and fw - w in (0, 1):
                frame = frame[:h, :w]  # odd screen size: drop the last row or column
            else:
                frame = cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA)
        return np.ascontiguousarray(frame)

    def _writer(self, frames: queue.Queue) -> None:
        """Feeds ffmpeg on its own thread, so capture stays on time even when
        ffmpeg pauses (for example while a hardware encoder initializes)."""
        if self._proc is None or self._proc.stdin is None:
            raise RuntimeError("ffmpeg is not running")
        pipe = self._proc.stdin
        while True:
            item = frames.get()
            if item is None:
                return
            if self.error:
                continue
            frame, count = item
            try:
                for _ in range(count):
                    pipe.write(frame.data)
            except (OSError, ValueError) as exc:
                details = " | ".join(self._stderr[-3:])
                self.error = f"cannot write to ffmpeg: {exc} {details}".strip()
                log.error(self.error)

    def _loop(self, fps: int, ready: threading.Event) -> None:
        if self.grabber is None or self.info is None:
            raise RuntimeError("recorder not started")
        period = 1.0 / fps
        frames: queue.Queue = queue.Queue(maxsize=QUEUE_FRAMES)
        writer = threading.Thread(target=self._writer, args=(frames,), name="ffmpeg-writer", daemon=True)
        writer.start()
        written = 0
        winutil.raise_thread_priority()
        winutil.keep_awake(True)
        try:
            read_at = time.perf_counter()
            frame = self._fit(self.grabber.grab())
            t0 = read_at
            self.info["t0"] = clock.from_perf(read_at)
            self.last_frame = frame
            ready.set()
            while True:
                # The frame goes into the time slot in which the screen was read.
                # Empty slots before it are filled with the same frame.
                count = max(1, int((read_at - t0) * fps) + 1 - written)
                frames.put((frame, count))
                self._lsl.push(written, count, read_at)
                written += count
                self.info["frames"] = written
                self.info["repeated"] += count - 1
                if self._stop.is_set() or self.error:
                    break
                wait = t0 + written * period - time.perf_counter()
                if wait > 0:
                    time.sleep(wait)
                read_at = time.perf_counter()
                frame = self._fit(self.grabber.grab())
                self.last_frame = frame
        except Exception as exc:  # noqa: BLE001 - reported to the user, recording stops
            self.error = f"capture failed: {exc}"
            log.error("Recording interrupted: %s", self.error)
        finally:
            frames.put(None)
            writer.join(30)
            winutil.keep_awake(False)
            ready.set()

    def stop(self) -> dict[str, Any] | None:
        with self._lock:
            if not self.running:
                return dict(self.info) if self.info else None
            self._stop.set()
        if self._thread:
            self._thread.join(15)
        self._lsl.close()
        proc = self._proc
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(90)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(10)
        with self._lock:
            self.running = False
            info = self.info or {}
            if info.get("t0") is not None:
                info["duration"] = info["frames"] / info["fps"]
                info["t_end"] = info["t0"] + info["duration"]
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
        t0 = info.get("t0")
        duration = (clock.now() - t0) if (self.running and t0) else info.get("duration", 0)
        return {
            "running": self.running, "session": info.get("session"), "file": info.get("file"),
            "monitor": info.get("monitor"), "duration": round(duration or 0, 1), "t0": t0,
            "frames": info.get("frames", 0), "repeated": info.get("repeated", 0),
            "error": self.error, "capture": info.get("capture"), "encoder": info.get("encoder"),
        }


# --- Local station ----------------------------------------------------------------------

class LocalStation:
    """This PC: its monitors, its recorder and the controller driving it."""

    def __init__(self, recordings: Path, ffmpeg: str | None, name: str | None = None,
                 port: int = 5000, synthetic: bool = False,
                 grabber_factory: Callable[[dict[str, Any]], Grabber] | None = None,
                 sound_factory: Callable[[str], Any] | None = None):
        self.recordings = Path(recordings)
        self.name = name or socket.gethostname()
        self.port = port
        self.synthetic = synthetic
        self.encoder = EncoderProbe(ffmpeg)
        # Recordings of the current (or last) session, one per recorded screen
        # and per period: a screen removed then added again gets a new file.
        self.session: str | None = None
        self.records: list[Recorder] = []
        # Sound of the session: one recorder per source and per period.
        self.sounds: list[audio.AudioRecorder] = []
        self._fps = FPS
        self._quality = DEFAULT_QUALITY
        self._cursor = True  # mouse pointer drawn in the recordings
        self._rec_lock = threading.RLock()
        self.controlled_by: str | None = None
        # Who manages this station (see ``host``); set by the web layer.
        self.host_info: Callable[[], dict[str, Any] | None] = lambda: None
        self._grabbers: dict[int, Grabber] = {}
        self._lock = threading.Lock()
        self._flash_until = 0.0
        self._flash_listeners: list[threading.Event] = []
        if grabber_factory is not None:
            self._factory = grabber_factory
        elif synthetic:
            self._factory = lambda m: SyntheticGrabber(m["width"], m["height"], f"{self.name} #{m['index']}",
                                                       self.flashing)
        else:
            self._factory = ScreenGrabber
        # Sound devices: the real ones (None), a test tone on a synthetic station.
        if sound_factory is not None:
            self._sound_factory = sound_factory
        elif synthetic:
            self._sound_factory = lambda source: audio.SyntheticDevice(
                f"Synthetic {source}", 440.0 if source == "screen" else 660.0)
        else:
            self._sound_factory = lambda source: None

    # --- validation flash ---------------------------------------------------------

    def flashing(self) -> bool:
        return time.perf_counter() < self._flash_until

    def flash(self, duration: float = 0.25) -> float:
        """Show a white flash now: on the synthetic screen, and on every open
        flash page (``/flash``) of this station. Returns the station clock time."""
        duration = min(max(duration, 0.05), 2.0)
        self._flash_until = time.perf_counter() + duration
        with self._lock:
            for event in self._flash_listeners:
                event.set()
        return clock.now()

    def flash_events(self) -> Iterator[str]:
        """Server-Sent Events stream telling flash pages when to flash."""
        event = threading.Event()
        with self._lock:
            self._flash_listeners.append(event)
        try:
            yield ": connected\n\n"
            while True:
                if event.wait(5):
                    event.clear()
                    remaining = max(0.0, self._flash_until - time.perf_counter())
                    yield f"event: flash\ndata: {remaining:.3f}\n\n"
                else:
                    yield ": heartbeat\n\n"
        finally:
            with self._lock:
                self._flash_listeners.remove(event)

    def monitors(self) -> list[dict[str, Any]]:
        return list_monitors(self.synthetic)

    def primary_monitor(self, monitors: list[dict[str, Any]] | None = None) -> int:
        mons = monitors if monitors is not None else self.monitors()
        return next((m["index"] for m in mons if m["primary"]), mons[0]["index"] if mons else 1)

    def free_space(self) -> int | None:
        try:
            self.recordings.mkdir(parents=True, exist_ok=True)
            return shutil.disk_usage(self.recordings).free
        except OSError:
            return None

    def grabber(self, index: int) -> Grabber:
        with self._lock:
            if index not in self._grabbers:
                monitors = {m["index"]: m for m in self.monitors()}
                if index not in monitors:
                    raise ValueError(f"Unknown monitor {index} on this station")
                self._grabbers[index] = self._factory(monitors[index])
            return self._grabbers[index]

    # --- recording, one recorder per screen -------------------------------------------

    def recording(self) -> bool:
        return any(r.running for r in self.records)

    def active(self, monitor: int) -> Recorder | None:
        return next((r for r in self.records if r.running and (r.info or {}).get("monitor") == monitor), None)

    def active_monitors(self) -> list[int]:
        return sorted(r.info["monitor"] for r in self.records if r.running and r.info)

    def _start_one(self, session: str, monitor: int) -> dict[str, Any]:
        stem = f"{safe_file_stem(self.name)}_screen{monitor}"
        part = sum(1 for r in self.records if (r.info or {}).get("monitor") == monitor) + 1
        path = self.recordings / session / (f"{stem}.mp4" if part == 1 else f"{stem}_part{part}.mp4")
        while path.exists():  # never overwrite an earlier period, even after a restart
            part += 1
            path = path.with_name(f"{stem}_part{part}.mp4")
        recorder = Recorder(self.encoder)
        grabber = self.grabber(monitor)
        grabber.cursor = self._cursor
        info = recorder.start(path, grabber, self._fps, session=session,
                              station=self.name, monitor=monitor, quality=self._quality)
        self.records.append(recorder)
        return info

    def sound_devices(self) -> dict[str, str | None]:
        """Name of the device of each sound source, None when this PC has none."""
        if self._sound_factory("screen") is not None:
            return {s: str(getattr(self._sound_factory(s), "name", s)) for s in audio.SOURCES}
        return audio.available()

    def _start_sounds(self, session: str, sources: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
        """Start the sound sources not yet recorded. A missing device does not
        stop the videos: it is reported and the recording goes on without it."""
        infos: list[dict[str, Any]] = []
        missing: list[str] = []
        running = {r.source for r in self.sounds if r.running}
        for source in sources:
            if source in running:
                continue
            stem = f"{safe_file_stem(self.name)}_{SOUND_STEMS[source]}"
            part = sum(1 for r in self.sounds if r.source == source) + 1
            path = self.recordings / session / (f"{stem}.flac" if part == 1 else f"{stem}_part{part}.flac")
            while path.exists():
                part += 1
                path = path.with_name(f"{stem}_part{part}.flac")
            recorder = audio.AudioRecorder(self.encoder.ffmpeg, source, self._sound_factory(source))
            try:
                infos.append(recorder.start(path, session=session, station=self.name))
                self.sounds.append(recorder)
            except (RuntimeError, OSError, ValueError) as exc:
                log.warning("Sound %s not recorded: %s", source, exc)
                missing.append(source)
        return infos, missing

    def start(self, session: str, monitors: list[int] | None = None, fps: int = FPS,
              controlled_by: str | None = None, quality: str = DEFAULT_QUALITY,
              cursor: bool = True, sound: list[str] | None = None) -> dict[str, Any]:
        """Start recording the chosen screens (the primary one by default),
        with the mouse pointer unless ``cursor`` is False, and the chosen
        sound sources ("screen", "mic")."""
        with self._rec_lock:
            if self.recording():
                raise RuntimeError("A recording is already running on this station")
            free = self.free_space()
            if free is not None and free < MIN_FREE_BYTES:
                raise RuntimeError(f"Not enough disk space on {self.name}: "
                                   f"{free / 1024 ** 3:.1f} GB free, at least 3 GB needed")
            wanted = sorted({int(m) for m in (monitors or [])}) or [self.primary_monitor()]
            known = {m["index"] for m in self.monitors()}
            unknown = [m for m in wanted if m not in known]
            if unknown:
                raise ValueError(f"Unknown monitor(s) {unknown} on {self.name}")
            # A station that left a session can join it again: its earlier
            # files are kept and the new ones get the next part number.
            earlier = self.records if session == self.session else []
            earlier_sounds = self.sounds if session == self.session else []
            if quality not in QUALITIES:
                raise ValueError(f"Unknown quality {quality}: choose one of {', '.join(QUALITIES)}")
            sources = audio.check_sources(sound)
            self.session, self.records, self._fps, self._quality = session, list(earlier), int(fps), quality
            self.sounds = list(earlier_sounds)
            self._cursor = bool(cursor)
            infos = []
            try:
                for monitor in wanted:
                    infos.append(self._start_one(session, monitor))
            except Exception:
                for recorder in self.records[len(earlier):]:
                    recorder.stop()
                self.records = earlier
                if not earlier:
                    self.session = None
                raise
            sounds, missing = self._start_sounds(session, sources)
            self.controlled_by = controlled_by
            return {"session": session, "recordings": infos, "sounds": sounds, "sound_missing": missing}

    def add_monitor(self, session: str, monitor: int) -> dict[str, Any]:
        """Include one more screen in the running recording, from now on."""
        with self._rec_lock:
            if self.session != session or not self.recording():
                raise RuntimeError("No recording of this session on this station")
            monitor = int(monitor)
            if self.active(monitor):
                raise ValueError(f"Monitor {monitor} is already recorded")
            if monitor not in {m["index"] for m in self.monitors()}:
                raise ValueError(f"Unknown monitor {monitor} on {self.name}")
            return self._start_one(session, monitor)

    def remove_monitor(self, session: str, monitor: int) -> dict[str, Any]:
        """Stop recording one screen; the others keep recording."""
        with self._rec_lock:
            if self.session != session:
                raise RuntimeError("No recording of this session on this station")
            recorder = self.active(int(monitor))
            if recorder is None:
                raise ValueError(f"Monitor {monitor} is not being recorded")
            if len(self.active_monitors()) == 1:
                raise ValueError("At least one screen must stay recorded: stop the recording instead")
            info = recorder.stop()
            if info is None:
                raise RuntimeError(f"Monitor {monitor} gave no recording")
            return info

    def stop(self, session: str | None = None) -> dict[str, Any]:
        """Stop every screen of the session. Calling it again returns the same
        result, so a controller can safely retry when the first answer was
        lost. A request for another session never stops the current one."""
        with self._rec_lock:
            if self.session is None or (session and session != self.session):
                raise RuntimeError("No recording of this session on this station")
            infos = [r.stop() for r in self.records]
            sounds = [r.stop() for r in self.sounds]
            self.controlled_by = None
            return {"session": self.session, "recordings": [i for i in infos if i],
                    "sounds": [i for i in sounds if i]}

    def recording_state(self) -> dict[str, Any]:
        states = [r.state() for r in self.records]
        running = [s for s in states if s["running"]]
        return {
            "running": bool(running), "session": self.session, "monitors": self.active_monitors(),
            "duration": max((s["duration"] for s in running), default=0),
            "frames": sum(s["frames"] for s in running), "repeated": sum(s["repeated"] for s in running),
            "error": next((s["error"] for s in running if s["error"]), None),
            "screens": states, "sounds": [r.state() for r in self.sounds if r.running],
        }

    def preview(self, monitor: int | None = None, width: int = 640, quality: int = 75) -> bytes:
        index = int(monitor or self.primary_monitor())
        recorder = self.active(index)
        if recorder is not None and recorder.last_frame is not None:
            frame = recorder.last_frame
        else:
            frame = self.grabber(index).grab()
        return frame_to_jpeg(frame, width, quality)

    def preview_stream(self, monitor: int | None = None, width: int = 640, fps: int = 10) -> Iterator[bytes]:
        """Continuous MJPEG preview."""
        period = 1.0 / max(1, min(fps, 15))
        while True:
            started = time.perf_counter()
            jpeg = self.preview(monitor, width, quality=70)
            yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                   + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
            time.sleep(max(0.0, period - (time.perf_counter() - started)))

    def info(self) -> dict[str, Any]:
        from syncscreen import PROTOCOL_VERSION, __version__

        monitors = self.monitors()
        return {
            "name": self.name, "port": self.port, "version": __version__, "protocol": PROTOCOL_VERSION,
            "monitors": monitors, "primary_monitor": self.primary_monitor(monitors),
            "qualities": list(QUALITIES), "sound_devices": self.sound_devices(),
            "captures": {str(i): g.method for i, g in self._grabbers.items()},
            "encoder": self.encoder.name, "encoder_ready": self.encoder.ready,
            "ffmpeg": bool(self.encoder.ffmpeg), "recording": self.recording_state(),
            "controlled_by": self.controlled_by, "clock": clock.now(), "free_space": self.free_space(),
            "host": self.host_info(),
        }
