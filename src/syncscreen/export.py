"""Export a session to editable timelines for DaVinci Resolve, Premiere Pro or Final Cut Pro.

Three files are made from session.json, so the edit can be finished in an
editing application without losing the cuts or the full recording of each PC:

- ``session.edl``: CMX 3600 EDL of the assembled cut only (one video track,
  one event per segment). Its record timecode is the position in final.mp4.
- ``session.otio``: OpenTimelineIO JSON. One track per recorded screen holds
  its full recordings at their place on the common clock (several if the
  screen was removed then added back), and a "Program" track on top holds
  the cut.
- ``session.fcpxml``: FCPXML 1.9 with the same layout as the OTIO file, aimed
  at DaVinci Resolve and Final Cut Pro.

In the OTIO and FCPXML timelines, time zero is the earliest of the first
recording's start and the start of final.mp4, so every full recording fits
without a negative position. The Program track starts where final.mp4 starts
on that clock (a gap first if a recording started before the video).

Known limits: the station tracks play each recording at the nominal frame
rate, so a station whose clock drifted (a few frames per hour at 30 ppm) ends
slightly off; the Program track is exact because its cuts come from the
drift-corrected plan. Media are referenced by absolute file URLs to the
session folder: relink them if the folder moves.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET  # noqa: S405  # nosec B405 - only writes XML, never parses it
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, NamedTuple

from syncscreen import compose

SESSION_FILE = "session.json"
EDL_FILE = "session.edl"
OTIO_FILE = "session.otio"
FCPXML_FILE = "session.fcpxml"
MARKER_COLOR = "RED"
PROGRAM = "Program"


class Marker(NamedTuple):
    seconds: float  # from the start of final.mp4
    label: str
    source: str


class Recording(NamedTuple):
    recording_id: str
    source: dict[str, Any]
    position: int  # frames from the timeline origin
    frames: int


@dataclass(frozen=True)
class Lane:
    """One screen of one station: its recordings (several if it was removed then added back)."""

    logical: str
    name: str
    recordings: list[Recording]

    def pieces(self) -> list[tuple[Recording, int, int, int]]:
        """(recording, position, first source frame, frames) in time order, never overlapping."""
        result = []
        cursor = 0
        for rec in self.recordings:
            trim = max(0, cursor - rec.position)
            if rec.frames - trim > 0:
                result.append((rec, rec.position + trim, trim, rec.frames - trim))
            cursor = max(cursor, rec.position + rec.frames)
        return result


@dataclass(frozen=True)
class Layout:
    """Positions shared by the multitrack exports, in frames from the timeline origin."""

    name: str
    fps: float
    origin: float  # controller clock instant of frame 0: the first recording's start
    video_start: float  # controller clock instant of the first frame of final.mp4
    program_offset: int
    program_frames: int
    duration: int
    lanes: list[Lane]
    segments: list[dict[str, Any]]
    markers: list[Marker]

    def marker_frame(self, marker: Marker) -> int:
        return self.program_offset + int(round(marker.seconds * self.fps))


# --- reading the summary ------------------------------------------------------------------


def _fps(summary: dict[str, Any]) -> float:
    fps = float(summary.get("fps") or 0)
    if fps <= 0:
        raise ValueError("The session has no frame rate")
    return fps


def _sources(summary: dict[str, Any]) -> dict[str, dict[str, Any]]:
    sources = summary.get("sources") or {}
    if not sources:
        raise ValueError("The session has no source video")
    return sources


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _cut(summary: dict[str, Any]) -> tuple[float, list[dict[str, Any]]]:
    """Start instant and segments of final.mp4. Rebuilt with compose.plan from the switches
    when the session stopped before assembly."""
    sources = _sources(summary)
    segments = summary.get("segments")
    start = summary.get("video_start")
    if not segments or not _number(start):
        switches = summary.get("switches_raw") or [[s["t"], s["station"]] for s in summary.get("switches") or []]
        cut_plan = compose.plan(sources, switches, _fps(summary), stop=summary.get("stopped"))
        segments = segments or cut_plan["segments"]
        start = start if _number(start) else cut_plan["start"]
    result = []
    for seg in sorted(segments, key=lambda s: s["first_frame"]):
        if seg["station"] not in sources:
            raise ValueError(f"Segment of an unknown recording: {seg['station']}")
        result.append(dict(seg, name=seg.get("name") or sources[seg["station"]].get("name") or seg["station"]))
    return float(start), result


def _one_line(value: Any) -> str:
    return " ".join(str(value or "").split())


def _markers(summary: dict[str, Any], video_start: float) -> list[Marker]:
    """Markers in time order. ``t`` (controller clock) wins over ``seconds``, which is clamped at 0."""
    markers = []
    for item in summary.get("markers") or []:
        if not isinstance(item, dict):
            continue
        t, seconds = item.get("t"), item.get("seconds")
        if _number(t):
            position = float(t) - video_start
        elif _number(seconds):
            position = float(seconds)
        else:
            continue
        label = _one_line(item.get("label") or item.get("text") or item.get("name")) or "Marker"
        markers.append(Marker(position, label, _one_line(item.get("source"))))
    return sorted(markers, key=lambda m: m.seconds)


def _source_frames(src: dict[str, Any], fps: float) -> int:
    frames = src.get("frames")
    if frames:
        return int(frames)
    return max(0, int(round((float(src["t_end"]) - float(src["t0"])) * fps)))


def _lanes(sources: dict[str, dict[str, Any]], origin: float, fps: float) -> list[Lane]:
    groups: dict[str, list[Recording]] = {}
    for recording_id, src in sources.items():
        position = int(round((float(src["t0"]) - origin) * fps))
        groups.setdefault(str(src.get("logical") or recording_id), []).append(
            Recording(recording_id, src, position, _source_frames(src, fps)))
    names = {logical: str(recs[0].source.get("name") or logical) for logical, recs in groups.items()}
    lanes = []
    for logical, recs in groups.items():
        name = names[logical]
        if list(names.values()).count(name) > 1:  # several screens of one station
            screen = logical.rsplit("#", 1)[1] if "#" in logical else recs[0].source.get("monitor")
            name = f"{name} #{screen}"
        lanes.append(Lane(logical, name, sorted(recs, key=lambda r: r.position)))
    return lanes


def layout(summary: dict[str, Any]) -> Layout:
    """Place every full recording and the cut on one timeline."""
    fps = _fps(summary)
    sources = _sources(summary)
    video_start, segments = _cut(summary)
    origin = min(min(float(src["t0"]) for src in sources.values()), video_start)
    program_offset = int(round((video_start - origin) * fps))
    program_frames = sum(int(seg["frames"]) for seg in segments)
    lanes = _lanes(sources, origin, fps)
    ends = [position + frames for lane in lanes for _, position, _, frames in lane.pieces()]
    return Layout(name=str(summary.get("name") or "SyncScreen session"), fps=fps, origin=origin,
                  video_start=video_start, program_offset=program_offset, program_frames=program_frames,
                  duration=max([program_offset + program_frames, *ends]), lanes=lanes, segments=segments,
                  markers=_markers(summary, video_start))


def _media_url(media_dir: Path, file_name: str) -> str:
    return (media_dir / file_name).resolve().as_uri()


# --- CMX 3600 EDL ---------------------------------------------------------------------------


def timecode(frame: int, fps: float) -> str:
    """Non drop-frame timecode HH:MM:SS:FF of a frame count, counted at the nominal rate."""
    base = max(1, int(round(fps)))
    seconds, frames = divmod(max(0, int(frame)), base)
    minutes, secs = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}:{frames:02d}"


def _reel(file_name: str) -> str:
    """Reel name: the source file name in plain ASCII without spaces (longer than the historical 8 characters)."""
    return re.sub(r"[^A-Za-z0-9_.\-]", "_", file_name) or "AX"


def export_edl(summary: dict[str, Any], path: str | Path) -> Path:
    """Write the cut of final.mp4 as a CMX 3600 EDL (one video track, non drop-frame).

    One event per segment. Source timecodes count from 00:00:00:00 in each
    file, record timecodes from 00:00:00:00 in final.mp4. Each event carries
    "* FROM CLIP NAME:" with the file name; markers inside the video become
    "* LOC:" comments under the event they fall in."""
    path = Path(path)
    fps = _fps(summary)
    sources = _sources(summary)
    video_start, segments = _cut(summary)
    markers = _markers(summary, video_start)
    title = _one_line(summary.get("name")) or "SyncScreen session"
    lines = [f"TITLE: {title}", "FCM: NON-DROP FRAME", ""]
    for number, seg in enumerate(segments, 1):
        file_name = str(sources[seg["station"]]["file"])
        src_in, rec_in, length = int(seg["source_frame"]), int(seg["first_frame"]), int(seg["frames"])
        lines.append(f"{number:03d}  {_reel(file_name):<8} V     C        "
                     f"{timecode(src_in, fps)} {timecode(src_in + length, fps)} "
                     f"{timecode(rec_in, fps)} {timecode(rec_in + length, fps)}")
        lines.append(f"* FROM CLIP NAME: {file_name}")
        for marker in markers:
            frame = int(round(marker.seconds * fps))
            if rec_in <= frame < rec_in + length:
                text = f"{marker.label} ({marker.source})" if marker.source else marker.label
                lines.append(f"* LOC: {timecode(frame, fps)} {MARKER_COLOR:<7} {text}")
        lines.append("")
    path.write_bytes("\r\n".join(lines).encode("utf-8"))
    return path


# --- OpenTimelineIO -------------------------------------------------------------------------


def _rational(value: float, rate: float) -> dict[str, Any]:
    return {"OTIO_SCHEMA": "RationalTime.1", "rate": float(rate), "value": float(value)}


def _time_range(start: float, duration: float, rate: float) -> dict[str, Any]:
    return {"OTIO_SCHEMA": "TimeRange.1", "duration": _rational(duration, rate),
            "start_time": _rational(start, rate)}


def _otio_item(schema: str, name: str, source_range: dict[str, Any] | None,
               metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"OTIO_SCHEMA": schema, "metadata": metadata or {}, "name": name, "source_range": source_range,
            "effects": [], "markers": [], "enabled": True}


def _otio_gap(frames: int, rate: float) -> dict[str, Any]:
    return _otio_item("Gap.1", "", _time_range(0, frames, rate))


def _otio_clip(name: str, url: str, file_name: str, available: int, start: int, frames: int, rate: float,
               metadata: dict[str, Any]) -> dict[str, Any]:
    clip = _otio_item("Clip.2", name, _time_range(start, frames, rate), metadata)
    clip["media_references"] = {"DEFAULT_MEDIA": {
        "OTIO_SCHEMA": "ExternalReference.1", "metadata": {}, "name": file_name,
        "available_range": _time_range(0, available, rate), "available_image_bounds": None, "target_url": url,
    }}
    clip["active_media_reference_key"] = "DEFAULT_MEDIA"
    return clip


def _otio_track(name: str, children: list[dict[str, Any]], metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    track = _otio_item("Track.1", name, None, metadata)
    track["kind"] = "Video"
    track["children"] = children
    return track


def otio_timeline(summary: dict[str, Any], media_dir: str | Path) -> dict[str, Any]:
    """The OpenTimelineIO document as a dictionary (see ``export_otio``)."""
    lay = layout(summary)
    media = Path(media_dir)
    rate = lay.fps
    frames_of = {rec.recording_id: rec.frames for lane in lay.lanes for rec in lane.recordings}
    tracks = []
    for lane in lay.lanes:
        children = []
        cursor = 0
        for rec, position, first, frames in lane.pieces():
            if position > cursor:
                children.append(_otio_gap(position - cursor, rate))
            src = rec.source
            children.append(_otio_clip(
                lane.name, _media_url(media, src["file"]), src["file"], rec.frames, first, frames, rate,
                {"syncscreen": {"recording": rec.recording_id, "station": src.get("station"), "file": src["file"],
                                "t0": src.get("t0"), "t_end": src.get("t_end"),
                                "drift_ppm": src.get("drift_ppm")}}))
            cursor = position + frames
        tracks.append(_otio_track(lane.name, children, {"syncscreen": {"logical": lane.logical}}))
    program = [_otio_gap(lay.program_offset, rate)] if lay.program_offset > 0 else []
    for seg in lay.segments:
        src = summary["sources"][seg["station"]]
        program.append(_otio_clip(
            str(seg["name"]), _media_url(media, src["file"]), src["file"], frames_of[seg["station"]],
            int(seg["source_frame"]), int(seg["frames"]), rate,
            {"syncscreen": {"recording": seg["station"], "logical": seg.get("logical"),
                            "first_frame": seg["first_frame"], "seconds": seg.get("seconds")}}))
    tracks.append(_otio_track(PROGRAM, program, {"syncscreen": {"final": summary.get("final")}}))
    stack = _otio_item("Stack.1", "tracks", None)
    stack["children"] = tracks
    for marker in lay.markers:
        frame = lay.marker_frame(marker)
        if 0 <= frame < lay.duration:
            stack["markers"].append({
                "OTIO_SCHEMA": "Marker.2", "metadata": {"syncscreen": {"source": marker.source,
                                                                       "seconds": marker.seconds}},
                "name": marker.label, "color": MARKER_COLOR, "marked_range": _time_range(frame, 1, rate),
                "comment": marker.source,
            })
    return {
        "OTIO_SCHEMA": "Timeline.1",
        "metadata": {"syncscreen": {"session": lay.name, "fps": rate, "controller": summary.get("controller"),
                                    "origin": lay.origin, "video_start": lay.video_start,
                                    "program_offset_frames": lay.program_offset}},
        "name": lay.name,
        "global_start_time": _rational(0, rate),
        "tracks": stack,
    }


def export_otio(summary: dict[str, Any], path: str | Path, *, media_dir: str | Path | None = None) -> Path:
    """Write an OpenTimelineIO JSON timeline (schema Timeline.1), without the opentimelineio package.

    Tracks, bottom to top: one per recorded screen with its full recordings
    at their place (Gap.1 where it did not record), then "Program" with the
    cut. Clips are Clip.2 with an ExternalReference.1 to
    the file; markers are Marker.2 on the timeline's Stack.1. Field names
    follow the serialized schema documentation of OpenTimelineIO 0.16
    (opentimelineio.readthedocs.io, "Serialized Data Documentation"); the
    file was not round-tripped through the library here.

    ``media_dir`` is the folder of the recordings (default: the folder of ``path``)."""
    path = Path(path)
    timeline = otio_timeline(summary, media_dir if media_dir is not None else path.parent)
    path.write_text(json.dumps(timeline, indent=4, ensure_ascii=False), encoding="utf-8")
    return path


# --- FCPXML 1.9 -------------------------------------------------------------------------------

_NTSC_RATES = {24: Fraction(24000, 1001), 30: Fraction(30000, 1001), 60: Fraction(60000, 1001)}
_NAMED_RATES = {Fraction(24000, 1001): "2398", Fraction(24): "24", Fraction(25): "25",
                Fraction(30000, 1001): "2997", Fraction(30): "30", Fraction(50): "50",
                Fraction(60000, 1001): "5994", Fraction(60): "60"}


def _frame_rate(fps: float) -> Fraction:
    for nominal, ntsc in _NTSC_RATES.items():
        if abs(fps - nominal * 1000 / 1001) < 1e-3:
            return ntsc
    return Fraction(fps).limit_denominator(1001)


class _Clock:
    """FCPXML rational times, always a whole number of frames."""

    def __init__(self, fps: float):
        self.rate = _frame_rate(fps)
        self.frame = 1 / self.rate

    def __call__(self, frames: int) -> str:
        numerator = int(frames) * self.frame.numerator
        denominator = self.frame.denominator
        if numerator % denominator == 0:
            return f"{numerator // denominator}s"
        return f"{numerator}/{denominator}s"


def fcpxml_tree(summary: dict[str, Any], media_dir: str | Path) -> ET.Element:
    """The FCPXML document as an element tree (see ``export_fcpxml``)."""
    lay = layout(summary)
    media = Path(media_dir)
    t = _Clock(lay.fps)
    root = ET.Element("fcpxml", version="1.9")
    resources = ET.SubElement(root, "resources")
    formats: dict[tuple[int, int], str] = {}

    def resource_id() -> str:
        return f"r{len(resources) + 1}"

    def format_id(width: int, height: int) -> str:
        if (width, height) not in formats:
            formats[(width, height)] = resource_id()
            attrs = {"id": formats[(width, height)]}
            if (width, height) == (1920, 1080) and t.rate in _NAMED_RATES:
                attrs["name"] = f"FFVideoFormat1080p{_NAMED_RATES[t.rate]}"
            attrs |= {"frameDuration": t(1), "width": str(width), "height": str(height)}
            ET.SubElement(resources, "format", attrs)
        return formats[(width, height)]

    def size(src: dict[str, Any]) -> tuple[int, int]:
        return int(src.get("width") or compose.WIDTH), int(src.get("height") or compose.HEIGHT)

    # Formats first, then the assets that use them.
    sequence_format = format_id(compose.WIDTH, compose.HEIGHT)
    for lane in lay.lanes:
        for rec in lane.recordings:
            format_id(*size(rec.source))
    assets: dict[str, str] = {}
    for lane in lay.lanes:
        for rec in lane.recordings:
            src = rec.source
            fmt = format_id(*size(src))
            assets[rec.recording_id] = resource_id()
            asset = ET.SubElement(resources, "asset", {
                "id": assets[rec.recording_id], "name": lane.name, "start": "0s", "duration": t(rec.frames),
                "hasVideo": "1", "hasAudio": "0", "format": fmt, "videoSources": "1"})
            ET.SubElement(asset, "media-rep", {"kind": "original-media", "src": _media_url(media, src["file"]),
                                                "suggestedFilename": str(src["file"])})

    event = ET.SubElement(ET.SubElement(root, "library"), "event", name=lay.name)
    project = ET.SubElement(event, "project", name=lay.name)
    sequence = ET.SubElement(project, "sequence", {"format": sequence_format, "duration": t(lay.duration),
                                                   "tcStart": "0s", "tcFormat": "NDF"})
    spine = ET.SubElement(sequence, "spine")
    # Everything hangs on one gap of the whole length: screen lanes below, the cut on the top lane.
    gap = ET.SubElement(spine, "gap", {"name": "SyncScreen", "offset": "0s", "start": "0s",
                                       "duration": t(lay.duration)})
    for number, lane in enumerate(lay.lanes, 1):
        for rec, position, first, frames in lane.pieces():
            ET.SubElement(gap, "asset-clip", {
                "ref": assets[rec.recording_id], "lane": str(number), "offset": t(position),
                "name": f"{lane.name} (full)", "start": t(first), "duration": t(frames), "tcFormat": "NDF"})
    program_lane = str(len(lay.lanes) + 1)
    for seg in lay.segments:
        ET.SubElement(gap, "asset-clip", {
            "ref": assets[seg["station"]], "lane": program_lane,
            "offset": t(lay.program_offset + int(seg["first_frame"])), "name": str(seg["name"]),
            "start": t(int(seg["source_frame"])), "duration": t(int(seg["frames"])), "tcFormat": "NDF"})
    for marker in lay.markers:
        frame = lay.marker_frame(marker)
        if 0 <= frame < lay.duration:
            attrs = {"start": t(frame), "duration": t(1), "value": marker.label}
            if marker.source:
                attrs["note"] = marker.source
            ET.SubElement(gap, "marker", attrs)
    return root


def export_fcpxml(summary: dict[str, Any], path: str | Path, *, media_dir: str | Path | None = None) -> Path:
    """Write a minimal FCPXML 1.9 project, aimed at DaVinci Resolve (also valid for Final Cut Pro).

    One asset per recording (media-rep to the file), and one project whose
    primary storyline is a single gap of the whole length carrying connected
    clips: lane N for the full recordings of the Nth screen, the top lane for
    the cut (one asset-clip per segment), and the markers. No multicam clip.

    ``media_dir`` is the folder of the recordings (default: the folder of ``path``)."""
    path = Path(path)
    root = fcpxml_tree(summary, media_dir if media_dir is not None else path.parent)
    ET.indent(root, space="    ")
    body = ET.tostring(root, encoding="unicode")
    path.write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n\n{body}\n', encoding="utf-8")
    return path


# --- everything at once -----------------------------------------------------------------------


def export_all(session_dir: str | Path) -> list[Path]:
    """Read session.json and write session.edl, session.otio and session.fcpxml next to it."""
    folder = Path(session_dir)
    summary = json.loads((folder / SESSION_FILE).read_text(encoding="utf-8"))
    return [export_edl(summary, folder / EDL_FILE), export_otio(summary, folder / OTIO_FILE),
            export_fcpxml(summary, folder / FCPXML_FILE)]
