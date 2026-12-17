from unittest.mock import Mock, patch

import requests
from django.test import SimpleTestCase
from rest_framework.test import APIClient

from .mapbox_service import (
    InvalidCoordinatesError,
    MapboxAPIError,
    MapboxConfigurationError,
    MapboxRequestError,
    MapboxResponseError,
    get_routes,
)
from .osrm_service import (
    InvalidOSRMCoordinatesError,
    OSRMAPIError,
    OSRMRequestError,
    OSRMResponseError,
    get_routes as get_osrm_routes,
)
from .candidate_service import collect_route_candidates
from .geocoding_service import (
    GeocodingConfigurationError,
    GeocodingRequestError,
    GeocodingResponseError,
    GeocodingTimeoutError,
    search_places,
)
from .route_diversity import deduplicate_candidates, route_overlap_ratio
from .route_types import (
    RouteCandidateValidationError,
    normalize_route_candidate,
)
from .recommendation_service import recommend_routes


def make_route(distance=1609.344, duration=120, route_id=None, summary=None):
    route = {
        "distance": distance,
        "duration": duration,
        "geometry": {
            "type": "LineString",
            "coordinates": [[-122.4, 37.7], [-121.9, 37.3]],
        },
        "legs": [{"summary": "Oakland to San Jose"}],
    }
    if route_id is not None:
        route["id"] = route_id
    if summary is not None:
        route["summary"] = summary
    return route


