import os
import numpy as np
import pandas as pd
import joblib
import tensorflow as tf

from sklearn.preprocessing import MinMaxScaler
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

from tensorflow.keras.models import Sequential
from tensorflow.keras.layers import Input, LSTM, GRU, Dense, Dropout
from tensorflow.keras.callbacks import EarlyStopping


# -----------------------------
# 1. Reproducibility
# -----------------------------

np.random.seed(42)
tf.random.set_seed(42)


# -----------------------------
# 2. Load corrected dataset
# -----------------------------

DATA_PATH = "Data/air_quality_hourly_with_gaps.csv"

df = pd.read_csv(DATA_PATH)

df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
df = df.sort_values("timestamp").reset_index(drop=True)

FEATURES = ["pm25", "pm10", "no2"]
TARGET = "target_pm25_next_hour"
LOOKBACK = 24

split_index = int(len(df) * 0.8)

print("Total hourly rows:", len(df))
print("Training timeline rows:", split_index)
print("Testing timeline rows:", len(df) - split_index)


# -----------------------------
# 3. Build valid sequences
# -----------------------------

X_train_raw = []
y_train_raw = []
baseline_train = []

X_test_raw = []
y_test_raw = []
baseline_test = []
test_timestamps = []

for i in range(LOOKBACK - 1, len(df) - 1):

    # The 24 input rows, including the current hour
    window = df.iloc[i - LOOKBACK + 1:i + 1]

    # The target is the next hour
    target_value = df.loc[i, TARGET]
    target_timestamp = df.loc[i + 1, "timestamp"]

    # Skip sequences with missing input readings
    if window[FEATURES].isna().any().any():
        continue

    # Skip if next-hour target is missing
    if pd.isna(target_value):
        continue

    # Confirm every input timestamp is exactly one hour apart
    time_differences = window["timestamp"].diff().dropna()

    if not (time_differences == pd.Timedelta(hours=1)).all():
        continue

    # Confirm the target is exactly one hour after the final input
    if (
        target_timestamp - df.loc[i, "timestamp"]
        != pd.Timedelta(hours=1)
    ):
        continue

    sequence = window[FEATURES].values.astype("float32")

    # Persistence baseline: next-hour prediction = current PM2.5
    baseline_value = float(df.loc[i, "pm25"])

    # Split using the target timestamp
    if i + 1 < split_index:

        X_train_raw.append(sequence)
        y_train_raw.append(float(target_value))
        baseline_train.append(baseline_value)

    else:

        X_test_raw.append(sequence)
        y_test_raw.append(float(target_value))
        baseline_test.append(baseline_value)
        test_timestamps.append(target_timestamp)


X_train_raw = np.array(X_train_raw)
y_train_raw = np.array(y_train_raw).reshape(-1, 1)

X_test_raw = np.array(X_test_raw)
y_test_raw = np.array(y_test_raw).reshape(-1, 1)

baseline_test = np.array(baseline_test)

print("\nValid training sequences:", len(X_train_raw))
print("Valid testing sequences:", len(X_test_raw))


if len(X_train_raw) == 0 or len(X_test_raw) == 0:
    raise ValueError("No valid training or testing sequences found.")


# -----------------------------
# 4. Scale data without leakage
# -----------------------------

# Fit feature scaler only on complete training-period readings
training_features = df.loc[:split_index - 1, FEATURES].dropna()

feature_scaler = MinMaxScaler()
feature_scaler.fit(training_features.values)

target_scaler = MinMaxScaler()
target_scaler.fit(y_train_raw)


def scale_sequences(sequences, scaler):

    number_of_sequences = sequences.shape[0]
    lookback = sequences.shape[1]
    number_of_features = sequences.shape[2]

    flattened = sequences.reshape(
        -1, number_of_features
    )

    scaled = scaler.transform(flattened)

    return scaled.reshape(
        number_of_sequences,
        lookback,
        number_of_features
    )


X_train = scale_sequences(X_train_raw, feature_scaler)
X_test = scale_sequences(X_test_raw, feature_scaler)

y_train = target_scaler.transform(y_train_raw)


# -----------------------------
# 5. Model builder
# -----------------------------

