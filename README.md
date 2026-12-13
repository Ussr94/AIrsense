# AirSense — Air Quality Intelligence and Smart Mobility

AirSense is an environmental intelligence dashboard for exploring air-quality observations, weather context, pollution-aware routes, and PM2.5 forecasts.

## Project components

- `frontend/`: React, TypeScript, Vite, and React-Leaflet dashboard.
- `backend/`: FastAPI service, InfluxDB integration, OpenAQ ingestion, CPCB AQI calculations, IDW spatial estimation, route pollution estimation, weather integration, and GRU inference.
- `docs/FINAL_MILESTONE_STATUS.md`: implementation status, evaluation results, limitations, and final acceptance checklist.
- `backend/TESTING.md`: backend setup and automated test instructions.

## Important data and model limitations

- The dashboard's default local context is Pune.
- The committed multi-horizon GRU model was trained using R K Puram, Delhi - DPCC data. Its forecast is Delhi-specific and must not be represented as a Pune forecast.
- The GRU returns PM2.5 forecasts at +3, +6, +9, +12, +15, +18, +21, and +24 hours. It does not currently provide a 48-hour forecast or a composite CPCB AQI forecast.
- Existing held-out metrics show that the GRU does not consistently outperform a persistence baseline. Do not claim production-grade accuracy.
- IDW is the selected spatial interpolation method. Kriging is excluded from the active milestone.
- A PM2.5 sub-index estimate is not the same as official composite CPCB AQI.

## Backend quick start

Use the environment and dependency versions documented in `backend/TESTING.md`. Configure your own local `backend/.env`; never commit API keys or database tokens.

From `backend/`:

```powershell
uvicorn main:app --reload --port 8001
```

API documentation: `http://127.0.0.1:8001/docs`.

Run automated backend tests:

```powershell
python -m compileall -q .
python -m unittest discover -s tests -v
```

Run the local API smoke test while the server is running:

```powershell
python smoke_test.py
```

## Frontend quick start

From `frontend/`:

```powershell
npm ci
npm run dev
```

The frontend defaults to `http://127.0.0.1:8001` for its backend API. Set `VITE_API_BASE_URL` if the backend is hosted elsewhere.

Build verification:

```powershell
npm run build
```

## Final milestone verification

See [Final Milestone Verification](docs/FINAL_MILESTONE_STATUS.md) for the current implementation status, GRU metrics, local smoke test, browser acceptance checklist, and known limitations.
