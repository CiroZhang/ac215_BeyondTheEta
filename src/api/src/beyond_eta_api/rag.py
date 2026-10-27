# Construction notices for a route
# Asks Leo's rag container, which searches past Cambridge construction reports
import json
import os
from urllib.parse import quote
from urllib.request import urlopen

from .schemas import Notice, Route

# Leo's rag: its name on the Docker network, or the RAG_URL setting when given (Cloud Run)
RAG_URL = os.environ.get("RAG_URL", "http://rag:8001")


# Searches the construction reports with the route's steps
# Gives back the top 2 passages, cut to 30 words
# Gives back nothing if the rag container isn't running
def construction_notices(route: Route) -> list[Notice]:
    question = "Construction on " + ", ".join(leg.label for leg in route.legs)
    try:
        with urlopen(f"{RAG_URL}/search?q={quote(question)}", timeout=5) as response:
            notices = json.load(response)[:2]
    except OSError:
        return []
    return [Notice(text=" ".join(n["text"].split()[:30]) + " …", report=n["report"], page=n["page"], url=n["url"])
            for n in notices]
