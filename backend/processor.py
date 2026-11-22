import json
import math
import os
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import paho.mqtt.client as mqtt

# --- Settings (can be overridden with environment variables later, e.g. in Docker) ---
MQTT_HOST = os.environ.get("MQTT_HOST", "localhost")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
HTTP_PORT = int(os.environ.get("HTTP_PORT", "8000"))
DB_PATH = os.environ.get(
    "DB_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "twin.db"),
)

STATE_TOPIC = "twin/tank_01/state"
AI_TOPIC = "twin/tank_01/ai"
ASSET_ID = "tank_01"
HORIZON_S = 60
OVERFLOW_AT = 85.0   # predicted level at or above this -> overflow_risk
LOW_AT = 10.0        # predicted level at or below this -> low_level_risk
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

# Valid ranges from the state dictionary
RANGES = {"level_pct": (0, 100), "inflow_lpm": (0, 20), "outflow_lpm": (0, 20)}


# ---------- Database ----------
def db_run(sql, params=()):
    """Open the database, run one statement, save it, close it."""
    with closing(sqlite3.connect(DB_PATH)) as conn:
        with conn:
            return conn.execute(sql, params).fetchall()


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    db_run("""CREATE TABLE IF NOT EXISTS readings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id TEXT, timestamp TEXT,
        level_pct REAL, inflow_lpm REAL, outflow_lpm REAL, pump_on INTEGER)""")
    db_run("""CREATE TABLE IF NOT EXISTS ai_outputs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id TEXT, timestamp TEXT,
        predicted_level_pct REAL, horizon_s INTEGER, warning TEXT)""")


# ---------- Validation ----------
def validate(raw):
    """Return (message, None) if valid, or (None, reason) if not."""
    try:
        msg = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, "not valid JSON"
    if not isinstance(msg, dict):
        return None, "not a JSON object"
    for field in ("asset_id", "timestamp", "level_pct", "inflow_lpm", "outflow_lpm", "pump_on"):
        if field not in msg:
            return None, f"missing field: {field}"
    if msg["asset_id"] != ASSET_ID:
        return None, "wrong asset_id"
    try:
        datetime.strptime(msg["timestamp"], TIME_FORMAT)
    except (TypeError, ValueError):
        return None, "bad timestamp (expected UTC like 2026-11-22T10:00:00Z)"
    for field, (low, high) in RANGES.items():
        value = msg[field]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None, f"{field} is not a number"
        if not (low <= value <= high):
            return None, f"{field} out of range ({low} to {high})"
    if not isinstance(msg["pump_on"], bool):
        return None, "pump_on is not true or false"
    return msg, None


# ---------- Prediction (PLACEHOLDER: replaced by the trained model later) ----------
def predict(msg):
    predicted = msg["level_pct"]   # persistence: the future level equals the current level
    if predicted >= OVERFLOW_AT:
        warning = "overflow_risk"
    elif predicted <= LOW_AT:
        warning = "low_level_risk"
    else:
        warning = "none"
    return predicted, warning


# ---------- MQTT ----------
def on_connect(client, userdata, flags, reason_code, properties):
    print(f"Connected to broker (code: {reason_code}). Listening on {STATE_TOPIC}")
    client.subscribe(STATE_TOPIC)


def on_message(client, userdata, message):
    try:
        msg, error = validate(message.payload)
        if error:
            print(f"REJECTED: {error} | payload: {message.payload[:80]!r}")
            return
        db_run("INSERT INTO readings (asset_id, timestamp, level_pct, inflow_lpm, outflow_lpm, pump_on) "
               "VALUES (?, ?, ?, ?, ?, ?)",
               (msg["asset_id"], msg["timestamp"], msg["level_pct"], msg["inflow_lpm"],
                msg["outflow_lpm"], int(msg["pump_on"])))
        predicted, warning = predict(msg)
        ai = {"asset_id": ASSET_ID, "timestamp": msg["timestamp"],
              "predicted_level_pct": round(predicted, 2), "horizon_s": HORIZON_S, "warning": warning}
        db_run("INSERT INTO ai_outputs (asset_id, timestamp, predicted_level_pct, horizon_s, warning) "
               "VALUES (?, ?, ?, ?, ?)",
               (ai["asset_id"], ai["timestamp"], ai["predicted_level_pct"], HORIZON_S, warning))
        client.publish(AI_TOPIC, json.dumps(ai), qos=0)
        print(f"OK  level={msg['level_pct']}  predicted={ai['predicted_level_pct']}  warning={warning}")
    except Exception as err:   # never let one bad message stop the service
        print(f"ERROR while handling a message: {err}")


# ---------- HTTP history endpoint ----------
class HistoryHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        if url.path != "/history":
            self.send_error(404, "Use /history?minutes=10")
            return
        try:
            minutes = float(parse_qs(url.query).get("minutes", ["10"])[0])
        except ValueError:
            minutes = float("nan")
        if not (math.isfinite(minutes) and 0 < minutes <= 1440):
            self.send_error(400, "minutes must be a number between 0 and 1440")
            return
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime(TIME_FORMAT)
        rows = db_run(
            "SELECT r.timestamp, r.level_pct, r.inflow_lpm, r.outflow_lpm, r.pump_on, "
            "a.predicted_level_pct, a.horizon_s, a.warning "
            "FROM readings r LEFT JOIN ai_outputs a ON a.timestamp = r.timestamp "
            "WHERE r.timestamp >= ? ORDER BY r.timestamp", (cutoff,))
        records = [{"timestamp": r[0], "level_pct": r[1], "inflow_lpm": r[2], "outflow_lpm": r[3],
                    "pump_on": bool(r[4]), "predicted_level_pct": r[5], "horizon_s": r[6],
                    "warning": r[7]} for r in rows]
        body = json.dumps(records).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass   # keep the console quiet


def main():
    init_db()
    server = ThreadingHTTPServer(("0.0.0.0", HTTP_PORT), HistoryHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"History endpoint: http://localhost:{HTTP_PORT}/history?minutes=10")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="tank_processor")
    client.on_connect = on_connect
    client.on_message = on_message
    try:
        client.connect(MQTT_HOST, MQTT_PORT)
    except OSError as err:
        raise SystemExit(f"Could not reach the MQTT broker at {MQTT_HOST}:{MQTT_PORT} ({err}). "
                         "Is Docker running? Try: docker compose up -d")
    try:
        client.loop_forever()
    except KeyboardInterrupt:
        print("Processor stopped.")
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()