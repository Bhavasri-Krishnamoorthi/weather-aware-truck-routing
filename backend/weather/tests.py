import math
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import requests
from django.test import SimpleTestCase
from rest_framework.test import APIClient

from .checkpoint_service import (
    InvalidCheckpointRequestError,
    build_route_checkpoint_weather,
    generate_route_checkpoints,
    match_forecast_to_eta,
)
from .hourly_risk_service import apply_hourly_risk
from .open_meteo_service import (
    InvalidWeatherRequestError,
    OpenMeteoAPIError,
    OpenMeteoHTTPError,
    OpenMeteoResponseError,
    OpenMeteoTimeoutError,
    fetch_hourly_forecasts,
)
from .serializers import WeatherRouteRiskRequestSerializer


_METERS_PER_MILE = 1609.344


def make_open_meteo_payload(
    latitude=13.08,
    longitude=80.27,
    times=None,
    wind_values=None,
    rain_values=None,
    precipitation_values=None,
    snowfall_values=None,
    units=None,
):
    times = times or [
        "2026-12-17T10:00",
        "2026-12-17T11:00",
    ]
    wind_values = wind_values if wind_values is not None else [10, 20]
    rain_values = rain_values if rain_values is not None else [0.1, 0.2]
    precipitation_values = (
        precipitation_values
        if precipitation_values is not None
        else [0.2, 0.3]
    )
    snowfall_values = (
        snowfall_values if snowfall_values is not None else [0.0, 0.0]
    )
    units = units or {
        "wind_speed_10m": "mph",
        "rain": "inch",
        "precipitation": "inch",
        "snowfall": "cm",
    }

    return {
        "latitude": latitude,
        "longitude": longitude,
        "hourly_units": units,
        "hourly": {
            "time": times,
            "wind_speed_10m": wind_values,
            "rain": rain_values,
            "precipitation": precipitation_values,
            "snowfall": snowfall_values,
        },
    }


def make_route(route_id="mapbox:route-1", distance_miles=30, duration=3600):
    longitude_delta = (
        distance_miles * _METERS_PER_MILE
        / 6371008.8 * 180 / math.pi
    )
    return {
        "route_id": route_id,
        "provider": "mapbox",
        "profile": "mapbox/driving",
        "distance_meters": distance_miles * _METERS_PER_MILE,
        "duration_seconds": duration,
        "geometry": {
            "type": "LineString",
            "coordinates": [[0.0, 0.0], [longitude_delta, 0.0]],
        },
    }


