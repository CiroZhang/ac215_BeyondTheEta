# Which MBTA stops each trip and bus uses, the walks to and from them, and the streets on the way
# Stop IDs are from the MBTA API, walk minutes are estimates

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

WALK_STREETS = ["Western Ave", "N Harvard St", "JFK St"]
