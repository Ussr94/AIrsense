import json

with open("india_locations.json", "r", encoding="utf-8") as file:
    data = json.load(file)

locations = data.get("locations", [])

print("Total stations in file:", len(locations))
print("\nPM2.5 sensors found:\n")

for station in locations:
    station_name = station.get("name", "Unknown station")
    location_id = station.get("location_id")

    for sensor in station.get("sensors", []):
        if sensor.get("parameter", "").lower() == "pm25":
            print(
                f"Station: {station_name} | "
                f"Location ID: {location_id} | "
                f"Sensor ID: {sensor.get('sensor_id')} | "
                f"Units: {sensor.get('units')}"
            )