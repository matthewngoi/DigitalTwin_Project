import csv
import os
import random

# Same physics as simulator.py: 100 L tank, pump drains when level > 70 % until < 30 %
CAPACITY_L = 100.0
PUMP_ON_ABOVE = 70.0
PUMP_OFF_BELOW = 30.0
RUN_LENGTH_S = 1800   # 30 minutes per run, one reading per second

# scenario -> number of runs
SCENARIOS = {"normal": 20, "drought": 10, "step_abnormal": 20, "ramp_abnormal": 10}

OUT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset", "training_data.csv")


def make_settings(rng, scenario):
    """Random operating settings for one run (this is what makes the runs different)."""
    s = {
        "initial_level": rng.uniform(20, 80),
        "pump_rate": rng.uniform(7.0, 9.0),
        "inflow_noise": rng.uniform(0.2, 0.6),
        "level_noise": rng.uniform(0.05, 0.2),
        "base_inflow": rng.uniform(3.0, 7.0),
    }
    if scenario == "drought":
        s["base_inflow"] = rng.uniform(0.5, 2.5)
    if scenario in ("step_abnormal", "ramp_abnormal"):
        s["event_start"] = rng.uniform(100, 900)
        s["event_length"] = rng.uniform(150, 400)
        s["peak_inflow"] = rng.uniform(12.0, 19.0)
    return s


def inflow_at(scenario, s, t, rng):
    base = s["base_inflow"]
    if scenario == "step_abnormal":
        if s["event_start"] <= t < s["event_start"] + s["event_length"]:
            base = s["peak_inflow"]          # sudden jump
    elif scenario == "ramp_abnormal":
        if s["event_start"] <= t < s["event_start"] + s["event_length"]:
            fraction = (t - s["event_start"]) / s["event_length"]
            base = base + (s["peak_inflow"] - base) * fraction   # gradual rise
    return min(20.0, max(0.0, base + rng.gauss(0, s["inflow_noise"])))


def simulate_run(run_id, scenario, seed):
    rng = random.Random(seed)       # fixed seed -> the dataset is reproducible
    s = make_settings(rng, scenario)
    level = s["initial_level"]
    pump_on = level > PUMP_ON_ABOVE
    rows = []
    for t in range(RUN_LENGTH_S):
        inflow = inflow_at(scenario, s, t, rng)
        if level > PUMP_ON_ABOVE:
            pump_on = True
        elif level < PUMP_OFF_BELOW:
            pump_on = False
        outflow = max(0.0, s["pump_rate"] + rng.gauss(0, 0.2)) if pump_on else 0.0
        level += (inflow - outflow) / 60.0 / CAPACITY_L * 100.0
        level = min(100.0, max(0.0, level))
        measured = min(100.0, max(0.0, level + rng.gauss(0, s["level_noise"])))
        rows.append([run_id, scenario, t, round(measured, 2), round(inflow, 2),
                     round(outflow, 2), int(pump_on)])
    return rows


def main():
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    run_id = 0
    total = 0
    with open(OUT_PATH, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["run_id", "scenario", "t_s", "level_pct", "inflow_lpm", "outflow_lpm", "pump_on"])
        for scenario, count in SCENARIOS.items():
            for _ in range(count):
                run_id += 1
                rows = simulate_run(run_id, scenario, seed=1000 + run_id)
                writer.writerows(rows)
                total += len(rows)
            print(f"{scenario}: {count} runs")
    print(f"Wrote {total} rows from {run_id} runs to {OUT_PATH}")


if __name__ == "__main__":
    main()