import math
import unittest

import pandas as pd

from idw_interpolation import haversine_distance, idw_interpolation


class TestIDWInterpolation(unittest.TestCase):
    def setUp(self):
        self.stations = pd.DataFrame(
            [
                {"station": "A", "latitude": 0.0, "longitude": 0.0, "pm25": 10.0},
                {"station": "B", "latitude": 0.0, "longitude": 1.0, "pm25": 20.0},
                {"station": "C", "latitude": 1.0, "longitude": 0.0, "pm25": 30.0},
            ]
        )

    def test_haversine_zero_distance(self):
        self.assertAlmostEqual(haversine_distance(18.52, 73.85, 18.52, 73.85), 0.0)

    def test_haversine_one_degree_equator(self):
        self.assertAlmostEqual(haversine_distance(0, 0, 0, 1), 111.195, delta=0.2)

    def test_exact_station_returns_observed_value(self):
        result = idw_interpolation(self.stations, 0.0, 0.0)
        self.assertEqual(result, 10.0)

    def test_interpolation_is_finite_and_within_observed_range(self):
        result = idw_interpolation(self.stations, 0.25, 0.25)
        self.assertTrue(math.isfinite(result))
        self.assertGreaterEqual(result, 10.0)
        self.assertLessEqual(result, 30.0)

    def test_invalid_power_is_rejected(self):
        with self.assertRaises(ValueError):
            idw_interpolation(self.stations, 0.25, 0.25, power=0)

    def test_invalid_coordinates_are_rejected(self):
        with self.assertRaises(ValueError):
            haversine_distance(91, 0, 0, 0)


if __name__ == "__main__":
    unittest.main()
