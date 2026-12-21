"""Train, evaluate and export the two models.

    python src/train.py [--sessions 240] [--seed 42] [--regenerate]

Outputs (ml/models/):
    anomaly_detector.pkl     IsolationForest (unsupervised, normal-only) + RandomForest (4-class)
    charging_estimator.pkl   RandomForest regressor correcting a physics baseline
    metrics.json / metrics.md
    *.onnx                   optional, only if skl2onnx is installed

Time-series-aware split: whole sessions are ordered by start time; the first 70 % are
train, next 15 % validation (threshold calibration), last 15 % test.  No window ever
spans two sessions and no session appears in two splits, so there is no temporal or
session leakage.
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import IsolationForest, RandomForestClassifier, RandomForestRegressor
from sklearn.metrics import mean_absolute_error, roc_auc_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import config as C  # noqa: E402
from src import features as F  # noqa: E402
from src.generate_data import generate_dataset  # noqa: E402

SEED = 42
FAULT_CLASSES = {"thermal_warning": 1, "current_warning": 2, "sensor_dropout": 3}
DROPOUT_RULE_RUN = 3  # >=3 consecutive invalid samples at window tail
DROPOUT_RULE_FROZEN = 0.8


def dropout_rule(tail_invalid_any, frozen_frac):
    return (np.asarray(tail_invalid_any) >= DROPOUT_RULE_RUN) | (
        np.asarray(frozen_frac) >= DROPOUT_RULE_FROZEN
    )


# --------------------------------------------------------------------------- split
def split_sessions(df, train=0.70, val=0.15):
    starts = df.groupby("session_id")["timestamp"].min().sort_values()
    ids = starts.index.to_numpy()
    n = len(ids)
    a, b = int(n * train), int(n * (train + val))
    return {"train": ids[:a], "val": ids[a:b], "test": ids[b:]}


# --------------------------------------------------------------------------- metrics
def binary_metrics(y, p):
    y, p = np.asarray(y, bool), np.asarray(p, bool)
    tp, fp = int((y & p).sum()), int((~y & p).sum())
    fn, tn = int((y & ~p).sum()), int((~y & ~p).sum())
    prec = tp / (tp + fp) if tp + fp else float("nan")
    rec = tp / (tp + fn) if tp + fn else float("nan")
    return dict(
        tp=tp,
        fp=fp,
        fn=fn,
        tn=tn,
        precision=prec,
        recall=rec,
        false_negative_rate=fn / (tp + fn) if tp + fn else float("nan"),
        false_positive_rate=fp / (fp + tn) if fp + tn else float("nan"),
    )


def pick_threshold(y, p, extra=None):
    """Maximise F2 (recall-weighted: a missed early warning is worse than a false one)."""
    best, best_f = 0.5, -1.0
    for thr in np.linspace(0.05, 0.95, 91):
        pred = p >= thr
        if extra is not None:
            pred = pred | extra
        m = binary_metrics(y, pred)
        pr, rc = m["precision"], m["recall"]
        if not (np.isfinite(pr) and np.isfinite(rc)) or pr + rc == 0:
            continue
        f2 = 5 * pr * rc / (4 * pr + rc)
        if f2 >= best_f:
            best, best_f = float(thr), f2
    return best


def event_metrics(df_sessions, tab, preds):
    """Session-level: did we warn *before* the hardware cutoff, and by how much?"""
    out = {"thermal": {}, "current": {}, "false_alarms": {}}
    tab = tab.assign(**{k: v for k, v in preds.items()})
    cut = {}
    for sid, g in df_sessions.groupby("session_id"):
        trip = g[(g["overTemp"] | g["overCurrent"])]
        cut[sid] = float(trip["t_s"].iat[0]) if len(trip) else None
    first = {}
    for sid, g in df_sessions.groupby("session_id"):
        lab = g[g["label"] > 0]
        first[sid] = float(lab["t_s"].iat[0]) if len(lab) else None

    for name, scen, key in (
        ("thermal", "thermal_drift", "thermal_warning"),
        ("current", "current_anomaly", "current_warning"),
    ):
        det, leads, miss, late, n = 0, [], 0, 0, 0
        for sid, g in tab[tab["scenario"] == scen].groupby("session_id"):
            n += 1
            warned = g[g[key]]
            c = cut.get(sid)
            if len(warned) == 0:
                miss += 1
                continue
            t_w = float(warned["t_s"].iat[0])
            if c is not None and t_w > c:
                late += 1
                continue
            det += 1
            if c is not None:
                leads.append(c - t_w)
        out[name] = dict(
            sessions=n,
            warned_before_cutoff_or_end=det,
            never_warned=miss,
            warned_only_after_cutoff=late,
            sessions_that_hit_cutoff=int(
                sum(
                    1
                    for s in tab[tab.scenario == scen].session_id.unique()
                    if cut.get(s) is not None
                )
            ),
            median_lead_time_s=float(np.median(leads)) if leads else None,
            min_lead_time_s=float(np.min(leads)) if leads else None,
        )
    norm = tab[tab["scenario"] == "normal"]
    hours = len(norm) * C.WINDOW_STRIDE * C.SAMPLE_PERIOD_S / 3600.0
    for key in ("thermal_warning", "current_warning", "sensor_dropout"):
        # alarm *episodes* (rising edges) per hour on normal sessions
        edges = 0
        for _, g in norm.groupby("session_id"):
            x = g[key].to_numpy(bool)
            edges += int(((x[1:] & ~x[:-1]).sum()) + x[:1].sum())
        out["false_alarms"][key] = dict(
            episodes=edges,
            per_hour=edges / hours if hours else None,
            sessions_with_alarm=int(norm[norm[key]].session_id.nunique()),
            normal_sessions=int(norm.session_id.nunique()),
        )
    return out


# --------------------------------------------------------------------------- anomaly detector
def train_anomaly(df, split, seed=SEED):
    print("[anomaly] building window features ...")
    tab = F.build_anomaly_table(df)
    tab.to_csv(C.DATA_PROCESSED / "anomaly_features.csv", index=False)
    parts = {k: tab[tab.session_id.isin(v)].reset_index(drop=True) for k, v in split.items()}
    Xtr, ytr = parts["train"][F.ANOMALY_FEATURES].to_numpy(), parts["train"]["label"].to_numpy()
    print(
        f"[anomaly] windows train/val/test = {[len(parts[k]) for k in ('train', 'val', 'test')]}; "
        f"train class counts = {dict(zip(*np.unique(ytr, return_counts=True)))}"
    )

    iso = IsolationForest(
        n_estimators=150, max_samples=256, contamination="auto", random_state=seed, n_jobs=1
    )
    iso.fit(Xtr[ytr == 0])
    s_norm = -iso.score_samples(Xtr[ytr == 0])
    lo, p99 = float(np.median(s_norm)), float(np.percentile(s_norm, 99))

    rf = RandomForestClassifier(
        n_estimators=120,
        max_depth=12,
        min_samples_leaf=3,
        class_weight="balanced_subsample",
        n_jobs=2,
        random_state=seed,
    )
    rf.fit(Xtr, ytr)
    classes = list(rf.classes_)

    def scores(X):
        s = -iso.score_samples(X)
        iso_n = np.clip(0.5 * (s - lo) / max(p99 - lo, 1e-9), 0.0, 1.0)
        proba = rf.predict_proba(X)
        p_fault = 1.0 - proba[:, classes.index(0)]
        return iso_n, proba, np.clip(0.4 * iso_n + 0.6 * p_fault, 0.0, 1.0)

    # thresholds on VALIDATION only
    Xv, yv = parts["val"][F.ANOMALY_FEATURES].to_numpy(), parts["val"]["label"].to_numpy()
    _, pv, _ = scores(Xv)
    rule_v = dropout_rule(parts["val"]["tail_invalid_any"], parts["val"]["frozen_frac"])
    thr = {}
    for name, cls in FAULT_CLASSES.items():
        thr[name] = pick_threshold(
            yv == cls, pv[:, classes.index(cls)], extra=rule_v if name == "sensor_dropout" else None
        )
    print("[anomaly] thresholds (validation, F2):", thr)

    # ---------------- TEST
    Xt, yt = parts["test"][F.ANOMALY_FEATURES].to_numpy(), parts["test"]["label"].to_numpy()
    iso_t, pt, score_t = scores(Xt)
    rule_t = dropout_rule(parts["test"]["tail_invalid_any"], parts["test"]["frozen_frac"])
    preds = {}
    for name, cls in FAULT_CLASSES.items():
        p = pt[:, classes.index(cls)] >= thr[name]
        if name == "sensor_dropout":
            p = p | rule_t
        preds[name] = p
    metrics = {"window_level": {}}
    for name, cls in FAULT_CLASSES.items():
        metrics["window_level"][name] = binary_metrics(yt == cls, preds[name])
    any_warn = preds["thermal_warning"] | preds["current_warning"] | preds["sensor_dropout"]
    metrics["window_level"]["any_fault"] = binary_metrics(yt > 0, any_warn)
    metrics["anomaly_score"] = {
        "auc_fault_vs_normal": float(roc_auc_score(yt > 0, score_t)),
        "auc_isolation_forest_only": float(roc_auc_score(yt > 0, iso_t)),
        "mean_score_normal": float(score_t[yt == 0].mean()),
        "mean_score_fault": float(score_t[yt > 0].mean()),
    }
    sub = parts["test"].assign(
        thermal_warning=preds["thermal_warning"],
        current_warning=preds["current_warning"],
        sensor_dropout=preds["sensor_dropout"],
    )
    sess_test = df[df.session_id.isin(split["test"])]
    metrics["event_level"] = event_metrics(sess_test, sub, {})
    metrics["n_windows"] = {k: int(len(v)) for k, v in parts.items()}
    metrics["feature_importance_top10"] = dict(
        sorted(zip(F.ANOMALY_FEATURES, map(float, rf.feature_importances_)), key=lambda kv: -kv[1])[
            :10
        ]
    )

    bundle = {
        "isolation_forest": iso,
        "random_forest": rf,
        "classes": classes,
        "feature_names": F.ANOMALY_FEATURES,
        "thresholds": thr,
        "iso_calibration": {"median_normal": lo, "p99_normal": p99},
        "score_weights": {"isolation": 0.4, "random_forest": 0.6},
        "dropout_rule": {"tail_invalid_any": DROPOUT_RULE_RUN, "frozen_frac": DROPOUT_RULE_FROZEN},
        "window": {
            "samples": C.WINDOW_SAMPLES,
            "slope_samples": C.SLOPE_SAMPLES,
            "period_s": C.SAMPLE_PERIOD_S,
        },
        "hardware": {"temp_cutoff_c": C.TEMP_CUTOFF_C, "current_cutoff_ma": C.CURRENT_CUTOFF_MA},
        "sklearn_version": sklearn.__version__,
        "seed": seed,
        "note": "Advisory only. Never used to open the contactor or override hardware cutoffs.",
    }
    joblib.dump(bundle, C.ANOMALY_MODEL_PATH, compress=3)
    return bundle, metrics


# --------------------------------------------------------------------------- estimator
def _soc_unknown_eval(model, df_test):
    """Realistic mode: no SoC given -> assume DEFAULT_START_SOC and integrate the energy counter."""
    errs, naive_errs = [], []
    for sid, g in df_test[df_test.scenario == "normal"].groupby("session_id"):
        g = g.reset_index(drop=True)
        a = F.sanitize_frame(g)
        for end in range(C.MIN_SAMPLES - 1, len(g), 15):
            if not g["charging"].iat[end] or g["y_remaining_min"].iat[end] < 1.0:
                continue
            cap, tgt = float(g["battery_capacity_wh"].iat[end]), float(g["target_soc"].iat[end])
            soc = float(
                np.clip(
                    C.DEFAULT_START_SOC + C.NOMINAL_EFFICIENCY * g["energy"].iat[end] * 1000 / cap,
                    0,
                    1,
                )
            )
            if soc >= tgt:
                continue
            f = F.estimator_features(a, end, soc, tgt, cap)
            if f is None:
                continue
            ratio = np.exp(model.predict(np.array([[f[k] for k in F.ESTIMATOR_FEATURES]]))[0, 0])
            errs.append(abs(ratio * f["naive_time_min"] - g["y_remaining_min"].iat[end]))
            naive_errs.append(abs(f["naive_time_min"] - g["y_remaining_min"].iat[end]))
    return dict(
        windows=len(errs),
        mae_time_min_ml=float(np.mean(errs)),
        mae_time_min_naive=float(np.mean(naive_errs)),
    )


def train_estimator(df, split, seed=SEED):
    print("[estimator] building features ...")
    tab = F.build_estimator_table(df, seed=seed)
    tab.to_csv(C.DATA_PROCESSED / "estimator_features.csv", index=False)
    tr = tab[tab.session_id.isin(split["train"])]
    te = tab[tab.session_id.isin(split["test"])]
    print(f"[estimator] windows train/test = {len(tr)}/{len(te)}")

    def targets(t):
        return np.log(np.clip(t[["y_time_ratio", "y_energy_ratio"]].to_numpy(), 0.05, 20.0))

    model = RandomForestRegressor(
        n_estimators=100, max_depth=14, min_samples_leaf=5, n_jobs=2, random_state=seed
    )
    model.fit(tr[F.ESTIMATOR_FEATURES].to_numpy(), targets(tr))

    pred = np.exp(model.predict(te[F.ESTIMATOR_FEATURES].to_numpy()))
    t_hat = pred[:, 0] * te["naive_time_min"].to_numpy()
    naive_energy = te["remaining_stored_wh"].to_numpy() / C.NOMINAL_EFFICIENCY
    e_hat = pred[:, 1] * naive_energy
    cost_hat = e_hat / 1000.0 * C.TARIFF_PER_KWH
    cost_true = te["y_energy_wh"].to_numpy() / 1000.0 * C.TARIFF_PER_KWH
    y_t, y_e = te["y_time_min"].to_numpy(), te["y_energy_wh"].to_numpy()

    def mape(y, p):
        return float(np.mean(np.abs(y - p) / np.maximum(y, 1e-6)))

    sess_test = df[df.session_id.isin(split["test"])]
    metrics = {
        "windows": {"train": int(len(tr)), "test": int(len(te))},
        "time_min": {
            "mae_ml": float(mean_absolute_error(y_t, t_hat)),
            "mae_naive_energy_over_power": float(mean_absolute_error(y_t, te["naive_time_min"])),
            "mape_ml": mape(y_t, t_hat),
            "mape_naive": mape(y_t, te["naive_time_min"].to_numpy()),
            "mean_true_min": float(y_t.mean()),
        },
        "energy_wh": {
            "mae_ml": float(mean_absolute_error(y_e, e_hat)),
            "mae_naive": float(mean_absolute_error(y_e, naive_energy)),
            "mape_ml": mape(y_e, e_hat),
            "mape_naive": mape(y_e, naive_energy),
        },
        "cost": {
            "currency": C.CURRENCY,
            "tariff_per_kwh": C.TARIFF_PER_KWH,
            "mae_ml": float(mean_absolute_error(cost_true, cost_hat)),
            "mean_true_cost": float(cost_true.mean()),
        },
        "soc_unknown_mode": _soc_unknown_eval(model, sess_test),
    }
    bundle = {
        "model": model,
        "feature_names": F.ESTIMATOR_FEATURES,
        "target": "log([time_ratio, energy_ratio]) w.r.t. physics baseline",
        "assumptions": {
            "battery_capacity_wh": C.BATTERY_CAPACITY_WH,
            "target_soc": C.TARGET_SOC,
            "default_start_soc": C.DEFAULT_START_SOC,
            "nominal_efficiency": C.NOMINAL_EFFICIENCY,
            "tariff_per_kwh": C.TARIFF_PER_KWH,
            "currency": C.CURRENCY,
        },
        "sklearn_version": sklearn.__version__,
        "seed": seed,
    }
    joblib.dump(bundle, C.ESTIMATOR_MODEL_PATH, compress=3)
    return bundle, metrics


# --------------------------------------------------------------------------- ONNX (optional)
def try_export_onnx(anom, est):
    try:
        from skl2onnx import to_onnx
    except Exception:
        print("[onnx] skl2onnx not installed -> skipped (optional)")
        return {}
    done = {}
    for name, model, n_feat in (
        ("anomaly_random_forest", anom["random_forest"], len(F.ANOMALY_FEATURES)),
        ("anomaly_isolation_forest", anom["isolation_forest"], len(F.ANOMALY_FEATURES)),
        ("charging_estimator", est["model"], len(F.ESTIMATOR_FEATURES)),
    ):
        try:
            x = np.zeros((1, n_feat), dtype=np.float32)
            onx = to_onnx(model, x, target_opset={"": 17, "ai.onnx.ml": 3})
            path = C.MODELS_DIR / f"{name}.onnx"
            path.write_bytes(onx.SerializeToString())
            done[name] = str(path.name)
        except Exception as e:  # noqa: BLE001
            print(f"[onnx] {name} failed: {type(e).__name__}: {str(e)[:120]}")
    return done


# --------------------------------------------------------------------------- report
def write_report(m):
    L = ["# Model evaluation (held-out test sessions)\n"]
    L.append(f"Split by session in time order. Windows: {m['anomaly']['n_windows']}\n")
    L.append("## Anomaly detector - window level\n")
    L.append(
        "| warning | precision | recall | FN rate | FP rate | TP | FP | FN | TN |\n|---|---|---|---|---|---|---|---|---|"
    )
    for k, v in m["anomaly"]["window_level"].items():
        L.append(
            f"| {k} | {v['precision']:.3f} | {v['recall']:.3f} | {v['false_negative_rate']:.3f} | "
            f"{v['false_positive_rate']:.4f} | {v['tp']} | {v['fp']} | {v['fn']} | {v['tn']} |"
        )
    a = m["anomaly"]["anomaly_score"]
    L.append(
        f"\nanomaly_score AUC (fault vs normal) = {a['auc_fault_vs_normal']:.3f} "
        f"(IsolationForest alone: {a['auc_isolation_forest_only']:.3f}); "
        f"mean score normal {a['mean_score_normal']:.3f} / fault {a['mean_score_fault']:.3f}\n"
    )
    L.append("## Anomaly detector - event level (early warning before hardware cutoff)\n")
    L.append("```json\n" + json.dumps(m["anomaly"]["event_level"], indent=2) + "\n```\n")
    L.append("## Estimator\n```json\n" + json.dumps(m["estimator"], indent=2) + "\n```\n")
    (C.MODELS_DIR / "metrics.md").write_text("\n".join(L))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sessions", type=int, default=240)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--regenerate", action="store_true")
    a = ap.parse_args()
    warnings.filterwarnings("ignore", category=UserWarning)
    for d in (C.DATA_GENERATED, C.DATA_PROCESSED, C.MODELS_DIR):
        d.mkdir(parents=True, exist_ok=True)
    csv = C.DATA_GENERATED / "charging_sessions.csv"
    if a.regenerate or not csv.exists():
        generate_dataset(a.sessions, a.seed).to_csv(csv, index=False)
    df = pd.read_csv(csv)
    for c in ("door", "plug", "overTemp", "overCurrent", "eStop", "charging"):
        df[c] = df[c].astype(bool)
    split = split_sessions(df)
    print({k: len(v) for k, v in split.items()}, "sessions per split")

    anom, m_anom = train_anomaly(df, split, a.seed)
    est, m_est = train_estimator(df, split, a.seed)
    onnx = try_export_onnx(anom, est)
    metrics = {
        "anomaly": m_anom,
        "estimator": m_est,
        "onnx_exported": onnx,
        "split_sessions": {k: len(v) for k, v in split.items()},
    }
    (C.MODELS_DIR / "metrics.json").write_text(json.dumps(metrics, indent=2))
    write_report(metrics)
    print(
        json.dumps(
            {
                "window_level": m_anom["window_level"],
                "anomaly_score": m_anom["anomaly_score"],
                "event_level": m_anom["event_level"],
                "estimator": m_est,
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
