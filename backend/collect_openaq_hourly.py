"""One-shot OpenAQ collector for Windows Task Scheduler or cron.

Collects actual latest observations from nearby stations and writes their
source timestamps to InfluxDB. Repeated runs are idempotent for the same
station/field/timestamp because InfluxDB identifies points by their series
and timestamp. This script never creates synthetic hourly observations.
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

# Load the backend's private local configuration for standalone scheduled runs.
# Existing process environment variables take precedence over values in .env.
load_dotenv(Path(__file__).resolve().with_name('.env'), override=False)

import main


TARGET_FIELDS = {
    "pm25": "pm25",
    "pm2.5": "pm25",
    "pm2_5": "pm25",
    "pm10": "pm10",
    "no2": "no2",
    "nitrogen dioxide": "no2",
}


def parse_timestamp(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def collect_once(
    latitude: float,
    longitude: float,
    radius_m: int = 25000,
    max_age_hours: float = 6.0,
) -> dict[str, Any]:
    """Collect fresh PM2.5, PM10 and NO2 readings from every nearby station."""
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("Latitude or longitude is outside valid bounds.")
    if not (1000 <= radius_m <= 25000):
        raise ValueError("Radius must be between 1,000 and 25,000 metres.")
    if not (0 < max_age_hours <= 168):
        raise ValueError("Maximum age must be greater than 0 and at most 168 hours.")

    locations_response = main.openaq_get(
        "locations",
        {
            "coordinates": f"{latitude:.4f},{longitude:.4f}",
            "radius": str(radius_m),
            "limit": "100",
            "page": "1",
        },
    )
    locations = locations_response.get("results", [])
    now = datetime.now(timezone.utc)
    cutoff_seconds = max_age_hours * 3600
    stored_points = 0
    skipped_old = 0
    skipped_invalid = 0
    stations_seen = 0
    stations_with_data = set()
    failures: list[dict[str, str]] = []

    for station in locations:
        station_id = station.get("id")
        coordinates = station.get("coordinates") or {}
        if station_id is None or coordinates.get("latitude") is None or coordinates.get("longitude") is None:
            continue
        stations_seen += 1
        station_label = (
            station.get("name")
            or station.get("locality")
            or f"OpenAQ station {station_id}"
        )
        try:
            sensors = station.get("sensors") or []
            if not sensors:
                sensors_response = main.openaq_get(
                    f"locations/{station_id}/sensors",
                    {"limit": "100", "page": "1"},
                )
                sensors = sensors_response.get("results", [])
            sensor_by_id = {sensor.get("id"): sensor for sensor in sensors}
            latest_response = main.openaq_get(
                f"locations/{station_id}/latest",
                {"limit": "100", "page": "1"},
            )
            station_stored = 0
            for observation in latest_response.get("results", []):
                sensor = sensor_by_id.get(observation.get("sensorsId"), {})
                parameter = sensor.get("parameter") or {}
                parameter_name = str(parameter.get("name") or "").strip().lower()
                field = TARGET_FIELDS.get(parameter_name)
                if not field:
                    continue

                try:
                    value = float(observation.get("value"))
                except (TypeError, ValueError):
                    skipped_invalid += 1
                    continue
                if not math.isfinite(value) or value < 0:
                    skipped_invalid += 1
                    continue

                observed_at = parse_timestamp(
                    (observation.get("datetime") or {}).get("utc")
                )
                if observed_at is None or (now - observed_at).total_seconds() < 0:
                    skipped_invalid += 1
                    continue
                if (now - observed_at).total_seconds() > cutoff_seconds:
                    skipped_old += 1
                    continue

                # Preserve the provider's observation timestamp; do not stamp
                # the collection time or interpolate missing hours.
                main.write_influx_point(
                    "air_quality", field, value, station_label, observed_at
                )
                station_stored += 1
                stored_points += 1
            if station_stored:
                stations_with_data.add(station_label)
        except Exception as exc:
            # Continue collecting other stations; expose a concise error class
            # without leaking credentials or provider response bodies.
            failures.append({
                "station": str(station_label),
                "error": type(exc).__name__,
            })

    return {
        "source": "OpenAQ",
        "stored_points": stored_points,
        "stations_seen": stations_seen,
        "stations_with_fresh_data": len(stations_with_data),
        "skipped_old_observations": skipped_old,
        "skipped_invalid_observations": skipped_invalid,
        "failed_stations": failures,
        "collected_at": now.isoformat().replace("+00:00", "Z"),
        "max_age_hours": max_age_hours,
        "note": (
            "Only real provider observations were stored with their original timestamps. "
            "This job does not guarantee one observation per hour."
        ),
    }


def main_cli() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--latitude", type=float, required=True)
    parser.add_argument("--longitude", type=float, required=True)
    parser.add_argument("--radius-m", type=int, default=25000)
    parser.add_argument("--max-age-hours", type=float, default=6.0)
    args = parser.parse_args()
    try:
        result = collect_once(
            args.latitude,
            args.longitude,
            args.radius_m,
            args.max_age_hours,
        )
    except Exception as exc:
        print(json.dumps({
            "status": "error",
            "error": type(exc).__name__,
            "message": str(exc),
        }, indent=2))
        return 1
    print(json.dumps(result, indent=2))
    return 0 if not result["failed_stations"] else 2


if __name__ == "__main__":
    raise SystemExit(main_cli())
