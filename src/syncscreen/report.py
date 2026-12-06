"""Synchronization quality report of a session, to document its precision.

During a session the controller measures each remote station's clock offset
at start, every 15 seconds and at stop. Each measurement keeps the request
with the shortest round trip (Cristian's method): the true offset lies within
half that round trip of the measured value. The assembly fits a line through
the measurements (``control.fit_clock_offset``) and places every recording on
the controller clock with it.

This module refits the same line from session.json, measures how far the
measurements scatter around it, and turns both into an uncertainty in
milliseconds and in frames. The uncertainty covers clock alignment only; the
capture itself places each screen read in the frame slot during which it was
read, which adds less than one frame period to any recording.
"""
from __future__ import annotations

import html
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

SESSION_FILE = "session.json"
REPORT_JSON = "sync_report.json"
REPORT_HTML = "sync_report.html"
REFERENCE = "local"
MAX_DRIFT = 2e-4  # same bound as control.MAX_DRIFT
EXCELLENT, GOOD, TO_CHECK = "excellent", "good", "to check"


# --- clock fit ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class ClockFit:
    """Offset line fitted through (offset, round_trip, instant) samples, in seconds.

    Same rule as ``control.fit_clock_offset``: samples whose round trip
    exceeds 1.5 times the shortest plus 5 ms are dropped, the others weigh
    1 / round trip, and a slope is fitted only from at least 3 samples
    spanning at least 60 s (otherwise the offset is a weighted mean)."""

    offsets: np.ndarray
    trips: np.ndarray
    instants: np.ndarray
    kept: np.ndarray
    origin: float
    intercept: float
    slope: float
    clipped: bool

    @property
    def parameters(self) -> int:
        return 2 if self.line else 1

    @property
    def line(self) -> bool:
        used = self.instants[self.kept]
        return len(used) >= 3 and float(used.max() - used.min()) >= 60

    def offset_at(self, instant: float | np.ndarray) -> Any:
        return self.intercept + self.slope * (np.asarray(instant, dtype=float) - self.origin)

    @property
    def residuals(self) -> np.ndarray:
        return self.offsets[self.kept] - self.offset_at(self.instants[self.kept])

    @property
    def residual_std(self) -> float | None:
        """Standard deviation of the kept samples around the fit, corrected for the fitted parameters.
        None when there are too few samples to estimate it."""
        dof = int(self.kept.sum()) - self.parameters
        if dof < 1:
            return None
        return float(np.sqrt(np.sum(self.residuals ** 2) / dof))


def fit_clock(samples: list[list[float]] | list[tuple[float, float, float]]) -> ClockFit | None:
    """Refit the offset line of one station, or None without samples."""
    if not samples:
        return None
    data = np.asarray(samples, dtype=float).reshape(-1, 3)
    offsets, trips, instants = data[:, 0], data[:, 1], data[:, 2]
    kept = trips <= trips.min() * 1.5 + 0.005
    k_offsets, k_instants = offsets[kept], instants[kept]
    weights = 1.0 / np.maximum(trips[kept], 0.001)
    origin = float(k_instants[0])
    if len(k_instants) < 3 or k_instants.max() - k_instants.min() < 60:
        return ClockFit(offsets, trips, instants, kept, origin, float(np.average(k_offsets, weights=weights)),
                        0.0, False)
    raw = float(np.polyfit(k_instants - origin, k_offsets, 1, w=weights)[0])
    slope = float(np.clip(raw, -MAX_DRIFT, MAX_DRIFT))
    intercept = float(np.average(k_offsets - slope * (k_instants - origin), weights=weights))
    return ClockFit(offsets, trips, instants, kept, origin, intercept, slope, slope != raw)


# --- quality figures ---------------------------------------------------------------------------


def verdict(uncertainty_ms: float | None, frame_ms: float) -> str:
    """excellent below half a frame, good below one frame, otherwise to check."""
    if uncertainty_ms is None:
        return TO_CHECK
    if uncertainty_ms < frame_ms / 2:
        return EXCELLENT
    if uncertainty_ms < frame_ms:
        return GOOD
    return TO_CHECK


