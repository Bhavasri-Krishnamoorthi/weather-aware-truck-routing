import math
import os
from decimal import Decimal
from numbers import Real
from pathlib import Path

import requests
from dotenv import load_dotenv


_BACKEND_DIR = Path(__file__).resolve().parent.parent
_ENV_FILE = _BACKEND_DIR / ".env"
_DIRECTIONS_URL = "https://api.mapbox.com/directions/v5/mapbox/driving"
_METERS_PER_MILE = 1609.344


class MapboxServiceError(Exception):
    """Base exception for Mapbox Directions service errors."""


class MapboxConfigurationError(MapboxServiceError):
    """Raised when the Mapbox service is not configured."""


class MapboxRequestError(MapboxServiceError):
    """Raised when the request to Mapbox fails."""


class MapboxResponseError(MapboxServiceError):
    """Raised when Mapbox returns an invalid or unusable response."""


class MapboxAPIError(MapboxServiceError):
    """Raised when Mapbox reports an API-level error."""


class InvalidCoordinatesError(ValueError):
    """Raised when an origin or destination coordinate is invalid."""


def _validate_coordinate(name, value, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        raise InvalidCoordinatesError(
            "{} must be a numeric value.".format(name)
        )

    try:
        numeric_value = float(value)
    except (OverflowError, TypeError, ValueError):
        raise InvalidCoordinatesError(
            "{} must be a finite coordinate.".format(name)
        ) from None

    if not math.isfinite(numeric_value):
        raise InvalidCoordinatesError(
            "{} must be a finite coordinate.".format(name)
        )

    if numeric_value < minimum or numeric_value > maximum:
        raise InvalidCoordinatesError(
            "{} is outside the valid coordinate range.".format(name)
        )

    return numeric_value


def _get_access_token():
    load_dotenv(dotenv_path=_ENV_FILE)
    token = os.getenv("MAPBOX_ACCESS_TOKEN")

    if not token or not token.strip():
        raise MapboxConfigurationError(
            "MAPBOX_ACCESS_TOKEN is not configured."
        )

    return token.strip()


def _parse_nonnegative_number(route, field_name):
    value = route.get(field_name)
    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        raise MapboxResponseError(
            "Mapbox returned a route with invalid {}.".format(field_name)
        )

    try:
        numeric_value = float(value)
    except (OverflowError, TypeError, ValueError):
        raise MapboxResponseError(
            "Mapbox returned a route with invalid {}.".format(field_name)
        ) from None

    if not math.isfinite(numeric_value) or numeric_value < 0:
        raise MapboxResponseError(
            "Mapbox returned a route with invalid {}.".format(field_name)
        )

    return numeric_value


def _parse_geometry_coordinates(route):
    geometry = route.get("geometry")
    if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
        raise MapboxResponseError(
            "Mapbox returned a route with invalid GeoJSON geometry."
        )

    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or not coordinates:
        raise MapboxResponseError(
            "Mapbox returned a route with invalid GeoJSON coordinates."
        )

    for position in coordinates:
        if not isinstance(position, (list, tuple)) or len(position) < 2:
            raise MapboxResponseError(
                "Mapbox returned a route with invalid GeoJSON coordinates."
            )
        try:
            _validate_coordinate("route longitude", position[0], -180, 180)
            _validate_coordinate("route latitude", position[1], -90, 90)
        except InvalidCoordinatesError:
            raise MapboxResponseError(
                "Mapbox returned a route with invalid GeoJSON coordinates."
            ) from None

    return coordinates


def _parse_route(route, index):
    if not isinstance(route, dict):
        raise MapboxResponseError("Mapbox returned an invalid route.")

    distance_meters = _parse_nonnegative_number(route, "distance")
    duration_seconds = _parse_nonnegative_number(route, "duration")
    coordinates = _parse_geometry_coordinates(route)

    route_id = route.get("id") or "route-{}".format(index)
    summary = route.get("summary")
    if not isinstance(summary, str) or not summary:
        legs = route.get("legs")
        if isinstance(legs, list) and legs and isinstance(legs[0], dict):
            summary = legs[0].get("summary")
        if not isinstance(summary, str):
            summary = None

    return {
        "route_id": route_id,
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
    """Fetch up to three alternative driving routes from Mapbox."""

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

    access_token = _get_access_token()
    coordinates = "{},{}".format(
        origin_longitude, origin_latitude
    )
    destination = "{},{}".format(
        destination_longitude, destination_latitude
    )
    url = "{}/{};{}".format(_DIRECTIONS_URL, coordinates, destination)
    params = {
        "access_token": access_token,
        "alternatives": "true",
        "geometries": "geojson",
        "overview": "full",
    }

    try:
        response = requests.get(url, params=params, timeout=timeout)
        response.raise_for_status()
    except requests.Timeout:
        raise MapboxRequestError(
            "Mapbox Directions request timed out."
        ) from None
    except requests.HTTPError as error:
        error_response = getattr(error, "response", None)
        status_code = getattr(error_response, "status_code", None)
        if status_code is None:
            raise MapboxRequestError(
                "Mapbox Directions returned an HTTP error."
            ) from None
        raise MapboxRequestError(
            "Mapbox Directions returned HTTP status {}.".format(status_code)
        ) from None
    except requests.RequestException:
        raise MapboxRequestError(
            "Mapbox Directions request failed."
        ) from None

    try:
        payload = response.json()
    except ValueError:
        raise MapboxResponseError(
            "Mapbox Directions returned invalid JSON."
        ) from None

    if not isinstance(payload, dict):
        raise MapboxResponseError(
            "Mapbox Directions returned an invalid response."
        )

    if payload.get("code") != "Ok":
        raise MapboxAPIError(
            "Mapbox Directions reported an API error."
        )

    route_data = payload.get("routes")
    if not isinstance(route_data, list):
        raise MapboxResponseError(
            "Mapbox Directions response did not contain a route list."
        )

    return [
        _parse_route(route, index)
        for index, route in enumerate(route_data[:3], start=1)
    ]
