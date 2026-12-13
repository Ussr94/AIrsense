import csv
import json
import math
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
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
        category = "Moderately polluted"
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


class TemperatureConversionRequest(BaseModel):
    value: float = Field(..., allow_inf_nan=False)
    from_unit: str
    to_unit: str


@app.post("/api/temperature/convert")
def convert_temperature(request: TemperatureConversionRequest):
    from_unit = request.from_unit.strip().upper()
    to_unit = request.to_unit.strip().upper()

    if from_unit not in ["C", "F"] or to_unit not in ["C", "F"]:
        raise HTTPException(
            status_code=400,
            detail="Units must be C or F."
        )

    if from_unit == to_unit:
        result = request.value
    elif from_unit == "C":
        result = (request.value * 9 / 5) + 32
    else:
        result = (request.value - 32) * 5 / 9

    return {
        "input_value": request.value,
        "from_unit": from_unit,
        "converted_value": round(result, 2),
        "to_unit": to_unit
    }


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


_nominatim_lock = threading.Lock()
_nominatim_last_request = 0.0


def _location_tokens(value: str) -> set[str]:
    """Normalize a place query into useful matching tokens."""
    ignored = {
        "india", "the", "near", "in", "at", "district", "city", "town",
        "village", "locality", "neighbourhood", "neighborhood",
    }
    return {
        token for token in re.findall(r"[a-z0-9]+", str(value).lower())
        if len(token) > 1 and token not in ignored
    }


_INDIA_CONTEXT_TERMS = {
    "india", "maharashtra", "goa", "karnataka", "gujarat", "delhi",
    "telangana", "tamil", "nadu", "kerala", "rajasthan", "uttar",
    "pradesh", "madhya", "west", "bengal", "bihar", "odisha",
    "punjab", "haryana", "assam", "pune", "mumbai", "thane",
    "nashik", "nagpur", "satara", "kolhapur",
}


def _rank_location_results(query: str, results: list[dict]) -> list[dict]:
    """Rank relevant name/context matches and prefer India only when indicated."""
    query_tokens = _location_tokens(query)
    query_lower = re.sub(r"\s+", " ", query.lower()).strip()
    explicit_country = any(
        country in query_lower
        for country in (
            "india", "united states", "usa", "uk", "united kingdom",
            "canada", "australia", "philippines", "spain", "italy",
            "france", "germany", "japan", "china", "new zealand",
            "brazil", "south africa",
        )
    )
    india_context = bool(query_tokens & _INDIA_CONTEXT_TERMS)
    explicit_india = "india" in query_tokens
    explicit_non_india = any(
        country in query_lower
        for country in (
            "philippines", "spain", "italy", "france", "germany",
            "japan", "china", "united states", "usa", "united kingdom",
            "uk", "canada", "australia", "new zealand", "brazil",
            "south africa",
        )
    )

    def score(item: dict) -> tuple[int, float]:
        name = str(item.get("name") or "").strip()
        country = str(item.get("country") or "").strip()
        context = " ".join(
            str(item.get(key) or "")
            for key in ("name", "locality", "district", "admin1", "country", "display_name")
        )
        name_tokens = _location_tokens(name)
        context_tokens = _location_tokens(context)

        points = 0
        if query_lower == name.lower():
            points += 120
        elif query_tokens and query_tokens == name_tokens:
            points += 100
        elif query_tokens and query_tokens.issubset(name_tokens):
            points += 85
        elif query_tokens and query_tokens.issubset(context_tokens):
            points += 65
        else:
            points += 12 * len(query_tokens & context_tokens)

        if india_context and country.lower() == "india":
            points += 70
        if explicit_india and country.lower() != "india":
            points -= 100
        if explicit_non_india and country.lower() == "india":
            points -= 100
        if explicit_country and country and country.lower() in query_lower:
            points += 35

        place_type = str(item.get("place_type") or "").lower()
        if any(
            word in place_type
            for word in (
                "city", "town", "village", "suburb", "neighbourhood",
                "neighborhood", "locality", "administrative",
            )
        ):
            points += 4

        return points, -float(item.get("distance_km") or 0)

    return sorted(results, key=score, reverse=True)


def _photon_results(payload: dict) -> list[dict]:
    results = []
    for feature in payload.get("features", []):
        properties = feature.get("properties") or {}
        point = (feature.get("geometry") or {}).get("coordinates") or []
        if len(point) < 2:
            continue
        try:
            longitude, latitude = float(point[0]), float(point[1])
        except (TypeError, ValueError):
            continue
        if not (
            math.isfinite(latitude)
            and math.isfinite(longitude)
            and -90 <= latitude <= 90
            and -180 <= longitude <= 180
        ):
            continue

        place_name = (
            properties.get("name")
            or properties.get("locality")
            or properties.get("street")
            or properties.get("city")
        )
        if not place_name:
            continue

        results.append({
            "name": place_name,
            "locality": properties.get("locality") or properties.get("district"),
            "admin1": properties.get("state") or properties.get("city") or properties.get("district"),
            "district": properties.get("district"),
            "country": properties.get("country"),
            "country_code": properties.get("countrycode"),
            "latitude": latitude,
            "longitude": longitude,
            "place_type": " ".join(
                str(value)
                for value in (properties.get("osm_key"), properties.get("osm_value"))
                if value
            ),
            "display_name": ", ".join(
                str(value)
                for value in (
                    place_name,
                    properties.get("locality"),
                    properties.get("district"),
                    properties.get("state"),
                    properties.get("country"),
                )
                if value
            ),
            "source": "OpenStreetMap Photon",
        })
    return results


