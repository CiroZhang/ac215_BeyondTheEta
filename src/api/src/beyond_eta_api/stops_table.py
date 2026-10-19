# Which MBTA stops each trip and bus uses, and the walks to and from them
# Stop IDs are timepoints in Ciro's model, walk minutes are estimates

STOPS_TABLE = {
    ("SEC", "Widener", "66"): {
        "start_id": "2561", "start": "N Harvard St @ Western Ave", "walk_to_start": 4,
        "end_id": "76123", "end": "Harvard Upper Busway", "walk_from_end": 3},
    ("SEC", "Widener", "86"): {
        "start_id": "2561", "start": "N Harvard St @ Western Ave", "walk_to_start": 4,
        "end_id": "76123", "end": "Harvard Upper Busway", "walk_from_end": 3},
    ("Widener", "SEC", "66"): {
        "start_id": "22549", "start": "Harvard Sq @ Garden St", "walk_to_start": 3,
        "end_id": "2553", "end": "N Harvard St @ S Campus Dr", "walk_from_end": 4},
    ("Widener", "SEC", "86"): {
        "start_id": "22549", "start": "Harvard Sq @ Garden St", "walk_to_start": 3,
        "end_id": "2553", "end": "N Harvard St @ S Campus Dr", "walk_from_end": 4},
}
