# Model deploy container
# Serves the saved models: POST /predict, GET /health


# Starts the model API on port 8001
# 0.0.0.0 so requests from other containers reach it
def main() -> None:
    import uvicorn

    uvicorn.run("beyond_eta_model.serve:app", host="0.0.0.0", port=8001)