def _round(value: float | None, digits: int = 3) -> float | None:
    return None if value is None else round(float(value), digits)


def station_of(source_id: str, src: dict[str, Any]) -> str:
    """Station of a source. Sources may be keyed by recording ("station#monitor" in ``logical``)."""
    for key in ("station_id", "station"):
        if src.get(key):
            return str(src[key])
    logical = str(src.get("logical") or source_id)
    return logical.rsplit("#", 1)[0] if "#" in logical else logical


def source_samples(summary: dict[str, Any], source_id: str) -> list[Any]:
    """Clock samples of a source: stored under its own id, or under its station's id."""
    samples = summary.get("clock_samples") or {}
    src = (summary.get("sources") or {}).get(source_id) or {}
    return samples.get(source_id) or samples.get(station_of(source_id, src)) or []


def _source_quality(station_id: str, src: dict[str, Any], samples: list[Any], frame_ms: float) -> dict[str, Any]:
    frames = int(src.get("frames") or 0)
    repeated = int(src.get("repeated") or 0)
    quality: dict[str, Any] = {
        "name": src.get("label") or src.get("name") or station_id, "reference": False, "note": None,
        "station": src.get("name") or station_of(station_id, src), "file": src.get("file"),
        "offset_start_ms": None, "offset_end_ms": None, "drift_ppm": None, "drift_clipped": False,
        "samples": len(samples), "samples_used": 0, "span_s": None, "best_round_trip_ms": None,
        "residual_ms": None, "uncertainty_ms": None, "uncertainty_frames": None,
        "frames": frames, "repeated": repeated,
        "repeated_pct": round(100.0 * repeated / frames, 3) if frames else None,
        "verdict": TO_CHECK, "error": src.get("error"),
    }
    fit = fit_clock(samples)
    if fit is None:
        if station_of(station_id, src) == REFERENCE or src.get("address") is None:
            quality.update(reference=True, note="reference clock", offset_start_ms=0.0, offset_end_ms=0.0,
                           drift_ppm=0.0, uncertainty_ms=0.0, uncertainty_frames=0.0, verdict=EXCELLENT)
        else:
            quality["note"] = "no clock measurement"
        return quality
    notes = []
    used = fit.instants[fit.kept]
    start = src.get("offset_start")
    end = src.get("offset_end")
    if start is None and src.get("t0") is not None:
        start = float(fit.offset_at(float(src["t0"])))
    if end is None and src.get("t_end") is not None:
        end = float(fit.offset_at(float(src["t_end"])))
    best_trip_ms = float(fit.trips.min()) * 1000
    residual = fit.residual_std
    residual_ms = None if residual is None else residual * 1000
    uncertainty_ms = math.hypot(best_trip_ms / 2, residual_ms or 0.0)
    if residual is None:
        notes.append("too few measurements to estimate their scatter")
    if not fit.line:
        notes.append("constant offset (fewer than 3 measurements over 60 s)")
    if fit.clipped:
        notes.append("drift reached the 200 ppm bound")
    quality.update(
        note="; ".join(notes) or None,
        offset_start_ms=_round(None if start is None else float(start) * 1000),
        offset_end_ms=_round(None if end is None else float(end) * 1000),
        drift_ppm=_round(fit.slope * 1e6), drift_clipped=fit.clipped,
        samples_used=int(fit.kept.sum()), span_s=_round(float(used.max() - used.min()), 1),
        best_round_trip_ms=_round(best_trip_ms), residual_ms=_round(residual_ms),
        uncertainty_ms=_round(uncertainty_ms), uncertainty_frames=_round(uncertainty_ms / frame_ms, 4),
        verdict=verdict(uncertainty_ms, frame_ms),
    )
    return quality


