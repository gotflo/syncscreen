"""Clock offset fitting and address parsing (control.py)."""
from __future__ import annotations

import numpy as np
import pytest

from syncscreen import control
from syncscreen.control import fit_clock_offset, normalize_address, to_controller_time

T0 = 1_800_000_000.0


def test_no_sample_gives_zero_offset():
    offset, drift = fit_clock_offset([])
    assert drift == 0.0
    assert offset(T0) == 0.0 and offset(T0 + 1000) == 0.0


def test_constant_samples_short_span():
    samples = [(0.250, 0.004, T0 + i) for i in range(5)]
    offset, drift = fit_clock_offset(samples)
    assert drift == 0.0
    assert offset(T0) == pytest.approx(0.250)
    assert offset(T0 + 3600) == pytest.approx(0.250)


def test_constant_samples_long_span():
    samples = [(-1.5, 0.003, T0 + 15 * i) for i in range(41)]
    offset, drift = fit_clock_offset(samples)
    assert abs(drift) < 1e-9
    assert offset(T0 + 300) == pytest.approx(-1.5, abs=1e-6)


def test_short_span_uses_weighted_mean_of_best_round_trips():
    # The sample with a long round trip is dropped, the others are averaged.
    samples = [(0.100, 0.002, T0), (0.102, 0.002, T0 + 10), (0.400, 0.300, T0 + 20)]
    offset, drift = fit_clock_offset(samples)
    assert drift == 0.0
    assert offset(T0) == pytest.approx(0.101, abs=1e-6)


def test_known_drift_recovered_with_noise_and_outlier():
    rng = np.random.default_rng(1234)
    drift_true, base = 30e-6, 2.345

    def true_offset(t):
        return base + drift_true * (t - T0)

    samples = []
    for i in range(41):  # every 15 s for 10 minutes
        t = T0 + 15.0 * i
        trip = float(rng.uniform(0.002, 0.004))
        samples.append((true_offset(t) + float(rng.normal(0, 0.0005)), trip, t))
    # One measurement during a network hiccup: long, asymmetric round trip.
    samples.insert(20, (true_offset(T0 + 301) + 0.120, 0.250, T0 + 301))
    offset, drift = fit_clock_offset(samples)
    assert drift == pytest.approx(drift_true, abs=5e-6)
    for t in np.linspace(T0, T0 + 600, 25):
        assert abs(offset(t) - true_offset(t)) < 0.003


def test_drift_is_bounded():
    samples = [(1e-2 * i, 0.002, T0 + 10.0 * i) for i in range(20)]  # 1000 ppm
    _, drift = fit_clock_offset(samples)
    assert drift == pytest.approx(control.MAX_DRIFT)
    samples = [(-1e-2 * i, 0.002, T0 + 10.0 * i) for i in range(20)]
    _, drift = fit_clock_offset(samples)
    assert drift == pytest.approx(-control.MAX_DRIFT)


def test_to_controller_time_inverts_a_known_offset():
    def offset(controller_instant):  # station = controller + offset(controller)
        return 3.75 + 150e-6 * (controller_instant - T0)

    for controller_instant in (T0, T0 + 123.456, T0 + 3600.0):
        station_instant = controller_instant + offset(controller_instant)
        assert to_controller_time(station_instant, offset) == pytest.approx(controller_instant, abs=1e-6)


def test_to_controller_time_constant_offset():
    assert to_controller_time(T0 + 10.0, lambda t: 10.0) == pytest.approx(T0)


@pytest.mark.parametrize(("text", "expected"), [
    ("192.168.1.20", "192.168.1.20:5000"),
    ("192.168.1.20:6000", "192.168.1.20:6000"),
    ("  pc-sim  ", "pc-sim:5000"),
    ("http://192.168.1.20:5001/", "192.168.1.20:5001"),
    ("PC_SIM.local:05000", "PC_SIM.local:5000"),
    ("10.0.0.1:65535", "10.0.0.1:65535"),
    ("10.0.0.1:1", "10.0.0.1:1"),
])
def test_normalize_address_valid(text, expected):
    assert normalize_address(text) == expected


def test_normalize_address_custom_default_port():
    assert normalize_address("10.1.2.3", default_port=7000) == "10.1.2.3:7000"


@pytest.mark.parametrize("text", [
    None, "", "   ", "http://",
    "10.0.0.1:0", "10.0.0.1:65536", "10.0.0.1:99999", "10.0.0.1:-1", "10.0.0.1:",
    "10.0.0.1:abc", "bad host:5000", "evil.com/x:5000", "a;b:5000", "[::1]:5000",
    "https://10.0.0.1:5000", "10.0.0.1:5000/api",
])
def test_normalize_address_invalid(text):
    with pytest.raises(ValueError):
        normalize_address(text)
