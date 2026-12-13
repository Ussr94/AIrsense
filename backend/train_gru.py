import os
import numpy as np
import pandas as pd
import joblib

from sklearn.preprocessing import MinMaxScaler
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

from tensorflow.keras.models import Sequential
from tensorflow.keras.layers import GRU, Dense, Dropout, Input
from tensorflow.keras.callbacks import EarlyStopping


# -----------------------------
# 1. Load dataset
# -----------------------------

DATA_PATH = "Data/air_quality_ml_dataset.csv"

df = pd.read_csv(DATA_PATH)
df["timestamp"] = pd.to_datetime(df["timestamp"])
df = df.sort_values("timestamp").reset_index(drop=True)

features = ["pm25", "pm10", "no2"]
target = "target_pm25_next_hour"

df = df.dropna(subset=features + [target]).reset_index(drop=True)

X = df[features].values
y = df[target].values.reshape(-1, 1)

timestamps = df["timestamp"]


# -----------------------------
# 2. Train-test split
# -----------------------------

LOOKBACK = 24

split_index = int(len(df) * 0.8)

X_train = X[:split_index]
X_test = X[split_index:]

y_train = y[:split_index]
y_test = y[split_index:]

print("Total usable rows:", len(df))
print("Training rows:", len(X_train))
print("Testing rows:", len(X_test))


# -----------------------------
# 3. Scale the data
# -----------------------------

feature_scaler = MinMaxScaler()
target_scaler = MinMaxScaler()

X_train_scaled = feature_scaler.fit_transform(X_train)
X_test_scaled = feature_scaler.transform(X_test)

y_train_scaled = target_scaler.fit_transform(y_train)


# -----------------------------
# 4. Create sequences
# -----------------------------

X_train_sequences = []
y_train_sequences = []

for i in range(LOOKBACK - 1, len(X_train_scaled)):
    X_train_sequences.append(
        X_train_scaled[i - LOOKBACK + 1:i + 1]
    )
    y_train_sequences.append(y_train_scaled[i])


X_train_sequences = np.array(X_train_sequences)
y_train_sequences = np.array(y_train_sequences)


# Use the last 24 training rows as context
combined_test_features = np.concatenate(
    [X_train_scaled[-LOOKBACK:], X_test_scaled],
    axis=0
)

X_test_sequences = []

for i in range(len(X_test_scaled)):
    X_test_sequences.append(
        combined_test_features[i:i + LOOKBACK]
    )

X_test_sequences = np.array(X_test_sequences)


print("Training sequences:", len(X_train_sequences))
print("Testing sequences:", len(X_test_sequences))


# -----------------------------
# 5. Build GRU model
# -----------------------------

model = Sequential([
    Input(shape=(LOOKBACK, len(features))),
    GRU(32),
    Dropout(0.2),
    Dense(16, activation="relu"),
    Dense(1)
])

model.compile(
    optimizer="adam",
    loss="mse"
)

model.summary()


# -----------------------------
# 6. Train the model
# -----------------------------

early_stopping = EarlyStopping(
    monitor="val_loss",
    patience=10,
    restore_best_weights=True
)

history = model.fit(
    X_train_sequences,
    y_train_sequences,
    epochs=100,
    batch_size=16,
    validation_split=0.1,
    callbacks=[early_stopping],
    shuffle=False,
    verbose=1
)


# -----------------------------
# 7. Make predictions
# -----------------------------

predictions_scaled = model.predict(
    X_test_sequences,
    verbose=0
)

gru_predictions = target_scaler.inverse_transform(
    predictions_scaled
).flatten()

actual_values = y_test.flatten()

# Persistence baseline:
# Predict next-hour PM2.5 using current-hour PM2.5
baseline_predictions = X_test[:, 0]


# -----------------------------
# 8. Evaluate the model
# -----------------------------

gru_mae = mean_absolute_error(
    actual_values, gru_predictions
)

gru_rmse = np.sqrt(
    mean_squared_error(actual_values, gru_predictions)
)

gru_r2 = r2_score(
    actual_values, gru_predictions
)

baseline_mae = mean_absolute_error(
    actual_values, baseline_predictions
)

print("\nGRU Model Results")
print("-----------------")
print("GRU MAE:", round(gru_mae, 2))
print("GRU RMSE:", round(gru_rmse, 2))
print("GRU R2:", round(gru_r2, 3))

print("\nBaseline MAE:", round(baseline_mae, 2))


# -----------------------------
# 9. Save model and scalers
# -----------------------------

os.makedirs("models", exist_ok=True)
os.makedirs("Data", exist_ok=True)

model.save("models/pm25_gru.keras")

joblib.dump(
    {
        "feature_scaler": feature_scaler,
        "target_scaler": target_scaler,
        "features": features,
        "lookback": LOOKBACK
    },
    "models/pm25_gru_scalers.joblib"
)


# -----------------------------
# 10. Save predictions
# -----------------------------

results = pd.DataFrame({
    "timestamp": timestamps.iloc[split_index:].values,
    "actual_pm25": actual_values,
    "gru_prediction": gru_predictions,
    "gru_absolute_error": np.abs(
        actual_values - gru_predictions
    ),
    "baseline_prediction": baseline_predictions,
    "baseline_absolute_error": np.abs(
        actual_values - baseline_predictions
    )
})

results.to_csv(
    "Data/gru_predictions.csv",
    index=False
)

print("\nGRU wins:",
      (results["gru_absolute_error"] <
       results["baseline_absolute_error"]).sum(),
      "out of", len(results))

print("\nModel saved: models/pm25_gru.keras")
print("Predictions saved: Data/gru_predictions.csv")