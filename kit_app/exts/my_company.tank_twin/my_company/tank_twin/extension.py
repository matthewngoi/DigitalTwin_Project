import csv
import os
import time
import json
import threading
import urllib.request
from collections import deque

import omni.ext
import omni.kit.app
import omni.usd

from .data_source import FakeSource, MqttSource
from .scene_mapper import SceneMapper
from .state_parser import delay_seconds
from .ui_panel import HistoryPanel, TankPanel

STALE_AFTER_S = 3.0     # no state message for this long -> STALE
AI_STALE_AFTER_S = 5.0  # AI output older than this is not shown as current

# realpath resolves the junction, so these point into the Git repo.
_HERE = os.path.dirname(os.path.realpath(__file__))
KIT_APP_DIR = os.path.abspath(os.path.join(_HERE, "..", "..", "..", ".."))
SCENE_PATH = os.path.join(KIT_APP_DIR, "assets", "tank_scene_v3.usda")
DELAY_LOG = os.path.join(KIT_APP_DIR, "logs", "delay_log.csv")
HISTORY_URL = "http://localhost:8000/history?minutes=10"


class MyExtension(omni.ext.IExt):
    def on_startup(self, ext_id):
        self._source = None
        self._last_seq = -1
        self._last_live = None
        self._levels = deque(maxlen=60)
        self._delays = deque(maxlen=300)
        self._mapper = SceneMapper()
        self._panel = TankPanel(
            on_fake=self._start_fake,
            on_mqtt=self._start_mqtt,
            on_pause=self._toggle_pause,
            on_open_scene=self._open_scene,
        )
        self._hist_lock = threading.Lock()
        self._hist_result = None
        self._hist_panel = HistoryPanel(self._load_history)
        self._start_fake()
        self._sub = (
            omni.kit.app.get_app()
            .get_update_event_stream()
            .create_subscription_to_pop(self._on_update, name="tank_twin_update")
        )

    def on_shutdown(self):
        self._sub = None
        self._stop_source()
        if self._panel is not None:
            self._panel.destroy()
            self._panel = None
        if self._hist_panel is not None:
            self._hist_panel.destroy()
            self._hist_panel = None

    # ---- source management -------------------------------------------------
    def _stop_source(self):
        if self._source is not None:
            self._source.stop()
            self._source = None

    def _reset_history(self):
        self._last_seq = -1
        self._last_live = None
        self._levels.clear()
        self._delays.clear()

    def _start_fake(self):
        self._stop_source()
        self._reset_history()
        self._source = FakeSource()

    def _start_mqtt(self, host):
        self._stop_source()
        self._reset_history()
        try:
            self._source = MqttSource(host or "127.0.0.1")
        except Exception as e:  # e.g. paho missing
            self._panel.show_error("MQTT failed: {}".format(e))
            self._source = FakeSource()

    def _toggle_pause(self):
        if isinstance(self._source, FakeSource):
            self._source.paused = not self._source.paused

    def _open_scene(self):
        try:
            omni.usd.get_context().open_stage(SCENE_PATH)
        except Exception as e:
            print("[tank_twin] could not open scene:", e, SCENE_PATH)

    # ---- delay measurement ---------------------------------------------------
    def _load_history(self):
        threading.Thread(target=self._fetch_history, daemon=True).start()

    def _fetch_history(self):
        try:
            with urllib.request.urlopen(HISTORY_URL, timeout=5) as r:
                result = ("ok", json.loads(r.read().decode("utf-8")))
        except Exception as e:
            result = ("error", str(e))
        with self._hist_lock:
            self._hist_result = result
    
    def _record_delay(self, state):
        try:
            d = delay_seconds(state["timestamp"])
        except Exception:
            return
        self._delays.append(d)
        try:
            os.makedirs(os.path.dirname(DELAY_LOG), exist_ok=True)
            new = not os.path.exists(DELAY_LOG)
            with open(DELAY_LOG, "a", newline="") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["msg_timestamp", "display_delay_s"])
                w.writerow([state["timestamp"], "{:.3f}".format(d)])
        except Exception:
            pass

    # ---- the update loop (runs on the UI thread, every frame) -----------------
    def _on_update(self, _event):
        with self._hist_lock:
            res, self._hist_result = self._hist_result, None
        if res is not None:
            self._hist_panel.show(res)
        if self._source is None:
            return
        snap = self._source.snapshot()
        now = time.monotonic()
        state = snap["state"]
        live = state is not None and (now - snap["last_rx"]) <= STALE_AFTER_S

        new_data = False
        if state is not None and snap["seq"] != self._last_seq:
            self._last_seq = snap["seq"]
            self._levels.append(state["level_pct"])
            self._record_delay(state)
            new_data = True

        scene_ok = self._mapper.apply(state, live)

        if new_data or live != self._last_live:
            self._last_live = live
            d = list(self._delays)
            self._panel.update({
                "state": state,
                "ai": snap["ai"],
                "ai_fresh": (now - snap["ai_rx"]) <= AI_STALE_AFTER_S,
                "live": live,
                "levels": self._levels,
                "delay_last": d[-1] if d else None,
                "delay_mean": sum(d) / len(d) if d else None,
                "delay_max": max(d) if d else None,
                "scene_ok": scene_ok,
                "source_name": self._source.name,
                "rejected": snap["rejected"],
            })