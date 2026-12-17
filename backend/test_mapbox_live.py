from routing.mapbox_service import (
    InvalidCoordinatesError,
    MapboxServiceError,
    get_routes,
)


def main():
    try:
        routes = get_routes(
            origin_latitude=13.0827,
            origin_longitude=80.2707,
            destination_latitude=12.9716,
            destination_longitude=77.5946,
        )
    except InvalidCoordinatesError as error:
        print("Invalid test coordinates: {}".format(error))
        return 1
    except MapboxServiceError as error:
        print("Mapbox Directions integration test failed: {}".format(error))
        return 1

    print("Routes returned: {}".format(len(routes)))
    for route_number, route in enumerate(routes, start=1):
        coordinate_count = len(route["geometry_coordinates"])
        print(
            "Route {}: {:.2f} miles, {:.2f} minutes, "
            "{} GeoJSON coordinates".format(
                route_number,
                route["distance_miles"],
                route["duration_minutes"],
                coordinate_count,
            )
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
