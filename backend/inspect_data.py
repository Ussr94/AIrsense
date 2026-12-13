
import json
from collections import defaultdict

with open("air_quality_readings.json", encoding="utf-8") as file:
    data = json.load(file)

readings = data.get("readings", [])

location_data = defaultdict(list)

for record in readings:
    location = record.get("location", "Unknown")
    location_data[location].append(record)

print("DATA TIME RANGE")
timestamps = sorted(record["_time"] for record in readings if record.get("_time"))
print("Earliest:", timestamps[0] if timestamps else "No timestamps")
print("Latest:", timestamps[-1] if timestamps else "No timestamps")

print("\nRECORDS BY LOCATION")

for location, records in location_data.items():
    unique_times = set(record.get("_time") for record in records)

    print(f"\nLocation: {location}")
    print("Total records:", len(records))
    print("Unique timestamps:", len(unique_times))
    print("Pollutants:", sorted(set(record.get("_field") for record in records)))

