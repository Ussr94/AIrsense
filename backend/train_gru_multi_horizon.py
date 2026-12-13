 
import os
import numpy as np
import pandas as pd
import joblib
import tensorflow as tf

from sklearn.preprocessing import MinMaxScaler
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

from tensorflow.keras.models import Sequential
from tensorflow.keras.layers import Input, GRU, Dense, Dropout
from tensorflow.keras.callbacks import EarlyStopping


# -----------------------------
# 1. Reproducibility
# -----------------------------

np.random.seed(42)
tf.random.set_seed(42)


# -----------------------------
# 2. Configuration
# -----------------------------

DATA_PATH = "Data/air_quality_hourly_with_gaps.csv"

FEATURES = ["pm25", "pm10", "no2"]
TARGET = "pm25"

LOOKBACK = 24

# Forecast at 3-hour intervals up to 24 hours
HORIZONS = [3, 6, 9, 12, 15, 18, 21, 24]

N_OUTPUTS = len(HORIZONS)


# -----------------------------
# 3. Load dataset
# -----------------------------

df = pd.read_csv(DATA_PATH)

df["timestamp"] = pd.to_datetime(
    df["timestamp"],
    utc=True
)

df = df.sort_values("timestamp").reset_index(drop=True)

split_index = int(len(df) * 0.8)

print("Total rows:", len(df))
print("Training timeline rows:", split_index)
print("Testing timeline rows:", len(df) - split_index)
print("Forecast horizons:", HORIZONS)


# -----------------------------
# 4. Build multi-horizon sequences
# -----------------------------

X_train_raw = []
Y_train_raw = []
baseline_train = []

X_test_raw = []
Y_test_raw = []
baseline_test = []
test_timestamps = []

for i in range(LOOKBACK - 1, len(df) - max(HORIZONS)):

    # Input: previous 24 hours ending at row i
    window = df.iloc[
        i - LOOKBACK + 1:i + 1
    ]

    # Skip incomplete input windows
    if window[FEATURES].isna().any().any():
        continue

    # Input timestamps must be hourly and continuous
    input_diffs = window["timestamp"].diff().dropna()

    if not (
        input_diffs == pd.Timedelta(hours=1)
    ).all():
        continue

    # Future target positions: +3h, +6h ... +24h
    target_indices = [
        i + horizon
        for horizon in HORIZONS
    ]

    target_rows = df.iloc[target_indices]

    # Every target PM2.5 value must be present
    if target_rows[TARGET].isna().any():
        continue

    # Confirm each target timestamp matches its horizon
    current_timestamp = df.loc[i, "timestamp"]

    valid_target_times = True

    for target_index, horizon in zip(
        target_indices,
        HORIZONS
    ):
        expected_timestamp = (
            current_timestamp
            + pd.Timedelta(hours=horizon)
        )

        actual_timestamp = df.loc[
            target_index, "timestamp"
        ]

        if actual_timestamp != expected_timestamp:
            valid_target_times = False
            break

    if not valid_target_times:
        continue

    sequence = window[FEATURES].values.astype(
        "float32"
    )

    target_values = target_rows[TARGET].values.astype(
        "float32"
    )

    # Persistence baseline:
    # predict current PM2.5 for every future horizon
    baseline_values = np.full(
        N_OUTPUTS,
        float(df.loc[i, "pm25"]),
        dtype="float32"
    )

    # Train only when all forecast targets are
    # inside the training timeline
    if target_indices[-1] < split_index:

        X_train_raw.append(sequence)
        Y_train_raw.append(target_values)
        baseline_train.append(baseline_values)

    # Test only when all forecast targets are
    # inside the testing timeline
    elif target_indices[0] >= split_index:

        X_test_raw.append(sequence)
        Y_test_raw.append(target_values)
        baseline_test.append(baseline_values)

        test_timestamps.append(
            current_timestamp
        )


X_train_raw = np.array(X_train_raw)
Y_train_raw = np.array(Y_train_raw)

X_test_raw = np.array(X_test_raw)
Y_test_raw = np.array(Y_test_raw)

baseline_test = np.array(baseline_test)

print("\nTraining sequences:", len(X_train_raw))
print("Testing sequences:", len(X_test_raw))

if len(X_train_raw) == 0 or len(X_test_raw) == 0:
    raise ValueError(
        "No valid multi-horizon sequences found. "
        "Check dataset size and missing readings."
    )


# -----------------------------
# 5. Scale data without leakage
# -----------------------------

training_features = df.loc[
    :split_index - 1,
    FEATURES
].dropna()

feature_scaler = MinMaxScaler()

feature_scaler.fit(
    training_features.values
)

# Fit target scaler only on training targets
target_scaler = MinMaxScaler()

target_scaler.fit(
    Y_train_raw.reshape(-1, 1)
)


