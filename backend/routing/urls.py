from django.urls import path

from .views import place_search, route_candidates, route_recommendations


urlpatterns = [
    path(
        "places/",
        place_search,
        name="place-search",
    ),
    path(
        "candidates/",
        route_candidates,
        name="route-candidates",
    ),
    path(
        "recommendations/",
        route_recommendations,
        name="route-recommendations",
    ),
]
