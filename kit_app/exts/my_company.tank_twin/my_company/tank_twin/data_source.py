"""Data sources for the tank twin: a fake generator and a real MQTT client.

Both run their work in a background thread and only store the latest message.
The Kit update loop reads it with snapshot(). Nothing here touches USD or UI.
"""
import math
import threading
import time
from datetime import datetime, timezone

from .state_parser import parse_ai, parse_state


def _utc_now_str():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class _BaseSource:
    name = "?"

    def __init__(self):
        self._lock = threading.Lock()
        self._state = None
        self._ai = None
        self._seq = 0
        self._last_rx = 0.0
        self._ai_rx = 0.0
        self._rejected = 0
        self._connected = False

    def snapshot(self):
        with self._lock:
            return {
                "state": self._state,
                "ai": self._ai,
                "seq": self._seq,
                "last_rx": self._last_rx,
                "ai_rx": self._ai_rx,
                "rejected": self._rejected,
                "connected": self._connected,
            }

    def stop(self):
        pass


class FakeSource(_BaseSource):
    """Generates a slow sine-wave tank so the panel can be tested offline."""

    name = "FAKE"

    def __init__(self):
        super().__init__()
        self.paused = False  # set True to simulate a stream interruption
        self._connected = True
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    @staticmethod
    def _level(t):
        return 50.0 + 45.0 * math.sin(2 * math.pi * t / 300.0)

    def _run(self):
        t0 = time.monotonic()
        while not self._stop.is_set():
            if not self.paused:
                t = time.monotonic() - t0
                level = self._level(t)
                inflow = max(0.0, min(20.0, 8.0 + 6.0 * math.cos(2 * math.pi * t / 300.0)))
                predicted = self._level(t + 60.0)
                if predicted >= 90.0:
                    warning = "overflow_risk"
                elif predicted <= 10.0:
                    warning = "low_level_risk"
                else:
                    warning = "none"
                ts = _utc_now_str()
                
                aquarium = max(0.0, min(100.0, 75.0 - 0.3 * (level - 50.0)))
                turbidity = max(0.0, min(100.0, (50.0 - level) * 2.0))
                state = {
                    "asset_id": "tank_01", "timestamp": ts,
                    "level_pct": round(level, 1), "inflow_lpm": round(inflow, 1),
                    "outflow_lpm": 8.0, "pump_on": inflow > 8.0,
                    "aquarium_level_pct": round(aquarium, 1),
                    "turbidity_pct": round(turbidity, 1),
                }
                ai = {
                    "asset_id": "tank_01", "timestamp": ts,
                    "predicted_level_pct": round(predicted, 1),
                    "horizon_s": 60, "warning": warning,
                }
                now = time.monotonic()
                with self._lock:
                    self._state, self._ai = state, ai
                    self._seq += 1
                    self._last_rx = self._ai_rx = now
            self._stop.wait(1.0)

    def stop(self):
        self._stop.set()


class MqttSource(_BaseSource):
    """Subscribes to twin/tank_01/state and twin/tank_01/ai."""

    def __init__(self, host, port=1883):
        super().__init__()
        import paho.mqtt.client as mqtt  # ImportError if paho is not installed

        self.name = "MQTT " + host
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._client.reconnect_delay_set(1, 5)
        self._client.connect_async(host, port, keepalive=10)
        self._client.loop_start()

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        client.subscribe([("twin/tank_01/state", 0), ("twin/tank_01/ai", 0)])
        with self._lock:
            self._connected = True

    def _on_disconnect(self, client, userdata, flags, reason_code=None, properties=None):
        with self._lock:
            self._connected = False

    def _on_message(self, client, userdata, msg):
        try:
            if msg.topic.endswith("/state"):
                s = parse_state(msg.payload)
                with self._lock:
                    if s is None:
                        self._rejected += 1
                    else:
                        self._state = s
                        self._seq += 1
                        self._last_rx = time.monotonic()
            elif msg.topic.endswith("/ai"):
                a = parse_ai(msg.payload)
                with self._lock:
                    if a is None:
                        self._rejected += 1
                    else:
                        self._ai = a
                        self._ai_rx = time.monotonic()
        except Exception:
            pass  # never let a callback crash the client thread

    def stop(self):
        try:
            self._client.loop_stop()
            self._client.disconnect()
        except Exception:
            pass