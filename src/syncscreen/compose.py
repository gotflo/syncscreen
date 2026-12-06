"""Assemble the final video from the recordings of every station.

Each switch says which screen to show from which instant. Pieces are cut at
the exact frame, re-encoded at the final size (Full HD to 4K) and joined. Because every station
keeps its full recording, the switches can be changed and the video rebuilt
at any time.
"""
from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from syncscreen.ffmpeg import BT709_TAGS, NO_WINDOW

WIDTH, HEIGHT = 1920, 1080  # smallest final size: Full HD
MAX_SIZE = (3840, 2160)  # largest: 4K UHD
FINAL_ENCODER = ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high", "-pix_fmt", "yuv420p"]
SOUND_ENCODER = ["-c:a", "aac", "-b:a", "192k"]  # the final video's sound, read by every player

Progress = Callable[[float, str], None]


def output_size(sources: dict[str, dict[str, Any]]) -> tuple[int, int]:
    """Size of the final video: 16:9, as tall as the tallest recording, from
    Full HD up to 4K. A 4K screen keeps all its detail; smaller screens are
    scaled up smoothly to match."""
    tallest = max((int(s.get("height") or 0) for s in sources.values()), default=0)
    widest = max((int(s.get("width") or 0) for s in sources.values()), default=0)
    # Rounded up: the widest screen fits whole, so it is not resampled
    # (rounded down, a 3440x1440 screen was shrunk by 0.06 %).
    height = max(HEIGHT, min(MAX_SIZE[1], max(tallest, math.ceil(widest * 9 / 16))))
    height += height % 2
    width = math.ceil(height * 16 / 9)
    return width + width % 2, height


def scale_filter(source: dict[str, Any], width: int, height: int) -> str:
    """Fit a recording in the final picture, as sharp as possible: no
    resampling when it already fits, whole pixels for a whole factor (a
    1080p screen in a 4K video), Lanczos otherwise. Colors leave in BT.709."""
    src_w, src_h = int(source.get("width") or 0), int(source.get("height") or 0)
    size, flags = f"{width}:{height}:force_original_aspect_ratio=decrease", "lanczos"
    if src_w > 0 and src_h > 0:
        factor = min(width / src_w, height / src_h)
        if abs(factor - 1) < 0.02 and src_w <= width and src_h <= height:
            size = f"{src_w}:{src_h}"
        elif factor >= 2 and factor == int(factor):
            flags = "neighbor"
    return f"scale={size}:flags={flags}+accurate_rnd+full_chroma_int:out_color_matrix=bt709:out_range=tv"


def chroma_of(sources: dict[str, dict[str, Any]]) -> str:
    """"444" when a recording kept the color of every pixel ("max" quality):
    the final video keeps it too. Otherwise "420", read by every player."""
    return "444" if any(s.get("chroma") == "444" for s in sources.values()) else "420"


def source_frame(source: dict[str, Any], instant: float, fps: float) -> int:
    """Frame index of a source at an instant of the controller clock.

    A source's frames span t0 to t_end on the controller clock. If the
    station clock ran slightly fast or slow, the span shows it and the rule
    of three corrects it."""
    frames = source.get("frames")
    span = source["t_end"] - source["t0"]
    if frames and span > 0:
        return int(round((instant - source["t0"]) * frames / span))
    return int(round((instant - source["t0"]) * fps))


