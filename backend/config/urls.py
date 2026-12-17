
from django.contrib import admin
from django.urls import include, path
from django.http import JsonResponse


def health_check(request):
    return JsonResponse({
        "status": "success",
        "message": "Spotter AI Backend is running!",
        "application": "Weather-Aware Truck Routing",
        "version": "1.0.0"
    })


urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/health/", health_check),
    path("api/routing/", include("routing.urls")),
    path("api/weather/", include("weather.urls")),
]
