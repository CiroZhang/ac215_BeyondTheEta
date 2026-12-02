"""Does the random-by-day split leak information between nearby days? A forward-in-time check.

The served model is tested on random whole days (train_live.split_days), so a test day usually has training days right
next to it. If nearby days share something the features can pick up (a detour, roadworks, a timetable change), the
random-day test would look better than real use, where the model only ever predicts days after its training data.

So the same four forests (5, 15, 30 min and no live data), with exactly train_live.py's features, PARAMS, conformal
shift and score(), are trained and tested three ways on one 14-month snapshot (Sep 2025 - Oct 2026):

  A. forward:      fit on Sep 2025 - Aug 2026 (12 months; a random fifth of those days, seed 1, calibrates the shift),
                   test on Sep - Oct 2026, the 2 months after. No test day has a training day after it, so nothing can
                   leak from the future or from a neighbouring day. This is also how the model is used.
  B. random 14:    train_live.split_days on all 14 months (test 1/4 of days, seed 0; calibration 1/5 of the rest).
  C. random 12:    train_live.split_days on the 12 training months only (test days inside Sep 2025 - Aug 2026).

To separate leakage from season, B is also scored on its test days that fall in Sep - Oct 2026 ("B on Sep-Oct 2026"),
and A on exactly those same buses: same days, same season; the only difference is that B trained on the days around
them and A did not. Two more runs tell "a neighbouring day leaks" apart from "the buses changed over time":

  D. random weeks: like B but whole weeks (Mon-Sun) are held out, so most test days have no training day next to them.
                   If neighbouring days leaked, D would be clearly worse than B.
  A2. forward, calibrated on the latest month: fit on Sep 2025 - Jul 2026, conformal shift from Aug 2026, test Sep -
                   Oct 2026 (does a recent calibration month fix the coverage of the forward test?).

Run with the model-training environment (~10-20 min, all CPU cores), from src/model-training:
  nice -n 10 uv run python ../../research/model/temporal_check.py --data-dir <dir with processed/LATEST -> 14-month snapshot>
Writes research/model/output/temporal_check.json.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from quantile_forest import RandomForestQuantileRegressor
from sklearn.preprocessing import OrdinalEncoder

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src" / "model-training" / "src"))  # the pipeline's own code

from features import CATEGORICAL, live_features, load_snapshot  # noqa: E402
from train_live import HORIZONS, PARAMS, QUANTILES, TRIP_LIVE, conformal_shift, matrix, score, split_days  # noqa: E402

TRAIN_END = pd.Timestamp("2026-08-31")   # last training day of the forward split
TEST_START, TEST_END = pd.Timestamp("2026-09-01"), pd.Timestamp("2026-10-31")


def forward_split(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fit / calibration / test masks for the forward split: calibration is a random fifth of the training days (seed 1,
    as split_days picks it), test is every day of Sep - Oct 2026."""
    date = df["service_date"]
    train_days = np.sort(date[date <= TRAIN_END].unique())
    cal_days = np.random.default_rng(1).choice(train_days, size=len(train_days) // 5, replace=False)
    is_cal = date.isin(cal_days).to_numpy()
    is_test = ((date >= TEST_START) & (date <= TEST_END)).to_numpy()
    return (date <= TRAIN_END).to_numpy() & ~is_cal, is_cal, is_test


def week_split(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """split_days with whole weeks instead of days: a quarter of the weeks are test (seed 0), a fifth of the rest
    calibration (seed 1)."""
    week = df["service_date"].dt.to_period("W-SUN").astype(str)
    weeks = np.sort(week.unique())
    test = np.random.default_rng(0).choice(weeks, size=len(weeks) // 4, replace=False)
    rest = np.setdiff1d(weeks, test)
    cal = np.random.default_rng(1).choice(rest, size=len(rest) // 5, replace=False)
    is_test, is_cal = week.isin(test).to_numpy(), week.isin(cal).to_numpy()
    return ~is_test & ~is_cal, is_cal, is_test


def run(df: pd.DataFrame, live: dict, y: np.ndarray, masks, extra: dict | None = None) -> dict:
    """Train and calibrate the four forests on one split, as train_live.main() does; score on the test rows (and on any
    extra row sets given). Returns {forest: scores}."""
    is_fit, is_cal, is_test = masks
    encoder = OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1).fit(df.loc[is_fit, CATEGORICAL])
    out = {}
    for name, live_cols in live.items():
        X = matrix(df, encoder, live_cols)
        model = RandomForestQuantileRegressor(**PARAMS, n_jobs=-1, random_state=0).fit(X[is_fit], y[is_fit])
        q = model.predict(X[is_cal], quantiles=QUANTILES)
        shift = conformal_shift(q[:, 0], q[:, 2], y[is_cal])
        median = model.predict(X[is_test], quantiles=0.5)
        out[name] = score(model, shift, X[is_test], y[is_test]) | {"shift": shift,
                                                                   "bias_min": float((median - y[is_test]).mean())}
        for label, rows in (extra or {}).items():
            out[name][label] = score(model, shift, X[rows], y[rows])
        print(f"  forest {name}: {out[name]}", flush=True)
        del model
    return out


def days_info(df: pd.DataFrame, masks) -> dict:
    d = df["service_date"]
    return {part: {"rows": int(m.sum()), "days": int(d[m].nunique()),
                   "first": f"{d[m].min():%Y-%m-%d}", "last": f"{d[m].max():%Y-%m-%d}"}
            for part, m in zip(["fit", "calibration", "test"], masks)}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", required=True)
    p.add_argument("--out", default=str(HERE / "output" / "temporal_check.json"))
    args = p.parse_args()
    t0 = time.time()
    snapshot_id, df = load_snapshot(Path(args.data_dir))
    first, last = df["service_date"].min(), df["service_date"].max()
    print(f"snapshot {snapshot_id}: {len(df):,} rows, {first:%Y-%m-%d} to {last:%Y-%m-%d}")
    assert first == pd.Timestamp("2025-09-01") and last == TEST_END, "expected a Sep 2025 - Oct 2026 snapshot"
    y = df["delay_min"].to_numpy()
    # live inputs only look backwards in time (features.live_features asserts it), so computing them once on the whole
    # snapshot gives every row the same values it would get in any of the splits
    live = {str(h): live_features(df, h)[TRIP_LIVE] for h in HORIZONS} | {"none": None}
    print(f"live features [{time.time() - t0:.0f}s]")

    results = {"snapshot_id": snapshot_id, "date_range": [f"{first:%Y-%m-%d}", f"{last:%Y-%m-%d}"],
               "params": PARAMS, "splits": {}}
    in_test_months = ((df["service_date"] >= TEST_START) & (df["service_date"] <= TEST_END)).to_numpy()

    # B and D first: their Sep-Oct 2026 test days are also scored by A, like for like
    b = split_days(df)
    b_late = b[2] & in_test_months
    print(f"B random days, 14 months: {days_info(df, b)}")
    results["splits"]["B_random_14m"] = {"days": days_info(df, b),
                                         "forests": run(df, live, y, b, {"test_sep_oct_2026": b_late})}

    d = week_split(df)
    d_late = d[2] & in_test_months
    print(f"D random weeks, 14 months: {days_info(df, d)}")
    results["splits"]["D_random_weeks_14m"] = {"days": days_info(df, d),
                                               "forests": run(df, live, y, d, {"test_sep_oct_2026": d_late})}

    a = forward_split(df)
    october = (df["service_date"] >= pd.Timestamp("2026-10-01")).to_numpy()
    print(f"A forward: {days_info(df, a)}")
    results["splits"]["A_forward"] = {"days": days_info(df, a),
                                      "calibration": "random fifth of the 12 training months' days (seed 1)",
                                      "forests": run(df, live, y, a, {"same_rows_as_B_sep_oct_2026": b_late,
                                                                         "same_rows_as_D_sep_oct_2026": d_late,
                                                                         "sep_2026": a[2] & ~october, "oct_2026": a[2] & october})}

    a2 = (df["service_date"] < pd.Timestamp("2026-08-01")).to_numpy(), \
        ((df["service_date"] >= pd.Timestamp("2026-08-01")) & (df["service_date"] <= TRAIN_END)).to_numpy(), a[2]
    print(f"A2 forward, calibrated on Aug 2026: {days_info(df, a2)}")
    results["splits"]["A2_forward_cal_aug"] = {"days": days_info(df, a2), "calibration": "Aug 2026",
                                               "forests": run(df, live, y, a2)}

    # C: split_days on the 12 training months only
    twelve = (df["service_date"] <= TRAIN_END).to_numpy()
    sub = df.loc[twelve].reset_index(drop=True)
    live_sub = {k: None if v is None else v.loc[twelve].reset_index(drop=True) for k, v in live.items()}
    c = split_days(sub)
    print(f"C random days, 12 months: {days_info(sub, c)}")
    results["splits"]["C_random_12m"] = {"days": days_info(sub, c), "forests": run(sub, live_sub, y[twelve], c)}

    # how different the test periods are on their own (season): mean and spread of delay
    results["delay_by_period"] = {
        label: {"mean_min": round(float(y[m].mean()), 3), "std_min": round(float(y[m].std()), 3), "rows": int(m.sum())}
        for label, m in [("Sep 2025 - Aug 2026", twelve), ("Sep - Oct 2026", in_test_months),
                         ("Sep - Oct 2025", ((df["service_date"] <= pd.Timestamp("2025-10-31"))).to_numpy())]}
    month = df["service_date"].dt.strftime("%Y-%m")
    results["mean_delay_by_month"] = {m: round(float(v), 3) for m, v in df.groupby(month)["delay_min"].mean().items()}
    results["seconds"] = round(time.time() - t0)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(results, indent=2))
    print(f"wrote {args.out} [{time.time() - t0:.0f}s]")


if __name__ == "__main__":
    main()
