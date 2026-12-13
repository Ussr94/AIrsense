import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

all_sensors = []
seen_ids = set()

for batch_number in range(1, 13):
    file_path = BASE_DIR / f"working_sensors_batch{batch_number}.json"

    if not file_path.exists():
        print(f"Missing file: {file_path.name}")
        continue

    with open(file_path, "r", encoding="utf-8") as file:
        sensors = json.load(file)

    for sensor in sensors:
        sensor_id = sensor.get("sensor_id")

        if sensor_id is not None and sensor_id not in seen_ids:
            all_sensors.append(sensor)
            seen_ids.add(sensor_id)

output_file = BASE_DIR / "working_sensors.json"

with open(output_file, "w", encoding="utf-8") as file:
    json.dump(all_sensors, file, indent=4)

print(f"Total unique working sensors: {len(all_sensors)}")
print(f"Saved to: {output_file.name}")