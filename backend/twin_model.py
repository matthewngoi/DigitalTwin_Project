"""Shared physics for the aquarium + filter + pump simulation.

Used by simulator.py (live stream) and generate_dataset.py (training data), so both
always follow exactly the same rules.

Water path:  aquarium --drain pipe--> filter chamber --pump + return pipe--> aquarium

Meaning of the message fields:
  level_pct          = FILTER chamber level
  inflow_lpm         = drain flow from the aquarium into the filter
  outflow_lpm        = pump flow out of the filter (through the return pipe)
  aquarium_level_pct = aquarium level
  turbidity_pct      = how dirty the aquarium water is (modelled, 0 = clear)
"""

AQUARIUM_CAP_L = 300.0
FILTER_CAP_L = 40.0
PUMP_ON_ABOVE = 70.0      # filter level (%): pump switches on above this ...
PUMP_OFF_BELOW = 30.0     # ... and off below this
STARVE_BELOW = 15.0       # filter level (%) below which the pump is starved of water
MEDIA_COVERED_AT = 20.0   # filter level (%) at which the filter media is fully covered
PUMP_NOMINAL_LPM = 8.0
DIRT_PER_S = 0.05         # turbidity rise per second (% per second)
CLEAN_PER_S = 0.01        # cleaning strength (per second)

SCENARIOS = ("normal", "overflow_surge", "underflow_clog", "overflow_ramp")


def clip(value, low, high):
    return min(high, max(low, value))


def event_active(cfg, t):
    return (cfg["scenario"] != "normal"
            and cfg["event_start"] <= t < cfg["event_start"] + cfg["event_length"])


def make_config(scenario, rng):
    """Random operating settings for one training run."""
    return {
        "scenario": scenario,
        "pump_rate": rng.uniform(7.0, 9.0),
        "base_drain": rng.uniform(3.0, 6.5),
        "drain_noise": rng.uniform(0.2, 0.5),
        "level_noise": rng.uniform(0.05, 0.2),
        "init_filter": rng.uniform(25, 75),
        "init_aquarium": rng.uniform(60, 85),
        "init_turbidity": rng.uniform(4, 12),
        "event_start": rng.uniform(100, 700),
        "event_length": rng.uniform(300, 600),
        "surge_drain": rng.uniform(13, 18),
        "clog_drain": rng.uniform(0.2, 1.5),
    }


def demo_config(scenario):
    """Fixed settings for the live demo simulator, so every demo run looks the same."""
    cfg = {
        "scenario": scenario, "pump_rate": 8.0, "base_drain": 5.0, "drain_noise": 0.3,
        "level_noise": 0.1, "init_filter": 50.0, "init_aquarium": 75.0,
        "init_turbidity": 8.0, "event_start": 60.0, "event_length": 420.0,
        "surge_drain": 16.0, "clog_drain": 0.5,
    }
    if scenario == "overflow_ramp":
        cfg["event_length"] = 600.0
        cfg["surge_drain"] = 18.0
    if scenario == "underflow_clog":
        cfg["event_length"] = 900.0
    return cfg


def initial_state(cfg):
    return {
        "filter_l": cfg["init_filter"] / 100.0 * FILTER_CAP_L,
        "aquarium_l": cfg["init_aquarium"] / 100.0 * AQUARIUM_CAP_L,
        "turbidity": cfg["init_turbidity"],
        "pump_on": cfg["init_filter"] > PUMP_ON_ABOVE,
    }


def drain_target(cfg, t, rng):
    """How much water the aquarium tries to send into the filter (L/min)."""
    drain = cfg["base_drain"]
    if event_active(cfg, t):
        if cfg["scenario"] == "overflow_surge":
            drain = cfg["surge_drain"]                       # sudden surge
        elif cfg["scenario"] == "underflow_clog":
            drain = cfg["clog_drain"]                        # intake clogged
        elif cfg["scenario"] == "overflow_ramp":
            fraction = (t - cfg["event_start"]) / cfg["event_length"]
            drain = drain + (cfg["surge_drain"] - drain) * fraction   # gradual rise
    return max(0.0, drain + rng.gauss(0, cfg["drain_noise"]))


def step(state, cfg, t, rng):
    """Advance the system by one second. Updates state and returns one reading."""
    minutes = 1.0 / 60.0
    filter_pct = state["filter_l"] / FILTER_CAP_L * 100.0

    # Pump control: switches on when the filter is high, off when it is low.
    # In the underflow scenario the low-level cut-off fails, so the pump keeps running.
    if cfg["scenario"] == "underflow_clog" and event_active(cfg, t):
        state["pump_on"] = True
    elif filter_pct > PUMP_ON_ABOVE:
        state["pump_on"] = True
    elif filter_pct < PUMP_OFF_BELOW:
        state["pump_on"] = False

    # Water drains from the aquarium into the filter
    drain_lpm = drain_target(cfg, t, rng)
    drain_l = min(drain_lpm * minutes, state["aquarium_l"])

    # The pump returns water to the aquarium (weaker when starved of water)
    if state["pump_on"]:
        starvation = min(1.0, filter_pct / STARVE_BELOW)
        pump_lpm = max(0.0, cfg["pump_rate"] * starvation + rng.gauss(0, 0.2))
    else:
        pump_lpm = 0.0
    pump_l = min(pump_lpm * minutes, state["filter_l"] + drain_l)

    # Move the water
    state["filter_l"] += drain_l - pump_l
    state["aquarium_l"] += pump_l - drain_l
    if state["filter_l"] > FILTER_CAP_L:
        state["filter_l"] = FILTER_CAP_L          # the excess spills out and is lost
    state["aquarium_l"] = clip(state["aquarium_l"], 0.0, AQUARIUM_CAP_L)

    # Water gets dirtier all the time; the filter cleans it when it has enough water
    filter_pct = state["filter_l"] / FILTER_CAP_L * 100.0
    efficiency = min(1.0, filter_pct / MEDIA_COVERED_AT)
    flow_fraction = (pump_l / minutes) / PUMP_NOMINAL_LPM
    state["turbidity"] += DIRT_PER_S - CLEAN_PER_S * efficiency * flow_fraction * state["turbidity"]
    state["turbidity"] = clip(state["turbidity"], 0.0, 100.0)

    return {
        "level_pct": round(clip(filter_pct + rng.gauss(0, cfg["level_noise"]), 0, 100), 2),
        "inflow_lpm": round(clip(drain_l / minutes, 0, 20), 2),
        "outflow_lpm": round(clip(pump_l / minutes, 0, 20), 2),
        "pump_on": bool(state["pump_on"]),
        "aquarium_level_pct": round(clip(state["aquarium_l"] / AQUARIUM_CAP_L * 100.0
                                         + rng.gauss(0, 0.05), 0, 100), 2),
        "turbidity_pct": round(clip(state["turbidity"] + rng.gauss(0, 0.2), 0, 100), 2),
    }
