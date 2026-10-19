"""Request and response shapes. FastAPI checks every request and response against these."""
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints


class Leg(BaseModel):
    label: str
    med: int  # usual minutes
    p90: int  # latest minutes (90th percentile)


class Route(BaseModel):
    name: str
    bus: list[int] | None  # start and end index of the bus stretch in the trip path
    trips: int | None  # past MBTA trips the numbers are based on
    google: int  # Google's single estimate, minutes
    every: int | None  # minutes between buses
    legs: list[Leg]
    med: int
    p90: int
    level: Literal["High", "Medium", "Low"]


class Trip(BaseModel):
    origin: str
    destination: str
    leave_at: str
    path: list[list[float]]


class ChatRequest(BaseModel):
    # surrounding spaces are removed before the length check, so a blank message is rejected
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class ChatResponse(BaseModel):
    reply: str
    trip: Trip | None = None
    routes: list[Route] = []
    focus: str | None = None  # route the reply is about, for the page to highlight
    notices: list[dict] = []  # construction notices from rag container
