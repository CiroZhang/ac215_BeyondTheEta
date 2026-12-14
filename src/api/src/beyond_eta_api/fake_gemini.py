# A stand-in for Gemini for local demos and tests: GEMINI_MODE=fake (the Docker Compose default) makes ask_gemini() in
# chat.py call answer() here instead of Vertex AI, so the app runs with no Google Cloud login.
# Reading: finds our place names in the message with simple rules ("from X", "to Y", a time like "8:30" or "5pm",
# "bus 66"). Writing: fills a fixed sentence template from the same facts Gemini would get. The routes and times are the
# real ones either way; only the reading is cruder and the wording is plainer.
import json
import re
from types import SimpleNamespace

from .schemas import ROUTES, TripRequest
from .stops_table import NICKNAMES, PLACES

NOTE = "(Demo mode: this reply was written without Gemini.)"
# Every name a rider can use, lowercased, longest first so "Harvard Law School" wins over "Harvard".
WRITTEN = {name.lower(): name for name in PLACES} | {nick.lower(): name for nick, name in NICKNAMES.items()}
NAMES = sorted(WRITTEN.items(), key=lambda item: -len(item[0]))
TIME = re.compile(r"\b(?:at|by|around)?\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b|\b(\d{1,2}):(\d{2})\b", re.IGNORECASE)
BUS = re.compile(r"\b(?:bus|route)\s*#?\s*(\w+)\b", re.IGNORECASE)


# What it does: Finds our place names (and nicknames) in a text, left to right, without overlaps, each with the word
#   just before it ("from", "to", ...).
# In the project: read_trip() uses it to tell the start from the destination.
def find_places(text: str) -> list[tuple[str, str]]:
    lower, taken, found = text.lower(), [False] * len(text), []
    for written, name in NAMES:
        for match in re.finditer(rf"(?<!\w){re.escape(written)}(?!\w)", lower):
            if any(taken[match.start():match.end()]):
                continue
            taken[match.start():match.end()] = [True] * (match.end() - match.start())
            before = lower[:match.start()].split()
            found.append((match.start(), name, before[-1] if before else ""))
    return [(name, word) for _, name, word in sorted(found)]


# What it does: Turns "5pm", "8:30 am" or "17:45" in a message into "HH:MM" (24-hour); None when there is no time.
# In the project: the leave time read_trip() hands to plan_trip(), like Gemini's leave_at.
def find_time(text: str) -> str | None:
    match = TIME.search(text)
    if not match:
        return None
    hour, minute, period = (int(match[1]), int(match[2] or 0), match[3].lower()) if match[1] else \
        (int(match[4]), int(match[5]), "")
    if period == "pm" and hour < 12:
        hour += 12
    if period == "am" and hour == 12:
        hour = 0
    return f"{hour:02d}:{minute:02d}" if hour < 24 and minute < 60 else None


# What it does: Fills the trip fields from one message: the place after "from" is the start, after "to" the
#   destination, any others are stops on the way (in order); without those words the first is the start and the last
#   the destination. A place the message doesn't name comes from the rider's earlier messages.
# In the project: the fake version of Gemini's reading step; its result goes to plan_trip() like Gemini's.
def read_trip(contents: str) -> TripRequest:
    conversation, _, message = contents.partition("\n\nNew message\n")
    places = find_places(message)
    origin = next((name for name, word in places if word == "from"), None)
    destination = next((name for name, word in places if word in ("to", "towards")), None)
    rest = [name for name, word in places if name not in (origin, destination)]
    if origin is None and rest:
        origin = rest.pop(0)
    if destination is None and rest:
        destination = rest.pop()
    earlier = [line.removeprefix("user: ") for line in conversation.splitlines() if line.startswith("user: ")]
    for line in reversed(earlier):  # "what about at 6pm?" keeps the trip from before
        if origin and destination:
            break
        before = read_trip(f"\n\nNew message\n{line}")
        origin, destination = origin or before.origin, destination or before.destination
    bus = BUS.search(message)
    route = f"Bus {bus[1]}" if bus and bus[1] in ROUTES else None
    return TripRequest(origin=origin, stops=rest, destination=destination, leave_at=find_time(message), route=route)


# What it does: Writes a plain reply from the facts chat_reply() would send Gemini: the recommended route of each leg
#   with its usual and latest arrival, a riskier faster option, missing places, and buses that couldn't be reached.
# In the project: the fake version of Gemini's writing step. It only uses the numbers it is given, like Gemini.
def write_reply(facts: dict) -> str:
    if facts.get("missing"):
        return f"Where is your {' and '.join(facts['missing'])}? {NOTE}"
    if facts.get("not_covered"):
        return (f"I don't cover the {', '.join(facts['not_covered'])} yet; the Coverage button lists the areas I cover. "
                f"{NOTE}")
    if not facts.get("trips"):
        return f"Tell me where you're going, like \"Harvard Square to MIT at 8:30am\". {NOTE}"
    parts = ["These times are for tomorrow."] if facts.get("leave_day") == "tomorrow" else []
    for leg in facts["trips"]:
        if leg.get("unavailable"):
            parts.append(f"The bus times for {', '.join(leg['unavailable'])} can't be reached right now.")
        if not leg["routes"]:
            parts.append(f"I found no route for {leg['trip']}.")
            continue
        best = leg["routes"][0]
        bus = f", next bus at {best['next_bus']}" if best.get("next_bus") else ""
        how = "walk" if best["name"] == "Walk" else f"take {best['name']}"
        parts.append(f"{leg['trip']}, leaving {leg['leave_at']}: {how}{bus}. It usually arrives by "
                     f"{best['arrive_usual']}, and 9 in 10 trips arrive by {best['arrive_latest']}.")
        faster = next((r for r in leg["routes"] if r.get("role") == "usually faster but riskier"), None)
        if faster:
            parts.append(f"{faster['name']} is usually faster ({faster['arrive_usual']}) but can be as late as "
                         f"{faster['arrive_latest']}.")
    return " ".join(parts + [NOTE])


# What it does: Answers like the Gemini client: an object with .parsed (the trip fields, when a schema is asked for) and
#   .text (the reply).
# In the project: chat.ask_gemini() returns this when GEMINI_MODE=fake, so nothing else in chat.py changes.
def answer(contents: str, schema: type | None = None) -> SimpleNamespace:
    if schema is not None:
        parsed = read_trip(contents)
        return SimpleNamespace(parsed=parsed, text=parsed.model_dump_json())
    return SimpleNamespace(parsed=None, text=write_reply(json.loads(contents)))
