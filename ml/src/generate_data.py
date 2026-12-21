"""Synthetic charging-telemetry generator (no ESP32 / INA219 needed).

Each *session* is one charging run sampled at 1 Hz using exactly the field names
of the locked telemetry contract (volt V, curr mA, pwr mW, energy kWh, temp degC,
booleans), plus bookkeeping/label columns:

    session_id, timestamp (epoch s), t_s, scenario, label,
    battery_capacity_wh, target_soc, y_soc, y_remaining_min, y_remaining_energy_wh

Scenarios (label ids in config.LABELS)
    0 normal           CC-CV charge, sensor noise, load steps, rare 1-sample glitches
    1 thermal_drift    temperature climbs abnormally fast toward 38 degC
                       (80 % reach the cutoff, 20 % are "near misses" that plateau at 36.5-37.7)
    2 current_anomaly  ripple and/or spikes on a high-current charge (peaks around 800 mA)
    3 sensor_dropout   1-3 intervals of 5-40 s: DS18B20 disconnect (-127), NaN, zeros, frozen values

Hardware behaviour is mimicked: when the *measured* temp >= 38 or curr >= 800 the
simulated firmware latches overTemp/overCurrent, opens the contactor (charging=false,
current ~0) and the session ends a few samples later.  The ML never does this.

Usage:  python src/generate_data.py --sessions 240 --seed 42
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import config as C  # noqa: E402

IDLE_PREROLL_S = 8  # plug-in but contactor not yet closed
POST_CUTOFF_ROWS = 3  # rows kept after a hardware cutoff


# --------------------------------------------------------------------------- physics
def _simulate_base(
    rng, cap_wh, soc0, target, i_cc, ambient, v_set, k_heat, tau, load_steps, max_steps=30000
):
    """Noise-free CC-CV charge until `target` SoC. Returns dict of arrays."""
    i_prev, soc, temp, e_del = 0.0, soc0, ambient, 0.0
    current, V, T, SOC, E = [], [], [], [], []
    hit = None
    for k in range(max_steps):
        icc = i_cc + sum(d for (ts, d) in load_steps if k >= ts)
        icc = min(max(icc, 120.0), 740.0)
        taper = 1.0 if soc < 0.8 else max(0.06, (1.0 - soc) / 0.2)
        i = i_prev + 0.4 * (icc * taper - i_prev)  # first-order slew
        v = v_set - 0.2 * i / 1000.0  # cable/shunt drop
        p_mw = v * i
        eta = float(
            np.clip(0.94 - 0.07 * (i / 800.0) ** 2 - 0.003 * max(temp - 30.0, 0.0), 0.75, 0.97)
        )
        e_del += p_mw / 1000.0 / 3600.0  # Wh delivered at charger output
        soc += eta * p_mw / 1000.0 / 3600.0 / cap_wh
        temp += (ambient + k_heat * (i / 800.0) ** 2 - temp) / tau
        current.append(i)
        V.append(v)
        T.append(temp)
        SOC.append(soc)
        E.append(e_del)
        i_prev = i
        if soc >= target:
            hit = k
            break
    if hit is None:
        return None
    return dict(
        i=np.array(current),
        v=np.array(V),
        temp=np.array(T),
        soc=np.array(SOC),
        e=np.array(E),
        hit=hit,
    )


def _quantize(x, step):
    return np.round(np.asarray(x) / step) * step


def _ar1(rng, n, sigma, phi=0.9):
    e = rng.normal(0, sigma * np.sqrt(1 - phi**2), n)
    out = np.zeros(n)
    for k in range(1, n):
        out[k] = phi * out[k - 1] + e[k]
    return out


# --------------------------------------------------------------------------- scenarios
def _overlay_thermal(rng, temp, n_ex, labels):
    t = np.arange(len(temp))
    t_on = int(rng.integers(IDLE_PREROLL_S + 90, max(IDLE_PREROLL_S + 91, int(n_ex * 0.55))))
    L = int(rng.integers(150, 451))
    L = max(90, min(L, n_ex - t_on - 5))
    near_miss = rng.random() < 0.2
    base_end = temp[min(t_on + L, len(temp) - 1)]
    final = rng.uniform(36.5, 37.7) if near_miss else 38.4
    A = max(final - base_end, 2.5)
    s = rng.uniform(1.5, 3.5)
    u = np.clip((t - t_on) / L, 0, 1)
    excess = A * (np.exp(s * u) - 1) / (np.exp(s) - 1)
    out = temp + excess
    detect = (excess >= 0.4) & (t <= t_on + L)
    labels[detect] = C.SCENARIOS["thermal_drift"]
    end = len(temp)
    if near_miss:
        end = min(end, t_on + L + 30)
    return out, end


def _overlay_current(rng, curr, n_ex, labels):
    n = len(curr)
    t = np.arange(n)
    t_a = int(rng.integers(IDLE_PREROLL_S + 50, max(IDLE_PREROLL_S + 51, n - 150)))
    dur = int(rng.integers(60, 181))
    kind = rng.choice(["ripple", "spikes", "both"])
    ramp = rng.uniform(10, 30)
    env = np.clip((t - t_a) / ramp, 0, 1) * ((t >= t_a) & (t <= t_a + dur))
    add = np.zeros(n)
    if kind in ("ripple", "both"):
        amp = rng.uniform(45, 120)
        f = rng.uniform(0.08, 0.42)
        add += amp * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28)) * env
    if kind in ("spikes", "both"):
        rate = rng.uniform(0.04, 0.14)
        spikes = rng.random(n) < rate * env
        mag = rng.uniform(110, 380, n) * np.where(rng.random(n) < 0.75, 1.0, -0.6)
        add += spikes * mag
    labels[(env >= 0.3)] = C.SCENARIOS["current_anomaly"]
    return curr + add


def _overlay_dropout(rng, arr, labels):
    """arr: dict with volt, curr, pwr, temp (float arrays). Modifies in place."""
    n = len(arr["temp"])
    n_events = int(rng.integers(1, 4))
    cursor = IDLE_PREROLL_S + 40
    for _ in range(n_events):
        if cursor > n - 60:
            break
        start = int(rng.integers(cursor, min(cursor + 250, n - 45)))
        dur = int(rng.integers(5, 41))
        end = min(start + dur, n)
        kind = rng.choice(
            ["temp_disconnect", "temp_nan", "ina_nan", "ina_zero", "frozen", "all_nan"]
        )
        sl = slice(start, end)
        if kind == "temp_disconnect":
            arr["temp"][sl] = -127.0
        elif kind == "temp_nan":
            arr["temp"][sl] = np.nan
        elif kind == "ina_nan":
            for k in ("volt", "curr", "pwr"):
                arr[k][sl] = np.nan
        elif kind == "ina_zero":
            for k in ("volt", "curr", "pwr"):
                arr[k][sl] = 0.0
        elif kind == "frozen":
            for k in ("volt", "curr", "pwr", "temp"):
                arr[k][sl] = arr[k][start - 1]
        else:
            for k in ("volt", "curr", "pwr", "temp"):
                arr[k][sl] = np.nan
        labels[sl] = C.SCENARIOS["sensor_dropout"]
        cursor = end + 30


# --------------------------------------------------------------------------- one session
def generate_session(session_id: int, scenario: int, seed: int, start_epoch: float):
    rng = np.random.default_rng(seed)
    for _attempt in range(20):
        cap = rng.uniform(1.5, 2.3)
        target = float(rng.choice([0.8, 0.9, 1.0]))
        soc0 = rng.uniform(0.05, max(0.06, min(0.88, target - 0.1)))
        if scenario == C.SCENARIOS["current_anomaly"]:
            i_cc = rng.uniform(450, 720)
        else:
            i_cc = rng.uniform(200, 700)
        ambient = rng.uniform(18, 33)
        v_set = rng.uniform(5.0, 5.15)
        k_heat = rng.uniform(1.5, 3.8)
        tau = rng.uniform(250, 600)
        n_ex_req = int(rng.integers(600, 1201))
        steps = []
        if scenario == C.SCENARIOS["normal"] or rng.random() < 0.3:
            for _ in range(int(rng.integers(0, 3))):
                steps.append(
                    (
                        int(rng.integers(60, max(61, n_ex_req - 60))),
                        float(rng.choice([-1, 1]) * rng.uniform(40, 120)),
                    )
                )
        base = _simulate_base(rng, cap, soc0, target, i_cc, ambient, v_set, k_heat, tau, steps)
        if base is not None and base["hit"] > 150:
            break
    else:
        raise RuntimeError("could not simulate session")

    n_sim = base["hit"] + 1
    n_ex = min(n_sim, n_ex_req)
    N = IDLE_PREROLL_S + n_ex
    pre = IDLE_PREROLL_S

    # ---- noise-free signals on the observed grid (idle pre-roll + excerpt)
    i_true = np.concatenate([np.zeros(pre), base["i"][:n_ex]])
    v_true = np.concatenate([np.full(pre, v_set), base["v"][:n_ex]])
    t_true = np.concatenate([np.full(pre, ambient), base["temp"][:n_ex]])
    charging = np.concatenate([np.zeros(pre, bool), np.ones(n_ex, bool)])
    labels = np.zeros(N, int)

    # ---- measurement noise
    sig_i = rng.uniform(1.5, 5.0)
    curr = i_true + _ar1(rng, N, sig_i * 0.7) + rng.normal(0, sig_i * 0.7, N)
    curr = np.where(charging, curr, rng.normal(0, 0.6, N))
    volt = _quantize(v_true + rng.normal(0, 0.012, N), 0.004)
    temp = _quantize(t_true + rng.normal(0, 0.05, N), 0.0625)

    end = N
    if scenario == C.SCENARIOS["thermal_drift"]:
        temp, end = _overlay_thermal(rng, temp, n_ex + pre, labels)
        temp = _quantize(temp, 0.0625)
    elif scenario == C.SCENARIOS["current_anomaly"]:
        curr = _overlay_current(rng, curr, n_ex + pre, labels)
    curr = np.where(charging, np.maximum(curr, 0.0), curr)
    curr = np.round(curr, 1)
    pwr = np.round(volt * curr, 1)  # mW

    arr = dict(volt=volt.copy(), curr=curr.copy(), pwr=pwr.copy(), temp=temp.copy())

    # rare single-sample glitches (labelled with the session's scenario, i.e. NOT dropout)
    g = np.where(rng.random(N) < 0.003)[0]
    for k in g:
        which = rng.choice(["temp", "ina", "temp127"])
        if which == "temp":
            arr["temp"][k] = np.nan
        elif which == "temp127":
            arr["temp"][k] = -127.0
        else:
            arr["curr"][k] = arr["pwr"][k] = arr["volt"][k] = np.nan
    if scenario == C.SCENARIOS["sensor_dropout"]:
        _overlay_dropout(rng, arr, labels)

    # ---- hardware cutoff emulation on the measured values
    over_temp = np.zeros(N, bool)
    over_curr = np.zeros(N, bool)
    e_stop = np.zeros(N, bool)
    meas_t = np.nan_to_num(arr["temp"], nan=0.0)
    meas_i = np.nan_to_num(arr["curr"], nan=0.0)
    trip = np.where(charging & ((meas_t >= C.TEMP_CUTOFF_C) | (meas_i >= C.CURRENT_CUTOFF_MA)))[0]
    if len(trip):
        k = int(trip[0])
        end = min(end, k + 1 + POST_CUTOFF_ROWS)
        over_temp[k:] = bool(meas_t[k] >= C.TEMP_CUTOFF_C) or False
        over_curr[k:] = bool(meas_i[k] >= C.CURRENT_CUTOFF_MA)
        # firmware keeps latching whichever tripped; also latch both flags if both true
        charging[k + 1 :] = False
        arr["curr"][k + 1 :] = np.round(rng.normal(0, 0.6, N - k - 1), 1)
        arr["pwr"][k + 1 :] = np.round(arr["volt"][k + 1 :] * arr["curr"][k + 1 :], 1)
    # energy counter (kWh): integrates measured power; NaN/zeros add nothing
    e_kwh = np.cumsum(np.nan_to_num(arr["pwr"]) * C.SAMPLE_PERIOD_S / 3.6e9)

    # ---- estimator labels (noise-free truth from the base simulation)
    k_idx = np.arange(N) - pre
    hit = base["hit"]
    y_rem_min = np.where(k_idx >= 0, (hit - k_idx) / 60.0, (hit + pre - np.arange(N)) / 60.0)
    e_after = np.concatenate([np.zeros(pre), base["e"][:n_ex]])
    y_rem_wh = base["e"][hit] - e_after
    y_soc = np.concatenate([np.full(pre, soc0), base["soc"][:n_ex]])

    sl = slice(0, end)
    df = (
        pd.DataFrame(
            {
                "session_id": session_id,
                "timestamp": start_epoch + np.arange(N),
                "t_s": np.arange(N, dtype=float),
                "door": True,
                "plug": True,
                "volt": np.round(arr["volt"], 3),
                "curr": arr["curr"],
                "pwr": arr["pwr"],
                "energy": np.round(e_kwh, 9),
                "temp": np.round(arr["temp"], 4),
                "overTemp": over_temp,
                "overCurrent": over_curr,
                "eStop": e_stop,
                "charging": charging,
                "scenario": C.LABELS[scenario],
                "label": labels,
                "battery_capacity_wh": cap,
                "target_soc": target,
                "y_soc": y_soc,
                "y_remaining_min": y_rem_min,
                "y_remaining_energy_wh": y_rem_wh,
            }
        )
        .iloc[sl]
        .reset_index(drop=True)
    )
    return df


# --------------------------------------------------------------------------- dataset
def generate_dataset(n_sessions: int = 240, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    order = []
    for _ in range(int(np.ceil(n_sessions / 4))):  # blocks of 4 => every split sees all scenarios
        order.extend(rng.permutation(4).tolist())
    order = order[:n_sessions]
    start = 1_767_225_600.0  # 2026-01-01 00:00:00 UTC
    frames = []
    for sid, sc in enumerate(order):
        frames.append(generate_session(sid, int(sc), seed * 100003 + sid, start + sid * 3600.0))
    return pd.concat(frames, ignore_index=True)


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--sessions", type=int, default=240)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=C.DATA_GENERATED / "charging_sessions.csv")
    a = ap.parse_args()
    df = generate_dataset(a.sessions, a.seed)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(a.out, index=False)
    print(f"wrote {a.out}  rows={len(df):,} sessions={df.session_id.nunique()}")
    print(
        df.groupby("scenario").agg(
            sessions=("session_id", "nunique"),
            rows=("label", "size"),
            fault_rows=("label", lambda s: int((s > 0).sum())),
        )
    )


if __name__ == "__main__":
    main()
