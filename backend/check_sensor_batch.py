import json
import requests
from pathlib import Path

API_URL = "http://127.0.0.1:8001/api/openaq/historical"

BASE_DIR = Path(__file__).parent
SENSOR_FILE = BASE_DIR / "air_quality_sensors.json"

DATE_FROM = "2026-10-24T00:00:00Z"
DATE_TO = "2026-11-23T23:59:59Z"

BATCH_SIZE = 15


def main():
    with open(SENSOR_FILE, "r", encoding="utf-8") as file:
        sensors = json.load(file)

    print("Total sensors in inventory:", len(sensors))
    print("Testing first", BATCH_SIZE, "sensors")
    print("-" * 50)

    working_sensors = []

    for sensor in sensors[BATCH_SIZE * 11:BATCH_SIZE * 12]:
        sensor_id = sensor["sensor_id"]
        parameter = sensor["parameter"]

        try:
            response = requests.get(
                API_URL,
                params={
                    "sensor_id": sensor_id,
                    "datetime_from": DATE_FROM,
                    "datetime_to": DATE_TO,
                    "page": 1,
                    "limit": 100,
                },
                timeout=60,
            )

            response.raise_for_status()
            result = response.json()

            count = result.get("count", 0)
            saved = result.get("saved_to_influxdb", 0)

            print(
                f"{parameter:6} | Sensor {sensor_id} | "
                f"Readings: {count} | Saved: {saved}"
            )

            if count > 0:
                working_sensors.append(sensor)

        except Exception as error:
            print(f"Sensor {sensor_id} failed: {error}")

    output_file = BASE_DIR / "working_sensors_batch12.json"
    with open(output_file, "w", encoding="utf-8") as file:
        json.dump(working_sensors, file, indent=4)

    print("-" * 50)
    print("Sensors with readings:", len(working_sensors))
    print("Saved sensor list:", output_file.name)


if __name__ == "__main__":
    main()
