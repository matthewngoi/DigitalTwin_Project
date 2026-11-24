import contextlib
import io
import unittest

import pandas as pd

import generate_dataset as g
import processor as p
import train_model as t


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


def as_message(row):
    return {"asset_id": "tank_01", "timestamp": "2026-11-24T10:00:00Z", "level_pct": row[3],
            "inflow_lpm": row[4], "outflow_lpm": row[5], "pump_on": bool(row[6]),
            "aquarium_level_pct": row[7], "turbidity_pct": row[8]}


class PredictionTests(unittest.TestCase):
    def setUp(self):
        with quiet():
            p.load_model()

    def test_warning_thresholds(self):
        """T-AI-01: warnings switch exactly at the thresholds (85 percent overflow, 10 percent low level)."""
        self.assertEqual(p.warning_for(84.99), "none")
        self.assertEqual(p.warning_for(85.0), "overflow_risk")
        self.assertEqual(p.warning_for(100.0), "overflow_risk")
        self.assertEqual(p.warning_for(10.0), "low_level_risk")
        self.assertEqual(p.warning_for(10.01), "none")
        self.assertEqual(p.warning_for(0.0), "low_level_risk")

    def test_warm_up_uses_the_current_level(self):
        """T-AI-02: with fewer than 30 readings the prediction repeats the current level and is marked as warm-up."""
        rows = g.simulate_run(1, "normal", seed=3)[:10]
        for row in rows:
            msg = as_message(row)
            p.STATE["buffer"].append(msg)
            value, source = p.predict(msg)
            self.assertEqual(source, "persistence_warmup")
            self.assertEqual(value, msg["level_pct"])

    def test_without_a_model_the_service_still_predicts(self):
        """T-AI-03: if the model file is missing the service falls back to the current level instead of failing."""
        original = p.MODEL_PATH
        p.MODEL_PATH = "/nonexistent/model.joblib"
        try:
            with quiet():
                p.load_model()
            msg = as_message(g.simulate_run(1, "normal", seed=3)[0])
            self.assertEqual(p.predict(msg), (msg["level_pct"], "persistence"))
        finally:
            p.MODEL_PATH = original

    def test_live_features_match_training_features(self):
        """T-AI-04: the features built live from the last 30 readings give the same prediction as the training code (no train/serve mismatch)."""
        rows = g.simulate_run(1, "overflow_surge", seed=77)[:100]
        features = t.build_features(pd.DataFrame(rows, columns=g.HEADER))
        bundle = p.STATE["model"]
        self.assertIsNotNone(bundle)
        expected = bundle["model"].predict(features[bundle["features"]])
        live = []
        for row in rows:
            msg = as_message(row)
            p.STATE["buffer"].append(msg)
            live.append(p.predict(msg))
        self.assertGreater(len(features), 5)
        for index, t_s in enumerate(features["t_s"]):
            value, source = live[int(t_s)]
            self.assertEqual(source, "model")
            self.assertAlmostEqual(value, min(100.0, max(0.0, float(expected[index]))), places=6)
