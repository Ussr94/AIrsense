
import json
from pathlib import Path

import pandas as pd


# Project folders
BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "Data"

POLLUTANTS = {
    "pm25.json": "pm25",
    "pm10.json": "pm10",
    "no2.json": "no2",
}


def load_pollutant(filename, pollutant):
    file_path = DATA_DIR / filename

    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    with open(file_path, "r", encoding="utf-8") as file:
        data = json.load(file)

    readings = data.get("readings", [])
    records = []

    for reading in readings:
        field = str(reading.get("_field", "")).lower()

        if field != pollutant:
            continue

        timestamp = reading.get("_time")
        value = reading.get("_value")

        if timestamp is None or value is None:
            continue

        try:
            value = float(value)
        except (TypeError, ValueError):
            continue

        records.append({
            "timestamp": timestamp,
            pollutant: value,
        })

    if not records:
        print(f"Warning: No {pollutant} readings found.")

        return pd.DataFrame(
            columns=[pollutant],
            index=pd.DatetimeIndex([], name="timestamp"),
        )

    df = pd.DataFrame(records)

    df["timestamp"] = pd.to_datetime(
        df["timestamp"],
        utc=True,
        errors="coerce",
    )

    df = df.dropna(subset=["timestamp"])

    df = df.set_index("timestamp")

    # Average readings into hourly intervals
    hourly = df[[pollutant]].resample("1h").mean()

    print(f"{pollutant}: {len(records)} readings loaded")
    print(f"{pollutant}: {hourly[pollutant].count()} hourly values")

    return hourly


def main():
    hourly_frames = []

    for filename, pollutant in POLLUTANTS.items():
        print(f"\nLoading {filename}...")

        hourly = load_pollutant(filename, pollutant)

        if not hourly.empty:
            hourly_frames.append(hourly)

    if not hourly_frames:
        raise ValueError("No valid pollutant data was loaded.")

    # Combine hourly pollutant data by hourly timestamp
    combined = pd.concat(
        hourly_frames,
        axis=1,
        join="outer",
    )

    combined = combined.sort_index()

    required_columns = ["pm25", "pm10", "no2"]

    for column in required_columns:
        if column not in combined.columns:
            combined[column] = pd.NA

    # Create next-hour PM2.5 prediction target
    combined["target_pm25_next_hour"] = combined["pm25"].shift(-1)

    # Keep rows where all inputs and target are available
    dataset = combined.dropna(
        subset=[
            "pm25",
            "pm10",
            "no2",
            "target_pm25_next_hour",
        ]
    ).copy()

    # Save final ML dataset
    output_path = DATA_DIR / "air_quality_ml_dataset.csv"

    dataset.to_csv(output_path, index_label="timestamp")

    print("\nDataset preparation complete!")
    print(f"Dataset rows: {len(dataset)}")
    print(f"Dataset columns: {list(dataset.columns)}")
    print(f"Saved file: {output_path}")

    print("\nDataset preview:")
    print(dataset.head(10))


if __name__ == "__main__":
    main()
