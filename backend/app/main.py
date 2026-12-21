import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.config import USE_MOCK_ESP32
from app.database import (
    end_session,
    init_db,
    record_fault,
    resolve_fault,
    start_session,
)
from app.ml_service import predict_ml
from app.poller import TelemetryPoller, detect_faults
from app.routes import estop, faults, sessions, status
from app.schemas import ScenarioRequest
from app.websocket_manager import manager

poller = TelemetryPoller()

current_session_id = None
active_faults = {}  # fault type -> fault_events id
last_charging_state = False
poll_task = None


async def process_reading(data):
    global current_session_id, last_charging_state

    # 1. Fault transitions: insert when activated, resolve when cleared
    detected = {f["type"]: f["description"] for f in detect_faults(data)}

    for fault_type, description in detected.items():
        if fault_type not in active_faults:
            active_faults[fault_type] = await record_fault(
                fault_type, description
            )

    for fault_type in list(active_faults):
        if fault_type not in detected:
            await resolve_fault(active_faults.pop(fault_type))

    # 2. Charging sessions
    charging = data["charging"]

    if charging and not last_charging_state:
        current_session_id = await start_session(data["energy"])
    elif not charging and last_charging_state:
        if current_session_id is not None:
            await end_session(current_session_id, data["energy"])
            current_session_id = None

    last_charging_state = charging

    # 3. ML inference
    prediction = predict_ml(data)

    # 4. Broadcast
    await manager.broadcast({
        "telemetry": data,
        "ml_prediction": prediction,
        "connection": {
            "hardware": "connected" if poller.hardware_ok else "unavailable",
            "backend": "running",
        },
    })


@asynccontextmanager
async def lifespan(app: FastAPI):
    global poll_task

    await init_db()
    poll_task = asyncio.create_task(poller.run(process_reading))

    yield

    poller.stop()
    if poll_task:
        poll_task.cancel()
        try:
            await poll_task
        except asyncio.CancelledError:
            pass
    await poller.close()


app = FastAPI(
    title="Smart EV Charger Backend",
    description="IoT telemetry, ML predictions and charger monitoring API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(status.router)
app.include_router(sessions.router)
app.include_router(faults.router)
app.include_router(estop.router)


@app.get("/")
async def root():
    return {"message": "Smart EV Charger Backend is running", "status": "online"}


@app.post("/api/mock/scenario")
async def set_mock_scenario(request: ScenarioRequest):
    if not USE_MOCK_ESP32:
        raise HTTPException(status_code=400, detail="Mock simulator is disabled")

    try:
        poller.mock.set_scenario(request.scenario)
        return {"success": True, "scenario": request.scenario}
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))


@app.websocket("/ws/telemetry")
async def telemetry_websocket(websocket: WebSocket):
    await manager.connect(websocket)

    try:
        # Send the latest reading immediately if available
        if poller.latest is not None:
            await websocket.send_json({
                "telemetry": poller.latest,
                "ml_prediction": {},
                "connection": {
                    "hardware": "connected" if poller.hardware_ok else "unavailable",
                    "backend": "running",
                },
            })

        # Keep the connection open
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)
