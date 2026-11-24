import json
import os
import random

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(HERE, "dataset", "training_data.csv")
MODEL_PATH = os.path.join(HERE, "model", "level_model.joblib")
EVAL_PATH = os.path.join(HERE, "..", "docs", "ai_evaluation.json")
PLOT_PATH = os.path.join(HERE, "..", "docs", "screenshots", "06_heldout_prediction.png")

HORIZON_S = 60            # predict the FILTER level 60 s ahead
WINDOW = 30               # use the last 30 readings
HELD_OUT_SCENARIO = "overflow_ramp"   # never used for training
OVERFLOW_AT = 85.0        # same thresholds as the processing service
LOW_AT = 10.0
FEATURES = ["level_now", "level_change_10s", "level_change_30s", "inflow_mean_30s",
            "outflow_mean_30s", "pump_now", "pump_fraction_30s"]


def build_features(df):
    """One row per time step, using only the past 30 readings of the SAME run."""
    parts = []
    for run_id, g in df.groupby("run_id"):
        g = g.sort_values("t_s").reset_index(drop=True)
        f = pd.DataFrame({
            "run_id": run_id,
            "scenario": g["scenario"],
            "t_s": g["t_s"],
            "level_now": g["level_pct"],
            "level_change_10s": g["level_pct"] - g["level_pct"].shift(10),
            "level_change_30s": g["level_pct"] - g["level_pct"].shift(WINDOW - 1),
            "inflow_mean_30s": g["inflow_lpm"].rolling(WINDOW).mean(),
            "outflow_mean_30s": g["outflow_lpm"].rolling(WINDOW).mean(),
            "pump_now": g["pump_on"],
            "pump_fraction_30s": g["pump_on"].rolling(WINDOW).mean(),
            "target": g["level_pct"].shift(-HORIZON_S),   # filter level 60 s later, same run
        })
        parts.append(f.dropna())
    return pd.concat(parts, ignore_index=True)


def scores(y_true, y_pred):
    err = np.asarray(y_pred) - np.asarray(y_true)
    return {"mae": round(float(np.mean(np.abs(err))), 3),
            "rmse": round(float(np.sqrt(np.mean(err ** 2))), 3)}


def warning_counts(y_true, y_pred):
    """Count seconds where a warning was right, missed or false (per-second, not per-event)."""
    y_true, y_pred = np.asarray(y_true), np.asarray(y_pred)
    out = {}
    for name, rule in (("overflow", lambda v: v >= OVERFLOW_AT), ("low_level", lambda v: v <= LOW_AT)):
        actual, alarm = rule(y_true), rule(y_pred)
        out[name] = {"correct_alarms": int(np.sum(actual & alarm)),
                     "missed": int(np.sum(actual & ~alarm)),
                     "false_alarms": int(np.sum(~actual & alarm))}
    return out


def evaluate(data, lin, forest):
    forest_pred = forest.predict(data[FEATURES])
    return {
        "runs": int(data["run_id"].nunique()),
        "rows": int(len(data)),
        "persistence": scores(data["target"], data["level_now"]),
        "linear_regression": scores(data["target"], lin.predict(data[FEATURES])),
        "random_forest": scores(data["target"], forest_pred),
        "random_forest_warnings": warning_counts(data["target"], forest_pred),
    }


def main():
    df = pd.read_csv(DATA_PATH)
    feats = build_features(df)

    # Split by whole run (never by random rows). Each scenario contributes about 20 % of its runs to the test set.
    scenario_of_run = feats.groupby("run_id")["scenario"].first()
    held_runs = set(scenario_of_run[scenario_of_run == HELD_OUT_SCENARIO].index)
    rng = random.Random(42)
    train_runs, test_runs = set(), set()
    for name in sorted(set(scenario_of_run) - {HELD_OUT_SCENARIO}):
        ids = sorted(scenario_of_run[scenario_of_run == name].index)
        rng.shuffle(ids)
        n_test = max(1, round(len(ids) * 0.2))
        test_runs.update(ids[:n_test])
        train_runs.update(ids[n_test:])

    train = feats[feats["run_id"].isin(train_runs)]
    test = feats[feats["run_id"].isin(test_runs)]
    held = feats[feats["run_id"].isin(held_runs)]
    print(f"Train runs: {len(train_runs)}  Test runs: {len(test_runs)}  Held-out scenario runs: {len(held_runs)}")

    lin = LinearRegression().fit(train[FEATURES], train["target"])
    forest = RandomForestRegressor(n_estimators=60, max_depth=10, min_samples_leaf=10,
                                   n_jobs=-1, random_state=42).fit(train[FEATURES], train["target"])

    results = {
        "settings": {"horizon_s": HORIZON_S, "window": WINDOW, "features": FEATURES,
                     "held_out_scenario": HELD_OUT_SCENARIO,
                     "overflow_at": OVERFLOW_AT, "low_at": LOW_AT},
        "test_runs": evaluate(test, lin, forest),
        "held_out_scenario": evaluate(held, lin, forest),
        "test_by_scenario": {name: evaluate(g, lin, forest) for name, g in test.groupby("scenario")},
    }

    print("\nMAE / RMSE in percentage points of FILTER level, 60 s ahead:")
    for split in ("test_runs", "held_out_scenario"):
        r = results[split]
        print(f"\n{split}  ({r['runs']} runs, {r['rows']} rows)")
        for model in ("persistence", "linear_regression", "random_forest"):
            print(f"  {model:18s} MAE {r[model]['mae']:6.3f}   RMSE {r[model]['rmse']:6.3f}")
        print(f"  warnings (random forest, seconds): {r['random_forest_warnings']}")
    print("\nTest runs by scenario (random forest MAE vs persistence MAE):")
    for name, r in results["test_by_scenario"].items():
        print(f"  {name:15s} runs {r['runs']}  forest {r['random_forest']['mae']:6.3f}   persistence {r['persistence']['mae']:6.3f}")

    os.makedirs(os.path.dirname(MODEL_PATH), exist_ok=True)
    joblib.dump({"model": forest, "features": FEATURES, "horizon_s": HORIZON_S, "window": WINDOW},
                MODEL_PATH, compress=3)
    os.makedirs(os.path.dirname(EVAL_PATH), exist_ok=True)
    with open(EVAL_PATH, "w") as f:
        json.dump(results, f, indent=2)
    print(f"\nSaved model to {MODEL_PATH}\nSaved results to {EVAL_PATH}")

    # Plot one held-out run: actual vs predicted vs persistence
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        run = held[held["run_id"] == held["run_id"].iloc[0]]
        x = run["t_s"] + HORIZON_S
        plt.figure(figsize=(9, 4))
        plt.plot(x, run["target"], label="Actual filter level")
        plt.plot(x, forest.predict(run[FEATURES]), label="Random forest prediction")
        plt.plot(x, run["level_now"], label="Persistence (level 60 s earlier)", linestyle="--")
        plt.axhline(OVERFLOW_AT, color="gray", linestyle=":", label="Overflow warning threshold")
        plt.xlabel("Simulated time (s)")
        plt.ylabel("Filter level (%)")
        plt.title("Held-out overflow_ramp run: prediction 60 s ahead")
        plt.legend()
        plt.tight_layout()
        os.makedirs(os.path.dirname(PLOT_PATH), exist_ok=True)
        plt.savefig(PLOT_PATH, dpi=150)
        print(f"Saved plot to {PLOT_PATH}")
    except ImportError:
        print("matplotlib not installed, skipping the plot")


if __name__ == "__main__":
    main()
