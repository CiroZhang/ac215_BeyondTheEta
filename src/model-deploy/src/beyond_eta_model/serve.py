from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .predict import load, load_live, load_model, predict


# Runs once when the service starts: loads all models and lookup files into memory (~1.5 GB, a few seconds).
# Why Cloud Run needs 2 GiB, and why the first request after the service has been idle (a cold start) is slow.
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load weights once at startup so the first request is fast."""
    load_live()
    for name in ("random_forest", "mlp"):
        load_model(name)
    for name in ("ranges.json", "stop_lookup.json", "ride_times.json"):
        load(name)
    yield


app = FastAPI(title="Beyond ETA model", lifespan=lifespan)


# The shape of one /predict request; FastAPI checks every request against it.
# Also what the interactive docs at /docs show; the api sends trips in exactly this shape.
class Trip(BaseModel):
    route: str  # "1", "66", "70" or "86"
    start_id: str  # MBTA stop where you get on
    stop_id: str  # MBTA stop where you get off
    scheduled: str  # timetable time at start_id, e.g. "2026-10-20T08:15" (Boston time if no offset)


# GET /health: answers "ok" once the service is up and the models are loaded.
# Docker Compose waits for it before starting the api; handy for checking the Cloud Run service by hand.
@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# POST /predict: takes one trip or a list, runs predict(), and turns a bad stop or route into HTTP 400.
# The model service's only real endpoint; the api calls it (MODEL_URL) for every route it shows in a chat reply.
@app.post("/predict")
def predict_trips(trips: Trip | list[Trip], model: Literal["live_forest", "random_forest", "mlp"] = "live_forest") -> list[dict]:
    batch = trips if isinstance(trips, list) else [trips]
    try:
        return predict([t.model_dump() for t in batch], model)
    except ValueError as e:  # unknown stop, or a route that does not go between the two stops
        raise HTTPException(status_code=400, detail=str(e)) from e
