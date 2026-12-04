# Checks which MBTA service alerts reach the rider and Gemini (alerts.py): only those that touch a proposed route, in
# effect when the trip starts, and nothing when there are none or the MBTA's alerts can't be reached.
from fastapi.testclient import TestClient

from beyond_eta_api.app import app

client = TestClient(app)


# One alert as the MBTA's API sends it: its kind, its text, the routes (and stops) it is about, and when it applies.
def alert(id, effect, entities, start="2026-11-01T00:00:00-04:00", end=None):
    return {"id": id, "attributes": {"effect": effect, "header": f"{effect} text", "informed_entity": entities,
                                     "active_period": [{"start": start, "end": end}]}}


# SEC -> Widener at 8:00 offers Bus 66 and Bus 86, both from N Harvard St @ Western Ave (2561) to Harvard (76123).
# Kept: a delay on the whole 66, and a stop move on the 86 at 2561 (where you get on). Left out: a stop move on the 86
# at a stop you don't use, a delay on Bus 1 (not proposed), and a 66 detour that only starts the next day.
def test_only_alerts_on_the_proposed_routes_reach_the_page_and_gemini(gemini, services):
    services.alerts = [
        alert("delay66", "DELAY", [{"route": "66"}]),
        alert("move86", "STOP_MOVE", [{"route": "86", "stop": "2561"}]),
        alert("elsewhere86", "STOP_CLOSURE", [{"route": "86", "stop": "99999"}]),
        alert("bus1", "DELAY", [{"route": "1"}]),
        alert("later66", "DETOUR", [{"route": "66"}], start="2026-11-03T05:00:00-05:00"),
    ]
    data = client.post("/chat", json={"message": "SEC to Widener at 8"}).json()
    assert [(a["id"], a["affects"], a["effect"]) for a in data["alerts"]] == [
        ("delay66", ["Bus 66"], "Delay"), ("move86", ["Bus 86"], "Stop move")]
    assert gemini.facts()["service_alerts"] == [
        {"affects": ["Bus 66"], "effect": "Delay", "header": "DELAY text"},
        {"affects": ["Bus 86"], "effect": "Stop move", "header": "STOP_MOVE text"}]
    assert sum("/alerts" in url for url in services.urls()) == 1  # one call for all routes


# With no alert on the trip's routes, Gemini isn't told about alerts at all (nothing to talk about).
def test_no_alerts_means_nothing_for_gemini(gemini, services):
    services.alerts = [alert("bus1", "DELAY", [{"route": "1"}])]
    data = client.post("/chat", json={"message": "SEC to Widener at 8"}).json()
    assert data["alerts"] == []
    assert "service_alerts" not in gemini.facts()


# The MBTA's alerts can't be reached: the routes still come back, the page is told the alerts are unknown (None), and
# the failure is remembered for 2 minutes, so the next chat doesn't ask again.
def test_alerts_down_still_gives_routes_and_isnt_asked_again(gemini, services):
    services.fail["alerts"] = 1
    data = client.post("/chat", json={"message": "SEC to Widener at 8"}).json()
    assert data["alerts"] is None and len(data["trips"][0]["routes"]) == 3
    assert "service_alerts" not in gemini.facts()
    client.post("/chat", json={"message": "and again"})
    assert sum("/alerts" in url for url in services.urls()) == 1


# SEC -> Widener rides the 66 and 86 Outbound (MBTA direction_id 0). Left out: a 66 detour for Inbound only
# (direction_id 1) and one cancelled 66 trip (we can't tell if it's the rider's bus). Kept: a 66 delay for Outbound.
# An alert in a shape we don't expect (no header) is skipped, without breaking the chat.
def test_direction_single_trip_and_odd_alerts(gemini, services):
    services.alerts = [
        alert("inbound66", "DETOUR", [{"route": "66", "direction_id": 1}]),
        alert("cancelled66", "CANCELLATION", [{"route": "66", "trip": "66-123"}]),
        alert("outbound66", "DELAY", [{"route": "66", "direction_id": 0}]),
        {"id": "odd", "attributes": {"effect": "DELAY", "informed_entity": [{"route": "86"}]}},  # no header
    ]
    data = client.post("/chat", json={"message": "SEC to Widener at 8"}).json()
    assert [a["id"] for a in data["alerts"]] == ["outbound66"]
    assert data["trips"][0]["routes"]


# Gemini's "closest listed place" is plain text: a value that isn't one of our places is ignored (the place is then not
# covered), instead of making the whole reading fail.
def test_a_closest_place_not_in_the_list_is_ignored(gemini, services):
    from beyond_eta_api.schemas import TripRequest
    gemini.trip = TripRequest(origin="other", destination="Widener Library", leave_at="08:00", route=None,
                              origin_as_written="somewhere odd", origin_near="Not A Real Place")
    client.post("/chat", json={"message": "somewhere odd to Widener"})
    assert gemini.facts()["not_covered"] == ["start"]
