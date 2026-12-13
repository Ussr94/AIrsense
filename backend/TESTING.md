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


## Configure the automatic GRU forecast station

The automatic GRU input preview no longer selects hard-coded Delhi sensor labels.
Set `GRU_FORECAST_LOCATION` in the backend's private local `.env` file to the exact
InfluxDB `location` tag for one station that records all three fields:
`pm25`, `pm10`, and `no2`.

For example, use the exact location label returned by `GET /api/readings`; do
not copy this illustrative value unless it exists in your bucket:

```env
GRU_FORECAST_LOCATION="Exact station location label"
```

The automatic endpoint requires 24 complete, consecutive hourly rows and rejects
the input if its newest complete row is more than three hours old. It returns
HTTP 503 when these requirements are not met. It does not fill missing hours
with invented or copied readings. The NO2 unit in the training data must match
the selected InfluxDB station's NO2 unit before predictions are interpreted.

## Scheduled OpenAQ collection (one-shot job)

`collect_openaq_hourly.py` is a one-shot collector intended to be invoked by Windows Task Scheduler or cron. It queries nearby OpenAQ monitoring locations, fetches each location's latest observations, and writes only valid PM2.5, PM10, and NO2 observations whose provider timestamps are within the configured freshness window. The original provider timestamp is retained.

From the `backend` directory, run a single collection manually:

```powershell
python collect_openaq_hourly.py --latitude 18.5204 --longitude 73.8567 --radius-m 25000 --max-age-hours 6
```

Schedule that command hourly using Windows Task Scheduler. Set **Start in** to the absolute `backend` directory and use the same Python interpreter/environment that runs the API. Ensure the task process receives the same InfluxDB and OpenAQ environment variables as the backend; do not put secrets in the task command or commit them to the repository.

The job's JSON output reports stations checked, points written, stale/invalid observations skipped, and per-station failures. A successful task run does not guarantee that OpenAQ publishes a new observation every hour. The collector never manufactures missing timestamps or fills gaps. The GRU endpoint must continue to reject inputs that do not contain 24 real, consecutive hourly observations.

The collector uses OpenAQ's published parameter units in its source metadata but the existing InfluxDB schema stores numeric values without a per-point unit field. Before using a station for GRU inference, verify that its NO2 unit matches the unit used to train the model. Do not combine stations or unit systems in one training/inference series.
