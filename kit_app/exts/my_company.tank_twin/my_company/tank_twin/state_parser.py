"""Parsing and validation of MQTT messages for the tank twin.

Pure Python: no Kit imports, so it can be unit tested outside Omniverse.
Both parse functions return a dict for a valid message, or None for an invalid
one. They never raise.
"""
import json
import math
from datetime import datetime, timezone

ASSET_ID = "tank_01"
STATE_RANGES = {
    "level_pct": (0.0, 100.0),
    "inflow_lpm": (0.0, 20.0),
    "outflow_lpm": (0.0, 20.0),
    "aquarium_level_pct": (0.0, 100.0),
    "turbidity_pct": (0.0, 100.0),
}
VALID_WARNINGS = ("none", "overflow_risk", "low_level_risk")


def _is_number(v):
    """True for real, finite numbers. bool is excluded (True == 1 in Python)."""
    return (
        isinstance(v, (int, float))
        and not isinstance(v, bool)
        and math.isfinite(v)
    )


def parse_timestamp(ts):
    """Parse a UTC ISO 8601 string ending in Z. Returns an aware datetime."""
    if not isinstance(ts, str) or not ts.endswith("Z"):
        raise ValueError("timestamp must be a UTC string ending in Z")
    try:
        return datetime.fromisoformat(ts[:-1] + "+00:00")
    except ValueError:
        raise ValueError("timestamp is not valid ISO 8601")


def validate_state(d):
    """Raise ValueError (with a reason) if d is not a valid state message."""
    if not isinstance(d, dict):
        raise ValueError("message is not a JSON object")
    if d.get("asset_id") != ASSET_ID:
        raise ValueError("wrong or missing asset_id")
    for key, (lo, hi) in STATE_RANGES.items():
        if key not in d:
            raise ValueError("missing field: " + key)
        v = d[key]
        if not _is_number(v):
            raise ValueError(key + " is not a finite number")
        if not (lo <= v <= hi):
            raise ValueError(key + " out of range")
    if not isinstance(d.get("pump_on"), bool):
        raise ValueError("pump_on must be true or false")
    parse_timestamp(d.get("timestamp"))


def validate_ai(d):
    """Raise ValueError (with a reason) if d is not a valid AI message."""
    if not isinstance(d, dict):
        raise ValueError("message is not a JSON object")
    if d.get("asset_id") != ASSET_ID:
        raise ValueError("wrong or missing asset_id")
    if not _is_number(d.get("predicted_level_pct")):
        raise ValueError("predicted_level_pct is not a finite number")
    horizon = d.get("horizon_s")
    if not _is_number(horizon) or horizon <= 0:
        raise ValueError("horizon_s must be a positive number")
    if d.get("warning") not in VALID_WARNINGS:
        raise ValueError("warning is not an allowed value")
    parse_timestamp(d.get("timestamp"))


def _parse(raw, validator):
    try:
        if isinstance(raw, (bytes, bytearray)):
            raw = raw.decode("utf-8")
        d = json.loads(raw)
        validator(d)
        return d
    except Exception:
        return None


def parse_state(raw):
    """Parse a twin/tank_01/state payload. Dict if valid, else None."""
    return _parse(raw, validate_state)


def parse_ai(raw):
    """Parse a twin/tank_01/ai payload. Dict if valid, else None."""
    return _parse(raw, validate_ai)


def delay_seconds(timestamp, now=None):
    """Seconds between a message timestamp and 'now' (UTC). For delay logging."""
    now = now or datetime.now(timezone.utc)
    return (now - parse_timestamp(timestamp)).total_seconds()