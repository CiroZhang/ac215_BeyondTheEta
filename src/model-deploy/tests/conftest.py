# The four live forests are ~90 MB each and kept in Cloud Storage, not git (README.md, Weights). When they are missing,
# as in CI or a fresh clone, these tests build small stand-in forests with the same layout and settings, so the serving
# code is still tested end to end. With the real forests in weights/, the tests use those instead.
import atexit
import json
import os
import shutil
import tempfile
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

WEIGHTS = Path(__file__).resolve().parents[1] / "weights"


def stand_in_weights() -> Path:
    """A copy of weights/ plus small live forests trained on made-up data where the bus runs as late as it does now."""
    from quantile_forest import RandomForestQuantileRegressor
    from sklearn.preprocessing import OrdinalEncoder

    meta = json.loads((WEIGHTS / "live_forest.json").read_text())
    out = Path(tempfile.mkdtemp(prefix="weights-"))
    atexit.register(shutil.rmtree, out, ignore_errors=True)
    for f in WEIGHTS.iterdir():
        if f.is_file():
            shutil.copy(f, out / f.name)

    rng = np.random.default_rng(0)
    n = 400
    stops = [k.split("|") for k in json.loads((WEIGHTS / "stop_lookup.json").read_text())]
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


# Runs before the test files import beyond_eta_model, which reads WEIGHTS_DIR once at import.
_names = json.loads((WEIGHTS / "live_forest.json").read_text())["shift"]
if "WEIGHTS_DIR" not in os.environ and not all((WEIGHTS / f"live_forest_{n}.joblib").exists() for n in _names):
    os.environ["WEIGHTS_DIR"] = str(stand_in_weights())
