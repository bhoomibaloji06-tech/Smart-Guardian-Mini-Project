# Smart EV Charger - ML pipeline

Predictive early-warning and charging estimation for the ESP32 charger prototype.
Pure Python (NumPy, Pandas, scikit-learn). **Runs with no ESP32 / INA219 hardware**: all
training data is synthetic and shaped exactly like `GET /api/status`.

> **Safety:** ML is advisory only. It never opens the contactor, changes a setpoint or
> overrides `TEMP_CUTOFF_C = 38.0` / `CURRENT_CUTOFF_MA = 800.0`. Hardware cutoffs stay
> independent. The inference module has no actuator path (a test asserts this).

## Quick start

```bash
cd ml
pip install -r requirements.txt
python src/generate_data.py          # -> data/generated/charging_sessions.csv
python src/train.py                  # -> models/*.pkl, metrics.json, metrics.md
python examples/run_examples.py      # predictions on normal + fault telemetry
python -m pytest -q                  # 19 tests (about 70 s)
```

```python
from inference import predict
predict(window)   # window = last ~30 /api/status dicts (oldest -> newest), ~1 Hz
# {"anomaly_score": 0.08, "thermal_warning": False, "current_warning": False,
#  "sensor_dropout": False, "estimated_time_to_full_min": 45, "estimated_cost": 0.0112}
```

Optional keyword args (do not change the six output keys): `soc`, `battery_capacity_wh`,
`target_soc`, `tariff_per_kwh`, `details=True` (adds a `details` object).
`estimated_time_to_full_min` / `estimated_cost` are `null` when not charging or when no valid
power reading exists. A window may also carry optional `timestamp` (s) and `soc` keys per row.

## Layout

```
ml/
  inference.py            predict(window) -> dict
  requirements.txt
  src/config.py           thresholds, window sizes, battery/tariff assumptions
  src/generate_data.py    synthetic generator (4 scenarios)
  src/features.py         sanitising + feature engineering (shared by train & inference)
  src/train.py            split, train, evaluate, export
  src/sample_windows.py   helper that builds realistic windows for tests/examples
  data/generated/         charging_sessions.csv      data/processed/  feature tables
  models/                 anomaly_detector.pkl, charging_estimator.pkl, metrics.*, *.onnx
  examples/run_examples.py   tests/test_inference.py   notebooks/ (empty, for exploration)
```

## Telemetry contract (unchanged)

`door, plug` bool - `volt` V - `curr` mA - `pwr` **mW** (5.02 V x 340.5 mA = 1709 mW, so the
code converts to W) - `energy` kWh - `temp` degC - `overTemp, overCurrent, eStop, charging` bool.

## Deliverable 1 - synthetic data

240 sessions, about 176k rows at 1 Hz, 60 per scenario, chronologically ordered (1 session / hour).
Each session: 8 s idle, then a CC-CV charge (CC at 200-700 mA, taper above 80 % SoC), first-order
thermal model, random ambient 18-33 degC, supply 5.0-5.15 V, load steps, AR(1)+white current noise,
INA219/DS18B20 quantisation, and rare single-sample glitches.

| label | scenario        | what is injected                                                                                                                                          |
| ----- | --------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 0     | normal          | nothing (hard negatives: warm ambient, load steps, CV taper, 1-sample glitches)                                                                           |
| 1     | thermal_drift   | exponential excess rise toward 38 degC; 80 % reach the cutoff, 20 % are near-misses plateauing at 36.5-37.7. Labelled from when the excess is >= 0.4 degC |
| 2     | current_anomaly | ripple (45-120 mA, 0.08-0.42 Hz) and/or spikes (110-380 mA) with a 10-30 s ramp on 450-720 mA charges, so peaks reach about 800 mA                        |
| 3     | sensor_dropout  | 1-3 events of 5-40 s: DS18B20 -127 / NaN, INA219 NaN / zeros, frozen values, all-NaN                                                                      |

The generator emulates the firmware cutoffs on _measured_ values (latch flag, contactor opens,
session ends 3 rows later). Label = state at that sample. Truth columns for the estimator:
`y_soc, y_remaining_min, y_remaining_energy_wh`.

## Deliverable 2 - anomaly detector

_Features_ (34, `src/features.py`, 30 s look-back): rolling 5 s temperature slope `temp_slope5`,
30 s trend `temp_slope30`, acceleration, rise, headroom to 38 degC and a linear time-to-cutoff;
current mean (30 s, 5 s), variance (10 s, 30 s), peak, headroom to 800 mA, mean/max |delta|, max
deviation from median; volt/power stats; **missing indicators** (per-sensor missing fraction,
trailing invalid run, frozen-value fraction).

_Invalid readings_: `None`, NaN, strings, +-inf, DS18B20 `-127`, temp outside -40..125 degC, volt
outside 0.5..30 V, curr outside -100..5000 mA. A dead INA219 (volt/curr/pwr any invalid)
invalidates all three. Invalid values become NaN, then neutral fill values, and are exposed as
indicators, so models never crash on bad data.

_Models_ (`anomaly_detector.pkl`, a dict bundle):

- **IsolationForest**, trained on normal windows only (unsupervised novelty signal).
- **RandomForest** (120 trees, depth 12, balanced class weights), 4 classes.
- `anomaly_score = 0.4 x IsolationForest (calibrated 0..1) + 0.6 x P(any fault)`.
- Warning flags use per-class probability thresholds picked on the validation split (F2, so a miss
  costs more than a false alarm). `sensor_dropout` also fires on a deterministic rule (>= 3 trailing
  invalid samples, or >= 80 % frozen volt+curr).