class OpenMeteoServiceTests(SimpleTestCase):
    def make_response(self, payload):
        response = Mock()
        response.json.return_value = payload
        return response

    @patch("weather.open_meteo_service.requests.get")
    def test_requests_hourly_variables_and_normalizes_units(self, mock_get):
        mock_get.return_value = self.make_response(
            make_open_meteo_payload(
                units={
                    "wind_speed_10m": "km/h",
                    "rain": "mm",
                    "precipitation": "mm",
                    "snowfall": "cm",
                },
                wind_values=[16.09344, 32.18688],
                rain_values=[25.4, 50.8],
                precipitation_values=[50.8, 76.2],
                snowfall_values=[2.54, 5.08],
            )
        )

        forecasts = fetch_hourly_forecasts([
            {"latitude": 13.0827, "longitude": 80.2707},
        ])

        self.assertEqual(len(forecasts), 1)
        first_hour = forecasts[0]["hourly"][0]
        self.assertAlmostEqual(first_hour["wind_speed_mph"], 10)
        self.assertAlmostEqual(first_hour["rain_inches_per_hour"], 1)
        self.assertAlmostEqual(first_hour["precipitation_inches"], 2)
        self.assertAlmostEqual(first_hour["snowfall_inches_per_hour"], 1)
        self.assertEqual(first_hour["time_utc"], "2026-12-17T10:00:00Z")

        _, request_kwargs = mock_get.call_args
        params = request_kwargs["params"]
        self.assertEqual(
            params["hourly"],
            "wind_speed_10m,rain,precipitation,snowfall",
        )
        self.assertEqual(params["wind_speed_unit"], "mph")
        self.assertEqual(params["precipitation_unit"], "inch")
        self.assertEqual(params["timezone"], "UTC")
        self.assertEqual(params["timeformat"], "iso8601")
        self.assertEqual(params["forecast_hours"], 49)
        self.assertEqual(request_kwargs["timeout"], 10)

    @patch("weather.open_meteo_service.requests.get")
    def test_preserves_null_and_missing_weather_values(self, mock_get):
        payload = make_open_meteo_payload(
            wind_values=[None, 5],
            rain_values=[None, None],
            snowfall_values=[None, 0],
        )
        del payload["hourly"]["precipitation"]
        mock_get.return_value = self.make_response(payload)

        forecast = fetch_hourly_forecasts([
            {"latitude": 13.0827, "longitude": 80.2707},
        ])[0]

        first_hour = forecast["hourly"][0]
        self.assertIsNone(first_hour["wind_speed_mph"])
        self.assertIsNone(first_hour["rain_inches_per_hour"])
        self.assertIsNone(first_hour["precipitation_inches"])
        self.assertIsNone(first_hour["snowfall_inches_per_hour"])
        self.assertEqual(forecast["missing_variables"], ["precipitation"])

    @patch("weather.open_meteo_service.requests.get")
    def test_batches_locations_and_preserves_response_order(self, mock_get):
        first_batch = [
            make_open_meteo_payload(latitude=1, longitude=11, wind_values=[1, 1]),
            make_open_meteo_payload(latitude=2, longitude=22, wind_values=[2, 2]),
        ]
        final_batch = make_open_meteo_payload(
            latitude=3,
            longitude=33,
            wind_values=[3, 3],
        )
        mock_get.side_effect = [
            self.make_response(first_batch),
            self.make_response(final_batch),
        ]

        with patch("weather.open_meteo_service._BATCH_SIZE", 2):
            forecasts = fetch_hourly_forecasts([
                {"latitude": 1, "longitude": 11},
                {"latitude": 2, "longitude": 22},
                {"latitude": 3, "longitude": 33},
            ])

        self.assertEqual(
            [(item["latitude"], item["longitude"]) for item in forecasts],
            [(1, 11), (2, 22), (3, 33)],
        )
        self.assertEqual(
            [item["hourly"][0]["wind_speed_mph"] for item in forecasts],
            [1, 2, 3],
        )
        self.assertEqual(mock_get.call_count, 2)

    @patch("weather.open_meteo_service.requests.get")
    def test_rejects_invalid_coordinates_before_request(self, mock_get):
        with self.assertRaises(InvalidWeatherRequestError):
            fetch_hourly_forecasts([
                {"latitude": 91, "longitude": 0},
            ])
        mock_get.assert_not_called()

    @patch("weather.open_meteo_service.requests.get")
    def test_handles_timeout(self, mock_get):
        mock_get.side_effect = requests.Timeout("timeout")

        with self.assertRaises(OpenMeteoTimeoutError):
            fetch_hourly_forecasts([
                {"latitude": 0, "longitude": 0},
            ])

    @patch("weather.open_meteo_service.requests.get")
    def test_handles_http_error(self, mock_get):
        error = requests.HTTPError("HTTP failure")
        error.response = Mock(status_code=503)
        mock_get.side_effect = error

        with self.assertRaisesRegex(OpenMeteoHTTPError, "503"):
            fetch_hourly_forecasts([
                {"latitude": 0, "longitude": 0},
            ])
        self.assertEqual(mock_get.call_count, 1)

    @patch("weather.open_meteo_service.time.sleep")
    @patch("weather.open_meteo_service.requests.get")
    def test_retries_http_429_using_retry_after(self, mock_get, mock_sleep):
        limited_response = Mock()
        limited_response.status_code = 429
        limited_response.headers = {"Retry-After": "2.5"}
        limited_error = requests.HTTPError(response=limited_response)

        successful_response = self.make_response(
            make_open_meteo_payload()
        )
        successful_response.raise_for_status.return_value = None
        limited_response.raise_for_status.side_effect = limited_error
        mock_get.side_effect = [limited_response, successful_response]

        forecasts = fetch_hourly_forecasts([
            {"latitude": 0, "longitude": 0},
        ])

        self.assertEqual(len(forecasts), 1)
        mock_sleep.assert_called_once_with(2.5)
        self.assertEqual(mock_get.call_count, 2)

    @patch("weather.open_meteo_service.random.uniform", return_value=0.25)
    @patch("weather.open_meteo_service.time.sleep")
    @patch("weather.open_meteo_service.requests.get")
    def test_retries_http_429_with_jitter_when_retry_after_missing(
        self,
        mock_get,
        mock_sleep,
        mock_uniform,
    ):
        limited_response = Mock()
        limited_response.status_code = 429
        limited_response.headers = {}
        limited_response.raise_for_status.side_effect = requests.HTTPError(
            response=limited_response
        )
        successful_response = self.make_response(
            make_open_meteo_payload()
        )
        successful_response.raise_for_status.return_value = None
        mock_get.side_effect = [limited_response, successful_response]

        forecasts = fetch_hourly_forecasts([
            {"latitude": 0, "longitude": 0},
        ])

        self.assertEqual(len(forecasts), 1)
        mock_uniform.assert_called_once_with(0.0, 0.5)
        mock_sleep.assert_called_once_with(0.25)
        self.assertEqual(mock_get.call_count, 2)

    @patch("weather.open_meteo_service.random.uniform", return_value=0.1)
    @patch("weather.open_meteo_service.time.sleep")
    @patch("weather.open_meteo_service.requests.get")
    def test_stops_after_bounded_http_429_retries(
        self,
        mock_get,
        mock_sleep,
        mock_uniform,
    ):
        limited_response = Mock()
        limited_response.status_code = 429
        limited_response.headers = {}
        limited_response.raise_for_status.side_effect = requests.HTTPError(
            response=limited_response
        )
        mock_get.return_value = limited_response

        with self.assertRaisesRegex(OpenMeteoHTTPError, "429"):
            fetch_hourly_forecasts([
                {"latitude": 0, "longitude": 0},
            ])

        self.assertEqual(mock_get.call_count, 4)
        self.assertEqual(mock_sleep.call_count, 3)
        self.assertEqual(mock_uniform.call_count, 3)

    @patch("weather.open_meteo_service.time.sleep")
    @patch("weather.open_meteo_service.requests.get")
    def test_does_not_retry_permanent_http_error(self, mock_get, mock_sleep):
        error = requests.HTTPError(response=Mock(status_code=400))
        mock_get.side_effect = error

        with self.assertRaisesRegex(OpenMeteoHTTPError, "400"):
            fetch_hourly_forecasts([
                {"latitude": 0, "longitude": 0},
            ])

        self.assertEqual(mock_get.call_count, 1)
        mock_sleep.assert_not_called()

    @patch("weather.open_meteo_service.requests.get")
    def test_deduplicates_coordinates_and_maps_results_in_input_order(
        self,
        mock_get,
    ):
        payloads = [
            make_open_meteo_payload(
                latitude=1,
                longitude=11,
                wind_values=[10, 10],
            ),
            make_open_meteo_payload(
                latitude=2,
                longitude=22,
                wind_values=[20, 20],
            ),
        ]
        mock_get.return_value = self.make_response(payloads)

        forecasts = fetch_hourly_forecasts([
            {"latitude": 1.0000001, "longitude": 11.0000001},
            {"latitude": 2.0, "longitude": 22.0},
            {"latitude": 1.0000002, "longitude": 11.0000002},
        ])

        self.assertEqual(mock_get.call_count, 1)
        params = mock_get.call_args.kwargs["params"]
        self.assertEqual(params["latitude"], "1.000000,2.000000")
        self.assertEqual(params["longitude"], "11.000000,22.000000")
        self.assertEqual(len(forecasts), 3)
        self.assertEqual(
            [item["hourly"][0]["wind_speed_mph"] for item in forecasts],
            [10, 20, 10],
        )
        self.assertEqual(
            [(item["latitude"], item["longitude"]) for item in forecasts],
            [
                (1.0, 11.0),
                (2.0, 22.0),
                (1.0, 11.0),
            ],
        )

    @patch("weather.open_meteo_service.requests.get")
    def test_handles_invalid_json(self, mock_get):
        response = Mock()
        response.json.side_effect = ValueError("invalid JSON")
        mock_get.return_value = response

        with self.assertRaisesRegex(OpenMeteoResponseError, "invalid JSON"):
            fetch_hourly_forecasts([
                {"latitude": 0, "longitude": 0},
            ])

    @patch("weather.open_meteo_service.requests.get")
    def test_handles_api_error_response(self, mock_get):
        mock_get.return_value = self.make_response({
            "error": True,
            "reason": "invalid request",
        })

        with self.assertRaises(OpenMeteoAPIError):
            fetch_hourly_forecasts([
                {"latitude": 0, "longitude": 0},
            ])

    @patch("weather.open_meteo_service.requests.get")
    def test_rejects_malformed_hourly_response(self, mock_get):
        payload = make_open_meteo_payload()
        payload["hourly"]["rain"] = [0.1]
        mock_get.return_value = self.make_response(payload)

        with self.assertRaises(OpenMeteoResponseError):
            fetch_hourly_forecasts([
                {"latitude": 0, "longitude": 0},
            ])


