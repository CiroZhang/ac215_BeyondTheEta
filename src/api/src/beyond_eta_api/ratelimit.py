# Caps how many chat messages this api copy answers per minute and per day, so a public /chat can't run up a bill.
# It counts all callers together: the page's nginx forwards every visitor from one address, so a per-visitor
# limit would block everyone at once. Each Cloud Run copy keeps its own counts (at most 2 copies run).
import os
import threading
import time
from collections import deque
from datetime import datetime

from .reliability import BOSTON

PER_MINUTE = int(os.environ.get("CHAT_LIMIT_PER_MINUTE", "20"))
PER_DAY = int(os.environ.get("CHAT_LIMIT_PER_DAY", "500"))


# Gives today's date in Boston, so the daily count starts again at midnight there.
# Called by ChatLimit.allow(); the tests replace it with a fake day.
def today():
    return datetime.now(BOSTON).date()


# Remembers when recent chats arrived and how many came in today (Boston time).
# One copy lives in app.py; the /chat endpoint asks it before doing any work.
class ChatLimit:
    def __init__(self, per_minute: int, per_day: int):
        self.per_minute = per_minute
        self.per_day = per_day
        self.lock = threading.Lock()  # FastAPI runs several requests at once on threads
        self.reset()

    # Forgets every count, as when the server starts.
    # Called by __init__, and by the tests before each test so they don't share counts.
    def reset(self) -> None:
        self.recent = deque()  # arrival times (seconds) of the chats in the last minute
        self.day = None
        self.today = 0

    # Counts this chat and gives back None, or a reason to refuse it if a limit is already reached.
    # Called by chat() in app.py; a refused chat is answered with 429 before Gemini or any service is called.
    def allow(self) -> str | None:
        now = time.monotonic()
        day = today()
        with self.lock:
            while self.recent and now - self.recent[0] >= 60:
                self.recent.popleft()
            if day != self.day:
                self.day, self.today = day, 0
            if len(self.recent) >= self.per_minute:
                return "Too many requests right now. Please try again in a minute."
            if self.today >= self.per_day:
                return "The app has reached its limit for today. Please try again tomorrow."
            self.recent.append(now)
            self.today += 1
            return None
