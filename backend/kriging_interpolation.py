"""Small, dependency-light ordinary kriging for local PM2.5 interpolation.

Coordinates are projected to a local kilometre plane around the prediction
location. A spherical semivariogram is used with parameters estimated from the
observed station values and pairwise distances. This is a spatial estimate,
not a substitute for station measurements.
"""
import math

import numpy as np


def _validate_target(latitude, longitude):
    if not all(math.isfinite(float(v)) for v in (latitude, longitude)):
        raise ValueError("Target coordinates must be finite.")
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError("Target coordinates are outside valid ranges.")


def _project_local_km(latitudes, longitudes, target_latitude, target_longitude):
    """Equirectangular local projection; appropriate for a neighbourhood scale."""
    lat = np.radians(latitudes.astype(float))
    lon = np.radians(longitudes.astype(float))
    lat0 = math.radians(float(target_latitude))
    lon0 = math.radians(float(target_longitude))
    x = 6371.0088 * (lon - lon0) * math.cos(lat0)
    y = 6371.0088 * (lat - lat0)
    return np.column_stack((x, y))


def _spherical_semivariogram(distance, nugget, partial_sill, range_km):
    ratio = np.asarray(distance, dtype=float) / range_km
    inside = ratio < 1.0
    result = np.full_like(ratio, nugget + partial_sill, dtype=float)
    r = ratio[inside]
    result[inside] = nugget + partial_sill * (1.5 * r - 0.5 * r**3)
    result[np.asarray(distance) == 0] = 0.0
    return result


def ordinary_kriging(df, latitude, longitude):
    """Return (PM2.5 estimate, kriging variance) from >=4 non-collinear stations.

    Required columns: latitude, longitude, pm25. Invalid rows are ignored.
    Duplicate station coordinates are rejected to avoid an ambiguous system.
    """
    _validate_target(latitude, longitude)
    required = {"latitude", "longitude", "pm25"}
    if not required.issubset(df.columns):
        raise ValueError("Dataset must contain latitude, longitude and pm25.")

    rows = []
    for _, row in df.iterrows():
        try:
            lat, lon, value = (float(row[c]) for c in ("latitude", "longitude", "pm25"))
        except (TypeError, ValueError):
            continue
        if not all(math.isfinite(v) for v in (lat, lon, value)):
            continue
        if not -90 <= lat <= 90 or not -180 <= lon <= 180 or value < 0:
            continue
        rows.append((lat, lon, value))

    if len(rows) < 4:
        raise ValueError("Ordinary kriging requires at least 4 valid stations.")
    coords = np.asarray([[r[0], r[1]] for r in rows], dtype=float)
    values = np.asarray([r[2] for r in rows], dtype=float)
    xy = _project_local_km(coords[:, 0], coords[:, 1], latitude, longitude)
    target_distances = np.sqrt(np.sum(xy * xy, axis=1))
    exact_matches = np.flatnonzero(target_distances < 1e-9)
    if len(exact_matches):
        return float(values[int(exact_matches[0])]), 0.0

    # Collapse exact duplicate coordinates only when they agree; otherwise data
    # provenance is ambiguous and the caller should not average them silently.
    unique_xy, inverse = np.unique(np.round(xy, decimals=9), axis=0, return_inverse=True)
    if len(unique_xy) != len(xy):
        raise ValueError("Duplicate station coordinates are not supported.")
    if np.linalg.matrix_rank(np.column_stack((unique_xy, np.ones(len(unique_xy))))) < 3:
        raise ValueError("Kriging requires stations with non-collinear coordinates.")

    delta = unique_xy[:, None, :] - unique_xy[None, :, :]
    distances = np.sqrt(np.sum(delta * delta, axis=2))
    upper = distances[np.triu_indices(len(values), 1)]
    positive = upper[upper > 0]
    if not len(positive):
        raise ValueError("Kriging requires distinct station locations.")

    data_variance = float(np.var(values, ddof=1))
    if not math.isfinite(data_variance) or data_variance <= 1e-12:
        raise ValueError("Kriging requires non-constant station readings.")
    range_km = max(float(np.max(positive)), 0.1)
    nugget = max(data_variance * 0.01, 1e-8)
    partial_sill = max(data_variance - nugget, 1e-8)

    gamma = _spherical_semivariogram(distances, nugget, partial_sill, range_km)
    n = len(values)
    system = np.zeros((n + 1, n + 1), dtype=float)
    system[:n, :n] = gamma
    system[:n, n] = 1.0
    system[n, :n] = 1.0
    rhs = np.zeros(n + 1, dtype=float)
    target_distances = np.sqrt(np.sum(unique_xy * unique_xy, axis=1))
    rhs[:n] = _spherical_semivariogram(target_distances, nugget, partial_sill, range_km)

    try:
        weights = np.linalg.solve(system, rhs)
    except np.linalg.LinAlgError as exc:
        raise ValueError("Kriging system is singular for these station locations.") from exc

    estimate = float(np.dot(weights[:n], values))
    variance = float(np.dot(weights, rhs))
    if not math.isfinite(estimate) or not math.isfinite(variance):
        raise ValueError("Kriging produced a non-finite result.")
    return estimate, max(0.0, variance)



def leave_one_out_validation(df, minimum_stations=5):
    """Evaluate kriging by holding out each station once (LOOCV).

    At least five stations are required so each held-out fold retains the
    four stations required by ordinary_kriging. Returns observed/predicted
    pairs and aggregate MAE, RMSE and bias.
    """
    required = {"latitude", "longitude", "pm25"}
    if not required.issubset(df.columns):
        raise ValueError("Dataset must contain latitude, longitude and pm25.")
    valid = df.copy()
    for column in ("latitude", "longitude", "pm25"):
        valid[column] = __import__("pandas").to_numeric(valid[column], errors="coerce")
    valid = valid.dropna(subset=["latitude", "longitude", "pm25"]).reset_index(drop=True)
    if len(valid) < minimum_stations:
        raise ValueError(
            f"Leave-one-out validation requires at least {minimum_stations} valid stations."
        )

    rows = []
    for index, held_out in valid.iterrows():
        training = valid.drop(index=index).reset_index(drop=True)
        predicted, variance = ordinary_kriging(
            training,
            float(held_out["latitude"]),
            float(held_out["longitude"]),
        )
        observed = float(held_out["pm25"])
        error = predicted - observed
        rows.append({
            "station": str(held_out.get("station", f"station_{index + 1}")),
            "observed_pm25": observed,
            "predicted_pm25": float(predicted),
            "error": float(error),
            "absolute_error": abs(float(error)),
            "kriging_variance": float(variance),
        })

    errors = np.asarray([row["error"] for row in rows], dtype=float)
    return {
        "validation_method": "leave_one_station_out",
        "station_count": len(rows),
        "mae": float(np.mean(np.abs(errors))),
        "rmse": float(np.sqrt(np.mean(errors ** 2))),
        "bias": float(np.mean(errors)),
        "results": rows,
    }
