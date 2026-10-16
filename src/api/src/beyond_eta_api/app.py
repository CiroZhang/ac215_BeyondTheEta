"""HTTP endpoints the frontend calls."""
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .chat import chat_reply
from .models import ChatRequest, ChatResponse, ReliabilityResponse
from .routes import DESTINATION, ORIGIN, ranked_routes

app = FastAPI(title="Beyond the ETA API")

# the frontend is served from another port, so the browser needs permission to call this API
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("CORS_ORIGINS", "http://localhost:8080,http://127.0.0.1:8080").split(","),
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/reliability", response_model=ReliabilityResponse)
def reliability(origin: str = ORIGIN, destination: str = DESTINATION) -> dict:
    # sample routes until the model container's output is wired in
    return {"origin": origin, "destination": destination, "routes": ranked_routes()}


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> dict:
    return chat_reply(request.message, request.leave_at)