def scale_sequences(sequences, scaler):

    number_of_sequences = sequences.shape[0]
    lookback = sequences.shape[1]
    number_of_features = sequences.shape[2]

    flattened = sequences.reshape(
        -1,
        number_of_features
    )

    scaled = scaler.transform(flattened)

    return scaled.reshape(
        number_of_sequences,
        lookback,
        number_of_features
    )


X_train = scale_sequences(
    X_train_raw,
    feature_scaler
)

X_test = scale_sequences(
    X_test_raw,
    feature_scaler
)

Y_train_scaled = target_scaler.transform(
    Y_train_raw.reshape(-1, 1)
).reshape(-1, N_OUTPUTS)


# -----------------------------
# 6. Build multi-output GRU
# -----------------------------

model = Sequential([
    Input(
        shape=(LOOKBACK, len(FEATURES))
    ),

    GRU(32),

    Dropout(0.2),

    Dense(16, activation="relu"),

    # 8 outputs: +3h through +24h
    Dense(N_OUTPUTS)
])

model.compile(
    optimizer="adam",
    loss="mse"
)

model.summary()


# -----------------------------
# 7. Train model
# -----------------------------

early_stopping = EarlyStopping(
    monitor="val_loss",
    patience=10,
    restore_best_weights=True
)

model.fit(
    X_train,
    Y_train_scaled,
    epochs=100,
    batch_size=16,
    validation_split=0.1,
    callbacks=[early_stopping],
    shuffle=False,
    verbose=1
)


# -----------------------------
# 8. Predict and inverse scale
# -----------------------------

predictions_scaled = model.predict(
    X_test,
    verbose=0
)

predictions = target_scaler.inverse_transform(
    predictions_scaled.reshape(-1, 1)
).reshape(-1, N_OUTPUTS)

actual = Y_test_raw

print("\nMulti-Horizon GRU Results")
print("------------------------")


# -----------------------------
# 9. Evaluate each horizon
# -----------------------------

metrics = []

for j, horizon in enumerate(HORIZONS):

    actual_h = actual[:, j]
    predicted_h = predictions[:, j]
    baseline_h = baseline_test[:, j]

    mae = mean_absolute_error(
        actual_h,
        predicted_h
    )

    rmse = np.sqrt(
        mean_squared_error(
            actual_h,
            predicted_h
        )
    )

    r2 = r2_score(
        actual_h,
        predicted_h
    )

    baseline_mae = mean_absolute_error(
        actual_h,
        baseline_h
    )

    wins = (
        np.abs(actual_h - predicted_h)
        < np.abs(actual_h - baseline_h)
    ).sum()

    print(f"\nForecast +{horizon} hours")
    print("MAE:", round(mae, 2))
    print("RMSE:", round(rmse, 2))
    print("R2:", round(r2, 3))
    print("Baseline MAE:", round(baseline_mae, 2))
    print("Wins vs baseline:", wins, "out of", len(actual_h))

    metrics.append({
        "horizon_hours": horizon,
        "GRU_MAE": mae,
        "GRU_RMSE": rmse,
        "GRU_R2": r2,
        "Baseline_MAE": baseline_mae,
        "GRU_wins_vs_baseline": wins
    })


# -----------------------------
# 10. Save model and scalers
# -----------------------------

os.makedirs("models", exist_ok=True)
os.makedirs("Data", exist_ok=True)

model.save(
    "models/pm25_gru_3h_to_24h.keras"
)

joblib.dump(
    {
        "feature_scaler": feature_scaler,
        "target_scaler": target_scaler,
        "features": FEATURES,
        "lookback": LOOKBACK,
        "horizons": HORIZONS
    },
    "models/pm25_3h_to_24h_scalers.joblib"
)


# -----------------------------
# 11. Save predictions
# -----------------------------

results = pd.DataFrame({
    "timestamp": test_timestamps
})

for j, horizon in enumerate(HORIZONS):

    results[f"actual_pm25_{horizon}h"] = actual[:, j]

    results[f"gru_prediction_{horizon}h"] = (
        predictions[:, j]
    )

    results[f"baseline_prediction_{horizon}h"] = (
        baseline_test[:, j]
    )

results.to_csv(
    "Data/gru_3h_to_24h_predictions.csv",
    index=False
)


# -----------------------------
# 12. Save metrics
# -----------------------------

metrics_df = pd.DataFrame(metrics)

metrics_df.to_csv(
    "Data/gru_3h_to_24h_metrics.csv",
    index=False
)

print("\nTraining completed.")
print("Model: models/pm25_gru_3h_to_24h.keras")
print("Scaler: models/pm25_3h_to_24h_scalers.joblib")
print("Predictions: Data/gru_3h_to_24h_predictions.csv")
print("Metrics: Data/gru_3h_to_24h_metrics.csv")

 