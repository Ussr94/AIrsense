import csv
import json
import math
import os
import re
import threading
import time
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from idw_interpolation import idw_interpolation
def convert_to_cpcb_units(
    pollutant: str,
    concentration: float,
    unit: str,
):
    """
    Convert OpenAQ pollutant concentration into CPCB AQI units.

    CO   -> mg/m3
    Other AQI pollutants -> ug/m3

    Gas conversion assumes 25°C and 1 atmosphere.
    Returns None if the unit is unsupported.
    """
    pollutant = pollutant.lower().strip()
    unit = (
        unit.lower()
        .strip()
        .replace("µ", "u")
        .replace("μ", "u")
        .replace("³", "3")
        .replace(" ", "")
    )

    try:
        concentration = float(concentration)
    except (TypeError, ValueError):
        return None

    if not math.isfinite(concentration) or concentration < 0:
        return None

    # Molecular weights in g/mol
    molecular_weights = {
        "co": 28.01,
        "no2": 46.0055,
        "o3": 48.00,
        "so2": 64.066,
        "nh3": 17.031,
    }

    # Normalize common pollutant names
    pollutant_aliases = {
        "pm2.5": "pm25",
        "pm2_5": "pm25",
        "pm10": "pm10",
        "nitrogen dioxide": "no2",
        "ozone": "o3",
        "carbon monoxide": "co",
        "sulfur dioxide": "so2",
        "sulphur dioxide": "so2","lead": "pb",
        "ammonia": "nh3",
    }

    pollutant = pollutant_aliases.get(pollutant, pollutant)

    # Particulate matter and lead are already mass concentrations
    if pollutant in {"pm25", "pm10", "pb"}:
        if unit in {"ug/m3", "ugm-3"}:
            return concentration
        if unit in {"mg/m3", "mgm-3"}:
            return concentration * 1000
        return None

    if pollutant not in molecular_weights:
        return None

    molecular_weight = molecular_weights[pollutant]

    # CO must be expressed in mg/m3
    if pollutant == "co":
        if unit in {"mg/m3", "mgm-3"}:
            return concentration
        if unit in {"ug/m3", "ugm-3"}:
            return concentration / 1000
        if unit == "ppb":
            return concentration * molecular_weight / 24.45 / 1000
        if unit == "ppm":
            return concentration * molecular_weight / 24.45
        return None

    # Other gaseous AQI pollutants must be expressed in ug/m3
    if unit in {"ug/m3", "ugm-3"}:
        return concentration
    if unit in {"mg/m3", "mgm-3"}:
        return concentration * 1000
    if unit == "ppb":
        return concentration * molecular_weight / 24.45
    if unit == "ppm":
        return concentration * molecular_weight * 1000 / 24.45

    return None

# CPCB AQI concentration breakpoints
# Format:
# (concentration_low, concentration_high, AQI_low, AQI_high)

CPCB_BREAKPOINTS = {
    "pm10": [
        (0, 50, 0, 50),
        (51, 100, 51, 100),
        (101, 250, 101, 200),
        (251, 350, 201, 300),
        (351, 430, 301, 400),
    ],
    "pm25": [
        (0, 30, 0, 50),
        (31, 60, 51, 100),
        (61, 90, 101, 200),
        (91, 120, 201, 300),
        (121, 250, 301, 400),
    ],
    "no2": [
        (0, 40, 0, 50),
        (41, 80, 51, 100),
        (81, 180, 101, 200),
        (181, 280, 201, 300),
        (281, 400, 301, 400),
    ],
    "o3": [
        (0, 50, 0, 50),
        (51, 100, 51, 100),
        (101, 168, 101, 200),
        (169, 208, 201, 300),
        (209, 748, 301, 400),
    ],
    "co": [
        (0.0, 1.0, 0, 50),
        (1.1, 2.0, 51, 100),
        (2.1, 10.0, 101, 200),
        (10.1, 17.0, 201, 300),
        (17.1, 34.0, 301, 400),
    ],
    "so2": [
        (0, 40, 0, 50),
        (41, 80, 51, 100),
        (81, 380, 101, 200),
        (381, 800, 201, 300),
        (801, 1600, 301, 400),
    ],
    "nh3": [
        (0, 200, 0, 50),
        (201, 400, 51, 100),
        (401, 800, 101, 200),
        (801, 1200, 201, 300),
        (1201, 1800, 301, 400),
    ],
    "pb": [
        (0.0, 0.5, 0, 50),
        (0.6, 1.0, 51, 100),
        (1.1, 2.0, 101, 200),
        (2.1, 3.0, 201, 300),
        (3.1, 3.5, 301, 400),
    ],
}

def calculate_sub_index(pollutant: str, concentration: float):
    """
    Calculate a CPCB pollutant sub-index.

    concentration must already be converted to CPCB units:
    CO in mg/m3; other pollutants in ug/m3.

    Returns an integer sub-index, or None if invalid/unsupported.
    """
    pollutant = pollutant.lower().strip()

    aliases = {
        "pm2.5": "pm25",
        "pm2_5": "pm25",
        "nitrogen dioxide": "no2",
        "ozone": "o3",
        "carbon monoxide": "co",
        "sulfur dioxide": "so2",
        "sulphur dioxide": "so2",
        "ammonia": "nh3",
        "lead": "pb",
    }

    pollutant = aliases.get(pollutant, pollutant)

    if pollutant not in CPCB_BREAKPOINTS:
        return None

    try:
        concentration = float(concentration)
    except (TypeError, ValueError):
        return None

    if not math.isfinite(concentration) or concentration < 0:
        return None

    # CPCB concentration breakpoints are expressed at these precisions.
    # Round to nearest whole unit, except CO and Pb (one decimal place).
    precision = 10 if pollutant in {"co", "pb"} else 1
    concentration = math.floor(
        concentration * precision + 0.5
    ) / precision

    bands = CPCB_BREAKPOINTS[pollutant]

    for c_low, c_high, i_low, i_high in bands:
        if c_low <= concentration <= c_high:
            index = (
                (i_high - i_low)
                * (concentration - c_low)
                / (c_high - c_low)
                + i_low
            )
            return int(round(index))

    # Severe category is open-ended in the CPCB table.
    # Extrapolate from the final defined band and cap at 500.
    last_c_low, last_c_high, last_i_low, last_i_high = bands[-1]

    if concentration > last_c_high:
        index = (
            (last_i_high - last_i_low)
            * (concentration - last_c_low)
            / (last_c_high - last_c_low)
            + last_i_low
        )
        return min(500, int(round(index)))

    return None
