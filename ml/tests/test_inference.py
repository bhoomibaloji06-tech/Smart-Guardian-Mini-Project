"""Tests: contract, robustness, and predictions on normal vs fault telemetry.

Run from ml/:   python -m pytest -q
Models must exist (python src/train.py).  Sessions here use seeds disjoint from training.
"""

import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from inference import predict  # noqa: E402
from src import config as C  # noqa: E402
from src.sample_windows import session, trip_index, window_rows  # noqa: E402

KEYS = set(C.OUTPUT_KEYS)


def _base_row(**kw):
    r = {
        "door": True,
        "plug": True,
        "volt": 5.02,
        "curr": 340.5,
        "pwr": 1709.3,
        "energy": 0.0004,
        "temp": 26.5,
        "overTemp": False,
        "overCurrent": False,
        "eStop": False,
        "charging": True,
    }
    r.update(kw)
    return r


def _noisy_window(n=30, seed=0, **over):
    rng = np.random.default_rng(seed)
    rows = []
    for _ in range(n):
        v, c = 5.02 + rng.normal(0, 0.012), 340.5 + rng.normal(0, 3)
        rows.append(
            _base_row(
                volt=round(v, 3),
                curr=round(c, 1),
                pwr=round(v * c, 1),
                temp=round(26.5 + rng.normal(0, 0.05), 3),
                **over,
            )
        )
    return rows


# ------------------------------------------------------------------ contract
def test_hardware_thresholds_untouched():
    assert C.TEMP_CUTOFF_C == 38.0 and C.CURRENT_CUTOFF_MA == 800.0
    assert set(C.CONTRACT_FIELDS) == {
        "door",
        "plug",
        "volt",
        "curr",
        "pwr",
        "energy",
        "temp",
        "overTemp",
        "overCurrent",
        "eStop",
        "charging",
    }


def test_output_contract_and_json():
    out = predict(_noisy_window())
    assert set(out) == KEYS
    json.dumps(out)  # JSON-serialisable
    assert isinstance(out["anomaly_score"], float) and 0.0 <= out["anomaly_score"] <= 1.0
    for k in ("thermal_warning", "current_warning", "sensor_dropout"):
        assert type(out[k]) is bool
    assert (
        isinstance(out["estimated_time_to_full_min"], int)
        and out["estimated_time_to_full_min"] >= 0
    )
    assert isinstance(out["estimated_cost"], float) and out["estimated_cost"] >= 0


def test_details_do_not_change_contract_keys_and_input_not_mutated():
    w = _noisy_window()
    before = copy.deepcopy(w)
    out = predict(w, details=True)
    assert KEYS <= set(out) and set(out) - KEYS == {"details"}
    json.dumps(out)
    assert w == before


# ------------------------------------------------------------------ robustness
@pytest.mark.parametrize("bad", [None, float("nan"), "abc", -127.0, float("inf"), 1e9])
def test_invalid_temperature_values_do_not_crash(bad):
    w = _noisy_window()
    for r in w[-8:]:
        r["temp"] = bad
    out = predict(w)
    assert set(out) == KEYS and out["sensor_dropout"] is True


def test_missing_keys_empty_and_short_windows():
    assert set(predict([])) == KEYS and predict([])["sensor_dropout"] is True
    assert set(predict([{}] * 10)) == KEYS
    assert set(predict([{"temp": 26.0}] * 3)) == KEYS
    assert set(predict(_noisy_window(n=3))) == KEYS
    assert set(predict([None, "x", 5])) == KEYS  # garbage rows


def test_ina219_dead_and_frozen_flagged():
    dead = _noisy_window()
    for r in dead[-6:]:
        r.update(volt=0.0, curr=0.0, pwr=0.0)
    assert predict(dead)["sensor_dropout"] is True
    nulls = _noisy_window()
    for r in nulls[-6:]:
        r.update(volt=None, curr=None, pwr=None)
    out = predict(nulls)
    assert out["sensor_dropout"] is True and out["estimated_time_to_full_min"] is None
    frozen = _noisy_window()
    for r in frozen[-12:]:
        r.update(volt=5.02, curr=340.5, pwr=1709.3, temp=26.5)
    assert predict(frozen)["sensor_dropout"] is True


