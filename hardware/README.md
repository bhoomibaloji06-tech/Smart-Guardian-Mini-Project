# Hardware (ESP32 Firmware)

## Arduino IDE Setup

Arduino IDE requires every `.ino` sketch to live inside a folder with the **exact same name**.

1. Open **File -> Open...** in Arduino IDE.
2. Select `hardware/smart_guardian/smart_guardian.ino`.
3. Edits save straight into the Git repository; do **not** rename the folder or move the `.ino` file out of `hardware/smart_guardian/`.

### Board & Libraries

- **Board package:** ESP32 by Espressif Systems (Board Manager)
- **Installed / required libraries (Library Manager):**
  - `OneWire`
  - `DallasTemperature`
  - `Adafruit BusIO`
  - `Adafruit GFX Library`
  - `Adafruit INA219`
  - `Adafruit NeoPixel`
  - `Adafruit SSD1306`
  - `ESP32Servo`
  - `ArduinoJson` _(recommended when adding `POST /api/telemetry` to FastAPI)_

## Secrets Setup (Required Before Adding Real Wi-Fi)

```bash
cp hardware/smart_guardian/secrets.h.example hardware/smart_guardian/secrets.h
```

Edit `hardware/smart_guardian/secrets.h` with your Wi-Fi SSID, password, and laptop LAN IP (`http://192.168.x.x:8000/api/telemetry`). `secrets.h` is gitignored so credentials are never committed.

## Current Pinout (`smart_guardian.ino`)

| Component                          | GPIO Pin | Notes                                             |
| ---------------------------------- | -------- | ------------------------------------------------- |
| DS18B20 Power (VCC + 4.7k pull-up) | `14`     | `OUTPUT`, driven `HIGH`                           |
| DS18B20 Data                       | `13`     | `OneWire` + `DallasTemperature`                   |
| Active Buzzer (+)                  | `12`     | `OUTPUT`, pulses on charge start                  |
| 5V Relay (IN)                      | `26`     | Active-`LOW` (`LOW` = charging ON)                |
| SG90 Servo (Signal)                | `27`     | 50 Hz 16-bit PWM (`20` deg lock, `90` deg unlock) |
| Reed Switch #1                     | `32`     | `INPUT_PULLUP` (`LOW` = closed)                   |
| Reed Switch #2                     | `33`     | `INPUT_PULLUP` (`LOW` = closed)                   |

## Current vs. Target Network Mode

- **Current mode (`smart_guardian.ino`):** Starts a local SoftAP (`EV_Charger_AP`) and serves a standalone status page (`GET /`, `GET /status`, `GET /toggle`). Voltage, current, and power are currently estimated in firmware (`5.00 V`, `450.0 mA`, `2.25 W`).
- **Target integrated mode:** Join the same Wi-Fi/hotspot as the laptop running FastAPI, read real values from INA219, include `#include "secrets.h"`, and `POST` JSON payloads matching [`API_CONTRACT.md`](../API_CONTRACT.md) to `BACKEND_TELEMETRY_URL` every 1-2 seconds.

## Formatting

Code formatting is enforced by `.clang-format` (`Google`, 2-space indent, 100-column limit) via `pre-commit` on every commit. Pressing `Cmd+T` / `Ctrl+T` in Arduino IDE 2.x also formats with `clang-format`.
