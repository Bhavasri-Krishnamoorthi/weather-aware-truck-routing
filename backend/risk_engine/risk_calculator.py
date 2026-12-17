
# risk_engine/risk_calculator.py

import math
from decimal import Decimal
from numbers import Real


RISK_SCORES = {
    "Low": 0,
    "Moderate": 1,
    "High": 2,
    "Severe": 3,
    "No Travel": 4,
    "Unknown": -1,
}


def _validate_measurement(name, value, allow_none=False):
    if value is None:
        if allow_none:
            return
        raise ValueError("{} is required.".format(name))

    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        raise ValueError("{} must be a numeric value.".format(name))

    if isinstance(value, Decimal):
        is_finite = value.is_finite()
    elif isinstance(value, int):
        is_finite = True
    else:
        try:
            is_finite = math.isfinite(value)
        except (OverflowError, TypeError):
            is_finite = False

    if not is_finite:
        raise ValueError("{} must be finite.".format(name))

    if value < 0:
        raise ValueError("{} cannot be negative.".format(name))


def classify_wind(wind_mph, load_weight):
    """Calculate wind risk using wind speed and truck load."""

    _validate_measurement("load_weight", load_weight)
    _validate_measurement("wind_mph", wind_mph, allow_none=True)

    if wind_mph is None:
        return "Unknown"

    if wind_mph >= 55:
        return "No Travel"

    if wind_mph >= 45:
        if load_weight > 30000:
            return "No Travel"
        return "Severe"

    if wind_mph >= 35:
        if load_weight > 40000:
            return "Severe"
        return "High"

    if wind_mph >= 25:
        return "Moderate"

    return "Low"


def classify_rain(rain_inches):
    """Calculate risk based on hourly rainfall."""

    _validate_measurement("rain_inches", rain_inches, allow_none=True)

    if rain_inches is None:
        return "Unknown"

    if rain_inches > 1.00:
        return "No Travel"
    elif rain_inches >= 0.50:
        return "Severe"
    elif rain_inches >= 0.25:
        return "High"
    elif rain_inches >= 0.10:
        return "Moderate"

    return "Low"


def classify_snow(snow_inches):
    """Calculate risk based on hourly snowfall."""

    _validate_measurement("snow_inches", snow_inches, allow_none=True)

    if snow_inches is None:
        return "Unknown"

    if snow_inches > 3.0:
        return "No Travel"
    elif snow_inches >= 2.0:
        return "Severe"
    elif snow_inches >= 1.0:
        return "High"
    elif snow_inches >= 0.5:
        return "Moderate"

    return "Low"


def calculate_weather_risk(
    wind_mph,
    rain_inches,
    snow_inches,
    load_weight
):
    """
    Calculate overall weather risk for one route checkpoint.

    Expected units:
    - Wind: mph
    - Rain: inches/hour
    - Snow: inches/hour
    - Load: pounds
    """

    wind_risk = classify_wind(wind_mph, load_weight)
    rain_risk = classify_rain(rain_inches)
    snow_risk = classify_snow(snow_inches)

    risks = {
        "wind": wind_risk,
        "rain": rain_risk,
        "snow": snow_risk,
    }

    # Ignore unknown weather measurements when finding
    # the highest known risk.
    known_risks = [
        risk for risk in risks.values()
        if risk != "Unknown"
    ]

    if not known_risks:
        overall_risk = "Unknown"
    else:
        overall_risk = max(
            known_risks,
            key=lambda risk: RISK_SCORES[risk]
        )

    return {
        "overall_risk": overall_risk,
        "risk_score": RISK_SCORES[overall_risk],
        "individual_risks": risks,
    }
