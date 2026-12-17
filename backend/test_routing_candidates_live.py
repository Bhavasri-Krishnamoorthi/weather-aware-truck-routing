from routing.candidate_service import collect_route_candidates
from routing.route_types import RouteCandidateValidationError


_METERS_PER_MILE = 1609.344


def main():
    try:
        result = collect_route_candidates(
            origin_latitude=13.0827,
            origin_longitude=80.2707,
            destination_latitude=12.9716,
            destination_longitude=77.5946,
        )
    except RouteCandidateValidationError as error:
        print("Invalid test coordinates: {}".format(error))
        return 1

    routes = result["routes"]
    route_count = result["available_count"]
    print("Routes returned: {}".format(route_count))

    for route in routes:
        distance_miles = route["distance_meters"] / _METERS_PER_MILE
        duration_minutes = route["duration_seconds"] / 60
        print(
            "{} | {:.2f} miles | {:.2f} minutes | {}".format(
                route["provider"],
                distance_miles,
                duration_minutes,
                route["route_id"],
            )
        )

    three_routes_available = route_count >= 3
    print(
        "Three qualifying routes obtained: {}".format(
            "Yes" if three_routes_available else "No"
        )
    )
    if not three_routes_available:
        print("Shortfall: {} route(s).".format(3 - route_count))

    for error in result["provider_errors"]:
        print(
            "Provider issue ({}): {}".format(
                error["provider"],
                error["message"],
            )
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
