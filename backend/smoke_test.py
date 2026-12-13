"""Local AirSense API smoke test (standard library only).

Run from the backend directory while Uvicorn is running:
    python smoke_test.py
Optional InfluxDB connectivity check:
    python smoke_test.py --check-influx
"""
from __future__ import annotations

import argparse
import json
import sys
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


BASE_URL = "http://127.0.0.1:8001"
REQUIRED_PATHS = (
    "/health",
    "/health/connections",
    "/api/routes",
    "/api/weather",
    "/api/forecast/gru-24h/automatic",
    "/api/forecast/gru-24h",
    "/api/openaq/nearby",
    "/api/openaq/area",
    "/api/openaq/route-readings",
    "/api/spatial/idw",
    "/api/readings",
)


def get_json(path: str):
    with urlopen(f"{BASE_URL}{path}", timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-influx", action="store_true")
    args = parser.parse_args()

    failures = 0
    try:
        health = get_json("/health")
        if health.get("status") != "ok" or health.get("service") != "airsense-api":
            raise RuntimeError(f"Unexpected health response: {health}")
        print("PASS  FastAPI health endpoint")

        connections = get_json("/health/connections")
        for key in ("openaq_configured", "weather_configured"):
            if not isinstance(connections.get(key), bool):
                raise RuntimeError(f"Missing boolean configuration status: {key}")
        print(
            "INFO  Provider configuration status "
            f"(OpenAQ={connections['openaq_configured']}, "
            f"Weather={connections['weather_configured']})"
        )

        schema = get_json("/openapi.json")
        paths = schema.get("paths", {})
        missing = [path for path in REQUIRED_PATHS if path not in paths]
        if missing:
            raise RuntimeError(f"Required API paths missing from OpenAPI: {missing}")
        print(f"PASS  OpenAPI contains {len(REQUIRED_PATHS)} required API paths")

        if args.check_influx:
            influx = get_json("/health/influxdb")
            if influx.get("status") != "ok":
                raise RuntimeError(f"Unexpected InfluxDB health response: {influx}")
            print("PASS  InfluxDB connectivity")

    except (HTTPError, URLError, TimeoutError, OSError, ValueError, RuntimeError) as exc:
        failures += 1
        print(f"FAIL  {exc}", file=sys.stderr)

    if failures:
        print("Smoke test failed. Check that Uvicorn is running on port 8001.")
        return 1

    print("Smoke test passed. This checks API reachability and route registration,")
    print("not full browser workflows or live third-party provider data.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
