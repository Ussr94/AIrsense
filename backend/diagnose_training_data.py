import pandas as pd

DATA_PATH = "Data/air_quality_hourly_with_gaps.csv"

df = pd.read_csv(DATA_PATH)

df["timestamp"] = pd.to_datetime(
    df["timestamp"],
    utc=True
)

df = df.sort_values("timestamp").reset_index(drop=True)

split_index = int(len(df) * 0.8)

print("Total rows:", len(df))
print("Training rows:", split_index)
print("Testing rows:", len(df) - split_index)

print("\nTraining period:")
print(df["timestamp"].iloc[0])
print("to")
print(df["timestamp"].iloc[split_index - 1])

print("\nTesting period:")
print(df["timestamp"].iloc[split_index])
print("to")
print(df["timestamp"].iloc[-1])

print("\nMissing values:")
print(df[["pm25", "pm10", "no2"]].isna().sum())

print("\nTimestamp differences:")
print(df["timestamp"].diff().value_counts().head(10))

print("\nFeature statistics:")
print(df[["pm25", "pm10", "no2"]].describe())