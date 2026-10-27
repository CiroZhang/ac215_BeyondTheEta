# The API's endpoints
# The page calls /chat, and /health checks the server is up
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .chat import chat_reply
from .schemas import ChatRequest, ChatResponse

app = FastAPI(title="Beyond the ETA API")

# Lets the page on port 8080 call this API
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:8080"],
                   allow_methods=["GET", "POST"], allow_headers=["*"])


# Answers "ok"
# Used to check that the server is running
@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# Takes a chat message from the page
# Sends back the reply, the routes and the construction notices
@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    return chat_reply(request.message, request.history)
