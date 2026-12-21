from typing import Optional

from pydantic import BaseModel, Field


class Telemetry(BaseModel):
    door: bool
    plug: bool
    volt: float = Field(ge=0)
    curr: float = Field(ge=0)
    pwr: float = Field(ge=0)
    energy: float = Field(ge=0)
    temp: float
    overTemp: bool
    overCurrent: bool
    eStop: bool
    charging: bool

    # Optional: only when supported by firmware
    servoLock: Optional[bool] = None


class EStopRequest(BaseModel):
    active: bool


class ScenarioRequest(BaseModel):
    scenario: str


class MLPrediction(BaseModel):
    anomaly_score: float = 0.0
    thermal_warning: bool = False
    current_warning: bool = False
    sensor_dropout: bool = False
    estimated_time_to_full_min: Optional[float] = None
    estimated_cost: Optional[float] = None
