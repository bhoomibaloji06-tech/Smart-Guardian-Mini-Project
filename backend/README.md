# Smart EV Charger — Backend

FastAPI backend that polls the ESP32 (or a built-in simulator), stores charging
sessions and fault events in SQLite, runs ML predictions and streams live
telemetry to the Frontend over WebSocket.

## Setup

```bash
python -m venv venv
venv\Scripts\activate          # Windows
source venv/bin/activate       # macOS / Linux
pip install -r requirements.txt
cp .env.example .env
```

## Run

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Use a single worker (state is in-process). Swagger UI: http://127.0.0.1:8000/docs

## Configuration (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `USE_MOCK_ESP32` | `true` | Use simulator; set `false` for real hardware |
| `ESP32_URL` | `http://192.168.4.1` | ESP32 base URL |
| `POLL_INTERVAL` | `0.5` | Seconds between polls |
| `DATABASE_URL` | `charger.db` | SQLite file |

## Endpoints

| Endpoint | Purpose |
|---|---|
| `GET /` | Backend status |
| `GET /api/status` | Latest telemetry |
| `GET /api/sessions` | Charging session history |
| `GET /api/faults` | Fault history |
| `POST /api/estop` | `{"active": true}` emergency stop |
| `POST /api/mock/scenario` | `{"scenario": "THERMAL_RISE"}` (mock mode only) |
| `WS /ws/telemetry` | Live telemetry + ML prediction |

Scenarios: `NORMAL`, `THERMAL_RISE`, `CURRENT_SPIKE`, `DOOR_OPEN`,
`GUN_REMOVED`, `E_STOP`, `SENSOR_DROPOUT`.

Units: V, mA, mW, kWh, °C.

## Tests

```bash
pytest
```

## Notes

- Hardware protection must work independently of this backend.
- Protect `/api/estop` and `/api/mock/scenario` before any network deployment.
- ML: drop the teammate's `ml/inference.py` (`predict(window) -> dict`) in the
  project root `ml/` folder; `ml_service.py` picks it up automatically.
