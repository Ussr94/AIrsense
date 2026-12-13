"""Offline integration tests for AirSense API boundaries.

External providers and model artifacts are mocked deliberately: these tests
verify request/response logic without requiring API keys, Docker, or live data.
"""
import sys
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main  # noqa: E402


class FakeScaler:
    def transform(self, values):
        return np.asarray(values, dtype=float)

    def inverse_transform(self, values):
        return np.asarray(values, dtype=float)


class FakeModel:
    output_shape = (None, 8)

    def predict(self, values, verbose=0):
        self.last_input = np.asarray(values)
        return np.array([[10, 11, 12, 13, 14, 15, 16, 17]], dtype=float)


class TestInfluxParsing(unittest.TestCase):
    def test_parse_flux_csv_skips_annotations_and_metadata(self):
        payload = (
            "#datatype,string,long,dateTime:RFC3339,double,string,string\n"
            "#group,false,false,false,false,true,true\n"
            "result,table,_time,_value,_field,location\n"
            ",,2026-12-13T00:00:00Z,22.5,pm25,Pune\n"
        )
        rows = main.parse_influx_csv(payload)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["_value"], "22.5")
        self.assertNotIn("result", rows[0])


class TestStationAQIProvenance(unittest.TestCase):
    def test_aqi_reports_station_from_sensor_inventory(self):
        csv = (
            "#datatype,string,long,dateTime:RFC3339,double,string,string\n"
            "#group,false,false,false,false,true,true\n"
            "result,table,_time,_value,_field,location\n"
            ",,2026-12-13T06:00:00Z,25,pm25,OpenAQ sensor 12234787\n"
        )
        with (
            patch.object(main, "influx_settings", return_value=("url", "org", "bucket", "token")),
            patch.object(main, "run_flux_query", return_value=csv),
        ):
            result = main.get_station_aqi(pm25_sensor_id=12234787, pm10_sensor_id=12234786, no2_sensor_id=12234784)
        self.assertEqual(result["station"], "R K Puram, Delhi - DPCC")
        self.assertEqual(result["pollutants"]["pm25"]["station"], result["station"])

    def test_aqi_rejects_sensors_from_different_stations(self):
        with patch.object(main, "influx_settings", return_value=("url", "org", "bucket", "token")):
            with self.assertRaises(HTTPException) as caught:
                main.get_station_aqi(pm25_sensor_id=12234787, pm10_sensor_id=12234786, no2_sensor_id=12234793)
        self.assertEqual(caught.exception.status_code, 422)
        self.assertIn("same monitoring station", caught.exception.detail)

    def test_aqi_rejects_sensor_with_wrong_pollutant(self):
        with patch.object(main, "influx_settings", return_value=("url", "org", "bucket", "token")):
            with self.assertRaises(HTTPException) as caught:
                main.get_station_aqi(pm25_sensor_id=12234787, pm10_sensor_id=12234786, no2_sensor_id=12234785)
        self.assertEqual(caught.exception.status_code, 422)
        self.assertIn("measures o3", caught.exception.detail)


class TestOpenAQAndIDW(unittest.TestCase):
    def _station_payload(self):
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        locations = []
        latest_by_id = {}
        for station_id, lat, lon, value in (
            (1, 18.52, 73.85, 20.0),
            (2, 18.53, 73.86, 30.0),
            (3, 18.51, 73.84, 40.0),
        ):
            locations.append({
                "id": station_id,
                "name": f"Station {station_id}",
                "coordinates": {"latitude": lat, "longitude": lon},
                "sensors": [{
                    "id": station_id * 10,
                    "parameter": {"name": "pm25", "units": "µg/m³"},
                }],
            })
            latest_by_id[station_id] = {"results": [{
                "sensorsId": station_id * 10,
                "value": value,
                "datetime": {"utc": now},
            }]}
        return locations, latest_by_id

    def test_idw_uses_three_fresh_supported_openaq_stations(self):
        locations, latest = self._station_payload()

        def fake_openaq(path, params):
            if path == "locations":
                return {"results": locations}
            if path.endswith("/latest"):
                return latest[int(path.split("/")[1])]
            self.fail(f"Unexpected OpenAQ path: {path}")

        with patch.object(main, "openaq_get", side_effect=fake_openaq):
            result = main.predict_spatial_pm25(
                main.IDWRequest(latitude=18.52, longitude=73.85)
            )

        self.assertEqual(result["station_count"], 3)
        self.assertTrue(result["is_live"])
        self.assertEqual(result["units"], "µg/m³")
        self.assertGreaterEqual(result["estimated_pm25"], 20)
        self.assertLessEqual(result["estimated_pm25"], 40)

    def test_idw_rejects_insufficient_station_coverage(self):
        locations, latest = self._station_payload()
        locations = locations[:2]

        def fake_openaq(path, params):
            if path == "locations":
                return {"results": locations}
            if path.endswith("/latest"):
                return latest[int(path.split("/")[1])]
            self.fail(f"Unexpected OpenAQ path: {path}")

        with patch.object(main, "openaq_get", side_effect=fake_openaq):
            with self.assertRaises(HTTPException) as caught:
                main.predict_spatial_pm25(
                    main.IDWRequest(latitude=18.52, longitude=73.85)
                )
        self.assertEqual(caught.exception.status_code, 503)


