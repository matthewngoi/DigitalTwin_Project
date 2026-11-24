import json
import os
import unittest

import numpy as np
import pandas as pd

import generate_dataset as g
import processor as p
import train_model as t

HERE = os.path.dirname(os.path.abspath(__file__))
EVALUATION = os.path.join(HERE, "..", "..", "docs", "ai_evaluation.json")


class ModelRegressionTests(unittest.TestCase):
    """Run after any change to the simulator, features or model to make sure nothing got worse."""

    def test_saved_model_matches_the_training_settings(self):
        """T-REG-01: the saved model uses the same features, horizon and window as the training code and the service."""
        bundle = p.joblib.load(p.MODEL_PATH)
        self.assertEqual(bundle["features"], t.FEATURES)
        self.assertEqual(bundle["horizon_s"], t.HORIZON_S)
        self.assertEqual(bundle["window"], t.WINDOW)
        self.assertEqual(p.HORIZON_S, t.HORIZON_S)
        self.assertEqual((p.OVERFLOW_AT, p.LOW_AT), (t.OVERFLOW_AT, t.LOW_AT))

    def test_saved_evaluation_still_meets_acceptance_criterion(self):
        """T-REG-02: the recorded evaluation shows the forest beating the persistence baseline on the test runs and the held-out scenario."""
        if not os.path.exists(EVALUATION):
            self.skipTest("docs/ai_evaluation.json not found")
        results = json.load(open(EVALUATION))
        for split in ("test_runs", "held_out_scenario"):
            with self.subTest(split=split):
                self.assertLess(results[split]["random_forest"]["mae"], results[split]["persistence"]["mae"])

    def test_saved_model_beats_persistence_on_fresh_runs(self):
        """T-REG-03: on newly simulated runs (unseen seeds, all four scenarios) the saved model has a lower MAE than persistence."""
        bundle = p.joblib.load(p.MODEL_PATH)
        for index, scenario in enumerate(("normal", "overflow_surge", "underflow_clog", "overflow_ramp")):
            rows = g.simulate_run(900 + index, scenario, seed=9000 + index)
            features = t.build_features(pd.DataFrame(rows, columns=g.HEADER))
            predicted = bundle["model"].predict(features[bundle["features"]])
            forest_mae = float(np.mean(np.abs(predicted - features["target"])))
            persistence_mae = float(np.mean(np.abs(features["level_now"] - features["target"])))
            with self.subTest(scenario=scenario):
                self.assertLess(forest_mae, persistence_mae)
