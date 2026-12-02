# Checks the places list, finding the bus trips between two places, walking minutes, and the data in stops_table.py.
# Runs on the real lists (no fakes needed): these functions only compute, they call no outside service.
import pytest
from conftest import SEC, WIDENER

from beyond_eta_api import places
from beyond_eta_api.places import MAX_WALK_M, ON_PATH_M, bus_options, decode_polyline, find_place, meters, walk_minutes
from beyond_eta_api.stops_table import NICKNAMES, PLACES, RIDES, STOPS


def test_a_listed_place_has_its_coordinates_and_other_has_none():
    place = find_place(WIDENER)
    assert (place.name, place.lat, place.lon) == (WIDENER, *PLACES[WIDENER])
    assert find_place("other") is None


# Same stops as the old hand-typed table: get on at N Harvard St @ Western Ave (2561), get off at Harvard (76123).
# The walks along the streets (WALKS) take 5 minutes each (397 m and 390 m).
def test_sec_to_widener_finds_bus_66_and_86_with_their_stops():
    options = bus_options(find_place(SEC), find_place(WIDENER))
    assert [(o.route, o.start_id, o.end_id, o.walk_to_start, o.walk_from_end) for o in options] == [
        ("66", "2561", "76123", 5, 5),
        ("86", "2561", "76123", 5, 5),
    ]


# The bus line follows the MBTA's street path from the boarding stop to the last stop.
def test_bus_line_follows_the_street_path_between_the_two_stops():
    line = bus_options(find_place(SEC), find_place(WIDENER))[0].line
    assert len(line) > 10
    assert meters(line[0], STOPS["2561"][1:]) <= ON_PATH_M and meters(line[-1], STOPS["76123"][1:]) <= ON_PATH_M


# Without a street path that passes both stops, the line joins the timepoints the bus passes (Bus 86 via Mt Auburn St).
def test_without_a_street_path_the_line_joins_the_stops(monkeypatch):
    monkeypatch.setattr(places, "STREET_PATHS", {})
    lines = [o.line for o in bus_options(find_place(SEC), find_place(WIDENER))]
    stop = lambda stop_id: list(STOPS[stop_id][1:])  # noqa: E731
    assert lines == [[stop("2561"), stop("76123")], [stop("2561"), stop("2074"), stop("76123")]]


# Google's documented example of an encoded polyline.
def test_decoding_an_encoded_street_path():
    assert decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@") == [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]]


def test_each_direction_uses_its_own_stops():
    options = bus_options(find_place(WIDENER), find_place(SEC))
    assert {(o.route, o.start_id, o.end_id) for o in options} == {("66", "22549", "2553"), ("86", "22549", "2553")}


def test_no_option_when_no_bus_connects_the_two_places():
    assert bus_options(find_place("Watertown Square"), find_place("Coolidge Corner")) == []


@pytest.mark.parametrize("distance, minutes", [(0, 1), (30, 1), (300, 5), (1000, 16)])
def test_walking_minutes_add_the_detour_and_round(distance, minutes):
    assert walk_minutes(distance) == minutes


def test_distance_in_meters():
    assert round(meters((42.37, -71.12), (42.38, -71.12))) == 1113  # 0.01° north
    assert round(meters((42.37, -71.12), (42.37, -71.11))) == 822  # 0.01° east, shorter this far north


# The lists are generated, so these check that they still fit together after anyone edits or regenerates them.
def test_every_place_has_a_stop_within_walking_distance():
    far = [name for name, xy in PLACES.items() if min(meters(xy, stop[1:]) for stop in STOPS.values()) > MAX_WALK_M]
    assert far == []


def test_every_trip_uses_known_stops_and_every_nickname_a_listed_place():
    assert all(stop in STOPS for rides in RIDES.values() for pair in rides for stop in pair)
    assert all(name in PLACES for name in NICKNAMES.values())


# The walks to and from the bus follow the streets (WALKS), from the place to the stop; a pair that isn't saved falls
# back to the straight-line estimate.
def test_walks_to_and_from_stops_follow_the_streets():
    sec = find_place(SEC)
    seconds, path = places.place_walk(sec, "2561")
    assert (round(seconds / 60), path[0], path[-1]) == (5, [sec.lat, sec.lon], list(STOPS["2561"][1:]))
    assert len(path) > 3
    far_seconds, far_path = places.place_walk(sec, "64")  # Nubian: far, so not saved
    assert far_path == [[sec.lat, sec.lon], list(STOPS["64"][1:])] and far_seconds == walk_minutes(meters(far_path[0], far_path[1])) * 60


# No single bus connects Longwood and Central Square: the two quickest connections are the 66 then the 70 (changing at
# N Harvard St @ Western Ave, a 1-minute walk to Western Ave @ Travis St) and the 66 then Bus 1 at Nubian.
def test_connections_when_no_single_bus_fits():
    transfers = places.transfer_options(find_place("Longwood Medical Area"), find_place("Central Square"))
    assert [(t.name, STOPS[t.first.end_id][0], STOPS[t.second.start_id][0], t.change_walk) for t in transfers] == [
        ("Bus 66 → Bus 70", "N Harvard St @ Western Ave", "Western Ave @ Travis St", 1),
        ("Bus 66 → Bus 1", "Nubian", "Nubian", 1)]
    first, second = transfers[0].first, transfers[0].second
    assert (first.walk_from_end, first.walk_from_path, second.walk_to_start, second.walk_to_path) == (0, [], 0, [])
    assert transfers[0].stops == first.stops + second.stops


# The whole generated table (make_stops_table.py): 30 routes, every trip's stops known with a town, a street path for
# every route, every route in the schema Gemini answers with, and every listed place still near at least one stop.
def test_the_30_route_table_fits_together():
    from beyond_eta_api.schemas import ROUTES
    from beyond_eta_api.stops_table import PLACES, RIDES, SHAPES, STOPS, TOWNS
    assert len(ROUTES) == 30 and {r for r, _ in RIDES} == set(ROUTES)
    assert {s for pairs in RIDES.values() for pair in pairs for s in pair} <= set(STOPS) == set(TOWNS)
    assert set(ROUTES) <= set(SHAPES) and all(SHAPES[r] for r in ROUTES)
    assert all(m > 0 for pairs in RIDES.values() for m in pairs.values())
    assert all(places.walks_near(places.find_place(name)) for name in PLACES)
