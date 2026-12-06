"""Locating ffmpeg and choosing the best H.264 encoder available on this PC."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
from pathlib import Path

log = logging.getLogger(__name__)

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ABOVE_NORMAL = getattr(subprocess, "ABOVE_NORMAL_PRIORITY_CLASS", 0)

# Colors of HD video are read as BT.709 by browsers, VLC and the Windows
# player. Without this conversion and its tags, colors shift (up to 39 RGB
# levels on pure green, measured).
BT709_TAGS = "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv"


def bt709(pixel_format: str) -> list[str]:
    """Filter that converts the screen's RGB to BT.709 video and tags it."""
    return ["-vf", f"scale=out_color_matrix=bt709:out_range=tv,format={pixel_format},{BT709_TAGS}"]


_NVENC = ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", "17", "-b:v", "0",
          "-maxrate", "40M", "-bufsize", "80M", "-profile:v", "high"]

# Tried in this order. Hardware encoders barely load the CPU, which matters on
# a PC that also runs a 3D simulator. Each entry: (name, encoder options).
# NVENC takes the screen's BGRA pixels itself and converts them on the GPU
# (1.3 to 2.1 fewer CPU cores at 4K30, measured); it tags its output, and the
# final video is converted to BT.709. Older drivers get the CPU conversion.
ENCODERS: list[tuple[str, list[str]]] = [
    ("h264_nvenc", _NVENC),
    ("h264_nvenc", [*bt709("yuv420p"), *_NVENC]),
    ("h264_qsv", [*bt709("nv12"), "-c:v", "h264_qsv", "-preset", "medium", "-global_quality", "20"]),
    ("h264_amf", [*bt709("nv12"), "-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp",
                  "-qp_i", "18", "-qp_p", "20"]),
    ("h264_videotoolbox", [*bt709("nv12"), "-c:v", "h264_videotoolbox", "-q:v", "65"]),
    ("libx264", [*bt709("yuv420p"), "-c:v", "libx264", "-preset", "veryfast", "-crf", "16"]),
]
# The CPU encoder cannot keep 4K at 30 images per second (28 measured on
# scrolling text): it records at most in 1080p.
SOFTWARE_ENCODERS = {"libx264"}

# "max" quality: every pixel keeps its own color (4:4:4), so colored text,
# thin colored lines and instruments stay sharp (measured: color error on
# colored text 2.9 down to 0.3, for 6 to 22 % more data). Graphics cards do
# not decode it and the Windows player does not play it: VLC or mpv do.
# Same order as ENCODERS; only the entries of the encoder found are tried.
ENCODERS_444: list[tuple[str, list[str]]] = [
    ("h264_nvenc", [*_NVENC[:-1], "high444p", "-rgb_mode", "yuv444"]),
    ("h264_nvenc", [*bt709("yuv444p"), *_NVENC[:-1], "high444p"]),
    ("libx264", [*bt709("yuv444p"), "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                 "-profile:v", "high444"]),
]


REFERENCE_PIXELS = 1920 * 1080


def scaled_rate(base_mbps: float, width: int, height: int, ceiling: float = 150.0) -> int:
    """Bit rate cap for a picture size: 4K needs more than 1080p, though not
    four times more (bits grow slower than pixels for the same sharpness)."""
    ratio = max(width * height, 1) / REFERENCE_PIXELS
    return int(min(max(base_mbps * ratio ** 0.75, base_mbps), ceiling))


def for_size(options: list[str], width: int, height: int) -> list[str]:
    """Encoder options with their rate caps adjusted to the picture size."""
    rate = scaled_rate(40, width, height)
    out = list(options)
    for flag, value in (("-maxrate", f"{rate}M"), ("-bufsize", f"{2 * rate}M")):
        if flag in out:
            out[out.index(flag) + 1] = value
    return out


def final_encoder(name: str | None, width: int, height: int, chroma: str = "420") -> list[str]:
    """Options for the final video: the best quality this PC encodes in a
    reasonable time. Hardware encoders keep 4K assembly fast. ``chroma``
    "444" keeps full color resolution (NVENC, else libx264)."""
    rate = scaled_rate(50, width, height, ceiling=180.0)
    if chroma == "444":
        if name == "h264_nvenc":
            return ["-c:v", "h264_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "vbr", "-cq", "17", "-b:v", "0",
                    "-maxrate", f"{rate}M", "-bufsize", f"{2 * rate}M", "-profile:v", "high444p",
                    "-pix_fmt", "yuv444p"]
        preset = "medium" if width * height <= REFERENCE_PIXELS else "fast"
        return ["-c:v", "libx264", "-preset", preset, "-crf", "18", "-profile:v", "high444", "-pix_fmt", "yuv444p"]
    if name == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "vbr", "-cq", "17", "-b:v", "0",
                "-maxrate", f"{rate}M", "-bufsize", f"{2 * rate}M", "-profile:v", "high", "-pix_fmt", "yuv420p"]
    if name == "h264_qsv":
        return ["-c:v", "h264_qsv", "-preset", "veryslow", "-global_quality", "18", "-pix_fmt", "nv12"]
    if name == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp", "-qp_i", "16", "-qp_p", "18",
                "-pix_fmt", "nv12"]
    preset = "medium" if width * height <= REFERENCE_PIXELS else "fast"
    return ["-c:v", "libx264", "-preset", preset, "-crf", "18", "-profile:v", "high", "-pix_fmt", "yuv420p"]


