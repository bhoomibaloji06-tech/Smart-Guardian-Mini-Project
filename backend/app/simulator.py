import random
import time

ALLOWED_SCENARIOS = [
    "NORMAL",
    "THERMAL_RISE",
    "CURRENT_SPIKE",
    "DOOR_OPEN",
    "GUN_REMOVED",
    "E_STOP",
    "SENSOR_DROPOUT",
]


class MockESP32:
    """Development simulator for ESP32 telemetry (not a calibrated model)."""

    def __init__(self):
        self.scenario = "NORMAL"
        self.temperature = 26.5
        self.voltage = 5.02
        self.current = 340.5
        self.energy = 0.0
        self.e_stop = False
        self.last_update = time.monotonic()

    def set_scenario(self, scenario: str):
        if scenario not in ALLOWED_SCENARIOS:
            raise ValueError("Invalid simulator scenario")

        self.scenario = scenario

        if scenario == "NORMAL":
            self.temperature = 26.5
            self.current = 340.5
            self.e_stop = False
        elif scenario == "THERMAL_RISE":
            self.temperature = 32.0
        elif scenario == "CURRENT_SPIKE":
            self.current = 850.0
        elif scenario == "E_STOP":
            self.e_stop = True

    def generate(self):
        now = time.monotonic()
        elapsed = max(0.0, now - self.last_update)
        self.last_update = now

        door = True
        plug = True
        servo_lock = True

        temperature = self.temperature
        current = self.current

        if self.scenario == "THERMAL_RISE":
            self.temperature += 0.12
            temperature = self.temperature
        elif self.scenario == "CURRENT_SPIKE":
            current = 850.0 + random.uniform(0, 30)
        elif self.scenario == "DOOR_OPEN":
            door = False
        elif self.scenario == "GUN_REMOVED":
            plug = False
            servo_lock = False
        elif self.scenario == "E_STOP":
            self.e_stop = True
        elif self.scenario == "SENSOR_DROPOUT":
            # Invalid sample: the poller must not treat this as zero readings.
            return None

        # Small fluctuations
        if self.scenario == "NORMAL":
            temperature += random.uniform(-0.05, 0.05)
            current += random.uniform(-3, 3)

        over_temp = temperature >= 38.0
        over_current = current >= 800.0

        charging = (
            door
            and plug
            and not over_temp
            and not over_current
            and not self.e_stop
        )

        if not charging:
            current = 0.0

        power_mw = self.voltage * current

        if charging:
            # mW * s -> kWh : divide by 3.6e9
            self.energy += (power_mw * elapsed) / 3_600_000_000

        return {
            "door": door,
            "plug": plug,
            "volt": round(self.voltage, 2),
            "curr": round(current, 2),
            "pwr": round(power_mw, 2),
            "energy": round(self.energy, 6),
            "temp": round(temperature, 2),
            "overTemp": over_temp,
            "overCurrent": over_current,
            "eStop": self.e_stop,
            "charging": charging,
            "servoLock": servo_lock,
        }

    def set_estop(self, active: bool):
        self.e_stop = active
        if active:
            self.current = 0.0
        elif self.scenario == "E_STOP":
            # Releasing E-Stop returns the simulator to normal operation.
            self.set_scenario("NORMAL")
