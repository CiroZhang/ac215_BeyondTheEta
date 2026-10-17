"""Lookup table: trip + bus route -> the stops to get on and off at, and the streets in between.

Stop IDs from the MBTA V3 API (/stops and /schedules for Monday 2026-10-19). Still to confirm with
Mark: each stop must be a timepoint in the arrival/departure data, or the model has no history
for it. Walk minutes are estimates. Later the MBTA API replaces this table (stops near a place,
then the schedule).
"""

# (origin, destination, bus route) -> stops, walk minutes to and from them, streets the bus uses
STOPS_TABLE = {
    ("SEC", "Widener", "66"): {
        "start_id": "2561", "start": "N Harvard St @ Western Ave", "walk_to_start": 4,
        "end_id": "76123", "end": "Harvard Upper Busway", "walk_from_end": 3,
        "street_names": ["N Harvard St", "JFK St"]},
    ("SEC", "Widener", "86"): {
        "start_id": "1589", "start": "Western Ave @ Riverdale St", "walk_to_start": 2,
        "end_id": "76123", "end": "Harvard Upper Busway", "walk_from_end": 3,
        "street_names": ["Western Ave", "N Harvard St", "JFK St"]},
    ("Widener", "SEC", "66"): {
        "start_id": "22549", "start": "Harvard Sq @ Garden St", "walk_to_start": 3,
        "end_id": "2553", "end": "N Harvard St @ S Campus Dr", "walk_from_end": 4,
        "street_names": ["JFK St", "N Harvard St"]},
    ("Widener", "SEC", "86"): {
        "start_id": "22549", "start": "Harvard Sq @ Garden St", "walk_to_start": 3,
        "end_id": "1071", "end": "Western Ave opp Riverdale St", "walk_from_end": 2,
        "street_names": ["JFK St", "N Harvard St", "Western Ave"]},
}

# Walking the whole way, either direction
WALK_STREETS = ["Western Ave", "N Harvard St", "JFK St"]
