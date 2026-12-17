import math
from datetime import datetime, timedelta, timezone

from .open_meteo_service import (
    OpenMeteoResponseError,
    fetch_hourly_forecasts,
)


_METERS_PER_MILE = 1609.344
_EARTH_RADIUS_METERS = 6371008.8
_ALLOWED_INTERVALS_MILES = (10, 25, 50)
_WEATHER_FIELDS = (
    "wind_speed_mph",
    "rain_inches_per_hour",
    "precipitation_inches",
    "snowfall_inches_per_hour",
)


class InvalidCheckpointRequestError(ValueError):
    """Raised when a route, departure time, or interval is invalid."""


def _parse_utc_datetime(value):
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise InvalidCheckpointRequestError(
                "departure_time must be an ISO 8601 timestamp."
            ) from None
    else:
        raise InvalidCheckpointRequestError(
            "departure_time must be an ISO 8601 timestamp."
        )

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise InvalidCheckpointRequestError(
            "departure_time must include a timezone."
        )
    return parsed.astimezone(timezone.utc)


def _validate_interval(interval_miles):
    if (
        isinstance(interval_miles, bool)
        or not isinstance(interval_miles, int)
        or interval_miles not in _ALLOWED_INTERVALS_MILES
    ):
        raise InvalidCheckpointRequestError(
            "interval_miles must be 10, 25, or 50."
        )


def _validate_route(route):
    if not isinstance(route, dict):
        raise InvalidCheckpointRequestError("Each route must be an object.")

    route_id = route.get("route_id")
    geometry = route.get("geometry")
    if not isinstance(route_id, str) or not route_id:
        raise InvalidCheckpointRequestError(
            "Each route must include a route_id."
        )
    if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
        raise InvalidCheckpointRequestError(
            "Each route must include a GeoJSON LineString geometry."
        )

    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        raise InvalidCheckpointRequestError(
            "Route geometry must contain at least two coordinates."
        )

    validated_coordinates = []
    for position in coordinates:
        if not isinstance(position, (list, tuple)) or len(position) < 2:
            raise InvalidCheckpointRequestError(
                "Route geometry contains an invalid coordinate."
            )
        longitude, latitude = position[0], position[1]
        if (
            isinstance(longitude, bool)
            or isinstance(latitude, bool)
            or not isinstance(longitude, (int, float))
            or not isinstance(latitude, (int, float))
            or not math.isfinite(longitude)
            or not math.isfinite(latitude)
            or not -180 <= longitude <= 180
            or not -90 <= latitude <= 90
        ):
            raise InvalidCheckpointRequestError(
                "Route geometry contains an invalid coordinate."
            )
        validated_coordinates.append((float(longitude), float(latitude)))

    distance_meters = route.get("distance_meters")
    duration_seconds = route.get("duration_seconds")
    if (
        isinstance(distance_meters, bool)
        or not isinstance(distance_meters, (int, float))
        or not math.isfinite(distance_meters)
        or distance_meters <= 0
    ):
        raise InvalidCheckpointRequestError(
            "Each route must have a positive distance_meters value."
        )
    if (
        isinstance(duration_seconds, bool)
        or not isinstance(duration_seconds, (int, float))
        or not math.isfinite(duration_seconds)
        or duration_seconds < 0
    ):
        raise InvalidCheckpointRequestError(
            "Each route must have a non-negative duration_seconds value."
        )

    return validated_coordinates, float(distance_meters), float(duration_seconds)


