import math
import os
from numbers import Real
from pathlib import Path

import requests
from dotenv import load_dotenv


_BACKEND_DIR = Path(__file__).resolve().parent.parent
_ENV_FILE = _BACKEND_DIR / ".env"
_FORWARD_GEOCODING_URL = (
    "https://api.mapbox.com/search/geocode/v6/forward"
)
_REQUEST_TIMEOUT_SECONDS = 10


class GeocodingError(Exception):
    """Base exception for geocoding service errors."""


class GeocodingConfigurationError(GeocodingError):
    """Raised when the geocoding service is not configured."""


class GeocodingTimeoutError(GeocodingError):
    """Raised when the provider request times out."""


class GeocodingRequestError(GeocodingError):
    """Raised when the provider request fails."""


class GeocodingResponseError(GeocodingError):
    """Raised when the provider response is invalid."""


def _get_access_token():
    load_dotenv(dotenv_path=_ENV_FILE)
    token = os.getenv("MAPBOX_ACCESS_TOKEN")
    if not token or not token.strip():
        raise GeocodingConfigurationError(
            "MAPBOX_ACCESS_TOKEN is not configured."
        )
    return token.strip()


def _parse_coordinate(value, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, Real):
        raise GeocodingResponseError(
            "Mapbox returned an invalid place result."
        )

    try:
        coordinate = float(value)
    except (OverflowError, TypeError, ValueError):
        raise GeocodingResponseError(
            "Mapbox returned an invalid place result."
        ) from None

    if (
        not math.isfinite(coordinate)
        or coordinate < minimum
        or coordinate > maximum
    ):
        raise GeocodingResponseError(
            "Mapbox returned an invalid place result."
        )
    return coordinate


def _parse_feature(feature):
    if not isinstance(feature, dict):
        raise GeocodingResponseError(
            "Mapbox returned an invalid place result."
        )

    properties = feature.get("properties")
    if not isinstance(properties, dict):
        raise GeocodingResponseError(
            "Mapbox returned an invalid place result."
        )

    name = properties.get("name_preferred") or properties.get("name")
    if not isinstance(name, str) or not name.strip():
        raise GeocodingResponseError(
            "Mapbox returned an invalid place result."
        )

    address = properties.get("full_address")
    if not isinstance(address, str) or not address.strip():
        place_formatted = properties.get("place_formatted")
        if not isinstance(place_formatted, str) or not place_formatted.strip():
            raise GeocodingResponseError(
                "Mapbox returned an invalid place result."
            )
        address = "{}, {}".format(name.strip(), place_formatted.strip())

    coordinates = properties.get("coordinates")
    if isinstance(coordinates, dict):
        longitude = coordinates.get("longitude")
        latitude = coordinates.get("latitude")
    else:
        geometry = feature.get("geometry")
        geometry_coordinates = (
            geometry.get("coordinates")
            if isinstance(geometry, dict)
            else None
        )
        if (
            not isinstance(geometry_coordinates, (list, tuple))
            or len(geometry_coordinates) < 2
        ):
            raise GeocodingResponseError(
                "Mapbox returned an invalid place result."
            )
        longitude, latitude = geometry_coordinates[:2]

    return {
        "name": name.strip(),
        "address": address.strip(),
        "latitude": _parse_coordinate(latitude, -90, 90),
        "longitude": _parse_coordinate(longitude, -180, 180),
    }


def search_places(query, limit=5):
    """Search Mapbox Geocoding and return normalized place results."""

    access_token = _get_access_token()

    try:
        response = requests.get(
            _FORWARD_GEOCODING_URL,
            params={
                "q": query,
                "limit": limit,
                "access_token": access_token,
            },
            timeout=_REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except requests.Timeout:
        raise GeocodingTimeoutError(
            "Mapbox geocoding request timed out."
        ) from None
    except requests.RequestException:
        raise GeocodingRequestError(
            "Mapbox geocoding request failed."
        ) from None

    try:
        payload = response.json()
    except ValueError:
        raise GeocodingResponseError(
            "Mapbox returned an invalid geocoding response."
        ) from None

    if not isinstance(payload, dict) or not isinstance(
        payload.get("features"), list
    ):
        raise GeocodingResponseError(
            "Mapbox returned an invalid geocoding response."
        )

    return [
        _parse_feature(feature)
        for feature in payload["features"]
    ]