def test_not_charging_gives_no_estimate():
    w = _noisy_window()
    w[-1].update(charging=False)
    out = predict(w)
    assert out["estimated_time_to_full_min"] is None and out["estimated_cost"] is None


def test_estimator_uses_soc_and_tariff():
    w = _noisy_window()
    low = predict(w, soc=0.2)["estimated_time_to_full_min"]
    high = predict(w, soc=0.9)["estimated_time_to_full_min"]
    assert low > high
    c1 = predict(w, soc=0.2, tariff_per_kwh=8.0)["estimated_cost"]
    c2 = predict(w, soc=0.2, tariff_per_kwh=16.0)["estimated_cost"]
    assert c2 == pytest.approx(2 * c1, rel=0.05)
    assert predict(w, soc=1.0)["estimated_time_to_full_min"] == 0


def test_ml_never_alters_hardware_flags():
    """Hardware latched a cutoff: ML still just reports; it has no actuator path."""
    w = _noisy_window()
    w[-1].update(overTemp=True, charging=False)
    out = predict(w, details=True)
    assert out["details"]["hardware_cutoff_flags_in_last_sample"]["overTemp"] is True
    assert out["details"]["advisory_only"] is True


# ------------------------------------------------------------------ behaviour on unseen synthetic sessions
def test_normal_telemetry_rarely_warns():
    n_win = fp = 0
    for i in range(8):
        df = session("normal", i)
        for end in range(40, len(df), 25):
            if not df["charging"].iat[end]:
                continue
            o = predict(window_rows(df, end))
            n_win += 1
            fp += o["thermal_warning"] or o["current_warning"] or o["sensor_dropout"]
    assert n_win > 100
    assert fp / n_win <= 0.05, f"false-warning rate {fp / n_win:.3f}"


def test_thermal_drift_warned_before_cutoff():
    ok = tried = 0
    k = 0
    while tried < 8 and k < 60:
        df = session("thermal_drift", k)
        k += 1
        t = trip_index(df)
        if t is None or not df["overTemp"].any() or t < 90:
            continue
        tried += 1
        warned = any(predict(window_rows(df, e))["thermal_warning"] for e in range(30, t - 20, 5))
        ok += warned
    assert tried == 8 and ok >= 7, f"{ok}/{tried}"


def test_thermal_warning_fires_with_real_headroom():
    """Warning must come while the measured temperature is still clearly below 38 C."""
    margins = []
    k = 0
    while len(margins) < 6 and k < 60:
        df = session("thermal_drift", k)
        k += 1
        t = trip_index(df)
        if t is None or not df["overTemp"].any() or t < 90:
            continue
        for e in range(30, t, 3):
            if predict(window_rows(df, e))["thermal_warning"]:
                margins.append(C.TEMP_CUTOFF_C - float(df["temp"].iat[e]))
                break
    assert len(margins) == 6 and np.median(margins) >= 2.0, margins


def test_current_anomaly_detected():
    hit = tot = 0
    k = 0
    while tot < 8 and k < 60:
        df = session("current_anomaly", k)
        k += 1
        lab = np.where(df["label"].to_numpy() == 2)[0]
        if len(lab) < 40:
            continue
        tot += 1
        hit += any(predict(window_rows(df, int(e)))["current_warning"] for e in lab[10::3])
    assert tot == 8 and hit >= 7, f"{hit}/{tot}"


def test_sensor_dropout_detected():
    hit = tot = 0
    for k in range(8):
        df = session("sensor_dropout", k)
        lab = np.where(df["label"].to_numpy() == 3)[0]
        if len(lab) < 8:
            continue
        tot += 1
        hit += predict(window_rows(df, int(lab[0]) + 4))["sensor_dropout"]  # events last >= 5 s
    assert tot >= 6 and hit == tot, f"{hit}/{tot}"
