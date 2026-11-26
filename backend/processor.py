import json
import math
import os
import sqlite3
import threading
from collections import deque
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import joblib
import pandas as pd
import paho.mqtt.client as mqtt

HERE = os.path.dirname(os.path.abspath(__file__))

# --- Settings (can be overridden with environment variables, e.g. in Docker) ---
MQTT_HOST = os.environ.get("MQTT_HOST", "localhost")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
HTTP_PORT = int(os.environ.get("HTTP_PORT", "8000"))
DB_PATH = os.environ.get("DB_PATH", os.path.join(HERE, "data", "twin.db"))
MODEL_PATH = os.environ.get("MODEL_PATH", os.path.join(HERE, "model", "level_model.joblib"))

STATE_TOPIC = "twin/tank_01/state"
AI_TOPIC = "twin/tank_01/ai"
ASSET_ID = "tank_01"
HORIZON_S = 60
WINDOW = 30           # number of readings the model needs
MAX_GAP_S = 5         # a longer gap in the stream restarts the window
OVERFLOW_AT = 85.0    # predicted filter level at or above this -> overflow_risk
LOW_AT = 10.0         # predicted filter level at or below this -> low_level_risk
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

REQUIRED = ["asset_id", "timestamp", "level_pct", "inflow_lpm", "outflow_lpm", "pump_on",
            "aquarium_level_pct", "turbidity_pct"]
# Valid ranges from the state dictionary
RANGES = {"level_pct": (0, 100), "inflow_lpm": (0, 20), "outflow_lpm": (0, 20),
          "aquarium_level_pct": (0, 100), "turbidity_pct": (0, 100)}

