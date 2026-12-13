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


def normalize_observation_value(parameter_name: str, unit: str, value: Any) -> tuple[str, float] | None:
    """Normalize OpenAQ values to the canonical units used by AirSense.

    PM2.5/PM10 are stored as µg/m³. NO2 is stored as ppb to match the
    committed GRU training dataset. Unknown units are rejected, never guessed.
    """
    parameter = str(parameter_name or "").strip().lower()
    parameter = TARGET_FIELDS.get(parameter)
    normalized_unit = (
        str(unit or "").strip().lower()
        .replace("µ", "u").replace("μ", "u").replace("³", "3")
        .replace(" ", "")
    )
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numeric) or numeric < 0:
        return None

    if parameter in {"pm25", "pm10"}:
        if normalized_unit in {"ug/m3", "ugm-3"}:
            return parameter, numeric
        if normalized_unit in {"mg/m3", "mgm-3"}:
            return parameter, numeric * 1000.0
        return None

    if parameter == "no2":
        # GRU training data records NO2 in ppb. Convert mass units at
        # 25 °C and 1 atm using the ideal-gas molar volume.
        if normalized_unit == "ppb":
            return parameter, numeric
        if normalized_unit == "ppm":
            return parameter, numeric * 1000.0
        if normalized_unit in {"ug/m3", "ugm-3"}:
            return parameter, numeric * 24.45 / 46.0055
        if normalized_unit in {"mg/m3", "mgm-3"}:
            return parameter, numeric * 1000.0 * 24.45 / 46.0055
    return None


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
                normalized = normalize_observation_value(
                    parameter_name,
                    parameter.get("units") or parameter.get("unit"),
                    observation.get("value"),
                )
                if normalized is None:
                    skipped_invalid += 1
                    continue
                field, value = normalized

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
