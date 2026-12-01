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
from features import CATEGORICAL, NUMERIC, live_features, load_snapshot

TRIP_LIVE = ["live_trip_delay", "live_trip_age_min", "live_trip_stops_ago"]  # what the MBTA live API can give
HORIZONS = [5, 15, 30]   # served forests; beyond 30 min the forest without live data answers
NO_LIVE_AFTER = 30
LEVEL = 0.8
QUANTILES = [0.1, 0.5, 0.9]
PARAMS = dict(n_estimators=100, min_samples_leaf=10, max_samples=0.2)  # intervals.ipynb, section 3
MISSING = -999.0
MAE_TOLERANCE = 0.05     # minutes a new forest may be worse than the live one and still go live
COVERAGE_OK = (77.0, 83.0)  # % of test buses inside the 80% range


# Splits the snapshot's days at random into fit / calibration / test (a quarter of days to test, a fifth of the rest to calibrate).
# Step 1 of main(); whole days stay together so one day's buses never sit on both sides, the same split as live_model.ipynb.
def split_days(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    days = np.sort(df["service_date"].unique())
    test_days = np.random.default_rng(0).choice(days, size=len(days) // 4, replace=False)
    rest = np.setdiff1d(days, test_days)
    cal_days = np.random.default_rng(1).choice(rest, size=len(rest) // 5, replace=False)
    is_test = df["service_date"].isin(test_days).to_numpy()
    is_cal = df["service_date"].isin(cal_days).to_numpy()
    return ~is_test & ~is_cal, is_cal, is_test


# Builds the model's input table: category codes, numeric base features and the live columns, with missing values as -999.
# Used for training and scoring in main(); built with the encoder of the model being scored, so the live and new models each use their own codes.
def matrix(df: pd.DataFrame, encoder, live: pd.DataFrame | None, meta: dict | None = None) -> np.ndarray:
    categorical = meta["categorical"] if meta else CATEGORICAL
    numeric = meta["numeric"] if meta else NUMERIC
    parts = [encoder.transform(df[categorical]), df[numeric].to_numpy(float)]
    if live is not None:
        parts.append(live.to_numpy(float))
    return np.nan_to_num(np.column_stack(parts), nan=MISSING)


# Finds how far to widen (or narrow) the 10th-90th percentile range so 80% of calibration buses land inside.
# Gives each forest its calibrated 80% range; the shift is saved in live_forest.json and the model service applies it to every answer.
def conformal_shift(lo: np.ndarray, hi: np.ndarray, y: np.ndarray, level: float = LEVEL) -> float:
    s = np.maximum(lo - y, y - hi)
    return float(np.quantile(s, min(1.0, np.ceil((len(s) + 1) * level) / len(s))))


# Measures one forest on a set of buses: MAE of the median, share inside the shifted range, and the range's width.
# main() scores the new forests and the live model with it on the same test days; the numbers feed the gate and metrics.json.
def score(model, shift: float, X: np.ndarray, y: np.ndarray) -> dict:
    q = model.predict(X, quantiles=QUANTILES)
    lo, hi = q[:, 0] - shift, q[:, 2] + shift
    return {"mae_min": float(np.abs(q[:, 1] - y).mean()), "cover_%": float(100 * ((y >= lo) & (y <= hi)).mean()),
            "width_min": float((hi - lo).mean()), "rows": int(len(y))}


# Loads a saved model folder (live_forest.json and its four forests); None if the folder has no model.
# Opens the model being served now, so main() can score it on the same test days as the new one.
def load_model_dir(path: Path | None) -> tuple[dict, dict] | None:
    if path is None or not (path / "live_forest.json").exists():
        return None
    meta = json.loads((path / "live_forest.json").read_text())
    return meta, {name: joblib.load(path / f"live_forest_{name}.joblib") for name in meta["shift"]}


# Applies the go-live rule: every forest covers 77-83% of test buses and is at most 0.05 min worse (MAE) than the live one.
# The pipeline's main safety check; its decision, with a reason per forest, goes into decision.json, which the promote step reads.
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


# Logs the run's settings, scores and decision to W&B, reading the key from Secret Manager on Vertex AI; skips if there is no key.
# Optional tracking at the end of main(); a missing key never stops training.
def log_to_wandb(config: dict, summary: dict) -> None:
    if not os.environ.get("WANDB_API_KEY") and os.environ.get("WANDB_SECRET"):
        try:
            from google.cloud import secretmanager
            secret = secretmanager.SecretManagerServiceClient().access_secret_version(name=os.environ["WANDB_SECRET"])
            os.environ["WANDB_API_KEY"] = secret.payload.data.decode()
        except Exception as e:  # noqa: BLE001 - tracking is optional; never fail the training over it
            print(f"W&B key unavailable ({e}); not logging this run")
    if not os.environ.get("WANDB_API_KEY"):
        print("no W&B key; not logging this run")
        return
    import wandb
    run = wandb.init(entity="beyond-the-eta", project="beyond-the-eta", job_type="live-model", config=config)
    for check in summary["decision"]["checks"]:
        run.log({f"{check['forest']}/{k}": v for k, v in check["new"].items()} |
                {f"{check['forest']}/live_{k}": v for k, v in (check["live"] or {}).items()})
    run.summary.update(summary)
    run.finish()


# Runs the whole training step: load the snapshot, train and calibrate four forests, score them against the live model, decide, save.
# The entry point of the pipeline's train_live step each month; writes the new model folder and decision.json for promote.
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

    forests, shifts, new_scores = {}, {}, {}
    for name, live_cols in inputs.items():
        X = matrix(df, encoder, live_cols)
        model = RandomForestQuantileRegressor(**PARAMS, n_jobs=-1, random_state=0).fit(X[is_fit], y[is_fit])
        q = model.predict(X[is_cal], quantiles=QUANTILES)
        shifts[name] = conformal_shift(q[:, 0], q[:, 2], y[is_cal])
        new_scores[name] = score(model, shifts[name], X[is_test], y[is_test])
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
    if current is not None and current[0].get("snapshot_id") == snapshot_id:
        decision["promote"] = False  # MBTA published nothing new: same data as the live model, nothing to switch
        decision["checks"].append({"forest": "all", "ok": False, "reasons": ["same data snapshot as the live model"]})

    out = Path(args.models_root) / snapshot_id / "live_model" / args.run_id
    out.mkdir(parents=True, exist_ok=True)
    encoder_meta = {"categorical": CATEGORICAL, "numeric": NUMERIC, "live": TRIP_LIVE}
    for name, model in forests.items():
        joblib.dump({"model": model, "encoder": encoder}, out / f"live_forest_{name}.joblib", compress=3)
    meta = {"snapshot_id": snapshot_id, "run_id": args.run_id, "trained_through": f"{df['service_date'].max():%Y-%m-%d}",
            "level": LEVEL, "quantiles": QUANTILES, "params": PARAMS, "missing": MISSING, **encoder_meta,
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
    log_to_wandb({"snapshot_id": snapshot_id, "run_id": args.run_id, "params": PARAMS, "rows": metrics["rows"]},
                 {"decision": decision, "metrics": metrics})


if __name__ == "__main__":
    main()
