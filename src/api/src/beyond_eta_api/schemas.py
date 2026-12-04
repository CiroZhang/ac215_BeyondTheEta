# Describes the shape of every piece of data the api receives, sends back, or gets from Gemini.
# FastAPI checks requests and responses against these classes, and chat.py, reliability.py and rag.py build them.
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from .stops_table import PLACES, RIDES

# The bus routes the app covers, from its trip table (RIDES in stops_table.py), in number order: "1", "8", ..., "CT3".
ROUTES = sorted({route for route, _ in RIDES}, key=lambda r: (not r.isdigit(), int(r) if r.isdigit() else 0, r))

# A place name Gemini may give: one from our list, or "other" for a place we don't cover.
PlaceName = Literal[tuple(PLACES) + ("other",)]


# One part of a route, such as the walk to the stop or the bus ride, with its usual and latest minutes.
# reliability.py makes the legs, and score() adds them up into a Route.
class Leg(BaseModel):
    label: str
    med: int  # usual minutes
    p90: int  # latest minutes (90th percentile)


# One way to make the trip (a bus, two buses with a change, or walking), with its legs, totals, reliability level and
# line on the map.
# Built by score() in reliability.py, sorted by ranked_routes(), and drawn by the page.
class Route(BaseModel):
    name: str
    path: list[list[float]]  # [latitude, longitude] points along the streets: start, walk, bus(es), walk, destination.
    bus: list[list[int]] | None  # [start, end] indexes in path of each bus part (two with a change; None for walking).
    departures: list[str]  # Scheduled departures displayed as "HH:MM".
    legs: list[Leg]
    med: int
    p90: int
    level: Literal["High", "Medium", "Low"] | None  # None: the model couldn't be reached, so times are the MBTA timetable's.


# A place from our list with its coordinates. find_place() in places.py builds these for the start and the destination.
class Place(BaseModel):
    name: str
    lat: float
    lon: float


# The trip being planned: where from, where to, and when you leave. Each route carries its own line for the map.
# Built by plan_trip() in chat.py and sent to the page.
class Trip(BaseModel):
    origin: str
    destination: str
    leave_at: str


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


# The trip details Gemini reads out of a message: the places (with any stops on the way), the leave time and the route
# asked about. chat_reply() asks Gemini to answer in exactly this shape, then plan_trip() looks the places up.
class TripRequest(BaseModel):
    origin: PlaceName | None  # None when no start was given, or it could mean several places.
    stops: list[PlaceName] = []  # places to go through on the way, in order ("MIT to Widener to the SEC": Widener)
    destination: PlaceName | None
    leave_at: str | None  # The requested clock time, expected as "HH:MM".
    route: Literal[tuple(f"Bus {r}" for r in ROUTES) + ("Walk",)] | None
    # The start and destination as the user wrote them ("Canaday Hall", "1 Oxford St"). When a place isn't in our list
    # (origin or destination is "other"), plan_trip() looks this text up by address instead.
    origin_as_written: str | None = None
    destination_as_written: str | None = None
    # Gemini's best guess at a place that isn't in our list, so a typo or a vague name still works: the full, correctly
    # spelled name and street address ("Conant Hall, 36 Oxford St, Cambridge, MA" for "connant hall"), searched when what
    # the user wrote isn't found; and, as a last resort, the listed place closest to it.
    origin_search: str | None = None
    destination_search: str | None = None
    # Plain text, not the list of places, so an odd value here can't make the whole reading fail; plan_trip() uses it
    # only if it is a listed place.
    origin_near: str | None = None
    destination_near: str | None = None


# One passage from a past Cambridge construction report, with the report's name, page and link.
# construction_notices() in rag.py builds these from the search results of Leo's rag container.
class Notice(BaseModel):
    text: str
    report: str  # The report name, such as "2025 Week of May 5".
    page: int
    url: str  # The source report's PDF address.


# One leg of a trip with its ranked routes and the route the page should highlight (a trip with stops has several legs).
# plan_trip() in chat.py builds one per leg that has routes.
class TripPlan(BaseModel):
    trip: Trip
    routes: list[Route]
    focus: str  # The route name the page should highlight.


# An MBTA service alert that touches a proposed route: a delay or detour on its bus, or a stop moved or closed where you
# get on or off. alerts.py builds these; the page shows them and adds them to the routes' lines.
class Alert(BaseModel):
    id: str
    affects: list[str]  # the proposed routes it touches, by name ("Bus 66", "Bus 66 → Bus 1")
    effect: str  # the MBTA's kind of alert, e.g. "Delay", "Detour", "Stop move"
    header: str  # the MBTA's own text


# Everything /chat sends back to the page: the reply, each leg's trip and ranked routes, the notices and the MBTA alerts
# on the proposed routes (None: the MBTA's alerts couldn't be reached). chat_reply() builds it. A reply without routes
# (small talk, a missing place) has an empty trips list.
class ChatResponse(BaseModel):
    reply: str
    trips: list[TripPlan] = []
    notices: list[Notice] = []
    alerts: list[Alert] | None = []
