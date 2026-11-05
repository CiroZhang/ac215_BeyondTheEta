# Lists the boarding stop, arrival stop and estimated walking minutes for each supported trip.
# trip_routes() uses these fixed choices for Bus 66 and Bus 86; their stop IDs are known to the model.

STOPS_TABLE = {
    ("SEC", "Widener"): {
        "start_id": "2561", "start": "N Harvard St @ Western Ave", "walk_to_start": 4,
        "end_id": "76123", "end": "Harvard Upper Busway", "walk_from_end": 3},
    ("Widener", "SEC"): {
        "start_id": "22549", "start": "Harvard Sq @ Garden St", "walk_to_start": 3,
        "end_id": "2553", "end": "N Harvard St @ S Campus Dr", "walk_from_end": 4},
}
