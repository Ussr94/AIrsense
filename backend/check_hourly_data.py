import pandas as pd

df = pd.read_csv("Data/air_quality_ml_dataset.csv")

df["timestamp"] = pd.to_datetime(df["timestamp"])
df = df.sort_values("timestamp").reset_index(drop=True)

expected = pd.date_range(
    start=df["timestamp"].min(),
    end=df["timestamp"].max(),
    freq="h"
)

actual = pd.DatetimeIndex(df["timestamp"])

missing_hours = expected.difference(actual)

print("Missing hourly timestamps:")
print(missing_hours)

print("\nTotal missing hours:", len(missing_hours))