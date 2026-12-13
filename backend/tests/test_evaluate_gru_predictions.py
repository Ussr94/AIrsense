"""Tests for the independent GRU prediction-metrics evaluator."""
import csv
import tempfile
import unittest
from pathlib import Path

from evaluate_gru_predictions import evaluate_predictions


class TestEvaluateGRUPredictions(unittest.TestCase):
    def test_recomputes_metrics_from_saved_predictions(self):
        fields = ["timestamp"]
        for horizon in (3, 6, 9, 12, 15, 18, 21, 24):
            fields.extend([
                f"actual_pm25_{horizon}h",
                f"gru_prediction_{horizon}h",
                f"baseline_prediction_{horizon}h",
            ])

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "predictions.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                for index, (actual, gru, baseline) in enumerate(((10, 12, 11), (20, 18, 19))):
                    row = {"timestamp": str(index)}
                    for horizon in (3, 6, 9, 12, 15, 18, 21, 24):
                        row[f"actual_pm25_{horizon}h"] = actual
                        row[f"gru_prediction_{horizon}h"] = gru
                        row[f"baseline_prediction_{horizon}h"] = baseline
                    writer.writerow(row)

            results = evaluate_predictions(path)

        self.assertEqual(len(results), 8)
        self.assertEqual(results[0]["samples"], 2)
        self.assertEqual(results[0]["GRU_MAE"], 2.0)
        self.assertEqual(results[0]["Baseline_MAE"], 1.0)
        self.assertEqual(results[0]["GRU_wins_vs_baseline"], 0)

    def test_rejects_missing_required_columns(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.csv"
            path.write_text("timestamp,actual_pm25_3h\nnow,10\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Missing columns"):
                evaluate_predictions(path)


if __name__ == "__main__":
    unittest.main()
