import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

sensor_file = BASE_DIR / "air_quality_sensors.json"
output_file = BASE_DIR / "working_sensors_batch1.json"

with open(sensor_file, "r", encoding="utf-8") as file:
    sensors = json.load(file)

sensor_id = 12234782

matched = [
    sensor for sensor in sensors
    if str(sensor.get("sensor_id")) == str(sensor_id)
]

if matched:
    with open(output_file, "w", encoding="utf-8") as file:
        json.dump(matched, file, indent=4)

    print(f"Recovered sensor {sensor_id}")
    print(f"Saved to {output_file.name}")
else:
    print(f"Sensor {sensor_id} was not found in the inventory.")