# Shared state of the processing service (only the MQTT thread changes it)
STATE = {"model": None, "buffer": deque(maxlen=WINDOW), "last_time": None}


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
        level_pct REAL, inflow_lpm REAL, outflow_lpm REAL, pump_on INTEGER,
        aquarium_level_pct REAL, turbidity_pct REAL)""")
    db_run("""CREATE TABLE IF NOT EXISTS ai_outputs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        asset_id TEXT, timestamp TEXT,
        predicted_level_pct REAL, horizon_s INTEGER, warning TEXT, source TEXT)""")
    # Indexes make the time-window queries of /history and /stats fast as the data grows
    db_run("CREATE INDEX IF NOT EXISTS idx_readings_timestamp ON readings(timestamp)")
    db_run("CREATE INDEX IF NOT EXISTS idx_ai_outputs_timestamp ON ai_outputs(timestamp)")


# ---------- Validation ----------
def validate(raw):
    """Return (message, None) if valid, or (None, reason) if not."""
    try:
        msg = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, "not valid JSON"
    if not isinstance(msg, dict):
        return None, "not a JSON object"
    for field in REQUIRED:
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


def parse_time(text):
    return datetime.strptime(text, TIME_FORMAT).replace(tzinfo=timezone.utc)


# ---------- Prediction ----------
def load_model():
    try:
        bundle = joblib.load(MODEL_PATH)
        STATE["model"] = bundle
        STATE["buffer"] = deque(maxlen=bundle.get("window", WINDOW))
        print(f"Loaded model from {MODEL_PATH}")
    except Exception as err:
        STATE["model"] = None
        print(f"WARNING: could not load the model ({err}). Predictions will repeat the current level.")


def predict(msg):
    """Predict the filter level HORIZON_S seconds ahead. Returns (value, source)."""
    bundle = STATE["model"]
    buf = STATE["buffer"]
    if bundle is None:
        return msg["level_pct"], "persistence"
    if len(buf) < buf.maxlen:
        return msg["level_pct"], "persistence_warmup"     # not enough readings yet
    n = len(buf)
    levels = [m["level_pct"] for m in buf]
    row = {
        "level_now": levels[-1],
        "level_change_10s": levels[-1] - levels[-11],
        "level_change_30s": levels[-1] - levels[0],
        "inflow_mean_30s": sum(m["inflow_lpm"] for m in buf) / n,
        "outflow_mean_30s": sum(m["outflow_lpm"] for m in buf) / n,
        "pump_now": int(buf[-1]["pump_on"]),
        "pump_fraction_30s": sum(int(m["pump_on"]) for m in buf) / n,
    }
    frame = pd.DataFrame([row], columns=bundle["features"])
    value = float(bundle["model"].predict(frame)[0])
    return min(100.0, max(0.0, value)), "model"


def warning_for(predicted):
    if predicted >= OVERFLOW_AT:
        return "overflow_risk"
    if predicted <= LOW_AT:
        return "low_level_risk"
    return "none"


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

        # A gap or a jump back in time restarts the 30-reading window
        ts = parse_time(msg["timestamp"])
        last = STATE["last_time"]
        if last is not None and not (0 <= (ts - last).total_seconds() <= MAX_GAP_S):
            STATE["buffer"].clear()
            print("Gap in the stream: restarting the reading window")
        STATE["last_time"] = ts
        STATE["buffer"].append(msg)

        db_run("INSERT INTO readings (asset_id, timestamp, level_pct, inflow_lpm, outflow_lpm, "
               "pump_on, aquarium_level_pct, turbidity_pct) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
               (msg["asset_id"], msg["timestamp"], msg["level_pct"], msg["inflow_lpm"],
                msg["outflow_lpm"], int(msg["pump_on"]), msg["aquarium_level_pct"],
                msg["turbidity_pct"]))

        predicted, source = predict(msg)
        warning = warning_for(predicted)
        ai = {"asset_id": ASSET_ID, "timestamp": msg["timestamp"],
              "predicted_level_pct": round(predicted, 2), "horizon_s": HORIZON_S, "warning": warning}
        db_run("INSERT INTO ai_outputs (asset_id, timestamp, predicted_level_pct, horizon_s, "
               "warning, source) VALUES (?, ?, ?, ?, ?, ?)",
               (ai["asset_id"], ai["timestamp"], ai["predicted_level_pct"], HORIZON_S, warning, source))
        client.publish(AI_TOPIC, json.dumps(ai), qos=0)
        print(f"OK  filter={msg['level_pct']}  aquarium={msg['aquarium_level_pct']}  "
              f"turbidity={msg['turbidity_pct']}  predicted={ai['predicted_level_pct']}  "
              f"warning={warning}  ({source})")
    except Exception as err:   # never let one bad message stop the service
        print(f"ERROR while handling a message: {err}")


# ---------- HTTP endpoints ----------
def parse_minutes(query):
    try:
        minutes = float(parse_qs(query).get("minutes", ["10"])[0])
    except ValueError:
        return None
    return minutes if (math.isfinite(minutes) and 0 < minutes <= 1440) else None


def history(minutes):
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime(TIME_FORMAT)
    rows = db_run(
        "SELECT r.timestamp, r.level_pct, r.inflow_lpm, r.outflow_lpm, r.pump_on, "
        "r.aquarium_level_pct, r.turbidity_pct, a.predicted_level_pct, a.horizon_s, a.warning "
        "FROM readings r LEFT JOIN ai_outputs a ON a.timestamp = r.timestamp "
        "WHERE r.timestamp >= ? ORDER BY r.timestamp", (cutoff,))
    return [{"timestamp": r[0], "level_pct": r[1], "inflow_lpm": r[2], "outflow_lpm": r[3],
             "pump_on": bool(r[4]), "aquarium_level_pct": r[5], "turbidity_pct": r[6],
             "predicted_level_pct": r[7], "horizon_s": r[8], "warning": r[9]} for r in rows]


def stats(minutes):
    """Aggregates over the last `minutes` of stored data."""
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(minutes=minutes)).strftime(TIME_FORMAT)
    cutoff_60s = (now - timedelta(seconds=60)).strftime(TIME_FORMAT)
    count, mean_level, max_level, max_turb, min_aq = db_run(
        "SELECT COUNT(*), AVG(level_pct), MAX(level_pct), MAX(turbidity_pct), MIN(aquarium_level_pct) "
        "FROM readings WHERE timestamp >= ?", (cutoff,))[0]
    rolling = db_run("SELECT AVG(level_pct) FROM readings WHERE timestamp >= ?", (cutoff_60s,))[0][0]
    alarms = db_run("SELECT COUNT(*) FROM ai_outputs WHERE warning != 'none' AND timestamp >= ?",
                    (cutoff,))[0][0]

    def rnd(value):
        return None if value is None else round(value, 2)

    return {"window_minutes": minutes, "readings": count,
            "filter_level_rolling_mean_60s_pct": rnd(rolling),
            "filter_level_mean_pct": rnd(mean_level), "filter_level_max_pct": rnd(max_level),
            "turbidity_max_pct": rnd(max_turb), "aquarium_level_min_pct": rnd(min_aq),
            "alarm_count": alarms}


class ApiHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        if url.path not in ("/history", "/stats"):
            self.send_error(404, "Use /history?minutes=10 or /stats?minutes=10")
            return
        minutes = parse_minutes(url.query)
        if minutes is None:
            self.send_error(400, "minutes must be a number between 0 and 1440")
            return
        payload = history(minutes) if url.path == "/history" else stats(minutes)
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass   # keep the console quiet


def main():
    init_db()
    load_model()
    server = ThreadingHTTPServer(("0.0.0.0", HTTP_PORT), ApiHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"History: http://localhost:{HTTP_PORT}/history?minutes=10   "
          f"Aggregates: http://localhost:{HTTP_PORT}/stats?minutes=10")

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
