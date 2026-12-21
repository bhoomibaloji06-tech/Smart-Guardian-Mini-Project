import asyncio

from fastapi import APIRouter, HTTPException

from app.config import USE_MOCK_ESP32
from app.schemas import EStopRequest

router = APIRouter(prefix="/api", tags=["Emergency Stop"])


@router.post("/estop")
async def emergency_stop(request: EStopRequest):
    from app.main import poller

    try:
        if USE_MOCK_ESP32:
            poller.mock.set_estop(request.active)
        else:
            # Existing firmware endpoint is a toggle. Only send it when the
            # requested state differs from the last known state.
            current = poller.latest

            if current is None:
                raise HTTPException(
                    status_code=503,
                    detail="Hardware telemetry unavailable",
                )

            if current["eStop"] != request.active:
                await poller.hardware.send_estop()

                # Wait for the next hardware readings to verify the change.
                verified = False
                for _ in range(10):
                    await asyncio.sleep(0.5)
                    latest = poller.latest
                    if latest is not None and latest["eStop"] == request.active:
                        verified = True
                        break

                if not verified:
                    raise HTTPException(
                        status_code=504,
                        detail="E-Stop state could not be verified",
                    )

        return {
            "success": True,
            "requested_state": request.active,
            "verified": True,
        }
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(
            status_code=502,
            detail=f"Hardware command failed: {error}",
        )
