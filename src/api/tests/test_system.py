# System tests: a real Chrome opens the real page (src/frontend/index.html) and chats with the real api, the way a user
# would. Only the outside services are fake (conftest.py), so they run offline apart from the map tiles and Leaflet.
# The page and the api are served from one address, like nginx does, by a small server started for each test.
import io
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse

from beyond_eta_api import app as app_module
from beyond_eta_api import chat
from beyond_eta_api.app import app
from beyond_eta_api.schemas import ROUTES as ALL_ROUTES

sync_api = pytest.importorskip("playwright.sync_api")
PAGE = Path(__file__).resolve().parents[2] / "frontend" / "index.html"
HELPERS = PAGE.with_name("helpers.js")  # the page loads it first, as nginx serves it next to index.html


# Serves the page at /app (and its helpers.js) and everything else (/chat, /warm, /health) from the api, on a free local port.
# Gives back the page's address; the server stops when the test ends.
@pytest.fixture
def site(monkeypatch):
    monkeypatch.setattr(app_module, "urlopen", lambda url, timeout: io.BytesIO())  # /warm wakes nothing
    both = FastAPI()
    both.add_api_route("/app", lambda: FileResponse(PAGE))
    both.add_api_route("/helpers.js", lambda: FileResponse(HELPERS, media_type="text/javascript"))
    both.mount("/", app)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(both, port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/app"
    server.should_exit = True


WEATHER = "https://api.open-meteo.com/**"


# Opens Chrome (the installed Google Chrome, so no browser download is needed) with a fresh page, 1280 px wide (the
# two-column layout). The page's own calls to Open-Meteo are refused, so tests stay offline and the weather card shows its
# fallback; a test can answer them instead with page.route(). (The MBTA alerts come from the api, faked in conftest.py.)
@pytest.fixture
def page():
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.route(WEATHER, lambda route: route.abort())
        yield page
        browser.close()


# What it checks: a thinking bubble shows and Send is off while waiting; then the reply, its source, routes and a map.
# Why it matters: this is the main chat flow riders use; if it broke the page would be useless.
def test_a_question_shows_the_reply_routes_sources_and_map(site, page, gemini, monkeypatch):
    gemini_wait = threading.Event()

    def ask_gemini(*args, **kwargs):  # holds each Gemini call until the test has seen the thinking bubble
        gemini_wait.wait(5)
        return gemini.ask_gemini(*args, **kwargs)

    monkeypatch.setattr(chat, "ask_gemini", ask_gemini)
    page.goto(site)
    page.get_by_role("button", name="How do I get from the SEC to Widener Library?").click()
    sync_api.expect(page.locator(".thinking")).to_be_visible()
    sync_api.expect(page.locator("#send")).to_be_disabled()
    gemini_wait.set()

    sync_api.expect(page.locator(".msg.bot").last).to_have_text("Take Bus 66.")
    sync_api.expect(page.locator("#send")).to_be_enabled()
    sync_api.expect(page.locator(".sources a")).to_have_count(1)  # the one recent report naming Harvard Square
    assert page.locator(".sources a").first.get_attribute("href") == "https://example.org/nov9.pdf"
    sync_api.expect(page.locator(".results")).to_have_count(1)
    sync_api.expect(page.locator(".tl-row")).to_have_count(3)  # Bus 66, Walk, Bus 86
    sync_api.expect(page.locator(".tl-row.selected")).to_contain_text("Bus 66")
    sync_api.expect(page.locator(".results .trip")).to_have_text(
        "Harvard Science and Engineering Complex → Widener Library, leaving 8:00 AM")

    sync_api.expect(page.locator(".results .map")).to_be_hidden()
    page.get_by_role("button", name="Show map").click()
    sync_api.expect(page.locator(".results .map.leaflet-container")).to_be_visible()
    sync_api.expect(page.locator(".leaflet-overlay-pane path")).to_have_count(4)  # walk line, bus line, start, end
    page.get_by_role("button", name="Hide map").click()
    sync_api.expect(page.locator(".results .map")).to_be_hidden()


# What it checks: clicking a route selects it, Details shows its steps, and Back returns to the chat.
# Why it matters: riders use Details to see where to walk and which bus to take.
def test_route_details(site, page):
    page.goto(site)
    page.get_by_role("button", name="How do I get from the SEC to Widener Library?").click()
    page.locator(".tl-row", has_text="Walk").click()
    sync_api.expect(page.locator(".pick")).to_contain_text("Walking time is steady")
    page.locator(".pick button").click()
    sync_api.expect(page.locator("#dName")).to_have_text("Walk")
    sync_api.expect(page.locator("#dLegs")).to_contain_text("Walk to Widener Library")
    page.get_by_role("button", name="Back to chat").click()
    sync_api.expect(page.locator("#chat")).to_be_visible()


# What it checks: a reply without routes (start missing) adds no results, earlier results stay, and New chat clears all.
# Why it matters: riders must not lose earlier routes on a follow-up, and New chat must really start over.
def test_reply_without_routes_adds_no_results_and_new_chat_clears(site, page, gemini):
    page.goto(site)
    page.get_by_role("button", name="How do I get from the SEC to Widener Library?").click()
    sync_api.expect(page.locator(".results")).to_have_count(1)

    gemini.trip = gemini.trip.model_copy(update={"origin": None})
    gemini.reply = "Where are you starting from?"
    page.locator("#msg").fill("how do I get to Widener?")
    page.locator("#msg").press("Enter")
    sync_api.expect(page.locator(".msg.bot").last).to_have_text("Where are you starting from?")
    sync_api.expect(page.locator(".results")).to_have_count(1)

    page.get_by_role("button", name="New chat").click()
    sync_api.expect(page.locator(".msg")).to_have_count(0)
    sync_api.expect(page.locator("#examples")).to_be_visible()


# What it checks: a server error (500) and the chat limit (429) each show their own message, and Send works again after.
# Why it matters: riders know whether to retry now or wait, and aren't stuck with a dead Send button.
@pytest.mark.parametrize("status, detail, expected", [
    (500, "boom", "Something went wrong on our side. Please try again in a moment."),
    (429, "Too many requests right now. Please try again in a minute.",
     "Too many requests right now. Please try again in a minute."),
])
def test_errors_get_their_own_message(site, page, monkeypatch, status, detail, expected):
    from fastapi import HTTPException

    def failing(message, history):
        raise HTTPException(status_code=status, detail=detail)

    monkeypatch.setattr(app_module, "chat_reply", failing)
    page.goto(site)
    page.locator("#msg").fill("SEC to Widener")
    page.locator("#msg").press("Enter")
    sync_api.expect(page.locator(".msg.bot").last).to_have_text(expected)
    sync_api.expect(page.locator("#send")).to_be_enabled()


# What it checks: a trip with a stop shows one results block per leg, each labeled ("Leg 1 of 2") and with its own map.
# Why it matters: riders need to tell each leg's routes and map apart.
def test_a_trip_with_a_stop_shows_one_block_per_leg(site, page, gemini):
    gemini.trip = gemini.trip.model_copy(update={"stops": ["Widener Library"],
                                                 "destination": "Harvard Science and Engineering Complex"})
    page.goto(site)
    page.locator("#msg").fill("SEC to Widener and back")
    page.locator("#msg").press("Enter")
    sync_api.expect(page.locator(".results")).to_have_count(2)
    sync_api.expect(page.locator(".results .trip").first).to_contain_text("Leg 1 of 2: Harvard Science")
    sync_api.expect(page.locator(".results .trip").last).to_contain_text("Leg 2 of 2: Widener Library →")
    page.locator(".results").last.get_by_role("button", name="Show map").click()
    sync_api.expect(page.locator(".results").last.locator(".map.leaflet-container")).to_be_visible()
    sync_api.expect(page.locator(".results").first.locator(".map")).to_be_hidden()


# What it checks: a two-bus trip's map draws the walking line, both bus lines, and the start and end circles.
# Why it matters: riders need to see where they change buses.
def test_a_connection_shows_both_buses_on_the_map(site, page, gemini, services):
    services.schedule.update({"70": ["2026-11-02T08:50:00-05:00"], "1": ["2026-11-02T08:55:00-05:00"]})
    services.arrival.update({"70": ("2026-11-02T09:01-05:00", "2026-11-02T09:12-05:00"),
                             "1": ("2026-11-02T09:30-05:00", "2026-11-02T09:40-05:00")})
    gemini.trip = gemini.trip.model_copy(update={"origin": "Longwood Medical Area", "destination": "Central Square"})
    page.goto(site)
    page.locator("#msg").fill("Longwood to Central Square")
    page.locator("#msg").press("Enter")
    page.locator(".tl-row", has_text="Bus 66 → Bus 70").click()
    page.get_by_role("button", name="Show map").click()
    sync_api.expect(page.locator(".leaflet-overlay-pane path")).to_have_count(5)
    # Walking and the two-bus trips arrive far apart, so the time axis spaces its labels out instead of one every 5 min.
    assert 2 <= page.locator(".tl-axis span").count() <= 7


# What it checks: New chat while a question is being answered clears at once, and the late answer never appears.
# Why it matters: an old answer popping into a fresh chat would confuse riders.
def test_new_chat_while_waiting_cancels_the_question(site, page, gemini, monkeypatch):
    gemini_wait = threading.Event()

    def ask_gemini(*args, **kwargs):  # holds Gemini until New chat has been pressed
        gemini_wait.wait(5)
        return gemini.ask_gemini(*args, **kwargs)

    monkeypatch.setattr(chat, "ask_gemini", ask_gemini)
    page.goto(site)
    page.locator("#msg").fill("SEC to Widener")
    page.locator("#msg").press("Enter")
    sync_api.expect(page.locator(".thinking")).to_be_visible()
    page.get_by_role("button", name="New chat").click()
    sync_api.expect(page.locator(".msg")).to_have_count(0)
    sync_api.expect(page.locator("#send")).to_be_enabled()
    gemini_wait.set()
    page.wait_for_timeout(1500)  # long enough for the cancelled answer to have come back
    sync_api.expect(page.locator(".msg")).to_have_count(0)
    sync_api.expect(page.locator(".results")).to_have_count(0)


# What it checks: Coverage lists every route the api offers and no other, the count at the top matches, and Back works.
# Why it matters: riders must not be told we cover a route we don't, or miss one we do.
def test_coverage_lists_every_route_the_api_offers(site, page):
    page.goto(site)
    page.get_by_role("button", name="Coverage", exact=True).click()
    shown = set(page.locator("#places .rd").all_text_contents())
    assert shown == set(ALL_ROUTES)
    sync_api.expect(page.locator("#routeCount")).to_have_text(str(len(ALL_ROUTES)))
    page.get_by_role("button", name="Back to chat").click()
    sync_api.expect(page.locator("#chat")).to_be_visible()


# What it checks: "Need to be there by" rates routes by usual and latest arrival, names the safest, rejects far times.
# Why it matters: riders with a class or meeting need a route that gets them there even when it runs late.
def test_be_there_by_marks_each_route(site, page):
    # Leaving at 8:00, Bus 66 arrives 8:18-8:25, Walk 8:25-8:27, Bus 86 8:21-8:28 (conftest.py).
    page.goto(site)
    page.get_by_role("button", name="How do I get from the SEC to Widener Library?").click()
    page.locator(".deadline input").fill("08:26")
    page.locator(".deadline input").dispatch_event("change")
    sync_api.expect(page.locator(".tl-row", has_text="Bus 66").locator(".verdict")).to_have_text("Makes it · 1 min to spare")
    sync_api.expect(page.locator(".tl-row", has_text="Walk").locator(".verdict")).to_have_text("Usually makes it · up to 1 min late")
    sync_api.expect(page.locator(".tl-row", has_text="Bus 86").locator(".verdict")).to_contain_text("Usually makes it")
    sync_api.expect(page.locator(".dl-note")).to_contain_text("Bus 66 gets you there by 8:25 AM even when it runs late")
    sync_api.expect(page.locator(".tl-row.selected")).to_contain_text("Bus 66")  # the selection is kept
    page.locator(".deadline input").fill("06:00")  # 10 hours after leaving: not taken
    page.locator(".deadline input").dispatch_event("change")
    sync_api.expect(page.locator(".dl-note")).to_have_text("Pick a time within 3 hours after you leave (8:00 AM).")
    sync_api.expect(page.locator(".verdict")).to_have_count(0)


# What it checks: the follow-up buttons send a follow-up question (Trip back), and the trip is kept on the start screen.
# Why it matters: riders can ask for the trip back or repeat a trip in one click.
def test_follow_ups_and_recent_trips(site, page):
    page.goto(site)
    page.get_by_role("button", name="How do I get from the SEC to Widener Library?").click()
    sync_api.expect(page.locator(".follow button")).to_have_count(3)
    page.get_by_role("button", name="Trip back").click()
    sync_api.expect(page.locator(".msg.user").last).to_have_text(
        "And the trip back from Widener Library to Harvard Science and Engineering Complex?")
    page.get_by_role("button", name="New chat").click()
    sync_api.expect(page.locator(".shortcut")).to_have_count(1)
    sync_api.expect(page.locator(".shortcut")).to_contain_text("Harvard Science and Engineering Complex → Widener Library")


# What it checks: a shared link (?q=...) asks its question as soon as the page opens and shows the routes.
# Why it matters: a shared link that didn't ask would land people on an empty chat.
def test_shared_link_asks_its_question(site, page):
    page.goto(f"{site}?q=SEC%20to%20Widener%20at%208am")
    sync_api.expect(page.locator(".msg.user")).to_have_text("SEC to Widener at 8am")
    sync_api.expect(page.locator(".tl-row")).to_have_count(3)


# What it checks: the race puts a dot per route plus the selected route's "latest" dot, and labels each on arrival.
# Why it matters: the race shows riders how the routes really compare; wrong dots or order would mislead them.
def test_race_the_routes(site, page):
    page.emulate_media(reduced_motion="reduce")  # the race jumps to the end
    page.goto(site)
    page.get_by_role("button", name="How do I get from the SEC to Widener Library?").click()
    page.get_by_role("button", name="Show map").click()
    page.get_by_role("button", name="Race the routes").click()
    sync_api.expect(page.locator(".racer")).to_have_count(4)  # Bus 66, Walk, Bus 86, and Bus 66 if it runs late
    sync_api.expect(page.locator(".finish li")).to_have_count(4)
    sync_api.expect(page.locator(".finish li").first).to_contain_text("Bus 66")  # first to arrive, 8:18
    sync_api.expect(page.locator(".finish li").last).to_contain_text("8:25 AM")
    sync_api.expect(page.locator(".race-clock")).to_have_text("8:25 AM")  # the last to arrive: walking, and Bus 66 when late


# What it checks: Details shows each step's clock time (from 8:00) and the arrival range (9 in 10 trips by 8:25 AM).
# Why it matters: riders plan by clock times, so wrong ones could make them miss the bus.
def test_details_journey_times(site, page):
    page.goto(site)
    page.get_by_role("button", name="How do I get from the SEC to Widener Library?").click()
    page.locator(".pick button").click()
    sync_api.expect(page.locator("#dLegs .leg time").first).to_have_text("8:00")
    sync_api.expect(page.locator("#dLegs .leg.end")).to_contain_text("9 in 10 trips by 8:25 AM")



# A forecast for Cambridge (every hour from today 00:00 Boston time for 3 days), as the browser gets it.
def fake_forecast():
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    midnight = datetime.now(ZoneInfo("America/New_York")).replace(hour=0, minute=0, second=0, microsecond=0)
    hours = [(midnight + timedelta(hours=i)).strftime("%Y-%m-%dT%H:00") for i in range(72)]
    return {"current": {"temperature_2m": 34.2, "apparent_temperature": 27.9, "weather_code": 71, "is_day": 1, "wind_speed_10m": 9},
            "hourly": {"time": hours, "temperature_2m": [33.0] * 72, "weather_code": [73] * 72,
                       "precipitation_probability": [80] * 72, "snowfall": [0.8] * 72, "is_day": [1] * 72}}


# What it checks: weather now, next hours and at trip time (heavy-snow note), and only alerts on the trip's routes.
# Why it matters: riders see snow and their own routes' delays (the 66's, noted in its line), not Bus 1's.
def test_weather_alerts_and_route_lines(site, page, services):
    page.route(WEATHER, lambda route: route.fulfill(json=fake_forecast()))
    services.alerts = [
        {"id": "a", "attributes": {"effect": "DELAY", "header": "Route 66 is experiencing delays.", "informed_entity": [{"route": "66"}]}},
        {"id": "b", "attributes": {"effect": "DELAY", "header": "Route 1 is experiencing delays.", "informed_entity": [{"route": "1"}]}},
    ]
    page.goto(site)
    sync_api.expect(page.locator("#alertCard")).to_be_hidden()  # no trip yet
    sync_api.expect(page.locator("#wxTemp")).to_have_text("34°F")
    sync_api.expect(page.locator("#wxText")).to_contain_text("Light snow")
    sync_api.expect(page.locator("#wxHours > div")).to_have_count(8)
    sync_api.expect(page.locator("#wxWarn")).to_contain_text("Heavy snow in the next 12 hours")
    sync_api.expect(page.locator("#wxSay")).to_have_text(
        "Heavy snow right now ❄️ Buses tend to run late in this and the sidewalks will be slow going, so I'd leave a bit "
        "earlier just in case.")
    page.get_by_role("button", name="How do I get from the SEC to Widener Library?").click()
    sync_api.expect(page.locator(".wx-chip")).to_have_text("🌨️ 33°F")
    sync_api.expect(page.locator("#wxTrip")).to_contain_text("Heavy snow then, so leave a little early")
    sync_api.expect(page.locator("#wxSay")).to_contain_text("Heavy snow around 8:00 AM ❄️")
    sync_api.expect(page.locator(".tl-row").first.locator(".say")).to_have_text(
        "My pick. From Harvard Science and Engineering Complex, about 5 min on foot to the stop at N Harvard St @ Western Ave, "
        "catch the 8:05 AM bus, ride about 8 min (up to 15) and get off at Harvard, then about 5 min on foot to Widener Library. "
        "Even when it runs late you're there by 8:25 AM. ⚠ Heads up: the MBTA has posted a delay on this route (see MBTA alerts).")
    sync_api.expect(page.locator(".alert")).to_have_count(1)
    sync_api.expect(page.locator(".alert .kind")).to_have_text("66Delay")
    sync_api.expect(page.locator("#alertCount")).to_have_text("1")
    sync_api.expect(page.locator("#resultsArea .results")).to_have_count(1)  # on the right, next to the chat


# What it checks: when the MBTA alerts and the forecast can't be reached, each card says so and the chat still works.
# Why it matters: a side service failing must not stop riders from getting routes.
def test_side_cards_when_their_services_are_down(site, page, services):
    services.fail["alerts"] = 1
    page.goto(site)
    sync_api.expect(page.locator("#wxText")).to_have_text("The forecast can't be reached right now.")
    sync_api.expect(page.locator("#wxTemp")).to_have_text("--")
    page.get_by_role("button", name="How do I get from the SEC to Widener Library?").click()
    sync_api.expect(page.locator(".tl-row")).to_have_count(3)
    sync_api.expect(page.locator("#alerts")).to_have_text("MBTA alerts can't be reached right now.")
