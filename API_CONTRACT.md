# API Contract — Smart Guardian Mini Project

Single source of truth for JSON keys, units, REST endpoints, and WebSocket payloads shared across `hardware/`, `backend/`, `ml/`, and `frontend/`.

> **Change rule:** Do not rename or remove a field silently. Update this file in the same PR and notify teammates before merging.

---

## 1. Telemetry Schema

### Core Keys (Required)

| Field      | Type    | Unit / Values    | Source       | Description                                                                                           |
| ---------- | ------- | ---------------- | ------------ | ----------------------------------------------------------------------------------------------------- |
| `voltage`  | `float` | Volts (`V`)      | ESP32        | Bus voltage reading (e.g., `5.00`).                                                                   |
| `current`  | `float` | Milliamps (`mA`) | ESP32        | Charge current reading (e.g., `450.0`).                                                               |
| `power`    | `float` | Watts (`W`)      | ESP32        | Instantaneous power (`voltage * current / 1000`).                                                     |
| `temp`     | `float` | Celsius (`°C`)   | ESP32        | DS18B20 temperature reading (e.g., `28.4`).                                                           |
| `reed1`    | `bool`  | `true` / `false` | ESP32        | Reed switch #1 closed (magnet present).                                                               |
| `reed2`    | `bool`  | `true` / `false` | ESP32        | Reed switch #2 closed (magnet present).                                                               |
| `charging` | `bool`  | `true` / `false` | ESP32        | Active charging / interlock engaged state.                                                            |
| `anomaly`  | `bool`  | `true` / `false` | Backend / ML | `true` when ML or safety threshold flags a fault. _(Defaults to `false` on ESP32 ingest if omitted.)_ |

### Optional Keys

| Field        | Type             | Format / Values | Source       | Description                                                                         |
| ------------ | ---------------- | --------------- | ------------ | ----------------------------------------------------------------------------------- |
| `timestamp`  | `string`         | ISO-8601 UTC    | Backend      | e.g., `"2026-12-21T09:30:00Z"`. Assigned on ingest if absent.                       |
| `device_id`  | `string`         | Identifier      | ESP32        | e.g., `"esp32-charger-01"`.                                                         |
| `fault_type` | `string \| null` | Label or `null` | Backend / ML | e.g., `null`, `"over_temp"`, `"over_current"`, `"tamper_open"`, `"sensor_anomaly"`. |
| `confidence` | `float \| null`  | `0.0` - `1.0`   | ML           | Model confidence / normalized anomaly score.                                        |

---

## 2. Endpoints & Payloads

### `POST /api/telemetry` (ESP32 -> FastAPI)

ESP32 sends a telemetry reading every 1-2 seconds.

**Request Body:**

```json
{
  "device_id": "esp32-charger-01",
  "voltage": 5.0,
  "current": 450.0,
  "power": 2.25,
  "temp": 28.4,
  "reed1": true,
  "reed2": true,
  "charging": true,
  "anomaly": false
}
```

**Response (`200 OK` — FastAPI -> ESP32):**

Allows the ESP32 to actuate the relay, servo lock, and buzzer based on backend/ML decisions without opening a separate WebSocket client.

```json
{
  "status": "ok",
  "allow_charging": true,
  "anomaly": false,
  "fault_type": null,
  "confidence": 0.04,
  "timestamp": "2026-12-21T09:30:00Z"
}
```

---

### `WS /ws/telemetry` (FastAPI -> React Dashboard)

Broadcasts every enriched reading in real time after ML scoring and SQLite persistence.

```json
{
  "timestamp": "2026-12-21T09:30:00Z",
  "device_id": "esp32-charger-01",
  "voltage": 5.0,
  "current": 450.0,
  "power": 2.25,
  "temp": 28.4,
  "reed1": true,
  "reed2": true,
  "charging": true,
  "anomaly": false,
  "fault_type": null,
  "confidence": 0.04
}
```

---

### `GET /api/history?limit=100` (React Dashboard -> FastAPI)

Returns the most recent `limit` enriched telemetry records ordered newest-first (or oldest-first for charting — document any change here if adjusted).

```json
[
  {
    "timestamp": "2026-12-21T09:30:00Z",
    "device_id": "esp32-charger-01",
    "voltage": 5.0,
    "current": 450.0,
    "power": 2.25,
    "temp": 28.4,
    "reed1": true,
    "reed2": true,
    "charging": true,
    "anomaly": false,
    "fault_type": null,
    "confidence": 0.04
  }
]
```

---

### Legacy Standalone ESP32 Routes (Current SoftAP Mode)

Until `smart_guardian.ino` is switched from SoftAP mode to Wi-Fi station mode, the ESP32 itself serves:

- `GET /` — Built-in HTML status page
- `GET /status` — Local JSON status (`charging`, `enabled`, `reed1`, `reed2`, `overTemp`, `temp`, `voltage`, `current`, `power`)
- `GET /toggle` — Toggles `chargeEnabled`

---

## 3. Local Networking & Integration Notes

- **Bind FastAPI on all interfaces** so the ESP32 can reach your laptop over Wi-Fi/hotspot:
  ```bash
  uvicorn main:app --host 0.0.0.0 --port 8000 --reload
  ```
- **ESP32 URL:** Set `BACKEND_TELEMETRY_URL` in `hardware/smart_guardian/secrets.h` to your laptop's LAN IP (e.g., `http://192.168.1.100:8000/api/telemetry`), not `localhost`.
- **Frontend URL:** Use `http://localhost:8000` and `ws://localhost:8000/ws/telemetry` (enable CORS in FastAPI for Vite's dev origin).
- **Hardware-free testing:** Any teammate can simulate the ESP32 by sending `POST /api/telemetry` with the JSON body above using `curl` or a Python script.
