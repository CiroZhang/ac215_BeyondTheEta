"""Serve GET /search?q=... so the api can look up construction passages (FastAPI; interactive docs at /docs)."""

from contextlib import asynccontextmanager
from typing import Annotated

import chromadb
import uvicorn
from fastapi import FastAPI, Query
from pydantic import BaseModel, Field

from .config import COLLECTION, DATA

N_RESULTS = 3


# Opens the Chroma index once when the server starts; a missing index stops the server here, before it takes requests.
# The collection is kept on app.state so every /search request reuses it.
@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.collection = chromadb.PersistentClient(path=str(DATA / "chroma")).get_collection(COLLECTION)
    yield


app = FastAPI(
    title="Beyond the ETA rag",
    description="Searches past Cambridge weekly construction reports for passages that match a question.",
    lifespan=lifespan,
)


# One search result: a passage from a construction report, with where it came from.
# The api reads exactly these four fields (construction_notices() in src/api/src/beyond_eta_api/rag.py).
class Passage(BaseModel):
    text: str = Field(description="The matching chunk of the report, about 120 words")
    report: str = Field(description='The report\'s year and label, e.g. "2025 Week of June 16"')
    page: int = Field(description="Page in the PDF, starting at 1")
    url: str = Field(description="The source PDF on cambridgema.gov")


# GET /health: answers once the server is up and the index is open.
# Docker Compose waits for it before starting the api.
@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# GET /search: the closest passages to the question, closest first.
# The api calls it for the route it shows, with a question like "Construction on Walk to ..., Bus 66 to ...".
@app.get("/search", response_model=list[Passage])
def search(q: Annotated[str, Query(min_length=1, description="Free-text question",
                                   examples=["Construction on Mount Auburn Street"])]) -> list[Passage]:
    results = app.state.collection.query(query_texts=[q], n_results=N_RESULTS)
    return [Passage(text=text, report=f"{m['report_year']} {m['report_label']}", page=m["page"], url=m["source_url"])
            for text, m in zip(results["documents"][0], results["metadatas"][0])]


def main():
    print("RAG search running on port 8001", flush=True)
    uvicorn.run(app, host="0.0.0.0", port=8001)


# Cloud Run starts only the search server: uv run python -m beyond_eta_rag.serve
if __name__ == "__main__":
    main()
