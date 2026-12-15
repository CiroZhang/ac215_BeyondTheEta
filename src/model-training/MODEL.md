# The live model

A short reference for the model that `train_live.py` trains and [`../model-deploy`](../model-deploy/README.md) serves.
How to run training is in [`README.md`](README.md). The experiments behind each choice are in [`../../research`](../../research/README.md).

## Contents
1. [What it predicts](#1-what-it-predicts)
2. [Features](#2-features)
3. [Model](#3-model)
4. [Which forest answers](#4-which-forest-answers)
5. [Training data and split](#5-training-data-and-split)
6. [Calibration](#6-calibration)
7. [Go-live gate](#7-go-live-gate)
8. [Current scores](#8-current-scores)
9. [The model folder](#9-the-model-folder)
10. [Where it is defined](#10-where-it-is-defined)

## 1. What it predicts
- **Target:** `delay_min`, the actual minus the scheduled arrival at a timepoint stop, in minutes. A negative value means early.
- **Output:** a **usual** delay (the median) and an **80% range** (the 10th to 90th percentile, calibrated). The model service adds them to the scheduled time, giving a predicted arrival and the latest likely arrival.

## 2. Features
Every feature is known before the bus reaches the stop. The categorical columns are ordinal-encoded, and missing values become `-999`.

| Group | Feature | Meaning |
| --- | --- | --- |
| Categorical | `route` | Bus route |
| | `direction_id` | 0 outbound, 1 inbound |
| | `stop_id` | MBTA timepoint stop |
| | `standard_type` | Headway trip or schedule trip |
| | `point_type` | Start, mid or end point of the trip |
| | `day_of_week` | `"0"` to `"6"` (`FEATURES_VERSION = 2` fixed the `"2.0"` bug) |
| Numeric | `time_point_order` | Position of the stop in the trip |
| | `sched_min` | Scheduled minutes since midnight, Boston time |
| | `hour_sin`, `hour_cos` | Time of day on a circle, so 23:59 sits next to 00:00 |
| Live (5, 15 and 30 min forests only) | `live_trip_delay` | How late this bus is now |
| | `live_trip_age_min` | How old that reading is |
| | `live_trip_stops_ago` | How many timepoints the bus still has to pass |

In training, the live features are rebuilt as they would have been known *N* minutes before the scheduled time. They use only arrivals before that moment, and `features.py` asserts this.

**Not used:** weather (`w_*`), the previous bus at the stop (`live_stop_prev_*`) and the route's recent delay (`live_route_*`). The research tried them: weather made the scores worse, and the other two can't be computed live, because the service keeps no log of the day's arrivals.

## 3. Model
- **Type:** a quantile regression forest (`RandomForestQuantileRegressor` from `quantile-forest`). It returns any percentile of the delays of similar past buses.
- **Four forests:** 5, 15 and 30 minutes ahead, with the 10 base features plus 3 live ones, and one with **no live data** (10 features).
- **Settings:** 100 trees, at least 10 buses per leaf, 20% of the rows per tree, capped at 250,000 rows per tree. Each forest is about 90–140 MB.

## 4. Which forest answers
The service rounds up to the next horizon, using how far ahead the bus is due:

| Minutes ahead | Forest |
| --- | --- |
| ≤ 5 | 5 min |
| 6–15 | 15 min |
| 16–30 | 30 min |
| > 30, another day, or no live reading | No live data |

## 5. Training data and split
- **Data:** the latest **12 months** of MBTA arrivals for the 30 routes, from the `data` step's snapshot. It is retrained every month by the [pipeline](../pipeline/README.md).
- **Split by whole days, at random:** a quarter of the days for testing (seed 0), and a fifth of the rest for calibration (seed 1). Every other day is used for training. Keeping days whole means one day's traffic and weather never appears on both sides. [`research/model/leakage_test.ipynb`](../../research/model/leakage_test.ipynb) checks that this split doesn't leak.

## 6. Calibration
**Split conformal:** each forest's 10th–90th range is shifted until 80% of the calibration buses fall inside it. The shift is saved per forest in `live_forest.json`. It is usually tiny, around −0.02 to −0.08 min, because the raw range already holds about 80%. Because the shift is recomputed every month, any drift in the data is corrected before the gate checks the model.

## 7. Go-live gate
The new model replaces the live one only if:
- **every** forest's range holds **77–83%** of the test buses;
- **no** forest is more than **0.05 min** worse (MAE) than the live model, on the same test days, counting only days after the live model's `trained_through`;
- the data is **newer** than the live model's. A newer `features_version` also counts, which allows a fix to the training code.

Otherwise the live model is kept. The decision and the reasons are written to `decision.json`.

## 8. Current scores
Live since Dec 2, trained on Nov 2025 – Oct 2026 (snapshot `42bf66d69fab`). The scores are on its held-out test days:

| Forest | MAE (min) | Inside the 80% range | Width (min) |
| --- | --- | --- | --- |
| 5 min | 2.25 | 79.7% | 7.0 |
| 15 min | 2.92 | 79.6% | 9.1 |
| 30 min | 3.50 | 79.4% | 10.8 |
| No live data | 3.71 | 79.2% | 11.4 |

The baseline to beat was the Milestone 2 random forest, with an MAE of 4.06 and no live data.

## 9. The model folder
`models/<snapshot>/live_model/<run>/` in `gs://beyond-the-eta-ml`:

| File | Contents |
| --- | --- |
| `live_forest_{5,15,30,none}.joblib` | The four forests, each saved with its category encoder |
| `live_forest.json` | Feature lists, settings, quantiles, conformal shifts, horizons, `features_version`, `trained_through` |
| `stop_lookup.json`, `ride_times.json` | Stop details, and median scheduled ride times between timepoints |
| `metrics.json` | Test-day scores per forest |

The model service loads the folder named by `LIVE_MODEL_DIR`, so switching models doesn't need a new image.

## 10. Where it is defined
| What | Where |
| --- | --- |
| Feature lists, `FEATURES_VERSION`, live features | `src/features.py` |
| Served live features, forest settings, split, gate | `src/train_live.py` (`TRIP_LIVE`, `PARAMS`, `split_days()`, `COVERAGE_OK`, `MAE_TOLERANCE`) |
| Forest choice at serving time | `../model-deploy` (see its README, "How a prediction is made") |
| Why these choices | `research/model/live_model.ipynb`, `intervals.ipynb`, `improvements.ipynb` |
