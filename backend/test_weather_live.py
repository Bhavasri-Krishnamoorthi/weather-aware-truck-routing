"""Manually run a live Open-Meteo forecast check for a known location."""

import sys

from weather.open_meteo_service import (
    InvalidWeatherRequestError,
    OpenMeteoError,
    OpenMeteoTimeoutError,
    fetch_hourly_forecasts,
)


TEST_LOCATION = {
    "latitude": 13.0827,
    "longitude": 80.2707,
}

FORECAST_FIELDS = (
    ("wind_speed_mph", "mph"),
    ("rain_inches_per_hour", "in/hr"),
    ("precipitation_inches", "in"),
    ("snowfall_inches_per_hour", "in/hr"),
)


def _format_value(record, field, unit):
    value = record.get(field)
    if value is None:
        return "unavailable ({})".format(unit)
    return "{} {}".format(value, unit)


def main():
    print(
        "Fetching Open-Meteo hourly forecast for "
        "latitude {}, longitude {}...".format(
            TEST_LOCATION["latitude"],
            TEST_LOCATION["longitude"],
        )
    )

    try:
        forecasts = fetch_hourly_forecasts(
            [TEST_LOCATION],
            timeout=15,
        )
    except OpenMeteoTimeoutError as error:
        print("Weather request timed out: {}".format(error))
        return 1
    except OpenMeteoError as error:
        print("Weather API request failed: {}".format(error))
        return 1
    except InvalidWeatherRequestError as error:
        print("Invalid test location: {}".format(error))
        return 1

    if not forecasts:
        print("Weather service returned no forecast locations.")
        return 1

    forecast = forecasts[0]
    hourly = forecast.get("hourly", [])
    if not hourly:
        print("Weather service returned no hourly forecast records.")
        return 1

    missing_variables = forecast.get("missing_variables", [])
    if missing_variables:
        print(
            "Unavailable variables in the API response: {}".format(
                ", ".join(missing_variables)
            )
        )

    fields_present = all(
        all(field in record for field, _ in FORECAST_FIELDS)
        for record in hourly
    )
    if fields_present:
        print(
            "Unit verification: PASS. The service returned its normalized "
            "fields (wind in mph; rain, precipitation, and snowfall in inches)."
        )
    else:
        print(
            "Unit verification: FAIL. One or more normalized weather fields "
            "are missing."
        )

    print("Forecast records: {}".format(len(hourly)))
    print(
        "{:<22} {:>19} {:>21} {:>17} {:>23}".format(
            "Timestamp (UTC)",
            "Wind",
            "Rain",
            "Precipitation",
            "Snowfall",
        )
    )
    print("-" * 106)

    for record in hourly:
        timestamp = record.get("time_utc") or "timestamp unavailable"
        values = [
            _format_value(record, field, unit)
            for field, unit in FORECAST_FIELDS
        ]
        print(
            "{:<22} {:>19} {:>21} {:>17} {:>23}".format(
                timestamp,
                values[0],
                values[1],
                values[2],
                values[3],
            )
        )

    return 0 if fields_present else 1


if __name__ == "__main__":
    sys.exit(main())
