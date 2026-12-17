from decimal import Decimal

from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from risk_engine.risk_calculator import (
    calculate_weather_risk,
)

from .checkpoint_service import (
    InvalidCheckpointRequestError,
    build_route_checkpoint_weather,
)
from .hourly_risk_service import apply_hourly_risk
from .open_meteo_service import (
    OpenMeteoError,
    OpenMeteoTimeoutError,
)
from .serializers import (
    WeatherCheckpointRequestSerializer,
    WeatherRouteRiskRequestSerializer,
)


_METERS_PER_MILE = Decimal("1609.344")
_MILE_PRECISION = Decimal("0.000001")
_RISK_CATEGORIES = (
    "Low",
    "Moderate",
    "High",
    "Severe",
    "No Travel",
    "Unknown",
)


def _apply_route_risk_summaries(weather_result, input_routes, load_weight):
    """Apply each checkpoint's sampled risk to its following leg.

    This assumes checkpoint weather represents the entire following leg; it
    does not interpolate weather or risk continuously along that leg.
    """

    if len(weather_result["routes"]) != len(input_routes):
        raise ValueError(
            "Weather results could not be matched to every route."
        )

    for route_result, input_route in zip(
        weather_result["routes"], input_routes
    ):
        checkpoints = route_result["checkpoints"]
        if len(checkpoints) < 2:
            raise ValueError(
                "Each route must have at least two checkpoints."
            )

        total_route_miles = (
            Decimal(str(input_route["distance_meters"])) / _METERS_PER_MILE
        ).quantize(_MILE_PRECISION)
        checkpoint_distances = [
            Decimal(str(checkpoint["distance_from_origin_miles"])).quantize(
                _MILE_PRECISION
            )
            for checkpoint in checkpoints
        ]
        checkpoint_distances[0] = Decimal("0")
        checkpoint_distances[-1] = total_route_miles

        risk_miles = {
            category: Decimal("0")
            for category in _RISK_CATEGORIES
        }
        known_weather_miles = Decimal("0")
        weighted_risk_total = Decimal("0")

        for index, checkpoint in enumerate(checkpoints):
            weather = checkpoint.get("weather_at_eta") or {}
            risk = calculate_weather_risk(
                wind_mph=weather.get("wind_speed_mph"),
                rain_inches=weather.get("rain_inches_per_hour"),
                snow_inches=weather.get("snowfall_inches_per_hour"),
                load_weight=load_weight,
            )
            checkpoint["risk"] = risk

            if index == len(checkpoints) - 1:
                continue

            leg_miles = (
                checkpoint_distances[index + 1]
                - checkpoint_distances[index]
            )
            category = risk["overall_risk"]
            risk_miles[category] += leg_miles
            if category != "Unknown":
                known_weather_miles += leg_miles
                weighted_risk_total += (
                    leg_miles * Decimal(str(risk["risk_score"]))
                )

        average_risk_score = (
            weighted_risk_total / known_weather_miles
            if known_weather_miles
            else None
        )
        route_result["risk_summary"] = {
            "total_route_miles": float(total_route_miles),
            "risk_miles": {
                category: float(risk_miles[category])
                for category in _RISK_CATEGORIES
            },
            "known_weather_miles": float(known_weather_miles),
            "unknown_weather_miles": float(risk_miles["Unknown"]),
            "average_risk_score": (
                round(float(average_risk_score), 6)
                if average_risk_score is not None
                else None
            ),
        }

    return weather_result


@api_view(["POST"])
def route_checkpoint_weather(request):
    """Return hourly weather forecasts for checkpoints on supplied routes."""

    serializer = WeatherCheckpointRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    try:
        result = build_route_checkpoint_weather(
            routes=serializer.validated_data["routes"],
            departure_time=serializer.validated_data["departure_time"],
            interval_miles=serializer.validated_data["interval_miles"],
        )
    except InvalidCheckpointRequestError as error:
        return Response(
            {"error": str(error)},
            status=status.HTTP_400_BAD_REQUEST,
        )
    except OpenMeteoTimeoutError as error:
        return Response(
            {
                "error": {
                    "type": type(error).__name__,
                    "message": str(error),
                }
            },
            status=status.HTTP_504_GATEWAY_TIMEOUT,
        )
    except OpenMeteoError as error:
        return Response(
            {
                "error": {
                    "type": type(error).__name__,
                    "message": str(error),
                }
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )

    return Response(result, status=status.HTTP_200_OK)


@api_view(["POST"])
def route_weather_risk(request):
    """Return checkpoint weather and risk summaries for each candidate route."""

    serializer = WeatherRouteRiskRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    try:
        result = build_route_checkpoint_weather(
            routes=serializer.validated_data["routes"],
            departure_time=serializer.validated_data["departure_time"],
            interval_miles=serializer.validated_data["interval_miles"],
        )
        result = _apply_route_risk_summaries(
            result,
            serializer.validated_data["routes"],
            serializer.validated_data["load_weight"],
        )
    except InvalidCheckpointRequestError as error:
        return Response(
            {"error": str(error)},
            status=status.HTTP_400_BAD_REQUEST,
        )
    except OpenMeteoTimeoutError as error:
        return Response(
            {
                "error": {
                    "type": type(error).__name__,
                    "message": str(error),
                }
            },
            status=status.HTTP_504_GATEWAY_TIMEOUT,
        )
    except OpenMeteoError as error:
        return Response(
            {
                "error": {
                    "type": type(error).__name__,
                    "message": str(error),
                }
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )
    except ValueError:
        return Response(
            {
                "error": {
                    "type": "RouteRiskCalculationError",
                    "message": (
                        "Unable to calculate risk for the supplied routes."
                    ),
                }
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )

    result["load_weight"] = serializer.validated_data["load_weight"]
    return Response(result, status=status.HTTP_200_OK)


@api_view(["POST"])
def route_hourly_weather_risk(request):
    """Return hourly weather risk at sampled route checkpoints."""

    serializer = WeatherRouteRiskRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    try:
        result = build_route_checkpoint_weather(
            routes=serializer.validated_data["routes"],
            departure_time=serializer.validated_data["departure_time"],
            interval_miles=serializer.validated_data["interval_miles"],
        )
        result = apply_hourly_risk(
            result,
            serializer.validated_data["load_weight"],
        )
    except InvalidCheckpointRequestError as error:
        return Response(
            {"error": str(error)},
            status=status.HTTP_400_BAD_REQUEST,
        )
    except OpenMeteoTimeoutError as error:
        return Response(
            {
                "error": {
                    "type": type(error).__name__,
                    "message": str(error),
                }
            },
            status=status.HTTP_504_GATEWAY_TIMEOUT,
        )
    except OpenMeteoError as error:
        return Response(
            {
                "error": {
                    "type": type(error).__name__,
                    "message": str(error),
                }
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )
    except ValueError:
        return Response(
            {
                "error": {
                    "type": "HourlyRiskCalculationError",
                    "message": (
                        "Unable to calculate hourly risk for the supplied routes."
                    ),
                }
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )

    return Response(result, status=status.HTTP_200_OK)
