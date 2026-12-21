# Model evaluation (held-out test sessions)

Split by session in time order. Windows: {'train': 24745, 'val': 5004, 'test': 5343}

## Anomaly detector - window level

| warning         | precision | recall | FN rate | FP rate | TP  | FP  | FN  | TN   |
| --------------- | --------- | ------ | ------- | ------- | --- | --- | --- | ---- |
| thermal_warning | 0.923     | 0.976  | 0.024   | 0.0076  | 445 | 37  | 11  | 4850 |
| current_warning | 0.932     | 0.889  | 0.111   | 0.0013  | 96  | 7   | 12  | 5228 |
| sensor_dropout  | 0.819     | 0.952  | 0.048   | 0.0025  | 59  | 13  | 3   | 5268 |
| any_fault       | 0.913     | 0.958  | 0.042   | 0.0121  | 600 | 57  | 26  | 4660 |

anomaly_score AUC (fault vs normal) = 0.991 (IsolationForest alone: 0.871); mean score normal 0.063 / fault 0.626

## Anomaly detector - event level (early warning before hardware cutoff)

```json
{
  "thermal": {
    "sessions": 9,
    "warned_before_cutoff_or_end": 9,
    "never_warned": 0,
    "warned_only_after_cutoff": 0,
    "sessions_that_hit_cutoff": 7,
    "median_lead_time_s": 260.0,
    "min_lead_time_s": 172.0
  },
  "current": {
    "sessions": 9,
    "warned_before_cutoff_or_end": 7,
    "never_warned": 0,
    "warned_only_after_cutoff": 2,
    "sessions_that_hit_cutoff": 6,
    "median_lead_time_s": 25.5,
    "min_lead_time_s": 14.0
  },
  "false_alarms": {
    "thermal_warning": {
      "episodes": 1,
      "per_hour": 0.5164992826398852,
      "sessions_with_alarm": 1,
      "normal_sessions": 9
    },
    "current_warning": {
      "episodes": 1,
      "per_hour": 0.5164992826398852,
      "sessions_with_alarm": 1,
      "normal_sessions": 9
    },
    "sensor_dropout": {
      "episodes": 0,
      "per_hour": 0.0,
      "sessions_with_alarm": 0,
      "normal_sessions": 9
    }
  }
}
```

## Estimator

```json
{
  "windows": {
    "train": 7211,
    "test": 1336
  },
  "time_min": {
    "mae_ml": 11.680137918364885,
    "mae_naive_energy_over_power": 18.100049197272167,
    "mape_ml": 0.2681717895656706,
    "mape_naive": 0.3604780674978579,
    "mean_true_min": 40.73411926147704
  },
  "energy_wh": {
    "mae_ml": 0.04927222725458012,
    "mae_naive": 0.05286454941255232,
    "mape_ml": 0.1764595495145176,
    "mape_naive": 0.1852414601000802
  },
  "cost": {
    "currency": "INR",
    "tariff_per_kwh": 8.0,
    "mae_ml": 0.00039417781803664087,
    "mean_true_cost": 0.006174894494274915
  },
  "soc_unknown_mode": {
    "windows": 451,
    "mae_time_min_ml": 33.4481708933499,
    "mae_time_min_naive": 36.47326838822866
  }
}
```
