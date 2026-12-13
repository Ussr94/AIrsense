import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from experiment_gru import build_sequences, load_data


class TestGruExperimentData(unittest.TestCase):
    def test_loader_sorts_and_rejects_duplicate_timestamps(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "series.csv"
            pd.DataFrame({
                "timestamp": ["2026-01-01T01:00:00Z", "2026-01-01T00:00:00Z"],
                "pm25": [2, 1], "pm10": [4, 3], "no2": [6, 5],
            }).to_csv(path, index=False)
            result = load_data(path)
            self.assertTrue(result["timestamp"].is_monotonic_increasing)

            pd.DataFrame({
                "timestamp": ["2026-01-01T00:00:00Z"] * 2,
                "pm25": [1, 2], "pm10": [3, 4], "no2": [5, 6],
            }).to_csv(path, index=False)
            with self.assertRaisesRegex(ValueError, "Duplicate timestamps"):
                load_data(path)

    def test_sequence_builder_does_not_bridge_missing_hours(self):
        times = pd.date_range("2026-01-01", periods=160, freq="h", tz="UTC")
        frame = pd.DataFrame({
            "timestamp": times,
            "pm25": range(160), "pm10": range(160), "no2": range(160),
        })
        frame.loc[40, "pm25"] = float("nan")
        frame.loc[40, "pm10"] = float("nan")
        frame.loc[40, "no2"] = float("nan")
        result = build_sequences(
            frame,
            train_end=times[79],
            validation_end=times[109],
        )
        for name in ("train", "validation", "test"):
            self.assertGreater(len(result[name]), 0, name)
            for item in result[name]:
                self.assertTrue(pd.notna(item["y"]).all())
                self.assertEqual(item["x"].shape, (24, 3))


if __name__ == "__main__":
    unittest.main()
