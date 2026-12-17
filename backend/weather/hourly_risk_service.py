from datetime import datetime, timedelta, timezone

from risk_engine.risk_calculator import calculate_weather_risk


_MAX_FORECAST_OFFSET_HOURS = 48


def _parse_forecast_time(value):
    if not isinstance(value, str):
        raise ValueError("Forecast timestamp is invalid.")

    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Forecast timestamp is invalid.") from None

    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("Forecast timestamp must include a timezone.")

    return timestamp.astimezone(timezone.utc)


def _format_forecast_time(timestamp):
    return timestamp.isoformat().replace("+00:00", "Z")


def apply_hourly_risk(weather_result, load_weight):
    """Add calculator-based risks to hourly weather at each checkpoint."""

    if not isinstance(weather_result, dict):
        raise ValueError("Weather result is invalid.")

    routes = weather_result.get("routes")
    if not isinstance(routes, list):
        raise ValueError("Weather result routes are invalid.")

    checkpoint_records = []
    all_timestamps = []
    for route in routes:
        if not isinstance(route, dict):
            raise ValueError("Weather route result is invalid.")
        checkpoints = route.get("checkpoints")
        if not isinstance(checkpoints, list):
            raise ValueError("Weather checkpoints are invalid.")

        for checkpoint in checkpoints:
            if not isinstance(checkpoint, dict):
                raise ValueError("Weather checkpoint is invalid.")
            hourly_forecast = checkpoint.pop("hourly_forecast", None)
            if not isinstance(hourly_forecast, list):
                raise ValueError("Hourly forecast is invalid.")

            parsed_records = []
            for record in hourly_forecast:
                if not isinstance(record, dict):
                    raise ValueError("Hourly forecast record is invalid.")
                timestamp = _parse_forecast_time(record.get("time_utc"))
                parsed_records.append((record, timestamp))
                all_timestamps.append(timestamp)
            checkpoint_records.append((checkpoint, parsed_records))

    if not all_timestamps:
        raise ValueError("Hourly forecast contains no timestamps.")

    forecast_start = min(all_timestamps)
    for checkpoint, parsed_records in checkpoint_records:
        records_by_offset = {}
        for record, timestamp in parsed_records:
            offset_seconds = (timestamp - forecast_start).total_seconds()
            if offset_seconds % 3600:
                raise ValueError("Hourly forecast timestamps are not aligned.")
            offset_hours = int(offset_seconds / 3600)
            if not 0 <= offset_hours <= _MAX_FORECAST_OFFSET_HOURS:
                continue
            if offset_hours in records_by_offset:
                raise ValueError("Hourly forecast contains duplicate timestamps.")
            records_by_offset[offset_hours] = record

        hourly_risk_forecast = []
        for offset_hours in range(_MAX_FORECAST_OFFSET_HOURS + 1):
            timestamp = forecast_start + timedelta(hours=offset_hours)
            source_record = records_by_offset.get(offset_hours)
            if source_record is None:
                hourly_record = {
                    "time_utc": _format_forecast_time(timestamp),
                    "forecast_status": "unavailable",
                    "wind_speed_mph": None,
                    "rain_inches_per_hour": None,
                    "precipitation_inches": None,
                    "snowfall_inches_per_hour": None,
                }
            else:
                hourly_record = dict(source_record)
            hourly_record["forecast_offset_hours"] = offset_hours
            hourly_record["risk"] = calculate_weather_risk(
                wind_mph=hourly_record.get("wind_speed_mph"),
                rain_inches=hourly_record.get("rain_inches_per_hour"),
                snow_inches=hourly_record.get("snowfall_inches_per_hour"),
                load_weight=load_weight,
            )
            hourly_risk_forecast.append(hourly_record)

        checkpoint["hourly_risk_forecast"] = hourly_risk_forecast

    weather_result["forecast_start_utc"] = _format_forecast_time(
        forecast_start
    )
    weather_result["forecast_reference"] = (
        "first_returned_utc_forecast_timestamp"
    )
    weather_result["forecast_hours"] = _MAX_FORECAST_OFFSET_HOURS
    weather_result["forecast_timezone"] = "UTC"
    weather_result["load_weight"] = load_weight
    return weather_result
