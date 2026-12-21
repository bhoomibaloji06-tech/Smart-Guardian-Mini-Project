# API Contract — Smart Guardian Mini Project

Single source of truth for JSON keys, units, REST endpoints, and WebSocket payloads shared across `hardware/`, `backend/`, `ml/`, and `frontend/`.

> **Change rule:** Do not rename or remove a field silently. Update this file in the same PR and notify teammates before merging.

---

## 1. Telemetry Schema (`GET /api/status` & `WS /ws/telemetry`)

Matches `backend/app/schemas.py` (`Telemetry`), `ml/inference.py`, `frontend/src/useGuardian.js`, and `hardware/smart_guardian/smart_guardian.ino`.

| Field         | Type           | Unit / Values          | Source | Description                                                   |
| ------------- | -------------- | ---------------------- | ------ | ------------------------------------------------------------- |
| `door`        | `bool`         | `true` / `false`       | ESP32  | Cabinet door reed switch closed (`REED_1_PIN`, GPIO 32).      |
| `plug`        | `bool`         | `true` / `false`       | ESP32  | Charging gun/plug reed switch closed (`REED_2_PIN`, GPIO 33). |
| `volt`        | `float`        | Volts (`V`)            | ESP32  | Bus voltage reading (`>= 0`, e.g., `5.02`).                   |
| `curr`        | `float`        | Milliamps (`mA`)       | ESP32  | Charge current reading (`>= 0`, e.g., `340.5`).               |
| `pwr`         | `float`        | Milliwatts (`mW`)      | ESP32  | Instantaneous power (`volt * curr`, `>= 0`).                  |
| `energy`      | `float`        | Kilowatt-hours (`kWh`) | ESP32  | Cumulative energy counter (`>= 0`).                           |
| `temp`        | `float`        | Celsius (`°C`)         | ESP32  | DS18B20 temperature reading (e.g., `26.5`).                   |
| `overTemp`    | `bool`         | `true` / `false`       | ESP32  | `true` when `temp >= 38.0 °C`.                                |
| `overCurrent` | `bool`         | `true` / `false`       | ESP32  | `true` when `curr >= 800.0 mA`.                               |
| `eStop`       | `bool`         | `true` / `false`       | ESP32  | `true` when emergency stop is active.                         |
| `charging`    | `bool`         | `true` / `false`       | ESP32  | Active charging / interlock engaged state.                    |
| `servoLock`   | `bool \| null` | optional               | ESP32  | `true` when SG90 servo lock is engaged.                       |

### Safety Cutoff Thresholds

- `TEMP_CUTOFF_C`: `38.0 °C`
- `CURRENT_CUTOFF_MA`: `800.0 mA`

---

## 2. ML Prediction Schema (`ml/inference.py`)

Advisory only — hardware cutoffs always remain independent and authoritative.

| Field                        | Type            | Range / Values     | Description                                                             |
| ---------------------------- | --------------- | ------------------ | ----------------------------------------------------------------------- |
| `anomaly_score`              | `float`         | `0.0` - `1.0`      | Combined IsolationForest + RandomForest score (higher = more abnormal). |
| `thermal_warning`            | `bool`          | `true` / `false`   | Early thermal rise warning before `38 °C`.                              |
| `current_warning`            | `bool`          | `true` / `false`   | Ripple/spike warning before/around `800 mA`.                            |
| `sensor_dropout`             | `bool`          | `true` / `false`   | Invalid or frozen telemetry readings.                                   |
| `estimated_time_to_full_min` | `int \| null`   | minutes or `null`  | Estimated minutes remaining while charging.                             |
| `estimated_cost`             | `float \| null` | currency or `null` | Estimated session cost (default tariff INR).                            |
| `ml_status`                  | `string`        | backend-added      | `"available"`, `"warming_up"`, or `"unavailable"`.                      |

---

## 3. ESP32 Firmware Endpoints (`http://192.168.4.1`, SoftAP `EV_Charger_AP`)

Backend polls the ESP32 directly when `USE_MOCK_ESP32=false`.

- **`GET /api/status`** (alias: `GET /status`) — Returns the JSON `Telemetry` object above.
- **`POST /api/estop`** — Toggles emergency stop on the ESP32, immediately forces relay OFF and unlocks the servo, and returns `{"eStop": true | false}`.
- **`GET /`** — Built-in standalone HTML status page served by the ESP32.
- **`GET /toggle`** — Legacy toggle for local `chargeEnabled`.

---

## 4. Backend Endpoints (`http://localhost:8000`)

| Endpoint                  | Purpose                                                                                                                                                 |
| ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET /`                   | Backend health check (`{"message": "...", "status": "online"}`).                                                                                        |
| `GET /api/status`         | Latest validated `Telemetry` object (`503` if unavailable).                                                                                             |
| `GET /api/sessions`       | Charging session history from SQLite.                                                                                                                   |
| `GET /api/faults`         | Fault event log from SQLite.                                                                                                                            |
| `POST /api/estop`         | Request body `{"active": true \| false}` — toggles ESP32 (or mock) E-Stop and verifies state.                                                           |
| `POST /api/mock/scenario` | Request body `{"scenario": "..."}` (mock mode only: `NORMAL`, `THERMAL_RISE`, `CURRENT_SPIKE`, `DOOR_OPEN`, `GUN_REMOVED`, `E_STOP`, `SENSOR_DROPOUT`). |
| `WS /ws/telemetry`        | Streams `{ "telemetry": {...}, "ml_prediction": {...}, "connection": { "hardware": "connected" \| "unavailable", "backend": "running" } }`.             |

---

## 5. Local Networking

- **Mock mode (no hardware):** Keep `USE_MOCK_ESP32=true` in `backend/.env` and run:
  ```bash
  uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
  ```
- **Real ESP32 mode:** Connect your laptop to the ESP32 SoftAP (`EV_Charger_AP` / `12345678`), set `USE_MOCK_ESP32=false` and `ESP32_URL=http://192.168.4.1` in `backend/.env`, and restart `uvicorn`.
- **Frontend:** Uses `VITE_API_BASE_URL=http://localhost:8000` and `VITE_WS_URL=ws://localhost:8000/ws/telemetry`.