class TestRoutePollution(unittest.TestCase):
    def test_route_pm25_is_normalized_and_does_not_require_influx(self):
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        station = {
            "id": 10,
            "name": "Route station",
            "coordinates": {"latitude": 18.52, "longitude": 73.85},
            "sensors": [{
                "id": 100,
                "parameter": {"name": "pm25", "units": "mg/m³"},
            }],
        }

        def fake_openaq(path, params):
            if path == "locations":
                return {"results": [station]}
            if path.endswith("/latest"):
                return {"results": [{
                    "sensorsId": 100,
                    "value": 0.025,
                    "datetime": {"utc": now},
                }]}
            self.fail(f"Unexpected OpenAQ path: {path}")

        request = main.RouteAirRequest(samples=[
            main.RouteSample(route_index=0, latitude=18.52, longitude=73.85)
        ])
        with (
            patch.object(main, "openaq_get", side_effect=fake_openaq),
            patch.object(main, "write_influx_point") as write_point,
        ):
            result = main.get_route_air_quality(request)

        self.assertEqual(result["samples"][0]["pm25"], 25.0)
        self.assertEqual(result["samples"][0]["units"], "µg/m³")
        self.assertEqual(result["routes"][0]["coverage_pct"], 100.0)
        write_point.assert_not_called()


class TestGRUInference(unittest.TestCase):
    def test_multi_horizon_forecast_uses_24_hour_input_and_returns_eight_horizons(self):
        model = FakeModel()
        scalers = {
            "feature_scaler": FakeScaler(),
            "target_scaler": FakeScaler(),
            "features": ["pm25", "pm10", "no2"],
            "lookback": 24,
            "horizons": [3, 6, 9, 12, 15, 18, 21, 24],
        }
        history = [
            main.ForecastHour(pm25=20 + i, pm10=35 + i, no2=10 + i)
            for i in range(24)
        ]
        with patch.object(main, "get_gru_24h_forecast_assets", return_value=(model, scalers)):
            result = main.forecast_pm25_gru_24h(
                main.GRUForecastRequest(history=history)
            )

        self.assertEqual(len(result["forecast"]), 8)
        self.assertEqual(result["forecast"][0]["hours_ahead"], 3)
        self.assertEqual(result["forecast"][-1]["hours_ahead"], 24)
        self.assertEqual(model.last_input.shape, (1, 24, 3))

    def test_gru_automatic_forecast_rejects_missing_hourly_sequence(self):
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        readings = []
        for index in range(24):
            timestamp = now - timedelta(hours=23 - index)
            if index == 12:
                timestamp += timedelta(minutes=1)
            readings.append({
                "timestamp": timestamp.isoformat(),
                "pm25": 20,
                "pm10": 30,
                "no2": 10,
            })

        with patch.object(main, "preview_gru_24h_input", return_value={"readings": readings}):
            with self.assertRaises(HTTPException) as caught:
                main.forecast_pm25_gru_24h_automatic()
        self.assertEqual(caught.exception.status_code, 503)


    def test_gru_preview_rejects_station_other_than_training_station(self):
        with patch.object(main, "influx_settings") as settings:
            with self.assertRaises(HTTPException) as caught:
                main.preview_gru_24h_input(location="Savta Mali Nagar, Pimpri-Chinchwad - IITM")
        self.assertEqual(caught.exception.status_code, 409)
        settings.assert_not_called()

    def test_gru_preview_queries_only_training_station(self):
        rows = [{
            "_time": "2026-12-13T06:00:00Z",
            "location": main.GRU_TRAINING_STATION,
            "pm25": "25.0",
            "pm10": "40.0",
            "no2": "12.0",
        }]
        with (
            patch.object(main, "influx_settings", return_value=("url", "org", "bucket", "token")),
            patch.object(main, "run_flux_query", return_value="flux") as query,
            patch.object(main, "parse_influx_csv", return_value=rows),
        ):
            result = main.preview_gru_24h_input(location=None)
        self.assertEqual(result["station"], main.GRU_TRAINING_STATION)
        self.assertIn('r.location == "R K Puram, Delhi - DPCC"', query.call_args.args[0])
        self.assertEqual(result["complete_readings"], 1)
        self.assertFalse(result["has_24_consecutive_fresh_hours"])


if __name__ == "__main__":
    unittest.main()
