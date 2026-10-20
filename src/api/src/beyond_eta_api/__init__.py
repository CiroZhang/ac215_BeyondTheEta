# API container
# Starts the server the page calls


# Starts the API server on port 8000
# 0.0.0.0 so requests from outside the container reach it
def main() -> None:
    import uvicorn

    uvicorn.run("beyond_eta_api.app:app", host="0.0.0.0", port=8000)
