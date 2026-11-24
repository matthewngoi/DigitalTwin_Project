import argparse
import json
import random
import time
from datetime import datetime, timezone

import twin_model as model

TOPIC = "twin/tank_01/state"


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
    parser = argparse.ArgumentParser(description="Aquarium + filter + pump simulator")
    parser.add_argument("--scenario", choices=model.SCENARIOS, default="normal",
                        help="normal, overflow_surge, underflow_clog or overflow_ramp")
    parser.add_argument("--speed", type=int, default=1,
                        help="simulated seconds per real second (1 = real time, 10 = ten times faster)")
    parser.add_argument("--mqtt", action="store_true", help="publish to the MQTT broker")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=1883)
    args = parser.parse_args()
    if args.speed < 1:
        raise SystemExit("--speed must be 1 or more")

    client = connect_mqtt(args.host, args.port) if args.mqtt else None

    rng = random.Random()
    cfg = model.demo_config(args.scenario)
    state = model.initial_state(cfg)
    sim_time = 0

    try:
        while True:
            for _ in range(args.speed):          # run several model seconds per real second
                reading = model.step(state, cfg, sim_time, rng)
                sim_time += 1
            message = {
                "asset_id": "tank_01",
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                **reading,
            }
            payload = json.dumps(message)
            print(payload)
            if client is not None:
                client.publish(TOPIC, payload, qos=0)
            time.sleep(1)
    except KeyboardInterrupt:
        print("Simulator stopped.")
    finally:
        if client is not None:
            client.loop_stop()
            client.disconnect()


if __name__ == "__main__":
    main()
