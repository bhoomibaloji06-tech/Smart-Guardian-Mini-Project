"""Build realistic telemetry windows (contract field names) from fresh synthetic sessions.

Used by examples/run_examples.py and tests/.  Seeds here are disjoint from the
training dataset seeds, so these are unseen sessions.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import config as C  # noqa: E402
from src.generate_data import generate_session  # noqa: E402

BASE_SEED = 5_000_000


def window_rows(df, end_idx: int, n: int = C.WINDOW_SAMPLES) -> list[dict]:
    """Last `n` rows up to end_idx as plain dicts with ONLY the locked contract fields."""
    g = df.iloc[max(0, end_idx - n + 1) : end_idx + 1]
    rows = g[list(C.CONTRACT_FIELDS)].to_dict("records")
    out = []
    for r in rows:
        out.append(
            {
                k: (
                    None
                    if isinstance(v, float) and np.isnan(v)
                    else (
                        bool(v)
                        if k in ("door", "plug", "overTemp", "overCurrent", "eStop", "charging")
                        else v
                    )
                )
                for k, v in r.items()
            }
        )
    return out


def session(scenario: str, i: int = 0):
    return generate_session(
        10_000 + i,
        C.SCENARIOS[scenario],
        BASE_SEED + 97 * i + C.SCENARIOS[scenario],
        1_800_000_000.0,
    )


def trip_index(df):
    t = df.index[(df["overTemp"] | df["overCurrent"])]
    return int(t[0]) if len(t) else None


def example_windows(i: int = 0) -> dict[str, list[dict]]:
    """One representative window per category."""
    normal = session("normal", i)
    out = {"normal": window_rows(normal, len(normal) // 2)}
    for k in range(i, i + 40):
        th = session("thermal_drift", k)
        t = trip_index(th)
        if t is not None and th["overTemp"].any():
            out["thermal_drift (120 s before 38 C cutoff)"] = window_rows(th, t - 120)
            break
    for k in range(i, i + 40):
        cu = session("current_anomaly", k)
        lab = np.where(cu["label"] == 2)[0]
        if len(lab) > 60:
            out["current_anomaly"] = window_rows(cu, int(lab[45]))
            break
    dr = session("sensor_dropout", i)
    lab = np.where(dr["label"] == 3)[0]
    out["sensor_dropout"] = window_rows(dr, int(lab[0]) + 6)
    return out
