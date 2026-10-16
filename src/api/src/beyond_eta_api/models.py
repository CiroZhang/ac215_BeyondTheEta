"""Request and response shapes. FastAPI checks every request and response against these."""
from typing import Literal

from pydantic import BaseModel, Field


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


class ReliabilityResponse(BaseModel):
    origin: str
    destination: str
    routes: list[Route]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    # the browser sends its local time, since the server's clock may be in another time zone
    leave_at: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class ChatResponse(BaseModel):
    reply: str
    trip: Trip | None = None
    routes: list[Route] = []
    focus: str | None = None  # route the reply is about, for the page to highlight
