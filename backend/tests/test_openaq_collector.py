"""Unit tests for the scheduled OpenAQ collector."""
import sys
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect_openaq_hourly as collector  # noqa: E402


class TestOpenAQCollector(unittest.TestCase):
    def test_collects_only_fresh_real_observations_and_preserves_timestamp(self):
        now = datetime.now(timezone.utc)
        observed = (now - timedelta(minutes=20)).isoformat().replace("+00:00", "Z")
        old = (now - timedelta(hours=12)).isoformat().replace("+00:00", "Z")
        station = {
            "id": 10,
            "name": "Pune station",
            "coordinates": {"latitude": 18.52, "longitude": 73.85},
            "sensors": [
                {"id": 1, "parameter": {"name": "pm25", "units": "µg/m³"}},
                {"id": 2, "parameter": {"name": "pm10", "units": "µg/m³"}},
                {"id": 3, "parameter": {"name": "no2", "units": "ppb"}},
            ],
        }
        latest = {"results": [
            {"sensorsId": 1, "value": 24.5, "datetime": {"utc": observed}},
            {"sensorsId": 2, "value": 45.0, "datetime": {"utc": observed}},
            {"sensorsId": 3, "value": 12.0, "datetime": {"utc": old}},
        ]}
        writes = []

        def fake_get(path, params):
            if path == "locations":
                return {"results": [station]}
            if path.endswith("/latest"):
                return latest
            self.fail(f"Unexpected provider path: {path}")

        with patch.object(collector.main, "openaq_get", side_effect=fake_get), patch.object(
            collector.main, "write_influx_point",
            side_effect=lambda *args: writes.append(args),
        ):
            result = collector.collect_once(18.52, 73.85)

        self.assertEqual(result["stored_points"], 2)
        self.assertEqual(result["skipped_old_observations"], 1)
        self.assertEqual([write[1] for write in writes], ["pm25", "pm10"])
        self.assertEqual(writes[0][4], datetime.fromisoformat(observed.replace("Z", "+00:00")))

    def test_normalizes_pm_mg_per_m3_to_micrograms(self):
        result = collector.normalize_observation_value("pm25", "mg/m³", 0.025)
        self.assertEqual(result[0], "pm25")
        self.assertAlmostEqual(result[1], 25.0)

    def test_normalizes_no2_mass_units_to_training_ppb(self):
        result = collector.normalize_observation_value("no2", "µg/m³", 46.0055)
        self.assertEqual(result[0], "no2")
        self.assertAlmostEqual(result[1], 24.45)

    def test_rejects_unknown_units_and_invalid_values(self):
        self.assertIsNone(collector.normalize_observation_value("pm25", "ppm", 10))
        self.assertIsNone(collector.normalize_observation_value("no2", "unknown", 10))
        self.assertIsNone(collector.normalize_observation_value("pm10", "µg/m³", -1))

    def test_rejects_invalid_coordinates(self):
        with self.assertRaises(ValueError):
            collector.collect_once(100, 73.85)


if __name__ == "__main__":
    unittest.main()
