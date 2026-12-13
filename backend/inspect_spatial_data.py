import json

with open("openaq_area_pune.json", "r", encoding="utf-8") as f:
    data = json.load(f)

for station in data.get("stations", []):

    print("\nStation:", station.get("station"))

    for reading in station.get("readings", []):

        if reading.get("parameter", "").lower() == "pm25":

            print(
                "Timestamp:", reading.get("datetime"),
                "| PM2.5:", reading.get("value"),
                "| Unit:", reading.get("units")
            )