class MapboxServiceTests(SimpleTestCase):
    def setUp(self):
        self.origin_latitude = 37.7
        self.origin_longitude = -122.4
        self.destination_latitude = 37.3
        self.destination_longitude = -121.9

    def make_response(self, routes):
        response = Mock()
        response.json.return_value = {"code": "Ok", "routes": routes}
        return response

    @patch("routing.mapbox_service.load_dotenv")
    @patch("routing.mapbox_service.os.getenv", return_value="unit-test-token")
    @patch("routing.mapbox_service.requests.get")
    def test_requests_geojson_routes_and_parses_response(
        self, mock_get, _mock_getenv, mock_load_dotenv
    ):
        mock_get.return_value = self.make_response([
            make_route(route_id="provider-route-1", summary="Route summary"),
            make_route(distance=3218.688, duration=240),
            make_route(),
            make_route(),
        ])

        routes = get_routes(
            self.origin_latitude,
            self.origin_longitude,
            self.destination_latitude,
            self.destination_longitude,
        )

        self.assertEqual(len(routes), 3)
        self.assertEqual(routes[0]["route_id"], "provider-route-1")
        self.assertEqual(routes[0]["distance_meters"], 1609.344)
        self.assertEqual(routes[0]["distance_miles"], 1)
        self.assertEqual(routes[0]["duration_seconds"], 120)
        self.assertEqual(routes[0]["duration_minutes"], 2)
        self.assertEqual(
            routes[0]["geometry_coordinates"],
            [[-122.4, 37.7], [-121.9, 37.3]],
        )
        self.assertEqual(routes[0]["summary"], "Route summary")
        self.assertEqual(routes[1]["route_id"], "route-2")
        self.assertEqual(routes[1]["summary"], "Oakland to San Jose")

        request_args, request_kwargs = mock_get.call_args
        url = request_args[0]
        self.assertEqual(
            url,
            "https://api.mapbox.com/directions/v5/mapbox/driving/"
            "-122.4,37.7;-121.9,37.3",
        )
        self.assertEqual(request_kwargs["params"]["alternatives"], "true")
        self.assertEqual(request_kwargs["params"]["geometries"], "geojson")
        self.assertEqual(request_kwargs["params"]["overview"], "full")
        self.assertEqual(
            request_kwargs["params"]["access_token"],
            "unit-test-token",
        )
        mock_load_dotenv.assert_called_once()

    @patch("routing.mapbox_service.load_dotenv")
    @patch("routing.mapbox_service.os.getenv", return_value="unit-test-token")
    @patch("routing.mapbox_service.requests.get")
    def test_returns_fewer_routes_without_fabricating(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        mock_get.return_value = self.make_response([make_route()])

        routes = get_routes(
            self.origin_latitude,
            self.origin_longitude,
            self.destination_latitude,
            self.destination_longitude,
        )

        self.assertEqual(len(routes), 1)

    @patch("routing.mapbox_service.requests.get")
    def test_rejects_invalid_coordinates(self, mock_get):
        invalid_coordinates = [
            ("origin_latitude", 90.01),
            ("origin_longitude", -180.01),
            ("destination_latitude", float("nan")),
            ("destination_longitude", float("inf")),
            ("origin_latitude", "37.7"),
            ("destination_longitude", True),
        ]

        for field_name, invalid_value in invalid_coordinates:
            coordinates = {
                "origin_latitude": self.origin_latitude,
                "origin_longitude": self.origin_longitude,
                "destination_latitude": self.destination_latitude,
                "destination_longitude": self.destination_longitude,
            }
            coordinates[field_name] = invalid_value
            with self.subTest(field=field_name, value=invalid_value):
                with self.assertRaises(InvalidCoordinatesError):
                    get_routes(**coordinates)

        mock_get.assert_not_called()

    @patch("routing.mapbox_service.load_dotenv")
    @patch("routing.mapbox_service.os.getenv", return_value=None)
    @patch("routing.mapbox_service.requests.get")
    def test_missing_token_raises_configuration_error(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        with self.assertRaises(MapboxConfigurationError):
            get_routes(
                self.origin_latitude,
                self.origin_longitude,
                self.destination_latitude,
                self.destination_longitude,
            )

        mock_get.assert_not_called()

    @patch("routing.mapbox_service.load_dotenv")
    @patch("routing.mapbox_service.os.getenv", return_value="unit-test-token")
    @patch("routing.mapbox_service.requests.get")
    def test_timeout_error_does_not_expose_token(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        mock_get.side_effect = requests.Timeout(
            "request failed with access_token=unit-test-token"
        )

        with self.assertRaises(MapboxRequestError) as error:
            get_routes(
                self.origin_latitude,
                self.origin_longitude,
                self.destination_latitude,
                self.destination_longitude,
            )

        self.assertNotIn("unit-test-token", str(error.exception))

    @patch("routing.mapbox_service.load_dotenv")
    @patch("routing.mapbox_service.os.getenv", return_value="unit-test-token")
    @patch("routing.mapbox_service.requests.get")
    def test_http_error_is_sanitized(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        http_error = requests.HTTPError(
            "request failed with access_token=unit-test-token"
        )
        http_error.response = Mock(status_code=401)
        mock_get.side_effect = http_error

        with self.assertRaises(MapboxRequestError) as error:
            get_routes(
                self.origin_latitude,
                self.origin_longitude,
                self.destination_latitude,
                self.destination_longitude,
            )

        self.assertEqual(
            str(error.exception),
            "Mapbox Directions returned HTTP status 401.",
        )
        self.assertNotIn("unit-test-token", str(error.exception))

    @patch("routing.mapbox_service.load_dotenv")
    @patch("routing.mapbox_service.os.getenv", return_value="unit-test-token")
    @patch("routing.mapbox_service.requests.get")
    def test_invalid_json_raises_response_error(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        response = Mock()
        response.json.side_effect = ValueError("invalid JSON")
        mock_get.return_value = response

        with self.assertRaises(MapboxResponseError):
            get_routes(
                self.origin_latitude,
                self.origin_longitude,
                self.destination_latitude,
                self.destination_longitude,
            )

    @patch("routing.mapbox_service.load_dotenv")
    @patch("routing.mapbox_service.os.getenv", return_value="unit-test-token")
    @patch("routing.mapbox_service.requests.get")
    def test_mapbox_api_error_is_reported_without_response_details(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        response = Mock()
        response.json.return_value = {
            "code": "NoRoute",
            "message": "token=unit-test-token",
        }
        mock_get.return_value = response

        with self.assertRaises(MapboxAPIError) as error:
            get_routes(
                self.origin_latitude,
                self.origin_longitude,
                self.destination_latitude,
                self.destination_longitude,
            )

        self.assertNotIn("unit-test-token", str(error.exception))

    @patch("routing.mapbox_service.load_dotenv")
    @patch("routing.mapbox_service.os.getenv", return_value="unit-test-token")
    @patch("routing.mapbox_service.requests.get")
    def test_malformed_route_response_is_rejected(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        mock_get.return_value = self.make_response([
            {"distance": 1000, "duration": 60}
        ])

        with self.assertRaises(MapboxResponseError):
            get_routes(
                self.origin_latitude,
                self.origin_longitude,
                self.destination_latitude,
                self.destination_longitude,
            )


def make_osrm_route(distance=1609.344, duration=120, summary=""):
    return {
        "distance": distance,
        "duration": duration,
        "geometry": {
            "type": "LineString",
            "coordinates": [[80.2707, 13.0827], [77.5946, 12.9716]],
        },
        "legs": [{"summary": summary}],
    }


class OSRMServiceTests(SimpleTestCase):
    def setUp(self):
        self.origin_latitude = 13.0827
        self.origin_longitude = 80.2707
        self.destination_latitude = 12.9716
        self.destination_longitude = 77.5946

    def make_response(self, routes, code="Ok"):
        response = Mock()
        response.json.return_value = {"code": code, "routes": routes}
        return response

    @patch("routing.osrm_service.requests.get")
    def test_requests_and_normalizes_routes(self, mock_get):
        mock_get.return_value = self.make_response([
            make_osrm_route(summary="Chennai to Bengaluru"),
            make_osrm_route(distance=3218.688, duration=240),
        ])

        routes = get_osrm_routes(
            self.origin_latitude,
            self.origin_longitude,
            self.destination_latitude,
            self.destination_longitude,
        )

        self.assertEqual(len(routes), 2)
        self.assertEqual(
            routes[0],
            {
                "route_id": "route-1",
                "distance_meters": 1609.344,
                "distance_miles": 1,
                "duration_seconds": 120,
                "duration_minutes": 2,
                "geometry_coordinates": [
                    [80.2707, 13.0827],
                    [77.5946, 12.9716],
                ],
                "summary": "Chennai to Bengaluru",
            },
        )
        self.assertEqual(routes[1]["route_id"], "route-2")
        self.assertIsNone(routes[1]["summary"])

        request_args, request_kwargs = mock_get.call_args
        self.assertEqual(
            request_args[0],
            "https://router.project-osrm.org/route/v1/driving/"
            "80.2707,13.0827;77.5946,12.9716",
        )
        self.assertEqual(request_kwargs["params"]["alternatives"], 2)
        self.assertEqual(request_kwargs["params"]["geometries"], "geojson")
        self.assertEqual(request_kwargs["params"]["overview"], "full")
        self.assertEqual(request_kwargs["timeout"], 10)

    @patch("routing.osrm_service.requests.get")
    def test_returns_only_routes_received_from_osrm(self, mock_get):
        mock_get.return_value = self.make_response([make_osrm_route()])

        routes = get_osrm_routes(
            self.origin_latitude,
            self.origin_longitude,
            self.destination_latitude,
            self.destination_longitude,
        )

        self.assertEqual(len(routes), 1)

    @patch("routing.osrm_service.requests.get")
    def test_rejects_invalid_coordinates_without_request(self, mock_get):
        invalid_coordinates = [
            ("origin_latitude", 90.01),
            ("origin_longitude", -180.01),
            ("destination_latitude", float("nan")),
            ("destination_longitude", float("inf")),
            ("origin_latitude", "13.0827"),
            ("destination_longitude", True),
        ]

        for field_name, invalid_value in invalid_coordinates:
            coordinates = {
                "origin_latitude": self.origin_latitude,
                "origin_longitude": self.origin_longitude,
                "destination_latitude": self.destination_latitude,
                "destination_longitude": self.destination_longitude,
            }
            coordinates[field_name] = invalid_value
            with self.subTest(field=field_name, value=invalid_value):
                with self.assertRaises(InvalidOSRMCoordinatesError):
                    get_osrm_routes(**coordinates)

        mock_get.assert_not_called()

    @patch("routing.osrm_service.requests.get")
    def test_timeout_is_reported(self, mock_get):
        mock_get.side_effect = requests.Timeout("request timed out")

        with self.assertRaisesRegex(OSRMRequestError, "timed out"):
            get_osrm_routes(
                self.origin_latitude,
                self.origin_longitude,
                self.destination_latitude,
                self.destination_longitude,
            )

    @patch("routing.osrm_service.requests.get")
    def test_http_error_is_reported(self, mock_get):
        http_error = requests.HTTPError("HTTP failure")
        http_error.response = Mock(status_code=503)
        mock_get.side_effect = http_error

        with self.assertRaisesRegex(OSRMRequestError, "503"):
            get_osrm_routes(
                self.origin_latitude,
                self.origin_longitude,
                self.destination_latitude,
                self.destination_longitude,
            )

    @patch("routing.osrm_service.requests.get")
    def test_invalid_json_is_reported(self, mock_get):
        response = Mock()
        response.json.side_effect = ValueError("invalid JSON")
        mock_get.return_value = response

        with self.assertRaisesRegex(OSRMResponseError, "invalid JSON"):
            get_osrm_routes(
                self.origin_latitude,
                self.origin_longitude,
                self.destination_latitude,
                self.destination_longitude,
            )

    @patch("routing.osrm_service.requests.get")
    def test_osrm_api_errors_are_reported(self, mock_get):
        for code, expected_message in (
            ("NoRoute", "could not find a route"),
            ("InvalidQuery", "reported an error"),
        ):
            mock_get.return_value = self.make_response([], code=code)
            with self.subTest(code=code):
                with self.assertRaisesRegex(OSRMAPIError, expected_message):
                    get_osrm_routes(
                        self.origin_latitude,
                        self.origin_longitude,
                        self.destination_latitude,
                        self.destination_longitude,
                    )

    @patch("routing.osrm_service.requests.get")
    def test_malformed_route_is_reported(self, mock_get):
        mock_get.return_value = self.make_response([
            {"distance": 1000, "duration": 60}
        ])

        with self.assertRaises(OSRMResponseError):
            get_osrm_routes(
                self.origin_latitude,
                self.origin_longitude,
                self.destination_latitude,
                self.destination_longitude,
            )


def make_candidate_route(route_id, coordinates, distance=10000, duration=900):
    return {
        "route_id": route_id,
        "distance_meters": distance,
        "duration_seconds": duration,
        "geometry_coordinates": coordinates,
        "summary": None,
    }


def make_geometry(coordinates):
    return {"type": "LineString", "coordinates": coordinates}


class RouteCandidateTests(SimpleTestCase):
    def setUp(self):
        self.first_corridor = [[0, 0], [0.01, 0], [0.02, 0]]
        self.northern_corridor = [[0, 0], [0.01, 0.01], [0.02, 0]]
        self.southern_corridor = [[0, 0], [0.01, -0.01], [0.02, 0]]

    def test_normalizes_candidate_and_namespaces_provider_id(self):
        candidate = normalize_route_candidate(
            "osrm",
            "driving",
            make_candidate_route("route-1", self.first_corridor),
        )

        self.assertEqual(candidate["route_id"], "osrm:route-1")
        self.assertEqual(candidate["provider"], "osrm")
        self.assertEqual(candidate["provider_route_id"], "route-1")
        self.assertEqual(candidate["profile"], "driving")
        self.assertEqual(candidate["distance_meters"], 10000)
        self.assertEqual(candidate["duration_seconds"], 900)
        self.assertEqual(
            candidate["geometry"],
            make_geometry(self.first_corridor),
        )

    def test_rejects_invalid_candidate(self):
        invalid_route = make_candidate_route("route-1", self.first_corridor)
        invalid_route["duration_seconds"] = float("nan")

        with self.assertRaises(RouteCandidateValidationError):
            normalize_route_candidate("mapbox", "mapbox/driving", invalid_route)

    def test_overlap_score_identifies_same_and_separate_corridors(self):
        base_geometry = make_geometry(self.first_corridor)
        nearby_geometry = make_geometry([
            [0, 0.0001],
            [0.01, 0.0001],
            [0.02, 0.0001],
        ])
        separate_geometry = make_geometry(self.northern_corridor)

        self.assertEqual(
            route_overlap_ratio(base_geometry, base_geometry),
            1.0,
        )
        self.assertGreaterEqual(
            route_overlap_ratio(base_geometry, nearby_geometry),
            0.85,
        )
        self.assertLess(
            route_overlap_ratio(base_geometry, separate_geometry),
            0.85,
        )

    def test_deduplicates_geometry_but_keeps_distinct_route(self):
        candidates = [
            {
                "route_id": "mapbox:route-1",
                "geometry": make_geometry(self.first_corridor),
            },
            {
                "route_id": "osrm:route-1",
                "geometry": make_geometry(self.first_corridor),
            },
            {
                "route_id": "osrm:route-2",
                "geometry": make_geometry(self.northern_corridor),
            },
        ]

        unique_candidates = deduplicate_candidates(candidates)

        self.assertEqual(
            [candidate["route_id"] for candidate in unique_candidates],
            ["mapbox:route-1", "osrm:route-2"],
        )


class CandidateServiceTests(SimpleTestCase):
    def setUp(self):
        self.coordinates = (0, 0, 0, 0.02)
        self.first_corridor = [[0, 0], [0.01, 0], [0.02, 0]]
        self.northern_corridor = [[0, 0], [0.01, 0.01], [0.02, 0]]
        self.southern_corridor = [[0, 0], [0.01, -0.01], [0.02, 0]]

    @patch("routing.candidate_service.osrm_service.get_routes")
    @patch("routing.candidate_service.mapbox_service.get_routes")
    def test_collects_normalizes_and_deduplicates_both_providers(
        self, mapbox_get_routes, osrm_get_routes
    ):
        mapbox_get_routes.return_value = [
            make_candidate_route("route-1", self.first_corridor),
            make_candidate_route("route-2", self.northern_corridor),
        ]
        osrm_get_routes.return_value = [
            make_candidate_route("route-1", self.first_corridor),
            make_candidate_route("route-2", self.southern_corridor),
        ]

        result = collect_route_candidates(*self.coordinates)

        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["requested_count"], 3)
        self.assertEqual(result["available_count"], 3)
        self.assertEqual(
            [route["provider"] for route in result["routes"]],
            ["mapbox", "mapbox", "osrm"],
        )
        self.assertEqual(
            [route["route_id"] for route in result["routes"]],
            ["mapbox:route-1", "mapbox:route-2", "osrm:route-2"],
        )
        self.assertEqual(result["provider_errors"], [])

    @patch("routing.candidate_service.osrm_service.get_routes")
    @patch("routing.candidate_service.mapbox_service.get_routes")
    def test_reports_actual_shortfall_when_routes_overlap(
        self, mapbox_get_routes, osrm_get_routes
    ):
        mapbox_get_routes.return_value = [
            make_candidate_route("route-1", self.first_corridor),
        ]
        osrm_get_routes.return_value = [
            make_candidate_route("route-1", self.first_corridor),
        ]

        result = collect_route_candidates(*self.coordinates)

        self.assertEqual(result["status"], "insufficient_routes")
        self.assertEqual(result["requested_count"], 3)
        self.assertEqual(result["available_count"], 1)
        self.assertEqual(len(result["routes"]), 1)

    @patch("routing.candidate_service.osrm_service.get_routes")
    @patch("routing.candidate_service.mapbox_service.get_routes")
    def test_continues_when_one_provider_fails_without_exposing_error_text(
        self, mapbox_get_routes, osrm_get_routes
    ):
        mapbox_get_routes.side_effect = MapboxRequestError(
            "request failed with token=do-not-return"
        )
        osrm_get_routes.return_value = [
            make_candidate_route("route-1", self.first_corridor),
        ]

        result = collect_route_candidates(*self.coordinates)

        self.assertEqual(result["status"], "insufficient_routes")
        self.assertEqual(result["available_count"], 1)
        self.assertEqual(result["routes"][0]["provider"], "osrm")
        self.assertEqual(len(result["provider_errors"]), 1)
        self.assertEqual(result["provider_errors"][0]["provider"], "mapbox")
        self.assertNotIn(
            "do-not-return",
            result["provider_errors"][0]["message"],
        )

    @patch("routing.candidate_service.osrm_service.get_routes")
    @patch("routing.candidate_service.mapbox_service.get_routes")
    def test_reports_when_both_providers_are_unavailable(
        self, mapbox_get_routes, osrm_get_routes
    ):
        mapbox_get_routes.side_effect = MapboxRequestError("unavailable")
        osrm_get_routes.side_effect = OSRMRequestError("unavailable")

        result = collect_route_candidates(*self.coordinates)

        self.assertEqual(result["status"], "providers_unavailable")
        self.assertEqual(result["available_count"], 0)
        self.assertEqual(result["routes"], [])
        self.assertEqual(len(result["provider_errors"]), 2)

    @patch("routing.candidate_service.osrm_service.get_routes")
    @patch("routing.candidate_service.mapbox_service.get_routes")
    def test_rejects_invalid_endpoints_before_calling_providers(
        self, mapbox_get_routes, osrm_get_routes
    ):
        with self.assertRaises(RouteCandidateValidationError):
            collect_route_candidates(91, 0, 0, 0)

        mapbox_get_routes.assert_not_called()
        osrm_get_routes.assert_not_called()

    @patch("routing.candidate_service.osrm_service.get_routes")
    @patch("routing.candidate_service.mapbox_service.get_routes")
    def test_returns_at_most_three_candidates(
        self, mapbox_get_routes, osrm_get_routes
    ):
        mapbox_get_routes.return_value = [
            make_candidate_route("route-1", self.first_corridor),
            make_candidate_route("route-2", self.northern_corridor),
        ]
        osrm_get_routes.return_value = [
            make_candidate_route("route-1", self.southern_corridor),
        ]

        result = collect_route_candidates(*self.coordinates, max_routes=2)

        self.assertEqual(result["requested_count"], 2)
        self.assertEqual(result["available_count"], 2)
        self.assertEqual(len(result["routes"]), 2)


class RouteCandidatesEndpointTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.payload = {
            "origin_latitude": 0,
            "origin_longitude": 0,
            "destination_latitude": 0,
            "destination_longitude": 0.02,
        }
        self.first_corridor = [[0, 0], [0.01, 0], [0.02, 0]]
        self.northern_corridor = [[0, 0], [0.01, 0.01], [0.02, 0]]
        self.southern_corridor = [[0, 0], [0.01, -0.01], [0.02, 0]]

    @patch("routing.candidate_service.osrm_service.get_routes")
    @patch("routing.candidate_service.mapbox_service.get_routes")
    def test_returns_normalized_candidates_from_both_providers(
        self, mapbox_get_routes, osrm_get_routes
    ):
        mapbox_get_routes.return_value = [
            make_candidate_route("route-1", self.first_corridor),
            make_candidate_route("route-2", self.northern_corridor),
        ]
        osrm_get_routes.return_value = [
            make_candidate_route("route-3", self.southern_corridor),
        ]

        response = self.client.post(
            "/api/routing/candidates/",
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "complete")
        self.assertEqual(response.data["requested_count"], 3)
        self.assertEqual(response.data["available_count"], 3)
        self.assertEqual(response.data["provider_errors"], [])
        self.assertEqual(
            [route["route_id"] for route in response.data["routes"]],
            ["mapbox:route-1", "mapbox:route-2", "osrm:route-3"],
        )
        self.assertEqual(
            response.data["routes"][0],
            {
                "route_id": "mapbox:route-1",
                "provider": "mapbox",
                "provider_route_id": "route-1",
                "profile": "mapbox/driving",
                "distance_meters": 10000.0,
                "duration_seconds": 900.0,
                "geometry": {
                    "type": "LineString",
                    "coordinates": self.first_corridor,
                },
                "summary": None,
            },
        )
        mapbox_get_routes.assert_called_once_with(
            0.0, 0.0, 0.0, 0.02, timeout=10
        )
        osrm_get_routes.assert_called_once_with(
            0.0, 0.0, 0.0, 0.02, timeout=10
        )

    @patch("routing.candidate_service.osrm_service.get_routes")
    @patch("routing.candidate_service.mapbox_service.get_routes")
    def test_returns_actual_shortfall_without_fabricating_routes(
        self, mapbox_get_routes, osrm_get_routes
    ):
        mapbox_get_routes.return_value = [
            make_candidate_route("route-1", self.first_corridor),
        ]
        osrm_get_routes.return_value = []

        response = self.client.post(
            "/api/routing/candidates/",
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "insufficient_routes")
        self.assertEqual(response.data["available_count"], 1)
        self.assertEqual(len(response.data["routes"]), 1)

    @patch("routing.candidate_service.osrm_service.get_routes")
    @patch("routing.candidate_service.mapbox_service.get_routes")
    def test_returns_sanitized_gateway_error_when_all_providers_fail(
        self, mapbox_get_routes, osrm_get_routes
    ):
        mapbox_get_routes.side_effect = MapboxRequestError(
            "failed with token=do-not-return"
        )
        osrm_get_routes.side_effect = OSRMRequestError(
            "failed with secret=do-not-return"
        )

        response = self.client.post(
            "/api/routing/candidates/",
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.data["status"], "providers_unavailable")
        self.assertEqual(response.data["routes"], [])
        self.assertEqual(len(response.data["provider_errors"]), 2)
        self.assertNotIn("do-not-return", str(response.data))

    @patch("routing.candidate_service.osrm_service.get_routes")
    @patch("routing.candidate_service.mapbox_service.get_routes")
    def test_validates_coordinates_and_route_limit_before_provider_calls(
        self, mapbox_get_routes, osrm_get_routes
    ):
        invalid_payloads = [
            {"origin_latitude": 91},
            {"origin_longitude": -181},
            {"destination_latitude": "12.5"},
            {"destination_longitude": True},
            {"max_routes": 0},
            {"max_routes": 4},
        ]

        for invalid_values in invalid_payloads:
            with self.subTest(invalid_values=invalid_values):
                payload = dict(self.payload)
                payload.update(invalid_values)
                response = self.client.post(
                    "/api/routing/candidates/",
                    payload,
                    format="json",
                )
                self.assertEqual(response.status_code, 400)

        mapbox_get_routes.assert_not_called()
        osrm_get_routes.assert_not_called()

    @patch("routing.candidate_service.osrm_service.get_routes")
    @patch("routing.candidate_service.mapbox_service.get_routes")
    def test_accepts_requested_route_limit(
        self, mapbox_get_routes, osrm_get_routes
    ):
        mapbox_get_routes.return_value = [
            make_candidate_route("route-1", self.first_corridor),
            make_candidate_route("route-2", self.northern_corridor),
        ]
        osrm_get_routes.return_value = []
        payload = dict(self.payload, max_routes=1)

        response = self.client.post(
            "/api/routing/candidates/",
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["requested_count"], 1)
        self.assertEqual(response.data["available_count"], 1)
        self.assertEqual(len(response.data["routes"]), 1)


class GeocodingServiceTests(SimpleTestCase):
    def make_response(self, payload):
        response = Mock()
        response.json.return_value = payload
        return response

    @patch("routing.geocoding_service.load_dotenv")
    @patch(
        "routing.geocoding_service.os.getenv",
        return_value="unit-test-mapbox-token",
    )
    @patch("routing.geocoding_service.requests.get")
    def test_searches_and_normalizes_mapbox_results(
        self, mock_get, _mock_getenv, mock_load_dotenv
    ):
        mock_get.return_value = self.make_response({
            "features": [
                {
                    "properties": {
                        "name_preferred": "Chennai",
                        "name": "Chennai",
                        "full_address": "Chennai, Tamil Nadu, India",
                        "coordinates": {
                            "longitude": 80.2707,
                            "latitude": 13.0827,
                        },
                    },
                },
                {
                    "geometry": {
                        "type": "Point",
                        "coordinates": [77.5946, 12.9716],
                    },
                    "properties": {
                        "name": "Bengaluru",
                        "place_formatted": "Karnataka, India",
                    },
                },
            ],
        })

        results = search_places("  Chennai  ", limit=2)

        self.assertEqual(
            results,
            [
                {
                    "name": "Chennai",
                    "address": "Chennai, Tamil Nadu, India",
                    "latitude": 13.0827,
                    "longitude": 80.2707,
                },
                {
                    "name": "Bengaluru",
                    "address": "Bengaluru, Karnataka, India",
                    "latitude": 12.9716,
                    "longitude": 77.5946,
                },
            ],
        )
        mock_load_dotenv.assert_called_once()
        request_args, request_kwargs = mock_get.call_args
        self.assertEqual(
            request_args[0],
            "https://api.mapbox.com/search/geocode/v6/forward",
        )
        self.assertEqual(
            request_kwargs["params"],
            {
                "q": "  Chennai  ",
                "limit": 2,
                "access_token": "unit-test-mapbox-token",
            },
        )
        self.assertEqual(request_kwargs["timeout"], 10)

    @patch("routing.geocoding_service.load_dotenv")
    @patch("routing.geocoding_service.os.getenv", return_value="token")
    @patch("routing.geocoding_service.requests.get")
    def test_empty_feature_list_returns_no_results(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        mock_get.return_value = self.make_response({"features": []})

        self.assertEqual(search_places("No matching place"), [])
        mock_get.assert_called_once()

    @patch("routing.geocoding_service.load_dotenv")
    @patch("routing.geocoding_service.os.getenv", return_value=None)
    @patch("routing.geocoding_service.requests.get")
    def test_missing_token_fails_without_request(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        with self.assertRaises(GeocodingConfigurationError):
            search_places("Chennai")
        mock_get.assert_not_called()

    @patch("routing.geocoding_service.load_dotenv")
    @patch("routing.geocoding_service.os.getenv", return_value="token")
    @patch("routing.geocoding_service.requests.get")
    def test_timeout_is_reported_as_timeout(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        mock_get.side_effect = requests.Timeout("private provider details")

        with self.assertRaises(GeocodingTimeoutError):
            search_places("Chennai")

    @patch("routing.geocoding_service.load_dotenv")
    @patch("routing.geocoding_service.os.getenv", return_value="token")
    @patch("routing.geocoding_service.requests.get")
    def test_http_failure_is_sanitized(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        response = self.make_response({})
        response.raise_for_status.side_effect = requests.HTTPError(
            "private provider details"
        )
        mock_get.return_value = response

        with self.assertRaises(GeocodingRequestError) as error:
            search_places("Chennai")

        self.assertNotIn("private provider details", str(error.exception))

    @patch("routing.geocoding_service.load_dotenv")
    @patch("routing.geocoding_service.os.getenv", return_value="token")
    @patch("routing.geocoding_service.requests.get")
    def test_invalid_provider_payload_is_rejected(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        mock_get.return_value = self.make_response({"features": {}})

        with self.assertRaises(GeocodingResponseError):
            search_places("Chennai")

    @patch("routing.geocoding_service.load_dotenv")
    @patch("routing.geocoding_service.os.getenv", return_value="token")
    @patch("routing.geocoding_service.requests.get")
    def test_invalid_json_response_is_rejected(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        response = Mock()
        response.json.side_effect = ValueError("private response details")
        mock_get.return_value = response

        with self.assertRaises(GeocodingResponseError) as error:
            search_places("Chennai")

        self.assertNotIn("private response details", str(error.exception))

    @patch("routing.geocoding_service.load_dotenv")
    @patch("routing.geocoding_service.os.getenv", return_value="token")
    @patch("routing.geocoding_service.requests.get")
    def test_invalid_feature_coordinates_are_rejected(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        mock_get.return_value = self.make_response({
            "features": [{
                "properties": {
                    "name": "Invalid place",
                    "full_address": "Invalid place",
                    "coordinates": {
                        "longitude": 181,
                        "latitude": 0,
                    },
                },
            }],
        })

        with self.assertRaises(GeocodingResponseError):
            search_places("Invalid place")


class PlaceSearchEndpointTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()

    @patch("routing.geocoding_service.load_dotenv")
    @patch(
        "routing.geocoding_service.os.getenv",
        return_value="unit-test-mapbox-token",
    )
    @patch("routing.geocoding_service.requests.get")
    def test_endpoint_integration_with_mocked_mapbox_response(
        self, mock_get, _mock_getenv, _mock_load_dotenv
    ):
        provider_response = Mock()
        provider_response.json.return_value = {
            "features": [{
                "properties": {
                    "name": "Chennai",
                    "full_address": "Chennai, Tamil Nadu, India",
                    "coordinates": {
                        "longitude": 80.2707,
                        "latitude": 13.0827,
                    },
                },
            }],
        }
        mock_get.return_value = provider_response

        response = self.client.get(
            "/api/routing/places/",
            {"q": "  Chennai  "},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data,
            {
                "query": "Chennai",
                "results": [{
                    "name": "Chennai",
                    "address": "Chennai, Tamil Nadu, India",
                    "latitude": 13.0827,
                    "longitude": 80.2707,
                }],
            },
        )
        self.assertEqual(
            mock_get.call_args.kwargs["params"],
            {
                "q": "Chennai",
                "limit": 5,
                "access_token": "unit-test-mapbox-token",
            },
        )

    @patch("routing.views.search_places")
    def test_get_returns_normalized_place_results(self, mock_search_places):
        mock_search_places.return_value = [{
            "name": "Chennai",
            "address": "Chennai, Tamil Nadu, India",
            "latitude": 13.0827,
            "longitude": 80.2707,
        }]

        response = self.client.get(
            "/api/routing/places/",
            {"q": "Chennai", "limit": 1},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data,
            {
                "query": "Chennai",
                "results": [{
                    "name": "Chennai",
                    "address": "Chennai, Tamil Nadu, India",
                    "latitude": 13.0827,
                    "longitude": 80.2707,
                }],
            },
        )
        mock_search_places.assert_called_once_with("Chennai", limit=1)

    @patch("routing.views.search_places")
    def test_empty_query_or_invalid_limit_returns_validation_error(
        self, mock_search_places
    ):
        invalid_queries = [
            {},
            {"q": "   "},
            {"q": "Chennai", "limit": 0},
            {"q": "Chennai", "limit": 11},
        ]

        for query_params in invalid_queries:
            with self.subTest(query_params=query_params):
                response = self.client.get(
                    "/api/routing/places/",
                    query_params,
                )
                self.assertEqual(response.status_code, 400)

        mock_search_places.assert_not_called()

    @patch("routing.views.search_places")
    def test_provider_errors_return_sanitized_http_errors(
        self, mock_search_places
    ):
        cases = [
            (
                GeocodingConfigurationError("private token"),
                503,
                "geocoding_not_configured",
            ),
            (
                GeocodingTimeoutError("private timeout details"),
                504,
                "geocoding_timeout",
            ),
            (
                GeocodingRequestError("private request details"),
                502,
                "geocoding_unavailable",
            ),
            (
                GeocodingResponseError("private response details"),
                502,
                "geocoding_unavailable",
            ),
        ]

        for error, expected_status, expected_code in cases:
            with self.subTest(error=type(error).__name__):
                mock_search_places.side_effect = error
                response = self.client.get(
                    "/api/routing/places/",
                    {"q": "Chennai"},
                )
                self.assertEqual(response.status_code, expected_status)
                self.assertEqual(response.data["error"], expected_code)
                self.assertNotIn(str(error), str(response.data))


_RECOMMENDATION_RISK_CATEGORIES = (
    "Low",
    "Moderate",
    "High",
    "Severe",
    "No Travel",
    "Unknown",
)


def make_recommendation_candidate(
    route_id,
    duration_seconds=3600,
    total_miles=30,
):
    return {
        "route_id": route_id,
        "provider": "mapbox",
        "provider_route_id": route_id.split(":")[-1],
        "profile": "mapbox/driving",
        "distance_meters": total_miles * 1609.344,
        "duration_seconds": duration_seconds,
        "geometry": {
            "type": "LineString",
            "coordinates": [[80.27, 13.08], [80.70, 13.08]],
        },
        "summary": "Test route",
    }


def make_recommendation_risk_summary(**category_miles):
    risk_miles = {
        category: category_miles.get(category, 0)
        for category in _RECOMMENDATION_RISK_CATEGORIES
    }
    known_miles = sum(
        risk_miles[category]
        for category in _RECOMMENDATION_RISK_CATEGORIES
        if category != "Unknown"
    )
    unknown_miles = risk_miles["Unknown"]
    total_miles = known_miles + unknown_miles
    if known_miles:
        average = sum(
            risk_miles[category] * score
            for category, score in (
                ("Low", 0),
                ("Moderate", 1),
                ("High", 2),
                ("Severe", 3),
                ("No Travel", 4),
            )
        ) / known_miles
    else:
        average = None

    return {
        "total_route_miles": total_miles,
        "risk_miles": risk_miles,
        "known_weather_miles": known_miles,
        "unknown_weather_miles": unknown_miles,
        "average_risk_score": average,
    }


def make_risk_summary_input(route_id, risk_summary):
    return {
        "route_id": route_id,
        "risk_summary": risk_summary,
    }


class RouteRecommendationServiceTests(SimpleTestCase):
    def rank_ids(self, candidate_summaries):
        candidates = [
            make_recommendation_candidate(
                route_id,
                duration_seconds=duration,
                total_miles=sum(summary["risk_miles"].values()),
            )
            for route_id, duration, summary in candidate_summaries
        ]
        result = recommend_routes(
            candidates,
            [
                make_risk_summary_input(route["route_id"], summary)
                for route, (_, _, summary) in zip(
                    candidates, candidate_summaries
                )
            ],
        )
        return [
            route["route_id"]
            for route in result["ranked_routes"]
        ]

    def test_fewest_severe_miles_is_first_priority(self):
        more_severe = make_recommendation_risk_summary(
            Low=29,
            Severe=1,
        )
        fewer_severe_but_more_high = make_recommendation_risk_summary(
            High=20,
            **{"No Travel": 10},
        )
        self.assertEqual(
            self.rank_ids([
                ("route:a", 3600, more_severe),
                ("route:b", 3600, fewer_severe_but_more_high),
            ]),
            ["route:b", "route:a"],
        )

    def test_fewest_high_miles_is_second_priority(self):
        more_high = make_recommendation_risk_summary(Low=28, High=2)
        fewer_high_but_more_no_travel = make_recommendation_risk_summary(
            High=1,
            **{"No Travel": 29},
        )
        self.assertEqual(
            self.rank_ids([
                ("route:a", 3600, more_high),
                ("route:b", 3600, fewer_high_but_more_no_travel),
            ]),
            ["route:b", "route:a"],
        )

    def test_lowest_average_risk_is_third_priority(self):
        lower_average = make_recommendation_risk_summary(Low=28, High=2)
        higher_average = make_recommendation_risk_summary(
            Moderate=28,
            High=2,
        )
        self.assertEqual(
            self.rank_ids([
                ("route:a", 3600, higher_average),
                ("route:b", 3600, lower_average),
            ]),
            ["route:b", "route:a"],
        )

    def test_shortest_duration_is_fourth_priority(self):
        same_risk = make_recommendation_risk_summary(Low=30)
        self.assertEqual(
            self.rank_ids([
                ("route:a", 4200, same_risk),
                ("route:b", 3600, same_risk),
            ]),
            ["route:b", "route:a"],
        )

    def test_original_input_order_breaks_complete_ties(self):
        same_risk = make_recommendation_risk_summary(Low=30)
        candidates = [
            make_recommendation_candidate("route:z", total_miles=30),
            make_recommendation_candidate("route:a", total_miles=30),
        ]
        result = recommend_routes(
            candidates,
            [
                make_risk_summary_input("route:a", same_risk),
                make_risk_summary_input("route:z", same_risk),
            ],
        )

        self.assertEqual(
            [route["route_id"] for route in result["ranked_routes"]],
            ["route:z", "route:a"],
        )
        self.assertIn(
            "original input order",
            " ".join(
                result["ranked_routes"][1]["ranking_explanation"]
            ),
        )

    def test_joins_risk_summaries_by_route_id_and_keeps_unknown_visible(self):
        first_candidate = make_recommendation_candidate(
            "route:first",
            total_miles=20,
        )
        second_candidate = make_recommendation_candidate(
            "route:second",
            total_miles=20,
        )
        first_summary = make_recommendation_risk_summary(Low=10, Unknown=10)
        second_summary = make_recommendation_risk_summary(High=20)

        result = recommend_routes(
            [first_candidate, second_candidate],
            [
                make_risk_summary_input("route:second", second_summary),
                make_risk_summary_input("route:first", first_summary),
            ],
        )

        first_ranked = next(
            route for route in result["ranked_routes"]
            if route["route_id"] == "route:first"
        )
        self.assertEqual(first_ranked["average_risk_score"], 0)
        self.assertEqual(first_ranked["known_weather_miles"], 10)
        self.assertEqual(first_ranked["unknown_weather_miles"], 10)
        self.assertIn(
            "not scored as zero risk",
            " ".join(first_ranked["ranking_explanation"]),
        )

    def test_unranks_missing_malformed_and_inconsistent_summaries(self):
        candidate_ids = [
            "route:missing",
            "route:malformed",
            "route:nonfinite",
            "route:negative",
            "route:inconsistent",
            "route:average-inconsistent",
            "route:unknown",
            "route:valid",
        ]
        candidates = [
            make_recommendation_candidate(
                route_id,
                total_miles=20,
            )
            for route_id in candidate_ids
        ]
        malformed = "not-a-summary"
        nonfinite = make_recommendation_risk_summary(Low=20)
        nonfinite["risk_miles"]["Severe"] = float("inf")
        negative = make_recommendation_risk_summary(Low=20)
        negative["risk_miles"]["High"] = -1
        inconsistent = make_recommendation_risk_summary(Low=20)
        inconsistent["total_route_miles"] = 25
        average_inconsistent = make_recommendation_risk_summary(Low=20)
        average_inconsistent["average_risk_score"] = 1
        all_unknown = make_recommendation_risk_summary(Unknown=20)
        valid = make_recommendation_risk_summary(Moderate=20)
        summaries = [
            make_risk_summary_input("route:malformed", malformed),
            make_risk_summary_input("route:nonfinite", nonfinite),
            make_risk_summary_input("route:negative", negative),
            make_risk_summary_input("route:inconsistent", inconsistent),
            make_risk_summary_input(
                "route:average-inconsistent",
                average_inconsistent,
            ),
            make_risk_summary_input("route:unknown", all_unknown),
            make_risk_summary_input("route:valid", valid),
        ]

        result = recommend_routes(candidates, summaries)

        self.assertEqual(result["status"], "partial")
        self.assertEqual(
            [route["route_id"] for route in result["ranked_routes"]],
            ["route:valid"],
        )
        reasons = {
            route["route_id"]: route["reason"]
            for route in result["unranked_routes"]
        }
        self.assertIn("No matching", reasons["route:missing"])
        self.assertIn("malformed", reasons["route:malformed"])
        self.assertIn("non-finite", reasons["route:nonfinite"])
        self.assertIn("negative", reasons["route:negative"])
        self.assertIn("inconsistent", reasons["route:inconsistent"])
        self.assertIn(
            "inconsistent",
            reasons["route:average-inconsistent"],
        )
        self.assertIn("no known-weather", reasons["route:unknown"])

    def test_duplicate_risk_summaries_unrank_candidate(self):
        candidate = make_recommendation_candidate("route:duplicate")
        summary = make_recommendation_risk_summary(Low=30)

        result = recommend_routes(
            [candidate],
            [
                make_risk_summary_input("route:duplicate", summary),
                make_risk_summary_input("route:duplicate", summary),
            ],
        )

        self.assertEqual(result["status"], "no_recommendation")
        self.assertIsNone(result["recommended_route"])
        self.assertEqual(
            result["unranked_routes"][0]["reason"],
            "Multiple risk summaries match this route ID.",
        )

    def test_no_valid_candidates_returns_no_recommendation(self):
        candidate = make_recommendation_candidate(
            "route:unknown",
            total_miles=20,
        )

        result = recommend_routes(
            [candidate],
            [
                make_risk_summary_input(
                    "route:unknown",
                    make_recommendation_risk_summary(Unknown=20),
                ),
            ],
        )

        self.assertEqual(result["status"], "no_recommendation")
        self.assertIsNone(result["recommended_route"])
        self.assertEqual(result["ranked_routes"], [])


class RouteRecommendationEndpointTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.candidate = make_recommendation_candidate(
            "mapbox:route-1",
            total_miles=30,
        )
        self.summary = make_recommendation_risk_summary(
            Low=10,
            Moderate=5,
            High=3,
            **{"No Travel": 2, "Unknown": 10},
        )
        self.payload = {
            "candidates": [self.candidate],
            "risk_summaries": [
                make_risk_summary_input("mapbox:route-1", self.summary),
            ],
        }

    def test_endpoint_returns_complete_recommendation_and_explanation(self):
        response = self.client.post(
            "/api/routing/recommendations/",
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "complete")
        self.assertEqual(
            response.data["recommended_route"]["route_id"],
            "mapbox:route-1",
        )
        self.assertEqual(
            response.data["recommended_route"]["geometry"],
            self.candidate["geometry"],
        )
        self.assertEqual(
            response.data["ranked_routes"][0]["unknown_weather_miles"],
            10,
        )
        self.assertTrue(
            response.data["ranked_routes"][0]["ranking_explanation"]
        )

    def test_endpoint_reports_unrankable_candidate_and_keeps_valid_one(self):
        valid_candidate = self.candidate
        unrankable_candidate = make_recommendation_candidate(
            "osrm:route-unknown",
            total_miles=20,
        )
        payload = {
            "candidates": [unrankable_candidate, valid_candidate],
            "risk_summaries": self.payload["risk_summaries"],
        }

        response = self.client.post(
            "/api/routing/recommendations/",
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "partial")
        self.assertEqual(
            response.data["recommended_route"]["route_id"],
            "mapbox:route-1",
        )
        self.assertEqual(
            response.data["unranked_routes"][0]["route_id"],
            "osrm:route-unknown",
        )

    def test_endpoint_validates_candidate_structure_and_duplicate_ids(self):
        malformed_candidate = dict(self.candidate)
        malformed_candidate["duration_seconds"] = -1
        response = self.client.post(
            "/api/routing/recommendations/",
            {
                "candidates": [malformed_candidate],
                "risk_summaries": [],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            "/api/routing/recommendations/",
            {
                "candidates": [self.candidate, self.candidate],
                "risk_summaries": [],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

        zero_length_candidate = dict(self.candidate)
        zero_length_candidate["geometry"] = {
            "type": "LineString",
            "coordinates": [[80.27, 13.08], [80.27, 13.08]],
        }
        response = self.client.post(
            "/api/routing/recommendations/",
            {
                "candidates": [zero_length_candidate],
                "risk_summaries": [],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_unmatched_summaries_are_reported(self):
        payload = dict(self.payload)
        payload["risk_summaries"] = list(self.payload["risk_summaries"])
        payload["risk_summaries"].append(
            make_risk_summary_input(
                "orphan:route",
                make_recommendation_risk_summary(Low=10),
            )
        )

        response = self.client.post(
            "/api/routing/recommendations/",
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["unmatched_risk_summary_ids"],
            ["orphan:route"],
        )

    def test_empty_candidate_list_returns_no_recommendation(self):
        response = self.client.post(
            "/api/routing/recommendations/",
            {"candidates": [], "risk_summaries": []},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "no_recommendation")
        self.assertIsNone(response.data["recommended_route"])
        self.assertEqual(response.data["ranked_routes"], [])

