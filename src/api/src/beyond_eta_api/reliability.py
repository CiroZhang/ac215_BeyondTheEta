"""Route options and their reliability.

Sample numbers until the model container produces real ones from the MBTA snapshots.
Times are in minutes: median and 90th percentile per leg (bus legs include the wait).
"""
from math import sqrt

Z90 = 1.2816  # standard normal 90th percentile

ORIGIN = "Science and Engineering Complex"
DESTINATION = "Widener Library"

# Approximate SEC -> Widener path as (lat, lon); real geometry will come from the routing source
PATH = [[42.3634, -71.1255], [42.3651, -71.1264], [42.3683, -71.1238], [42.3699, -71.1219],
        [42.3718, -71.1197], [42.3730, -71.1190], [42.3734, -71.1167]]

# "bus" = the stretch of PATH (start and end index) ridden on the bus
SAMPLE_ROUTES = [
    {"name": "Bus 66", "bus": [1, 5], "trips": 1240, "google": 17, "every": 10, "legs": [
        {"label": "Walk to N Harvard St @ Western Ave", "med": 4, "p90": 5},
        {"label": "Bus 66 to Harvard Square", "med": 11, "p90": 24},
        {"label": "Walk to Widener Library", "med": 3, "p90": 4}]},
    {"name": "Bus 86", "bus": [1, 5], "trips": 980, "google": 20, "every": 15, "legs": [
        {"label": "Walk to Barry's Corner", "med": 6, "p90": 7},
        {"label": "Bus 86 to Harvard Square", "med": 12, "p90": 17},
        {"label": "Walk to Widener Library", "med": 3, "p90": 4}]},
    {"name": "Walk", "bus": None, "trips": None, "google": 31, "every": None, "legs": [
        {"label": "Walk to Widener Library", "med": 31, "p90": 33}]},
]


def score(route: dict) -> dict:
    """Usual (median) and latest (90th percentile) trip time, treating legs as independent."""
    med = sum(leg["med"] for leg in route["legs"])
    sd = sqrt(sum(((leg["p90"] - leg["med"]) / Z90) ** 2 for leg in route["legs"]))
    p90 = round(med + Z90 * sd)
    spread = p90 - med
    level = "High" if spread <= 3 else "Medium" if spread <= 7 else "Low"
    return {**route, "med": med, "p90": p90, "level": level}


def ranked_routes() -> list[dict]:
    """All route options, the one you can count on most (earliest latest arrival) first."""
    return sorted((score(r) for r in SAMPLE_ROUTES), key=lambda r: (r["p90"], r["med"]))
