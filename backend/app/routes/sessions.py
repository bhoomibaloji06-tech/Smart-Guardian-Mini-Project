from fastapi import APIRouter

from app.database import get_sessions

router = APIRouter(prefix="/api", tags=["Sessions"])


@router.get("/sessions")
async def sessions():
    data = await get_sessions()
    return {"count": len(data), "sessions": data}
