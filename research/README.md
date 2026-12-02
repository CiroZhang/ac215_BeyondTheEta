# Research

Exploration, experiments and milestone evidence behind the design. **Nothing here runs in the app or the pipeline**;
the code that does is in [`../src`](../src). Each result below is the reason for a choice in the served model.

| Folder / file | What it is | Result used in the app |
|---|---|---|
| `data/explore_month.py` | First look at one month of MBTA arrivals (routes 1, 66, 70, 86): headway vs schedule trips, delay by hour | Routes 1 and 66 run almost entirely on headways (judged by the wait between buses, not the timetable); delay peaks at 5-6 PM |
| `model/baseline.ipynb` | Milestone 2: split, baselines, MLP and random forest, fixed-offset 80% range. Log: `model/logs/training_log.txt` | Random forest MAE 4.06 min: the bar the live model had to beat |
| `model/export_predictions.ipynb` | Each Milestone 2 model's prediction for every Oct-Dec 2025 test row next to the actual delay (`model/output/test_predictions_*.parquet`) | Lets `baseline.ipynb`'s numbers be checked row by row |
| `model/improvements.ipynb` | Random-by-day split checked for leakage; weather (Open-Meteo) and live features added. Log: `model/logs/improvements_log.txt` | Live features cut MAE 30% (4.06 -> 2.85); weather adds nothing |
| `model/intervals.ipynb` | Adaptive 80% range: quantile forest + conformal calibration vs the MLP and other ways of making a range; leaf size, rows per tree, trees. Log: `model/logs/intervals_log.txt` | The served model type and its settings (100 trees, leaf >= 10, 20% of rows per tree) |
| `model/live_model.ipynb` | One forest per horizon vs one forest with "minutes ahead"; which forest to use between horizons; only the live data the MBTA API can give. Log: `model/logs/live_model_log.txt` | Four forests (5, 15, 30 min, none), "next horizon up" rule; trained the first served model (`ff5237b7d195`) |
| `model/experiments_live.py` | The same design checks rerun on the pipeline's 12-month window (below). Output: `model/output/experiments_live.json` | Weather stays out, 100 trees, keep the conformal shift |
| `model/temporal_check.py` | Random-day split vs a forward-in-time test (train Sep 2025 - Aug 2026, test Sep - Oct 2026) and a random-week split (below). Output: `model/output/temporal_check.json` | No leakage between nearby days; the next two months were 0.05-0.14 min harder (buses ran later), which monthly retraining is for |
| `model/leakage_test.ipynb` | **Leakage test**, the short version to show: random whole weeks vs random days (no leakage between nearby days), and the next two months on the same buses (within 3-8 seconds). Reads `model/output/temporal_check.json` | The random-day split's scores hold up |
| `rag-ms2/` | Milestone 2 RAG run: full log and the PDFs behind the example retrieval | - |

## Run
The model notebooks use the `model-training` environment (it has Jupyter) and import its `src/features.py`:
```bash
cd src/model-training && uv sync
uv run jupyter lab ../../research/model                                 # open a notebook
uv run jupyter nbconvert --to notebook --execute --inplace ../../research/model/live_model.ipynb   # ~15 min
uv run python ../../research/model/experiments_live.py --data-dir ../../data                        # ~5 min
```
They read `data/` at the repo root and write their logs to `model/logs/` and models to `data/models/<snapshot>/`.

## Design checks on the 12-month window (`model/experiments_live.py`)
On the snapshot the pipeline now trains on (`a0064dacec00`, Nov 2025 - Oct 2026, 483k test buses), with the served
settings and split, for the 15-min forest and the one without live data (5 and 30 behave like 15):

| | 15 min: MAE | 80% range covers | width | No live data: MAE | covers | width |
|---|---|---|---|---|---|---|
| **Served:** 100 trees, 10th-90th + conformal shift | **2.816** | 79.6% | 8.74 | **3.981** | 79.2% | 12.22 |
| + weather (7 hourly columns) | 2.840 | 79.4% | 8.84 | 4.116 | 79.1% | 12.78 |
| 300 trees | 2.802 | 79.6% | 8.66 | 3.962 | 79.2% | 12.14 |
| 10th-90th, no shift | 2.816 | 80.4% | 8.84 | 3.981 | 79.4% | 12.25 |
| 7.5th-92.5th, no shift | 2.816 | 85.2% | 10.17 | 3.981 | 84.3% | 14.09 |

- **Weather makes it worse**, even while it snows (15 min: 4.41 -> 4.59; no live data: 6.04 -> 6.47) and on rainy hours.
  With whole days held out, weather mostly tells the forest which day a bus is on, and those days are not in the test
  set; how late this bus is right now already carries the weather's effect. So the model leaves it out, and the
  forecast is only shown to the rider.
