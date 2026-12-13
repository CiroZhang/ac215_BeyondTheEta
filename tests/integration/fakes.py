"""Stand-ins for the outside services the api calls, for the integration tests (only the Python standard library).

One small HTTP server on port 9000 answers as:
- Gemini (POST /gemini/v1beta/models/<model>:generateContent). Reading a message: a message naming Widener gives the
  trip from the SEC to Widener Library at 08:00; any other message names no places (small talk). Writing the reply:
  always REPLY.
- the MBTA (GET /mbta/schedules, /mbta/alerts): a bus every 10 minutes (at :05, :15, ...) from the time asked, on the
  day asked, due at the stop where you get off 7 minutes after it leaves; no alerts.
- the walking router (GET /walk/<from>;<to>): 40 minutes, so a bus is the recommended route; the address search (GET /geocode): nothing found.
GET /requests lists every request received, so the tests can check the api really called each service.
Started by tests/integration/docker-compose.yml; the api is pointed here with MBTA_URL, GEMINI_BASE_URL,
WALK_ROUTER_URL and GEOCODER_URL.
"""
import json
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

SEC = "Harvard Science and Engineering Complex"
WIDENER = "Widener Library"
REPLY = "Take Bus 66 from the SEC; it is the surest way to Widener. (integration test reply)"
RIDE_MIN = 7
WALK_MIN = 40  # longer than the buses, so a bus is recommended and its stops are searched in rag
received: list[dict] = []


# What it does: Boston's UTC offset on a day: -04:00 from the second Sunday of March to the first Sunday of November.
# In the project: The MBTA writes its times with Boston's offset, and the api reads them the same way.
def boston_offset(day: date) -> str:
    march, november = date(day.year, 3, 8), date(day.year, 11, 1)
    starts = march + timedelta(days=(6 - march.weekday()) % 7)
    ends = november + timedelta(days=(6 - november.weekday()) % 7)
    return "-04:00" if starts <= day < ends else "-05:00"


# What it does: A service-day time (minutes after midnight, 24:00 and up after midnight) as the MBTA writes it.
def mbta_time(day: date, minutes: int) -> str:
    moment = datetime.combine(day, datetime.min.time()) + timedelta(minutes=minutes)
    return moment.strftime("%Y-%m-%dT%H:%M:%S") + boston_offset(moment.date())


# What it does: What Gemini answers: the trip fields (as JSON text) when asked to read a message, else the reply.
def gemini(body: dict) -> dict:
    config = body.get("generationConfig") or {}
    if config.get("responseMimeType") == "application/json":
        text = " ".join(part.get("text", "") for item in body.get("contents", []) for part in item.get("parts", []))
        message = text.rsplit("New message", 1)[-1].lower()
        trip = "widener" in message
        answer = json.dumps({"origin": SEC if trip else None, "destination": WIDENER if trip else None, "stops": [],
                             "leave_at": "08:00" if trip else None, "route": None})
    else:
        answer = REPLY
    return {"candidates": [{"content": {"role": "model", "parts": [{"text": answer}]}, "finishReason": "STOP", "index": 0}],
            "modelVersion": "fake-gemini"}


# What it does: The MBTA's schedules: three departures after filter[min_time], or one trip's arrival (filter[trip]).
def schedules(query: dict) -> dict:
    day = date.fromisoformat(query["filter[date]"][0])
    if "filter[trip]" in query:  # trip IDs here are "<route>-<departure minute>"
        departed = int(query["filter[trip]"][0].rsplit("-", 1)[1])
        return {"data": [{"attributes": {"arrival_time": mbta_time(day, departed + RIDE_MIN)}}]}
    hours, minutes = map(int, query["filter[min_time]"][0].split(":"))
    first = hours * 60 + minutes
    first += (5 - first) % 10  # the next bus at :05, :15, ...
    route = query["filter[route]"][0]
    return {"data": [{"attributes": {"departure_time": mbta_time(day, t)},
                      "relationships": {"trip": {"data": {"id": f"{route}-{t}"}}}} for t in range(first, first + 30, 10)]}


class Handler(BaseHTTPRequestHandler):
    def answer(self, body, status: int = 200) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802 (the name http.server calls)
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        if url.path == "/health":
            return self.answer({"status": "ok"})
        if url.path == "/requests":
            return self.answer(received)
        received.append({"method": "GET", "path": url.path})
        if url.path == "/mbta/schedules":
            return self.answer(schedules(query))
        if url.path == "/mbta/alerts":
            return self.answer({"data": []})
        if url.path.startswith("/walk/"):
            return self.answer({"code": "Ok", "routes": [{"duration": WALK_MIN * 60, "geometry": ""}]})
        if url.path == "/geocode":
            return self.answer([])
        return self.answer({"error": f"no fake for {url.path}"}, 404)

    def do_POST(self):  # noqa: N802
        url = urlsplit(self.path)
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        received.append({"method": "POST", "path": url.path})
        if url.path.startswith("/gemini/") and url.path.endswith(":generateContent"):
            return self.answer(gemini(body))
        return self.answer({"error": f"no fake for {url.path}"}, 404)

    def log_message(self, format, *args):  # noqa: A002 - keep CI logs to the requests themselves
        print(f"fakes: {self.command} {self.path}", flush=True)


if __name__ == "__main__":
    print("fakes listening on :9000", flush=True)
    ThreadingHTTPServer(("0.0.0.0", 9000), Handler).serve_forever()
