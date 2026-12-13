# GRU model improvement experiment

## Why this experiment exists

The existing multi-horizon GRU was evaluated on 42 held-out sequences. Its MAE was worse than persistence at +3h and +24h, and its R² was negative at most horizons. The available hourly CSV contains 518 timeline rows, 477 rows with all three features, and 41 fully missing rows. This is a short and incomplete series, so model complexity must remain limited.

## Method

Run `python experiment_gru.py` from the `backend` directory.

- Keeps the R K Puram, Delhi - DPCC training series separate from Pune.
- Uses PM2.5 and PM10 in µg/m³ and NO2 in ppb, matching the documented station inventory. Verify source metadata before adding new data.
- Requires real, consecutive hourly input windows and valid future PM2.5 targets; it never interpolates or fabricates missing observations.
- Uses chronological 70% training, 15% validation, and 15% final test periods.
- Fits scalers only on the training period during candidate selection.
- Selects a small GRU search (8/16/32 units; dropout 0/0.2) using validation MAE only.
- Refits the selected candidate on train+validation and evaluates once on the untouched final test period.
- Compares the model with persistence at every forecast horizon and overall.
- Saves a candidate model separately only if its overall test MAE is lower than persistence. It never overwrites the production model.

## Acceptance rule

A lower aggregate MAE is a minimum gate, not proof of production quality. Review horizon-level MAE/RMSE, sample counts, bias and stability. If the experiment cannot form enough complete sequences, or does not beat persistence, retain the existing production model and collect more verified hourly data. Do not tune against the final test period.

## Run through GitHub Actions

The manual workflow `.github/workflows/gru-experiment.yml` runs this experiment and uploads a report plus any accepted candidate model as an artifact. It does not commit or deploy the candidate automatically.

## Important limitations

The current source series is only about three weeks long. A small dataset can make validation and test metrics unstable. Do not claim that this experiment guarantees improved real-world accuracy. The 48-hour forecast remains future work and requires a separate horizon-specific validation.