def find_ffmpeg(extra_dirs: list[Path] | None = None) -> str | None:
    """Return the path of an ffmpeg executable, or None.

    Order: the SYNCSCREEN_FFMPEG environment variable, ffmpeg in one of
    ``extra_dirs``, ffmpeg on the PATH, then the binary shipped by the
    optional ``imageio-ffmpeg`` package."""
    env = os.environ.get("SYNCSCREEN_FFMPEG")
    if env and Path(env).is_file():
        return env
    for folder in extra_dirs or []:
        for name in ("ffmpeg.exe", "ffmpeg"):
            candidate = Path(folder) / name
            if candidate.is_file():
                return str(candidate)
    on_path = shutil.which("ffmpeg")
    if on_path:
        return on_path
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - optional dependency, any failure means "not found"
        return None


class EncoderProbe:
    """Finds, in the background, the first encoder that works on this PC."""

    def __init__(self, ffmpeg: str | None, candidates: list[tuple[str, list[str]]] | None = None,
                 candidates_444: list[tuple[str, list[str]]] | None = None):
        self.ffmpeg = ffmpeg
        self.name: str | None = None
        self.options: list[str] | None = None
        self.options_444: list[str] | None = None  # "max" quality, None when this PC cannot
        self._candidates = candidates if candidates is not None else ENCODERS
        self._candidates_444 = candidates_444 if candidates_444 is not None else ENCODERS_444
        self._done = threading.Event()
        threading.Thread(target=self._probe, name="encoder-probe", daemon=True).start()

    def _probe(self) -> None:
        try:
            if not self.ffmpeg:
                log.error("ffmpeg not found: install it or set SYNCSCREEN_FFMPEG")
                return
            for name, options in self._candidates:
                if self._works(options):
                    self.name, self.options = name, options
                    log.info("Video encoder: %s", name)
                    self.options_444 = next((o for n, o in self._candidates_444 if n == name and self._works(o)),
                                            None)
                    return
            log.error("No working H.264 encoder found in %s", self.ffmpeg)
        finally:
            self._done.set()

    def _works(self, options: list[str]) -> bool:
        """True when ffmpeg encodes a few images with these options."""
        cmd = [str(self.ffmpeg), "-hide_banner", "-loglevel", "error",
               "-f", "lavfi", "-i", "color=c=gray:s=1920x1080:r=30,format=bgra",
               "-frames:v", "10", *options, "-f", "null", "-"]
        try:
            result = subprocess.run(cmd, capture_output=True, timeout=30, creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return result.returncode == 0

    @property
    def ready(self) -> bool:
        return self._done.is_set()

    def wait(self, timeout: float = 90.0) -> tuple[str | None, list[str] | None]:
        self._done.wait(timeout)
        return self.name, self.options
