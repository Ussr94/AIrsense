import json
from collections import Counter

INPUT_FILE = "india_locations.json"
OUTPUT_FILE = "air_quality_sensors.json"

# Pollutants relevant to air-quality analysis
POLLUTANTS = {
    "pm25",
    "pm10",
    "no2",
    "no",
    "so2",
    "co",
    "o3",
    "nox",
    "nh3",
}

with open(INPUT_FILE, "r", encoding="utf-8") as file:
    data = json.load(file)

locations = data.get("locations", [])

sensors = []
seen_sensor_ids = set()

for station in locations:
    for sensor in station.get("sensors", []):
        parameter = sensor.get("parameter", "")

        # Handle parameter as either a string or dictionary
        if isinstance(parameter, dict):
            parameter = parameter.get("name", "")

        parameter = str(parameter).lower().strip()

        if parameter not in POLLUTANTS:
            continue

        sensor_id = sensor.get("sensor_id")

        if sensor_id is None or sensor_id in seen_sensor_ids:
            continue

        seen_sensor_ids.add(sensor_id)

        sensors.append({
            "station": station.get("name"),
            "location_id": station.get("location_id"),
            "sensor_id": sensor_id,
            "parameter": parameter,
            "units": sensor.get("units"),
            "latitude": station.get("latitude"),
            "longitude": station.get("longitude"),
        })

with open(OUTPUT_FILE, "w", encoding="utf-8") as file:
    json.dump(sensors, file, indent=4, ensure_ascii=False)

counts = Counter(sensor["parameter"] for sensor in sensors)

print(f"Total stations checked: {len(locations)}")
print(f"Unique pollutant sensors found: {len(sensors)}")
print("\nSensors by pollutant:")

for pollutant, count in sorted(counts.items()):
    print(f"{pollutant.upper()}: {count}")

print(f"\nSaved sensor list to: {OUTPUT_FILE}")