"""Feature engineering shared by training AND inference (one code path => no skew).

Raw telemetry keeps the locked contract (volt V, curr mA, pwr mW, energy kWh,
temp degC).  Invalid readings are mapped to NaN first (DS18B20 -127, None/NaN/str,
out-of-range, dead INA219 reporting ~0 V) and surfaced as *missing-sensor indicators*;
model inputs are then filled with neutral values so models never see NaN.
"""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np
import pandas as pd

from . import config as C

# --------------------------------------------------------------------------- sanitising
_NEUTRAL = {"temp": 25.0, "volt": 5.0, "curr": 0.0, "pwr_w": 0.0}


def _num(x) -> float:
    """Best-effort float; None/NaN/inf/garbage -> NaN. Booleans -> 0/1."""
    if x is None:
        return math.nan
    try:
        v = float(x)
    except (TypeError, ValueError):
        return math.nan
    return v if math.isfinite(v) else math.nan


def sanitize_window(window: Sequence[dict]) -> dict:
    """list[dict] (contract fields, optional `timestamp`/`ts`/`t_s`, optional `soc`)
    -> dict of equal-length numpy arrays with NaN marking invalid readings."""
    n = len(window)
    cols = {k: np.full(n, np.nan) for k in ("temp", "volt", "curr", "pwr", "energy", "t")}
    flags = {k: np.zeros(n) for k in ("charging", "overTemp", "overCurrent", "eStop")}
    for i, row in enumerate(window):
        if not isinstance(row, dict):
            continue
        for k in ("temp", "volt", "curr", "pwr", "energy"):
            cols[k][i] = _num(row.get(k))
        for k in flags:
            v = row.get(k)
            flags[k][i] = 1.0 if v is True or (isinstance(v, (int, float)) and v == 1) else 0.0
        ts = row.get("timestamp", row.get("ts", row.get("t_s")))
        cols["t"][i] = _num(ts)
    return _finish(cols, flags)


def sanitize_frame(df: pd.DataFrame) -> dict:
    """Vectorised version for a whole session DataFrame (training)."""
    cols = {
        k: pd.to_numeric(df[k], errors="coerce").to_numpy(float)
        for k in ("temp", "volt", "curr", "pwr", "energy")
    }
    cols["t"] = (
        pd.to_numeric(df["timestamp"], errors="coerce").to_numpy(float)
        if "timestamp" in df
        else np.full(len(df), np.nan)
    )
    flags = {
        k: df[k].astype(float).to_numpy() for k in ("charging", "overTemp", "overCurrent", "eStop")
    }
    return _finish(cols, flags)


def _finish(cols: dict, flags: dict) -> dict:
    temp, volt, curr, pwr = (cols[k].copy() for k in ("temp", "volt", "curr", "pwr"))
    temp[~((temp > C.VALID_TEMP_C[0]) & (temp < C.VALID_TEMP_C[1]))] = np.nan  # also kills -127
    volt_bad = ~((volt >= C.VALID_VOLT_V[0]) & (volt <= C.VALID_VOLT_V[1]))
    curr_bad = ~((curr >= C.VALID_CURR_MA[0]) & (curr <= C.VALID_CURR_MA[1]))
    pwr_bad = ~np.isfinite(pwr)
    ina_bad = volt_bad | curr_bad | pwr_bad  # dead INA219 => all three untrusted
    volt[ina_bad] = np.nan
    curr[ina_bad] = np.nan
    pwr[ina_bad] = np.nan
    t = cols["t"].copy()
    if not np.all(np.isfinite(t)) or len(t) > 1 and np.any(np.diff(t) <= 0):
        t = np.arange(len(t), dtype=float) * C.SAMPLE_PERIOD_S
    return dict(
        t=t,
        temp=temp,
        volt=volt,
        curr=curr,
        pwr_w=pwr / 1000.0,  # mW -> W
        energy_kwh=cols["energy"],
        **flags,
    )


# --------------------------------------------------------------------------- helpers
def _slope(t: np.ndarray, y: np.ndarray, min_pts: int = 3) -> float:
    m = np.isfinite(y)
    if m.sum() < min_pts:
        return 0.0
    tt, yy = t[m], y[m]
    tt = tt - tt.mean()
    den = float(np.dot(tt, tt))
    return float(np.dot(tt, yy - yy.mean()) / den) if den > 0 else 0.0


def _nan_stat(fn, x, default):
    x = x[np.isfinite(x)]
    return float(fn(x)) if x.size else default


def _tail_invalid_run(bad: np.ndarray) -> int:
    run = 0
    for b in bad[::-1]:
        if not b:
            break
        run += 1
    return run


