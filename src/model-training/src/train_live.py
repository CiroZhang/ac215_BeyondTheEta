"""Trains the served live model and decides whether it may replace the one that is live.

The model: one quantile forest per horizon (5, 15 and 30 minutes ahead) plus one without live data,
each calibrated so 80% of buses land inside its range. Same settings and split as live_model.ipynb (the
research notebook, which also holds the experiments behind them); this script only trains what is served.

Steps:
1. Load the newest snapshot and split it by random days (test 1/4 of days, calibration 1/5 of the rest).
2. Train the four forests, calibrate each on the calibration days, score them on the test days.
3. Score the model that is live now on the same test days (only days after its own training data).
4. Gate: the new model may go live if every forest covers 77-83% of test buses and none is more than
   MAE_TOLERANCE minutes worse than the live one. The decision goes to <run-dir>/decision.json, which the
   pipeline's promote step reads.

Run (from src/model-training):
  uv run python src/train_live.py --models-root ../../data/models --run-dir ../../data/pipeline-runs/local \
      --current-dir ../model-deploy/weights
In the Vertex AI pipeline the folders are in the bucket (/gcs/beyond-the-eta-ml/...).
"""
import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from quantile_forest import RandomForestQuantileRegressor
from sklearn.preprocessing import OrdinalEncoder

import lookups
from features import CATEGORICAL, FEATURES_VERSION, NUMERIC, live_features, load_snapshot

TRIP_LIVE = ["live_trip_delay", "live_trip_age_min", "live_trip_stops_ago"]  # what the MBTA live API can give
HORIZONS = [5, 15, 30]   # served forests; beyond 30 min the forest without live data answers
NO_LIVE_AFTER = 30
LEVEL = 0.8
QUANTILES = [0.1, 0.5, 0.9]
PARAMS = dict(n_estimators=100, min_samples_leaf=10, max_samples=0.2)  # intervals.ipynb, section 3
# With many routes (30 since Dec 2026, about 8x the rows of the first 4), each tree still learns from at most this many
# rows, so a forest stays a manageable size (~140 MB with 30 routes; the model service has 4 GiB). And calibration and
# scoring use a random sample of at most this many rows, which is plenty for the shift and the scores and keeps the
# (slow) quantile predictions bounded.
MAX_ROWS_PER_TREE = 250_000
MAX_SCORE_ROWS = 600_000
MISSING = -999.0
MAE_TOLERANCE = 0.05     # minutes a new forest may be worse than the live one and still go live
COVERAGE_OK = (77.0, 83.0)  # % of test buses inside the 80% range