def plan(sources: dict[str, dict[str, Any]], switches: list[list[Any]], fps: float,
         stop: float | None = None) -> dict[str, Any]:
    """Cut list for the final video.

    sources: {recording_id: {"t0", "t_end", "frames", "logical"}} on the
    controller clock. A recording is one file: one screen of one station
    over one period. ``logical`` names the screen ("station#monitor"); a
    screen removed then added again has several recordings with the same
    logical id. Without ``logical``, the recording id is used.
    switches: [[instant, logical_id], ...] on the same clock.

    The video runs from the first recording's start to the last one's end.
    When the screen asked for is not recording at that moment (added later,
    removed, or stopped early), the screen shown just before stays on if it
    can, otherwise the one that recorded the longest, so the video never has
    a hole and is never shortened. When no screen records at all for a
    while (a PC lost), the last image shown stays on: a source is never read
    outside its own recording.

    stop: instant the operator pressed Stop. The recordings end a little
    after it, one by one; the video ends at the stop instead."""
    if not sources:
        raise ValueError("No source to assemble")
    start = min(s["t0"] for s in sources.values())
    end = max(s["t_end"] for s in sources.values())
    if stop is not None and start < stop < end:
        end = stop
    total = int(round((end - start) * fps))
    if total <= 0:
        raise ValueError("The recordings do not overlap in time")

    def at(instant: float) -> int:
        return min(max(int(round((instant - start) * fps)), 0), total)

    logical = {rid: str(s.get("logical") or rid) for rid, s in sources.items()}
    span = {rid: (at(s["t0"]), at(s["t_end"])) for rid, s in sources.items()}
    longest = max(sources, key=lambda r: span[r][1] - span[r][0])

    marks: list[tuple[int, str]] = []
    for instant, wanted in sorted(switches, key=lambda s: s[0]):
        wanted = str(wanted)
        if wanted not in logical.values():
            continue
        frame = at(instant)
        if marks and marks[-1][0] == frame:
            marks.pop()
        if marks and marks[-1][1] == wanted:
            continue
        marks.append((frame, wanted))
    if not marks:
        marks = [(0, logical[longest])]
    marks[0] = (0, marks[0][1])

    points = sorted({0, total, *(m[0] for m in marks), *(p for s in span.values() for p in s)})
    # A piece is (first frame, end frame, recording, held): ``held`` marks a
    # gap filled with the first image of a recording that starts later.
    pieces: list[tuple[int, int, str, bool]] = []
    previous: str | None = None
    mark_index = 0
    for a, b in zip(points, points[1:], strict=False):
        if b <= a:
            continue
        while mark_index + 1 < len(marks) and marks[mark_index + 1][0] <= a:
            mark_index += 1
        wanted = marks[mark_index][1]
        covering = [r for r in sources if span[r][0] <= a and span[r][1] >= b]
        chosen = next((r for r in covering if logical[r] == wanted), None)
        held = False
        if chosen is None:
            if previous in covering:
                chosen = previous
            elif covering:
                chosen = max(covering, key=lambda r: span[r][1] - span[r][0])
            elif previous is not None:
                # Nothing records here: the last image shown stays on. The
                # piece continues the previous one, whose end is held.
                chosen = previous
            else:  # a gap before any image: the first image of the next recording
                chosen = min(sources, key=lambda r: span[r][0] - a if span[r][0] >= a else total)
                held = True
        pieces.append((a, b, chosen, held))
        previous = chosen
    merged: list[tuple[int, int, str, bool]] = []
    for piece in pieces:
        last = merged[-1] if merged else None
        if last and last[2] == piece[2] and last[1] == piece[0] and not last[3] and not piece[3]:
            merged[-1] = (last[0], piece[1], piece[2], False)
        else:
            merged.append(piece)
    segments = []
    for frame, frame_end, rid, held in merged:
        src = sources[rid]
        first = 0 if held else max(0, source_frame(src, start + frame / fps, fps))
        if src.get("frames"):
            first = min(first, int(src["frames"]) - 1)
        segments.append({"station": rid, "logical": logical[rid], "first_frame": frame,
                         "frames": frame_end - frame, "source_frame": max(0, first),
                         "seconds": round(frame / fps, 3)})
    return {"start": start, "end": end, "frames": total, "fps": fps, "segments": segments}


# Up to this difference between the samples of a sound file and its span,
# it is a clock running fast or slow (1 % is 100 times the usual drift).
MAX_SOUND_DRIFT = 0.01
SOUND_CHUNK = 48000  # samples handled at a time when a sound is fitted


