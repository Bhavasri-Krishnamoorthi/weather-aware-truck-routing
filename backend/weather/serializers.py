import math
from datetime import datetime

from django.utils import timezone
from rest_framework import serializers


class RouteGeometrySerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=("LineString",))
    coordinates = serializers.ListField(
        child=serializers.ListField(
            child=serializers.FloatField(),
            min_length=2,
        ),
        min_length=2,
    )

    def validate_coordinates(self, coordinates):
        for position in coordinates:
            longitude, latitude = position[0], position[1]
            if not -180 <= longitude <= 180:
                raise serializers.ValidationError(
                    "Longitude must be between -180 and 180."
                )
            if not -90 <= latitude <= 90:
                raise serializers.ValidationError(
                    "Latitude must be between -90 and 90."
                )
        return coordinates


class RouteInputSerializer(serializers.Serializer):
    route_id = serializers.CharField()
    provider = serializers.CharField(required=False, allow_null=True)
    profile = serializers.CharField(required=False, allow_null=True)
    distance_meters = serializers.FloatField(min_value=0.000001)
    duration_seconds = serializers.FloatField(min_value=0)
    geometry = RouteGeometrySerializer()
    summary = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
    )


class WeatherCheckpointRequestSerializer(serializers.Serializer):
    routes = serializers.ListField(
        child=RouteInputSerializer(),
        min_length=1,
        max_length=3,
    )
    departure_time = serializers.CharField()
    interval_miles = serializers.IntegerField()

    def validate_departure_time(self, value):
        try:
            departure_time = datetime.fromisoformat(
                value.replace("Z", "+00:00")
            )
        except ValueError:
            raise serializers.ValidationError(
                "Use an ISO 8601 timestamp with a timezone."
            ) from None

        if (
            timezone.is_naive(departure_time)
            or departure_time.utcoffset() is None
        ):
            raise serializers.ValidationError(
                "The timestamp must include a timezone."
            )
        return departure_time

    def validate_interval_miles(self, value):
        if value not in (10, 25, 50):
            raise serializers.ValidationError(
                "interval_miles must be 10, 25, or 50."
            )
        return value


class LoadWeightField(serializers.FloatField):
    default_error_messages = {
        "invalid": "Load weight must be a numeric value.",
        "finite": "Load weight must be finite.",
    }

    def to_internal_value(self, data):
        if isinstance(data, bool) or not isinstance(data, (int, float)):
            self.fail("invalid")

        value = super().to_internal_value(data)
        if not math.isfinite(value):
            self.fail("finite")
        return value


class WeatherRouteRiskRequestSerializer(WeatherCheckpointRequestSerializer):
    load_weight = LoadWeightField(min_value=0)
