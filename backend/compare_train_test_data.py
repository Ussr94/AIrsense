import pandas as pd

DATA_PATH = "Data/air_quality_hourly_with_gaps.csv"

FEATURES = ["pm25", "pm10", "no2"]

df = pd.read_csv(DATA_PATH)

df["timestamp"] = pd.to_datetime(
    df["timestamp"],
    utc=True
)

df = df.sort_values("timestamp").reset_index(drop=True)

split_index = int(len(df) * 0.8)

train = df.iloc[:split_index]
test = df.iloc[split_index:]

print("TRAINING DATA")
print("-------------")
print("Rows:", len(train))
print("Missing values:")
print(train[FEATURES].isna().sum())

print("\nTraining statistics:")
print(train[FEATURES].describe().round(2))

print("\nTEST DATA")
print("---------")
print("Rows:", len(test))
print("Missing values:")
print(test[FEATURES].isna().sum())

print("\nTest statistics:")
print(test[FEATURES].describe().round(2))