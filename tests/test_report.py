"""Synchronization quality report (report.py)."""
from __future__ import annotations

import json
import math
import re

import numpy as np
import pytest

from syncscreen import control, report

FPS = 30
FRAME_MS = 1000 / FPS
T0 = 1_800_000_000.0
DRIFT = 30e-6
NOISE = 0.0005  # 0.5 ms
REMOTE = "192.168.1.20:5000"


def measurements(rng, drift=DRIFT, noise=NOISE, trips=(0.002, 0.004), count=42, every=15.0, outlier=True):
    """Offset measurements as the controller takes them: start, every 15 s, stop."""
    def true_offset(t):
        return 2.345 + drift * (t - T0)

    samples = [[true_offset(T0 - 1 + every * i) + float(rng.normal(0, noise)), float(rng.uniform(*trips)),
                T0 - 1 + every * i] for i in range(count)]
    if outlier:  # a measurement during a network hiccup: long, asymmetric round trip
        samples.insert(count // 4, [true_offset(T0 + 150) + 0.120, 0.250, T0 + 150])
    return samples


def remote_source(samples, name="PC-SIM", address=REMOTE, repeated=40):
    offset, drift = control.fit_clock_offset(samples)
    t0_station = T0 + 0.35 + 2.345 + DRIFT * 0.35
    t_end_station = t0_station + 600
    return {"name": name, "address": address, "file": f"{name}.mp4",
            "t0": control.to_controller_time(t0_station, offset),
            "t_end": control.to_controller_time(t_end_station, offset),
            "t0_station": t0_station, "t_end_station": t_end_station,
            "offset_start": offset(t0_station), "offset_end": offset(t_end_station),
            "drift_ppm": round(drift * 1e6, 2), "clock_samples": len(samples),
            "best_round_trip_ms": round(min(s[1] for s in samples) * 1000, 2), "frames": 18000,
            "repeated": repeated, "capture": "dxcam", "encoder": "libx264", "width": 2560, "height": 1440,
            "monitor": 0, "error": None}


def make_summary(seed: int = 3) -> dict:
    rng = np.random.default_rng(seed)
    samples = measurements(rng)
    local = {"name": "PC-CTRL", "address": None, "file": "PC-CTRL.mp4", "t0": T0 + 0.2, "t_end": T0 + 600.2,
             "t0_station": T0 + 0.2, "t_end_station": T0 + 600.2, "offset_start": 0.0, "offset_end": 0.0,
             "drift_ppm": 0.0, "clock_samples": 0, "best_round_trip_ms": 0.0, "frames": 18000, "repeated": 9,
             "capture": "dxcam", "encoder": "libx264", "width": 1920, "height": 1080, "monitor": 0, "error": None}
    return {
        "name": "session_20261206_101500", "fps": FPS, "controller": "PC-CTRL", "video_start": T0 + 0.2,
        "video_end": T0 + 600.35, "video_duration": 600.15, "status": "done", "final": "final.mp4",
        "sources": {"local": local, REMOTE: remote_source(samples)},
        "switches": [], "switches_raw": [[T0 + 0.2, "local"]], "segments": [],
        "clock_samples": {REMOTE: samples}, "errors": {},
        "markers": [{"t": T0 + 100, "seconds": 99.8, "label": "Engine failure", "source": "operator"}],
    }


@pytest.fixture
def summary() -> dict:
    return make_summary()


# --- the fit ---------------------------------------------------------------------------------


def test_same_bound_as_the_assembly():
    assert report.MAX_DRIFT == control.MAX_DRIFT


@pytest.mark.parametrize("samples", [
    measurements(np.random.default_rng(1)),
    measurements(np.random.default_rng(2), count=3, every=10, outlier=False),  # short span: constant offset
    measurements(np.random.default_rng(3), drift=500e-6),  # beyond the bound
    [[0.5, 0.003, T0]],
])
def test_fit_is_the_one_of_the_assembly(samples):
    offset, drift = control.fit_clock_offset(samples)
    fit = report.fit_clock(samples)
    assert fit is not None
    assert fit.slope == pytest.approx(drift, abs=1e-12)
    for t in (T0, T0 + 123.4, T0 + 600):
        assert float(fit.offset_at(t)) == pytest.approx(offset(t), abs=1e-9)


def test_no_sample_no_fit():
    assert report.fit_clock([]) is None


def test_long_round_trips_are_dropped():
    fit = report.fit_clock(measurements(np.random.default_rng(4)))
    assert fit is not None
    assert int(fit.kept.sum()) == 42 and len(fit.kept) == 43
    assert float(fit.trips[~fit.kept][0]) == 0.250


# --- per source ------------------------------------------------------------------------------


def test_drift_and_uncertainty_recovered(summary):
    quality = report.sync_quality(summary)
    remote = quality["sources"][REMOTE]
    assert remote["drift_ppm"] == pytest.approx(30, abs=3)
    assert not remote["drift_clipped"]
    assert remote["samples"] == 43 and remote["samples_used"] == 42
    assert remote["span_s"] == pytest.approx(615, abs=1)
    best = min(s[1] for s in summary["clock_samples"][REMOTE]) * 1000
    assert remote["best_round_trip_ms"] == pytest.approx(best, abs=1e-3)
    # The scatter around the line is the 0.5 ms noise of the measurements.
    assert 0.35 < remote["residual_ms"] < 0.7
    assert remote["uncertainty_ms"] == pytest.approx(math.hypot(best / 2, remote["residual_ms"]), abs=2e-3)
    assert remote["uncertainty_ms"] >= best / 2
    assert remote["uncertainty_frames"] == pytest.approx(remote["uncertainty_ms"] / FRAME_MS, abs=1e-3)
    assert remote["verdict"] == "excellent"
    assert remote["offset_start_ms"] == pytest.approx(2345.0, abs=1.5)
    assert remote["offset_end_ms"] - remote["offset_start_ms"] == pytest.approx(600 * 30e-3, abs=2)
    assert remote["repeated_pct"] == pytest.approx(100 * 40 / 18000, abs=1e-3)
    assert not remote["reference"]


def test_local_station_is_the_reference(summary):
    local = report.sync_quality(summary)["sources"]["local"]
    assert local["reference"] and local["note"] == "reference clock"
    assert local["uncertainty_ms"] == 0.0 and local["uncertainty_frames"] == 0.0
    assert local["samples"] == 0 and local["verdict"] == "excellent"
    assert local["repeated_pct"] == pytest.approx(0.05)


def test_overall_summary(summary):
    quality = report.sync_quality(summary)
    overall = quality["overall"]
    remote = quality["sources"][REMOTE]
    assert overall["worst_source"] == REMOTE
    assert overall["worst_uncertainty_ms"] == remote["uncertainty_ms"]
    assert overall["worst_uncertainty_frames"] == pytest.approx(remote["uncertainty_ms"] / FRAME_MS, abs=1e-3)
    # Between the controller (reference) and the remote station, only the remote uncertainty counts.
    assert overall["worst_pair_ms"] == pytest.approx(remote["uncertainty_ms"], abs=1e-3)
    assert overall["measurements"] == 43
    assert overall["verdict"] == "excellent"
    assert quality["fps"] == FPS and quality["frame_ms"] == pytest.approx(33.333)


def test_two_remote_stations_combine_in_the_worst_pair(summary):
    rng = np.random.default_rng(9)
    other = measurements(rng, noise=0.002, trips=(0.010, 0.012))
    summary["sources"]["10.0.0.7:5000"] = remote_source(other, "PC-ATC", "10.0.0.7:5000")
    summary["clock_samples"]["10.0.0.7:5000"] = other
    quality = report.sync_quality(summary)
    a = quality["sources"][REMOTE]["uncertainty_ms"]
    b = quality["sources"]["10.0.0.7:5000"]["uncertainty_ms"]
    assert b > a
    assert quality["overall"]["worst_source"] == "10.0.0.7:5000"
    assert quality["overall"]["worst_pair_ms"] == pytest.approx(math.hypot(a, b), abs=2e-3)


@pytest.mark.parametrize(("trip", "noise", "expected"), [
    (0.002, 0.0005, "excellent"),   # about 1 ms
    (0.040, 0.002, "good"),         # about 20 ms: more than half a frame
    (0.070, 0.002, "to check"),     # about 35 ms: more than a frame
])
def test_verdict_follows_the_frame_duration(summary, trip, noise, expected):
    samples = measurements(np.random.default_rng(5), noise=noise, trips=(trip, trip), outlier=False)
    summary["clock_samples"][REMOTE] = samples
    remote = report.sync_quality(summary)["sources"][REMOTE]
    assert remote["verdict"] == expected
    assert remote["uncertainty_ms"] >= trip * 1000 / 2


def test_verdict_thresholds():
    assert report.verdict(0.0, FRAME_MS) == "excellent"
    assert report.verdict(16.6, FRAME_MS) == "excellent"
    assert report.verdict(16.7, FRAME_MS) == "good"
    assert report.verdict(33.4, FRAME_MS) == "to check"
    assert report.verdict(None, FRAME_MS) == "to check"


def test_single_measurement_gives_half_the_round_trip(summary):
    summary["clock_samples"][REMOTE] = [[2.345, 0.004, T0]]
    remote = report.sync_quality(summary)["sources"][REMOTE]
    assert remote["residual_ms"] is None
    assert remote["uncertainty_ms"] == pytest.approx(2.0)
    assert "too few" in remote["note"]


def test_drift_beyond_the_bound_is_flagged(summary):
    summary["clock_samples"][REMOTE] = measurements(np.random.default_rng(6), drift=500e-6)
    remote = report.sync_quality(summary)["sources"][REMOTE]
    assert remote["drift_clipped"] and remote["drift_ppm"] == pytest.approx(200)
    assert "200 ppm" in remote["note"]
    assert remote["verdict"] == "to check"


def test_remote_station_without_measurement_is_to_check(summary):
    del summary["clock_samples"][REMOTE]
    quality = report.sync_quality(summary)
    assert quality["sources"][REMOTE]["uncertainty_ms"] is None
    assert quality["sources"][REMOTE]["note"] == "no clock measurement"
    assert quality["overall"]["verdict"] == "to check"


def test_sources_keyed_by_recording_use_their_station_samples(summary):
    remote = summary["sources"].pop(REMOTE)
    summary["sources"][f"{REMOTE}#0/1"] = dict(remote, logical=f"{REMOTE}#0")
    summary["sources"]["local#0"] = dict(summary["sources"].pop("local"), logical="local#0")
    quality = report.sync_quality(summary)
    assert quality["sources"][f"{REMOTE}#0/1"]["samples"] == 43
    assert quality["sources"]["local#0"]["reference"]


# --- files ------------------------------------------------------------------------------------


def test_write_report(tmp_path, summary):
    summary["sources"][REMOTE]["name"] = "PC <SIM> & co"
    (tmp_path / "session.json").write_text(json.dumps(summary), encoding="utf-8")
    paths = report.write_report(tmp_path)
    assert [p.name for p in paths] == ["sync_report.json", "sync_report.html"]
    assert json.loads(paths[0].read_text(encoding="utf-8")) == json.loads(json.dumps(report.sync_quality(summary)))

    page = paths[1].read_text(encoding="utf-8")
    assert page.startswith("<!DOCTYPE html>")
    assert "<script" not in page and "http://" not in page.replace("http://www.w3.org/2000/svg", "")
    assert page.count("<table") == page.count("</table>") >= 3  # overview + one per source
    assert page.count("<svg") == page.count("</svg>")
    # One chart: the reference station has no measurement to plot.
    charts = re.findall(r'<svg viewBox="0 0 \d+ \d+".*?</svg>', page, flags=re.S)
    assert len(charts) == 1
    chart = charts[0]
    assert chart.count("<polyline") == 1  # the fitted line
    assert chart.count('fill="var(--series-1)"') == 42  # kept measurements
    assert "(dropped)" not in chart  # the outlier lies far outside the plotted range
    assert "1 outside the plotted range" in page
    assert "PC &lt;SIM&gt; &amp; co" in page and "PC <SIM>" not in page
    assert "reference clock" in page and "excellent" in page
    assert "30." in page or "29." in page  # the drift in ppm


def test_report_shows_the_flash_validation(tmp_path, summary):
    summary["validation"] = {"frame_ms": 33.3, "stations": {}, "worst_error_ms": 12.5, "worst_error_frames": 0.38,
                             "pairs": [{"a": "PC-CTRL", "b": "PC-SIM", "flashes": 5, "error_median_ms": 4.2,
                                        "error_max_abs_ms": 12.5}]}
    (tmp_path / "session.json").write_text(json.dumps(summary), encoding="utf-8")
    page = report.write_report(tmp_path)[1].read_text(encoding="utf-8")
    assert "Measured with validation flashes" in page
    assert "PC-CTRL / PC-SIM" in page and "12.5 ms" in page


def test_report_without_validation_has_no_flash_section(tmp_path, summary):
    (tmp_path / "session.json").write_text(json.dumps(summary), encoding="utf-8")
    page = report.write_report(tmp_path)[1].read_text(encoding="utf-8")
    assert "validation flashes" not in page
