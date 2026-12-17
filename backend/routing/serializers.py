import math

from rest_framework import serializers


class FiniteFloatField(serializers.FloatField):
    default_error_messages = {
        "invalid": "A finite numeric value is required.",
        "finite": "A finite numeric value is required.",
    }

    def to_internal_value(self, data):
        if isinstance(data, bool) or not isinstance(data, (int, float)):
            self.fail("invalid")
        value = super().to_internal_value(data)
        if not math.isfinite(value):
            self.fail("finite")
        return value


class RouteGeometrySerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=("LineString",))
    coordinates = serializers.ListField(
        child=serializers.ListField(
            child=FiniteFloatField(),
            min_length=2,
            max_length=2,
        ),
        min_length=2,
    )

    def validate_coordinates(self, coordinates):
        for longitude, latitude in coordinates:
            if not -180 <= longitude <= 180:
                raise serializers.ValidationError(
                    "Longitude must be between -180 and 180."
                )
            if not -90 <= latitude <= 90:
                raise serializers.ValidationError(
                    "Latitude must be between -90 and 90."
                )
        if not any(
            position != coordinates[0]
            for position in coordinates[1:]
        ):
            raise serializers.ValidationError(
                "Route geometry must describe a non-zero-length path."
            )
        return coordinates


class RouteCandidateSerializer(serializers.Serializer):
    route_id = serializers.CharField()
    provider = serializers.CharField()
    provider_route_id = serializers.CharField()
    profile = serializers.CharField()
    distance_meters = FiniteFloatField(min_value=0.000001)
    duration_seconds = FiniteFloatField(min_value=0)
    geometry = RouteGeometrySerializer()
    summary = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
    )


class RiskSummaryInputSerializer(serializers.Serializer):
    route_id = serializers.CharField()
    risk_summary = serializers.JSONField(
        required=False,
        allow_null=True,
    )


class RecommendationRequestSerializer(serializers.Serializer):
    candidates = serializers.ListField(
        child=RouteCandidateSerializer(),
        max_length=3,
    )
    risk_summaries = serializers.ListField(
        child=RiskSummaryInputSerializer(),
        required=False,
        default=list,
    )

    def validate_candidates(self, candidates):
        route_ids = [candidate["route_id"] for candidate in candidates]
        if len(route_ids) != len(set(route_ids)):
            raise serializers.ValidationError(
                "Candidate route_id values must be unique."
            )
        return candidates


class RouteCandidatesRequestSerializer(serializers.Serializer):
    origin_latitude = FiniteFloatField(min_value=-90, max_value=90)
    origin_longitude = FiniteFloatField(min_value=-180, max_value=180)
    destination_latitude = FiniteFloatField(min_value=-90, max_value=90)
    destination_longitude = FiniteFloatField(min_value=-180, max_value=180)
    max_routes = serializers.IntegerField(
        min_value=1,
        max_value=3,
        required=False,
        default=3,
    )


class PlaceSearchQuerySerializer(serializers.Serializer):
    q = serializers.CharField(
        min_length=1,
        max_length=200,
        trim_whitespace=True,
    )
    limit = serializers.IntegerField(
        min_value=1,
        max_value=10,
        required=False,
        default=5,
    )
