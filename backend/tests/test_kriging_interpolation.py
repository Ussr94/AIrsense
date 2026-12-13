import math
import unittest

import pandas as pd

from kriging_interpolation import ordinary_kriging


class TestOrdinaryKriging(unittest.TestCase):
    def setUp(self):
        self.stations = pd.DataFrame([
            {"station": "A", "latitude": 0.0, "longitude": 0.0, "pm25": 10.0},
            {"station": "B", "latitude": 0.0, "longitude": 1.0, "pm25": 20.0},
            {"station": "C", "latitude": 1.0, "longitude": 0.0, "pm25": 30.0},
            {"station": "D", "latitude": 1.0, "longitude": 1.0, "pm25": 25.0},
        ])

    def test_returns_finite_estimate_and_variance(self):
        estimate, variance = ordinary_kriging(self.stations, 0.4, 0.4)
        self.assertTrue(math.isfinite(estimate))
        self.assertTrue(math.isfinite(variance))
        self.assertGreaterEqual(variance, 0.0)

    def test_exact_station_reproduces_observation(self):
        estimate, _ = ordinary_kriging(self.stations, 0.0, 0.0)
        self.assertAlmostEqual(estimate, 10.0, places=6)

    def test_requires_four_valid_stations(self):
        with self.assertRaisesRegex(ValueError, "at least 4"):
            ordinary_kriging(self.stations.iloc[:3], 0.4, 0.4)

    def test_rejects_collinear_stations(self):
        data = self.stations.copy()
        data["latitude"] = [0.0, 0.0, 0.0, 0.0]
        data["longitude"] = [0.0, 1.0, 2.0, 3.0]
        with self.assertRaisesRegex(ValueError, "non-collinear"):
            ordinary_kriging(data, 0.0, 0.4)

    def test_rejects_duplicate_coordinates(self):
        data = self.stations.copy()
        data.loc[3, ["latitude", "longitude"]] = [0.0, 0.0]
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            ordinary_kriging(data, 0.4, 0.4)

    def test_rejects_constant_readings(self):
        data = self.stations.copy()
        data["pm25"] = 15.0
        with self.assertRaisesRegex(ValueError, "non-constant"):
            ordinary_kriging(data, 0.4, 0.4)


if __name__ == "__main__":
    unittest.main()
