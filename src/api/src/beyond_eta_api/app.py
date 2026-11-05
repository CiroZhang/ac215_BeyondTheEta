# Defines the api's endpoints: /chat answers the page's messages, and /health says the server is up.
# FastAPI checks each chat request against ChatRequest, then chat() below hands it to chat_reply() in chat.py.
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .chat import chat_reply
from .schemas import ChatRequest, ChatResponse

app = FastAPI(title="Beyond the ETA API")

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
@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    return chat_reply(request.message, request.history)
