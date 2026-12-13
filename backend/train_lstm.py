from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import tensorflow as tf

from sklearn.preprocessing import MinMaxScaler
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

from tensorflow.keras.models import Sequential
from tensorflow.keras.layers import LSTM, Dense, Dropout
from tensorflow.keras.callbacks import EarlyStopping


# Project paths
BASE_DIR = Path(__file__).parent
DATA_PATH = BASE_DIR / "Data" / "air_quality_ml_dataset.csv"
MODEL_DIR = BASE_DIR / "models"
MODEL_PATH = MODEL_DIR / "pm25_lstm.keras"
SCALER_PATH = MODEL_DIR / "pm25_lstm_scalers.joblib"

FEATURES = ["pm25", "pm10", "no2"]
TARGET = "target_pm25_next_hour"

SEQUENCE_LENGTH = 24


def main():
    print("Loading dataset...")

    df = pd.read_csv(DATA_PATH)

    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.sort_values("timestamp").reset_index(drop=True)

    for column in FEATURES + [TARGET]:
        df[column] = pd.to_numeric(df[column], errors="coerce")

    df = df.dropna(subset=FEATURES + [TARGET]).reset_index(drop=True)

    print(f"Usable rows: {len(df)}")

    # Chronological 80/20 split
    split_index = int(len(df) * 0.8)

    print(f"Training portion: {split_index}")
    print(f"Testing portion: {len(df) - split_index}")

    # Fit scalers using training data only
    feature_scaler = MinMaxScaler()
    target_scaler = MinMaxScaler()

    feature_scaler.fit(df.loc[:split_index - 1, FEATURES])
    target_scaler.fit(df.loc[:split_index - 1, [TARGET]])

    scaled_features = feature_scaler.transform(df[FEATURES])
    scaled_target = target_scaler.transform(df[[TARGET]])

    # Create 24-hour sequences
    X_sequences = []
    y_sequences = []
    target_indices = []

    for end in range(SEQUENCE_LENGTH, len(df) + 1):
        target_index = end - 1

        X_sequences.append(
            scaled_features[end - SEQUENCE_LENGTH:end]
        )

        y_sequences.append(
            scaled_target[target_index, 0]
        )

        target_indices.append(target_index)

    X_sequences = np.array(X_sequences, dtype=np.float32)
    y_sequences = np.array(y_sequences, dtype=np.float32)
    target_indices = np.array(target_indices)

    # Split sequences chronologically
    train_mask = target_indices < split_index
    test_mask = target_indices >= split_index

    X_train = X_sequences[train_mask]
    y_train = y_sequences[train_mask]

    X_test = X_sequences[test_mask]
    y_test_scaled = y_sequences[test_mask]

    test_indices = target_indices[test_mask]

    print(f"Training sequences: {len(X_train)}")
    print(f"Testing sequences: {len(X_test)}")

    # Build LSTM model
    print("\nBuilding LSTM model...")

    model = Sequential([
        LSTM(
            32,
            input_shape=(SEQUENCE_LENGTH, len(FEATURES))
        ),
        Dropout(0.2),
        Dense(16, activation="relu"),
        Dense(1)
    ])

    model.compile(
        optimizer="adam",
        loss="mean_squared_error"
    )

    model.summary()

    # Stop training when validation loss stops improving
    early_stopping = EarlyStopping(
        monitor="val_loss",
        patience=10,
        restore_best_weights=True
    )

    print("\nTraining LSTM...")

    history = model.fit(
        X_train,
        y_train,
        epochs=100,
        batch_size=16,
        validation_split=0.2,
        shuffle=False,
        callbacks=[early_stopping],
        verbose=1
    )

    # Predict test data
    print("\nEvaluating LSTM...")

    predictions_scaled = model.predict(X_test, verbose=0)

    predictions = target_scaler.inverse_transform(
        predictions_scaled
    ).flatten()

    actual = target_scaler.inverse_transform(
        y_test_scaled.reshape(-1, 1)
    ).flatten()

    # Persistence baseline: next-hour value equals current PM2.5
    baseline = df.loc[test_indices, "pm25"].to_numpy()

    mae = mean_absolute_error(actual, predictions)
    rmse = mean_squared_error(actual, predictions) ** 0.5
    r2 = r2_score(actual, predictions)

    baseline_mae = mean_absolute_error(actual, baseline)

    print("\nLSTM evaluation")
    print("----------------")
    print(f"MAE:  {mae:.2f}")
    print(f"RMSE: {rmse:.2f}")
    print(f"R²:   {r2:.3f}")

    print("\nBaseline comparison")
    print("------------------")
    print(f"Baseline MAE: {baseline_mae:.2f}")
    print(f"LSTM MAE:     {mae:.2f}")

    # Save test predictions
    comparison = pd.DataFrame({
        "timestamp": df.loc[test_indices, "timestamp"].to_numpy(),
        "actual_pm25_next_hour": actual,
        "lstm_prediction": predictions,
        "baseline_prediction": baseline,
    })

    comparison["lstm_absolute_error"] = (
        comparison["actual_pm25_next_hour"]
        - comparison["lstm_prediction"]
    ).abs()

    comparison["baseline_absolute_error"] = (
        comparison["actual_pm25_next_hour"]
        - comparison["baseline_prediction"]
    ).abs()

    comparison_path = DATA_PATH.parent / "lstm_predictions.csv"
    comparison.to_csv(comparison_path, index=False)

    # Save model and scalers
    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    model.save(MODEL_PATH)

    joblib.dump({
        "feature_scaler": feature_scaler,
        "target_scaler": target_scaler,
        "features": FEATURES,
        "sequence_length": SEQUENCE_LENGTH,
    }, SCALER_PATH)

    print(f"\nLSTM model saved to: {MODEL_PATH}")
    print(f"Scalers saved to: {SCALER_PATH}")
    print(f"Predictions saved to: {comparison_path}")


if __name__ == "__main__":
    main()
