
import json
import time
from pathlib import Path

import requests


# ==================================================
# CONFIGURATION
# ==================================================

BASE_URL = "https://api.openaq.org/v3"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "Data"

ENV_FILE = BASE_DIR / ".env"
OUTPUT_FILE = DATA_DIR / "global_sensors.json"

PILOT_COUNTRIES = ["IN", "GH"]

MAX_LOCATIONS_PER_COUNTRY = 50

PAGE_LIMIT = 100
REQUEST_DELAY = 0.25
MAX_RETRIES = 5

DATA_DIR.mkdir(parents=True, exist_ok=True)


# ==================================================
# LOAD API KEY
# ==================================================

def load_api_key():
    if not ENV_FILE.exists():
        raise FileNotFoundError(f".env not found: {ENV_FILE}")

    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()

        if line.startswith("OPENAQ_API_KEY="):
            key = line.split("=", 1)[1].strip()
            return key.strip('"').strip("'")

    raise ValueError("OPENAQ_API_KEY not found in .env")


API_KEY = load_api_key()

session = requests.Session()

session.headers.update({
    "X-API-Key": API_KEY,
    "Accept": "application/json"
})


# ==================================================
# LOAD EXISTING CHECKPOINT
# ==================================================

def load_existing_data():
    if not OUTPUT_FILE.exists():
        return {
            "source": "OpenAQ API v3",
            "discovery_type": "pilot",
            "countries": PILOT_COUNTRIES,
            "max_locations_per_country": MAX_LOCATIONS_PER_COUNTRY,
            "sensor_count": 0,
            "processed_locations": [],
            "failed_locations": [],
            "sensors": []
        }

    try:
        data = json.loads(
            OUTPUT_FILE.read_text(encoding="utf-8")
        )

        data.setdefault("processed_locations", [])
        data.setdefault("failed_locations", [])
        data.setdefault("sensors", [])

        print("\nExisting checkpoint found.")
        print(f"Saved sensors: {len(data['sensors'])}")
        print(f"Processed locations: {len(data['processed_locations'])}")
        print(f"Previously failed: {len(data['failed_locations'])}")

        return data

    except (json.JSONDecodeError, OSError) as error:
        raise RuntimeError(
            f"Could not read existing checkpoint: {error}"
        )


# ==================================================
# SAVE CHECKPOINT SAFELY
# ==================================================

def save_results(data):
    data["sensor_count"] = len(data["sensors"])

    temporary_file = OUTPUT_FILE.with_suffix(".tmp")

    temporary_file.write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )

    temporary_file.replace(OUTPUT_FILE)


# ==================================================
# API REQUEST WITH RETRIES
# ==================================================

def api_get(endpoint, params=None):
    url = f"{BASE_URL}/{endpoint.lstrip('/')}"

    for attempt in range(MAX_RETRIES):
        try:
            response = session.get(
                url,
                params=params,
                timeout=30
            )

            if (
                response.status_code == 429
                or response.status_code >= 500
            ):
                retry_after = response.headers.get("Retry-After")

                if retry_after and retry_after.isdigit():
                    wait_time = int(retry_after)
                else:
                    wait_time = min(2 ** attempt, 30)

                print(
                    f"Temporary HTTP {response.status_code}. "
                    f"Retry {attempt + 1}/{MAX_RETRIES} "
                    f"in {wait_time}s."
                )

                if attempt == MAX_RETRIES - 1:
                    response.raise_for_status()

                time.sleep(wait_time)
                continue

            response.raise_for_status()

            payload = response.json()

            time.sleep(REQUEST_DELAY)

            return payload

        except requests.RequestException as error:

            if attempt == MAX_RETRIES - 1:
                raise

            wait_time = min(2 ** attempt, 30)

            print(
                f"Request error: {error}. "
                f"Retrying in {wait_time}s."
            )

            time.sleep(wait_time)

    raise RuntimeError(f"API request failed: {endpoint}")


# ==================================================
# PAGINATION
# ==================================================

def get_all_results(endpoint, params=None):
    params = dict(params or {})
    params["limit"] = PAGE_LIMIT

    page = 1
    results_all = []

    while True:
        params["page"] = page

        payload = api_get(endpoint, params)

        results = payload.get("results", [])

        if not isinstance(results, list) or not results:
            break

        results_all.extend(results)

        print(
            f"  Page {page}: {len(results)} records "
            f"(total: {len(results_all)})"
        )

        if len(results) < PAGE_LIMIT:
            break

        page += 1

    return results_all


# ==================================================
# COUNTRY DISCOVERY
# ==================================================

def discover_countries():
    print("\nDiscovering countries...")

    countries = get_all_results("countries")

    selected = [
        country for country in countries
        if country.get("code") in PILOT_COUNTRIES
    ]

    print(f"Countries available: {len(countries)}")
    print(f"Pilot countries found: {len(selected)}")

    return selected


