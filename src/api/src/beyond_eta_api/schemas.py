# Describes the shape of every piece of data the api receives, sends back, or gets from Gemini.
# FastAPI checks requests and responses against these classes, and chat.py, reliability.py and rag.py build them.
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints


# One part of a route, such as the walk to the stop or the bus ride, with its usual and latest minutes.
# reliability.py makes the legs, and score() adds them up into a Route.
class Leg(BaseModel):
    label: str
    med: int  # usual minutes
    p90: int  # latest minutes (90th percentile)


# One way to make the trip (Bus 66, Bus 86 or walking), with its legs, total times and reliability level.
# Built by score() in reliability.py, sorted by ranked_routes(), and drawn by the page.
class Route(BaseModel):
    name: str
    bus: list[int] | None  # Start and end indexes of the bus section on the map line.
    departures: list[str]  # Scheduled departures displayed as "HH:MM".
    legs: list[Leg]
    med: int
    p90: int
    level: Literal["High", "Medium", "Low"]


# The trip being planned: where from, where to, when you leave, and the line to draw on the map.
# Built at the end of chat_reply() in chat.py and sent to the page.
class Trip(BaseModel):
    origin: str
    destination: str
    leave_at: str
    path: list[list[float]]


# One earlier message in the conversation, written by the user or by the app.
# The page sends these as history, and chat_reply() passes them to Gemini so follow-up questions work.
class Turn(BaseModel):
    role: Literal["user", "app"]
    text: str


# What the page sends to /chat: the new message (1 to 500 characters) and the conversation so far.
# FastAPI rejects invalid messages or history with a 422 response before chat.py runs.
class ChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    history: list[Turn] = []  # Previous messages supplied by the browser.


# The trip details Gemini reads out of a message: the places, the leave time and the route asked about.
# chat_reply() asks Gemini to answer in exactly this shape, then uses it to build the routes.
class TripRequest(BaseModel):
    origin: Literal["SEC", "Widener", "other"] | None
    destination: Literal["SEC", "Widener", "other"] | None
    leave_at: str | None  # The requested clock time, expected as "HH:MM".
    route: Literal["Bus 66", "Bus 86", "Walk"] | None


# One passage from a past Cambridge construction report, with the report's name, page and link.
# construction_notices() in rag.py builds these from the search results of Leo's rag container.
class Notice(BaseModel):
    text: str
    report: str  # The report name, such as "2025 Week of May 5".
    page: int
    url: str  # The source report's PDF address.


# Everything /chat sends back to the page: the reply, the trip, the ranked routes and the notices.
# chat_reply() builds it. Reply-only responses retain empty lists and nulls for the page.
class ChatResponse(BaseModel):
    reply: str
    trip: Trip | None = None
    routes: list[Route] = []
    focus: str | None = None  # The route name the page should highlight.
    notices: list[Notice] = []
