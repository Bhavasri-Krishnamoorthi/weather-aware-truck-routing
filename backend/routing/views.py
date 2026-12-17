from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .candidate_service import collect_route_candidates
from .geocoding_service import (
    GeocodingConfigurationError,
    GeocodingError,
    GeocodingTimeoutError,
    search_places,
)
from .recommendation_service import recommend_routes
from .serializers import (
    PlaceSearchQuerySerializer,
    RecommendationRequestSerializer,
    RouteCandidatesRequestSerializer,
)


@api_view(["GET"])
def place_search(request):
    """Search for places using the configured backend geocoding provider."""

    serializer = PlaceSearchQuerySerializer(data=request.query_params)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    query = serializer.validated_data["q"]
    try:
        results = search_places(
            query,
            limit=serializer.validated_data["limit"],
        )
    except GeocodingConfigurationError:
        return Response(
            {
                "error": "geocoding_not_configured",
                "message": "Place search is not configured.",
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    except GeocodingTimeoutError:
        return Response(
            {
                "error": "geocoding_timeout",
                "message": "The place search provider timed out.",
            },
            status=status.HTTP_504_GATEWAY_TIMEOUT,
        )
    except GeocodingError:
        return Response(
            {
                "error": "geocoding_unavailable",
                "message": "The place search provider could not complete the request.",
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )

    return Response(
        {
            "query": query,
            "results": results,
        },
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
def route_candidates(request):
    """Return normalized route candidates from the configured providers."""

    serializer = RouteCandidatesRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    result = collect_route_candidates(**serializer.validated_data)
    response_status = (
        status.HTTP_502_BAD_GATEWAY
        if result["status"] == "providers_unavailable"
        else status.HTTP_200_OK
    )
    return Response(result, status=response_status)


@api_view(["POST"])
def route_recommendations(request):
    """Rank supplied route candidates using their existing risk summaries."""

    serializer = RecommendationRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    result = recommend_routes(
        candidates=serializer.validated_data["candidates"],
        risk_summaries=serializer.validated_data["risk_summaries"],
    )
    return Response(result, status=status.HTTP_200_OK)