def calculate_overall_aqi(sub_indices):
    """Calculate overall CPCB AQI from valid pollutant sub-indices."""
    aliases = {
        "pm2.5": "pm25",
        "pm2_5": "pm25",
        "nitrogen dioxide": "no2",
        "ozone": "o3",
        "carbon monoxide": "co",
        "sulfur dioxide": "so2",
        "sulphur dioxide": "so2",
        "ammonia": "nh3",
        "lead": "pb",
    }

    valid = {}
    for pollutant, value in sub_indices.items():
        pollutant = str(pollutant).lower().strip()
        pollutant = aliases.get(pollutant, pollutant)

        if pollutant not in CPCB_BREAKPOINTS or value is None:
            continue

        try:
            value = float(value)
        except (TypeError, ValueError):
            continue

        if not math.isfinite(value) or value < 0:
            continue

        valid[pollutant] = value

    # CPCB overall AQI needs at least three pollutants, including PM2.5 or PM10.
    if len(valid) < 3 or not ({"pm25", "pm10"} & valid.keys()):
        return None

    dominant_pollutant, overall_aqi = max(
        valid.items(), key=lambda item: item[1]
    )
    overall_aqi = min(500, int(round(overall_aqi)))

    if overall_aqi <= 50:
        category = "Good"
    elif overall_aqi <= 100:
        category = "Satisfactory"
    elif overall_aqi <= 200:
        category = "Moderate"
    elif overall_aqi <= 300:
        category = "Poor"
    elif overall_aqi <= 400:
        category = "Very Poor"
    else:
        category = "Severe"

    return {
        "aqi": overall_aqi,
        "dominant_pollutant": dominant_pollutant,
        "category": category,
        "sub_indices": valid,
    }

_photon_lock = threading.Lock()
_photon_last_request = 0.0


def photon_search(endpoint: str) -> dict:
    """Keep public Photon requests gentle while resolving user-entered places."""
    global _photon_last_request
    with _photon_lock:
        wait_seconds = 1.0 - (time.monotonic() - _photon_last_request)
        if wait_seconds > 0:
            time.sleep(wait_seconds)
        _photon_last_request = time.monotonic()
        request = Request(endpoint, headers={"Accept": "application/json", "User-Agent": "AirSenseEnvironmentalDashboard/1.0"}, method="GET")
        with urlopen(request, timeout=8) as response:
            return json.loads(response.read().decode("utf-8"))


def load_local_env() -> None:
    """Load simple KEY=value settings without printing private values."""
    env_file = Path(__file__).with_name(".env")
    if not env_file.is_file():
        return

    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"'")
        # A blank shell variable should not hide a usable value from .env.
        if value and not os.environ.get(key, "").strip():
            os.environ[key] = value


load_local_env()