# --------------------------------------------------------------------------- anomaly features
ANOMALY_FEATURES = [
    "temp_last",
    "temp_mean",
    "temp_slope5",
    "temp_slope30",
    "temp_accel",
    "temp_rise30",
    "temp_std5",
    "temp_headroom",
    "temp_eta_s",
    "curr_mean",
    "curr_mean5",
    "curr_var10",
    "curr_var30",
    "curr_peak",
    "curr_peak10",
    "curr_headroom",
    "curr_absdiff_mean10",
    "curr_absdiff_max",
    "curr_dev_max",
    "curr_slope30",
    "volt_mean",
    "volt_std",
    "pwr_mean_w",
    "pwr_mean_w5",
    "miss_temp",
    "miss_curr",
    "miss_volt",
    "miss_any10",
    "tail_invalid_any",
    "tail_invalid_temp",
    "tail_invalid_ina",
    "frozen_frac",
    "charging_frac",
    "n_samples",
]


def window_features(a: dict, end: int, win: int = C.WINDOW_SAMPLES) -> dict:
    """Features for the window of arrays `a` ending at index `end` (inclusive)."""
    lo = max(0, end + 1 - win)
    s = slice(lo, end + 1)
    t, temp, volt, curr, pwr = (a[k][s] for k in ("t", "temp", "volt", "curr", "pwr_w"))
    chg = a["charging"][s]
    n = len(t)
    s5 = slice(max(0, n - C.SLOPE_SAMPLES), n)
    s10 = slice(max(0, n - C.SHORT_SAMPLES), n)

    temp_valid = temp[np.isfinite(temp)]
    temp_last = float(temp_valid[-1]) if temp_valid.size else _NEUTRAL["temp"]
    slope5 = _slope(t[s5], temp[s5])
    slope30 = _slope(t, temp)
    headroom = C.TEMP_CUTOFF_C - temp_last
    eta = 600.0 if slope5 <= 0.002 else min(600.0, max(headroom, 0.0) / slope5)

    c10 = curr[s10]
    cm = np.isfinite(curr)
    cv = curr[cm]
    d10 = np.abs(np.diff(c10[np.isfinite(c10)])) if np.isfinite(c10).sum() > 1 else np.array([])
    dall = np.abs(np.diff(cv)) if cv.size > 1 else np.array([])
    peak = float(cv.max()) if cv.size else 0.0
    dev_max = float(np.max(np.abs(cv - np.median(cv)))) if cv.size else 0.0

    miss_t = ~np.isfinite(temp)
    miss_i = ~np.isfinite(curr)
    miss_v = ~np.isfinite(volt)
    ina_miss = miss_i | miss_v
    any_miss = miss_t | ina_miss

    # frozen sensor: identical consecutive volt+curr while charging
    dv, di = np.diff(volt[s10]), np.diff(curr[s10])
    ok = np.isfinite(dv) & np.isfinite(di) & (chg[s10][1:] > 0.5)
    frozen = float(np.mean((dv == 0) & (di == 0) & ok)) if len(dv) else 0.0

    return {
        "temp_last": temp_last,
        "temp_mean": _nan_stat(np.mean, temp, _NEUTRAL["temp"]),
        "temp_slope5": slope5,
        "temp_slope30": slope30,
        "temp_accel": slope5 - slope30,
        "temp_rise30": (temp_valid[-1] - temp_valid[0]) if temp_valid.size > 1 else 0.0,
        "temp_std5": _nan_stat(np.std, temp[s5], 0.0),
        "temp_headroom": headroom,
        "temp_eta_s": eta,
        "curr_mean": _nan_stat(np.mean, curr, 0.0),
        "curr_mean5": _nan_stat(np.mean, curr[s5], 0.0),
        "curr_var10": _nan_stat(np.var, c10, 0.0),
        "curr_var30": _nan_stat(np.var, curr, 0.0),
        "curr_peak": peak,
        "curr_peak10": _nan_stat(np.max, c10, 0.0),
        "curr_headroom": C.CURRENT_CUTOFF_MA - peak,
        "curr_absdiff_mean10": float(d10.mean()) if d10.size else 0.0,
        "curr_absdiff_max": float(dall.max()) if dall.size else 0.0,
        "curr_dev_max": dev_max,
        "curr_slope30": _slope(t, curr),
        "volt_mean": _nan_stat(np.mean, volt, _NEUTRAL["volt"]),
        "volt_std": _nan_stat(np.std, volt, 0.0),
        "pwr_mean_w": _nan_stat(np.mean, pwr, 0.0),
        "pwr_mean_w5": _nan_stat(np.mean, pwr[s5], 0.0),
        "miss_temp": float(miss_t.mean()),
        "miss_curr": float(miss_i.mean()),
        "miss_volt": float(miss_v.mean()),
        "miss_any10": float(any_miss[s10].mean()),
        "tail_invalid_any": float(_tail_invalid_run(any_miss)),
        "tail_invalid_temp": float(_tail_invalid_run(miss_t)),
        "tail_invalid_ina": float(_tail_invalid_run(ina_miss)),
        "frozen_frac": frozen,
        "charging_frac": float(chg.mean()),
        "n_samples": float(n),
    }