def _nominatim_search(query: str) -> list[dict]:
    """Rate-limited OSM Nominatim fallback for localities Photon misses."""
    global _nominatim_last_request
    with _nominatim_lock:
        wait_seconds = 1.1 - (time.monotonic() - _nominatim_last_request)
        if wait_seconds > 0:
            time.sleep(wait_seconds)
        _nominatim_last_request = time.monotonic()

        endpoint = "https://nominatim.openstreetmap.org/search?" + urlencode({
            "q": query,
            "format": "jsonv2",
            "addressdetails": "1",
            "namedetails": "1",
            "limit": "10",
        })
        request = Request(
            endpoint,
            headers={
                "Accept": "application/json",
                # Replace this with a monitored contact email before public deployment.
                "User-Agent": "AirSenseEnvironmentalDashboard/1.0 (geocoding contact: configure-email)",
            },
            method="GET",
        )
        with urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))

    results = []
    for place in payload if isinstance(payload, list) else []:
        address = place.get("address") or {}
        try:
            latitude = float(place.get("lat"))
            longitude = float(place.get("lon"))
        except (TypeError, ValueError):
            continue
        if not (
            math.isfinite(latitude)
            and math.isfinite(longitude)
            and -90 <= latitude <= 90
            and -180 <= longitude <= 180
        ):
            continue

        results.append({
            "name": (
                place.get("name")
                or (place.get("namedetails") or {}).get("name")
                or place.get("display_name", "").split(",")[0]
            ),
            "locality": (
                address.get("suburb")
                or address.get("neighbourhood")
                or address.get("neighborhood")
                or address.get("village")
                or address.get("town")
                or address.get("city_district")
            ),
            "admin1": address.get("state") or address.get("city") or address.get("county"),
            "district": address.get("state_district") or address.get("county"),
            "country": address.get("country"),
            "country_code": address.get("country_code"),
            "latitude": latitude,
            "longitude": longitude,
            "place_type": " ".join(
                str(value)
                for value in (place.get("type"), place.get("class"))
                if value
            ),
            "display_name": place.get("display_name"),
            "source": "OpenStreetMap Nominatim",
        })
    return results


def _deduplicate_location_results(results: list[dict]) -> list[dict]:
    unique = []
    seen = set()
    for item in results:
        key = (
            str(item.get("name") or "").strip().casefold(),
            round(float(item["latitude"]), 5),
            round(float(item["longitude"]), 5),
        )
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def _location_result_is_relevant(query: str, item: dict) -> bool:
    """Reject unrelated fuzzy hits such as Genoa for a query of Goa."""
    query_tokens = _location_tokens(query)
    if not query_tokens:
        return False

    context = " ".join(
        str(item.get(key) or "")
        for key in ("name", "locality", "district", "admin1", "country", "display_name")
    )
    context_tokens = _location_tokens(context)
    name_tokens = _location_tokens(str(item.get("name") or ""))

    if query_tokens.issubset(name_tokens) or query_tokens.issubset(context_tokens):
        return True

    # For multiword input, allow a strong partial match only when most terms
    # appear in the returned place context.
    overlap = len(query_tokens & context_tokens)
    return len(query_tokens) >= 2 and overlap >= max(2, math.ceil(len(query_tokens) * 0.75))


@app.get("/api/geocode")
def geocode_location(name: str = Query(min_length=2, max_length=120)):
    """Resolve cities, towns, villages, neighbourhoods and landmarks worldwide."""
    search_name = re.sub(r"\s+", " ", name).strip()
    if len(search_name) < 2:
        raise HTTPException(status_code=422, detail="Enter a location to search.")

    normalized = search_name.casefold()
    query_variants = [search_name]
    if "," not in search_name:
        # An India-qualified retry helps common Indian locality searches, but
        # results from another country are not discarded for global queries.
        query_variants.append(f"{search_name}, India")
    else:
        parts = [part.strip() for part in search_name.split(",") if part.strip()]
        if len(parts) >= 3:
            query_variants.append(", ".join(parts[:2]))

    photon_results: list[dict] = []
    provider_errors = []

    for variant in query_variants[:2]:
        params = {"q": variant, "limit": "12", "lang": "en"}
        try:
            payload = photon_search(
                "https://photon.komoot.io/api/?" + urlencode(params)
            )
            photon_results.extend(_photon_results(payload))
        except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            provider_errors.append(f"Photon: {type(exc).__name__}")

    photon_results = _deduplicate_location_results(photon_results)
    ranked_photon = _rank_location_results(search_name, photon_results)
    relevant_photon = [
        item for item in ranked_photon
        if _location_result_is_relevant(search_name, item)
    ]

    # If Photon returned only weak or unrelated matches, query Nominatim too.
    # This is particularly important for small towns and neighbourhoods.
    nominatim_results: list[dict] = []
    if not relevant_photon or (
        any(token in _INDIA_CONTEXT_TERMS for token in _location_tokens(search_name))
        and not any(str(item.get("country") or "").casefold() == "india" for item in relevant_photon)
    ):
        nominatim_variants = [search_name]
        if "," not in search_name:
            nominatim_variants.append(f"{search_name}, India")
        else:
            parts = [part.strip() for part in search_name.split(",") if part.strip()]
            if len(parts) >= 2:
                nominatim_variants.append(", ".join(parts[:2]))

        for variant in nominatim_variants[:2]:
            try:
                nominatim_results.extend(_nominatim_search(variant))
            except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
                provider_errors.append(f"Nominatim: {type(exc).__name__}")

            if nominatim_results:
                # One useful result set is enough; avoid unnecessary public requests.
                break

    nominatim_results = _deduplicate_location_results(nominatim_results)
    ranked_nominatim = _rank_location_results(search_name, nominatim_results)
    relevant_nominatim = [
        item for item in ranked_nominatim
        if _location_result_is_relevant(search_name, item)
    ]

    combined = _deduplicate_location_results(relevant_photon + relevant_nominatim)
    ranked = _rank_location_results(search_name, combined)

    # If the query names an Indian state/city or explicitly says India, avoid
    # returning similarly named places from unrelated countries.
    india_context = bool(_location_tokens(search_name) & _INDIA_CONTEXT_TERMS)
    if india_context:
        indian_results = [
            item for item in ranked
            if str(item.get("country") or "").casefold() == "india"
        ]
        if indian_results:
            ranked = indian_results

    if ranked:
        return {
            "query": search_name,
            "source": "OpenStreetMap Photon + Nominatim",
            "count": len(ranked[:8]),
            "results": ranked[:8],
            "provider_errors": provider_errors,
        }

    # Open-Meteo is a final fallback for city/town-level places. It is not
    # treated as authoritative for neighbourhoods and is relevance-filtered.
    endpoint = "https://geocoding-api.open-meteo.com/v1/search?" + urlencode({
        "name": search_name,
        "count": "10",
        "language": "en",
        "format": "json",
    })
    request = Request(endpoint, headers={"Accept": "application/json"}, method="GET")
    try:
        with urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        provider_errors.append(f"Open-Meteo: {type(exc).__name__}")
        raise HTTPException(
            status_code=502,
            detail="Location providers are temporarily unavailable. Please try again.",
        ) from exc

    fallback_results = []
    for place in payload.get("results") or []:
        try:
            latitude = float(place.get("latitude"))
            longitude = float(place.get("longitude"))
        except (TypeError, ValueError):
            continue
        if not (
            math.isfinite(latitude)
            and math.isfinite(longitude)
            and -90 <= latitude <= 90
            and -180 <= longitude <= 180
        ):
            continue

        fallback_results.append({
            "name": place.get("name"),
            "locality": place.get("name"),
            "admin1": place.get("admin1"),
            "district": place.get("admin2"),
            "country": place.get("country"),
            "country_code": place.get("country_code"),
            "latitude": latitude,
            "longitude": longitude,
            "place_type": place.get("feature_code"),
            "display_name": ", ".join(
                str(value)
                for value in (place.get("name"), place.get("admin1"), place.get("country"))
                if value
            ),
            "source": "Open-Meteo",
        })

    fallback_results = _deduplicate_location_results(fallback_results)
    ranked_fallback = [
        item for item in _rank_location_results(search_name, fallback_results)
        if _location_result_is_relevant(search_name, item)
    ]
    if india_context:
        indian_fallback = [
            item for item in ranked_fallback
            if str(item.get("country") or "").casefold() == "india"
        ]
        if indian_fallback:
            ranked_fallback = indian_fallback

    if not ranked_fallback:
        return {
            "query": search_name,
            "source": "multiple_geocoders",
            "count": 0,
            "results": [],
            "provider_errors": provider_errors,
            "message": (
                "No reliable location match was found. Add the district, "
                "state or country, or try a nearby well-known landmark."
            ),
        }

    return {
        "query": search_name,
        "source": "Open-Meteo",
        "count": len(ranked_fallback[:8]),
        "results": ranked_fallback[:8],
        "provider_errors": provider_errors,
    }