class CheckpointServiceTests(SimpleTestCase):
    def setUp(self):
        self.route = make_route()
        self.departure_time = datetime(
            2026, 12, 17, 10, 0, tzinfo=timezone.utc
        )

    def test_generates_checkpoints_at_supported_intervals(self):
        expected_distances = {
            10: [0, 10, 20, 30],
            25: [0, 25, 30],
            50: [0, 30],
        }

        for interval, expected in expected_distances.items():
            with self.subTest(interval_miles=interval):
                checkpoints = generate_route_checkpoints(
                    self.route,
                    self.departure_time,
                    interval,
                )
                actual = [
                    round(item["distance_from_origin_miles"], 4)
                    for item in checkpoints
                ]
                self.assertEqual(actual, expected)

    def test_interpolates_coordinates_and_checkpoint_eta(self):
        checkpoints = generate_route_checkpoints(
            self.route,
            self.departure_time,
            10,
        )

        self.assertAlmostEqual(
            checkpoints[1]["longitude"],
            self.route["geometry"]["coordinates"][1][0] / 3,
            places=6,
        )
        self.assertAlmostEqual(checkpoints[1]["latitude"], 0)
        self.assertEqual(
            checkpoints[1]["estimated_arrival_utc"],
            "2026-12-17T10:20:00Z",
        )
        self.assertEqual(
            checkpoints[-1]["estimated_arrival_utc"],
            "2026-12-17T11:00:00Z",
        )

    def test_rejects_naive_departure_time_and_invalid_interval(self):
        with self.assertRaises(InvalidCheckpointRequestError):
            generate_route_checkpoints(
                self.route,
                "2026-12-17T10:00:00",
                10,
            )

        with self.assertRaises(InvalidCheckpointRequestError):
            generate_route_checkpoints(
                self.route,
                self.departure_time,
                15,
            )

    def test_matches_nearest_hourly_forecast(self):
        hourly = [
            {
                "time_utc": "2026-12-17T10:00:00Z",
                "forecast_offset_hours": 0,
                "wind_speed_mph": 10,
                "rain_inches_per_hour": 0.1,
                "precipitation_inches": 0.1,
                "snowfall_inches_per_hour": 0,
            },
            {
                "time_utc": "2026-12-17T11:00:00Z",
                "forecast_offset_hours": 1,
                "wind_speed_mph": 20,
                "rain_inches_per_hour": 0.2,
                "precipitation_inches": 0.2,
                "snowfall_inches_per_hour": 0,
            },
        ]

        result = match_forecast_to_eta(
            hourly,
            "2026-12-17T10:20:00Z",
        )

        self.assertEqual(result["status"], "available")
        self.assertEqual(result["forecast_time_utc"], "2026-12-17T10:00:00Z")
        self.assertEqual(result["wind_speed_mph"], 10)

    def test_preserves_partial_forecast_values(self):
        hourly = [{
            "time_utc": "2026-12-17T10:00:00Z",
            "forecast_offset_hours": 0,
            "wind_speed_mph": None,
            "rain_inches_per_hour": 0.1,
            "precipitation_inches": None,
            "snowfall_inches_per_hour": None,
        }]

        result = match_forecast_to_eta(
            hourly,
            "2026-12-17T10:00:00Z",
        )

        self.assertEqual(result["status"], "partial")
        self.assertIsNone(result["wind_speed_mph"])
        self.assertEqual(result["rain_inches_per_hour"], 0.1)

    def test_marks_eta_outside_forecast_window_unavailable(self):
        hourly = [{
            "time_utc": "2026-12-17T10:00:00Z",
            "forecast_offset_hours": 0,
            "wind_speed_mph": 10,
            "rain_inches_per_hour": 0.1,
            "precipitation_inches": 0.1,
            "snowfall_inches_per_hour": 0,
        }]

        result = match_forecast_to_eta(
            hourly,
            "2026-12-17T11:00:00Z",
        )

        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["reason"], "outside_forecast_window")
        self.assertIsNone(result["wind_speed_mph"])

    @patch("weather.checkpoint_service.fetch_hourly_forecasts")
    def test_maps_batched_forecasts_back_to_route_checkpoints(
        self, mock_fetch
    ):
        routes = [self.route, make_route("osrm:route-1")]
        mock_fetch.return_value = [
            {
                "missing_variables": [],
                "hourly": [{
                    "time_utc": "2026-12-17T10:00:00Z",
                    "forecast_offset_hours": 0,
                    "wind_speed_mph": index,
                    "rain_inches_per_hour": 0,
                    "precipitation_inches": 0,
                    "snowfall_inches_per_hour": 0,
                }],
            }
            for index in range(4)
        ]

        result = build_route_checkpoint_weather(
            routes,
            self.departure_time,
            50,
        )

        self.assertEqual(len(result["routes"]), 2)
        self.assertEqual(
            result["routes"][0]["checkpoints"][0]["weather_at_eta"][
                "wind_speed_mph"
            ],
            0,
        )
        self.assertEqual(
            result["routes"][1]["checkpoints"][0]["weather_at_eta"][
                "wind_speed_mph"
            ],
            2,
        )
        self.assertEqual(mock_fetch.call_count, 1)
        self.assertEqual(len(mock_fetch.call_args.args[0]), 4)


class WeatherEndpointTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        route = make_route()
        route["geometry"]["coordinates"] = [
            [0.0, 0.0],
            [route["geometry"]["coordinates"][1][0], 0.0],
        ]
        self.payload = {
            "routes": [route],
            "departure_time": "2026-12-17T10:00:00Z",
            "interval_miles": 50,
        }

    @patch("weather.checkpoint_service.fetch_hourly_forecasts")
    def test_route_weather_endpoint_is_wired(self, mock_fetch):
        mock_fetch.return_value = [
            {
                "missing_variables": [],
                "hourly": [{
                    "time_utc": "2026-12-17T10:00:00Z",
                    "forecast_offset_hours": 0,
                    "wind_speed_mph": 10,
                    "rain_inches_per_hour": 0.1,
                    "precipitation_inches": 0.1,
                    "snowfall_inches_per_hour": 0,
                }],
            },
            {
                "missing_variables": [],
                "hourly": [{
                    "time_utc": "2026-12-17T11:00:00Z",
                    "forecast_offset_hours": 1,
                    "wind_speed_mph": 12,
                    "rain_inches_per_hour": 0.1,
                    "precipitation_inches": 0.1,
                    "snowfall_inches_per_hour": 0,
                }],
            },
        ]

        response = self.client.post(
            "/api/weather/route-checkpoints/",
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {
            "status": "complete",
            "interval_miles": 50,
            "forecast_timezone": "UTC",
            "forecast_hours": 48,
            "routes": [{
                "route_id": "mapbox:route-1",
                "provider": "mapbox",
                "profile": "mapbox/driving",
                "checkpoints": [
                    {
                        "checkpoint_id": "mapbox:route-1:checkpoint-0",
                        "distance_from_origin_meters": 0.0,
                        "distance_from_origin_miles": 0.0,
                        "latitude": 0.0,
                        "longitude": 0.0,
                        "estimated_arrival_utc": "2026-12-17T10:00:00Z",
                        "hourly_forecast": [{
                            "time_utc": "2026-12-17T10:00:00Z",
                            "forecast_offset_hours": 0,
                            "wind_speed_mph": 10,
                            "rain_inches_per_hour": 0.1,
                            "precipitation_inches": 0.1,
                            "snowfall_inches_per_hour": 0,
                        }],
                        "weather_at_eta": {
                            "wind_speed_mph": 10,
                            "rain_inches_per_hour": 0.1,
                            "precipitation_inches": 0.1,
                            "snowfall_inches_per_hour": 0,
                            "status": "available",
                            "forecast_time_utc": "2026-12-17T10:00:00Z",
                            "forecast_offset_hours": 0,
                        },
                        "weather_missing_variables": [],
                    },
                    {
                        "checkpoint_id": "mapbox:route-1:checkpoint-1",
                        "distance_from_origin_meters": (
                            self.payload["routes"][0]["distance_meters"]
                        ),
                        "distance_from_origin_miles": 30.0,
                        "latitude": 0.0,
                        "longitude": (
                            self.payload["routes"][0]["geometry"][
                                "coordinates"
                            ][1][0]
                        ),
                        "estimated_arrival_utc": "2026-12-17T11:00:00Z",
                        "hourly_forecast": [{
                            "time_utc": "2026-12-17T11:00:00Z",
                            "forecast_offset_hours": 1,
                            "wind_speed_mph": 12,
                            "rain_inches_per_hour": 0.1,
                            "precipitation_inches": 0.1,
                            "snowfall_inches_per_hour": 0,
                        }],
                        "weather_at_eta": {
                            "wind_speed_mph": 12,
                            "rain_inches_per_hour": 0.1,
                            "precipitation_inches": 0.1,
                            "snowfall_inches_per_hour": 0,
                            "status": "available",
                            "forecast_time_utc": "2026-12-17T11:00:00Z",
                            "forecast_offset_hours": 1,
                        },
                        "weather_missing_variables": [],
                    },
                ],
            }],
        })

    @patch("weather.checkpoint_service.fetch_hourly_forecasts")
    def test_endpoint_rejects_unsupported_interval(self, mock_fetch):
        self.payload["interval_miles"] = 15

        response = self.client.post(
            "/api/weather/route-checkpoints/",
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        mock_fetch.assert_not_called()

    def make_weather_result(self, routes, checkpoint_weather):
        route_results = []
        for route, weather_records in zip(routes, checkpoint_weather):
            miles = route["distance_meters"] / _METERS_PER_MILE
            interval = 10
            distances = [0.0]
            next_distance = interval
            while next_distance < miles:
                distances.append(float(next_distance))
                next_distance += interval
            if not math.isclose(distances[-1], miles, abs_tol=0.01):
                distances.append(miles)
            else:
                distances[-1] = miles

            checkpoints = []
            for index, distance in enumerate(distances):
                weather = weather_records[index]
                checkpoints.append({
                    "checkpoint_id": "{}:checkpoint-{}".format(
                        route["route_id"], index
                    ),
                    "distance_from_origin_miles": distance,
                    "estimated_arrival_utc": "2026-12-17T10:00:00Z",
                    "weather_at_eta": {
                        "wind_speed_mph": weather.get("wind"),
                        "rain_inches_per_hour": weather.get("rain"),
                        "snowfall_inches_per_hour": weather.get("snow"),
                        "status": (
                            "unavailable"
                            if all(
                                weather.get(field) is None
                                for field in ("wind", "rain", "snow")
                            )
                            else "available"
                        ),
                    },
                })

            route_results.append({
                "route_id": route["route_id"],
                "provider": route.get("provider"),
                "profile": route.get("profile"),
                "checkpoints": checkpoints,
            })

        return {
            "status": "complete",
            "interval_miles": 10,
            "forecast_timezone": "UTC",
            "forecast_hours": 48,
            "routes": route_results,
        }

    @patch("weather.views.build_route_checkpoint_weather")
    def test_route_risk_classifies_weather_and_aggregates_all_categories(
        self,
        mock_build_weather,
    ):
        route = make_route("mapbox:route-risk-60", distance_miles=60)
        route["geometry"]["coordinates"] = [
            [0.0, 0.0],
            [route["geometry"]["coordinates"][1][0], 0.0],
        ]
        self.payload["routes"] = [route]
        self.payload["interval_miles"] = 10
        self.payload["load_weight"] = 0
        mock_build_weather.return_value = self.make_weather_result(
            [route],
            [[
                {"wind": 0, "rain": 0, "snow": 0},
                {"wind": 25, "rain": 0, "snow": 0},
                {"wind": 0, "rain": 0.25, "snow": 0},
                {"wind": 0, "rain": 0, "snow": 2},
                {"wind": 55, "rain": 0, "snow": 0},
                {"wind": None, "rain": None, "snow": None},
                {"wind": 55, "rain": 0, "snow": 0},
            ]],
        )

        response = self.client.post(
            "/api/weather/route-risk/",
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        route_result = response.data["routes"][0]
        self.assertEqual(
            [
                checkpoint["risk"]["overall_risk"]
                for checkpoint in route_result["checkpoints"]
            ],
            [
                "Low",
                "Moderate",
                "High",
                "Severe",
                "No Travel",
                "Unknown",
                "No Travel",
            ],
        )
        self.assertEqual(
            route_result["checkpoints"][1]["risk"]["individual_risks"],
            {"wind": "Moderate", "rain": "Low", "snow": "Low"},
        )
        self.assertEqual(
            route_result["checkpoints"][2]["risk"]["individual_risks"][
                "rain"
            ],
            "High",
        )
        self.assertEqual(
            route_result["checkpoints"][3]["risk"]["individual_risks"][
                "snow"
            ],
            "Severe",
        )
        self.assertEqual(
            route_result["checkpoints"][5]["risk"]["individual_risks"],
            {"wind": "Unknown", "rain": "Unknown", "snow": "Unknown"},
        )
        summary = route_result["risk_summary"]
        self.assertEqual(summary["total_route_miles"], 60)
        self.assertEqual(
            summary["risk_miles"],
            {
                "Low": 10,
                "Moderate": 10,
                "High": 10,
                "Severe": 10,
                "No Travel": 10,
                "Unknown": 10,
            },
        )
        self.assertEqual(sum(summary["risk_miles"].values()), 60)
        self.assertEqual(summary["known_weather_miles"], 50)
        self.assertEqual(summary["unknown_weather_miles"], 10)
        self.assertEqual(summary["average_risk_score"], 2)

    @patch("weather.views.build_route_checkpoint_weather")
    def test_route_risk_applies_load_dependent_wind_rules(
        self,
        mock_build_weather,
    ):
        route = make_route("mapbox:heavy-load", distance_miles=20)
        route["geometry"]["coordinates"] = [
            [0.0, 0.0],
            [route["geometry"]["coordinates"][1][0], 0.0],
        ]
        self.payload["routes"] = [route]
        self.payload["interval_miles"] = 10
        self.payload["load_weight"] = 45001
        mock_build_weather.return_value = self.make_weather_result(
            [route],
            [[
                {"wind": 36, "rain": 0, "snow": 0},
                {"wind": 46, "rain": 0, "snow": 0},
                {"wind": 0, "rain": 0, "snow": 0},
            ]],
        )

        response = self.client.post(
            "/api/weather/route-risk/",
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        checkpoints = response.data["routes"][0]["checkpoints"]
        self.assertEqual(checkpoints[0]["risk"]["overall_risk"], "Severe")
        self.assertEqual(checkpoints[1]["risk"]["overall_risk"], "No Travel")
        self.assertEqual(checkpoints[0]["risk"]["risk_score"], 3)

    @patch("weather.views.build_route_checkpoint_weather")
    def test_route_risk_summaries_are_independent_per_candidate(
        self,
        mock_build_weather,
    ):
        low_route = make_route("mapbox:low", distance_miles=30)
        high_route = make_route("osrm:high", distance_miles=20)
        for route in (low_route, high_route):
            route["geometry"]["coordinates"] = [
                [0.0, 0.0],
                [route["geometry"]["coordinates"][1][0], 0.0],
            ]
        self.payload["routes"] = [low_route, high_route]
        self.payload["interval_miles"] = 10
        self.payload["load_weight"] = 0
        mock_build_weather.return_value = self.make_weather_result(
            [low_route, high_route],
            [
                [
                    {"wind": 0, "rain": 0, "snow": 0},
                    {"wind": 0, "rain": 0, "snow": 0},
                    {"wind": 0, "rain": 0, "snow": 0},
                    {"wind": 55, "rain": 0, "snow": 0},
                ],
                [
                    {"wind": 0, "rain": 0.25, "snow": 0},
                    {"wind": 0, "rain": 0.25, "snow": 0},
                    {"wind": 0, "rain": 0.25, "snow": 0},
                ],
            ],
        )

        response = self.client.post(
            "/api/weather/route-risk/",
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        low_summary, high_summary = [
            route["risk_summary"] for route in response.data["routes"]
        ]
        self.assertEqual(low_summary["total_route_miles"], 30)
        self.assertEqual(low_summary["risk_miles"]["Low"], 30)
        self.assertEqual(low_summary["risk_miles"]["No Travel"], 0)
        self.assertEqual(high_summary["total_route_miles"], 20)
        self.assertEqual(high_summary["risk_miles"]["High"], 20)
        self.assertEqual(high_summary["risk_miles"]["Low"], 0)
        self.assertNotEqual(
            low_summary["average_risk_score"],
            high_summary["average_risk_score"],
        )

    @patch("weather.views.build_route_checkpoint_weather")
    def test_route_risk_average_is_null_when_all_weather_is_unknown(
        self,
        mock_build_weather,
    ):
        route = make_route("mapbox:unknown", distance_miles=10)
        route["geometry"]["coordinates"] = [
            [0.0, 0.0],
            [route["geometry"]["coordinates"][1][0], 0.0],
        ]
        self.payload["routes"] = [route]
        self.payload["interval_miles"] = 10
        self.payload["load_weight"] = 0
        mock_build_weather.return_value = self.make_weather_result(
            [route],
            [[
                {"wind": None, "rain": None, "snow": None},
                {"wind": None, "rain": None, "snow": None},
            ]],
        )

        response = self.client.post(
            "/api/weather/route-risk/",
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        summary = response.data["routes"][0]["risk_summary"]
        self.assertEqual(summary["risk_miles"]["Unknown"], 10)
        self.assertEqual(summary["known_weather_miles"], 0)
        self.assertIsNone(summary["average_risk_score"])

    @patch("weather.views.build_route_checkpoint_weather")
    def test_route_risk_requires_valid_load_weight(
        self,
        mock_build_weather,
    ):
        invalid_weights = ("missing", None, True, "45000", -1)
        for invalid_weight in invalid_weights:
            with self.subTest(load_weight=invalid_weight):
                payload = dict(self.payload)
                if invalid_weight == "missing":
                    payload.pop("load_weight", None)
                else:
                    payload["load_weight"] = invalid_weight

                response = self.client.post(
                    "/api/weather/route-risk/",
                    payload,
                    format="json",
                )

                self.assertEqual(response.status_code, 400)
        mock_build_weather.assert_not_called()

        payload = dict(self.payload)
        payload["load_weight"] = float("inf")
        serializer = WeatherRouteRiskRequestSerializer(data=payload)
        self.assertFalse(serializer.is_valid())

    @patch("weather.views.build_route_checkpoint_weather")
    def test_route_risk_returns_sanitized_error_for_invariant_failures(
        self,
        mock_build_weather,
    ):
        self.payload["load_weight"] = 0
        failures = (
            {
                "status": "complete",
                "routes": [],
            },
            {
                "status": "complete",
                "routes": [{
                    "checkpoints": [{
                        "distance_from_origin_miles": 0,
                        "weather_at_eta": {},
                    }],
                }],
            },
        )

        for invalid_result in failures:
            with self.subTest(weather_result=invalid_result):
                mock_build_weather.return_value = invalid_result
                response = self.client.post(
                    "/api/weather/route-risk/",
                    self.payload,
                    format="json",
                )

                self.assertEqual(response.status_code, 502)
                self.assertEqual(response.data, {
                    "error": {
                        "type": "RouteRiskCalculationError",
                        "message": (
                            "Unable to calculate risk for the supplied routes."
                        ),
                    }
                })


class HourlyRiskServiceTests(SimpleTestCase):
    def make_record(
        self,
        timestamp,
        wind=None,
        rain=None,
        snow=None,
    ):
        return {
            "time_utc": timestamp,
            "forecast_offset_hours": -1,
            "wind_speed_mph": wind,
            "rain_inches_per_hour": rain,
            "precipitation_inches": None,
            "snowfall_inches_per_hour": snow,
        }

    def test_applies_load_rules_unknown_values_and_shared_offsets(self):
        checkpoint = {
            "hourly_forecast": [
                self.make_record("2026-12-17T10:00:00Z", wind=36),
                self.make_record("2026-12-17T11:00:00Z", wind=46),
                self.make_record("2026-12-17T12:00:00Z", rain=0.3),
                self.make_record("2026-12-17T13:00:00Z", snow=2.5),
                self.make_record("2026-12-17T14:00:00Z"),
                self.make_record("2026-12-19T10:00:00Z"),
                self.make_record("2026-12-19T11:00:00Z"),
            ],
        }
        result = {
            "routes": [{"checkpoints": [checkpoint]}],
            "forecast_timezone": "UTC",
            "forecast_hours": 48,
        }

        apply_hourly_risk(result, load_weight=45001)

        self.assertEqual(result["forecast_start_utc"], "2026-12-17T10:00:00Z")
        self.assertEqual(
            result["forecast_reference"],
            "first_returned_utc_forecast_timestamp",
        )
        hourly = checkpoint["hourly_risk_forecast"]
        self.assertEqual(
            [record["forecast_offset_hours"] for record in hourly],
            list(range(49)),
        )
        self.assertEqual(
            [
                hourly[offset]["risk"]["overall_risk"]
                for offset in (0, 1, 2, 3, 4, 48)
            ],
            ["Severe", "No Travel", "High", "Severe", "Unknown", "Unknown"],
        )
        self.assertEqual(
            hourly[0]["risk"]["individual_risks"],
            {"wind": "Severe", "rain": "Unknown", "snow": "Unknown"},
        )
        self.assertEqual(
            hourly[4]["risk"]["individual_risks"],
            {"wind": "Unknown", "rain": "Unknown", "snow": "Unknown"},
        )
        self.assertNotIn("hourly_forecast", checkpoint)

    def test_uses_earliest_timestamp_for_all_checkpoints(self):
        later_checkpoint = {
            "hourly_forecast": [
                self.make_record("2026-12-17T11:00:00Z", wind=10),
            ],
        }
        earlier_checkpoint = {
            "hourly_forecast": [
                self.make_record("2026-12-17T10:00:00Z", wind=10),
            ],
        }
        result = {
            "routes": [{
                "checkpoints": [later_checkpoint, earlier_checkpoint],
            }],
        }

        apply_hourly_risk(result, load_weight=0)

        self.assertEqual(result["forecast_start_utc"], "2026-12-17T10:00:00Z")
        self.assertEqual(
            len(later_checkpoint["hourly_risk_forecast"]),
            49,
        )
        self.assertEqual(
            later_checkpoint["hourly_risk_forecast"][0]["time_utc"],
            "2026-12-17T10:00:00Z",
        )
        self.assertEqual(
            later_checkpoint["hourly_risk_forecast"][0]["forecast_status"],
            "unavailable",
        )
        self.assertEqual(
            later_checkpoint["hourly_risk_forecast"][0]["risk"][
                "overall_risk"
            ],
            "Unknown",
        )
        self.assertEqual(
            later_checkpoint["hourly_risk_forecast"][0][
                "forecast_offset_hours"
            ],
            0,
        )
        self.assertEqual(
            earlier_checkpoint["hourly_risk_forecast"][0][
                "forecast_offset_hours"
            ],
            0,
        )
        self.assertEqual(
            later_checkpoint["hourly_risk_forecast"][1][
                "forecast_offset_hours"
            ],
            1,
        )

    def test_rejects_malformed_timestamps(self):
        result = {
            "routes": [{
                "checkpoints": [{
                    "hourly_forecast": [
                        self.make_record("not-a-timestamp", wind=10),
                    ],
                }],
            }],
        }

        with self.assertRaises(ValueError):
            apply_hourly_risk(result, load_weight=0)


class HourlyRiskEndpointTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.route = make_route(
            "mapbox:hourly-risk",
            distance_miles=30,
            duration=3600,
        )
        self.route["geometry"]["coordinates"] = [
            [0.0, 0.0],
            [self.route["geometry"]["coordinates"][1][0], 0.0],
        ]
        self.payload = {
            "routes": [self.route],
            "departure_time": "2026-12-17T10:00:00Z",
            "interval_miles": 50,
            "load_weight": 45001,
        }

    def make_forecast_records(self):
        records = []
        start = datetime(2026, 12, 17, 10, tzinfo=timezone.utc)
        for offset in range(49):
            timestamp = start + timedelta(hours=offset)
            if offset == 0:
                wind, rain, snow = 36, None, None
            elif offset == 1:
                wind, rain, snow = 46, None, None
            elif offset == 2:
                wind, rain, snow = None, 0.3, None
            elif offset == 3:
                wind, rain, snow = None, None, 2.5
            elif offset == 48:
                wind, rain, snow = None, None, None
            else:
                wind, rain, snow = 10, 0, 0
            records.append({
                "time_utc": timestamp.isoformat().replace("+00:00", "Z"),
                "forecast_offset_hours": offset,
                "wind_speed_mph": wind,
                "rain_inches_per_hour": rain,
                "precipitation_inches": None,
                "snowfall_inches_per_hour": snow,
            })
        return records

    @patch("weather.checkpoint_service.fetch_hourly_forecasts")
    def test_endpoint_integration_returns_hourly_risk_at_checkpoints(
        self,
        mock_fetch,
    ):
        hourly = self.make_forecast_records()
        mock_fetch.return_value = [
            {
                "missing_variables": [],
                "hourly": hourly,
            },
            {
                "missing_variables": [],
                "hourly": hourly,
            },
        ]

        response = self.client.post(
            "/api/weather/route-hourly-risk/",
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["forecast_start_utc"], (
            "2026-12-17T10:00:00Z"
        ))
        self.assertEqual(
            response.data["forecast_reference"],
            "first_returned_utc_forecast_timestamp",
        )
        self.assertEqual(response.data["forecast_hours"], 48)
        self.assertEqual(response.data["load_weight"], 45001)
        self.assertNotIn("hourly_forecast", response.data["routes"][0][
            "checkpoints"
        ][0])

        checkpoint = response.data["routes"][0]["checkpoints"][0]
        hourly_risk = checkpoint["hourly_risk_forecast"]
        self.assertEqual(len(hourly_risk), 49)
        self.assertEqual(hourly_risk[0]["forecast_offset_hours"], 0)
        self.assertEqual(hourly_risk[48]["forecast_offset_hours"], 48)
        self.assertEqual(hourly_risk[0]["time_utc"], "2026-12-17T10:00:00Z")
        self.assertEqual(hourly_risk[0]["risk"]["overall_risk"], "Severe")
        self.assertEqual(hourly_risk[1]["risk"]["overall_risk"], "No Travel")
        self.assertEqual(hourly_risk[2]["risk"]["overall_risk"], "High")
        self.assertEqual(hourly_risk[3]["risk"]["overall_risk"], "Severe")
        self.assertEqual(hourly_risk[48]["risk"]["overall_risk"], "Unknown")
        mock_fetch.assert_called_once()

    @patch("weather.views.build_route_checkpoint_weather")
    def test_invalid_load_weight_is_rejected_before_weather_request(
        self,
        mock_build_weather,
    ):
        for invalid_weight in (None, True, "45000", -1):
            with self.subTest(load_weight=invalid_weight):
                payload = dict(self.payload, load_weight=invalid_weight)
                response = self.client.post(
                    "/api/weather/route-hourly-risk/",
                    payload,
                    format="json",
                )
                self.assertEqual(response.status_code, 400)
        serializer = WeatherRouteRiskRequestSerializer(
            data=dict(self.payload, load_weight=float("inf"))
        )
        self.assertFalse(serializer.is_valid())
        mock_build_weather.assert_not_called()

    @patch("weather.views.build_route_checkpoint_weather")
    def test_provider_timeout_returns_gateway_timeout(
        self,
        mock_build_weather,
    ):
        mock_build_weather.side_effect = OpenMeteoTimeoutError(
            "Open-Meteo forecast request timed out."
        )

        response = self.client.post(
            "/api/weather/route-hourly-risk/",
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, 504)
        self.assertEqual(
            response.data["error"]["type"],
            "OpenMeteoTimeoutError",
        )
