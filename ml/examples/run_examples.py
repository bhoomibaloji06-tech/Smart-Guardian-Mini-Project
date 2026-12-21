"""Runnable demo: predictions on normal and fault telemetry.

python examples/run_examples.py
"""

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from inference import predict  # noqa: E402
from src.sample_windows import example_windows  # noqa: E402

CONTRACT_EXAMPLE = {
    "door": True,
    "plug": True,
    "volt": 5.02,
    "curr": 340.5,
    "pwr": 1709.3,
    "energy": 0.4125,
    "temp": 26.5,
    "overTemp": False,
    "overCurrent": False,
    "eStop": False,
    "charging": True,
}

if __name__ == "__main__":
    rng = random.Random(1)
    jittered = [
        dict(
            CONTRACT_EXAMPLE,
            volt=round(5.02 + rng.gauss(0, 0.012), 3),
            curr=round(340.5 + rng.gauss(0, 3), 1),
            temp=round(26.5 + rng.gauss(0, 0.05), 4),
        )
        for _ in range(30)
    ]
    print(
        "== contract example row, repeated with sensor noise (energy=0.4125 kWh is implausible "
        "for this pack, so SoC falls back to the assumed default; see README) =="
    )
    print(json.dumps(predict(jittered), indent=2))
    for name, win in example_windows().items():
        print(
            f"\n== {name} ==  (last sample: temp={win[-1]['temp']}, curr={win[-1]['curr']}, "
            f"volt={win[-1]['volt']})"
        )
        print(json.dumps(predict(win), indent=2))
