
from pathlib import Path

import joblib
import pandas as pd

from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score


# Project paths
BASE_DIR = Path(__file__).parent
DATA_PATH = BASE_DIR / "Data" / "air_quality_ml_dataset.csv"
MODEL_DIR = BASE_DIR / "models"
MODEL_PATH = MODEL_DIR / "pm25_random_forest.joblib"


def main():
    # 1. Load dataset
    print("Loading dataset...")
    df = pd.read_csv(DATA_PATH)

    # Sort chronologically
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.sort_values("timestamp")

    features = ["pm25", "pm10", "no2"]
    target = "target_pm25_next_hour"

    # Ensure values are numeric
    for column in features + [target]:
        df[column] = pd.to_numeric(df[column], errors="coerce")

    df = df.dropna(subset=features + [target])

    print(f"Usable rows: {len(df)}")

    # 2. Split chronologically: first 80% train, last 20% test
    split_index = int(len(df) * 0.8)

    X = df[features]
    y = df[target]

    X_train = X.iloc[:split_index]
    X_test = X.iloc[split_index:]

    y_train = y.iloc[:split_index]
    y_test = y.iloc[split_index:]

    print(f"Training rows: {len(X_train)}")
    print(f"Testing rows: {len(X_test)}")

    # 3. Train Random Forest
    print("\nTraining Random Forest model...")

    model = RandomForestRegressor(
        n_estimators=200,
        random_state=42,
        min_samples_leaf=2,
        n_jobs=-1,
    )

    model.fit(X_train, y_train)

    # 4. Evaluate model
    predictions = model.predict(X_test)

    mae = mean_absolute_error(y_test, predictions)
    rmse = mean_squared_error(y_test, predictions) ** 0.5
    r2 = r2_score(y_test, predictions)

    # Simple baseline: assume next-hour PM2.5 equals current PM2.5
    baseline_predictions = X_test["pm25"]

    baseline_mae = mean_absolute_error(y_test, baseline_predictions)

    print("\nModel evaluation")
    print("----------------")
    print(f"MAE:  {mae:.2f}")
    print(f"RMSE: {rmse:.2f}")
    print(f"R²:   {r2:.3f}")

    print("\nBaseline comparison")
    print("------------------")
    print(f"Current PM2.5 baseline MAE: {baseline_mae:.2f}")
    print(f"Random Forest MAE:          {mae:.2f}")
    print(f"Random Forest MAE:          {mae:.2f}")

    # 5. Save test predictions for comparison
    comparison = pd.DataFrame({
        "timestamp": df.loc[X_test.index, "timestamp"],
        "actual_pm25_next_hour": y_test,
        "random_forest_prediction": predictions,
        "baseline_prediction": baseline_predictions,
    })

    comparison["rf_absolute_error"] = (
        comparison["actual_pm25_next_hour"]
        - comparison["random_forest_prediction"]
    ).abs()

    comparison["baseline_absolute_error"] = (
        comparison["actual_pm25_next_hour"]
        - comparison["baseline_prediction"]
    ).abs()

    comparison_path = DATA_PATH.parent / "model_predictions.csv"
    comparison.to_csv(comparison_path, index=False)

    print(f"\nPrediction comparison saved to: {comparison_path}")

    # 6. Save trained model
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    # 5. Save trained model
    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    joblib.dump(model, MODEL_PATH)

    print(f"\nModel saved to: {MODEL_PATH}")


if __name__ == "__main__":
    main()