@app.get("/api/routes")
def get_driving_routes(
    from_latitude: float = Query(ge=-90, le=90),
    from_longitude: float = Query(ge=-180, le=180),
    to_latitude: float = Query(ge=-90, le=90),
    to_longitude: float = Query(ge=-180, le=180),
):
    """
    Return available alternative driving routes from OSRM.
    Requests up to two alternatives; never invents route geometry.
    """

    coordinates = (
        f"{from_longitude},{from_latitude};"
        f"{to_longitude},{to_latitude}"
    )

    params = {
        "alternatives": "2",
        "overview": "full",
        "geometries": "geojson",
        "steps": "false",
    }

    endpoint = (
        f"https://router.project-osrm.org/route/v1/driving/"
        f"{coordinates}?{urlencode(params)}"
    )

    request = Request(
        endpoint,
        headers={
            "Accept": "application/json",
            "User-Agent": "AirSenseEnvironmentalDashboard/1.0",
        },
        method="GET",
    )

    try:
        with urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))

    except HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail="The routing service rejected the request. Try different locations.",
        ) from exc

    except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=502,
            detail="Could not connect to the routing service.",
        ) from exc

    if payload.get("code") != "Ok":
        raise HTTPException(
            status_code=404,
            detail="No driving route was found between these locations.",
        )

    valid_routes = []
    seen_routes = set()

    for route in payload.get("routes", []):
        geometry = route.get("geometry") or {}
        coordinates_list = geometry.get("coordinates") or []

        if len(coordinates_list) < 2:
            continue

        if not all(
            isinstance(point, (list, tuple))
            and len(point) >= 2
            and all(
                isinstance(value, (int, float))
                and math.isfinite(value)
                for value in point[:2]
            )
            for point in coordinates_list
        ):
            continue

        signature = (
            round(float(route.get("distance", 0)), 1),
            round(float(route.get("duration", 0)), 1),
            len(coordinates_list),
        )

        if signature in seen_routes:
            continue

        seen_routes.add(signature)

        valid_routes.append({
            "id": len(valid_routes),
            "distance": float(route["distance"]),
            "duration": float(route["duration"]),
            "geometry": geometry,
            "legs": route.get("legs", []),
            "weight": route.get("weight"),
            "weight_name": route.get("weight_name"),
        })

    if not valid_routes:
        raise HTTPException(
            status_code=404,
            detail="The routing service returned no valid route geometry.",
        )

    return {
        "source": "OSRM",
        "requested_alternatives": 2,
        "available_routes": len(valid_routes),
        "has_alternative": len(valid_routes) >= 2,
        "routes": valid_routes,
        "waypoints": payload.get("waypoints", []),
        "message": (
            None
            if len(valid_routes) >= 2
            else "Only one valid route was returned by OSRM for this journey."
        ),
    }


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

    metadata_columns = {"result", "table", "_start", "_stop"}

    for row in rows:
        if not row or row[0].startswith("#"):
            continue

        if header is None:
            header = [column.strip() for column in row]
            continue

        if row == header:
            continue

        if len(row) < len(header):
            row.extend([""] * (len(header) - len(row)))

        reading = {
            key: value
            for key, value in zip(header, row)
            if key and key not in metadata_columns
        }

        readings.append(reading)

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
    """Estimate PM2.5 from fresh nearby OpenAQ monitoring stations."""
    import pandas as pd

    # Query OpenAQ directly. Do not depend on the area endpoint, which also
    # writes measurements to InfluxDB as a side effect.
    locations_response = openaq_get(
        "locations",
        {
            "coordinates": f"{request.latitude:.4f},{request.longitude:.4f}",
            "radius": "25000",
            "limit": "100",
            "page": "1",
        },
    )

    candidates = []
    for station in locations_response.get("results", []):
        coordinates = station.get("coordinates") or {}
        try:
            station_lat = float(coordinates.get("latitude"))
            station_lon = float(coordinates.get("longitude"))
        except (TypeError, ValueError):
            continue
        distance = haversine_km(
            request.latitude, request.longitude, station_lat, station_lon
        )
        candidates.append((distance, station))

    candidates.sort(key=lambda item: item[0])
    now = datetime.now(timezone.utc)
    freshness_limit = 6 * 60 * 60
    station_rows = []

    # Check a reasonable number of the nearest stations so stale/no-PM2.5
    # locations do not prevent using other nearby valid monitors.
    for distance, station in candidates[:15]:
        station_id = station.get("id")
        if station_id is None:
            continue

        sensors = station.get("sensors") or []
        if not sensors:
            sensor_response = openaq_get(
                f"locations/{station_id}/sensors",
                {"limit": "100", "page": "1"},
            )
            sensors = sensor_response.get("results", [])
        sensor_by_id = {sensor.get("id"): sensor for sensor in sensors}

        latest_response = openaq_get(
            f"locations/{station_id}/latest",
            {"limit": "100", "page": "1"},
        )

        station_name = (
            station.get("name")
            or station.get("locality")
            or f"OpenAQ station {station_id}"
        )
        best_reading = None

        for item in latest_response.get("results", []):
            sensor = sensor_by_id.get(item.get("sensorsId"), {})
            parameter = sensor.get("parameter") or {}
            parameter_name = str(parameter.get("name") or "").lower().strip()
            if parameter_name not in {"pm25", "pm2.5", "pm2_5"}:
                continue

            try:
                value = float(item.get("value"))
            except (TypeError, ValueError):
                continue
            if not math.isfinite(value) or value < 0:
                continue

            utc_text = (item.get("datetime") or {}).get("utc")
            if not utc_text:
                continue
            try:
                observed_at = datetime.fromisoformat(
                    utc_text.replace("Z", "+00:00")
                )
                if observed_at.tzinfo is None:
                    observed_at = observed_at.replace(tzinfo=timezone.utc)
                observed_at = observed_at.astimezone(timezone.utc)
            except ValueError:
                continue

            age_seconds = (now - observed_at).total_seconds()
            if age_seconds < 0 or age_seconds > freshness_limit:
                continue

            unit = (
                str(parameter.get("units") or "")
                .lower()
                .strip()
                .replace("µ", "u")
                .replace("μ", "u")
                .replace("³", "3")
                .replace(" ", "")
            )
            if unit in {"ug/m3", "ugm-3"}:
                value_ug_m3 = value
            elif unit in {"mg/m3", "mgm-3"}:
                value_ug_m3 = value * 1000.0
            else:
                # Do not silently treat unsupported units as µg/m³.
                continue

            if best_reading is None or observed_at > best_reading["timestamp"]:
                best_reading = {
                    "station": station_name,
                    "latitude": float(
                        (station.get("coordinates") or {}).get("latitude")
                    ),
                    "longitude": float(
                        (station.get("coordinates") or {}).get("longitude")
                    ),
                    "pm25": value_ug_m3,
                    "timestamp": observed_at,
                    "distance_km": distance,
                }

        if best_reading is not None:
            station_rows.append(best_reading)

    if not station_rows:
        raise HTTPException(
            status_code=503,
            detail=(
                "No fresh PM2.5 readings with supported concentration units "
                "were found at nearby OpenAQ stations within the last six hours."
            ),
        )

    df = pd.DataFrame(station_rows)
    df = (
        df.sort_values("timestamp")
        .groupby("station", as_index=False)
        .tail(1)
        .reset_index(drop=True)
    )

    station_count = int(df["station"].nunique())
    if station_count < 3:
        raise HTTPException(
            status_code=503,
            detail=(
                "IDW requires at least 3 distinct fresh nearby stations with "
                f"PM2.5 readings in µg/m³. Found: {station_count}."
            ),
        )

    estimated_pm25 = idw_interpolation(
        df,
        request.latitude,
        request.longitude,
        power=2,
    )
    if not math.isfinite(estimated_pm25):
        raise HTTPException(
            status_code=500,
            detail="IDW calculation returned an invalid result.",
        )

    latest_timestamp = df["timestamp"].max()
    data_age_hours = (now - latest_timestamp).total_seconds() / 3600
    stations_used = [
        {
            "station": str(row["station"]),
            "latitude": float(row["latitude"]),
            "longitude": float(row["longitude"]),
            "distance_km": round(float(row["distance_km"]), 2),
            "pm25": round(float(row["pm25"]), 2),
            "units": "µg/m³",
            "observed_at": row["timestamp"].isoformat(),
            "age_hours": round(
                (now - row["timestamp"]).total_seconds() / 3600, 2
            ),
        }
        for _, row in df.sort_values("station").iterrows()
    ]

    return {
        "source": "OpenAQ nearby monitoring stations",
        "latitude": request.latitude,
        "longitude": request.longitude,
        "estimated_pm25": round(float(estimated_pm25), 2),
        "units": "µg/m³",
        "station_count": station_count,
        "readings_used": int(len(df)),
        "data_timestamp": latest_timestamp.isoformat(),
        "data_age_hours": round(data_age_hours, 2),
        "freshness_window_hours": 6,
        "stations_used": stations_used,
        "is_live": True,
        "note": (
            "IDW estimate from the latest fresh nearby OpenAQ PM2.5 station "
            "readings with supported units. It is a spatial estimate, not a "
            "direct measurement or official AQI."
        ),
    }


