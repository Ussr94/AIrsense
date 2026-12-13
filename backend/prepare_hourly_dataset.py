import pandas as pd

# Load existing dataset
df = pd.read_csv("Data/air_quality_ml_dataset.csv")

df["timestamp"] = pd.to_datetime(df["timestamp"])
df = df.sort_values("timestamp")

# Keep only the original pollutant readings
df = df[["timestamp", "pm25", "pm10", "no2"]]

# Create a complete hourly timeline
df = df.set_index("timestamp")

hourly_index = pd.date_range(
    start=df.index.min(),
    end=df.index.max(),
    freq="h"
)

df = df.reindex(hourly_index)
df.index.name = "timestamp"

# Predict PM2.5 at the next actual hour
df["target_pm25_next_hour"] = df["pm25"].shift(-1)

# If the next timestamp is not exactly one hour later,
# remove that target to prevent learning across a gap
next_timestamp = df.index.to_series().shift(-1)

invalid_target = (
    next_timestamp - df.index.to_series()
    != pd.Timedelta(hours=1)
)

df.loc[invalid_target, "target_pm25_next_hour"] = float("nan")

# Save the corrected dataset
df = df.reset_index()

df.to_csv(
    "Data/air_quality_hourly_with_gaps.csv",
    index=False
)

print("Hourly dataset created.")
print("Total hourly timestamps:", len(df))
print("Missing PM2.5 readings:", df["pm25"].isna().sum())
print(
    "Valid next-hour targets:",
    df["target_pm25_next_hour"].notna().sum()
)