import os

from dotenv import load_dotenv

load_dotenv()

USE_MOCK_ESP32 = os.getenv("USE_MOCK_ESP32", "true").lower() == "true"

ESP32_URL = os.getenv("ESP32_URL", "http://192.168.4.1")

POLL_INTERVAL = float(os.getenv("POLL_INTERVAL", "0.5"))

DATABASE_URL = os.getenv("DATABASE_URL", "charger.db")

TEMP_CUTOFF_C = 38.0

CURRENT_CUTOFF_MA = 800.0
