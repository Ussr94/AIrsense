import pandas as pd
import numpy as np

df = pd.read_csv(
    "Data/gru_3h_to_24h_predictions.csv"
)

print("Total test samples:", len(df))

print("\nGRU Prediction Bias")
print("------------------")

for horizon in [3, 6, 9, 12, 15, 18, 21, 24]:

    actual = df[f"actual_pm25_{horizon}h"]
    predicted = df[f"gru_prediction_{horizon}h"]
    baseline = df[f"baseline_prediction_{horizon}h"]

    error = predicted - actual

    mae = np.mean(np.abs(error))
    bias = np.mean(error)
    baseline_mae = np.mean(np.abs(baseline - actual))

    print(f"\nForecast +{horizon}h")
    print("Actual mean:", round(actual.mean(), 2))
    print("GRU mean:", round(predicted.mean(), 2))
    print("Mean error:", round(bias, 2))
    print("GRU MAE:", round(mae, 2))
    print("Baseline MAE:", round(baseline_mae, 2))