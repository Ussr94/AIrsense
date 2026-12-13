
import json
from collections import Counter

with open("openaq_area_pune.json", encoding="utf-8") as file:
    data = json.load(file)

stations = data.get("stations", [])

print("Total stations:", len(stations))
print()

for station in stations:
    readings = station.get("readings", [])

    parameters = Counter(
        reading.get("parameter")
        for reading in readings
    )

    timestamps = sorted(
        reading.get("datetime")
        for reading in readings
        if reading.get("datetime")
    )

    print("Station:", station.get("station"))
    print("Distance (km):", station.get("distance_km"))
    print("Total readings:", len(readings))
    print("Parameters:", dict(parameters))
    print("Earliest reading:", timestamps[0] if timestamps else "N/A")
    print("Latest reading:", timestamps[-1] if timestamps else "N/A")
    print("-" * 50)

