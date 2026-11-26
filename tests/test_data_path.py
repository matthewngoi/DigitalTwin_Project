import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

import processor as p
import twin_model as m

import random


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


class FakeClient:
    """Stands in for the MQTT client and remembers what the service publishes."""
    def __init__(self):
        self.published = []

    def publish(self, topic, payload, qos=0):
        self.published.append((topic, json.loads(payload)))


class FakeMessage:
    def __init__(self, payload):
        self.payload = payload


def readings(scenario, seconds, seed=1, end=None):
    """Simulated state messages (as the simulator would publish them), ending at `end`."""
    end = end or datetime.now(timezone.utc)
    cfg = m.demo_config(scenario)
    rng = random.Random(seed)
    state = m.initial_state(cfg)
    out = []
    for t in range(seconds):
        stamp = (end - timedelta(seconds=seconds - 1 - t)).strftime(p.TIME_FORMAT)
        out.append({"asset_id": "tank_01", "timestamp": stamp, **m.step(state, cfg, t, rng)})
    return out


class DataPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p.DB_PATH = os.path.join(self.tmp.name, "test.db")
        self.restart_service()
        self.client = FakeClient()

    def restart_service(self):
        """Simulates starting the processing service: new state, tables created if missing, model loaded."""
        p.STATE["last_time"] = None
        with quiet():
            p.init_db()
            p.load_model()

    def feed(self, messages):
        for msg in messages:
            payload = msg if isinstance(msg, bytes) else json.dumps(msg).encode("utf-8")
            with quiet():
                p.on_message(self.client, None, FakeMessage(payload))

    def count(self, table):
        return p.db_run(f"SELECT COUNT(*) FROM {table}")[0][0]

    def start_server(self):
        server = p.ThreadingHTTPServer(("127.0.0.1", 0), p.ApiHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}"

    def test_valid_messages_are_stored_and_answered(self):
        """T-INT-01: every valid state message is stored and answered with one AI message on the AI topic."""
        self.feed(readings("normal", 60))
        self.assertEqual(self.count("readings"), 60)
        self.assertEqual(self.count("ai_outputs"), 60)
        self.assertEqual(len(self.client.published), 60)
        for topic, ai in self.client.published:
            self.assertEqual(topic, p.AI_TOPIC)
            self.assertEqual(set(ai), {"asset_id", "timestamp", "predicted_level_pct", "horizon_s", "warning"})
            self.assertTrue(0 <= ai["predicted_level_pct"] <= 100)
            self.assertIn(ai["warning"], {"none", "overflow_risk", "low_level_risk"})

    def test_first_29_predictions_are_warm_up_then_model(self):
        """T-INT-02: the first 29 predictions are warm-up (current level), then the trained model is used."""
        self.feed(readings("normal", 40))
        sources = [row[0] for row in p.db_run("SELECT source FROM ai_outputs ORDER BY id")]
        self.assertEqual(sources[:29], ["persistence_warmup"] * 29)
        self.assertEqual(set(sources[29:]), {"model"})

    def test_invalid_messages_are_rejected_and_service_keeps_running(self):
        """T-INT-03: malformed and out-of-range messages are not stored, and later valid messages still work."""
        good = readings("normal", 3)
        bad_range = {**good[0], "level_pct": 150}
        self.feed([good[0], b"hello", bad_range, b"\xff\xfe", {"asset_id": "tank_01"}, good[1], good[2]])
        self.assertEqual(self.count("readings"), 3)
        self.assertEqual(len(self.client.published), 3)

    def test_overflow_scenario_raises_overflow_warning(self):
        """T-INT-04: during a drain surge the service publishes overflow_risk warnings; a normal run publishes none."""
        self.feed(readings("overflow_surge", 240))
        warnings = {ai["warning"] for _, ai in self.client.published}
        self.assertIn("overflow_risk", warnings)
        normal_client = FakeClient()
        self.client = normal_client
        self.restart_service()
        p.db_run("DELETE FROM readings")
        p.db_run("DELETE FROM ai_outputs")
        self.feed(readings("normal", 240, seed=2))
        self.assertEqual({ai["warning"] for _, ai in normal_client.published} & {"overflow_risk", "low_level_risk"}, set())

    def test_underflow_scenario_raises_low_level_warning(self):
        """T-INT-05: during an intake clog the service publishes low_level_risk warnings."""
        self.feed(readings("underflow_clog", 400))
        self.assertIn("low_level_risk", {ai["warning"] for _, ai in self.client.published})

    def test_gap_in_stream_restarts_the_window(self):
        """T-INT-06: after a gap of more than 5 s the 30-reading window restarts (warm-up predictions again) and nothing crashes."""
        now = datetime.now(timezone.utc)
        before = readings("normal", 40, end=now - timedelta(seconds=60))
        after = readings("normal", 3, seed=2, end=now)
        self.feed(before + after)
        sources = [row[0] for row in p.db_run("SELECT source FROM ai_outputs ORDER BY id")]
        self.assertEqual(sources[-3:], ["persistence_warmup"] * 3)
        self.assertEqual(self.count("readings"), 43)

    def test_history_endpoint_returns_stored_records(self):
        """T-INT-07: /history returns the stored readings with the AI fields; bad parameters give 400 and unknown paths 404."""
        self.feed(readings("overflow_surge", 100))
        base = self.start_server()
        history = json.load(urllib.request.urlopen(base + "/history?minutes=10"))
        self.assertEqual(len(history), 100)
        self.assertEqual(set(history[-1]), {"timestamp", "level_pct", "inflow_lpm", "outflow_lpm", "pump_on",
                                            "aquarium_level_pct", "turbidity_pct", "predicted_level_pct",
                                            "horizon_s", "warning"})
        self.assertEqual([r["timestamp"] for r in history], sorted(r["timestamp"] for r in history))
        for path, code in (("/history?minutes=abc", 400), ("/history?minutes=-5", 400),
                           ("/stats?minutes=0", 400), ("/nothing", 404)):
            with self.subTest(path=path):
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(base + path)
                self.assertEqual(caught.exception.code, code)

    def test_stats_endpoint_computes_aggregates(self):
        """T-INT-08: /stats returns the aggregates (count, maximum, rolling mean, alarm count) matching the stored data."""
        sent = readings("overflow_surge", 150)
        self.feed(sent)
        stats = json.load(urllib.request.urlopen(self.start_server() + "/stats?minutes=10"))
        self.assertEqual(stats["readings"], 150)
        self.assertEqual(stats["filter_level_max_pct"], max(r["level_pct"] for r in sent))
        self.assertEqual(stats["alarm_count"], sum(ai["warning"] != "none" for _, ai in self.client.published))
        self.assertIsNotNone(stats["filter_level_rolling_mean_60s_pct"])
        self.assertEqual(stats["turbidity_max_pct"], max(r["turbidity_pct"] for r in sent))

    def test_data_survives_a_service_restart(self):
        """T-INT-09: after the service restarts the stored history is still available and new data is appended."""
        self.feed(readings("normal", 50))
        self.restart_service()
        base = self.start_server()
        self.assertEqual(len(json.load(urllib.request.urlopen(base + "/history?minutes=10"))), 50)
        self.feed(readings("normal", 5, seed=9))
        self.assertEqual(self.count("readings"), 55)
        self.assertEqual(p.db_run("SELECT source FROM ai_outputs ORDER BY id DESC LIMIT 1")[0][0], "persistence_warmup")
