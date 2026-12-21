"""Shared constants for the Smart EV Charger ML pipeline.

Nothing in here changes the ESP32 telemetry contract. The hardware thresholds
are copied from the firmware ONLY so ML can warn *before* them; the ML code
never switches anything off and never overrides a hardware cutoff.
"""

from pathlib import Path

ML_ROOT = Path(__file__).resolve().parents[1]
DATA_GENERATED = ML_ROOT / "data" / "generated"
DATA_PROCESSED = ML_ROOT / "data" / "processed"
MODELS_DIR = ML_ROOT / "models"

ANOMALY_MODEL_PATH = MODELS_DIR / "anomaly_detector.pkl"
ESTIMATOR_MODEL_PATH = MODELS_DIR / "charging_estimator.pkl"

# ---------------------------------------------------------------- hardware
TEMP_CUTOFF_C = 38.0  # firmware hard cutoff (DS18B20)
CURRENT_CUTOFF_MA = 800.0  # firmware hard cutoff (INA219)

# ---------------------------------------------------------------- telemetry contract
# Locked field names/units of GET /api/status:
#   door, plug (bool) | volt (V) | curr (mA) | pwr (mW) | energy (kWh)
#   temp (degC) | overTemp, overCurrent, eStop, charging (bool)
CONTRACT_FIELDS = (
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
)
OUTPUT_KEYS = (
    "anomaly_score",
    "thermal_warning",
    "current_warning",
    "sensor_dropout",
    "estimated_time_to_full_min",
    "estimated_cost",
)

# ---------------------------------------------------------------- sampling / windows
SAMPLE_PERIOD_S = 1.0  # assumed /api/status polling period if no timestamp
WINDOW_SAMPLES = 30  # look-back window used for features (~30 s)
SLOPE_SAMPLES = 5  # "rolling 5-second" dT/dt window
SHORT_SAMPLES = 10  # short window for current variance / ripple
WINDOW_STRIDE = 5  # stride between training windows
MIN_SAMPLES = 5  # below this, results are flagged low-confidence

# plausibility ranges used to flag invalid readings
VALID_TEMP_C = (-40.0, 125.0)  # DS18B20 returns -127 when disconnected
VALID_VOLT_V = (0.5, 30.0)  # INA219 bus range; ~0 V while "charging" = dead sensor
VALID_CURR_MA = (-100.0, 5000.0)

# ---------------------------------------------------------------- charging assumptions
# (documented in README; override per call in inference.predict)
BATTERY_CAPACITY_WH = 1.85  # ~500 mAh single Li-ion/LiPo cell at 3.7 V (bench prototype)
TARGET_SOC = 1.0  # charge to 100 %
DEFAULT_START_SOC = 0.20  # assumed if neither `soc` nor a usable energy counter is given
NOMINAL_EFFICIENCY = 0.90  # charger-output energy -> energy stored in the cell
TARIFF_PER_KWH = 8.0  # INR / kWh (flat tariff assumption)
CURRENCY = "INR"

# ---------------------------------------------------------------- labels
LABELS = {0: "normal", 1: "thermal_drift", 2: "current_anomaly", 3: "sensor_dropout"}
SCENARIOS = {v: k for k, v in LABELS.items()}
