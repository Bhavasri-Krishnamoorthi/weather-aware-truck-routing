from django.urls import path

from .views import (
    route_checkpoint_weather,
    route_hourly_weather_risk,
    route_weather_risk,
)


urlpatterns = [
    path(
        "route-checkpoints/",
        route_checkpoint_weather,
        name="route-checkpoint-weather",
    ),
    path(
        "route-risk/",
        route_weather_risk,
        name="route-weather-risk",
    ),
    path(
        "route-hourly-risk/",
        route_hourly_weather_risk,
        name="route-hourly-weather-risk",
    ),
]
