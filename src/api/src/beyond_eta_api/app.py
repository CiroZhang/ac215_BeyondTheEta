# Defines the api's endpoints: /chat answers the page's messages, and /health says the server is up.
# FastAPI checks each chat request against ChatRequest, then chat() below hands it to chat_reply() in chat.py.
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .chat import chat_reply
from .ratelimit import PER_DAY, PER_MINUTE, ChatLimit
from .schemas import ChatRequest, ChatResponse

app = FastAPI(title="Beyond the ETA API")
limit = ChatLimit(PER_MINUTE, PER_DAY)

# Allows the page served at localhost:8080 to call this api at localhost:8000 from the browser.
# Browsers block calls between different addresses unless the api says they're allowed.
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:8080"],
                   allow_methods=["GET", "POST"], allow_headers=["*"])


# Answers {"status": "ok"} so anyone can check that the api server is running.
# Cloud Run monitoring will call it after deployment; it doesn't check the model, rag or Gemini.
@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# Receives a chat message and the conversation so far from the page, and sends back the full answer as JSON.
# chat_reply() in chat.py does the work; the page's JavaScript draws what comes back.
# Over the per-minute or per-day limit (ratelimit.py) it answers 429 instead, before calling Gemini or anything else.
@app.post("/chat", response_model=ChatResponse, responses={429: {"description": "Too many chats; try again later"}})
def chat(request: ChatRequest) -> ChatResponse:
    refused = limit.allow()
    if refused:
        raise HTTPException(status_code=429, detail=refused)
    return chat_reply(request.message, request.history)
