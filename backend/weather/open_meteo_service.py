import math
import random
import time
from datetime import datetime, timezone
from decimal import Decimal
from email.utils import parsedate_to_datetime
from numbers import Real

import requests


_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_REQUESTED_HOURS = 49
_BATCH_SIZE = 25
_MAX_429_RETRIES = 3
_MAX_RETRY_WAIT_SECONDS = 10.0
_RETRY_BACKOFF_BASE_SECONDS = 0.5
_RETRY_BACKOFF_CAP_SECONDS = 4.0
_HOURLY_VARIABLES = (
    "wind_speed_10m",
    "rain",
    "precipitation",
    "snowfall",
)
_VARIABLE_NAMES = {
    "wind_speed_10m": "wind_speed_mph",
    "rain": "rain_inches_per_hour",
    "precipitation": "precipitation_inches",
    "snowfall": "snowfall_inches_per_hour",
}


class OpenMeteoError(Exception):
    """Base exception for Open-Meteo forecast errors."""


class OpenMeteoRequestError(OpenMeteoError):
    """Raised when a request to Open-Meteo fails."""


class OpenMeteoTimeoutError(OpenMeteoRequestError):
    """Raised when an Open-Meteo request times out."""


class OpenMeteoHTTPError(OpenMeteoRequestError):
    """Raised when Open-Meteo returns an HTTP error."""


class OpenMeteoAPIError(OpenMeteoError):
    """Raised when Open-Meteo reports an API error."""


class OpenMeteoResponseError(OpenMeteoError):
    """Raised when Open-Meteo returns malformed data."""


class InvalidWeatherRequestError(ValueError):
    """Raised when forecast coordinates or request settings are invalid."""


