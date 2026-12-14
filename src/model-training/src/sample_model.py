"""Builds the small sample model committed in src/model-deploy/sample_model/, so `docker compose up` works on a fresh
clone with no Google Cloud login and no model download.

Same inputs, forests, calibration and folder layout as train_live.py, only much smaller: 10 trees per forest, fitted
on a random sample of bus stops (a quantile forest keeps every row it was fitted on), so the folder is a few MB instead
of ~560 MB. Its ranges are calibrated to 80% like the real model's, but its errors are a little larger; the real model
is in gs://beyond-the-eta-ml/models/.

Run (from src/model-training), on a snapshot folder with all 30 routes:
  uv run python src/sample_model.py --data-dir ../../data --out ../model-deploy/sample_model
"""
import argparse
import json
from pathlib import Path

import joblib
import numpy as np
from quantile_forest import RandomForestQuantileRegressor
from sklearn.preprocessing import OrdinalEncoder

import lookups
from features import CATEGORICAL, FEATURES_VERSION, NUMERIC, live_features, load_snapshot
from train_live import (
    HORIZONS,
    LEVEL,
    MISSING,
    NO_LIVE_AFTER,
    QUANTILES,
    TRIP_LIVE,
    capped,
    conformal_shift,
    matrix,
    score,
    split_days,
)

PARAMS = dict(n_estimators=10, min_samples_leaf=50)
FIT_ROWS = 40_000
SCORE_ROWS = 50_000


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default="../../data")
    parser.add_argument("--out", default="../model-deploy/sample_model")
    args = parser.parse_args()

    snapshot_id, df = load_snapshot(Path(args.data_dir))
    is_fit, is_cal, is_test = split_days(df)
    y = df["delay_min"].to_numpy()
    encoder = OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1).fit(df.loc[is_fit, CATEGORICAL])
    fit = capped(is_fit, FIT_ROWS, seed=1)
    cal, test = capped(is_cal, SCORE_ROWS, seed=2), capped(is_test, SCORE_ROWS, seed=3)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    shifts, scores = {}, {}
    for name in [str(h) for h in HORIZONS] + ["none"]:
        live = None if name == "none" else live_features(df, int(name))[TRIP_LIVE]
        X = matrix(df, encoder, live)
        model = RandomForestQuantileRegressor(**PARAMS, n_jobs=-1, random_state=0).fit(X[fit], y[fit])
        q = model.predict(X[cal], quantiles=QUANTILES)
        shifts[name] = conformal_shift(q[:, 0], q[:, 2], y[cal])
        scores[name] = score(model, shifts[name], X[test], y[test])
        joblib.dump({"model": model, "encoder": encoder}, out / f"live_forest_{name}.joblib", compress=9)
        print(f"forest {name}: {scores[name]}")

    meta = {"snapshot_id": snapshot_id, "run_id": f"sample-{snapshot_id}", "features_version": FEATURES_VERSION,
            "trained_through": f"{df['service_date'].max():%Y-%m-%d}", "level": LEVEL, "quantiles": QUANTILES,
            "params": PARAMS | {"fit_rows": int(fit.sum())}, "missing": MISSING, "categorical": CATEGORICAL,
            "numeric": NUMERIC, "live": TRIP_LIVE,
            "horizons": HORIZONS, "no_live_after_min": NO_LIVE_AFTER, "shift": shifts}
    (out / "live_forest.json").write_text(json.dumps(meta, indent=2))
    (out / "metrics.json").write_text(json.dumps({"snapshot_id": snapshot_id, "test": scores}, indent=2))
    lookups.write(df, out)
    size = sum(f.stat().st_size for f in out.iterdir()) / 1e6
    print(f"sample model in {out}: {size:.1f} MB; mean MAE {np.mean([s['mae_min'] for s in scores.values()]):.2f} min")


if __name__ == "__main__":
    main()
