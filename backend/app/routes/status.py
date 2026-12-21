from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api", tags=["Status"])


@router.get("/status")
async def get_status():
    from app.main import poller

    if poller.latest is None:
        raise HTTPException(
            status_code=503,
            detail="Telemetry is currently unavailable",
        )

    return poller.latest
