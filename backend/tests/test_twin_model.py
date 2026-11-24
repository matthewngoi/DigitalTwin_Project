import random
import unittest

import twin_model as m

RANGES = {"level_pct": (0, 100), "inflow_lpm": (0, 20), "outflow_lpm": (0, 20),
          "aquarium_level_pct": (0, 100), "turbidity_pct": (0, 100)}


def run(scenario, seed=1, seconds=1800):
    cfg = m.demo_config(scenario)
    rng = random.Random(seed)
    state = m.initial_state(cfg)
    return [m.step(state, cfg, t, rng) for t in range(seconds)]


class SimulatorPhysicsTests(unittest.TestCase):
    def test_all_values_stay_in_valid_ranges(self):
        """T-SIM-01: every reading of every scenario stays inside the state dictionary ranges."""
        for scenario in m.SCENARIOS:
            for row in run(scenario):
                for field, (low, high) in RANGES.items():
                    self.assertTrue(low <= row[field] <= high, f"{scenario}: {field}={row[field]}")
                self.assertIsInstance(row["pump_on"], bool)

    def test_same_seed_gives_same_data(self):
        """T-SIM-02: the simulation is reproducible (same seed, same readings)."""
        self.assertEqual(run("overflow_surge", seed=5, seconds=300), run("overflow_surge", seed=5, seconds=300))

    def test_normal_run_cycles_between_pump_limits(self):
        """T-SIM-03: in a normal run the filter stays between about 25 and 75 percent and the pump switches both ways."""
        rows = run("normal")
        levels = [r["level_pct"] for r in rows]
        self.assertGreater(min(levels), 25)
        self.assertLess(max(levels), 75)
        self.assertEqual({r["pump_on"] for r in rows}, {True, False})

    def test_overflow_surge_fills_filter_and_loses_water(self):
        """T-SIM-04: a drain surge fills the filter to 100 percent and the aquarium ends lower (spilled water is lost)."""
        rows = run("overflow_surge")
        self.assertGreaterEqual(max(r["level_pct"] for r in rows), 99)
        self.assertLess(rows[-1]["aquarium_level_pct"], rows[0]["aquarium_level_pct"] - 8)

    def test_overflow_ramp_reaches_overflow(self):
        """T-SIM-05: a gradually rising drain flow also fills the filter to 100 percent."""
        self.assertGreaterEqual(max(r["level_pct"] for r in run("overflow_ramp")), 99)

    def test_underflow_clog_starves_pump_and_raises_turbidity(self):
        """T-SIM-06: an intake clog empties the filter, the pump flow collapses and turbidity climbs."""
        rows = run("underflow_clog")
        self.assertLess(min(r["level_pct"] for r in rows), 5)
        self.assertLess(rows[500]["outflow_lpm"], 2)
        self.assertGreater(max(r["turbidity_pct"] for r in rows), rows[0]["turbidity_pct"] + 20)

    def test_training_runs_differ_from_each_other(self):
        """T-SIM-07: the training configuration varies from run to run (different operating settings)."""
        rng = random.Random(1)
        first, second = m.make_config("normal", rng), m.make_config("normal", rng)
        self.assertNotEqual(first, second)
