import json
import os
import sys
import unittest
from datetime import datetime, timezone

# Import state_parser directly, bypassing the package __init__ (which needs Kit).
HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(
    HERE, "..", "exts", "my_company.tank_twin", "my_company", "tank_twin"
)
sys.path.insert(0, os.path.abspath(PKG))

import state_parser as sp  # noqa: E402

GOOD_STATE = {
    "asset_id": "tank_01",
    "timestamp": "2026-11-22T10:00:00Z",
    "level_pct": 62.0,
    "inflow_lpm": 4.2,
    "outflow_lpm": 2.0,
    "pump_on": True,
    "aquarium_level_pct": 78.5,
    "turbidity_pct": 12.0,
}
GOOD_AI = {
    "asset_id": "tank_01",
    "timestamp": "2026-11-22T10:00:00Z",
    "predicted_level_pct": 71.5,
    "horizon_s": 60,
    "warning": "none",
}


def raw(d):
    return json.dumps(d).encode("utf-8")


def changed(base, **kw):
    d = dict(base)
    d.update(kw)
    return d


class TestParseState(unittest.TestCase):
    def test_valid_message(self):
        self.assertEqual(sp.parse_state(raw(GOOD_STATE)), GOOD_STATE)

    def test_boundary_values_accepted(self):
        d = changed(GOOD_STATE, level_pct=0, inflow_lpm=20, outflow_lpm=0)
        self.assertIsNotNone(sp.parse_state(raw(d)))

    def test_not_json(self):
        self.assertIsNone(sp.parse_state(b"not json at all"))

    def test_empty_payload(self):
        self.assertIsNone(sp.parse_state(b""))

    def test_invalid_utf8(self):
        self.assertIsNone(sp.parse_state(b"\xff\xfe\x00"))

    def test_json_but_not_an_object(self):
        self.assertIsNone(sp.parse_state(b"[1, 2, 3]"))

    def test_missing_field(self):
        d = dict(GOOD_STATE)
        del d["inflow_lpm"]
        self.assertIsNone(sp.parse_state(raw(d)))

    def test_wrong_asset_id(self):
        self.assertIsNone(sp.parse_state(raw(changed(GOOD_STATE, asset_id="tank_02"))))

    def test_level_out_of_range_high(self):
        self.assertIsNone(sp.parse_state(raw(changed(GOOD_STATE, level_pct=100.1))))

    def test_level_out_of_range_low(self):
        self.assertIsNone(sp.parse_state(raw(changed(GOOD_STATE, level_pct=-0.5))))

    def test_inflow_out_of_range(self):
        self.assertIsNone(sp.parse_state(raw(changed(GOOD_STATE, inflow_lpm=25))))

    def test_wrong_type_string(self):
        self.assertIsNone(sp.parse_state(raw(changed(GOOD_STATE, level_pct="62"))))

    def test_bool_rejected_as_number(self):
        self.assertIsNone(sp.parse_state(raw(changed(GOOD_STATE, level_pct=True))))

    def test_null_value(self):
        self.assertIsNone(sp.parse_state(raw(changed(GOOD_STATE, outflow_lpm=None))))

    def test_nan_rejected(self):
        payload = b'{"asset_id":"tank_01","timestamp":"2026-11-22T10:00:00Z",' \
        b'"level_pct":NaN,"inflow_lpm":1,"outflow_lpm":1,"pump_on":true,' \
        b'"aquarium_level_pct":50,"turbidity_pct":10}'
        self.assertIsNone(sp.parse_state(payload))

    def test_pump_not_bool(self):
        self.assertIsNone(sp.parse_state(raw(changed(GOOD_STATE, pump_on=1))))

    def test_timestamp_without_z(self):
        d = changed(GOOD_STATE, timestamp="2026-11-22T10:00:00+08:00")
        self.assertIsNone(sp.parse_state(raw(d)))

    def test_timestamp_garbage(self):
        self.assertIsNone(sp.parse_state(raw(changed(GOOD_STATE, timestamp="yesterday"))))

    def test_extra_fields_allowed(self):
        d = changed(GOOD_STATE, note="extra")
        self.assertIsNotNone(sp.parse_state(raw(d)))

    def test_accepts_str_payload(self):
        self.assertIsNotNone(sp.parse_state(json.dumps(GOOD_STATE)))
    
    def test_aquarium_level_out_of_range(self):
        self.assertIsNone(sp.parse_state(raw(changed(GOOD_STATE, aquarium_level_pct=101))))

    def test_turbidity_out_of_range(self):
        self.assertIsNone(sp.parse_state(raw(changed(GOOD_STATE, turbidity_pct=-1))))

    def test_missing_turbidity(self):
        d = dict(GOOD_STATE)
        del d["turbidity_pct"]
        self.assertIsNone(sp.parse_state(raw(d)))

    def test_old_v1_message_rejected(self):
        v1 = {k: v for k, v in GOOD_STATE.items()
              if k not in ("aquarium_level_pct", "turbidity_pct")}
        self.assertIsNone(sp.parse_state(raw(v1)))


class TestParseAi(unittest.TestCase):
    def test_valid_message(self):
        self.assertEqual(sp.parse_ai(raw(GOOD_AI)), GOOD_AI)

    def test_all_warning_values(self):
        for w in ("none", "overflow_risk", "low_level_risk"):
            self.assertIsNotNone(sp.parse_ai(raw(changed(GOOD_AI, warning=w))))

    def test_unknown_warning(self):
        self.assertIsNone(sp.parse_ai(raw(changed(GOOD_AI, warning="panic"))))

    def test_missing_prediction(self):
        d = dict(GOOD_AI)
        del d["predicted_level_pct"]
        self.assertIsNone(sp.parse_ai(raw(d)))

    def test_bad_horizon(self):
        self.assertIsNone(sp.parse_ai(raw(changed(GOOD_AI, horizon_s=0))))

    def test_not_json(self):
        self.assertIsNone(sp.parse_ai(b"{broken"))


class TestDelay(unittest.TestCase):
    def test_delay_seconds(self):
        now = datetime(2026, 11, 22, 10, 0, 1, 500000, tzinfo=timezone.utc)
        self.assertAlmostEqual(
            sp.delay_seconds("2026-11-22T10:00:00Z", now), 1.5, places=3
        )

    def test_bad_timestamp_raises(self):
        with self.assertRaises(ValueError):
            sp.parse_timestamp("not a time")


if __name__ == "__main__":
    unittest.main()