
import os
import requests
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("OPENAQ_API_KEY")

if API_KEY:
    print("API key loaded successfully")
else:
    print("API key not found")
    raise ValueError("OpenAQ API key is missing")

sensor_ids = [12234787, 12234786, 12234784]

for sensor_id in sensor_ids:
    url = f"https://api.openaq.org/v3/sensors/{sensor_id}"

    response = requests.get(
        url,
        headers={"X-API-Key": API_KEY},
        timeout=30
    )

    print(f"\nSensor ID: {sensor_id}")
    print("Status:", response.status_code)

    if response.ok:
     data = response.json()

    for sensor in data.get("results", []):
        print("Sensor:", sensor.get("name"))
        print("Parameter:", sensor.get("parameter", {}).get("name"))
        print("Unit:", sensor.get("parameter", {}).get("units"))
        print("Full sensor metadata:", sensor)
else:
    print("Error:", response.text)