def _haversine_distance(point_a, point_b):
    longitude_a, latitude_a = map(math.radians, point_a)
    longitude_b, latitude_b = map(math.radians, point_b)
    latitude_delta = latitude_b - latitude_a
    longitude_delta = longitude_b - longitude_a
    longitude_delta = (longitude_delta + math.pi) % (2 * math.pi) - math.pi

    value = (
        math.sin(latitude_delta / 2) ** 2
        + math.cos(latitude_a)
        * math.cos(latitude_b)
        * math.sin(longitude_delta / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_METERS * math.asin(
        math.sqrt(min(1.0, value))
    )


def _interpolate_great_circle(start, end, fraction):
    if fraction <= 0:
        return [start[0], start[1]]
    if fraction >= 1:
        return [end[0], end[1]]

    longitude_a, latitude_a = map(math.radians, start)
    longitude_b, latitude_b = map(math.radians, end)

    vector_a = (
        math.cos(latitude_a) * math.cos(longitude_a),
        math.cos(latitude_a) * math.sin(longitude_a),
        math.sin(latitude_a),
    )
    vector_b = (
        math.cos(latitude_b) * math.cos(longitude_b),
        math.cos(latitude_b) * math.sin(longitude_b),
        math.sin(latitude_b),
    )

    dot_product = sum(a * b for a, b in zip(vector_a, vector_b))
    angle = math.acos(max(-1.0, min(1.0, dot_product)))
    if angle < 1e-12:
        return [
            start[0] + (end[0] - start[0]) * fraction,
            start[1] + (end[1] - start[1]) * fraction,
        ]

    sine_angle = math.sin(angle)
    weight_a = math.sin((1 - fraction) * angle) / sine_angle
    weight_b = math.sin(fraction * angle) / sine_angle
    x = weight_a * vector_a[0] + weight_b * vector_b[0]
    y = weight_a * vector_a[1] + weight_b * vector_b[1]
    z = weight_a * vector_a[2] + weight_b * vector_b[2]

    longitude = math.degrees(math.atan2(y, x))
    latitude = math.degrees(math.atan2(z, math.sqrt(x * x + y * y)))
    return [longitude, latitude]


def _point_at_fraction(coordinates, segment_lengths, total_length, fraction):
    if fraction <= 0:
        return [coordinates[0][0], coordinates[0][1]]
    if fraction >= 1:
        return [coordinates[-1][0], coordinates[-1][1]]

    target_distance = total_length * fraction
    traversed_distance = 0.0
    for index, segment_length in enumerate(segment_lengths):
        if segment_length <= 0:
            continue
        if traversed_distance + segment_length >= target_distance:
            segment_fraction = (
                target_distance - traversed_distance
            ) / segment_length
            return _interpolate_great_circle(
                coordinates[index],
                coordinates[index + 1],
                segment_fraction,
            )
        traversed_distance += segment_length

    return [coordinates[-1][0], coordinates[-1][1]]


def generate_route_checkpoints(route, departure_time, interval_miles):
    """Generate route checkpoints and proportional estimated arrival times."""

    _validate_interval(interval_miles)
    departure_utc = _parse_utc_datetime(departure_time)
    coordinates, route_distance_meters, duration_seconds = _validate_route(
        route
    )

    segment_lengths = [
        _haversine_distance(start, end)
        for start, end in zip(coordinates, coordinates[1:])
    ]
    geometry_length_meters = sum(segment_lengths)
    if geometry_length_meters <= 0:
        raise InvalidCheckpointRequestError(
            "Route geometry must have a non-zero length."
        )

    interval_meters = interval_miles * _METERS_PER_MILE
    distances = [0.0]
    next_distance = interval_meters
    while next_distance < route_distance_meters:
        distances.append(next_distance)
        next_distance += interval_meters
    if not math.isclose(
        distances[-1], route_distance_meters, abs_tol=0.01
    ):
        distances.append(route_distance_meters)
    else:
        distances[-1] = route_distance_meters

    checkpoints = []
    for index, distance_meters in enumerate(distances):
        fraction = distance_meters / route_distance_meters
        location = _point_at_fraction(
            coordinates,
            segment_lengths,
            geometry_length_meters,
            fraction,
        )
        eta = departure_utc + timedelta(
            seconds=duration_seconds * fraction
        )
        checkpoints.append({
            "checkpoint_id": "{}:checkpoint-{}".format(
                route["route_id"], index
            ),
            "distance_from_origin_meters": distance_meters,
            "distance_from_origin_miles": (
                distance_meters / _METERS_PER_MILE
            ),
            "latitude": location[1],
            "longitude": location[0],
            "estimated_arrival_utc": eta.isoformat().replace(
                "+00:00", "Z"
            ),
        })

    return checkpoints


def _empty_weather(status, reason=None):
    result = {field: None for field in _WEATHER_FIELDS}
    result["status"] = status
    if reason:
        result["reason"] = reason
    return result


def match_forecast_to_eta(hourly_forecast, estimated_arrival_utc):
    """Select the nearest hourly record without extrapolating past the window."""

    if not hourly_forecast:
        return _empty_weather("unavailable", "forecast_data_missing")

    eta = _parse_utc_datetime(estimated_arrival_utc)
    parsed_records = []
    for record in hourly_forecast:
        try:
            timestamp = _parse_utc_datetime(record.get("time_utc"))
        except InvalidCheckpointRequestError:
            raise OpenMeteoResponseError(
                "Forecast data contains an invalid timestamp."
            ) from None
        parsed_records.append((timestamp, record))

    parsed_records.sort(key=lambda item: item[0])
    if eta < parsed_records[0][0] or eta > parsed_records[-1][0]:
        return _empty_weather("unavailable", "outside_forecast_window")

    timestamp, record = min(
        parsed_records,
        key=lambda item: abs(item[0] - eta),
    )
    if abs(timestamp - eta) > timedelta(minutes=30):
        return _empty_weather("unavailable", "outside_forecast_window")

    result = {
        field: record.get(field)
        for field in _WEATHER_FIELDS
    }
    available_values = [
        result[field] for field in _WEATHER_FIELDS
        if result[field] is not None
    ]
    if not available_values:
        result["status"] = "unavailable"
    elif len(available_values) < len(_WEATHER_FIELDS):
        result["status"] = "partial"
    else:
        result["status"] = "available"
    result["forecast_time_utc"] = timestamp.isoformat().replace(
        "+00:00", "Z"
    )
    result["forecast_offset_hours"] = record.get(
        "forecast_offset_hours"
    )
    return result


def build_route_checkpoint_weather(
    routes,
    departure_time,
    interval_miles,
    timeout=10,
):
    """Generate checkpoints and attach hourly forecasts at each checkpoint."""

    if not isinstance(routes, (list, tuple)) or not routes:
        raise InvalidCheckpointRequestError(
            "At least one route is required."
        )
    if len(routes) > 3:
        raise InvalidCheckpointRequestError(
            "At most three routes may be forecast at once."
        )

    route_results = []
    locations = []
    for route in routes:
        checkpoints = generate_route_checkpoints(
            route, departure_time, interval_miles
        )
        route_results.append({
            "route_id": route["route_id"],
            "provider": route.get("provider"),
            "profile": route.get("profile"),
            "checkpoints": checkpoints,
        })
        locations.extend(
            {
                "latitude": checkpoint["latitude"],
                "longitude": checkpoint["longitude"],
            }
            for checkpoint in checkpoints
        )

    forecasts = fetch_hourly_forecasts(locations, timeout=timeout)
    if len(forecasts) != len(locations):
        raise OpenMeteoResponseError(
            "Forecast results could not be matched to all checkpoints."
        )

    forecast_index = 0
    for route_result in route_results:
        for checkpoint in route_result["checkpoints"]:
            forecast = forecasts[forecast_index]
            forecast_index += 1
            checkpoint["hourly_forecast"] = forecast["hourly"]
            checkpoint["weather_at_eta"] = match_forecast_to_eta(
                forecast["hourly"],
                checkpoint["estimated_arrival_utc"],
            )
            checkpoint["weather_missing_variables"] = (
                forecast["missing_variables"]
            )

    return {
        "status": "complete",
        "interval_miles": interval_miles,
        "forecast_timezone": "UTC",
        "forecast_hours": 48,
        "routes": route_results,
    }
