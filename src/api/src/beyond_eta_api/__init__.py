# Starts the API's web server, which receives requests from the browser.
# The Dockerfile runs the beyond-eta-api command, which calls main() below.


# Runs the FastAPI application from app.py through Uvicorn, listening on port 8000.
# Listening on 0.0.0.0 lets requests reach it through the container's network interface.
def main() -> None:
    import uvicorn

    uvicorn.run("beyond_eta_api.app:app", host="0.0.0.0", port=8000)
