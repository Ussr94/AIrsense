"""Recompute multi-horizon GRU metrics from the committed held-out predictions.

This does not retrain the model. It independently verifies the metrics artifact
using the saved actual, GRU prediction, and persistence-baseline columns.
"""
from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path

HORIZONS = (3, 6, 9, 12, 15, 18, 21, 24)
DEFAULT_INPUT = Path(__file__).resolve().parent / "Data" / "gru_3h_to_24h_predictions.csv"


def _number(row: dict[str, str], column: str, line_number: int) -> float:
    try:
        value = float(row[column])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid or missing {column!r} on CSV line {line_number}") from exc
    if not math.isfinite(value):
        raise ValueError(f"Non-finite {column!r} on CSV line {line_number}")
    return value


def evaluate_predictions(path: Path) -> list[dict[str, float | int]]:
    """Calculate per-horizon metrics from a held-out prediction CSV."""
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("Prediction CSV is empty or has no header")

        results = []
        for horizon in HORIZONS:
            actual_col = f"actual_pm25_{horizon}h"
            gru_col = f"gru_prediction_{horizon}h"
            baseline_col = f"baseline_prediction_{horizon}h"
            required = {actual_col, gru_col, baseline_col}
            missing = required.difference(reader.fieldnames)
            if missing:
                raise ValueError(f"Missing columns for +{horizon}h: {sorted(missing)}")

        # Re-read all rows after header validation.
        handle.seek(0)
        rows = list(csv.DictReader(handle))

    if not rows:
        raise ValueError("Prediction CSV contains no held-out rows")

    for horizon in HORIZONS:
        actual = []
        predicted = []
        baseline = []
        for line_number, row in enumerate(rows, start=2):
            actual.append(_number(row, f"actual_pm25_{horizon}h", line_number))
            predicted.append(_number(row, f"gru_prediction_{horizon}h", line_number))
            baseline.append(_number(row, f"baseline_prediction_{horizon}h", line_number))

        mean_actual = sum(actual) / len(actual)
        mae = sum(abs(a - p) for a, p in zip(actual, predicted)) / len(actual)
        rmse = math.sqrt(sum((a - p) ** 2 for a, p in zip(actual, predicted)) / len(actual))
        baseline_mae = sum(abs(a - b) for a, b in zip(actual, baseline)) / len(actual)
        baseline_rmse = math.sqrt(sum((a - b) ** 2 for a, b in zip(actual, baseline)) / len(actual))
        total_variance = sum((a - mean_actual) ** 2 for a in actual)
        r2 = 1.0 - sum((a - p) ** 2 for a, p in zip(actual, predicted)) / total_variance if total_variance else float("nan")
        wins = sum(abs(a - p) < abs(a - b) for a, p, b in zip(actual, predicted, baseline))

        results.append({
            "horizon_hours": horizon,
            "samples": len(actual),
            "GRU_MAE": mae,
            "GRU_RMSE": rmse,
            "GRU_R2": r2,
            "Baseline_MAE": baseline_mae,
            "Baseline_RMSE": baseline_rmse,
            "GRU_wins_vs_baseline": wins,
        })
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--predictions", type=Path, default=DEFAULT_INPUT)
    args = parser.parse_args()

    for result in evaluate_predictions(args.predictions):
        print(
            f"+{result['horizon_hours']:>2}h | n={result['samples']:>3} | "
            f"GRU MAE={result['GRU_MAE']:.2f} RMSE={result['GRU_RMSE']:.2f} "
            f"R2={result['GRU_R2']:.3f} | "
            f"persistence MAE={result['Baseline_MAE']:.2f} "
            f"RMSE={result['Baseline_RMSE']:.2f} | "
            f"GRU wins={result['GRU_wins_vs_baseline']}/{result['samples']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
