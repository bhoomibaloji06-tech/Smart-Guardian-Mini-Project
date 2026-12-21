import asyncio

from app.config import (
    CURRENT_CUTOFF_MA,
    POLL_INTERVAL,
    TEMP_CUTOFF_C,
    USE_MOCK_ESP32,
)
from app.hardware import ESP32Hardware
from app.schemas import Telemetry
from app.simulator import MockESP32


def detect_faults(data):
    faults = []

    if data["overTemp"] or data["temp"] >= TEMP_CUTOFF_C:
        faults.append({"type": "OVER_TEMP",
                       "description": "Temperature cutoff reached"})

    if data["overCurrent"] or data["curr"] >= CURRENT_CUTOFF_MA:
        faults.append({"type": "OVER_CURRENT",
                       "description": "Current cutoff reached"})

    if not data["door"]:
        faults.append({"type": "DOOR_OPEN",
                       "description": "Cabinet door interlock opened"})

    if not data["plug"]:
        faults.append({"type": "GUN_REMOVED",
                       "description": "Charging gun removed from dock"})

    if data["eStop"]:
        faults.append({"type": "REMOTE_ESTOP",
                       "description": "Emergency stop is active"})

    return faults


class TelemetryPoller:
    def __init__(self):
        self.mock = MockESP32()
        self.hardware = ESP32Hardware()
        self.latest = None
        self.running = False
        # True when the last poll attempt succeeded.
        self.hardware_ok = False

    async def get_reading(self):
        if USE_MOCK_ESP32:
            data = self.mock.generate()
            if data is None:
                return None
            return Telemetry.model_validate(data).model_dump()

        return await self.hardware.get_status()

    async def run(self, on_reading):
        self.running = True

        while self.running:
            try:
                reading = await self.get_reading()

                if reading is not None:
                    self.latest = reading
                    self.hardware_ok = True
                    await on_reading(reading)
                else:
                    # Invalid sample (e.g. sensor dropout): not a zero reading.
                    self.hardware_ok = False
            except asyncio.CancelledError:
                raise
            except Exception as error:
                # Communication failure != zero telemetry.
                self.hardware_ok = False
                print("Telemetry error:", error)

            await asyncio.sleep(POLL_INTERVAL)

    def stop(self):
        self.running = False

    async def close(self):
        await self.hardware.close()
