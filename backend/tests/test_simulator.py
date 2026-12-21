import pytest

from app.simulator import MockESP32


def test_normal_charging():
    esp = MockESP32()
    data = esp.generate()
    assert data["charging"] is True
    assert data["door"] and data["plug"]
    assert 300 < data["curr"] < 400
    assert data["overTemp"] is False


def test_thermal_rise_reaches_cutoff():
    esp = MockESP32()
    esp.set_scenario("THERMAL_RISE")
    data = None
    for _ in range(100):
        data = esp.generate()
        if data["overTemp"]:
            break
    assert data["overTemp"] is True
    assert data["charging"] is False
    assert data["curr"] == 0.0


def test_current_spike():
    esp = MockESP32()
    esp.set_scenario("CURRENT_SPIKE")
    data = esp.generate()
    assert data["overCurrent"] is True
    assert data["charging"] is False


def test_door_open():
    esp = MockESP32()
    esp.set_scenario("DOOR_OPEN")
    data = esp.generate()
    assert data["door"] is False
    assert data["charging"] is False


def test_gun_removed():
    esp = MockESP32()
    esp.set_scenario("GUN_REMOVED")
    data = esp.generate()
    assert data["plug"] is False
    assert data["charging"] is False


def test_estop_scenario_and_release():
    esp = MockESP32()
    esp.set_scenario("E_STOP")
    assert esp.generate()["eStop"] is True
    esp.set_estop(False)
    data = esp.generate()
    assert data["eStop"] is False
    assert data["charging"] is True


def test_sensor_dropout_returns_none():
    esp = MockESP32()
    esp.set_scenario("SENSOR_DROPOUT")
    assert esp.generate() is None


def test_invalid_scenario():
    esp = MockESP32()
    with pytest.raises(ValueError):
        esp.set_scenario("NOPE")
