import httpx

from app.config import ESP32_URL
from app.schemas import Telemetry


class ESP32Hardware:
    def __init__(self):
        self.client = httpx.AsyncClient(timeout=2.0)

    async def get_status(self):
        url = f"{ESP32_URL}/api/status"
        response = await self.client.get(url)
        response.raise_for_status()
        data = response.json()

        # Validate the received hardware data
        telemetry = Telemetry.model_validate(data)
        return telemetry.model_dump()

    async def send_estop(self):
        url = f"{ESP32_URL}/api/estop"
        response = await self.client.post(url)
        response.raise_for_status()
        try:
            return response.json()
        except ValueError:
            # Firmware may return empty or plain-text responses.
            return {"raw": response.text}

    async def close(self):
        await self.client.aclose()
