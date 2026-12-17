import math
from decimal import Decimal
from numbers import Real

import requests


# The public demo server is intended for development and testing only.
_OSRM_BASE_URL = "https://router.project-osrm.org"
_METERS_PER_MILE = 1609.344


class OSRMServiceError(Exception):
    """Base exception for OSRM Route service errors."""


class OSRMRequestError(OSRMServiceError):
    """Raised when the request to OSRM fails."""


class OSRMResponseError(OSRMServiceError):
    """Raised when OSRM returns an invalid or unusable response."""


class OSRMAPIError(OSRMServiceError):
    """Raised when OSRM reports an API-level error."""


class InvalidOSRMCoordinatesError(ValueError):
    """Raised when an origin or destination coordinate is invalid."""


def _validate_coordinate(name, value, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        raise InvalidOSRMCoordinatesError(
            "{} must be a numeric value.".format(name)
        )

    try:
        numeric_value = float(value)
    except (OverflowError, TypeError, ValueError):
        raise InvalidOSRMCoordinatesError(
            "{} must be a finite coordinate.".format(name)
        ) from None

    if not math.isfinite(numeric_value):
        raise InvalidOSRMCoordinatesError(
            "{} must be a finite coordinate.".format(name)
        )

    if numeric_value < minimum or numeric_value > maximum:
        raise InvalidOSRMCoordinatesError(
            "{} is outside the valid coordinate range.".format(name)
        )

    return numeric_value


def _parse_nonnegative_number(route, field_name):
    value = route.get(field_name)
    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        raise OSRMResponseError(
            "OSRM returned a route with invalid {}.".format(field_name)
        )

    try:
        numeric_value = float(value)
    except (OverflowError, TypeError, ValueError):
        raise OSRMResponseError(
            "OSRM returned a route with invalid {}.".format(field_name)
        ) from None

    if not math.isfinite(numeric_value) or numeric_value < 0:
        raise OSRMResponseError(
            "OSRM returned a route with invalid {}.".format(field_name)
        )

    return numeric_value


def _parse_geometry_coordinates(route):
    geometry = route.get("geometry")
    if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
        raise OSRMResponseError(
            "OSRM returned a route with invalid GeoJSON geometry."
        )

    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or not coordinates:
        raise OSRMResponseError(
            "OSRM returned a route with invalid GeoJSON coordinates."
        )

    for position in coordinates:
        if not isinstance(position, (list, tuple)) or len(position) < 2:
            raise OSRMResponseError(
                "OSRM returned a route with invalid GeoJSON coordinates."
            )
        try:
            _validate_coordinate("route longitude", position[0], -180, 180)
            _validate_coordinate("route latitude", position[1], -90, 90)
        except InvalidOSRMCoordinatesError:
            raise OSRMResponseError(
                "OSRM returned a route with invalid GeoJSON coordinates."
            ) from None

    return coordinates


def _parse_route(route, index):
    if not isinstance(route, dict):
        raise OSRMResponseError("OSRM returned an invalid route.")

    distance_meters = _parse_nonnegative_number(route, "distance")
    duration_seconds = _parse_nonnegative_number(route, "duration")
    coordinates = _parse_geometry_coordinates(route)

    summary = None
    legs = route.get("legs")
    if isinstance(legs, list) and legs and isinstance(legs[0], dict):
        leg_summary = legs[0].get("summary")
        if isinstance(leg_summary, str) and leg_summary:
            summary = leg_summary

    return {
        "route_id": "route-{}".format(index),
        "distance_meters": distance_meters,
        "distance_miles": distance_meters / _METERS_PER_MILE,
        "duration_seconds": duration_seconds,
        "duration_minutes": duration_seconds / 60,
        "geometry_coordinates": coordinates,
        "summary": summary,
    }


def get_routes(
    origin_latitude,
    origin_longitude,
    destination_latitude,
    destination_longitude,
    timeout=10,
):
    """Fetch alternative driving routes from the public OSRM demo server."""

    origin_latitude = _validate_coordinate(
        "origin latitude", origin_latitude, -90, 90
    )
    origin_longitude = _validate_coordinate(
        "origin longitude", origin_longitude, -180, 180
    )
    destination_latitude = _validate_coordinate(
        "destination latitude", destination_latitude, -90, 90
    )
    destination_longitude = _validate_coordinate(
        "destination longitude", destination_longitude, -180, 180
    )

    origin = "{},{}".format(origin_longitude, origin_latitude)
    destination = "{},{}".format(destination_longitude, destination_latitude)
    url = "{}/route/v1/driving/{};{}".format(
        _OSRM_BASE_URL, origin, destination
    )
    params = {
        "alternatives": 2,
        "geometries": "geojson",
        "overview": "full",
    }

    try:
        response = requests.get(url, params=params, timeout=timeout)
        response.raise_for_status()
    except requests.Timeout:
        raise OSRMRequestError("OSRM Route request timed out.") from None
    except requests.HTTPError as error:
        error_response = getattr(error, "response", None)
        status_code = getattr(error_response, "status_code", None)
        if status_code is None:
            raise OSRMRequestError(
                "OSRM Route API returned an HTTP error."
            ) from None
        raise OSRMRequestError(
            "OSRM Route API returned HTTP status {}.".format(status_code)
        ) from None
    except requests.RequestException:
        raise OSRMRequestError("OSRM Route request failed.") from None

    try:
        payload = response.json()
    except ValueError:
        raise OSRMResponseError("OSRM Route API returned invalid JSON.") from None

    if not isinstance(payload, dict):
        raise OSRMResponseError(
            "OSRM Route API returned an invalid response."
        )

    if payload.get("code") == "NoRoute":
        raise OSRMAPIError(
            "OSRM could not find a route for the supplied coordinates."
        )
    if payload.get("code") != "Ok":
        raise OSRMAPIError("OSRM Route API reported an error.")

    route_data = payload.get("routes")
    if not isinstance(route_data, list):
        raise OSRMResponseError(
            "OSRM Route API response did not contain a route list."
        )

    return [
        _parse_route(route, index)
        for index, route in enumerate(route_data, start=1)
    ]
