import csv
import os
import random

import twin_model as model

RUN_LENGTH_S = 1800   # 30 minutes per run, one reading per second

# scenario -> number of runs ("overflow_ramp" is held out for testing, never used for training)
SCENARIO_RUNS = {"normal": 24, "overflow_surge": 14, "underflow_clog": 14, "overflow_ramp": 8}

OUT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset", "training_data.csv")
HEADER = ["run_id", "scenario", "t_s", "level_pct", "inflow_lpm", "outflow_lpm",
          "pump_on", "aquarium_level_pct", "turbidity_pct"]


def simulate_run(run_id, scenario, seed):
    rng = random.Random(seed)            # fixed seed -> the dataset is reproducible
    cfg = model.make_config(scenario, rng)
    state = model.initial_state(cfg)
    rows = []
    for t in range(RUN_LENGTH_S):
        r = model.step(state, cfg, t, rng)
        rows.append([run_id, scenario, t, r["level_pct"], r["inflow_lpm"], r["outflow_lpm"],
                     int(r["pump_on"]), r["aquarium_level_pct"], r["turbidity_pct"]])
    return rows


def main():
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    run_id = 0
    total = 0
    with open(OUT_PATH, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        for scenario, count in SCENARIO_RUNS.items():
            for _ in range(count):
                run_id += 1
                rows = simulate_run(run_id, scenario, seed=2000 + run_id)
                writer.writerows(rows)
                total += len(rows)
            print(f"{scenario}: {count} runs")
    print(f"Wrote {total} rows from {run_id} runs to {OUT_PATH}")


if __name__ == "__main__":
    main()