def build_model(model_type):

    model = Sequential([
        Input(shape=(LOOKBACK, len(FEATURES))),

        model_type(32),

        Dropout(0.2),

        Dense(16, activation="relu"),

        Dense(1)
    ])

    model.compile(
        optimizer="adam",
        loss="mse"
    )

    return model


# -----------------------------
# 6. Train and evaluate
# -----------------------------

def train_and_evaluate(model_name, model_type):

    print(f"\nTraining {model_name}...")

    model = build_model(model_type)

    early_stopping = EarlyStopping(
        monitor="val_loss",
        patience=10,
        restore_best_weights=True
    )

    model.fit(
        X_train,
        y_train,
        epochs=100,
        batch_size=16,
        validation_split=0.1,
        callbacks=[early_stopping],
        shuffle=False,
        verbose=1
    )

    predictions_scaled = model.predict(
        X_test,
        verbose=0
    )

    predictions = target_scaler.inverse_transform(
        predictions_scaled
    ).flatten()

    actual = y_test_raw.flatten()

    mae = mean_absolute_error(actual, predictions)

    rmse = np.sqrt(
        mean_squared_error(actual, predictions)
    )

    r2 = r2_score(actual, predictions)

    wins = (
        np.abs(actual - predictions)
        < np.abs(actual - baseline_test)
    ).sum()

    print(f"\n{model_name} Results")
    print("-------------------")
    print("MAE:", round(mae, 2))
    print("RMSE:", round(rmse, 2))
    print("R2:", round(r2, 3))
    print("Wins vs baseline:", wins, "out of", len(actual))

    return model, predictions, mae, rmse, r2, wins


lstm_result = train_and_evaluate("LSTM", LSTM)
gru_result = train_and_evaluate("GRU", GRU)


# -----------------------------
# 7. Evaluate baseline
# -----------------------------

actual = y_test_raw.flatten()

baseline_mae = mean_absolute_error(
    actual, baseline_test
)

baseline_rmse = np.sqrt(
    mean_squared_error(actual, baseline_test)
)

baseline_r2 = r2_score(
    actual, baseline_test
)

print("\nPersistence Baseline")
print("-------------------")
print("MAE:", round(baseline_mae, 2))
print("RMSE:", round(baseline_rmse, 2))
print("R2:", round(baseline_r2, 3))


# -----------------------------
# 8. Save models and scalers
# -----------------------------

os.makedirs("models", exist_ok=True)
os.makedirs("Data", exist_ok=True)

lstm_model, lstm_predictions = lstm_result[0], lstm_result[1]
gru_model, gru_predictions = gru_result[0], gru_result[1]

lstm_model.save("models/pm25_lstm_clean.keras")
gru_model.save("models/pm25_gru_clean.keras")

joblib.dump(
    {
        "feature_scaler": feature_scaler,
        "target_scaler": target_scaler,
        "features": FEATURES,
        "lookback": LOOKBACK
    },
    "models/clean_sequence_scalers.joblib"
)


# -----------------------------
# 9. Save common test predictions
# -----------------------------

results = pd.DataFrame({
    "timestamp": test_timestamps,
    "actual_pm25": actual,
    "baseline_prediction": baseline_test,
    "baseline_absolute_error": np.abs(
        actual - baseline_test
    ),
    "lstm_prediction": lstm_predictions,
    "lstm_absolute_error": np.abs(
        actual - lstm_predictions
    ),
    "gru_prediction": gru_predictions,
    "gru_absolute_error": np.abs(
        actual - gru_predictions
    )
})

results.to_csv(
    "Data/clean_model_comparison.csv",
    index=False
)


# -----------------------------
# 10. Save summary
# -----------------------------

summary = pd.DataFrame([
    {
        "Model": "Baseline",
        "MAE": baseline_mae,
        "RMSE": baseline_rmse,
        "R2": baseline_r2
    },
    {
        "Model": "LSTM",
        "MAE": lstm_result[2],
        "RMSE": lstm_result[3],
        "R2": lstm_result[4]
    },
    {
        "Model": "GRU",
        "MAE": gru_result[2],
        "RMSE": gru_result[3],
        "R2": gru_result[4]
    }
])

summary.to_csv(
    "Data/clean_model_summary.csv",
    index=False
)

print("\nSaved clean models and comparison files.")
print("Prediction file: Data/clean_model_comparison.csv")
print("Summary file: Data/clean_model_summary.csv")