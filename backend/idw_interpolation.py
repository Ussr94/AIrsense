
import math


def idw_interpolation(df, latitude, longitude, power=2):
    """
    Estimate PM2.5 using Inverse Distance Weighting (IDW).

    Required columns:
    latitude, longitude, pm25
    """

    required = {"latitude", "longitude", "pm25"}

    if not required.issubset(df.columns):
        raise ValueError(
            "Dataset must contain latitude, longitude and pm25."
        )

    if power <= 0:
        raise ValueError("Power must be greater than zero.")

    if not (-90 <= latitude <= 90):
        raise ValueError("Invalid target latitude.")

    if not (-180 <= longitude <= 180):
        raise ValueError("Invalid target longitude.")

    numerator = 0.0
    denominator = 0.0

    lat1 = math.radians(latitude)
    lon1 = math.radians(longitude)

    for _, row in df.iterrows():
        lat = float(row["latitude"])
        lon = float(row["longitude"])
        value = float(row["pm25"])

        if not all(map(math.isfinite, [lat, lon, value])):
            continue

        lat2 = math.radians(lat)
        lon2 = math.radians(lon)

        dlat = lat2 - lat1
        dlon = lon2 - lon1

        a = (
            math.sin(dlat / 2) ** 2
            + math.cos(lat1) * math.cos(lat2)
            * math.sin(dlon / 2) ** 2
        )

        a = min(1.0, max(0.0, a))
        distance = 6371.0 * 2 * math.asin(math.sqrt(a))

        if distance < 1e-9:
            return value

        weight = 1 / (distance ** power)
        numerator += weight * value
        denominator += weight

    if denominator == 0:
        raise ValueError("No valid monitoring stations available.")

    return numerator / denominator
