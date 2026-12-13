import pandas as pd

from idw_interpolation import idw_interpolation, haversine_distance


def estimate_route_pollution(route_points, stations):
    """
    Estimate PM2.5 at each route point using IDW.

    route_points: list of (latitude, longitude)
    stations: DataFrame containing latitude, longitude, pm25
    """
    if not route_points:
        raise ValueError("At least one route point is required.")

    if not isinstance(stations, pd.DataFrame):
        raise TypeError("stations must be a pandas DataFrame.")

    results = []
    total_distance = 0.0

    for i, (lat, lon) in enumerate(route_points):
        estimated_pm25 = idw_interpolation(
            stations,
            lat,
            lon,
            power=2
        )

        # Calculate distance from previous route point.
        if i > 0:
            prev_lat, prev_lon = route_points[i - 1]
            total_distance += haversine_distance(
                prev_lat,
                prev_lon,
                lat,
                lon
            )

        results.append({
            "latitude": lat,
            "longitude": lon,
            "estimated_pm25": round(estimated_pm25, 2)
        })

    values = [point["estimated_pm25"] for point in results]

    return {
        "route_distance_km": round(total_distance, 2),
        "average_pm25": round(sum(values) / len(values), 2),
        "maximum_pm25": round(max(values), 2),
        "sample_points": results
    }


if __name__ == "__main__":
    stations = pd.read_csv("Data/idw_training_data.csv")

    # Example route points (illustrative coordinates).
    route_points = [
        (18.5204, 73.8567),
        (18.5300, 73.8400),
        (18.5400, 73.8300)
    ]

    result = estimate_route_pollution(route_points, stations)

    print("\nRoute Pollution Estimate")
    print("-----------------------")
    print("Route distance:", result["route_distance_km"], "km")
    print("Average PM2.5:", result["average_pm25"], "µg/m³")
    print("Maximum PM2.5:", result["maximum_pm25"], "µg/m³")

    print("\nSample points:")
    for point in result["sample_points"]:
        print(point)