def feature_vector(feats: dict) -> np.ndarray:
    return np.array([[feats[k] for k in ANOMALY_FEATURES]], dtype=float)


def build_anomaly_table(df: pd.DataFrame, stride: int = C.WINDOW_STRIDE) -> pd.DataFrame:
    """Sliding-window feature table. Windows never cross session boundaries.

    Row label = label of the sample at the window END (is the system in the
    fault state *now*?).  Extra columns for evaluation: session_id, window_end_t,
    scenario, and the contract-relevant raw maxima for lead-time analysis.
    """
    rows = []
    for sid, g in df.groupby("session_id", sort=True):
        g = g.reset_index(drop=True)
        a = sanitize_frame(g)
        lab = g["label"].to_numpy()
        for end in range(C.MIN_SAMPLES - 1, len(g), stride):
            f = window_features(a, end)
            f["session_id"] = sid
            f["end_idx"] = end
            f["t_s"] = float(g["t_s"].iat[end])
            f["scenario"] = g["scenario"].iat[0]
            f["label"] = int(lab[end])
            rows.append(f)
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- estimator features
ESTIMATOR_FEATURES = [
    "naive_time_min",
    "soc",
    "target_soc",
    "capacity_wh",
    "remaining_stored_wh",
    "pwr_w5",
    "pwr_w30",
    "curr_mean5",
    "curr_slope30",
    "curr_ratio",
    "volt_mean",
    "temp_last",
]


def estimator_features(
    a: dict, end: int, soc: float, target_soc: float, capacity_wh: float
) -> dict | None:
    """Features for remaining time/energy.  None if no usable power reading."""
    f = window_features(a, end)
    p5, p30 = f["pwr_mean_w5"], f["pwr_mean_w"]
    if not (np.isfinite(p5) and p5 > 0.0 and f["miss_curr"] < 1.0):
        return None
    remaining_stored = max(target_soc - soc, 0.0) * capacity_wh
    p_eff = max(p5, 0.05) * C.NOMINAL_EFFICIENCY
    naive = min(remaining_stored / p_eff * 60.0, 1000.0)
    return {
        "naive_time_min": naive,
        "soc": soc,
        "target_soc": target_soc,
        "capacity_wh": capacity_wh,
        "remaining_stored_wh": remaining_stored,
        "pwr_w5": p5,
        "pwr_w30": p30,
        "curr_mean5": f["curr_mean5"],
        "curr_slope30": f["curr_slope30"],
        "curr_ratio": f["curr_mean5"] / max(f["curr_peak"], 1.0),
        "volt_mean": f["volt_mean"],
        "temp_last": f["temp_last"],
    }


def build_estimator_table(
    df: pd.DataFrame, stride: int = C.WINDOW_STRIDE, soc_noise: float = 0.03, seed: int = 0
) -> pd.DataFrame:
    """Training rows from *normal* sessions only, charging rows only.

    `soc` input = true SoC + N(0, soc_noise) to mimic an imperfect SoC estimate.
    Targets: time_ratio = true_time / naive_time, energy_ratio = true_energy / naive_energy.
    """
    rng = np.random.default_rng(seed)
    rows = []
    for sid, g in df[df["scenario"] == "normal"].groupby("session_id", sort=True):
        g = g.reset_index(drop=True)
        a = sanitize_frame(g)
        chg = g["charging"].to_numpy(bool)
        for end in range(C.MIN_SAMPLES - 1, len(g), stride):
            if not chg[end] or g["y_remaining_min"].iat[end] < 1.0:
                continue
            soc = float(np.clip(g["y_soc"].iat[end] + rng.normal(0, soc_noise), 0.0, 1.0))
            tgt, cap = float(g["target_soc"].iat[end]), float(g["battery_capacity_wh"].iat[end])
            f = estimator_features(a, end, soc, tgt, cap)
            if f is None or f["remaining_stored_wh"] <= 1e-4:
                continue
            # Ratio targets are taken against the baseline built from the TRUE SoC, so the
            # model learns physics (efficiency, CV taper) rather than the injected SoC noise.
            true_soc = float(g["y_soc"].iat[end])
            rem_true = max(tgt - true_soc, 1e-4) * cap
            naive_time_true = rem_true / (max(f["pwr_w5"], 0.05) * C.NOMINAL_EFFICIENCY) * 60.0
            naive_energy_true = rem_true / C.NOMINAL_EFFICIENCY
            f.update(
                session_id=sid,
                end_idx=end,
                scenario="normal",
                y_time_min=float(g["y_remaining_min"].iat[end]),
                y_energy_wh=float(g["y_remaining_energy_wh"].iat[end]),
                y_time_ratio=float(g["y_remaining_min"].iat[end]) / max(naive_time_true, 1e-3),
                y_energy_ratio=float(g["y_remaining_energy_wh"].iat[end]) / naive_energy_true,
                true_soc=true_soc,
            )
            rows.append(f)
    return pd.DataFrame(rows)
