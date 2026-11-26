import json
import unittest

import processor as p

FIELDS = ["asset_id", "timestamp", "level_pct", "inflow_lpm", "outflow_lpm", "pump_on",
          "aquarium_level_pct", "turbidity_pct"]


def good(**changes):
    msg = {"asset_id": "tank_01", "timestamp": "2026-11-24T10:00:00Z", "level_pct": 62.0,
           "inflow_lpm": 4.2, "outflow_lpm": 2.0, "pump_on": True,
           "aquarium_level_pct": 78.5, "turbidity_pct": 12.0}
    msg.update(changes)
    return msg


def check(msg):
    return p.validate(json.dumps(msg).encode("utf-8"))


class ValidationTests(unittest.TestCase):
    def test_valid_message_is_accepted(self):
        """T-VAL-01: a complete message with in-range values is accepted."""
        msg, error = check(good())
        self.assertIsNone(error)
        self.assertEqual(msg["level_pct"], 62.0)

    def test_boundary_values_are_accepted(self):
        """T-VAL-02: values exactly on the range limits (0, 20, 100) and whole numbers are accepted."""
        for changes in ({"level_pct": 0}, {"level_pct": 100}, {"inflow_lpm": 0}, {"inflow_lpm": 20},
                        {"outflow_lpm": 20}, {"aquarium_level_pct": 100}, {"turbidity_pct": 0}):
            with self.subTest(changes=changes):
                self.assertIsNone(check(good(**changes))[1])

    def test_missing_field_is_rejected(self):
        """T-VAL-03: a message missing any one of the 8 fields is rejected."""
        for field in FIELDS:
            msg = good()
            del msg[field]
            with self.subTest(missing=field):
                result, error = check(msg)
                self.assertIsNone(result)
                self.assertIn("missing field", error)

    def test_malformed_payloads_are_rejected(self):
        """T-VAL-04: text, a JSON list, an empty payload and invalid bytes are rejected without an exception."""
        for payload in (b"hello", b"[1, 2]", b"", b"\xff\xfe", b"{not json}"):
            with self.subTest(payload=payload):
                result, error = p.validate(payload)
                self.assertIsNone(result)
                self.assertIsNotNone(error)

    def test_wrong_asset_id_is_rejected(self):
        """T-VAL-05: a message for a different asset is rejected."""
        self.assertEqual(check(good(asset_id="tank_99"))[1], "wrong asset_id")

    def test_bad_timestamps_are_rejected(self):
        """T-VAL-06: timestamps that are not UTC ISO 8601 ending in Z are rejected."""
        for stamp in ("yesterday", "2026-11-24 10:00:00", "2026-11-24T10:00:00", 12345, None, ""):
            with self.subTest(timestamp=stamp):
                self.assertIsNone(check(good(timestamp=stamp))[0])

    def test_out_of_range_values_are_rejected(self):
        """T-VAL-07: values just outside the valid ranges are rejected."""
        for field, value in (("level_pct", -0.1), ("level_pct", 100.1), ("level_pct", 150),
                             ("inflow_lpm", -1), ("inflow_lpm", 20.1), ("outflow_lpm", 20.1),
                             ("aquarium_level_pct", 100.1), ("aquarium_level_pct", -5),
                             ("turbidity_pct", 100.1), ("turbidity_pct", -1)):
            with self.subTest(field=field, value=value):
                result, error = check(good(**{field: value}))
                self.assertIsNone(result)
                self.assertIn("out of range", error)

    def test_wrong_types_are_rejected(self):
        """T-VAL-08: text, null, true and lists are not accepted as numbers; pump_on must be true or false."""
        for value in ("62", None, True, [1]):
            with self.subTest(level_pct=value):
                self.assertIsNone(check(good(level_pct=value))[0])
        for value in (1, "true", None):
            with self.subTest(pump_on=value):
                self.assertIsNone(check(good(pump_on=value))[0])

    def test_nan_and_infinity_are_rejected(self):
        """T-VAL-09: NaN and infinity are rejected."""
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                self.assertIsNone(check(good(turbidity_pct=value))[0])

    def test_minutes_parameter_parsing(self):
        """T-VAL-10: the history/stats 'minutes' parameter accepts 0 to 1440 and rejects anything else."""
        self.assertEqual(p.parse_minutes("minutes=5"), 5.0)
        self.assertEqual(p.parse_minutes(""), 10.0)
        for query in ("minutes=abc", "minutes=0", "minutes=-3", "minutes=1441", "minutes=nan", "minutes=inf"):
            with self.subTest(query=query):
                self.assertIsNone(p.parse_minutes(query))
