from routing.osrm_service import (
    InvalidOSRMCoordinatesError,
    OSRMAPIError,
    OSRMRequestError,
    OSRMResponseError,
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
    except InvalidOSRMCoordinatesError as error:
        print("Invalid test coordinates: {}".format(error))
        return 1
    except OSRMRequestError as error:
        print("Could not complete the OSRM request: {}".format(error))
        return 1
    except OSRMAPIError as error:
        print("OSRM API error: {}".format(error))
        return 1
    except OSRMResponseError as error:
        print("Invalid response from OSRM: {}".format(error))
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