app = FastAPI(title="AirSense Environmental API", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def influx_settings() -> tuple[str, str, str, str]:
    url = os.getenv("INFLUX_URL", "http://localhost:8086").rstrip("/")
    org = os.getenv("INFLUX_ORG", "")
    bucket = os.getenv("INFLUX_BUCKET", "")
    token = os.getenv("INFLUX_TOKEN", "")
    if not org or not bucket or not token:
        raise HTTPException(
            status_code=503,
            detail="InfluxDB settings are incomplete. Check backend/.env.",
        )
    return url, org, bucket, token


def run_flux_query(flux: str) -> str:
    url, org, _bucket, token = influx_settings()
    endpoint = f"{url}/api/v2/query?{urlencode({'org': org})}"
    request = Request(
        endpoint,
        data=flux.encode("utf-8"),
        headers={
            "Authorization": f"Token {token}",
            "Content-Type": "application/vnd.flux",
            "Accept": "application/csv",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=8) as response:
            return response.read().decode("utf-8")
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        # Keep credentials and provider response details out of API errors.
        raise HTTPException(
            status_code=503,
            detail="Could not connect to InfluxDB. Check that Docker is running and the local settings are correct.",
        ) from exc


def write_influx_point(
    measurement: str,
    field: str,
    value: float,
    location: str,
    timestamp: datetime | None = None,
) -> None:
    url, org, bucket, token = influx_settings()
    point = (
        f"{escape_tag(measurement)},location={escape_tag(location)} "
        f"{escape_tag(field)}={value!r}"
    )
    if timestamp is not None:
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        point += f" {int(timestamp.timestamp() * 1_000_000_000)}"

    endpoint = f"{url}/api/v2/write?{urlencode({'org': org, 'bucket': bucket, 'precision': 'ns'})}"
    request = Request(
        endpoint,
        data=point.encode("utf-8"),
        headers={"Authorization": f"Token {token}", "Content-Type": "text/plain; charset=utf-8"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=8):
            pass
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        raise HTTPException(
            status_code=503,
            detail="Could not write to InfluxDB. Check that Docker is running and the local settings are correct.",
        ) from exc


def openaq_get(path: str, params: dict[str, str]) -> dict:
    api_key = os.getenv("OPENAQ_API_KEY", "")
    if not api_key:
        raise HTTPException(status_code=503, detail="OpenAQ is not configured. Add its key to backend/.env and restart the backend.")
    endpoint = f"https://api.openaq.org/v3/{path}?{urlencode(params)}"
    request = Request(
        endpoint,
        headers={"X-API-Key": api_key, "Accept": "application/json"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        message = "OpenAQ rejected the request. Check that the API key is valid and the account is verified."
        if exc.code == 429:
            message = "OpenAQ request limit reached. Wait a moment and try again."
        raise HTTPException(status_code=502, detail=message) from exc
    except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="Could not reach OpenAQ. Check your internet connection and try again.") from exc


@app.get("/api/geocode")
def geocode_location(name: str = Query(min_length=2, max_length=120)):
    search_name = name.strip()
    normalized = re.sub(r"\s+", " ", search_name.lower()).strip()
    specific_place = any(word in normalized for word in ("station", "university", "college", "hospital", "airport", "sppu", "dapodi", "mall"))
    photon_query = search_name
    if "sppu" in normalized:
        photon_query = "Savitribai Phule Pune University, Pune, Maharashtra, India"
    elif "pune" in normalized and "railway station" in normalized:
        photon_query = "Pune Junction railway station, Pune, Maharashtra, India"
    elif "dapodi" in normalized and "pune" not in normalized:
        photon_query = "Dapodi, Pune, Maharashtra, India"

    photon_params = {"q": photon_query, "limit": "8", "lang": "en"}
    if "pune" in normalized or "sppu" in normalized or "dapodi" in normalized:
        photon_params.update({"lat": "18.5204", "lon": "73.8567", "zoom": "12", "location_bias_scale": "0.2"})
    try:
        photon_payload = photon_search("https://photon.komoot.io/api/?" + urlencode(photon_params))
        features = photon_payload.get("features", [])
        photon_results = []
        for feature in features:
            properties = feature.get("properties") or {}
            point = feature.get("geometry", {}).get("coordinates") or []
            if len(point) < 2:
                continue
            if ("pune" in normalized or "sppu" in normalized or "dapodi" in normalized) and properties.get("countrycode", "").lower() not in {"in", ""}:
                continue
            place_name = properties.get("name") or properties.get("street") or properties.get("city")
            if not place_name:
                continue
            photon_results.append({
                "name": place_name,
                "admin1": properties.get("city") or properties.get("district") or properties.get("state"),
                "country": properties.get("country"),
                "latitude": point[1],
                "longitude": point[0],
                "place_type": " ".join(str(value) for value in (properties.get("osm_key"), properties.get("osm_value")) if value),
            })
        if photon_results:
            return {"results": photon_results, "source": "OpenStreetMap Photon"}
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError):
        pass

    # Don't silently turn a missing landmark into a city-center route.
    if specific_place:
        return {"results": [], "source": "OpenStreetMap Photon", "message": "That landmark was not found. Try its full name and city, such as “Pune Junction railway station, Pune”."}

    endpoint = "https://geocoding-api.open-meteo.com/v1/search?" + urlencode(
        {"name": search_name, "count": "5", "language": "en", "format": "json"}
    )
    request = Request(endpoint, headers={"Accept": "application/json"}, method="GET")
    try:
        with urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="Could not look up that place. Check your internet connection and try again.") from exc

    places = payload.get("results", [])
    return {
        "source": "Open-Meteo",
        "results": [
            {
                "name": place.get("name"),
                "admin1": place.get("admin1"),
                "country": place.get("country"),
                "latitude": place.get("latitude"),
                "longitude": place.get("longitude"),
            }
            for place in places
        ]
    }


@app.get("/api/routes")
def get_driving_routes(
    from_latitude: float = Query(ge=-90, le=90),
    from_longitude: float = Query(ge=-180, le=180),
    to_latitude: float = Query(ge=-90, le=90),
    to_longitude: float = Query(ge=-180, le=180),
):
    coordinates = f"{from_longitude},{from_latitude};{to_longitude},{to_latitude}"
    endpoint = f"https://router.project-osrm.org/route/v1/driving/{coordinates}?{urlencode({'alternatives': '2', 'overview': 'full', 'geometries': 'geojson'})}"
    request = Request(endpoint, headers={"Accept": "application/json", "User-Agent": "AirSenseEnvironmentalDashboard/1.0"}, method="GET")
    try:
        with urlopen(request, timeout=25) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise HTTPException(status_code=502, detail="The route service could not find a route. Try nearby landmarks or a full city name.") from exc
    except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="Could not reach the route service. Check your internet connection and try again.") from exc
    if payload.get("code") != "Ok" or not payload.get("routes"):
        raise HTTPException(status_code=404, detail="No driving route was found between those places.")
    return {"routes": payload["routes"], "waypoints": payload.get("waypoints", [])}


@app.get("/api/weather")
def get_current_weather(
    latitude: float = Query(ge=-90, le=90),
    longitude: float = Query(ge=-180, le=180),
):
    api_key = os.getenv("OPENWEATHER_API_KEY", "")
    if not api_key:
        raise HTTPException(status_code=503, detail="Weather is not configured. Add OPENWEATHER_API_KEY to backend/.env and restart the backend.")

    endpoint = "https://api.openweathermap.org/data/2.5/weather?" + urlencode(
        {"lat": latitude, "lon": longitude, "units": "metric", "appid": api_key}
    )
    request = Request(endpoint, headers={"Accept": "application/json"}, method="GET")
    try:
        with urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        message = "OpenWeatherMap rejected the request. Check that the API key is correct and active."
        if exc.code == 429:
            message = "OpenWeatherMap request limit reached. Wait a moment and try again."
        raise HTTPException(status_code=502, detail=message) from exc
    except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="Could not reach OpenWeatherMap. Check your internet connection and try again.") from exc

    main = payload.get("main") or {}
    weather_item = (payload.get("weather") or [{}])[0]
    wind = payload.get("wind") or {}
    location_name = payload.get("name") or "Selected location"
    country = (payload.get("sys") or {}).get("country")
    location_label = f"{location_name}, {country}" if country else location_name
    observed_at = datetime.fromtimestamp(payload.get("dt", datetime.now(timezone.utc).timestamp()), tz=timezone.utc)
    stored = 0
    for field, value in (
        ("temperature_c", main.get("temp")),
        ("humidity_pct", main.get("humidity")),
        ("wind_speed_m_s", wind.get("speed")),
    ):
        if value is None:
            continue
        write_influx_point("weather", field, float(value), location_label, observed_at)
        stored += 1

    return {
        "source": "OpenWeatherMap",
        "location": location_label,
        "temperature_c": main.get("temp"),
        "description": weather_item.get("description"),
        "humidity_pct": main.get("humidity"),
        "wind_speed_m_s": wind.get("speed"),
        "observed_at": observed_at.isoformat(),
        "stored": stored,
    }


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius_km = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    term = math.sin(delta_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    return 2 * radius_km * math.asin(math.sqrt(term))


def parse_influx_csv(content: str) -> list[dict[str, str]]:
    rows = csv.reader(StringIO(content))
    header: list[str] | None = None
    readings: list[dict[str, str]] = []
    for row in rows:
        if not row or (row[0].startswith("#")):
            continue
        if header is None:
            header = row
            continue
        if row == header:
            continue
        if len(row) < len(header):
            row.extend([""] * (len(header) - len(row)))
        readings.append(dict(zip(header, row)))
    return readings

  
class IDWRequest(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
class ForecastHour(BaseModel):
    pm25: float = Field(ge=0)
    pm10: float = Field(ge=0)
    no2: float = Field(ge=0)


class GRUForecastRequest(BaseModel):
    history: list[ForecastHour] = Field(
        min_length=24,
        max_length=24
    )


@app.post("/api/spatial/idw")
def predict_spatial_pm25(request: IDWRequest):
    """Estimate PM2.5 at coordinates using historical IDW data."""

    import pandas as pd

    data_path = (
        Path(__file__).resolve().parent
        / "Data"
        / "idw_training_data.csv"
    )

    if not data_path.exists():
        raise HTTPException(
            status_code=503,
            detail="IDW station dataset is unavailable."
        )

    df = pd.read_csv(data_path)

    required_columns = ["latitude", "longitude", "pm25"]

    if not all(column in df.columns for column in required_columns):
        raise HTTPException(
            status_code=500,
            detail="IDW dataset is missing required columns."
        )

    df = df.dropna(subset=required_columns)

    if df.empty:
        raise HTTPException(
            status_code=503,
            detail="No valid IDW station readings are available."
        )

    estimated_pm25 = idw_interpolation(
        df,
        request.latitude,
        request.longitude,
        power=2
    )

    if not math.isfinite(estimated_pm25):
        raise HTTPException(
            status_code=500,
            detail="IDW calculation returned an invalid result."
        )

    return {
        "source": "local_idw_historical_demo",
        "latitude": request.latitude,
        "longitude": request.longitude,
        "estimated_pm25": round(estimated_pm25, 2),
        "units": "µg/m³",
        "station_count": len(df),
        "data_timestamp": "2026-11-23",
        "is_live": False,
        "note": "Historical prototype estimate; not a live measurement."
    }
_GRU_ASSETS = None


def get_gru_forecast_assets():
    """Load and cache the trained GRU model and its matching preprocessing scalers."""
    global _GRU_ASSETS

    if _GRU_ASSETS is None:
        import joblib
        from tensorflow.keras.models import load_model

        model_path = (
            Path(__file__).resolve().parent
            / "models"
            / "pm25_gru_clean.keras"
        )
        scaler_path = (
            Path(__file__).resolve().parent
            / "models"
            / "clean_sequence_scalers.joblib"
        )

        if not model_path.is_file() or not scaler_path.is_file():
            raise HTTPException(
                status_code=503,
                detail="GRU model or scaler file is unavailable.",
            )

        model = load_model(model_path)
        scalers = joblib.load(scaler_path)

        required_scaler_keys = {
            "feature_scaler",
            "target_scaler",
            "features",
            "lookback",
        }
        if not isinstance(scalers, dict) or not required_scaler_keys.issubset(scalers):
            raise HTTPException(
                status_code=500,
                detail="GRU scaler artifact has an unexpected format.",
            )

        _GRU_ASSETS = (model, scalers)

    return _GRU_ASSETS

_GRU_24H_ASSETS = None


def get_gru_24h_forecast_assets():
    global _GRU_24H_ASSETS

    if _GRU_24H_ASSETS is None:
        import joblib
        from tensorflow.keras.models import load_model

        model_path = (
            Path(__file__).resolve().parent
            / "models"
            / "pm25_gru_3h_to_24h.keras"
        )

        scaler_path = (
            Path(__file__).resolve().parent
            / "models"
            / "pm25_3h_to_24h_scalers.joblib"
        )

        if not model_path.is_file() or not scaler_path.is_file():
            raise HTTPException(
                status_code=503,
                detail="24-hour GRU model or scaler file is unavailable."
            )

        model = load_model(model_path, compile=False)
        scalers = joblib.load(scaler_path)

        required_keys = {
            "feature_scaler",
            "target_scaler",
            "features",
            "lookback",
            "horizons"
        }

        if (
            not isinstance(scalers, dict)
            or not required_keys.issubset(scalers)
        ):
            raise HTTPException(
                status_code=500,
                detail="24-hour GRU scaler artifact has an unexpected format."
            )

        expected_horizons = [3, 6, 9, 12, 15, 18, 21, 24]

        if (
            scalers["features"] != ["pm25", "pm10", "no2"]
            or int(scalers["lookback"]) != 24
            or list(scalers["horizons"]) != expected_horizons
            or model.output_shape[-1] != len(expected_horizons)
        ):
            raise HTTPException(
                status_code=500,
                detail="24-hour GRU model configuration is unexpected."
            )

        _GRU_24H_ASSETS = (model, scalers)

    return _GRU_24H_ASSETS


@app.post("/api/forecast/gru")
def forecast_pm25_gru(request: GRUForecastRequest):
    import numpy as np

    model, scalers = get_gru_forecast_assets()

    features = scalers["features"]
    lookback = int(scalers["lookback"])

    if features != ["pm25", "pm10", "no2"]:
        raise HTTPException(
            status_code=500,
            detail="Unexpected GRU feature configuration."
        )

    if len(request.history) != lookback:
        raise HTTPException(
            status_code=422,
            detail=f"Exactly {lookback} hourly readings are required."
        )

    raw_data = np.array(
        [
            [getattr(hour, feature) for feature in features]
            for hour in request.history
        ],
        dtype=float
    )

    scaled_data = scalers["feature_scaler"].transform(raw_data)

    model_input = scaled_data.reshape(1, lookback, len(features))

    scaled_prediction = model.predict(
        model_input,
        verbose=0
    )

    prediction = scalers["target_scaler"].inverse_transform(
        scaled_prediction
    )[0][0]

    if not math.isfinite(float(prediction)):
        raise HTTPException(
            status_code=500,
            detail="GRU model returned an invalid prediction."
        )

    predicted_pm25 = max(0.0, float(prediction))

    return {
        "source": "clean_gru_model",
        "forecast_horizon_hours": 1,
        "predicted_pm25": round(predicted_pm25, 2),
        "units": "µg/m³",
        "lookback_hours": lookback,
        "features": features,
        "is_live": False,
        "note": (
            "Forecast based on supplied historical readings. "
            "This endpoint does not fetch live air-quality data."
        )
    }

@app.get("/api/forecast/gru-24h/automatic")
def forecast_pm25_gru_24h_automatic():
    from datetime import datetime, timezone

    # Reuse the working InfluxDB preview endpoint.
    preview = preview_gru_24h_input()
    rows = preview.get("readings", [])

    # Keep only rows with valid timestamps and all 3 pollutant values.
    readings_by_time = {}

    for row in rows:
        try:
            timestamp_text = row.get("timestamp")

            if not timestamp_text:
                continue

            timestamp = datetime.fromisoformat(
                timestamp_text.replace("Z", "+00:00")
            )

            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(
                    tzinfo=timezone.utc
                )

            timestamp = timestamp.astimezone(timezone.utc)

            pm25 = float(row["pm25"])
            pm10 = float(row["pm10"])
            no2 = float(row["no2"])

            if not all(
                math.isfinite(value) and value >= 0
                for value in [pm25, pm10, no2]
            ):
                continue

            readings_by_time[timestamp] = ForecastHour(
                pm25=pm25,
                pm10=pm10,
                no2=no2,
            )

        except (ValueError, TypeError, KeyError):
            continue

    # Sort the complete readings from oldest to newest.
    sorted_readings = sorted(
        readings_by_time.items(),
        key=lambda item: item[0]
    )

    if len(sorted_readings) < 24:
        raise HTTPException(
            status_code=503,
            detail=(
                "Not enough complete hourly readings. "
                "At least 24 are required."
            )
        )

    # Select the latest 24 complete hourly readings.
    latest_24 = sorted_readings[-24:]

    # Confirm the readings are consecutive hourly records.
    for index in range(1, len(latest_24)):
        previous_time = latest_24[index - 1][0]
        current_time = latest_24[index][0]

        difference = (
            current_time - previous_time
        ).total_seconds()

        if difference != 3600:
            raise HTTPException(
                status_code=503,
                detail=(
                    "The latest 24 readings are not consecutive "
                    "hourly records. Cannot forecast safely."
                )
            )

    history = [
        reading
        for _timestamp, reading in latest_24
    ]

    # Reuse the existing multi-horizon GRU endpoint logic.
    request = GRUForecastRequest(history=history)

    result = forecast_pm25_gru_24h(request)

    result["source"] = "influxdb_multi_horizon_gru"
    result["is_live"] = False
    result["station"] = "R K Puram, Delhi - DPCC"

    result["input_period"] = {
        "readings_used": 24,
        "start_timestamp": latest_24[0][0].isoformat(),
        "end_timestamp": latest_24[-1][0].isoformat(),
    }

    result["unit_warning"] = (
        "Confirm that the NO2 unit in the training dataset "
        "matches the InfluxDB sensor unit (ppb) before "
        "interpreting forecasts as reliable."
    )

    result["note"] = (
        "Forecast generated from the latest 24 complete "
        "hourly InfluxDB readings. This is historical sensor "
        "data, not a guaranteed live measurement."
    )

    return result

@app.post("/api/forecast/gru-24h")
def forecast_pm25_gru_24h(request: GRUForecastRequest):
    import numpy as np

    model, scalers = get_gru_24h_forecast_assets()

    features = scalers["features"]
    lookback = int(scalers["lookback"])
    horizons = list(scalers["horizons"])

    raw_data = np.array(
        [
            [getattr(hour, feature) for feature in features]
            for hour in request.history
        ],
        dtype=float
    )

    scaled_data = scalers["feature_scaler"].transform(
        raw_data
    )

    model_input = scaled_data.reshape(
        1,
        lookback,
        len(features)
    )

    predictions_scaled = model.predict(
        model_input,
        verbose=0
    )

    if predictions_scaled.shape != (1, len(horizons)):
        raise HTTPException(
            status_code=500,
            detail="24-hour GRU returned an unexpected prediction shape."
        )

    predictions = scalers["target_scaler"].inverse_transform(
        predictions_scaled.reshape(-1, 1)
    ).reshape(-1)

    if not np.isfinite(predictions).all():
        raise HTTPException(
            status_code=500,
            detail="24-hour GRU returned invalid predictions."
        )

    forecast = [
        {
            "hours_ahead": horizon,
            "predicted_pm25": round(
                max(0.0, float(prediction)), 2
            )
        }
        for horizon, prediction in zip(
            horizons,
            predictions
        )
    ]

    return {
        "source": "multi_horizon_gru",
        "forecast": forecast,
        "units": "µg/m³",
        "lookback_hours": lookback,
        "is_live": False,
        "note": (
            "Forecast based on supplied historical readings. "
            "This endpoint does not fetch live air-quality data."
        )
    }

@app.get("/health")
def health_check():
    return {"status": "ok", "service": "airsense-api"}


@app.get("/health/influxdb")
def influx_health_check():
    _url, _org, bucket, _token = influx_settings()
    flux = f"from(bucket: {json.dumps(bucket)}) |> range(start: -1h) |> limit(n: 1)"
    run_flux_query(flux)
    return {"status": "ok", "service": "influxdb", "bucket": bucket}


@app.get("/health/connections")
def connection_status():
    """Expose configuration state only; never return API keys or tokens."""
    return {
        "openaq_configured": bool(os.getenv("OPENAQ_API_KEY", "").strip()),
        "weather_configured": bool(os.getenv("OPENWEATHER_API_KEY", "").strip()),
    }



@app.get("/api/readings")
def get_readings(
    start: str = Query(default="-24h", pattern=r"^-[0-9]+[smhdw]$"),
    location: str | None = Query(default=None, max_length=120),
):
    _url, _org, bucket, _token = influx_settings()
    filters = ""

    if location:
        filters = f" |> filter(fn: (r) => r.location == {json.dumps(location)})"

    flux = (
        f"from(bucket: {json.dumps(bucket)})"
        f" |> range(start: {start})"
        ' |> filter(fn: (r) => r._measurement == "air_quality")'
        f"{filters}"
        ' |> sort(columns: ["_time"], desc: true)'
        " |> limit(n: 500)"
    )

    readings = parse_influx_csv(run_flux_query(flux))
    return {
        "source": "influxdb",
        "bucket": bucket,
        "count": len(readings),
        "readings": readings,
    }

@app.get("/api/forecast/gru-24h/input-preview")
def preview_gru_24h_input():
    _url, _org, bucket, _token = influx_settings()

    pm25_sensor = "OpenAQ sensor 12234787"
    pm10_sensor = "OpenAQ sensor 12234786"
    no2_sensor = "OpenAQ sensor 12234784"

    flux = (
        f"from(bucket: {json.dumps(bucket)})"
        ' |> range(start: -30d)'
        ' |> filter(fn: (r) => r._measurement == "air_quality")'
        ' |> filter(fn: (r) => '
        f'r.location == {json.dumps(pm25_sensor)} or '
        f'r.location == {json.dumps(pm10_sensor)} or '
        f'r.location == {json.dumps(no2_sensor)})'
        ' |> filter(fn: (r) => '
        'r._field == "pm25" or '
        'r._field == "pm10" or '
        'r._field == "no2")'
        ' |> aggregateWindow(every: 1h, fn: mean, createEmpty: false)'
        ' |> group(columns: [])'
        ' |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")'
        ' |> keep(columns: ["_time", "pm25", "pm10", "no2"])'
        # Fetch the newest rows first, limit them, then return chronological order.
        ' |> sort(columns: ["_time"], desc: true)'
        ' |> limit(n: 100)'
        ' |> sort(columns: ["_time"])'
    )

    raw_data = run_flux_query(flux)
    rows = parse_influx_csv(raw_data)

    preview = []

    for row in rows:
        item = {
            "timestamp": row.get("_time"),
            "pm25": row.get("pm25"),
            "pm10": row.get("pm10"),
            "no2": row.get("no2"),
        }
        preview.append(item)

    return {
        "source": "influxdb",
        "station": "R K Puram, Delhi - DPCC",
        "bucket": bucket,
        "count": len(preview),
        "readings": preview,
    }


class ReadingInput(BaseModel):
    measurement: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    field: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    value: float
    location: str = Field(min_length=1, max_length=120)
    timestamp: datetime | None = None


class RouteSample(BaseModel):
    route_index: int = Field(ge=0, le=2)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)



class RouteAirRequest(BaseModel):
    samples: list[RouteSample] = Field(min_length=1, max_length=12)


def escape_tag(value: str) -> str:
    return value.replace("\\", "\\\\").replace(",", "\\,").replace("=", "\\=").replace(" ", "\\ ")


@app.post("/api/readings")
def write_reading(reading: ReadingInput):
    if not math.isfinite(reading.value):
        raise HTTPException(status_code=422, detail="Reading value must be a finite number.")

    write_influx_point(reading.measurement, reading.field, reading.value, reading.location, reading.timestamp)
    return {"status": "stored", "measurement": reading.measurement, "location": reading.location}


@app.get("/api/openaq/nearby")
def get_nearby_air_quality(
    latitude: float = Query(ge=-90, le=90),
    longitude: float = Query(ge=-180, le=180),
    radius: int = Query(default=25000, ge=1000, le=25000),
):
    locations_response = openaq_get(
        "locations",
        {"coordinates": f"{latitude:.4f},{longitude:.4f}", "radius": str(radius), "limit": "100", "page": "1"},
    )
    locations = locations_response.get("results", [])
    candidates = []
    for item in locations:
        coordinates = item.get("coordinates") or {}
        station_lat = coordinates.get("latitude")
        station_lon = coordinates.get("longitude")
        if station_lat is None or station_lon is None:
            continue
        candidates.append((haversine_km(latitude, longitude, station_lat, station_lon), item))
    if not candidates:
        return {"source": "OpenAQ", "station": None, "readings": [], "stored": 0, "message": "No monitoring stations were found within this radius."}

    distance_km, station = min(candidates, key=lambda pair: pair[0])
    sensors = station.get("sensors") or []
    if not sensors:
        sensors_response = openaq_get(f"locations/{station['id']}/sensors", {"limit": "100", "page": "1"})
        sensors = sensors_response.get("results", [])
    sensor_by_id = {sensor.get("id"): sensor for sensor in sensors}

    latest_response = openaq_get(f"locations/{station['id']}/latest", {"limit": "100", "page": "1"})
    readings = []
    stored = 0
    station_label = station.get("name") or station.get("locality") or f"OpenAQ station {station['id']}"
    for item in latest_response.get("results", []):
        sensor = sensor_by_id.get(item.get("sensorsId"), {})
        parameter = sensor.get("parameter") or {}
        field = str(parameter.get("name") or "").lower()
        value = item.get("value")
        if not field or not re.fullmatch(r"[a-z0-9_-]+", field) or value is None:
            continue
        try:
            numeric_value = float(value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(numeric_value):
            continue

        observed_at = None
        utc_time = (item.get("datetime") or {}).get("utc")
        if utc_time:
            try:
                observed_at = datetime.fromisoformat(utc_time.replace("Z", "+00:00"))
            except ValueError:
                observed_at = None
        try:
            write_influx_point("air_quality", field, numeric_value, station_label, observed_at)
            stored += 1
        except HTTPException:
            raise

        readings.append({
            "parameter": field,
            "units": parameter.get("units"),
            "value": numeric_value,
            "datetime": utc_time,
            "station": station_label,
        })

    return {
        "source": "OpenAQ",
        "station": station_label,
        "station_coordinates": station.get("coordinates"),
        "distance_km": round(distance_km, 2),
        "readings": readings,
        "stored": stored,
        "message": None if readings else "The nearest station has no recent measurements available.",
    }


@app.get("/api/openaq/area")
def get_area_air_quality(
    latitude: float = Query(ge=-90, le=90),
    longitude: float = Query(ge=-180, le=180),
    radius: int = Query(default=10000, ge=1000, le=25000),
):
    """Return latest readings from a handful of nearby stations for area comparison."""
    locations_response = openaq_get(
        "locations",
        {"coordinates": f"{latitude:.4f},{longitude:.4f}", "radius": str(radius), "limit": "100", "page": "1"},
    )
    candidates = []
    for station in locations_response.get("results", []):
        coordinates = station.get("coordinates") or {}
        station_lat = coordinates.get("latitude")
        station_lon = coordinates.get("longitude")
        if station_lat is None or station_lon is None:
            continue
        distance = haversine_km(latitude, longitude, station_lat, station_lon)
        candidates.append((distance, station))

    stations = []
    for distance, station in sorted(candidates, key=lambda item: item[0])[:5]:
        sensors = station.get("sensors") or []
        if not sensors:
            sensor_response = openaq_get(f"locations/{station['id']}/sensors", {"limit": "100", "page": "1"})
            sensors = sensor_response.get("results", [])
        sensor_by_id = {sensor.get("id"): sensor for sensor in sensors}
        latest_response = openaq_get(f"locations/{station['id']}/latest", {"limit": "100", "page": "1"})
        station_label = station.get("name") or station.get("locality") or f"OpenAQ station {station['id']}"
        readings = []
        for item in latest_response.get("results", []):
            sensor = sensor_by_id.get(item.get("sensorsId"), {})
            parameter = sensor.get("parameter") or {}
            field = str(parameter.get("name") or "").lower()
            value = item.get("value")
            if not field or not re.fullmatch(r"[a-z0-9_-]+", field) or value is None:
                continue
            try:
                numeric_value = float(value)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(numeric_value):
                continue
            utc_time = (item.get("datetime") or {}).get("utc")
            observed_at = None
            if utc_time:
                try:
                    observed_at = datetime.fromisoformat(utc_time.replace("Z", "+00:00"))
                except ValueError:
                    pass
            write_influx_point("air_quality", field, numeric_value, station_label, observed_at)
            readings.append({"parameter": field, "units": parameter.get("units"), "value": numeric_value, "datetime": utc_time})

        coordinates = station.get("coordinates") or {}
        stations.append({
            "station": station_label,
            "latitude": coordinates.get("latitude"),
            "longitude": coordinates.get("longitude"),
            "distance_km": round(distance, 2),
            "readings": readings,
        })

    return {"source": "OpenAQ", "radius_m": radius, "stations": stations, "count": len(stations)}


@app.post("/api/openaq/route-readings")
def get_route_air_quality(request: RouteAirRequest):
    """Sample nearby monitoring stations along candidate routes for a cautious comparison."""
    station_cache: dict[int, dict] = {}
    samples = []
    for sample in request.samples:
        locations_response = openaq_get(
            "locations",
            {"coordinates": f"{sample.latitude:.4f},{sample.longitude:.4f}", "radius": "5000", "limit": "30", "page": "1"},
        )
        candidates = []
        for station in locations_response.get("results", []):
            coordinates = station.get("coordinates") or {}
            station_lat = coordinates.get("latitude")
            station_lon = coordinates.get("longitude")
            if station_lat is not None and station_lon is not None:
                candidates.append((haversine_km(sample.latitude, sample.longitude, station_lat, station_lon), station))
        if not candidates:
            samples.append({"route_index": sample.route_index, "station": None, "distance_km": None, "pm25": None, "units": None})
            continue

        station_distance, station = min(candidates, key=lambda item: item[0])
        station_id = int(station["id"])
        if station_id not in station_cache:
            sensors = station.get("sensors") or []
            if not sensors:
                sensor_response = openaq_get(f"locations/{station_id}/sensors", {"limit": "100", "page": "1"})
                sensors = sensor_response.get("results", [])
            sensor_by_id = {sensor.get("id"): sensor for sensor in sensors}
            latest_response = openaq_get(f"locations/{station_id}/latest", {"limit": "100", "page": "1"})
            station_label = station.get("name") or station.get("locality") or f"OpenAQ station {station_id}"
            pm25 = None
            pm25_units = None
            readings = []
            for item in latest_response.get("results", []):
                sensor = sensor_by_id.get(item.get("sensorsId"), {})
                parameter = sensor.get("parameter") or {}
                field = str(parameter.get("name") or "").lower()
                value = item.get("value")
                if not field or value is None:
                    continue
                try:
                    numeric_value = float(value)
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(numeric_value) or not re.fullmatch(r"[a-z0-9_-]+", field):
                    continue
                utc_time = (item.get("datetime") or {}).get("utc")
                observed_at = None
                if utc_time:
                    try:
                        observed_at = datetime.fromisoformat(utc_time.replace("Z", "+00:00"))
                    except ValueError:
                        pass
                write_influx_point("air_quality", field, numeric_value, station_label, observed_at)
                readings.append({"parameter": field, "value": numeric_value, "units": parameter.get("units")})
                if field == "pm25":
                    pm25 = numeric_value
                    pm25_units = parameter.get("units")
            station_coordinates = station.get("coordinates") or {}
            station_cache[station_id] = {
                "station": station_label,
                "latitude": station_coordinates.get("latitude"),
                "longitude": station_coordinates.get("longitude"),
                "pm25": pm25,
                "units": pm25_units,
                "readings": readings,
            }

        saved_station = station_cache[station_id]
        samples.append({
            "route_index": sample.route_index,
            "station": saved_station["station"],
            "latitude": saved_station["latitude"],
            "longitude": saved_station["longitude"],
            "distance_km": round(station_distance, 2),
            "pm25": saved_station["pm25"],
            "units": saved_station["units"],
        })

    summaries = []
    for route_index in sorted({sample.route_index for sample in request.samples}):
        route_samples = [sample for sample in samples if sample["route_index"] == route_index]
        values = [sample["pm25"] for sample in route_samples if sample["pm25"] is not None]
        summaries.append({
            "route_index": route_index,
            "sample_count": len(route_samples),
            "measured_count": len(values),
            "mean_pm25": round(sum(values) / len(values), 2) if values else None,
        })
    return {"source": "OpenAQ", "samples": samples, "routes": summaries}


@app.get("/api/openaq/locations")
def get_openaq_locations(
    iso: str = Query(default="IN", min_length=2, max_length=2),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=1000),
):
    """Discover air-quality monitoring stations by country."""
    country_code = iso.upper()

    response = openaq_get(
        "locations",
        {
            "iso": country_code,
            "limit": str(limit),
            "page": str(page),
            "monitor": "true",
        },
    )

    locations = []

    for station in response.get("results", []):
        coordinates = station.get("coordinates") or {}

        sensors = []
        for sensor in station.get("sensors") or []:
            parameter = sensor.get("parameter") or {}

            sensors.append({
                "sensor_id": sensor.get("id"),
                "parameter": parameter.get("name"),
                "units": parameter.get("units"),
            })

        locations.append({
            "location_id": station.get("id"),
            "name": station.get("name"),
            "locality": station.get("locality"),
            "country": (station.get("country") or {}).get("name"),
            "latitude": coordinates.get("latitude"),
            "longitude": coordinates.get("longitude"),
            "first_reading": (station.get("datetimeFirst") or {}).get("utc"),
            "last_reading": (station.get("datetimeLast") or {}).get("utc"),
            "sensors": sensors,
        })

    return {
        "source": "OpenAQ",
        "country_code": country_code,
        "page": page,
        "count": len(locations),
        "total_found": (response.get("meta") or {}).get("found"),
        "locations": locations,
    }

@app.get("/api/openaq/historical")
def get_openaq_historical(
    sensor_id: int = Query(ge=1),
    datetime_from: str = Query(default="2026-11-16T00:00:00Z"),
    datetime_to: str = Query(default="2026-11-23T23:59:59Z"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=1000),
):
    """Get historical hourly measurements for one OpenAQ sensor."""
    response = openaq_get(
        f"sensors/{sensor_id}/hours",
        {
            "datetime_from": datetime_from,
            "datetime_to": datetime_to,
            "page": str(page),
            "limit": str(limit),
        },
    )

    results = response.get("results", [])
    
    saved_count = 0

    for item in results:
        value = item.get("value")
        if value is None:
            continue

        try:
            numeric_value = float(value)
        except (TypeError, ValueError):
            continue

        if not math.isfinite(numeric_value):
            continue

        parameter = item.get("parameter") or {}
        field = str(parameter.get("name") or "").lower().strip()

        if not re.fullmatch(r"[a-z0-9_-]+", field):
            continue

        period = item.get("period") or {}
        datetime_info = period.get("datetimeTo") or period.get("datetimeFrom") or {}
        utc_time = datetime_info.get("utc")

        observed_at = None
        if utc_time:
            try:
                observed_at = datetime.fromisoformat(
                    utc_time.replace("Z", "+00:00")
                )
            except ValueError:
                continue
        else:
            continue

        write_influx_point(
            "air_quality",
            field,
            numeric_value,
            f"OpenAQ sensor {sensor_id}",
            observed_at,
        )

        saved_count += 1

    return {
        "source": "OpenAQ",
        "sensor_id": sensor_id,
        "count": len(results),
        "saved_to_influxdb": saved_count,
        "meta": response.get("meta"),
        "results": results,
    }

@app.get("/api/openaq/working-sensors")
def get_working_sensors():
    """Return the collected list of working OpenAQ sensors."""
    import json
    from pathlib import Path

    sensor_file = Path(__file__).resolve().parent / "working_sensors.json"

    if not sensor_file.exists():
        raise HTTPException(
            status_code=404,
            detail="working_sensors.json not found"
        )

    with open(sensor_file, "r", encoding="utf-8") as file:
        sensors = json.load(file)

    return {
        "count": len(sensors),
        "sensors": sensors
    }    

@app.post("/api/openaq/collect-working-sensors")
def collect_working_sensors(
    datetime_from: str = Query(default="2026-10-24T00:00:00Z"),
    datetime_to: str = Query(default="2026-11-23T23:59:59Z"),
    limit: int = Query(default=100, ge=1, le=1000),
):
    """Collect historical readings for all working sensors."""
    import json
    import time
    from pathlib import Path

    sensor_file = Path(__file__).resolve().parent / "working_sensors.json"

    if not sensor_file.exists():
        raise HTTPException(
            status_code=404,
            detail="working_sensors.json not found"
        )

    with open(sensor_file, "r", encoding="utf-8") as file:
        sensors = json.load(file)

    total_saved = 0
    successful_sensors = 0
    failed_sensors = []
    sensor_results = []

    for sensor in sensors:
        sensor_id = sensor.get("sensor_id")

        if not sensor_id:
            continue

        try:
            result = get_openaq_historical(
                sensor_id=int(sensor_id),
                datetime_from=datetime_from,
                datetime_to=datetime_to,
                page=1,
                limit=limit,
            )

            saved = result.get("saved_to_influxdb", 0)
            total_saved += saved

            if saved > 0:
                successful_sensors += 1

            sensor_results.append({
                "sensor_id": sensor_id,
                "saved": saved,
            })

        except Exception as error:
            failed_sensors.append({
                "sensor_id": sensor_id,
                "error": str(error),
            })

        time.sleep(0.3)

    return {
        "total_sensors": len(sensors),
        "successful_sensors": successful_sensors,
        "failed_sensors": len(failed_sensors),
        "total_readings_saved": total_saved,
        "sensor_results": sensor_results,
        "errors": failed_sensors,
    }
@app.get("/api/readings/summary")
def get_readings_summary(
    start: str = Query(default="-24h", pattern=r"^-[0-9]+[smhdw]$"),
    location: str | None = Query(default=None, max_length=120),
):
    _url, _org, bucket, _token = influx_settings()

    filters = ""

    if location:
        filters = f" |> filter(fn: (r) => r.location == {json.dumps(location)})"

    flux = (
        f"from(bucket: {json.dumps(bucket)})"
        f" |> range(start: {start})"
        ' |> filter(fn: (r) => r._measurement == "air_quality")'
        f"{filters}"
        ' |> group(columns: ["_field"])'
        " |> mean()"
    )

    readings = parse_influx_csv(run_flux_query(flux))

    summary = []

    for reading in readings:
        pollutant = reading.get("_field")
        average = reading.get("_value")

        if pollutant is not None and average is not None:
            summary.append({
                "pollutant": pollutant,
                "average": float(average),
            })

    return {
        "source": "influxdb",
        "bucket": bucket,
        "count": len(summary),
        "summary": summary,
    }
@app.get("/api/readings/latest")
def get_latest_readings(
    start: str = Query(default="-24h", pattern=r"^-[0-9]+[smhdw]$"),
    location: str | None = Query(default=None, max_length=120),
):
    _url, _org, bucket, _token = influx_settings()

    filters = ""

    if location:
        filters = f" |> filter(fn: (r) => r.location == {json.dumps(location)})"

    flux = (
        f"from(bucket: {json.dumps(bucket)})"
        f" |> range(start: {start})"
        ' |> filter(fn: (r) => r._measurement == "air_quality")'
        f"{filters}"
        ' |> group(columns: ["_field", "location"])'
        " |> last()"
    )

    readings = parse_influx_csv(run_flux_query(flux))

    latest = []

    for reading in readings:
        pollutant = reading.get("_field")
        value = reading.get("_value")

        if pollutant is not None and value is not None:
            latest.append({
                "pollutant": pollutant,
                "value": float(value),
                "time": reading.get("_time"),
                "location": reading.get("location"),
            })

    return {
        "source": "influxdb",
        "bucket": bucket,
        "count": len(latest),
        "latest": latest,
    }


# CPCB AQI from the verified R K Puram PM2.5, PM10 and NO2 sensors.
@app.get("/api/aqi")
def get_station_aqi(
    pm25_sensor_id: int = Query(default=12234787, ge=1),
    pm10_sensor_id: int = Query(default=12234786, ge=1),
    no2_sensor_id: int = Query(default=12234784, ge=1),
):
    """Calculate a cautious 24-hour CPCB-style AQI from hourly sensor data."""
    _url, _org, bucket, _token = influx_settings()

    sensor_specs = [
        ("pm25", pm25_sensor_id, "ug/m3"),
        ("pm10", pm10_sensor_id, "ug/m3"),
        ("no2", no2_sensor_id, "ppb"),
    ]

    pollutant_results = {}
    sub_indices = {}
    minimum_samples = 16

    for pollutant, sensor_id, unit in sensor_specs:
        sensor_location = f"OpenAQ sensor {sensor_id}"
        flux = (
            f"from(bucket: {json.dumps(bucket)})"
            " |> range(start: -24h)"
            ' |> filter(fn: (r) => r._measurement == "air_quality")'
            f" |> filter(fn: (r) => r.location == {json.dumps(sensor_location)})"
            f" |> filter(fn: (r) => r._field == {json.dumps(pollutant)})"
            ' |> sort(columns: ["_time"])'
            " |> limit(n: 100)"
        )

        rows = parse_influx_csv(run_flux_query(flux))
        values = []
        timestamps = []
        for row in rows:
            raw_value = row.get("_value")
            if raw_value in (None, ""):
                continue
            try:
                value = float(raw_value)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(value) or value < 0:
                continue
            values.append(value)
            if row.get("_time"):
                timestamps.append(row.get("_time"))

        sample_count = len(values)
        average = sum(values) / sample_count if sample_count else None
        converted = (
            convert_to_cpcb_units(pollutant, average, unit)
            if average is not None
            else None
        )
        sub_index = (
            calculate_sub_index(pollutant, converted)
            if converted is not None and sample_count >= minimum_samples
            else None
        )

        pollutant_results[pollutant] = {
            "sensor_id": sensor_id,
            "source_unit": unit,
            "average_24h": round(average, 3) if average is not None else None,
            "cpcb_unit_concentration": round(converted, 3) if converted is not None else None,
            "sample_count": sample_count,
            "required_samples": minimum_samples,
            "sub_index": sub_index,
            "latest_observation": max(timestamps) if timestamps else None,
        }
        sub_indices[pollutant] = sub_index

    overall = calculate_overall_aqi(sub_indices)
    return {
        "source": "InfluxDB historical OpenAQ data",
        "station": "R K Puram, Delhi - DPCC",
        "averaging_period": "24 hours",
        "minimum_valid_hourly_samples_per_pollutant": minimum_samples,
        "aqi": overall,
        "pollutants": pollutant_results,
        "message": (
            None
            if overall is not None
            else "Insufficient valid hourly data for all three pollutants in the last 24 hours. AQI was not calculated."
        ),
    }
