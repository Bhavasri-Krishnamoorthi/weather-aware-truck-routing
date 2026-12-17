import math
from decimal import Decimal
from numbers import Real


class RouteCandidateValidationError(ValueError):
    """Raised when a route cannot be normalized into the shared format."""


def _numeric_value(name, value, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        raise RouteCandidateValidationError(
            "{} must be numeric.".format(name)
        )

    try:
        numeric_value = float(value)
    except (OverflowError, TypeError, ValueError):
        raise RouteCandidateValidationError(
            "{} must be finite.".format(name)
        ) from None

    if not math.isfinite(numeric_value):
        raise RouteCandidateValidationError(
            "{} must be finite.".format(name)
        )

    if minimum is not None and numeric_value < minimum:
        raise RouteCandidateValidationError(
            "{} is below its valid range.".format(name)
        )
    if maximum is not None and numeric_value > maximum:
        raise RouteCandidateValidationError(
            "{} is above its valid range.".format(name)
        )

    return numeric_value


def validate_endpoints(
    origin_latitude,
    origin_longitude,
    destination_latitude,
    destination_longitude,
):
    """Validate endpoints once before calling any routing provider."""

    return (
        _numeric_value("origin latitude", origin_latitude, -90, 90),
        _numeric_value("origin longitude", origin_longitude, -180, 180),
        _numeric_value("destination latitude", destination_latitude, -90, 90),
        _numeric_value("destination longitude", destination_longitude, -180, 180),
    )


def normalize_route_candidate(provider, profile, route):
    """Convert a provider result to the common candidate dictionary."""

    if not isinstance(provider, str) or not provider:
        raise RouteCandidateValidationError(
            "Provider name must be a non-empty string."
        )
    if not isinstance(profile, str) or not profile:
        raise RouteCandidateValidationError(
            "Routing profile must be a non-empty string."
        )
    if not isinstance(route, dict):
        raise RouteCandidateValidationError(
            "Provider returned a route with an invalid shape."
        )

    provider_route_id = route.get("route_id")
    if provider_route_id is None or isinstance(provider_route_id, bool):
        raise RouteCandidateValidationError(
            "Provider route ID is missing or invalid."
        )
    provider_route_id = str(provider_route_id)

    distance_meters = _numeric_value(
        "route distance", route.get("distance_meters"), minimum=0
    )
    duration_seconds = _numeric_value(
        "route duration", route.get("duration_seconds"), minimum=0
    )

    coordinates = route.get("geometry_coordinates")
    if not isinstance(coordinates, (list, tuple)) or not coordinates:
        raise RouteCandidateValidationError(
            "Route geometry must contain coordinates."
        )

    normalized_coordinates = []
    for position in coordinates:
        if not isinstance(position, (list, tuple)) or len(position) < 2:
            raise RouteCandidateValidationError(
                "Route geometry contains an invalid coordinate."
            )
        longitude = _numeric_value(
            "route longitude", position[0], -180, 180
        )
        latitude = _numeric_value(
            "route latitude", position[1], -90, 90
        )
        normalized_coordinates.append([longitude, latitude])

    if len(normalized_coordinates) < 2 or not any(
        position != normalized_coordinates[0]
        for position in normalized_coordinates[1:]
    ):
        raise RouteCandidateValidationError(
            "Route geometry must describe a non-zero-length path."
        )

    summary = route.get("summary")
    if not isinstance(summary, str) or not summary:
        summary = None

    return {
        "route_id": "{}:{}".format(provider, provider_route_id),
        "provider": provider,
        "provider_route_id": provider_route_id,
        "profile": profile,
        "distance_meters": distance_meters,
        "duration_seconds": duration_seconds,
        "geometry": {
            "type": "LineString",
            "coordinates": normalized_coordinates,
        },
        "summary": summary,
    }
