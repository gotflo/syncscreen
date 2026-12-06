"""Measure the real alignment of a session from its validation flashes.

During a recording, the control room can flash every recorded screen at the
same instant, several times (``ControlRoom.validate``). Each trigger instant
is known on the controller clock. Here, the flashes are found again in each
station's video and placed on the same clock, exactly as the final video
places frames. The gap between a flash in the video and its trigger is the
end-to-end delay of that station (display, capture, encoding, clock
alignment). The difference of these delays between two stations, for the
same flash, is the synchronization error a viewer would see.
"""
from __future__ import annotations

import statistics
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

from syncscreen.ffmpeg import NO_WINDOW

SMALL_W, SMALL_H = 64, 36
JUMP = 60.0      # luminance rise (0-255) that marks a flash
BRIGHT = 170.0   # minimum mean luminance of a flash frame
WINDOW = (-0.25, 0.75)  # seconds around a trigger where its flash may appear


def luminance(video: Path, ffmpeg: str) -> np.ndarray:
    """Mean luminance of every frame, decoded at a tiny size."""
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(video),
           "-vf", f"scale={SMALL_W}:{SMALL_H}:flags=area,format=gray", "-f", "rawvideo", "-"]
    result = subprocess.run(cmd, capture_output=True, creationflags=NO_WINDOW, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"cannot decode {video.name}: {result.stderr.decode(errors='ignore')[-200:]}")
    frames = np.frombuffer(result.stdout, dtype=np.uint8)
    size = SMALL_W * SMALL_H
    frames = frames[: len(frames) // size * size].reshape(-1, size)
    return frames.mean(axis=1)


def flash_onsets(lum: np.ndarray, history: int = 30) -> list[int]:
    """Frames where a flash starts: a sharp rise above the recent baseline."""
    onsets = []
    inside = False
    for k, value in enumerate(lum):
        baseline = float(np.median(lum[max(0, k - history):k])) if k else float(value)
        is_flash = value >= BRIGHT and value - baseline >= JUMP
        if is_flash and not inside:
            onsets.append(k)
        inside = value >= BRIGHT if inside else is_flash
    return onsets


def frame_time(source: dict[str, Any], frame: int, fps: float) -> float:
    """Controller-clock instant of a source frame (inverse of compose.source_frame)."""
    frames = source.get("frames")
    span = source["t_end"] - source["t0"]
    if frames and span > 0:
        return source["t0"] + frame * span / frames
    return source["t0"] + frame / fps


def analyze(summary: dict[str, Any], folder: Path, ffmpeg: str) -> dict[str, Any] | None:
    """Delays per station and pairwise synchronization errors, in milliseconds."""
    flashes = summary.get("flashes_raw") or []
    sources = summary.get("sources") or {}
    if not flashes or not sources:
        return None
    fps = float(summary.get("fps", 30))
    delays: dict[str, dict[int, float]] = {}
    stations: dict[str, Any] = {}
    for station_id, source in sources.items():
        # A source is one recording (one screen of one station over a period);
        # older sessions had one source per station.
        owner = source.get("station_id", station_id)
        triggers = [f for f in flashes if f["station"] == owner and source["t0"] <= f["t"] <= source["t_end"]]
        if not triggers:
            continue
        onsets = [frame_time(source, k, fps) for k in flash_onsets(luminance(Path(folder) / source["file"], ffmpeg))]
        found: dict[int, float] = {}
        for trigger in triggers:
            near = [t for t in onsets if WINDOW[0] <= t - trigger["t"] <= WINDOW[1]]
            if near:
                found[trigger["flash"]] = min(near, key=lambda t: abs(t - trigger["t"])) - trigger["t"]
        delays[station_id] = found
        values = [v * 1000 for v in found.values()]
        stations[station_id] = {
            "name": source.get("label") or source.get("name", station_id),
            "triggers": len(triggers), "detected": len(found),
            "delay_median_ms": round(statistics.median(values), 1) if values else None,
            "delay_min_ms": round(min(values), 1) if values else None,
            "delay_max_ms": round(max(values), 1) if values else None,
            "trigger_uncertainty_ms": round(max(f["uncertainty"] for f in triggers) * 1000, 1),
        }
    pairs = []
    ids = sorted(delays)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            common = sorted(set(delays[a]) & set(delays[b]))
            diffs = [(delays[a][n] - delays[b][n]) * 1000 for n in common]
            if diffs:
                pairs.append({"a": stations[a]["name"], "b": stations[b]["name"], "flashes": len(diffs),
                              "error_median_ms": round(statistics.median(diffs), 1),
                              "error_max_abs_ms": round(max(abs(d) for d in diffs), 1)})
    worst = max((p["error_max_abs_ms"] for p in pairs), default=None)
    return {"frame_ms": round(1000 / fps, 1), "stations": stations, "pairs": pairs,
            "worst_error_ms": worst,
            "worst_error_frames": round(worst / (1000 / fps), 2) if worst is not None else None}
