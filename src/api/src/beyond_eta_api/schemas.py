"""Request and response shapes. FastAPI checks every request and response against these."""
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints


class Leg(BaseModel):
    label: str
    med: int  # usual minutes
    p90: int  # latest minutes (90th percentile)
    # bus legs only: the model's input fields (bus route, MBTA stop IDs to get on and off at)
    route: str | None = None
    start_id: str | None = None
    end_id: str | None = None
    scheduled_time: str | None = None  # "HH:MM", the bus you catch


class Route(BaseModel):
    name: str
    bus: list[int] | None  # start and end index of the bus stretch in the trip path
    trips: int | None  # past MBTA trips the numbers are based on
    google: int  # Google's single estimate, minutes
    departures: list[str]  # next scheduled buses from the start stop, "HH:MM"
    street_names: list[str]  # streets the route uses, for the construction search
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


class TripRequest(BaseModel):
    """The trip fields Gemini reads from one message (structured output)."""
    about_trip: bool  # False for greetings and unrelated questions
    origin: Literal["SEC", "Widener", "other"] | None
    destination: Literal["SEC", "Widener", "other"] | None
    leave_at: str | None  # "HH:MM", 24-hour, if the message gives a time
    route: Literal["Bus 66", "Bus 86", "Walk"] | None  # if the message asks about one route


class ChatResponse(BaseModel):
    reply: str
    trip: Trip | None = None
    routes: list[Route] = []
    focus: str | None = None  # route the reply is about, for the page to highlight
