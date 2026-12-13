"""Writes a small stand-in model folder for the model service in the integration tests.

The real live model (~360 MB) is in Cloud Storage, which CI can't reach. This uses the same builder as the model
service's own tests (src/model-deploy/tests/conftest.py: the first live model's lookup tables and settings, plus four
tiny forests with the real file names), so the real serving code runs against it.

Run from src/model-deploy (so the service's own packages are used):
    uv run --locked --no-dev python ../../tests/integration/make_model.py ../../tests/integration/model
"""
import os
import shutil
import sys
from pathlib import Path

os.environ["LIVE_MODEL_DIR"] = "unused"  # keeps conftest from building a folder of its own when imported
sys.path.insert(0, str(Path("tests").resolve()))

from conftest import stand_in_model  # noqa: E402

target = Path(sys.argv[1])
shutil.copytree(stand_in_model(), target, dirs_exist_ok=True)
print(f"stand-in model folder: {target} ({', '.join(sorted(p.name for p in target.iterdir()))})")
