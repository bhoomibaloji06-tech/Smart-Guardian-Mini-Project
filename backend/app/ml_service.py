"""ML integration.

Uses the ML teammate's `ml/inference.py` (`predict(window) -> dict`) when it
exists at <project root>/ml. Until then a placeholder prediction is returned
and `ml_status` is "unavailable" so it is never mistaken for a healthy result.
"""
import sys
from collections import deque
from pathlib import Path

# backend/app/ml_service.py -> project root is parents[2]
PROJECT_ROOT = Path(__file__).resolve().parents[2]
ML_PATH = PROJECT_ROOT / "ml"

_predict = None
if (ML_PATH / "inference.py").exists():
    sys.path.insert(0, str(ML_PATH))
    try:
        from inference import predict as _predict  # type: ignore
    except Exception as error:  # pragma: no cover
        print("ML import error:", error)
        _predict = None

telemetry_window = deque(maxlen=10)

FALLBACK = {
    "anomaly_score": 0.0,
    "thermal_warning": False,
    "current_warning": False,
    "sensor_dropout": False,
    "estimated_time_to_full_min": None,
    "estimated_cost": None,
}


def predict_ml(data):
    telemetry_window.append(data)

    if _predict is None:
        return {**FALLBACK, "ml_status": "unavailable"}

    try:
        result = dict(_predict(list(telemetry_window)))
        result.setdefault(
            "ml_status",
            "available" if len(telemetry_window) == telemetry_window.maxlen
            else "warming_up",
        )
        return result
    except Exception as error:
        print("ML inference error:", error)
        return {**FALLBACK, "ml_status": "unavailable"}
