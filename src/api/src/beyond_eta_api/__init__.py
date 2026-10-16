"""API container: serves reliability scores and chat replies to the frontend."""
import os


def main() -> None:
    import uvicorn

    # 0.0.0.0 so requests from outside the container reach it
    uvicorn.run("beyond_eta_api.app:app", host=os.environ.get("HOST", "0.0.0.0"),
                port=int(os.environ.get("PORT", "8000")))
