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

TOPIC = "twin/tank_01/state"


def inflow_for(scenario, sim_time_s):
    """How much water is coming in (litres per minute)."""
    base = 5.0
    if scenario == "abnormal" and 60 <= sim_time_s < 300:
        base = 15.0
    return max(0.0, base + random.gauss(0, 0.3))


def connect_mqtt(host, port):
    import paho.mqtt.client as mqtt
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="tank_simulator")
    try:
        client.connect(host, port)
    except OSError as err:
        raise SystemExit(f"Could not reach the MQTT broker at {host}:{port} ({err}). "
                         "Is Docker running? Try: docker compose up -d")
    client.loop_start()
    return client


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=["normal", "abnormal"], default="normal")
    parser.add_argument("--speed", type=float, default=1.0,
                        help="simulated seconds per real second (e.g. 5 = 5x faster)")
    parser.add_argument("--mqtt", action="store_true", help="publish to the MQTT broker")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=1883)
    args = parser.parse_args()

    client = connect_mqtt(args.host, args.port) if args.mqtt else None

    level_pct = 50.0
    pump_on = False
    sim_time_s = 0.0

    try:
        while True:
            inflow = inflow_for(args.scenario, sim_time_s)

            if level_pct > PUMP_ON_ABOVE:
                pump_on = True
            elif level_pct < PUMP_OFF_BELOW:
                pump_on = False

            outflow = max(0.0, (PUMP_RATE_LPM + random.gauss(0, 0.2)) if pump_on else 0.0)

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
            payload = json.dumps(message)
            print(payload)
            if client is not None:
                client.publish(TOPIC, payload, qos=0)

            sim_time_s += dt
            time.sleep(1)
    except KeyboardInterrupt:
        print("Simulator stopped.")
    finally:
        if client is not None:
            client.loop_stop()
            client.disconnect()


if __name__ == "__main__":
    main()