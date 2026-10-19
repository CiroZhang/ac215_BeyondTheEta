# Shapes of the data going in and out
# FastAPI checks requests and responses against them
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints


class Leg(BaseModel):
    label: str
    med: int  # usual minutes (median)
    p90: int  # latest minutes (90th percentile)
    # bus legs only, the model's input
    route: str | None = None
    start_id: str | None = None
    end_id: str | None = None
    scheduled_time: str | None = None


class Route(BaseModel):
    name: str
    bus: list[int] | None  # bus part of the map line
    trips: int | None
    google: int  # Google's estimate, minutes
    departures: list[str]  # next scheduled buses, "HH:MM"
    street_names: list[str]
    legs: list[Leg]
    med: int
    p90: int
    level: Literal["High", "Medium", "Low"]


class Trip(BaseModel):
    origin: str
    destination: str
    leave_at: str
    path: list[list[float]]


class Turn(BaseModel):
    role: Literal["user", "app"]
    text: str


class ChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    history: list[Turn] = []  # the conversation so far


# What Gemini reads from the message (structured output)
class TripRequest(BaseModel):
    origin: Literal["SEC", "Widener", "other"] | None
    destination: Literal["SEC", "Widener", "other"] | None
    leave_at: str | None  # "HH:MM"
    route: Literal["Bus 66", "Bus 86", "Walk"] | None


class ChatResponse(BaseModel):
    reply: str
    trip: Trip | None = None
    routes: list[Route] = []
    focus: str | None = None  # route to highlight
    notices: list[dict] = []  # construction passages from the rag container