def fit_sound(sound: dict[str, Any], ffmpeg: str, output: Path) -> Path:
    """The sound with exactly as many samples as its span on the controller
    clock, so it stays in step with the images from start to end.

    The sound card and the PCs' clocks run a little fast or slow (tens of
    millionths: about 0.1 s per hour). One sample is removed, or doubled, at
    regular intervals: a change of 1/48000 s that cannot be heard, and that
    does not move the sound around it (ffmpeg's atempo moved the beeps by 1.5
    to 5.5 ms, measured). Returns the file unchanged when nothing is needed."""
    path = Path(sound["path"])
    rate = int(sound.get("rate") or 48000)
    channels = int(sound.get("channels") or 2)
    have = int(sound.get("samples") or 0)
    want = int(round((float(sound["t_end"]) - float(sound["t0"])) * rate))
    change = want - have
    if have <= 0 or abs(change) < 2 or abs(change) > have * MAX_SOUND_DRIFT:
        return path
    step = have / abs(change)
    next_at = step / 2
    position = 0
    decode = subprocess.Popen([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(path),
                               "-f", "f32le", "-ac", str(channels), "-ar", str(rate), "-"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    with tempfile.TemporaryFile() as errors:
        encode = subprocess.Popen([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                                   "-probesize", "32", "-analyzeduration", "0",
                                   "-f", "f32le", "-ar", str(rate), "-ac", str(channels), "-i", "-",
                                   "-c:a", "flac", "-sample_fmt", "s16", str(output)],
                                  stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors,
                                  creationflags=NO_WINDOW)
        if decode.stdout is None or encode.stdin is None:
            raise RuntimeError("ffmpeg gave no pipe")
        try:
            while True:
                data = decode.stdout.read(SOUND_CHUNK * channels * 4)
                if not data:
                    break
                frames = np.frombuffer(data, np.float32).reshape(-1, channels)
                marks = []
                while next_at < position + len(frames):
                    marks.append(int(next_at) - position)
                    next_at += step
                position += len(frames)
                if marks and change < 0:
                    frames = np.delete(frames, marks, axis=0)
                elif marks:
                    frames = np.insert(frames, marks, frames[marks], axis=0)
                encode.stdin.write(np.ascontiguousarray(frames).tobytes())
        finally:
            encode.stdin.close()
            encode.wait()
            decode.wait()
        if encode.returncode != 0 or decode.returncode != 0:
            errors.seek(0)
            detail = errors.read().decode(errors="ignore").strip()[-300:]
            raise RuntimeError(f"ffmpeg could not fit the sound {path.name}: {detail}")
    return output


def sound_filter(sounds: list[dict[str, Any]], start: float, duration: float) -> str | None:
    """ffmpeg filter that puts every sound file on the timeline of the final
    video and mixes them into ``[sound]``. Input ``i + 1`` is ``sounds[i]``,
    already fitted to its span (see ``fit_sound``): it is placed at its
    start on the controller clock, to the sample."""
    chains, labels = [], []
    for i, sound in enumerate(sounds):
        rate = int(sound.get("rate") or 48000)
        chain = [f"aresample={rate}"]
        offset = float(sound["t0"]) - start
        if offset >= 0:
            chain.append(f"adelay=delays={round(offset * rate)}S:all=1")
        else:
            chain.append(f"atrim=start={-offset:.6f},asetpts=PTS-STARTPTS")
        chains.append(f"[{i + 1}:a]{','.join(chain)}[s{i}]")
        labels.append(f"[s{i}]")
    if not labels:
        return None
    fit = f"apad=whole_dur={duration:.6f},atrim=end={duration:.6f}[sound]"
    if len(labels) > 1:
        mix = "".join(labels) + f"amix=inputs={len(labels)}:duration=longest:normalize=0,{fit}"
    else:
        mix = labels[0] + fit
    return ";".join([*chains, mix])


def render(cut_plan: dict[str, Any], sources: dict[str, dict[str, Any]], output: Path, ffmpeg: str,
           progress: Progress | None = None, encoder: list[str] | None = None,
           size: tuple[int, int] | None = None, chroma: str = "420",
           sounds: list[dict[str, Any]] | None = None) -> Path:
    """Encode every segment at the exact frame, then join them without
    re-encoding, with the sound files mixed on the same timeline.

    Each segment gets exactly the planned number of frames: if a source is a
    little short, its last frame is held, so later switches never drift."""
    output = Path(output)
    work = output.parent / "_segments"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    fps = cut_plan["fps"]
    segments = cut_plan["segments"]
    total = sum(s["frames"] for s in segments) or 1
    done = 0
    width, height = size or (WIDTH, HEIGHT)
    pixel_format = "yuv444p" if chroma == "444" else "yuv420p"
    pieces = []
    for i, seg in enumerate(segments):
        # A source may end before its segment (a PC lost, a screen removed):
        # its last image is repeated for as long as the segment needs.
        hold = seg["frames"] / fps + 1.0
        video_filter = (f"setpts=PTS-STARTPTS,{scale_filter(sources[seg['station']], width, height)},"
                        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,fps={fps},"
                        f"tpad=stop_mode=clone:stop_duration={hold:.3f},format={pixel_format},{BT709_TAGS}")
        source_path = sources[seg["station"]]["path"]
        # Half a frame before the wanted frame: the cut lands exactly on it.
        seek = max(0.0, (seg["source_frame"] - 0.5) / fps)
        piece = work / f"segment_{i:03d}.mp4"
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-nostats", "-progress", "pipe:1",
               "-ss", f"{seek:.4f}", "-i", str(source_path),
               "-frames:v", str(seg["frames"]), "-an", "-vf", video_filter,
               *(encoder or FINAL_ENCODER), "-g", str(int(2 * fps)), "-video_track_timescale", "90000", str(piece)]
        # stderr goes to a file: reading two pipes one after the other can deadlock.
        written = 0
        with tempfile.TemporaryFile() as errors:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errors, text=True, creationflags=NO_WINDOW)
            if proc.stdout is None:
                raise RuntimeError("ffmpeg gave no output")
            for line in proc.stdout:
                if line.startswith("frame="):
                    try:
                        written = int(line.split("=", 1)[1])
                    except ValueError:
                        continue
                    if progress:
                        progress((done + written) / total, f"Assembling segment {i + 1} of {len(segments)}")
            proc.wait()
            if proc.returncode != 0:
                errors.seek(0)
                detail = errors.read().decode(errors="ignore").strip()[-300:]
                raise RuntimeError(f"ffmpeg failed on segment {i + 1}: {detail}")
        if written != seg["frames"]:
            # A shorter piece would shift every later switch: never deliver that.
            raise RuntimeError(f"Segment {i + 1} has {written} frames instead of {seg['frames']}")
        done += seg["frames"]
        pieces.append(piece)
    listing = work / "list.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in pieces), encoding="utf-8")
    sounds = [x for x in (sounds or []) if x.get("path") and Path(x["path"]).is_file()]
    if sounds and progress:
        progress(1.0, "Fitting the sound to the common clock")
    sounds = [dict(x, path=str(fit_sound(x, ffmpeg, work / f"sound_{i:02d}.flac"))) for i, x in enumerate(sounds)]
    mix = sound_filter(sounds, cut_plan["start"], cut_plan["frames"] / fps)
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing)]
    if mix:
        if progress:
            progress(1.0, "Mixing the sound")
        cmd += [arg for x in sounds for arg in ("-i", str(x["path"]))]
        cmd += ["-filter_complex", mix, "-map", "0:v", "-map", "[sound]", "-c:v", "copy", *SOUND_ENCODER]
    else:
        cmd += ["-c", "copy"]
    result = subprocess.run([*cmd, "-movflags", "+faststart", str(output)],
                            capture_output=True, text=True, creationflags=NO_WINDOW)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg could not join the segments: {result.stderr.strip()[-300:]}")
    shutil.rmtree(work, ignore_errors=True)
    if progress:
        progress(1.0, "Final video ready")
    return output
