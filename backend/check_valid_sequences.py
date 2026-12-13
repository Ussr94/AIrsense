import pandas as pd
import numpy as np

df = pd.read_csv("Data/air_quality_hourly_with_gaps.csv")

features = ["pm25", "pm10", "no2"]
target = "target_pm25_next_hour"

# 80% chronological training split
split_index = int(len(df) * 0.8)

valid_train = 0
valid_test = 0

LOOKBACK = 24

for i in range(LOOKBACK - 1, len(df)):

    # Check whether all 24 input rows have complete readings
    window = df.iloc[i - LOOKBACK + 1:i + 1][features]

    inputs_complete = window.notna().all().all()

    # Target must also be available
    target_available = pd.notna(df.loc[i, target])

    if inputs_complete and target_available:

        if i < split_index:
            valid_train += 1
        else:
            valid_test += 1

print("Total hourly rows:", len(df))
print("Training timeline rows:", split_index)
print("Testing timeline rows:", len(df) - split_index)

print("\nValid 24-hour training sequences:", valid_train)
print("Valid 24-hour testing sequences:", valid_test)
print("Total valid sequences:", valid_train + valid_test)