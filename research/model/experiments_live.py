"""Two design checks for the served live model, on the pipeline's 12-month snapshot and its test days.

1. Weather: does adding Cambridge hourly weather (Open-Meteo archive) lower the error of the served forests?
2. Calibration: instead of the conformal shift on the 10th-90th percentile, would more trees, or reading a wider
   percentile range straight from the forest, give an honest 80% range by itself?

Same split, settings and live inputs as train_live.py (imported from src/model-training/src), so the numbers line up with
the pipeline's. Run with the model-training environment (~15 min, all CPU cores), from src/model-training:
  uv run python ../../research/model/experiments_live.py --data-dir ../../data
Writes research/model/output/experiments_live.json.
"""
import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
from quantile_forest import RandomForestQuantileRegressor
from sklearn.preprocessing import OrdinalEncoder

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src" / "model-training" / "src"))  # the pipeline's own code

from features import CATEGORICAL, live_features, load_snapshot  # noqa: E402
from train_live import PARAMS, TRIP_LIVE, conformal_shift, matrix, split_days  # noqa: E402

WEATHER = ["temperature_2m", "precipitation", "snowfall", "snow_depth", "wind_speed_10m", "precip_3h", "snow_24h"]
ARCHIVE = ("https://archive-api.open-meteo.com/v1/archive?latitude=42.37&longitude=-71.12&timezone=GMT"
           "&hourly=temperature_2m,precipitation,snowfall,snow_depth,wind_speed_10m&start_date={}&end_date={}")
FORESTS = {"15": 15, "none": None}   # one live forest and the one without live data; 5 and 30 behave like 15
QS = [0.05, 0.075, 0.1, 0.5, 0.9, 0.925, 0.95]


def weather(df: pd.DataFrame, cache: Path) -> pd.DataFrame:
    """Each bus's weather at its scheduled hour (UTC), plus rain over 3 h and snow over 24 h, as improvements.ipynb."""
    if not cache.exists():
        start, end = df["scheduled"].min() - pd.Timedelta(days=1), df["scheduled"].max()
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(urllib.request.urlopen(ARCHIVE.format(f"{start:%Y-%m-%d}", f"{end:%Y-%m-%d}"), timeout=120).read())
    w = pd.DataFrame(json.loads(cache.read_text())["hourly"])
    w["time"] = pd.to_datetime(w["time"], utc=True)
    w = w.set_index("time").sort_index()
    w["precip_3h"] = w["precipitation"].rolling(3, min_periods=1).sum()
    w["snow_24h"] = w["snowfall"].rolling(24, min_periods=1).sum()
    at = w.reindex(df["scheduled"].dt.floor("h").to_numpy())
    return pd.DataFrame({c: at[c].to_numpy() for c in WEATHER}, index=df.index)


def ranges(q: dict, y: np.ndarray, lo: float, hi: float, shift: float = 0.0) -> dict:
    a, b = q[lo] - shift, q[hi] + shift
    return {"cover_%": round(float(100 * ((y >= a) & (y <= b)).mean()), 2), "width_min": round(float((b - a).mean()), 3)}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", default="../../data")
    p.add_argument("--out", default=str(HERE / "output" / "experiments_live.json"))
    p.add_argument("--trees", type=int, nargs="+", default=[100, 300])
    args = p.parse_args()
    t0 = time.time()
    snapshot_id, df = load_snapshot(Path(args.data_dir))
    is_fit, is_cal, is_test = split_days(df)
    y = df["delay_min"].to_numpy()
    w = weather(df, Path(args.data_dir) / "external" / f"weather_cambridge_{snapshot_id}.json")
    snowing = (w["snowfall"] >= 0.5).to_numpy()
    rainy = (w["precipitation"] >= 1.0).to_numpy()
    enc = OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1).fit(df.loc[is_fit, CATEGORICAL])
    print(f"snapshot {snapshot_id}: {len(df):,} rows; snowing {snowing.mean():.2%}, rain >=1mm/h {rainy.mean():.2%}")

    results = {"snapshot_id": snapshot_id, "test_rows": int(is_test.sum()), "runs": []}
    for name, h in FORESTS.items():
        live = live_features(df, h)[TRIP_LIVE] if h else None
        base = matrix(df, enc, live)
        for variant, X in [("base", base), ("base+weather", np.column_stack([base, np.nan_to_num(w.to_numpy(float), nan=-999)]))]:
            for trees in args.trees if variant == "base" else args.trees[:1]:
                m = RandomForestQuantileRegressor(**(PARAMS | {"n_estimators": trees}), n_jobs=-1, random_state=0)
                m.fit(X[is_fit], y[is_fit])
                qc = dict(zip(QS, m.predict(X[is_cal], quantiles=QS).T))
                qt = dict(zip(QS, m.predict(X[is_test], quantiles=QS).T))
                shift = conformal_shift(qc[0.1], qc[0.9], y[is_cal])
                err = np.abs(qt[0.5] - y[is_test])
                run = {"forest": name, "features": variant, "trees": trees,
                       "mae_min": round(float(err.mean()), 4),
                       "mae_snowing": round(float(err[snowing[is_test]].mean()), 3),
                       "mae_rain": round(float(err[rainy[is_test]].mean()), 3),
                       "shift": round(shift, 3),
                       "range_10_90_raw": ranges(qt, y[is_test], 0.1, 0.9),
                       "range_10_90_shifted": ranges(qt, y[is_test], 0.1, 0.9, shift),
                       "range_7.5_92.5_raw": ranges(qt, y[is_test], 0.075, 0.925),
                       "range_5_95_raw": ranges(qt, y[is_test], 0.05, 0.95),
                       "seconds": round(time.time() - t0)}
                results["runs"].append(run)
                print(json.dumps(run))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(results, indent=2))
    print(f"wrote {args.out} [{time.time() - t0:.0f}s]")


if __name__ == "__main__":
    main()