# What it does: Sorts the snapshot's service days, picks a random quarter of them as test days (seed 0) and a fifth of
#   the remaining days as calibration days (seed 1); every other day is used to fit the forests.
# In the project: Step 1 of main(). Whole days stay together, so buses from the same day (same traffic, same weather)
#   are never in both training and testing. It is the same split live_model.ipynb used, so the pipeline's numbers
#   compare with the research.
def split_days(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    days = np.sort(df["service_date"].unique())
    test_days = np.random.default_rng(0).choice(days, size=len(days) // 4, replace=False)
    rest = np.setdiff1d(days, test_days)
    cal_days = np.random.default_rng(1).choice(rest, size=len(rest) // 5, replace=False)
    is_test = df["service_date"].isin(test_days).to_numpy()
    is_cal = df["service_date"].isin(cal_days).to_numpy()
    return ~is_test & ~is_cal, is_cal, is_test


# What it does: Turns the stop-event table into the array a forest takes: the categorical columns (route, direction,
#   stop, stop types, weekday) become codes through the encoder, then the numeric time features, then the three live
#   columns for the 5/15/30-min forests; missing values become -999.
# In the project: main() calls it for training and for scoring. It always uses the encoder saved with the model being
#   scored, so the live model and the new one each read the categories the way they were trained.
def matrix(df: pd.DataFrame, encoder, live: pd.DataFrame | None, meta: dict | None = None) -> np.ndarray:
    categorical = meta["categorical"] if meta else CATEGORICAL
    numeric = meta["numeric"] if meta else NUMERIC
    parts = [encoder.transform(df[categorical]), df[numeric].to_numpy(float)]
    if live is not None:
        parts.append(live.to_numpy(float))
    return np.nan_to_num(np.column_stack(parts), nan=MISSING)


# What it does: For each calibration bus, measures how far its real delay fell outside the forest's 10th-90th
#   percentile range (negative if inside), and returns the amount to widen or narrow both ends so 80% of calibration
#   buses land inside.
# In the project: This is what makes the "80% range" honest. main() computes one shift per forest; it is saved in
#   live_forest.json and the model service adds it to every range it returns.
def conformal_shift(lo: np.ndarray, hi: np.ndarray, y: np.ndarray, level: float = LEVEL) -> float:
    s = np.maximum(lo - y, y - hi)
    return float(np.quantile(s, min(1.0, np.ceil((len(s) + 1) * level) / len(s))))


# What it does: Keeps a random sample of at most `limit` of the rows a mask selects (all of them if fewer), the same
#   sample every run (fixed seed).
# In the project: main() uses it so calibration and scoring take bounded time whatever the number of routes.
def capped(mask: np.ndarray, limit: int, seed: int = 2) -> np.ndarray:
    rows = np.flatnonzero(mask)
    if len(rows) <= limit:
        return mask
    keep = np.zeros_like(mask)
    keep[np.random.default_rng(seed).choice(rows, size=limit, replace=False)] = True
    return keep


# What it does: Predicts the 10th, 50th and 90th percentile for a set of buses, applies the shift, and returns the MAE
#   of the median, the % of buses inside the range, the range's average width and the number of rows.
# In the project: main() runs it on the test days for each new forest and for the live model on the same buses; the
#   numbers go to the gate, metrics.json and W&B.
def score(model, shift: float, X: np.ndarray, y: np.ndarray) -> dict:
    q = model.predict(X, quantiles=QUANTILES)
    lo, hi = q[:, 0] - shift, q[:, 2] + shift
    return {"mae_min": float(np.abs(q[:, 1] - y).mean()), "cover_%": float(100 * ((y >= lo) & (y <= hi)).mean()),
            "width_min": float((hi - lo).mean()), "rows": int(len(y))}


# What it does: Reads live_forest.json and the four forest files from a model folder; returns None when the folder has
#   no model (e.g. the very first run).
# In the project: main() uses it to load the model being served right now (the pipeline passes its folder), so the new
#   model can be compared with it like for like.
def load_model_dir(path: Path | None) -> tuple[dict, dict] | None:
    if path is None or not (path / "live_forest.json").exists():
        return None
    meta = json.loads((path / "live_forest.json").read_text())
    return meta, {name: joblib.load(path / f"live_forest_{name}.joblib") for name in meta["shift"]}


# What it does: Checks each forest against the go-live rule: its range must hold 77-83% of test buses and its MAE may
#   be at most 0.05 min worse than the live forest's. Returns promote true/false plus every check with its reasons.
# In the project: The pipeline's main guard against a bad model. main() writes the result to decision.json, and the
#   promote step only switches the app if it says promote.
def gate(new: dict, current: dict | None) -> dict:
    checks, promote = [], True
    for name, s in new.items():
        reasons = []
        if not COVERAGE_OK[0] <= s["cover_%"] <= COVERAGE_OK[1]:
            reasons.append(f"covers {s['cover_%']:.1f}% of test buses, outside {COVERAGE_OK[0]}-{COVERAGE_OK[1]}%")
        cur = (current or {}).get(name)
        if cur is not None and s["mae_min"] > cur["mae_min"] + MAE_TOLERANCE:
            reasons.append(f"MAE {s['mae_min']:.3f} vs live {cur['mae_min']:.3f} (allowed +{MAE_TOLERANCE})")
        checks.append({"forest": name, "new": s, "live": cur, "ok": not reasons, "reasons": reasons})
        promote &= not reasons
    return {"promote": promote, "checks": checks,
            "rule": f"every forest covers {COVERAGE_OK[0]}-{COVERAGE_OK[1]}% and is at most {MAE_TOLERANCE} min "
                    "worse (MAE) than the live model on the same test days"}


# What it does: Gets the W&B key (from the environment, or from Secret Manager on Vertex AI), then logs the run's
#   settings, each forest's scores next to the live model's, and the decision. Without a key it prints a note and
#   skips.
# In the project: Experiment tracking for every monthly run, at the end of main(). It is optional on purpose: a
#   missing key or permission, a bad key or W&B being down never stops training (the decision is already written).
def log_to_wandb(config: dict, summary: dict) -> None:
    if not os.environ.get("WANDB_API_KEY") and os.environ.get("WANDB_SECRET"):
        try:
            from google.cloud import secretmanager
            secret = secretmanager.SecretManagerServiceClient().access_secret_version(name=os.environ["WANDB_SECRET"])
            os.environ["WANDB_API_KEY"] = secret.payload.data.decode()
        except Exception as e:  # noqa: BLE001 - tracking is optional; never fail the training over it
            print(f"W&B key unavailable ({e}); not logging this run")
    # A key saved with `echo` ends in a newline, which W&B refuses.
    key = os.environ.get("WANDB_API_KEY", "").strip()
    if not key:
        print("no W&B key; not logging this run")
        return
    os.environ["WANDB_API_KEY"] = key
    try:
        import wandb
        run = wandb.init(entity="beyond-the-eta", project="beyond-the-eta", job_type="live-model", config=config)
        for check in summary["decision"]["checks"]:  # the "same data" check has no scores of its own
            run.log({f"{check['forest']}/{k}": v for k, v in (check.get("new") or {}).items()} |
                    {f"{check['forest']}/live_{k}": v for k, v in (check.get("live") or {}).items()})
        run.summary.update(summary)
        run.finish()
    except Exception as e:  # noqa: BLE001 - same: W&B failing only means this run isn't tracked
        print(f"W&B logging failed ({type(e).__name__}: {e}); training result is unaffected")


# What it does: Runs the whole training step: loads the newest snapshot, splits the days, builds the live inputs for
#   5/15/30 min, trains and calibrates four forests, scores them and the live model on the same unseen test days,
#   applies the gate (and keeps the live model if the data is not newer), then saves the model folder (forests,
#   live_forest.json, lookups, metrics.json) and decision.json.
# In the project: What the pipeline's train_live step runs each month inside the model-training image. Its outputs in
#   the bucket are exactly what the promote step switches the model service to.
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "../../data"))
    parser.add_argument("--models-root", required=True, help="new model goes to <root>/<snapshot>/live_model/<run>")
    parser.add_argument("--run-dir", required=True, help="where decision.json is written")
    parser.add_argument("--current-dir", default="", help="the model folder that is live now (empty: none)")
    parser.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    args = parser.parse_args()
    t0 = time.time()

    snapshot_id, df = load_snapshot(Path(args.data_dir))
    is_fit, is_cal, is_test = split_days(df)
    y = df["delay_min"].to_numpy()
    print(f"snapshot {snapshot_id} ({df['service_date'].min():%Y-%m-%d} to {df['service_date'].max():%Y-%m-%d}): "
          f"fit {is_fit.sum():,} / calibration {is_cal.sum():,} / test {is_test.sum():,} rows")

    encoder = OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1).fit(df.loc[is_fit, CATEGORICAL])
    live = {h: live_features(df, h)[TRIP_LIVE] for h in HORIZONS}
    inputs = {str(h): live[h] for h in HORIZONS} | {"none": None}

    params = PARAMS | {"max_samples": min(PARAMS["max_samples"], MAX_ROWS_PER_TREE / max(int(is_fit.sum()), 1))}
    cal, test = capped(is_cal, MAX_SCORE_ROWS, seed=2), capped(is_test, MAX_SCORE_ROWS, seed=3)
    forests, shifts, new_scores = {}, {}, {}
    for name, live_cols in inputs.items():
        X = matrix(df, encoder, live_cols)
        model = RandomForestQuantileRegressor(**params, n_jobs=-1, random_state=0).fit(X[is_fit], y[is_fit])
        q = model.predict(X[cal], quantiles=QUANTILES)
        shifts[name] = conformal_shift(q[:, 0], q[:, 2], y[cal])
        new_scores[name] = score(model, shifts[name], X[test], y[test])
        forests[name] = model
        print(f"forest {name}: {new_scores[name]} (shift {shifts[name]:+.3f}) [{time.time() - t0:.0f}s]")

    # the live model, scored on the same test days, minus any it may have been trained on
    current_dir = Path(args.current_dir) if args.current_dir else None
    current = load_model_dir(current_dir)
    current_scores = None
    if current is not None:
        cur_meta, cur_forests = current
        after = pd.Timestamp(cur_meta["trained_through"]) if cur_meta.get("trained_through") else None
        if after is None:
            print("live model has no 'trained_through' date; comparing on all test days (may favour it)")
        unseen = is_test & (df["service_date"] > after).to_numpy() if after is not None else is_test
        unseen = capped(unseen, MAX_SCORE_ROWS, seed=4)
        current_scores = {} if unseen.sum() >= 1000 else None
        if current_scores is None:
            print(f"only {unseen.sum()} test buses after the live model's training data; no comparison")
        for name, saved in cur_forests.items() if current_scores is not None else []:
            if name not in inputs:
                continue  # a forest this script doesn't train (e.g. an old 60-min one)
            live_cols = inputs.get(name)
            X = matrix(df.loc[unseen], saved["encoder"], None if live_cols is None else live_cols.loc[unseen], cur_meta)
            current_scores[name] = score(saved["model"], cur_meta["shift"][name], X, y[unseen])
            # the new forest on exactly the same buses, so the comparison is like for like
            Xn = matrix(df.loc[unseen], encoder, None if live_cols is None else live_cols.loc[unseen])
            new_scores[name]["same_days_as_live"] = score(forests[name], shifts[name], Xn, y[unseen])
        print(f"live model ({current_dir}): {current_scores}")
    comparable = {n: s.get("same_days_as_live", s) | {"cover_%": s["cover_%"]} for n, s in new_scores.items()}
    decision = gate(comparable, current_scores)
    # MBTA published nothing new and the training code is the same: the new model would be the live one again. A model
    # without a features_version predates it (version 1).
    if (current is not None and current[0].get("snapshot_id") == snapshot_id
            and current[0].get("features_version", 1) == FEATURES_VERSION):
        decision["promote"] = False
        decision["checks"].append({"forest": "all", "ok": False,
                                   "reasons": ["same data snapshot and training code as the live model"]})

    out = Path(args.models_root) / snapshot_id / "live_model" / args.run_id
    out.mkdir(parents=True, exist_ok=True)
    encoder_meta = {"categorical": CATEGORICAL, "numeric": NUMERIC, "live": TRIP_LIVE}
    for name, model in forests.items():
        joblib.dump({"model": model, "encoder": encoder}, out / f"live_forest_{name}.joblib", compress=3)
    meta = {"snapshot_id": snapshot_id, "run_id": args.run_id, "features_version": FEATURES_VERSION,
            "trained_through": f"{df['service_date'].max():%Y-%m-%d}",
            "level": LEVEL, "quantiles": QUANTILES, "params": params, "missing": MISSING, **encoder_meta,
            "horizons": HORIZONS, "no_live_after_min": NO_LIVE_AFTER, "shift": shifts}
    (out / "live_forest.json").write_text(json.dumps(meta, indent=2))
    lookups.write(df, out)  # stop details and ride times from the same data, so they switch together with the forests
    metrics = {"snapshot_id": snapshot_id, "run_id": args.run_id, "test": new_scores, "live_model": current_scores,
               "live_model_dir": str(current_dir) if current_dir else None,
               "rows": {"fit": int(is_fit.sum()), "calibration": int(is_cal.sum()), "test": int(is_test.sum())},
               "seconds": round(time.time() - t0)}
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2))

    run_dir = Path(args.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    decision |= {"candidate_dir": str(out), "live_model_dir": str(current_dir) if current_dir else None,
                 "snapshot_id": snapshot_id, "run_id": args.run_id}
    (run_dir / "decision.json").write_text(json.dumps(decision, indent=2))
    print(("PROMOTE" if decision["promote"] else "KEEP the live model") + f": {out}")
    for c in decision["checks"]:
        print(f"  {c['forest']}: {'ok' if c['ok'] else '; '.join(c['reasons'])}")
    log_to_wandb({"snapshot_id": snapshot_id, "run_id": args.run_id, "params": params, "rows": metrics["rows"]},
                 {"decision": decision, "metrics": metrics})


if __name__ == "__main__":
    main()
