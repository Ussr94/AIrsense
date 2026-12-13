import pandas as pd

data = [
    {
        "station": "Revenue Colony-Shivajinagar",
        "latitude": 18.530085,
        "longitude": 73.849598,
        "pm25": 88.86,
        "timestamp": "2026-11-23T07:15:00Z"
    },
    {
        "station": "Savitribai Phule Pune University",
        "latitude": 18.547056,
        "longitude": 73.826908,
        "pm25": 65.39,
        "timestamp": "2026-11-23T07:00:00Z"
    }
]

df = pd.DataFrame(data)

df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)

output_path = "Data/idw_training_data.csv"
df.to_csv(output_path, index=False)

print("IDW dataset created:", output_path)
print(df)