_Leakage control_: whole sessions are split in time order 70 / 15 / 15 (168 / 36 / 36 sessions).
Windows never cross sessions; thresholds are tuned on validation only; metrics are on the test split.

### Test results (36 unseen sessions, 5,343 windows)

| warning   | precision | recall | FN rate | FP rate |
| --------- | --------- | ------ | ------- | ------- |
| thermal   | 0.923     | 0.976  | 2.4 %   | 0.76 %  |
| current   | 0.932     | 0.889  | 11.1 %  | 0.13 %  |
| dropout   | 0.819     | 0.952  | 4.8 %   | 0.25 %  |
| any fault | 0.913     | 0.958  | 4.2 %   | 1.21 %  |

`anomaly_score` AUC (fault vs normal) 0.99 (IsolationForest alone 0.87). Mean score: normal 0.06, fault 0.63.

Early warning, event level (what matters for "before cutoff"):

- **Thermal**: warned in 9 / 9 drift sessions; for the 7 that hit 38 degC, median lead time 260 s (min 172 s).
- **Current**: warned in 7 / 9 before the session ended or the cutoff tripped; 2 sessions warned only after the
  800 mA cutoff had already tripped. Of the 6 that tripped, median lead 25 s (min 14 s). A single large spike
  on a high baseline has little precursor, so lead time is short by nature.
- **False alarms** on the 9 normal test sessions: 1 thermal and 1 current alarm episode (about 0.5 / hour each), 0 dropout.

Full detail: `models/metrics.md` / `metrics.json`. Contract checks and fault/normal examples: `tests/`.

## Deliverable 3 - charging time / energy / cost estimator

Power alone cannot give remaining time; you need remaining energy. Time = remaining energy / power.
The estimator therefore needs SoC, capacity and target as inputs.

**Assumptions (all in `src/config.py`, overridable per call):**

| item                       | default                          | note                                                                                           |
| -------------------------- | -------------------------------- | ---------------------------------------------------------------------------------------------- |
| battery capacity           | **1.85 Wh**                      | about 500 mAh x 3.7 V cell (bench prototype). Matches 5 V / 0.3-0.8 A (about 1.5-4 W) charging |
| target SoC                 | **100 %**                        | `target_soc` kwarg                                                                             |
| start SoC if unknown       | **20 %**                         | used only if no `soc` and no usable `energy` counter                                           |
| charger -> cell efficiency | **90 %** nominal                 | true efficiency in the simulator varies 0.75-0.97 with current and temperature                 |
| tariff                     | **8.0 INR / kWh**, flat          | `tariff_per_kwh` kwarg. With a 1.85 Wh pack, costs are fractions of a rupee                    |
| profile                    | CC to 80 % SoC then linear taper |                                                                                                |

**SoC source order:** `soc` kwarg -> `soc` key in the last window row -> `energy` counter
(`20 % + 0.9 x energy_Wh / capacity`, only if it is plausible for the pack) -> assumed default.
`details=True` reports which one was used (`soc_source`).

**Model** (`charging_estimator.pkl`): a RandomForest regressor predicts two correction factors on
top of the physics baseline (`remaining_Wh / (0.9 x P)`): remaining-time ratio (captures the CV taper
slowing the charge) and remaining-energy ratio (captures efficiency). `cost = expected_energy_kWh x tariff`.
Inputs: 5 s / 30 s power, current mean and slope, voltage, temperature, SoC, target, capacity.

| test metric (normal sessions, SoC with +-0.03 error) | ML                       | physics baseline     |
| ---------------------------------------------------- | ------------------------ | -------------------- |
| remaining time MAE                                   | **11.7 min** (MAPE 27 %) | 18.1 min (MAPE 36 %) |
| remaining energy MAE                                 | **0.049 Wh** (MAPE 18 %) | 0.053 Wh (MAPE 19 %) |

**Read this honestly:** the estimate is only as good as the SoC input. When SoC is unknown and
start SoC is assumed (20 %), time MAE rises to about 33 min (baseline 36 min). Provide a real `soc`
(BMS / fuel gauge) in production. The energy gain over physics is small; most of the value is in time.

## Deliverable 4 - export

`models/anomaly_detector.pkl`, `models/charging_estimator.pkl` (joblib, compressed, about 1.6 MB and 3.8 MB).
Optional ONNX is written automatically if `skl2onnx` is installed: `anomaly_random_forest.onnx`,
`anomaly_isolation_forest.onnx`, `charging_estimator.onnx` (RF output verified to match scikit-learn).
Pickles are tied to the scikit-learn version in `requirements.txt` (recorded in the bundle).

## Deliverable 5 - inference

`ml/inference.py::predict(window: list[dict]) -> dict` as above. Models are loaded once and cached.
A single call takes a few milliseconds of feature math plus two small forest predictions. Malformed rows,
empty or short windows never raise; they return a safe result (empty window: `sensor_dropout=true`, score 1.0).

## Known limitations / open points

1. **Synthetic data only.** Metrics describe the simulator, not your hardware. Re-train on real logs
   (same columns) before trusting thresholds. Expect real-world false-alarm rates to be higher.
2. **`energy` in the contract example (0.4125 kWh) is inconsistent with `pwr` (1.7 W)**: it would take
   about 240 h. I did not change the contract; the code treats the energy counter as session kWh and
   ignores it when implausible for the configured pack. Please confirm the firmware's real energy unit/scale.
3. Current spikes that jump straight to the cutoff can't be predicted much earlier; lead time is seconds.
4. The `estimated_cost` in the spec's example (12.50) implies a much larger pack or different currency scale;
   set capacity and tariff to match the real product.
5. Window cadence is assumed 1 Hz; pass `timestamp` per row if polling differs.
