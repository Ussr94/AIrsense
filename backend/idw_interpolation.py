import math


def haversine_distance(lat1, lon1, lat2, lon2):
    """Return great-circle distance between two coordinates, in kilometres."""
    coordinates = (lat1, lon1, lat2, lon2)
    if not all(math.isfinite(float(value)) for value in coordinates):
        raise ValueError("Coordinates must be finite numbers.")
    if not (-90 <= lat1 <= 90 and -90 <= lat2 <= 90):
        raise ValueError("Latitude must be between -90 and 90 degrees.")
    if not (-180 <= lon1 <= 180 and -180 <= lon2 <= 180):
        raise ValueError("Longitude must be between -180 and 180 degrees.")

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    term = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2)
        * math.sin(delta_lambda / 2) ** 2
    )
    term = min(1.0, max(0.0, term))
    return 2 * 6371.0 * math.asin(math.sqrt(term))


def idw_interpolation(df, latitude, longitude, power=2):
    """
    Estimate PM2.5 using Inverse Distance Weighting (IDW).

    Required columns: latitude, longitude, pm25.
    Distances are calculated with the haversine formula in kilometres.
    """
    required = {"latitude", "longitude", "pm25"}
    if not required.issubset(df.columns):
        raise ValueError("Dataset must contain latitude, longitude and pm25.")

    if not math.isfinite(float(power)) or power <= 0:
        raise ValueError("Power must be a finite number greater than zero.")
    if not (-90 <= latitude <= 90):
        raise ValueError("Invalid target latitude.")
    if not (-180 <= longitude <= 180):
        raise ValueError("Invalid target longitude.")

    numerator = 0.0
    denominator = 0.0

    for _, row in df.iterrows():
        try:
            lat = float(row["latitude"])
            lon = float(row["longitude"])
            value = float(row["pm25"])
        except (TypeError, ValueError):
            continue

        if not all(map(math.isfinite, (lat, lon, value))):
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or value < 0:
            continue

        distance = haversine_distance(latitude, longitude, lat, lon)
        if distance < 1e-9:
            return value

        weight = 1.0 / (distance ** power)
        numerator += weight * value
        denominator += weight

    if denominator == 0:
        raise ValueError("No valid monitoring stations available.")

    return numerator / denominator
