# AirSense — Final Milestone Verification

## Scope

This report records the implementation and verification state on the `audit-fixes` branch. It deliberately separates automated checks from live integration checks. Kriging is excluded from the active milestone; IDW is the selected spatial interpolation method.

## System overview

- **Frontend:** React 19, TypeScript, Vite, React-Leaflet.
- **Backend:** FastAPI.
- **Database/time-series storage:** InfluxDB.
- **Air-quality source:** OpenAQ.
- **Weather source:** OpenWeatherMap.
- **Routing:** OSRM.
- **Spatial interpolation:** Inverse Distance Weighting (IDW).
- **Forecasting:** TensorFlow/Keras GRU model.

The dashboard defaults to Pune for local city context. The committed multi-horizon GRU training data is from **R K Puram, Delhi - DPCC**. The Delhi-trained forecast must remain clearly identified as Delhi data and must not be presented as a Pune forecast.

## Feature status

| Feature | Implementation status | Verification status / caveat |
|---|---|---|
| FastAPI service and health endpoint | Implemented | Backend unit/integration tests and CI pass; local runtime smoke test still required |
| InfluxDB reads/writes | Implemented | Mocked tests exist; live connection depends on local Docker/InfluxDB and .env |
| OpenAQ latest and historical data | Implemented | Unit/mocked tests exist; live API depends on a valid OpenAQ key and provider availability |
| Pollutant unit normalization | Implemented | Covered by collector and integration tests; source metadata and sensor provenance must be preserved |
| CPCB pollutant sub-index / overall AQI logic | Implemented | Automated tests exist; a composite AQI is only valid when the required pollutant coverage is present |
| IDW spatial PM2.5 estimation | Implemented | Automated mocked tests and prior live endpoint check; result is an estimate, not a station measurement or official AQI |
| Route geometry and route pollution | Implemented | Backend tests cover route data normalization; full browser route-selection workflow remains to be checked |
| Weather and environmental guidance | Implemented | Requires a valid OpenWeatherMap key for live verification |
| GRU forecasting | Implemented, with limitations | Existing model supports +3h to +24h at 3-hour intervals from a 24-hour input window |
| Kriging | Excluded from active milestone | Do not use in the dashboard or spend milestone time tuning it |
| Frontend build | Implemented | Latest GitHub Actions frontend build passed |
| Final documentation | This report and backend testing guide | Browser screenshots and final live demonstration evidence still need to be added |

## GRU evaluation and improvement experiment — report honestly

The committed held-out multi-horizon prediction artifact was independently evaluated from `backend/Data/gru_3h_to_24h_predictions.csv`. These are existing offline evaluation results, not live forecast accuracy guarantees.

| Horizon | GRU MAE (µg/m³) | Persistence MAE (µg/m³) | Lower MAE |
|---:|---:|---:|---|
| +3h | 45.99 | 41.33 | Persistence |
| +6h | 51.44 | 59.48 | GRU |
| +9h | 46.05 | 63.36 | GRU |
| +12h | 48.51 | 62.86 | GRU |
| +15h | 50.37 | 58.93 | GRU |
| +18h | 57.41 | 59.48 | GRU |
| +21h | 39.35 | 43.45 | GRU |
| +24h | 38.64 | 24.12 | Persistence |

