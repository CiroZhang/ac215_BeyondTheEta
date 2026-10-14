# API

Backend service that serves reliability scores and ranked trip options to the frontend / agent.

## Planned endpoints
- `GET /health`: liveness check
- `GET /reliability?route_id=...&stop_id=...`: reliability score for a route/stop
- `POST /trips/rank`: rank candidate trips by speed vs. reliability

## Plan
Load model artifact from `src/model` and pulls live data from the MBTA V3 API.

## Run
TODO