def sync_quality(summary: dict[str, Any]) -> dict[str, Any]:
    """Synchronization quality of every source of a session summary (session.json).

    Per source: offset to the controller at the start and end of its
    recording (ms), drift (ppm), number of measurements (all and kept), best
    round trip (ms), residual (ms, standard deviation of the kept
    measurements around the fitted line), uncertainty (ms and frames: half
    the best round trip combined in quadrature with the residual), repeated
    frames (%), and a verdict: "excellent" below half a frame, "good" below
    one frame, "to check" otherwise. The controller's own station is the
    reference clock: uncertainty 0. Sources keyed by recording find their
    station's samples (see ``source_samples``).

    "overall" gives the worst uncertainty (ms and frames), and the worst
    uncertainty between two sources: the two largest combined in quadrature,
    since both are measured against the controller. "validation" passes on
    the flash measurement of session.json (validate.analyze) when present."""
    fps = float(summary.get("fps") or 30)
    frame_ms = 1000.0 / fps
    sources = {source_id: _source_quality(source_id, src, source_samples(summary, source_id), frame_ms)
               for source_id, src in (summary.get("sources") or {}).items()}
    known = sorted(((q["uncertainty_ms"], station_id) for station_id, q in sources.items()
                    if q["uncertainty_ms"] is not None), reverse=True)
    worst_ms, worst_id = known[0] if known else (None, None)
    pair_ms = math.hypot(known[0][0], known[1][0]) if len(known) >= 2 else None
    overall_verdict = verdict(worst_ms, frame_ms)
    if len(known) < len(sources):
        overall_verdict = TO_CHECK
    return {
        "session": summary.get("name"), "controller": summary.get("controller"), "fps": fps,
        "frame_ms": round(frame_ms, 3), "video_duration_s": summary.get("video_duration"),
        "sources": sources,
        "overall": {
            "worst_uncertainty_ms": _round(worst_ms),
            "worst_uncertainty_frames": _round(None if worst_ms is None else worst_ms / frame_ms, 4),
            "worst_source": worst_id,
            "worst_pair_ms": _round(pair_ms),
            "worst_pair_frames": _round(None if pair_ms is None else pair_ms / frame_ms, 4),
            "measurements": sum(len(v or []) for v in (summary.get("clock_samples") or {}).values()),
            "verdict": overall_verdict,
        },
        "validation": summary.get("validation"),
    }


# --- HTML page ---------------------------------------------------------------------------------

_STYLE = """
.viz-root { color-scheme: light; --surface-1: #ffffff; --surface-2: #f4f4f4; --grid: #e2e2e2;
  --text-primary: #191919; --text-secondary: #666666; --series-1: #257de0; --series-2: #f47230;
  --dropped: #9c9c9c; --good: #008a17; --fair: #257de0; --check: #c4401a; }
@media (prefers-color-scheme: dark) { .viz-root { color-scheme: dark; --surface-1: #191919;
  --surface-2: #232323; --grid: #333333; --text-primary: #efefef; --text-secondary: #9c9c9c;
  --series-1: #338ced; --series-2: #e76624; --dropped: #6f6f6f; --good: #0aac23; --fair: #338ced;
  --check: #eb6263; } }
html, body { margin: 0; }
.viz-root { background: var(--surface-1); color: var(--text-primary); min-height: 100vh;
  font: 15px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width: 1040px; margin: 0 auto; padding: 32px 24px 64px; }
h1 { font-size: 26px; margin: 0 0 4px; }
h2 { font-size: 19px; margin: 40px 0 12px; }
h3 { font-size: 16px; margin: 0 0 12px; }
.sub, .note, figcaption, .legend { color: var(--text-secondary); }
.sub { margin: 0 0 24px; }
.overall { display: flex; flex-wrap: wrap; gap: 12px; }
.tile { background: var(--surface-2); border-radius: 8px; padding: 12px 16px; min-width: 180px; }
.tile .label { color: var(--text-secondary); font-size: 13px; }
.tile .value { font-size: 22px; font-weight: 600; font-variant-numeric: tabular-nums; }
table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
th, td { padding: 6px 10px; border-bottom: 1px solid var(--grid); text-align: right; vertical-align: top; }
th:first-child, td:first-child { text-align: left; }
th { color: var(--text-secondary); font-weight: 600; font-size: 13px; }
.wide { overflow-x: auto; }
.source { margin-top: 32px; padding-top: 8px; border-top: 1px solid var(--grid); }
.columns { display: grid; grid-template-columns: minmax(240px, 1fr) minmax(0, 2fr); gap: 24px;
  align-items: start; }
@media (max-width: 900px) { .columns { grid-template-columns: 1fr; } }
.kv td { text-align: left; }
.kv td:first-child { color: var(--text-secondary); white-space: nowrap; }
.verdict::before { content: ""; display: inline-block; width: 8px; height: 8px; border-radius: 50%;
  margin-right: 6px; background: var(--check); }
.verdict.excellent::before { background: var(--good); }
.verdict.good::before { background: var(--fair); }
.legend { display: flex; flex-wrap: wrap; gap: 16px; font-size: 13px; margin: 0 0 4px; }
.legend svg { vertical-align: -2px; margin-right: 4px; }
figure { margin: 0; }
figcaption { font-size: 13px; }
svg text { fill: var(--text-secondary); font-size: 13px; font-family: inherit; }
.method { max-width: 760px; }
"""

