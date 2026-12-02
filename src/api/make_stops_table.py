"""Regenerates the bus parts of src/beyond_eta_api/stops_table.py (STOPS, RIDES, TOWNS, SHAPES) for a set of routes,
from a data snapshot and the MBTA V3 API. PLACES, NICKNAMES and WALKS are kept exactly as they are.

RIDES comes from the same code that builds the model's ride_times.json (model-training/src/lookups.py), so the api only
offers trips the model can predict, with the same usual minutes. A trip is kept when its route and direction serve both
of its stops at least 10 times a day in the snapshot (as before: the data also lists stops a route no longer serves).

Run with the model-training environment (it has pandas), from src/model-training:
  uv run python ../api/make_stops_table.py --snapshot <data>/processed/<snapshot> --routes 1,8,15,...,CT3
Then run the api tests (src/api: uv run pytest), which check the tables fit together.
"""
import argparse
import ast
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
TABLE = HERE / "src" / "beyond_eta_api" / "stops_table.py"
sys.path.insert(0, str(HERE.parent / "model-training" / "src"))
from lookups import ride_times  # noqa: E402  (the model's own ride-time code)

MBTA = "https://api-v3.mbta.com"
MIN_PER_DAY = 10


# Without a key the MBTA allows 20 requests a minute: one every 3.2 s, and on "too many requests" wait and try again.
# A key (MBTA_API_KEY in the environment, never in a file) allows 1,000 a minute.
KEY = os.environ.get("MBTA_API_KEY", "")


def mbta(path: str, **params) -> list[dict]:
    url = f"{MBTA}/{path}?{urllib.parse.urlencode(params)}"
    headers = {"User-Agent": "beyond-eta-api/0.1", **({"x-api-key": KEY} if KEY else {})}
    for attempt in range(5):
        time.sleep(0.1 if KEY else 3.2)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
                return json.load(r)["data"]
        except urllib.error.HTTPError as err:
            if err.code != 429 or attempt == 4:
                raise
            time.sleep(30)
    raise RuntimeError("unreachable")


# What it does: Splits the current stops_table.py into its sections: each assignment with the comment lines above it.
# In the project: lets main() keep PLACES, NICKNAMES and WALKS byte for byte while it rewrites the bus sections.
def sections(text: str) -> dict[str, tuple[str, object]]:
    lines = text.splitlines()
    out = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign):
            start = node.lineno - 1
            while start > 0 and lines[start - 1].startswith("#"):
                start -= 1
            out[node.targets[0].id] = ("\n".join(lines[start:node.end_lineno]), ast.literal_eval(node.value))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--snapshot", required=True, help="a snapshot folder with stop_events.parquet")
    parser.add_argument("--routes", required=True, help="comma-separated, e.g. 1,66,70,86")
    args = parser.parse_args()
    routes = [r.strip().lstrip("0") for r in args.routes.split(",")]
    old = sections(TABLE.read_text())

    df = pd.read_parquet(Path(args.snapshot) / "stop_events.parquet")
    df = df[df["route"].isin(routes)]
    days = df["service_date"].nunique()
    served = (df.groupby(["route", "direction_id", "stop_id"]).size() / days >= MIN_PER_DAY)
    busy = {k for k, ok in served.items() if ok}
    rides: dict[tuple[str, str], dict[tuple[str, str], int]] = {}
    for key, v in ride_times(df).items():
        route, direction, a, b = key.split("|")
        if (route, direction, a) in busy and (route, direction, b) in busy and v["all"] > 0:
            rides.setdefault((route, direction), {})[(a, b)] = round(v["all"])
    rides = {k: dict(sorted(v.items())) for k, v in sorted(rides.items(), key=lambda kv: (len(kv[0][0]), kv[0]))}

    stop_ids = sorted({s for pairs in rides.values() for pair in pairs for s in pair}, key=lambda s: (len(s), s))
    found = {}
    for i in range(0, len(stop_ids), 100):
        for s in mbta("stops", **{"filter[id]": ",".join(stop_ids[i:i + 100]),
                                  "fields[stop]": "name,latitude,longitude,municipality"}):
            found[s["id"]] = s["attributes"]
    old_stops, old_towns = old["STOPS"][1], old["TOWNS"][1]
    stops = {s: (old_stops[s][0] if s in old_stops else found[s]["name"], round(found[s]["latitude"], 5),
                 round(found[s]["longitude"], 5)) for s in stop_ids if s in found}
    towns = {s: old_towns.get(s) or found[s]["municipality"] for s in stops}
    rides = {k: {p: m for p, m in v.items() if p[0] in stops and p[1] in stops} for k, v in rides.items()}
    shapes = {r: [s["attributes"]["polyline"] for s in mbta("shapes", **{"filter[route]": r, "fields[shape]": "polyline"})]
              for r in routes}

    q = json.dumps
    route_list = ", ".join(routes)
    parts = [
        "# The places the app knows about: the model's timepoint stops, every bus trip between them it can predict, the places",
        "# riders can name, each stop's town, the walks between places and stops, and the routes' street paths.",
        "# places.py works out each trip from these.",
        "# STOPS, RIDES, TOWNS and SHAPES are generated by make_stops_table.py from a data snapshot and the MBTA V3 API;",
        "# PLACES and WALKS were looked up once from OpenStreetMap; NICKNAMES is typed by hand.",
        "",
        f"# The {len(stops)} timepoint stops on routes {route_list} that begin or end a trip below",
        "# (MBTA stop ID: name, latitude, longitude). Only timepoints are here because the MBTA records actual arrival times",
        "# only at these stops, so the model knows only them.",
        "STOPS = {", *[f"    {q(s)}: ({q(n)}, {lat}, {lon})," for s, (n, lat, lon) in stops.items()], "}", "",
        "# Every trip the model can predict, by route and direction: (boarding stop, stop where you get off) -> usual ride",
        "# minutes. From the model's ride times (model-training/src/lookups.py) on the same snapshot, keeping only trips whose",
        f"# two stops that route and direction serve at least {MIN_PER_DAY} times a day.",
        "RIDES = {"]
    for (route, direction), pairs in rides.items():
        parts.append(f"    ({q(route)}, {q(direction)}): {{")
        items = [f"({q(a)}, {q(b)}): {m}" for (a, b), m in pairs.items()]
        line = "       "
        for it in items:
            if len(line) + len(it) + 2 > 118:
                parts.append(line.rstrip())
                line = "       "
            line += f" {it},"
        parts += [line.rstrip(), "    },"]
    parts += ["}", "", old["PLACES"][0], "", old["NICKNAMES"][0], "",
              "# Each stop's town from the MBTA. rag.py searches the construction reports, which cover Cambridge only, just for",
              "# routes that stop in Cambridge.",
              "TOWNS = {", *[f"    {q(s)}: {q(t)}," for s, t in towns.items()], "}", "", old["WALKS"][0], "",
              "# The street path of each route from the MBTA V3 API (/shapes), as Google encoded polylines: one per direction and",
              "# variant. places.py decodes them and draws the part between your two stops, so the bus line follows the streets.",
              "SHAPES = {"]
    for route, lines in shapes.items():
        parts += [f"    {q(route)}: [", *[f"        {q(x)}," for x in lines], "    ],"]
    parts.append("}")
    TABLE.write_text("\n".join(parts) + "\n")
    print(f"{len(routes)} routes, {len(stops)} stops, {sum(len(v) for v in rides.values())} trips, "
          f"{sum(len(v) for v in shapes.values())} street paths -> {TABLE}")


if __name__ == "__main__":
    main()
