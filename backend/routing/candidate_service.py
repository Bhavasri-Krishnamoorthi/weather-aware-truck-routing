from . import mapbox_service, osrm_service
from .route_diversity import deduplicate_candidates
from .route_types import (
    RouteCandidateValidationError,
    normalize_route_candidate,
    validate_endpoints,
)


MAX_ROUTE_OPTIONS = 3


def _provider_error(provider, error):
    if provider == "mapbox":
        if isinstance(error, mapbox_service.MapboxConfigurationError):
            message = "Mapbox is not configured."
        elif isinstance(error, mapbox_service.MapboxAPIError):
            message = "Mapbox reported a routing API error."
        elif isinstance(error, mapbox_service.MapboxResponseError):
            message = "Mapbox returned an invalid route response."
        elif isinstance(error, mapbox_service.InvalidCoordinatesError):
            message = "Mapbox rejected the supplied coordinates."
        else:
            message = "Mapbox request failed."
    else:
        if isinstance(error, osrm_service.OSRMAPIError):
            message = "OSRM reported a routing API error."
        elif isinstance(error, osrm_service.OSRMResponseError):
            message = "OSRM returned an invalid route response."
        elif isinstance(error, osrm_service.InvalidOSRMCoordinatesError):
            message = "OSRM rejected the supplied coordinates."
        else:
            message = "OSRM request failed."

    return {
        "provider": provider,
        "error_type": type(error).__name__,
        "message": message,
    }


def collect_route_candidates(
    origin_latitude,
    origin_longitude,
    destination_latitude,
    destination_longitude,
    max_routes=MAX_ROUTE_OPTIONS,
    overlap_tolerance_meters=100,
    duplicate_threshold=0.85,
    sample_interval_meters=50,
    timeout=10,
):
    """Collect, normalize, and deduplicate routes returned by both providers."""

    coordinates = validate_endpoints(
        origin_latitude,
        origin_longitude,
        destination_latitude,
        destination_longitude,
    )

    if (
        isinstance(max_routes, bool)
        or not isinstance(max_routes, int)
        or not 1 <= max_routes <= MAX_ROUTE_OPTIONS
    ):
        raise ValueError(
            "max_routes must be an integer between 1 and {}.".format(
                MAX_ROUTE_OPTIONS
            )
        )

    origin_latitude, origin_longitude = coordinates[0], coordinates[1]
    destination_latitude, destination_longitude = coordinates[2], coordinates[3]
    providers = (
        (
            "mapbox",
            "mapbox/driving",
            mapbox_service.get_routes,
            (
                mapbox_service.MapboxServiceError,
                mapbox_service.InvalidCoordinatesError,
            ),
        ),
        (
            "osrm",
            "driving",
            osrm_service.get_routes,
            (
                osrm_service.OSRMServiceError,
                osrm_service.InvalidOSRMCoordinatesError,
            ),
        ),
    )

    candidates = []
    provider_errors = []

    for provider, profile, get_routes, expected_errors in providers:
        try:
            routes = get_routes(
                origin_latitude,
                origin_longitude,
                destination_latitude,
                destination_longitude,
                timeout=timeout,
            )
        except expected_errors as error:
            provider_errors.append(_provider_error(provider, error))
            continue

        if not isinstance(routes, list):
            provider_errors.append({
                "provider": provider,
                "error_type": "InvalidRouteList",
                "message": "{} returned an invalid route list.".format(
                    provider.title()
                ),
            })
            continue

        for route in routes:
            try:
                candidate = normalize_route_candidate(
                    provider, profile, route
                )
            except RouteCandidateValidationError:
                provider_errors.append({
                    "provider": provider,
                    "error_type": "InvalidRouteCandidate",
                    "message": (
                        "{} returned a route that could not be normalized."
                        .format(provider.title())
                    ),
                })
                continue
            candidates.append(candidate)

    distinct_candidates = deduplicate_candidates(
        candidates,
        tolerance_meters=overlap_tolerance_meters,
        duplicate_threshold=duplicate_threshold,
        sample_interval_meters=sample_interval_meters,
    )
    selected_routes = distinct_candidates[:max_routes]

    if len(selected_routes) == max_routes:
        status = "complete"
    elif not selected_routes and provider_errors:
        status = "providers_unavailable"
    else:
        status = "insufficient_routes"

    return {
        "status": status,
        "requested_count": max_routes,
        "available_count": len(selected_routes),
        "routes": selected_routes,
        "provider_errors": provider_errors,
    }
