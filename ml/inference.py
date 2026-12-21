"""Inference interface for the Smart EV Charger ML pipeline.

    from inference import predict
    result = predict(window)        # window: list of /api/status dicts, oldest -> newest

ADVISORY ONLY.  This module never opens the contactor, never changes any setpoint and
never overrides TEMP_CUTOFF_C / CURRENT_CUTOFF_MA.  Hardware safety is independent.

Output (JSON-serialisable, backend integration contract):
    {
      "anomaly_score": 0.08,                # 0..1, higher = more abnormal
      "thermal_warning": false,             # early thermal rise (before 38 degC)
      "current_warning": false,             # ripple/spike activity (before/around 800 mA)
      "sensor_dropout": false,              # invalid/frozen readings
      "estimated_time_to_full_min": 45,     # int minutes, null if not charging / unknown
      "estimated_cost": 12.50                # tariff currency (default INR), null if unknown
    }
Optional keyword `details=True` adds a "details" object (extra values, SoC source,
expected energy, confidence notes) without changing the six contract keys.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Optional

import joblib
import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from src import config as C  # noqa: E402
from src import features as F  # noqa: E402

_CACHE: dict = {}


def load_models(models_dir: Optional[Path] = None, force: bool = False) -> tuple[dict, dict]:
    """Load (and cache) the two exported bundles."""
    key = str(models_dir or C.MODELS_DIR)
    if force or key not in _CACHE:
        d = Path(models_dir) if models_dir else C.MODELS_DIR
        try:
            _CACHE[key] = (
                joblib.load(d / "anomaly_detector.pkl"),
                joblib.load(d / "charging_estimator.pkl"),
            )
        except FileNotFoundError as e:
            raise FileNotFoundError(f"{e}. Train first:  python src/train.py") from e
    return _CACHE[key]


# --------------------------------------------------------------------------- helpers
def _resolve_soc(window, a, soc, cap, assumptions) -> tuple[float, str]:
    def norm(x):
        x = float(x)
        return x / 100.0 if x > 1.0 else x

    if soc is not None and math.isfinite(float(soc)):
        return min(max(norm(soc), 0.0), 1.0), "provided"
    last = window[-1] if window else {}
    v = F._num(last.get("soc")) if isinstance(last, dict) else math.nan
    if math.isfinite(v):
        return min(max(norm(v), 0.0), 1.0), "provided_in_window"
    e = a["energy_kwh"][np.isfinite(a["energy_kwh"])]
    if e.size:
        wh = float(e[-1]) * 1000.0
        if 0.0 <= wh <= 1.2 * cap:  # plausible for this pack, else counter is not usable
            s = assumptions["default_start_soc"] + assumptions["nominal_efficiency"] * wh / cap
            return min(max(s, 0.0), 1.0), "energy_counter"
    return float(assumptions["default_start_soc"]), "assumed_default"


def _empty_result(details: bool) -> dict:
    out = {
        "anomaly_score": 1.0,
        "thermal_warning": False,
        "current_warning": False,
        "sensor_dropout": True,
        "estimated_time_to_full_min": None,
        "estimated_cost": None,
    }
    if details:
        out["details"] = {"notes": ["empty window"], "low_confidence": True}
    return out


# --------------------------------------------------------------------------- public API
def predict(
    window: list[dict],
    *,
    soc: Optional[float] = None,
    battery_capacity_wh: Optional[float] = None,
    target_soc: Optional[float] = None,
    tariff_per_kwh: Optional[float] = None,
    details: bool = False,
) -> dict:
    """Predict early warnings and charging estimates from recent telemetry.

    window: chronological list of /api/status dicts (same field names as the firmware,
            ~1 Hz; the last ~30 samples are used).  Optional per-row `timestamp` (s)
            and `soc` (0-1 or 0-100) keys are accepted but never required.
    """
    if not window:
        return _empty_result(details)
    anom, est = load_models()
    a = F.sanitize_window(window[-C.WINDOW_SAMPLES :])
    n = len(a["t"])
    f = F.window_features(a, n - 1)
    X = F.feature_vector(f)

    # ---- anomaly detector -------------------------------------------------
    classes = anom["classes"]
    proba = anom["random_forest"].predict_proba(X)[0]
    p = {c: float(proba[i]) for i, c in enumerate(classes)}
    lo, p99 = anom["iso_calibration"]["median_normal"], anom["iso_calibration"]["p99_normal"]
    iso_n = float(
        np.clip(
            0.5 * (-anom["isolation_forest"].score_samples(X)[0] - lo) / max(p99 - lo, 1e-9), 0, 1
        )
    )
    score = float(
        np.clip(w["isolation"] * iso_n + w["random_forest"] * (1.0 - p.get(0, 0.0)), 0.0, 1.0)
    )
    thr = anom["thresholds"]
    rule = anom["dropout_rule"]
    dropout_by_rule = bool(
        f["tail_invalid_any"] >= rule["tail_invalid_any"] or f["frozen_frac"] >= rule["frozen_frac"]
    )
    thermal = p.get(1, 0.0) >= thr["thermal_warning"]
    current = p.get(2, 0.0) >= thr["current_warning"]
    dropout = p.get(3, 0.0) >= thr["sensor_dropout"] or dropout_by_rule

    # ---- charging estimator -----------------------------------------------
    asm = dict(est["assumptions"])
    cap = float(battery_capacity_wh if battery_capacity_wh else asm["battery_capacity_wh"])
    tgt = float(target_soc if target_soc is not None else asm["target_soc"])
    tariff = float(tariff_per_kwh if tariff_per_kwh is not None else asm["tariff_per_kwh"])
    tgt = tgt / 100.0 if tgt > 1.0 else tgt
    soc_v, soc_src = _resolve_soc(window, a, soc, cap, asm)
    t_min = cost = e_kwh = None
    notes = []
    last = window[-1] if isinstance(window[-1], dict) else {}
    charging_now = bool(a["charging"][-1]) and not (
        a["overTemp"][-1] or a["overCurrent"][-1] or a["eStop"][-1]
    )
    if not charging_now:
        notes.append("not charging: no estimate")
    else:
        ef = F.estimator_features(a, n - 1, soc_v, tgt, cap)
        if ef is None:
            notes.append("no valid power reading: no estimate")
        elif soc_v >= tgt:
            t_min, cost, e_kwh = 0, 0.0, 0.0
        else:
            ratio = np.exp(
                est["model"].predict(
                    np.array([[ef[k] for k in est["feature_names"]]], dtype=float)
                )[0]
            )
            t_min = int(round(min(max(ratio[0] * ef["naive_time_min"], 0.0), 24 * 60)))
            e_wh = float(ratio[1] * ef["remaining_stored_wh"] / asm["nominal_efficiency"])
            e_kwh = e_wh / 1000.0
            cost = round(e_kwh * tariff, 4)
    if soc_src == "assumed_default":
        notes.append("SoC unknown: assumed start SoC; supply `soc` for accurate estimates")
    if n < C.MIN_SAMPLES:
        notes.append(f"short window ({n} < {C.MIN_SAMPLES} samples): low confidence")

    out = {
        "anomaly_score": round(score, 4),
        "thermal_warning": bool(thermal),
        "current_warning": bool(current),
        "sensor_dropout": bool(dropout),
        "estimated_time_to_full_min": t_min,
        "estimated_cost": cost,
    }
    if details:
        out["details"] = {
            "probabilities": {C.LABELS[c]: round(v, 4) for c, v in p.items()},
            "isolation_score": round(iso_n, 4),
            "temp_slope_5s_c_per_s": round(f["temp_slope5"], 4),
            "temp_last_c": round(f["temp_last"], 2),
            "curr_peak_ma": round(f["curr_peak"], 1),
            "curr_var_10s": round(f["curr_var10"], 2),
            "expected_energy_kwh": None if e_kwh is None else round(e_kwh, 6),
            "soc_used": round(soc_v, 3),
            "soc_source": soc_src,
            "assumptions": {
                "battery_capacity_wh": cap,
                "target_soc": tgt,
                "tariff_per_kwh": tariff,
                "currency": asm["currency"],
            },
            "hardware_cutoff_flags_in_last_sample": {
                "overTemp": bool(a["overTemp"][-1]),
                "overCurrent": bool(a["overCurrent"][-1]),
                "eStop": bool(a["eStop"][-1]),
            },
            "low_confidence": n < C.MIN_SAMPLES,
            "notes": notes,
            "advisory_only": True,
        }
    return out


if __name__ == "__main__":
    import json

    demo = [
        {
            "door": True,
            "plug": True,
            "volt": 5.02,
            "curr": 340.5,
            "pwr": 1709.3,
            "energy": 0.0003,
            "temp": 26.5,
            "overTemp": False,
            "overCurrent": False,
            "eStop": False,
            "charging": True,
        }
        for _ in range(30)
    ]
    print(json.dumps(predict(demo, details=True), indent=2))
