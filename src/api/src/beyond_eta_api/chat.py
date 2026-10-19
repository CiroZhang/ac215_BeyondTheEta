"""Scripted stand-in for the LLM harness.

Same request and response shape the Gemini harness will use later: the reply text is the only part
an LLM would write. The routes always come straight from the reliability code, never from the reply.
"""
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from .rag import construction_notices
from .reliability import DESTINATION, ORIGIN, PATH, ranked_routes

TRIP_WORDS = re.compile(r"\b(from|to|get|way|route|reliab)", re.IGNORECASE)
BOSTON = ZoneInfo("America/New_York")  # the container's own clock is UTC


def to_minute(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def fmt(minute: int) -> str:
    h, m = divmod(minute % (24 * 60), 60)
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def boston_now() -> str:
    return datetime.now(BOSTON).strftime("%H:%M")


def chat_reply(message: str, leave_at: str | None = None) -> dict:
    """Leave time is now in Boston unless given (later: the time Gemini reads from the message)."""
    leave_at = leave_at or boston_now()
    routes = ranked_routes()
    leave = to_minute(leave_at)
    trip = {"origin": ORIGIN, "destination": DESTINATION, "leave_at": leave_at, "path": PATH}
    text = message.lower()

    asked = next((r for r in routes if r["name"].lower().removeprefix("bus ") in text), None)
    if asked:
        reply = (f"{asked['name']}: usually {asked['med']} min, up to {asked['p90']} min "
                 f"({asked['level'].lower()} reliability).")
        return {"reply": reply, "trip": trip, "routes": routes, "focus": asked["name"],
                "notices": construction_notices(asked)}

    if TRIP_WORDS.search(message):
        best = routes[0]
        fastest = min(routes, key=lambda r: r["med"])
        reply = (f"{best['name']} is your most dependable option: you'd arrive between "
                 f"{fmt(leave + best['med'])} and {fmt(leave + best['p90'])}.")
        if fastest is not best:
            reply += (f"\n{fastest['name']} is usually faster ({fastest['med']} min), "
                      f"but it can take up to {fastest['p90']} min.")
        return {"reply": reply, "trip": trip, "routes": routes, "focus": best["name"],
                "notices": construction_notices(best)}

    return {"reply": "I can compare bus and walking routes between campus places and tell you how "
                     "reliable each one is. Try asking about a trip."}
