# The service loads one model folder (LIVE_MODEL_DIR): live_forest.json, four forests (~90 MB each) and the two lookup
# tables. Real folders are in Cloud Storage, not git. If weights/ holds a complete one (downloaded by hand), the tests
# use it. Otherwise, as in CI or a fresh clone, they copy tests/fixtures/model/ (the first live model's settings and
# lookup tables, small and in git) and add small stand-in forests with the same layout, so the serving code is still
# tested end to end.
import atexit
import json
import os
import shutil
import tempfile
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
WEIGHTS = HERE.parent / "weights"
FIXTURE = HERE / "fixtures" / "model"


# What it does: Copies the fixture folder to a temp folder and trains four tiny quantile forests (10 trees, 400 made-up
#   buses) where the bus arrives about as late as its live reading says, saved under the real file names.
# In the project: Gives the model-deploy tests a complete model folder without downloading 360 MB, so they run in CI;
#   the tests check the serving code (forest choice, live inputs, ranges, health), not the forests' accuracy.
def stand_in_model() -> Path:
    from quantile_forest import RandomForestQuantileRegressor
    from sklearn.preprocessing import OrdinalEncoder

    out = Path(tempfile.mkdtemp(prefix="model-"))
    atexit.register(shutil.rmtree, out, ignore_errors=True)
    for f in FIXTURE.iterdir():
        shutil.copy(f, out / f.name)
    meta = json.loads((out / "live_forest.json").read_text())

    rng = np.random.default_rng(0)
    n = 400
    stops = [k.split("|") for k in json.loads((out / "stop_lookup.json").read_text())]
    picked = [stops[i] for i in rng.integers(len(stops), size=n)]
    cats = pd.DataFrame({
        "route": [s[0] for s in picked],
        "direction_id": [s[1] for s in picked],
        "stop_id": [s[2] for s in picked],
        "standard_type": rng.choice(["Schedule", "Headway"], n),
        "point_type": rng.choice(["Startpoint", "Midpoint", "Endpoint"], n),
        "day_of_week": rng.integers(0, 7, n).astype(str),
    })[meta["categorical"]]
    encoder = OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1).fit(cats)
    base = np.column_stack([encoder.transform(cats), rng.random((n, len(meta["numeric"])))])
    delay = rng.uniform(-2, 20, n)
    live = np.column_stack([delay, rng.uniform(0, 5, n), rng.integers(0, 6, n)])
    no_reading = rng.random(n) < 0.3
    live[no_reading] = meta["missing"]
    y = np.where(no_reading, 1.0, delay) + rng.normal(0, 1, n)

    for name in meta["shift"]:
        X = base if name == "none" else np.column_stack([base, live])
        model = RandomForestQuantileRegressor(n_estimators=10, min_samples_leaf=5, random_state=0).fit(X, y)
        joblib.dump({"model": model, "encoder": encoder}, out / f"live_forest_{name}.joblib")
    return out


# What it does: True if weights/ holds a complete model folder: live_forest.json, the forests it names, and both lookups.
# In the project: Decides, before the tests import the service, whether to test with a real downloaded model or the
#   stand-in one.
def complete(folder: Path) -> bool:
    if not (folder / "live_forest.json").exists():
        return False
    names = json.loads((folder / "live_forest.json").read_text())["shift"]
    needed = [f"live_forest_{n}.joblib" for n in names] + ["stop_lookup.json", "ride_times.json"]
    return all((folder / f).exists() for f in needed)


# Runs before the test files import beyond_eta_model, which reads LIVE_MODEL_DIR once at import.
if "LIVE_MODEL_DIR" not in os.environ and not complete(WEIGHTS):
    os.environ["LIVE_MODEL_DIR"] = str(stand_in_model())