# ==================================================
# LOCATION IDENTIFIERS
# ==================================================

def location_key(country_code, location_id):
    return f"{country_code}:{location_id}"


# ==================================================
# SENSOR DISCOVERY
# ==================================================

def discover_country_sensors(country, data):
    country_code = country.get("code")
    country_name = country.get("name")

    print(
        f"\nDiscovering {country_name} ({country_code})"
    )

    locations = get_all_results(
        "locations",
        {"iso": country_code}
    )

    if MAX_LOCATIONS_PER_COUNTRY:
        locations = locations[:MAX_LOCATIONS_PER_COUNTRY]

    print(f"Locations selected: {len(locations)}")

    processed_keys = {
        item["key"]
        for item in data["processed_locations"]
    }

    # Retry failed locations on the next run.
    failed_keys = {
        item["key"]
        for item in data["failed_locations"]
    }

    # Use a dictionary to prevent duplicate sensor IDs.
    sensor_map = {
        str(sensor["sensor_id"]): sensor
        for sensor in data["sensors"]
        if sensor.get("sensor_id") is not None
    }

    for index, location in enumerate(locations, start=1):

        location_id = location.get("id")

        if location_id is None:
            continue

        key = location_key(country_code, location_id)

        if key in processed_keys:
            print(
                f"\n[{index}/{len(locations)}] "
                f"Already processed: {location.get('name')}"
            )
            continue

        location_name = location.get("name", "Unknown")
        coordinates = location.get("coordinates") or {}

        print(
            f"\n[{index}/{len(locations)}] "
            f"{location_name} (ID: {location_id})"
        )

        try:
            sensors = get_all_results(
                f"locations/{location_id}/sensors"
            )

            for sensor in sensors:

                parameter = sensor.get("parameter") or {}

                record = {
                    "country_code": country_code,
                    "country_name": country_name,

                    "location_id": location_id,
                    "location_name": location_name,

                    "latitude": coordinates.get("latitude"),
                    "longitude": coordinates.get("longitude"),

                    "location_first_utc": (
                        (location.get("datetimeFirst") or {}).get("utc")
                    ),

                    "location_last_utc": (
                        (location.get("datetimeLast") or {}).get("utc")
                    ),

                    "sensor_id": sensor.get("id"),
                    "parameter": parameter.get("name"),
                    "units": parameter.get("units"),

                    "sensor_first_utc": (
                        (sensor.get("datetimeFirst") or {}).get("utc")
                    ),

                    "sensor_last_utc": (
                        (sensor.get("datetimeLast") or {}).get("utc")
                    )
                }

                sensor_id = record["sensor_id"]

                if sensor_id is not None:
                    sensor_map[str(sensor_id)] = record

            # Mark location complete, even if it has zero sensors.
            processed_entry = {
                "key": key,
                "country_code": country_code,
                "location_id": location_id,
                "location_name": location_name
            }

            data["processed_locations"].append(processed_entry)
            processed_keys.add(key)

            # Remove any previous failure record.
            data["failed_locations"] = [
                item for item in data["failed_locations"]
                if item["key"] != key
            ]

            failed_keys.discard(key)

            print(f"  Sensors found: {len(sensors)}")

        except (requests.RequestException, RuntimeError) as error:

            print(f"  LOCATION FAILED: {error}")

            failure_entry = {
                "key": key,
                "country_code": country_code,
                "location_id": location_id,
                "location_name": location_name,
                "error": str(error)
            }

            # Keep only the latest failure for this location.
            data["failed_locations"] = [
                item for item in data["failed_locations"]
                if item["key"] != key
            ]

            data["failed_locations"].append(failure_entry)

        # Update and save after every location.
        data["sensors"] = list(sensor_map.values())

        save_results(data)

        print(
            f"  Checkpoint saved | "
            f"Sensors: {len(data['sensors'])} | "
            f"Processed: {len(data['processed_locations'])} | "
            f"Failed: {len(data['failed_locations'])}"
        )


# ==================================================
# MAIN
# ==================================================

def main():
    print("======================================")
    print(" OPENAQ SENSOR DISCOVERY PILOT")
    print("======================================")

    data = load_existing_data()

    countries = discover_countries()

    for country in countries:
        discover_country_sensors(country, data)

    save_results(data)

    print("\n======================================")
    print(" DISCOVERY SUMMARY")
    print("======================================")

    print(f"Countries requested: {PILOT_COUNTRIES}")
    print(f"Total unique sensors: {len(data['sensors'])}")
    print(f"Processed locations: {len(data['processed_locations'])}")
    print(f"Failed locations: {len(data['failed_locations'])}")
    print(f"Output file: {OUTPUT_FILE}")

    if data["failed_locations"]:
        print("\nLocations requiring another attempt:")

        for item in data["failed_locations"]:
            print(
                f"- {item['location_name']} "
                f"({item['country_code']}, ID {item['location_id']})"
            )


if __name__ == "__main__":
    main()