- **More trees** gain 0.01-0.02 min for 3x the training time and 3x the model size (~270 MB per forest; four of them
  would not fit the service's 2 GiB). Not worth it.
- **The forest's own 10th-90th range is already honest** (79-80% without any shift); a wider percentile range
  overshoots to 85%. The conformal shift is tiny (-0.02 to -0.08 min here) and stays as a guarantee: it is recomputed
  each month on that month's calibration days, so if the data drifts the range is corrected before the gate checks it.

## Leakage check: random days vs forward in time (`model/temporal_check.py`)
The served model is tested on random whole days, so most test days have training days right next to them. To check
that this does not flatter it, the four served forests (same features, settings, conformal shift and `score()` as
`train_live.py`) were trained on a 14-month snapshot (`1f7706097619`, Sep 2025 - Oct 2026, built by the data step with
`WINDOW_MONTHS=14` in a scratch folder) in five ways. Each cell is MAE (min) / % inside the 80% range / range width (min):

| Split | test buses | 5 min | 15 min | 30 min | No live data |
|---|---|---|---|---|---|
| **B. random days, 14 months** (served split) | 567k | 2.120 / 80.3 / 6.65 | 2.776 / 80.4 / 8.82 | 3.524 / 80.5 / 11.20 | 3.949 / 80.5 / 12.45 |
| D. random whole weeks, 14 months | 549k | 2.130 / 80.5 / 6.61 | 2.787 / 80.9 / 8.79 | 3.490 / 81.4 / 11.20 | 3.873 / 81.7 / 12.49 |
| C. random days, the 12 training months only | 470k | 2.205 / 80.4 / 6.60 | 2.848 / 80.5 / 8.70 | 3.585 / 80.9 / 11.11 | 3.991 / 81.0 / 12.32 |
| **A. forward:** fit Sep 2025 - Aug 2026, test Sep - Oct 2026 | 344k | 2.299 / 78.5 / 6.69 | 3.034 / 78.1 / 8.77 | 3.850 / 77.7 / 10.94 | 4.343 / 77.1 / 12.08 |
| A2. forward, shift calibrated on Aug 2026 only | 344k | 2.299 / 77.9 / 6.60 | 3.034 / 77.2 / 8.65 | 3.852 / 76.3 / 10.70 | 4.347 / 75.8 / 11.83 |
| *Same buses:* B on its Sep - Oct 2026 test days | 104k | 2.283 / 79.5 / 6.80 | 3.007 / 79.5 / 8.98 | 3.807 / 79.7 / 11.25 | 4.291 / 79.5 / 12.45 |
| A on those same buses | 104k | 2.333 / 77.8 / 6.66 | 3.070 / 77.5 / 8.71 | 3.904 / 77.2 / 10.88 | 4.427 / 76.6 / 12.05 |
| *Same buses:* D on its Sep - Oct 2026 test weeks | 72k | 2.131 / 80.5 / 6.65 | 2.830 / 80.8 / 8.88 | 3.549 / 81.3 / 11.26 | 3.973 / 81.6 / 12.54 |
| A on those same buses | 72k | 2.180 / 79.2 / 6.56 | 2.893 / 78.9 / 8.70 | 3.653 / 79.0 / 10.92 | 4.111 / 78.6 / 12.09 |

A's calibration days are a random fifth of the 12 training months' days (seed 1, as `split_days`); A2 uses August.

- **No leakage between nearby days.** Holding out whole weeks (D), so most test days have no training day beside
  them, gives the same errors as random days (B): within 0.08 min, either way, and 80-82% coverage. If neighbouring
  days leaked, D would be clearly worse.
- **The next two months were harder, by a fixed amount, for a different reason.** On the same Sep - Oct 2026 buses
  the forward model is 0.05 (5 min) to 0.14 (no live data) min worse than a model that saw other days of those months,
  and that gap is the same whether those days were next to the test day (B) or a week or more away (D). The buses
  simply ran later: average delay 3.49 min in Sep - Oct 2026 vs 2.12 over the training year (2.78 in Sep - Oct 2025),
  and the forward model's median falls short of the actual delay by 0.85-2.12 min on average there, against 0.39-0.84 on
  the random-day test days. The model has no
  month input, so a new level of lateness only reaches it by retraining. The gap does not grow from September to
  October (5 min: 2.28 -> 2.31).
- **Coverage drops to 77-78.5% on the forward test** (the shift can't anticipate later buses; calibrating on August
  alone is worse, 76-78%). This is the case the monthly pipeline covers: it retrains on the latest 12 months and its
  gate rejects any model outside 77-83% on its test days. The live features carry most of the shift: the 5-min
  forest loses only 0.05 min.
- So the random-day numbers we report are not inflated by nearby days; for the month after training expect them to be
  up to ~0.1 min (live forests) or ~0.15 min (no live data) worse when the buses' overall lateness changes, as in fall 2026.

## Bus ID: available, not used yet
The MBTA arrival CSVs we train on have no bus number, only `half_trip_id`. MBTA's LAMP project does publish one:
`https://performancedata.mbta.com/lamp/tableau/bus/LAMP_ALL_Bus_Events.parquet` (public, 9.2 GB, 118M rows, every bus
stop event from 2025-12-19 to today; `LAMP_RECENT_Bus_Events.parquet` is the last 7 days, 178 MB). Each row has
`vehicle_label` (the bus number, e.g. 1725), `block_id` (the bus's day of work, e.g. `C01-8`), the GTFS `trip_id`, stop,
and scheduled and actual times. Live, the MBTA V3 `vehicles` API gives the same `label` for the bus on a trip.

In the week of Nov 22-28, 2026, 373 different buses ran on our four routes, a bus covered a median of 5 trips a day, and
93% of blocks were run by one bus all day. So the useful input is probably not the bus number itself (any bus can run
any route), but **how late the same bus finished its previous trip** (same `block_id`): a bus that ends one trip 10 min
late usually starts the next one late, which our live inputs can't see before the trip starts. Using it needs the LAMP
file as a second data source (joined on route, stop and scheduled time, since our CSVs have no `trip_id`) and only
covers Dec 2025 onward; left for later.
