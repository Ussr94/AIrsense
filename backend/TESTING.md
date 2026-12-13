# AirSense backend checks

## Backend setup

Use Python 3.12 for the project environment, then install the backend dependencies:

```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.venv\\Scripts\\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Configure the required API and database settings using your own local `.env` file. Do not commit credentials or share API keys in screenshots or chat.

## Run the backend

```bash
uvicorn main:app --reload --port 8001
```

Open `http://127.0.0.1:8001/docs` to inspect the API.

## Run automated checks

```bash
python -m compileall -q .
python -m unittest discover -s tests -v
```

The IDW unit tests cover great-circle distance, exact-station behavior, interpolation bounds, and invalid inputs.

## IDW endpoint data requirements

`POST /api/spatial/idw` queries nearby OpenAQ monitoring stations. It uses only PM2.5 observations no older than six hours and only accepts supported mass-concentration units (`µg/m³` or `mg/m³`). At least three distinct stations are required. If OpenAQ does not return enough valid readings, the endpoint responds with HTTP 503 rather than estimating from stale or fabricated data.

The returned PM2.5 value is an IDW spatial estimate, not a direct measurement and not an official AQI.

## Forecast limitations

The GRU forecast depends on the configured InfluxDB sensor data and the committed model/scaler artifacts. Its quality must be judged using the committed MAE/RMSE/R² evaluation against the persistence baseline. Do not describe the forecast as accurate or production-validated where the model does not outperform that baseline.

Live OpenAQ, InfluxDB, routing, weather, and model-inference integration checks require the relevant services and valid local configuration. They are not covered by the isolated IDW unit tests.
