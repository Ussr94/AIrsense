"""Leakage-aware GRU experiment for the AirSense Delhi PM2.5 series.

This is an experiment runner, not an automatic production-model replacement.
It selects hyperparameters on a chronological validation period, evaluates once
on a later untouched test period, and saves a candidate only when its overall
test MAE beats persistence. Run from backend/: python experiment_gru.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
DATA_PATH = Path(__file__).resolve().parent / "Data" / "air_quality_hourly_with_gaps.csv"
OUTPUT_DIR = Path(__file__).resolve().parent / "Data" / "gru_experiment"
MODEL_DIR = Path(__file__).resolve().parent / "models"
FEATURES = ["pm25", "pm10", "no2"]
HORIZONS = [3, 6, 9, 12, 15, 18, 21, 24]
LOOKBACK = 24
MIN_TRAIN = 40
MIN_VALIDATION = 10
MIN_TEST = 10



def load_data(path: Path = DATA_PATH) -> pd.DataFrame:
    frame = pd.read_csv(path)
    required = {"timestamp", *FEATURES}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(f"Dataset is missing columns: {sorted(missing)}")
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True, errors="coerce")
    frame = frame.dropna(subset=["timestamp"]).sort_values("timestamp")
    if frame["timestamp"].duplicated().any():
        raise ValueError("Duplicate timestamps found; resolve them before training.")
    for feature in FEATURES:
        frame[feature] = pd.to_numeric(frame[feature], errors="coerce")
    if (frame[FEATURES].dropna() < 0).any().any():
        raise ValueError("Negative pollutant concentration found in training data.")
    return frame.reset_index(drop=True)


def build_sequences(frame: pd.DataFrame, train_end: pd.Timestamp,
                    validation_end: pd.Timestamp):
    """Build only complete, consecutive hourly input/target sequences."""
    sequences = {"train": [], "validation": [], "test": []}
    for end in range(LOOKBACK - 1, len(frame) - max(HORIZONS)):
        start = end - LOOKBACK + 1
        window = frame.iloc[start:end + 1]
        target_rows = [frame.iloc[end + h] for h in HORIZONS]
        if window[FEATURES].isna().any().any():
            continue
        if any(pd.isna(row["pm25"]) for row in target_rows):
            continue
        times = window["timestamp"].tolist()
        if any((times[i] - times[i - 1]) != pd.Timedelta(hours=1)
               for i in range(1, len(times))):
            continue
        current_time = frame.iloc[end]["timestamp"]
        if any(row["timestamp"] != current_time + pd.Timedelta(hours=h)
               for row, h in zip(target_rows, HORIZONS)):
            continue
        target_times = [row["timestamp"] for row in target_rows]
        if target_times[-1] <= train_end:
            bucket = "train"
        elif target_times[0] > train_end and target_times[-1] <= validation_end:
            bucket = "validation"
        elif target_times[0] > validation_end:
            bucket = "test"
        else:
            continue
        sequences[bucket].append({
            "x": window[FEATURES].to_numpy(dtype=np.float32),
            "y": np.array([row["pm25"] for row in target_rows], dtype=np.float32),
            "baseline": np.full(len(HORIZONS), float(frame.iloc[end]["pm25"]), dtype=np.float32),
            "timestamp": current_time.isoformat(),
        })
    return sequences


def stack(bucket):
    if not bucket:
        return None, None, None
    return (np.stack([x["x"] for x in bucket]),
            np.stack([x["y"] for x in bucket]),
            np.stack([x["baseline"] for x in bucket]))


def scale_x(values, scaler):
    shape = values.shape
    return scaler.transform(values.reshape(-1, len(FEATURES))).reshape(shape)


def make_model(units: int, dropout: float):
    import tensorflow as tf
    from tensorflow.keras import Sequential
    from tensorflow.keras.layers import Dense, Dropout, GRU, Input
    model = Sequential([
        Input(shape=(LOOKBACK, len(FEATURES))),
        GRU(units),
        Dropout(dropout),
        Dense(max(8, units // 2), activation="relu"),
        Dense(len(HORIZONS)),
    ])
    model.compile(optimizer=tf.keras.optimizers.Adam(learning_rate=0.001), loss="mae")
    return model


def metrics(actual, predicted):
    error = predicted - actual
    return {
        "mae": float(np.mean(np.abs(error))),
        "rmse": float(np.sqrt(np.mean(error ** 2))),
    }


def main():
    import joblib
    import tensorflow as tf
    from sklearn.preprocessing import MinMaxScaler
    from tensorflow.keras.callbacks import EarlyStopping

    np.random.seed(SEED)
    tf.keras.utils.set_random_seed(SEED)
    frame = load_data()
    if len(frame) < 200:
        raise RuntimeError("Too little chronological data for a defensible three-way experiment.")
    train_end = frame["timestamp"].iloc[int(len(frame) * 0.70) - 1]
    validation_end = frame["timestamp"].iloc[int(len(frame) * 0.85) - 1]
    buckets = build_sequences(frame, train_end, validation_end)
    counts = {name: len(items) for name, items in buckets.items()}
    print("Sequence counts:", counts)
    if counts["train"] < MIN_TRAIN or counts["validation"] < MIN_VALIDATION or counts["test"] < MIN_TEST:
        raise RuntimeError(
            "Insufficient complete hourly sequences for train/validation/test. "
            "Collect more real station data; do not fill missing hours."
        )

    x_train, y_train, _ = stack(buckets["train"])
    x_val, y_val, _ = stack(buckets["validation"])
    x_test, y_test, baseline_test = stack(buckets["test"])

    feature_scaler = MinMaxScaler().fit(x_train.reshape(-1, len(FEATURES)))
    target_scaler = MinMaxScaler().fit(y_train.reshape(-1, 1))
    x_train_s = scale_x(x_train, feature_scaler)
    x_val_s = scale_x(x_val, feature_scaler)
    y_train_s = target_scaler.transform(y_train.reshape(-1, 1)).reshape(y_train.shape)
    y_val_s = target_scaler.transform(y_val.reshape(-1, 1)).reshape(y_val.shape)

    # Small search space is intentional: the dataset is too small for a large search.
    candidates = []
    for units in (8, 16, 32):
        for dropout in (0.0, 0.2):
            tf.keras.backend.clear_session()
            tf.keras.utils.set_random_seed(SEED)
            model = make_model(units, dropout)
            history = model.fit(
                x_train_s, y_train_s,
                validation_data=(x_val_s, y_val_s),
                epochs=100, batch_size=16, shuffle=False, verbose=0,
                callbacks=[EarlyStopping(monitor="val_loss", patience=10,
                                         restore_best_weights=True)],
            )
            val_scaled = model.predict(x_val_s, verbose=0)
            val_pred = target_scaler.inverse_transform(val_scaled.reshape(-1, 1)).reshape(y_val.shape)
            val_mae = float(np.mean(np.abs(val_pred - y_val)))
            candidates.append({
                "units": units, "dropout": dropout,
                "best_epoch": int(np.argmin(history.history["val_loss"]) + 1),
                "validation_mae": val_mae,
            })
            print(f"Candidate units={units}, dropout={dropout}: validation MAE={val_mae:.3f}")

    selected = min(candidates, key=lambda item: item["validation_mae"])
    print("Selected using validation only:", selected)

    # Refit the selected configuration on train + validation, then evaluate once on test.
    x_fit = np.concatenate([x_train, x_val])
    y_fit = np.concatenate([y_train, y_val])
    final_feature_scaler = MinMaxScaler().fit(x_fit.reshape(-1, len(FEATURES)))
    final_target_scaler = MinMaxScaler().fit(y_fit.reshape(-1, 1))
    x_fit_s = scale_x(x_fit, final_feature_scaler)
    x_test_s = scale_x(x_test, final_feature_scaler)
    y_fit_s = final_target_scaler.transform(y_fit.reshape(-1, 1)).reshape(y_fit.shape)

    tf.keras.backend.clear_session()
    tf.keras.utils.set_random_seed(SEED)
    final_model = make_model(selected["units"], selected["dropout"])
    final_model.fit(
        x_fit_s, y_fit_s, epochs=selected["best_epoch"], batch_size=16,
        shuffle=False, verbose=0,
    )
    test_scaled = final_model.predict(x_test_s, verbose=0)
    test_pred = final_target_scaler.inverse_transform(test_scaled.reshape(-1, 1)).reshape(y_test.shape)

    horizon_results = []
    for index, horizon in enumerate(HORIZONS):
        gru = metrics(y_test[:, index], test_pred[:, index])
        baseline = metrics(y_test[:, index], baseline_test[:, index])
        horizon_results.append({
            "horizon_hours": horizon,
            "samples": int(len(y_test)),
            "gru_mae": gru["mae"], "gru_rmse": gru["rmse"],
            "persistence_mae": baseline["mae"],
            "persistence_rmse": baseline["rmse"],
            "gru_beats_persistence": gru["mae"] < baseline["mae"],
        })

    overall_gru_mae = float(np.mean(np.abs(test_pred - y_test)))
    overall_baseline_mae = float(np.mean(np.abs(baseline_test - y_test)))
    passed = overall_gru_mae < overall_baseline_mae
    report = {
        "station": "R K Puram, Delhi - DPCC",
        "features": FEATURES,
        "no2_training_unit": "ppb (must match station inventory)",
        "lookback_hours": LOOKBACK,
        "horizons_hours": HORIZONS,
        "split_timestamps": {
            "train_end": train_end.isoformat(),
            "validation_end": validation_end.isoformat(),
            "test_end": frame["timestamp"].iloc[-1].isoformat(),
        },
        "sequence_counts": counts,
        "selected_candidate": selected,
        "overall_test_gru_mae": overall_gru_mae,
        "overall_test_persistence_mae": overall_baseline_mae,
        "candidate_beats_persistence_overall": passed,
        "horizons": horizon_results,
        "deployment_note": (
            "Candidate saved separately; do not replace production model automatically."
            if passed else
            "Candidate did not beat persistence overall; production model remains unchanged."
        ),
    }

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    pd.DataFrame(horizon_results).to_csv(OUTPUT_DIR / "horizon_metrics.csv", index=False)

    if passed:
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        final_model.save(MODEL_DIR / "pm25_gru_3h_to_24h_candidate.keras")
        joblib.dump({
            "feature_scaler": final_feature_scaler,
            "target_scaler": final_target_scaler,
            "features": FEATURES,
            "lookback": LOOKBACK,
            "horizons": HORIZONS,
        }, MODEL_DIR / "pm25_3h_to_24h_candidate_scalers.joblib")
        print("Candidate model saved separately. Production model was not overwritten.")
    else:
        print("Candidate rejected: persistence remains the safer baseline.")

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