A leakage-aware experiment runner is available at `backend/experiment_gru.py`. It uses chronological train/validation/test periods, selects a small GRU configuration using validation MAE only, and evaluates once on a later untouched test period against persistence. The GitHub Actions experiment completed successfully (run 49141853223). It used 139 training sequences, 57 validation sequences, and only 16 held-out test sequences. The selected configuration was GRU 16 units with 0.2 dropout and 7 epochs.\n\n| Horizon | Candidate GRU MAE (µg/m³) | Persistence MAE (µg/m³) | Lower MAE |\n|---:|---:|---:|---|\n| +3h | 38.13 | 46.81 | GRU |\n| +6h | 44.34 | 61.63 | GRU |\n| +9h | 41.20 | 70.38 | GRU |\n| +12h | 33.43 | 73.50 | GRU |\n| +15h | 50.86 | 70.13 | GRU |\n| +18h | 38.73 | 67.06 | GRU |\n| +21h | 39.06 | 43.88 | GRU |\n| +24h | 54.50 | 19.06 | Persistence |\n\nOverall held-out MAE was 42.53 µg/m³ for the candidate versus 56.55 µg/m³ for persistence. However, the candidate loses badly at +24h and the test set contains only 16 sequences. **This is a promising experiment, not sufficient evidence for production deployment.** The candidate model and scalers were saved as CI artifacts/separate candidate files; the existing production model was not overwritten. Do not claim the candidate is accurate or production-validated. Collect more verified hourly data and repeat evaluation before considering deployment.

The automatic forecast is restricted to the training station, R K Puram, Delhi - DPCC, and requires 24 consecutive hourly observations that are no more than three hours old. The model returns PM2.5 concentration forecasts, not composite CPCB AQI. Accuracy improvement and any extension to a 48-hour horizon are future work; do not change model weights or architecture without a reproducible time-based validation and unit audit.

## Automated verification already completed

At the last recorded verification:

- Local backend suite: **32 tests passed**.
- GitHub Actions backend checks: **passed** (latest run after the GRU test-fixture fix).
- GitHub Actions frontend TypeScript/Vite production build: **passed**.
- CI runs offline/mock external services. A green CI run does not prove that local InfluxDB, OpenAQ, OpenWeatherMap, OSRM, or the user's browser session is live and correctly configured.

## Local smoke test

Start the backend from the `backend` directory:

```powershell
uvicorn main:app --reload --port 8001
```

In a second terminal, from the same directory:

```powershell
python smoke_test.py
```

To also verify the configured InfluxDB connection:

```powershell
python smoke_test.py --check-influx
```

The script checks FastAPI health, safe provider-configuration flags, and the presence of required API paths in OpenAPI. It does not print credentials and does not claim to validate live external data.

## Manual end-to-end acceptance checklist

Perform these checks in the running browser application after the local smoke test:

1. Open the dashboard and confirm the API status indicator becomes online.
2. Confirm the InfluxDB status indicator reflects the actual database connection.
3. Load the default Pune location; confirm location, weather, and air-quality panels either show data or a clear unavailable message.
4. Search for another city and confirm the map and local panels update to the selected city.
5. Confirm the air-quality timeline labels historical, current, and forecast data distinctly. Its PM2.5 sub-index must not be described as official composite CPCB AQI.
6. Request a route and confirm route geometry, distance/time, pollution coverage, and route selection are displayed. If OSRM returns only one route, the UI must not invent an alternative.
7. Confirm the GRU card identifies **R K Puram, Delhi - DPCC**, PM2.5 units, and the +3h to +24h horizons. Do not label this as a Pune forecast.
8. Confirm stale or incomplete GRU input produces a clear unavailable state rather than a fabricated forecast.
9. Check browser developer tools for failed API requests and CORS errors.
10. Capture screenshots of the working dashboard, route result, forecast provenance, and health/API status for the submission.

## Known limitations / future work

- GRU accuracy needs further work using more representative, verified hourly training data, consistent pollutant units, chronological validation, and comparison with persistence. The experiment runner completed, but the small test set and weak +24h result mean the candidate is not approved for deployment. Do not tune against the held-out test set.
- A 48-hour GRU forecast is not implemented.
- Forecast values are PM2.5 estimates, not a full multi-pollutant AQI forecast.
- Live provider/database availability depends on valid local credentials, network access, and the services being operational.
- Route pollution is based on available nearby station readings and coverage; it is not a continuous roadside sensor measurement.
- Kriging is not part of the active milestone. IDW is retained.

## Release state

Work is committed to the `audit-fixes` branch. The draft pull request to `shubhankar` remains unmerged. Do not merge until the local smoke test, browser acceptance checklist, and submission review are complete and the user explicitly approves the merge.
