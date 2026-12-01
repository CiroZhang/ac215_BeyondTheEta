# Defines the api's endpoints: /chat answers the page's messages, /warm wakes the services, /health says the server is up.
# FastAPI checks each chat request against ChatRequest, then chat() below hands it to chat_reply() in chat.py.
import threading
from time import monotonic
from urllib.request import urlopen

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from . import rag, reliability
from .chat import chat_reply
from .ratelimit import PER_DAY, PER_MINUTE, ChatLimit
from .reliability import log_event
from .schemas import ChatRequest, ChatResponse

app = FastAPI(title="Beyond the ETA API")
limit = ChatLimit(PER_MINUTE, PER_DAY)
last_wake = {"at": float("-inf")}  # when /warm last woke the services (monotonic() seconds)

# Allows the page served at localhost:8080 to call this api at localhost:8000 from the browser.
# Browsers block calls between different addresses unless the api says they're allowed.
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:8080"],
                   allow_methods=["GET", "POST"], allow_headers=["*"])


# Answers {"status": "ok"} so anyone can check that the api server is running.
# Cloud Run monitoring will call it after deployment; it doesn't check the model, rag or Gemini.
@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# Sends one request to the model and one to rag, each in its own background thread, so Cloud Run starts them if they
# were asleep. rag gets a real search, which also loads its search model (the slow part of its start).
# Called by warm(); a failure is only logged, because the chat's own retries and fallbacks still apply.
def wake_services() -> None:
    model_health = reliability.MODEL_URL.rsplit("/", 1)[0] + "/health"
    for name, url in (("model", model_health), ("rag", f"{rag.RAG_URL}/search?q=construction")):
        threading.Thread(target=wake, args=(name, url), daemon=True).start()


# Waits up to 60 seconds for one service to answer, which covers the model's ~30-second start.
# Run by wake_services() in a background thread.
def wake(name: str, url: str) -> None:
    try:
        urlopen(url, timeout=60).close()
    except OSError as err:
        log_event("WARNING", "wake_failed", service=name, error=err)


# The page calls this when it opens, so the model and rag are awake by the time the first question is sent.
# It answers at once (202 Accepted) and wakes them at most once a minute, however often it is called.
@app.post("/warm", status_code=202)
def warm() -> dict:
    now = monotonic()
    if now - last_wake["at"] >= 60:
        last_wake["at"] = now
        wake_services()
    return {"status": "waking"}


# Receives a chat message and the conversation so far from the page, and sends back the full answer as JSON.
# chat_reply() in chat.py does the work; the page's JavaScript draws what comes back.
# Over the per-minute or per-day limit (ratelimit.py) it answers 429 instead, before calling Gemini or anything else.
@app.post("/chat", response_model=ChatResponse, responses={429: {"description": "Too many chats; try again later"}})
def chat(request: ChatRequest) -> ChatResponse:
    refused = limit.allow()
    if refused:
        raise HTTPException(status_code=429, detail=refused)
    return chat_reply(request.message, request.history)