_CHART_W, _CHART_H = 640, 240
_MARGIN = {"left": 70, "right": 16, "top": 12, "bottom": 40}


def _fmt(value: Any, digits: int = 2, unit: str = "") -> str:
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return f"{value:,.{digits}f}{unit}"
    return html.escape(str(value))


def _ticks(low: float, high: float, count: int = 5) -> tuple[list[float], int]:
    """Round tick values covering [low, high], and the decimals they need."""
    span = max(high - low, 1e-9)
    raw = span / max(count - 1, 1)
    power = 10 ** math.floor(math.log10(raw))
    step = next(m * power for m in (1, 2, 5, 10) if m * power >= raw)
    first = math.ceil(low / step) * step
    ticks = []
    value = first
    while value <= high + step * 1e-6:
        ticks.append(round(value, 12))
        value += step
    decimals = max(0, -int(math.floor(math.log10(step)))) if step < 1 else 0
    return ticks, decimals


def _chart(fit: ClockFit, time_zero: float, name: str) -> tuple[str, int]:
    """Inline SVG of the measured offsets and the fitted line. Returns the SVG and the number of
    dropped measurements left outside the plotted range."""
    left, right, top, bottom = _MARGIN["left"], _MARGIN["right"], _MARGIN["top"], _MARGIN["bottom"]
    plot_w, plot_h = _CHART_W - left - right, _CHART_H - top - bottom
    x_all = fit.instants - time_zero
    y_ms = fit.offsets * 1000
    x_low, x_high = float(x_all.min()), float(x_all.max())
    if x_high - x_low < 1:
        x_low, x_high = x_low - 1, x_high + 1
    line_x = np.array([x_low, x_high])
    line_y = fit.offset_at(line_x + time_zero) * 1000
    kept_y = y_ms[fit.kept]
    y_low = float(min(kept_y.min(), line_y.min()))
    y_high = float(max(kept_y.max(), line_y.max()))
    pad = max((y_high - y_low) * 0.12, 0.5)
    y_low, y_high = y_low - pad, y_high + pad

    def sx(x: float) -> float:
        return left + (x - x_low) / (x_high - x_low) * plot_w

    def sy(y: float) -> float:
        return top + (y_high - y) / (y_high - y_low) * plot_h

    parts = [f'<svg viewBox="0 0 {_CHART_W} {_CHART_H}" width="100%" role="img" '
             f'aria-label="Clock offset of {html.escape(name)} over time" xmlns="http://www.w3.org/2000/svg">']
    y_ticks, y_dec = _ticks(y_low, y_high, 6)
    for value in y_ticks:
        y = sy(value)
        parts.append(f'<line x1="{left}" x2="{left + plot_w}" y1="{y:.1f}" y2="{y:.1f}" '
                     f'stroke="var(--grid)" stroke-width="1"/>')
        parts.append(f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end">{value:,.{y_dec}f}</text>')
    x_ticks, x_dec = _ticks(x_low, x_high, 6)
    for value in x_ticks:
        x = sx(value)
        parts.append(f'<text x="{x:.1f}" y="{top + plot_h + 18}" text-anchor="middle">{value:,.{x_dec}f}</text>')
    parts.append(f'<line x1="{left}" x2="{left + plot_w}" y1="{top + plot_h}" y2="{top + plot_h}" '
                 f'stroke="var(--text-secondary)" stroke-width="1"/>')
    parts.append(f'<text x="{left + plot_w / 2:.1f}" y="{_CHART_H - 4}" text-anchor="middle">'
                 'Time from video start (s)</text>')
    parts.append(f'<text transform="translate(14 {top + plot_h / 2:.1f}) rotate(-90)" text-anchor="middle">'
                 'Offset (ms)</text>')
    parts.append(f'<polyline points="{sx(line_x[0]):.1f},{sy(line_y[0]):.1f} {sx(line_x[1]):.1f},'
                 f'{sy(line_y[1]):.1f}" fill="none" stroke="var(--series-2)" stroke-width="2" '
                 'stroke-linecap="round"/>')
    hidden = 0
    for x, y, trip, kept in zip(x_all, y_ms, fit.trips * 1000, fit.kept, strict=True):
        if not y_low <= y <= y_high:
            hidden += 1
            continue
        tip = f"<title>{x:,.1f} s: offset {y:,.3f} ms, round trip {trip:.2f} ms{'' if kept else ' (dropped)'}</title>"
        if kept:
            parts.append(f'<circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="4" fill="var(--series-1)" '
                         f'stroke="var(--surface-1)" stroke-width="2">{tip}</circle>')
        else:
            parts.append(f'<circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="4" fill="none" '
                         f'stroke="var(--dropped)" stroke-width="1.5">{tip}</circle>')
    parts.append("</svg>")
    return "".join(parts), hidden


_LEGEND = (
    '<div class="legend">'
    '<span><svg width="12" height="12"><circle cx="6" cy="6" r="4" fill="var(--series-1)"/></svg>'
    'Measured offset</span>'
    '<span><svg width="12" height="12"><circle cx="6" cy="6" r="4" fill="none" stroke="var(--dropped)" '
    'stroke-width="1.5"/></svg>Dropped (long round trip)</span>'
    '<span><svg width="18" height="12"><line x1="1" x2="17" y1="6" y2="6" stroke="var(--series-2)" '
    'stroke-width="2" stroke-linecap="round"/></svg>Fitted line</span>'
    '</div>'
)

_COLUMNS = [
    ("Station", None), ("Offset at start (ms)", "offset_start_ms"), ("Offset at end (ms)", "offset_end_ms"),
    ("Drift (ppm)", "drift_ppm"), ("Measurements kept / taken", None), ("Best round trip (ms)", "best_round_trip_ms"),
    ("Residual (ms)", "residual_ms"), ("Uncertainty (ms)", "uncertainty_ms"),
    ("Uncertainty (frames)", "uncertainty_frames"), ("Repeated frames (%)", "repeated_pct"), ("Verdict", None),
]


def _verdict_html(value: str) -> str:
    css = value.replace(" ", "-")
    return f'<span class="verdict {css}">{html.escape(value)}</span>'


def _row(q: dict[str, Any]) -> str:
    cells = [html.escape(str(q["name"])) + ("<br><span class='note'>reference clock</span>" if q["reference"] else "")]
    for title, key in _COLUMNS[1:]:
        if key is None and title.startswith("Measurements"):
            cells.append("n/a" if q["reference"] else f"{q['samples_used']} / {q['samples']}")
        elif key is None:
            cells.append(_verdict_html(q["verdict"]))
        else:
            cells.append(_fmt(q[key], 3 if key == "uncertainty_frames" else 2))
    return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"


def _source_section(station_id: str, q: dict[str, Any], fit: ClockFit | None, time_zero: float) -> str:
    rows = [
        ("PC", html.escape(str(q.get("station") or station_id))),
        ("Recording", html.escape(str(q.get("file") or station_id))),
        ("Clock", "reference clock" if q["reference"] else "measured against the controller"),
        ("Offset at start", _fmt(q["offset_start_ms"], 3, " ms")),
        ("Offset at end", _fmt(q["offset_end_ms"], 3, " ms")),
        ("Drift", _fmt(q["drift_ppm"], 2, " ppm") + (" (bounded)" if q["drift_clipped"] else "")),
        ("Measurements kept / taken", "n/a" if q["reference"] else f"{q['samples_used']} / {q['samples']}"),
        ("Span of kept measurements", _fmt(q["span_s"], 1, " s")),
        ("Best round trip", _fmt(q["best_round_trip_ms"], 3, " ms")),
        ("Residual around the line", _fmt(q["residual_ms"], 3, " ms")),
        ("Uncertainty", _fmt(q["uncertainty_ms"], 3, " ms") + " / " + _fmt(q["uncertainty_frames"], 3, " frame")),
        ("Frames recorded", _fmt(q["frames"], 0)),
        ("Repeated frames", _fmt(q["repeated"], 0) + " (" + _fmt(q["repeated_pct"], 2, " %") + ")"),
        ("Verdict", _verdict_html(q["verdict"])),
    ]
    if q["note"] and not q["reference"]:
        rows.append(("Note", html.escape(q["note"])))
    if q["error"]:
        rows.append(("Recording error", html.escape(str(q["error"]))))
    table = '<table class="kv">' + "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in rows) + "</table>"
    if fit is None:
        figure = ('<p class="note">No clock measurement: this station records on the controller clock.</p>'
                  if q["reference"] else '<p class="note">No clock measurement was recorded for this station.</p>')
    else:
        svg, hidden = _chart(fit, time_zero, str(q["name"]))
        dropped = int((~fit.kept).sum())
        caption = (f"Clock offset of {html.escape(str(q['name']))} relative to the controller, "
                   f"{len(fit.offsets)} measurements, {dropped} dropped for a long round trip")
        if hidden:
            caption += f", {hidden} outside the plotted range"
        figure = f"<figure>{_LEGEND}{svg}<figcaption>{caption}.</figcaption></figure>"
    return (f'<section class="source"><h3>{html.escape(str(q["name"]))}</h3>'
            f'<div class="columns"><div>{table}</div><div>{figure}</div></div></section>')


def _validation_html(validation: Any) -> str:
    """Section on the end-to-end error measured with validation flashes, if the session has one."""
    if not isinstance(validation, dict) or not validation:
        return ""
    title = "<h2>Measured with validation flashes</h2>"
    if validation.get("error"):
        return f'{title}<p class="note">The flash measurement failed: {html.escape(str(validation["error"]))}</p>'
    rows = "".join(
        f"<tr><td>{html.escape(str(p.get('a')))} / {html.escape(str(p.get('b')))}</td>"
        f"<td>{_fmt(p.get('flashes'), 0)}</td><td>{_fmt(p.get('error_median_ms'), 1)}</td>"
        f"<td>{_fmt(p.get('error_max_abs_ms'), 1)}</td></tr>"
        for p in validation.get("pairs") or [] if isinstance(p, dict))
    table = ('<div class="wide"><table><thead><tr><th>Pair of stations</th><th>Flashes</th>'
             "<th>Median error (ms)</th><th>Largest error (ms)</th></tr></thead>"
             f"<tbody>{rows}</tbody></table></div>") if rows else ""
    return (f"{title}<p>Every recorded screen flashed at the same instants of the controller clock; the flashes "
            "were found again in each video and placed on the controller clock like every frame of the final "
            "video. The error is the difference between two stations for the same flash, display and capture "
            f"delays included. Worst error: {_fmt(validation.get('worst_error_ms'), 1, ' ms')} "
            f"({_fmt(validation.get('worst_error_frames'), 2, ' frame')}).</p>{table}")


def report_html(summary: dict[str, Any], quality: dict[str, Any] | None = None) -> str:
    """The self-contained HTML page of the report (no script, no external resource)."""
    quality = quality or sync_quality(summary)
    overall = quality["overall"]
    name = html.escape(str(quality["session"] or "session"))
    sources = summary.get("sources") or {}
    time_zero = summary.get("video_start")
    if not isinstance(time_zero, (int, float)):
        time_zero = max((float(s["t0"]) for s in sources.values() if s.get("t0") is not None), default=0.0)
    duration = quality.get("video_duration_s")
    facts = [f"controller {html.escape(str(quality['controller'] or 'n/a'))}",
             f"{quality['fps']:g} fps (one frame = {quality['frame_ms']:.1f} ms)",
             f"{len(sources)} source{'s' if len(sources) != 1 else ''}"]
    if isinstance(duration, (int, float)):
        facts.append(f"video {duration:,.1f} s")
    tiles = [
        ("Overall verdict", _verdict_html(overall["verdict"])),
        ("Worst uncertainty", _fmt(overall["worst_uncertainty_ms"], 2, " ms")),
        ("In frames", _fmt(overall["worst_uncertainty_frames"], 3)),
        ("Worst pair of sources", _fmt(overall["worst_pair_ms"], 2, " ms")),
        ("Clock measurements", _fmt(overall["measurements"], 0)),
    ]
    header = "".join(f"<th>{html.escape(title)}</th>" for title, _ in _COLUMNS)
    rows = "".join(_row(q) for q in quality["sources"].values())
    sections = "".join(_source_section(source_id, q, fit_clock(source_samples(summary, source_id)), float(time_zero))
                       for source_id, q in quality["sources"].items())
    sections += _validation_html(quality.get("validation"))
    frame_ms = quality["frame_ms"]
    method = (
        "<p>The controller measures the clock offset of each remote station at start, every 15 seconds during "
        "recording and at stop. Each measurement sends several clock requests and keeps the one with the "
        "shortest round trip (Cristian's method), so the true offset lies within half that round trip of the "
        "measured value.</p>"
        "<p>Measurements whose round trip exceeds 1.5 times the shortest one plus 5 ms are dropped. A line is "
        "fitted through the others, weighted by the inverse of their round trip; its slope is the drift, bounded "
        "to 200 ppm, and is fitted only from at least 3 measurements spanning at least 60 s. Every recording is "
        "placed on the controller clock with this line.</p>"
        "<p>The residual is the standard deviation of the kept measurements around the line, with one degree of "
        "freedom per fitted parameter. The uncertainty combines half the best round trip and the residual in "
        "quadrature; it is conservative, since the line averages many measurements. The worst pair combines the "
        "two largest uncertainties, for two stations both measured against the controller. Verdict: "
        f"excellent below half a frame ({frame_ms / 2:.1f} ms), good below one frame ({frame_ms:.1f} ms), "
        "to check otherwise.</p>"
        "<p>These figures cover clock alignment only. The capture places each screen read in the frame slot "
        "during which it was read, which adds less than one frame period. Repeated frames are slots filled "
        "with the previous image because the capture fell behind.</p>"
    )
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>Synchronization report: {name}</title>\n<style>{_STYLE}</style>\n</head>\n"
        '<body class="viz-root">\n<main>\n'
        f"<h1>Synchronization quality</h1>\n<p class=\"sub\">Session {name}: {', '.join(facts)}</p>\n"
        '<div class="overall">'
        + "".join(f'<div class="tile"><div class="label">{label}</div><div class="value">{value}</div></div>'
                  for label, value in tiles)
        + "</div>\n<h2>Sources</h2>\n"
        f'<div class="wide"><table class="sources"><thead><tr>{header}</tr></thead><tbody>{rows}</tbody>'
        "</table></div>\n"
        f"{sections}\n<h2>Method</h2>\n<div class=\"method\">{method}</div>\n</main>\n</body>\n</html>\n"
    )


def write_report(session_dir: str | Path) -> list[Path]:
    """Read session.json and write sync_report.json and sync_report.html next to it."""
    folder = Path(session_dir)
    summary = json.loads((folder / SESSION_FILE).read_text(encoding="utf-8"))
    quality = sync_quality(summary)
    json_path, html_path = folder / REPORT_JSON, folder / REPORT_HTML
    json_path.write_text(json.dumps(quality, indent=2, ensure_ascii=False), encoding="utf-8")
    html_path.write_text(report_html(summary, quality), encoding="utf-8")
    return [json_path, html_path]
