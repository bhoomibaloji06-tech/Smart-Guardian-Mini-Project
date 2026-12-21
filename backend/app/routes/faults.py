from fastapi import APIRouter

from app.database import get_faults

router = APIRouter(prefix="/api", tags=["Faults"])


@router.get("/faults")
async def faults():
    data = await get_faults()
    return {"count": len(data), "faults": data}