def _numeric_value(name, value, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        raise InvalidWeatherRequestError(
            "{} must be numeric.".format(name)
        )

    try:
        numeric_value = float(value)
    except (OverflowError, TypeError, ValueError):
        raise InvalidWeatherRequestError(
            "{} must be finite.".format(name)
        ) from None

    if (
        not math.isfinite(numeric_value)
        or numeric_value < minimum
        or numeric_value > maximum
    ):
        raise InvalidWeatherRequestError(
            "{} is outside the valid range.".format(name)
        )

    return numeric_value


def _validate_locations(locations):
    if not isinstance(locations, (list, tuple)) or not locations:
        raise InvalidWeatherRequestError(
            "At least one forecast location is required."
        )

    validated = []
    for location in locations:
        if not isinstance(location, dict):
            raise InvalidWeatherRequestError(
                "Each forecast location must be an object."
            )
        validated.append({
            "latitude": _numeric_value(
                "latitude", location.get("latitude"), -90, 90
            ),
            "longitude": _numeric_value(
                "longitude", location.get("longitude"), -180, 180
            ),
        })
    return validated


def _format_coordinate(value):
    return "{:.6f}".format(value)


def _parse_timestamp(value):
    if not isinstance(value, str):
        raise OpenMeteoResponseError(
            "Open-Meteo returned an invalid hourly timestamp."
        )

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise OpenMeteoResponseError(
            "Open-Meteo returned an invalid hourly timestamp."
        ) from None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _unit_multiplier(variable, unit):
    normalized_unit = unit.strip().lower().replace(" ", "")

    if variable == "wind_speed_10m":
        multipliers = {
            "mph": 1.0,
            "km/h": 1 / 1.609344,
            "kmh": 1 / 1.609344,
            "m/s": 2.2369362921,
            "kn": 1.150779448,
            "knot": 1.150779448,
        }
    else:
        multipliers = {
            "inch": 1.0,
            "in": 1.0,
            "mm": 1 / 25.4,
            "cm": 1 / 2.54,
        }

    multiplier = multipliers.get(normalized_unit)
    if multiplier is None:
        raise OpenMeteoResponseError(
            "Open-Meteo returned an unsupported unit for {}.".format(
                variable
            )
        )
    return multiplier


def _normalize_value(value, variable, unit):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        return None

    try:
        numeric_value = float(value)
    except (OverflowError, TypeError, ValueError):
        return None

    if not math.isfinite(numeric_value) or numeric_value < 0:
        return None

    return numeric_value * _unit_multiplier(variable, unit)


def _parse_location_forecast(payload, requested_location):
    if not isinstance(payload, dict):
        raise OpenMeteoResponseError(
            "Open-Meteo returned an invalid location response."
        )
    if payload.get("error"):
        raise OpenMeteoAPIError(
            "Open-Meteo rejected a forecast request."
        )

    hourly = payload.get("hourly")
    units = payload.get("hourly_units")
    if not isinstance(hourly, dict):
        raise OpenMeteoResponseError(
            "Open-Meteo response did not contain hourly data."
        )
    if not isinstance(units, dict):
        raise OpenMeteoResponseError(
            "Open-Meteo response did not contain hourly units."
        )

    raw_times = hourly.get("time")
    if not isinstance(raw_times, list) or not raw_times:
        raise OpenMeteoResponseError(
            "Open-Meteo response did not contain hourly timestamps."
        )
    times = [_parse_timestamp(value) for value in raw_times]

    raw_values = {}
    missing_variables = []
    for variable in _HOURLY_VARIABLES:
        values = hourly.get(variable)
        if values is None:
            raw_values[variable] = [None] * len(times)
            missing_variables.append(variable)
            continue
        if not isinstance(values, list) or len(values) != len(times):
            raise OpenMeteoResponseError(
                "Open-Meteo returned mismatched hourly values."
            )
        raw_values[variable] = values

    hourly_forecast = []
    first_time = times[0]
    for index, forecast_time in enumerate(times):
        forecast = {
            "time_utc": forecast_time.isoformat().replace("+00:00", "Z"),
            "forecast_offset_hours": (
                forecast_time - first_time
            ).total_seconds() / 3600,
        }
        for variable, output_name in _VARIABLE_NAMES.items():
            value = raw_values[variable][index]
            unit = units.get(variable)
            if value is not None and not isinstance(unit, str):
                raise OpenMeteoResponseError(
                    "Open-Meteo response is missing variable units."
                )
            forecast[output_name] = (
                _normalize_value(value, variable, unit)
                if value is not None
                else None
            )
        hourly_forecast.append(forecast)

    return {
        "latitude": requested_location["latitude"],
        "longitude": requested_location["longitude"],
        "resolved_latitude": payload.get("latitude"),
        "resolved_longitude": payload.get("longitude"),
        "missing_variables": missing_variables,
        "hourly": hourly_forecast,
    }


def _retry_after_seconds(response):
    headers = getattr(response, "headers", {}) or {}
    retry_after = headers.get("Retry-After")
    if retry_after is None:
        return None

    try:
        return max(0.0, float(retry_after))
    except (TypeError, ValueError):
        try:
            retry_time = parsedate_to_datetime(retry_after)
        except (TypeError, ValueError, OverflowError):
            return None

        if retry_time.tzinfo is None:
            retry_time = retry_time.replace(tzinfo=timezone.utc)
        return max(
            0.0,
            (retry_time - datetime.now(timezone.utc)).total_seconds(),
        )


def _http_status_code(error):
    error_response = getattr(error, "response", None)
    return getattr(error_response, "status_code", None)


def _request_batch(locations, timeout):
    params = {
        "latitude": ",".join(
            _format_coordinate(location["latitude"])
            for location in locations
        ),
        "longitude": ",".join(
            _format_coordinate(location["longitude"])
            for location in locations
        ),
        "hourly": ",".join(_HOURLY_VARIABLES),
        "forecast_hours": _REQUESTED_HOURS,
        "timezone": "UTC",
        "timeformat": "iso8601",
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
    }

    retry_count = 0
    total_retry_wait = 0.0
    while True:
        try:
            response = requests.get(
                _FORECAST_URL,
                params=params,
                timeout=timeout,
            )
            response.raise_for_status()
            break
        except requests.Timeout:
            raise OpenMeteoTimeoutError(
                "Open-Meteo forecast request timed out."
            ) from None
        except requests.HTTPError as error:
            status_code = _http_status_code(error)
            if status_code != 429:
                if status_code is None:
                    raise OpenMeteoHTTPError(
                        "Open-Meteo returned an HTTP error."
                    ) from None
                raise OpenMeteoHTTPError(
                    "Open-Meteo returned HTTP status {}.".format(status_code)
                ) from None

            if retry_count >= _MAX_429_RETRIES:
                raise OpenMeteoHTTPError(
                    "Open-Meteo rate limit persisted after bounded retries "
                    "(HTTP status 429)."
                ) from None

            retry_after = _retry_after_seconds(
                getattr(error, "response", None)
            )
            if retry_after is None:
                backoff_cap = min(
                    _RETRY_BACKOFF_CAP_SECONDS,
                    _RETRY_BACKOFF_BASE_SECONDS * (2 ** retry_count),
                )
                wait_seconds = random.uniform(0.0, backoff_cap)
            else:
                wait_seconds = retry_after

            if (
                total_retry_wait + wait_seconds
                > _MAX_RETRY_WAIT_SECONDS
            ):
                raise OpenMeteoHTTPError(
                    "Open-Meteo rate limit requested a wait beyond the "
                    "configured retry limit (HTTP status 429)."
                ) from None

            time.sleep(wait_seconds)
            total_retry_wait += wait_seconds
            retry_count += 1
        except requests.RequestException:
            raise OpenMeteoRequestError(
                "Open-Meteo forecast request failed."
            ) from None

    try:
        payload = response.json()
    except ValueError:
        raise OpenMeteoResponseError(
            "Open-Meteo returned invalid JSON."
        ) from None

    if isinstance(payload, dict) and payload.get("error"):
        raise OpenMeteoAPIError(
            "Open-Meteo rejected the forecast request."
        )

    if len(locations) == 1 and isinstance(payload, dict):
        payloads = [payload]
    elif isinstance(payload, list):
        payloads = payload
    else:
        raise OpenMeteoResponseError(
            "Open-Meteo returned an unexpected batch response."
        )

    if len(payloads) != len(locations):
        raise OpenMeteoResponseError(
            "Open-Meteo returned a different number of locations."
        )

    return [
        _parse_location_forecast(location_payload, requested_location)
        for location_payload, requested_location in zip(
            payloads, locations
        )
    ]


def fetch_hourly_forecasts(locations, timeout=10):
    """Fetch up to 49 UTC hourly forecast records for each location."""

    validated_locations = _validate_locations(locations)
    unique_locations = []
    unique_keys = []
    location_indexes = {}
    for location in validated_locations:
        key = (
            _format_coordinate(location["latitude"]),
            _format_coordinate(location["longitude"]),
        )
        if key not in location_indexes:
            location_indexes[key] = len(unique_locations)
            unique_locations.append({
                "latitude": float(key[0]),
                "longitude": float(key[1]),
            })
        unique_keys.append(key)

    unique_forecasts = []
    for batch_start in range(0, len(unique_locations), _BATCH_SIZE):
        batch = unique_locations[
            batch_start:batch_start + _BATCH_SIZE
        ]
        unique_forecasts.extend(_request_batch(batch, timeout))

    return [
        unique_forecasts[location_indexes[key]]
        for key in unique_keys
    ]
