import argparse
import json
import random
import time
from datetime import datetime, timezone

# --- Tank settings ---
CAPACITY_L = 100.0      # tank holds 100 litres
PUMP_RATE_LPM = 8.0     # pump drains 8 litres per minute when ON
PUMP_ON_ABOVE = 70.0    # pump switches ON above 70 %
PUMP_OFF_BELOW = 30.0   # pump switches OFF below 30 %


def inflow_for(scenario, sim_time_s):
    """How much water is coming in (litres per minute)."""
    base = 5.0
    # In the 'abnormal' scenario, inflow jumps to 15 L/min
    # from 60 s to 180 s of simulated time.
    if scenario == "abnormal" and 60 <= sim_time_s < 180:
        base = 15.0
    # Add a little random noise so the data looks like a real sensor
    return max(0.0, base + random.gauss(0, 0.3))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=["normal", "abnormal"], default="normal")
    parser.add_argument("--speed", type=float, default=1.0,
                        help="simulated seconds per real second (e.g. 5 = 5x faster)")
    args = parser.parse_args()

    level_pct = 50.0
    pump_on = False
    sim_time_s = 0.0

    while True:
        inflow = inflow_for(args.scenario, sim_time_s)

        # Pump logic: switch on when high, off when low
        if level_pct > PUMP_ON_ABOVE:
            pump_on = True
        elif level_pct < PUMP_OFF_BELOW:
            pump_on = False

        outflow = max(0.0, (PUMP_RATE_LPM + random.gauss(0, 0.2)) if pump_on else 0.0)

        # Update the water level: litres in minus litres out, converted to %
        dt = args.speed
        level_pct += (inflow - outflow) * (dt / 60.0) / CAPACITY_L * 100.0
        level_pct = min(100.0, max(0.0, level_pct))

        message = {
            "asset_id": "tank_01",
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "level_pct": round(level_pct + random.gauss(0, 0.1), 2),
            "inflow_lpm": round(inflow, 2),
            "outflow_lpm": round(outflow, 2),
            "pump_on": pump_on,
        }
        print(json.dumps(message))

        sim_time_s += dt
        time.sleep(1)


if __name__ == "__main__":
    main()