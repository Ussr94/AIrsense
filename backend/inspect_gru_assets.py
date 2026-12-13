from pathlib import Path
import joblib
from tensorflow.keras.models import load_model

BASE_DIR = Path(__file__).resolve().parent
MODEL_PATH = BASE_DIR / "models" / "pm25_gru_3h_to_24h.keras"
SCALER_PATH = BASE_DIR / "models" / "pm25_3h_to_24h_scalers.joblib"

print("Checking model files...")

if not MODEL_PATH.exists():
    raise FileNotFoundError(MODEL_PATH)

if not SCALER_PATH.exists():
    raise FileNotFoundError(SCALER_PATH)

model = load_model(MODEL_PATH, compile=False)
scalers = joblib.load(SCALER_PATH)

print("\n--- MODEL INFORMATION ---")
print("Model input shape:", model.input_shape)
print("Model output shape:", model.output_shape)

print("\n--- SCALER INFORMATION ---")
print("Features:", scalers["features"])
print("Lookback:", scalers["lookback"])
print("Horizons:", scalers["horizons"])

feature_scaler = scalers["feature_scaler"]
target_scaler = scalers["target_scaler"]

print("\nFeature scaler expects:", feature_scaler.n_features_in_)
print("Target scaler expects:", target_scaler.n_features_in_)

print("\nFeature scaler data minimum:", feature_scaler.data_min_)
print("Feature scaler data maximum:", feature_scaler.data_max_)

print("\nTarget scaler data minimum:", target_scaler.data_min_)
print("Target scaler data maximum:", target_scaler.data_max_)