class KrigingRequest(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


@app.post("/api/spatial/kriging")
def predict_spatial_pm25_kriging(request: KrigingRequest):
    """Estimate PM2.5 with ordinary kriging from fresh nearby OpenAQ stations."""
    import pandas as pd
    from kriging_interpolation import ordinary_kriging

    # Reuse the existing provider validation, unit normalization and six-hour
    # freshness rules so IDW and kriging operate on the same verified inputs.
    nearby = predict_spatial_pm25(
        IDWRequest(latitude=request.latitude, longitude=request.longitude)
    )
    stations = nearby.get("stations_used", [])
    if len(stations) < 4:
        raise HTTPException(
            status_code=503,
            detail=(
                "Ordinary kriging requires at least 4 distinct fresh nearby "
                f"PM2.5 stations. Found: {len(stations)}."
            ),
        )

    frame = pd.DataFrame(stations)
    try:
        estimate, variance = ordinary_kriging(
            frame, request.latitude, request.longitude
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if not math.isfinite(estimate) or not math.isfinite(variance):
        raise HTTPException(
            status_code=500,
            detail="Kriging calculation returned an invalid result.",
        )
    if estimate < 0:
        raise HTTPException(
            status_code=422,
            detail=(
                "Kriging returned a physically impossible negative PM2.5 "
                "estimate. The current local variogram is not validated; use "
                "the IDW estimate until Kriging passes held-out validation."
            ),
        )

    return {
        "source": "OpenAQ nearby monitoring stations",
        "method": "ordinary_kriging",
        "latitude": request.latitude,
        "longitude": request.longitude,
        "estimated_pm25": round(float(estimate), 2),
        "kriging_variance": round(float(variance), 4),
        "units": "µg/m³",
        "station_count": len(stations),
        "readings_used": len(stations),
        "data_timestamp": nearby["data_timestamp"],
        "data_age_hours": nearby["data_age_hours"],
        "freshness_window_hours": nearby["freshness_window_hours"],
        "stations_used": stations,
        "is_live": True,
        "note": (
            "Ordinary-kriging spatial estimate from fresh nearby OpenAQ PM2.5 "
            "readings. Variance is a model-based uncertainty measure, not a "
            "validated prediction interval or official AQI."
        ),
    }


@app.post("/api/spatial/kriging/validate")
def validate_spatial_kriging(request: KrigingRequest):
    """Run live leave-one-station-out validation and compare with IDW."""
    import pandas as pd
    from kriging_interpolation import leave_one_out_validation

    nearby = predict_spatial_pm25(
        IDWRequest(latitude=request.latitude, longitude=request.longitude)
    )
    stations = nearby.get("stations_used", [])
    if len(stations) < 5:
        raise HTTPException(
            status_code=503,
            detail=(
                "Live leave-one-out validation requires at least 5 distinct "
                f"fresh nearby stations. Found: {len(stations)}."
            ),
        )
    try:
        report = leave_one_out_validation(
            pd.DataFrame(stations), minimum_stations=5
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    report["source"] = "OpenAQ fresh nearby station readings"
    report["units"] = "µg/m³"
    report["data_timestamp"] = nearby["data_timestamp"]
    report["freshness_window_hours"] = nearby["freshness_window_hours"]
    report["stations_used"] = stations
    report["kriging_usable"] = (
        report["negative_prediction_count"] == 0
        and report["kriging"]["mae"] < report["idw_baseline"]["mae"]
    )
    report["interpretation"] = (
        "Local leave-one-station-out validation. Kriging is marked usable "
        "only when it produces no negative PM2.5 predictions and its MAE is "
        "lower than the IDW baseline. This small-area sample is not a "
        "universal accuracy guarantee."
    )
    return report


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

    # Read from one explicitly configured station; never silently fall back to Delhi.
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

    # Reject old data even if it contains 24 consecutive historical rows.
    latest_age_hours = (
        datetime.now(timezone.utc) - sorted_readings[-1][0]
    ).total_seconds() / 3600
    if latest_age_hours < 0 or latest_age_hours > 3:
        raise HTTPException(
            status_code=503,
            detail=(
                "Latest complete station reading is older than the 3-hour "
                "freshness limit. Live GRU forecast is unavailable."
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
    result["is_live"] = True
    result["station"] = preview["station"]

    result["input_period"] = {
        "readings_used": 24,
        "start_timestamp": latest_24[0][0].isoformat(),
        "end_timestamp": latest_24[-1][0].isoformat(),
    }

    result["latest_data_age_hours"] = round(latest_age_hours, 2)
    result["unit_warning"] = (
        "InfluxDB station metadata identifies NO2 in ppb. Verify that the "
        "GRU training CSV uses the same unit before interpreting this "
        "forecast. Compare model metrics with the persistence baseline."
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
    readings.sort(
    key=lambda reading: reading.get("_time", ""),
    reverse=True
)
    return {
        "source": "influxdb",
        "bucket": bucket,
        "count": len(readings),
        "readings": readings,
    }

# The committed GRU training CSV was prepared from this station's hourly
# series. Do not apply this model to Pune or another station without retraining.
GRU_TRAINING_STATION = "R K Puram, Delhi - DPCC"


@app.get("/api/forecast/gru-24h/input-preview")
def preview_gru_24h_input(
    location: str | None = Query(default=None, max_length=120)
):
    """Preview only the station used to build the committed GRU training data."""
    requested_location = (location or "").strip()
    # Keep inference tied to the station represented in the committed training
    # dataset. An environment override must not silently change model provenance.
    training_location = GRU_TRAINING_STATION

    if requested_location and requested_location != training_location:
        raise HTTPException(
            status_code=409,
            detail=(
                "This GRU model was trained for "
                f"'{training_location}'. A different station requires a "
                "station-specific retraining and evaluation."
            ),
        )

    _url, _org, bucket, _token = influx_settings()

    flux = (
        f"from(bucket: {json.dumps(bucket)})"
        ' |> range(start: -30d)'
        ' |> filter(fn: (r) => r._measurement == "air_quality")'
        f' |> filter(fn: (r) => r.location == {json.dumps(training_location)})'
        ' |> filter(fn: (r) => '
        'r._field == "pm25" or r._field == "pm10" or r._field == "no2")'
        ' |> aggregateWindow(every: 1h, fn: mean, createEmpty: false)'
        ' |> group(columns: ["location"])'
        ' |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")'
        ' |> keep(columns: ["_time", "location", "pm25", "pm10", "no2"])'
        ' |> sort(columns: ["_time"], desc: true)'
        ' |> limit(n: 100)'
        ' |> sort(columns: ["_time"])'
    )
    rows = parse_influx_csv(run_flux_query(flux))

    valid = []
    for row in rows:
        try:
            timestamp = datetime.fromisoformat(
                str(row["_time"]).replace("Z", "+00:00")
            )
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=timezone.utc)
            values = [float(row[field]) for field in ("pm25", "pm10", "no2")]
            if not all(math.isfinite(value) and value >= 0 for value in values):
                continue
            valid.append((timestamp.astimezone(timezone.utc), {
                "timestamp": row["_time"],
                "pm25": row["pm25"],
                "pm10": row["pm10"],
                "no2": row["no2"],
            }))
        except (KeyError, TypeError, ValueError):
            continue

    valid.sort(key=lambda pair: pair[0])
    now = datetime.now(timezone.utc)
    latest_age = (
        (now - valid[-1][0]).total_seconds() / 3600 if valid else None
    )

    latest_consecutive = 0
    if valid:
        latest_consecutive = 1
        for index in range(len(valid) - 1, 0, -1):
            difference = (
                valid[index][0] - valid[index - 1][0]
            ).total_seconds()
            if difference != 3600:
                break
            latest_consecutive += 1

    is_ready = (
        latest_consecutive >= 24
        and latest_age is not None
        and 0 <= latest_age <= 3
    )

    return {
        "source": "influxdb",
        "station": training_location,
        "bucket": bucket,
        "count": len(valid),
        "complete_readings": len(valid),
        "latest_consecutive_hours": latest_consecutive,
        "has_24_consecutive_fresh_hours": bool(is_ready),
        "latest_data_age_hours": round(latest_age, 2) if latest_age is not None else None,
        "readings": [row for _timestamp, row in valid[-100:]],
        "selection_note": (
            "Training station has 24 consecutive hourly readings and the latest is no older than 3 hours."
            if is_ready else
            f"GRU training station '{training_location}' does not yet have 24 consecutive fresh hourly readings. "
            "The model will not use another station as a substitute."
        ),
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
            field = str(parameter.get("name") or "").lower().strip()
            value = item.get("value")
            if not field or not re.fullmatch(r"[a-z0-9_.-]+", field) or value is None:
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
    """Estimate route exposure using the nearest fresh PM2.5 station per sample."""
    station_cache: dict[int, dict] = {}
    samples = []
    now_utc = datetime.now(timezone.utc)
    freshness_limit_hours = 6
    max_candidates_per_sample = 5

    def load_station(station: dict) -> dict:
        station_id = int(station["id"])
        if station_id in station_cache:
            return station_cache[station_id]

        sensors = station.get("sensors") or []
        if not sensors:
            sensor_response = openaq_get(
                f"locations/{station_id}/sensors",
                {"limit": "100", "page": "1"},
            )
            sensors = sensor_response.get("results", [])

        sensor_by_id = {sensor.get("id"): sensor for sensor in sensors}
        latest_response = openaq_get(
            f"locations/{station_id}/latest",
            {"limit": "100", "page": "1"},
        )

        station_label = (
            station.get("name")
            or station.get("locality")
            or f"OpenAQ station {station_id}"
        )
        coordinates = station.get("coordinates") or {}
        pm25 = None
        pm25_units = None
        pm25_observed_at = None
        readings = []

        for item in latest_response.get("results", []):
            sensor = sensor_by_id.get(item.get("sensorsId"), {})
            parameter = sensor.get("parameter") or {}
            field = str(parameter.get("name") or "").lower().strip()
            if not field or not re.fullmatch(r"[a-z0-9_.-]+", field):
                continue

            try:
                numeric_value = float(item.get("value"))
            except (TypeError, ValueError):
                continue
            if not math.isfinite(numeric_value) or numeric_value < 0:
                continue

            utc_time = (item.get("datetime") or {}).get("utc")
            observed_at = None
            if utc_time:
                try:
                    observed_at = datetime.fromisoformat(
                        utc_time.replace("Z", "+00:00")
                    )
                    if observed_at.tzinfo is None:
                        observed_at = observed_at.replace(tzinfo=timezone.utc)
                    observed_at = observed_at.astimezone(timezone.utc)
                except ValueError:
                    observed_at = None

            readings.append({
                "parameter": field,
                "value": numeric_value,
                "units": parameter.get("units"),
                "datetime": utc_time,
            })

            if field in {"pm25", "pm2.5", "pm2_5"} and observed_at is not None:
                # Convert to the response's declared µg/m³ unit before comparing
                # or summarizing route samples. Unsupported units are not usable.
                unit = str(parameter.get("units") or "").lower().strip()
                unit = (
                    unit.replace("µ", "u")
                    .replace("μ", "u")
                    .replace("³", "3")
                    .replace(" ", "")
                )
                if unit in {"ug/m3", "ugm-3"}:
                    value_ug_m3 = numeric_value
                    normalized_unit = "µg/m³"
                elif unit in {"mg/m3", "mgm-3"}:
                    value_ug_m3 = numeric_value * 1000.0
                    normalized_unit = "µg/m³"
                else:
                    continue

                # Keep the newest supported PM2.5 observation if the API
                # response contains duplicates. Route lookup must not depend
                # on InfluxDB being available; persistence is a separate action.
                if pm25_observed_at is None or observed_at > pm25_observed_at:
                    pm25 = value_ug_m3
                    pm25_units = normalized_unit
                    pm25_observed_at = observed_at

        age_hours = None
        fresh = False
        if pm25_observed_at is not None:
            age_hours = (now_utc - pm25_observed_at).total_seconds() / 3600
            fresh = 0 <= age_hours <= freshness_limit_hours

        station_cache[station_id] = {
            "station": station_label,
            "latitude": coordinates.get("latitude"),
            "longitude": coordinates.get("longitude"),
            "pm25": pm25 if fresh else None,
            "units": pm25_units,
            "observed_at": (
                pm25_observed_at.isoformat()
                if pm25_observed_at is not None else None
            ),
            "age_hours": round(age_hours, 2) if age_hours is not None else None,
            "fresh": fresh,
            "readings": readings,
        }
        return station_cache[station_id]

    for sample in request.samples:
        locations_response = openaq_get(
            "locations",
            {
                "coordinates": f"{sample.latitude:.4f},{sample.longitude:.4f}",
                "radius": "5000",
                "limit": "30",
                "page": "1",
            },
        )

        candidates = []
        for station in locations_response.get("results", []):
            coordinates = station.get("coordinates") or {}
            try:
                station_lat = float(coordinates.get("latitude"))
                station_lon = float(coordinates.get("longitude"))
            except (TypeError, ValueError):
                continue
            distance = haversine_km(
                sample.latitude, sample.longitude, station_lat, station_lon
            )
            candidates.append((distance, station))

        candidates.sort(key=lambda item: item[0])
        candidates = candidates[:max_candidates_per_sample]

        selected = None
        nearest_stale = None
        candidates_checked = 0

        for distance, station in candidates:
            station_data = load_station(station)
            candidates_checked += 1
            match = {
                **station_data,
                "distance_km": round(distance, 2),
                "candidates_checked": candidates_checked,
            }
            if station_data["fresh"]:
                selected = match
                break
            if nearest_stale is None:
                nearest_stale = match

        selected = selected or nearest_stale
        if selected is None:
            samples.append({
                "route_index": sample.route_index,
                "station": None,
                "latitude": None,
                "longitude": None,
                "distance_km": None,
                "pm25": None,
                "units": "µg/m³",
                "observed_at": None,
                "age_hours": None,
                "fresh": False,
                "candidates_checked": 0,
                "status": "no_station_within_5km",
            })
            continue

        samples.append({
            "route_index": sample.route_index,
            "station": selected["station"],
            "latitude": selected["latitude"],
            "longitude": selected["longitude"],
            "distance_km": selected["distance_km"],
            "pm25": selected["pm25"],
            "units": selected["units"] or "µg/m³",
            "observed_at": selected["observed_at"],
            "age_hours": selected["age_hours"],
            "fresh": selected["fresh"],
            "candidates_checked": selected["candidates_checked"],
            "status": "fresh_reading" if selected["fresh"] else (
                "no_fresh_reading_within_5km"
            ),
        })

    summaries = []
    route_indices = sorted({sample.route_index for sample in request.samples})
    for route_index in route_indices:
        route_samples = [
            item for item in samples if item["route_index"] == route_index
        ]
        values = [
            item["pm25"] for item in route_samples
            if item["pm25"] is not None and item["fresh"]
        ]
        measured_count = len(values)
        sample_count = len(route_samples)
        coverage_pct = (
            round(measured_count / sample_count * 100, 1)
            if sample_count else 0
        )
        summaries.append({
            "route_index": route_index,
            "sample_count": sample_count,
            "measured_count": measured_count,
            "unmeasured_count": sample_count - measured_count,
            "coverage_pct": coverage_pct,
            "mean_pm25": round(sum(values) / measured_count, 2)
            if measured_count else None,
            "max_pm25": round(max(values), 2) if measured_count else None,
            "units": "µg/m³",
            "freshness_limit_hours": freshness_limit_hours,
            "interpretation": (
                "Mean of fresh nearby-station PM2.5 readings at route sample "
                "points. This is a comparative exposure proxy, not a continuous "
                "measurement along the road."
            ),
        })

    return {
        "source": "OpenAQ nearby monitoring stations",
        "freshness_limit_hours": freshness_limit_hours,
        "candidate_stations_checked_per_sample": max_candidates_per_sample,
        "samples": samples,
        "routes": summaries,
    }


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
    datetime_from: str | None = Query(default=None),
    datetime_to: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=100, ge=1, le=1000),
):
    """Fetch historical sensor hours and store normalized canonical units."""
    now = datetime.now(timezone.utc)
    if datetime_from is None:
        datetime_from = (now - timedelta(hours=48)).isoformat().replace("+00:00", "Z")
    if datetime_to is None:
        datetime_to = now.isoformat().replace("+00:00", "Z")

    def parse_range(value: str) -> datetime:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="Date range must use ISO-8601 timestamps.") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    range_start = parse_range(datetime_from)
    range_end = parse_range(datetime_to)
    if range_start > range_end:
        raise HTTPException(status_code=422, detail="datetime_from must be earlier than or equal to datetime_to.")

    response = openaq_get(
        f"sensors/{sensor_id}/hours",
        {
            "datetime_from": range_start.isoformat().replace("+00:00", "Z"),
            "datetime_to": range_end.isoformat().replace("+00:00", "Z"),
            "page": str(page),
            "limit": str(limit),
        },
    )

    results = response.get("results", [])
    saved_count = 0
    skipped_invalid = 0

    for item in results:
        parameter = item.get("parameter") or {}
        parameter_name = str(parameter.get("name") or "").strip().lower()
        aliases = {
            "pm2.5": "pm25", "pm2_5": "pm25",
            "nitrogen dioxide": "no2",
        }
        field = aliases.get(parameter_name, parameter_name)
        unit = parameter.get("units") or parameter.get("unit")
        value = item.get("value")

        try:
            numeric_value = float(value)
        except (TypeError, ValueError):
            skipped_invalid += 1
            continue
        if not math.isfinite(numeric_value) or numeric_value < 0:
            skipped_invalid += 1
            continue

        normalized_unit = (
            str(unit or "").strip().lower()
            .replace("µ", "u").replace("μ", "u").replace("³", "3")
            .replace(" ", "")
        )
        if field in {"pm25", "pm10"}:
            if normalized_unit in {"ug/m3", "ugm-3"}:
                pass
            elif normalized_unit in {"mg/m3", "mgm-3"}:
                numeric_value *= 1000.0
            else:
                skipped_invalid += 1
                continue
        elif field == "no2":
            # Keep NO2 in ppb, matching the committed GRU training series.
            if normalized_unit == "ppb":
                pass
            elif normalized_unit == "ppm":
                numeric_value *= 1000.0
            elif normalized_unit in {"ug/m3", "ugm-3"}:
                numeric_value *= 24.45 / 46.0055
            elif normalized_unit in {"mg/m3", "mgm-3"}:
                numeric_value *= 1000.0 * 24.45 / 46.0055
            else:
                skipped_invalid += 1
                continue
        else:
            # Only canonical pollutants used by the model/AQI pipeline are stored here.
            skipped_invalid += 1
            continue

        if not math.isfinite(numeric_value):
            skipped_invalid += 1
            continue

        period = item.get("period") or {}
        datetime_info = period.get("datetimeTo") or period.get("datetimeFrom") or {}
        utc_time = datetime_info.get("utc")
        if not utc_time:
            skipped_invalid += 1
            continue
        try:
            observed_at = datetime.fromisoformat(utc_time.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError):
            skipped_invalid += 1
            continue
        if observed_at.tzinfo is None:
            observed_at = observed_at.replace(tzinfo=timezone.utc)
        observed_at = observed_at.astimezone(timezone.utc)
        if observed_at < range_start or observed_at > range_end:
            skipped_invalid += 1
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
        "skipped_invalid_or_unsupported": skipped_invalid,
        "storage_units": {"pm25": "µg/m³", "pm10": "µg/m³", "no2": "ppb"},
        "meta": response.get("meta"),
        "results": results,
    }

@app.get("/api/openaq/working-sensors")
def get_working_sensors():
    """Return the collected list of working OpenAQ sensors."""
    sensor_file = Path(__file__).resolve().parent / "working_sensors.json"

    if not sensor_file.exists():
        raise HTTPException(
            status_code=404,
            detail="working_sensors.json not found"
        )

    try:
        with open(sensor_file, "r", encoding="utf-8") as file:
            sensors = json.load(file)
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=500,
            detail="Could not read working_sensors.json."
        ) from exc

    return {
        "count": len(sensors) if isinstance(sensors, list) else 0,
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
    """Calculate AQI only from verified pollutant sensors at one station."""
    _url, _org, bucket, _token = influx_settings()
    sensor_file = Path(__file__).resolve().parent / "working_sensors.json"
    try:
        with open(sensor_file, "r", encoding="utf-8") as handle:
            inventory = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=503, detail="OpenAQ sensor inventory is unavailable; AQI provenance cannot be verified.") from exc

    by_id = {
        int(item["sensor_id"]): item
        for item in inventory
        if isinstance(item, dict) and str(item.get("sensor_id", "")).isdigit()
    }
    requested = [("pm25", pm25_sensor_id), ("pm10", pm10_sensor_id), ("no2", no2_sensor_id)]
    resolved = []
    aliases = {"pm2.5": "pm25", "pm2_5": "pm25", "nitrogen dioxide": "no2"}
    for expected, sensor_id in requested:
        metadata = by_id.get(sensor_id)
        if metadata is None:
            raise HTTPException(status_code=422, detail=f"Sensor {sensor_id} is not in the verified OpenAQ sensor inventory.")
        raw_parameter = str(metadata.get("parameter") or "").strip().lower()
        actual = aliases.get(raw_parameter, raw_parameter)
        if actual != expected:
            raise HTTPException(status_code=422, detail=f"Sensor {sensor_id} measures {actual}, not {expected}.")
        station = str(metadata.get("station") or "").strip()
        if not station:
            raise HTTPException(status_code=422, detail=f"Sensor {sensor_id} has no station name in the inventory.")
        resolved.append((expected, sensor_id, station, metadata.get("units")))

    if len({item[2] for item in resolved}) != 1:
        raise HTTPException(status_code=422, detail="All AQI pollutant sensors must belong to the same monitoring station.")
    station_name = resolved[0][2]

    pollutant_results, sub_indices = {}, {}
    minimum_samples = 16
    for pollutant, sensor_id, _station, source_unit in resolved:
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
        values, timestamps = [], []
        for row in rows:
            raw = row.get("_value")
            if raw in (None, ""):
                continue
            try:
                value = float(raw)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(value) or value < 0:
                continue
            values.append(value)
            if row.get("_time"):
                timestamps.append(row["_time"])
        count = len(values)
        average = sum(values) / count if count else None
        converted = convert_to_cpcb_units(pollutant, average, source_unit) if average is not None else None
        sub_index = calculate_sub_index(pollutant, converted) if converted is not None and count >= minimum_samples else None
        pollutant_results[pollutant] = {
            "sensor_id": sensor_id,
            "station": station_name,
            "source_unit": source_unit,
            "average_24h": round(average, 3) if average is not None else None,
            "cpcb_unit_concentration": round(converted, 3) if converted is not None else None,
            "sample_count": count,
            "required_samples": minimum_samples,
            "sub_index": sub_index,
            "latest_observation": max(timestamps) if timestamps else None,
        }
        sub_indices[pollutant] = sub_index

    overall = calculate_overall_aqi(sub_indices)
    return {
        "source": "InfluxDB historical OpenAQ data",
        "station": station_name,
        "averaging_period": "24 hours",
        "minimum_valid_hourly_samples_per_pollutant": minimum_samples,
        "aqi": overall,
        "pollutants": pollutant_results,
        "message": None if overall is not None else "Insufficient valid hourly data for all three pollutants in the last 24 hours. AQI was not calculated.",
    }
