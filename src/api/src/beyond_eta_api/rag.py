# Finds past Cambridge construction reports that mention the streets on a route, so the reply can point them out.
# chat_reply() calls construction_notices(), which asks Leo's rag container to search the reports.
import json
import os
from urllib.parse import quote
from urllib.request import urlopen

from .schemas import Notice, Route

# The address of Leo's rag container: its name on the Docker network, unless the RAG_URL setting gives another (on Cloud Run).
# construction_notices() sends its searches here.
RAG_URL = os.environ.get("RAG_URL", "http://rag:8001")


# Searches the construction reports with a route's steps and keeps the 2 closest passages, cut to 30 words.
# Called by chat_reply() for the route shown; gives back no notices if the rag container can't be reached.
def construction_notices(route: Route) -> list[Notice]:
    question = "Construction on " + ", ".join(leg.label for leg in route.legs)
    search_url = f"{RAG_URL}/search?q={quote(question)}"
    try:
        with urlopen(search_url, timeout=5) as response:
            search_results = json.load(response)
    except OSError:
        return []

    notices = []
    for result in search_results[:2]:
        first_words = " ".join(result["text"].split()[:30])
        notices.append(Notice(text=first_words + " …", report=result["report"], page=result["page"], url=result["url"]))
    return notices
