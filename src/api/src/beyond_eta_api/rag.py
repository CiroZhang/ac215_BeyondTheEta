"""Gets construction notices for a route from the rag container."""
import json
import os
from urllib.parse import quote
from urllib.request import urlopen

RAG_URL = os.environ.get("RAG_URL", "http://localhost:8001")


def construction_notices(route: dict) -> list[dict]:
    question = "Construction on " + ", ".join(leg["label"] for leg in route["legs"])
    try:
        with urlopen(f"{RAG_URL}/search?q={quote(question)}", timeout=5) as response:
            notices = json.load(response)[:2]
    except (OSError, ValueError):
        return []  # rag not running: reply without notices
    return [{**n, "text": " ".join(n["text"].split()[:30]) + " …"} for n in notices]
