import math


_EARTH_RADIUS_METERS = 6371008.8


class RouteGeometryError(ValueError):
    """Raised when a route geometry cannot be compared."""


def _validate_positive_number(name, value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("{} must be a positive number.".format(name))
    if not math.isfinite(value) or value <= 0:
        raise ValueError("{} must be a positive number.".format(name))


def _haversine_distance(point_a, point_b):
    longitude_a, latitude_a = map(math.radians, point_a)
    longitude_b, latitude_b = map(math.radians, point_b)
    latitude_delta = latitude_b - latitude_a
    longitude_delta = longitude_b - longitude_a
    longitude_delta = (longitude_delta + math.pi) % (2 * math.pi) - math.pi

    haversine = (
        math.sin(latitude_delta / 2) ** 2
        + math.cos(latitude_a)
        * math.cos(latitude_b)
        * math.sin(longitude_delta / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_METERS * math.asin(
        math.sqrt(min(1.0, haversine))
    )


def _coordinates_from_geometry(geometry):
    if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
        raise RouteGeometryError("Route geometry must be a GeoJSON LineString.")

    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        raise RouteGeometryError(
            "Route geometry must contain at least two coordinates."
        )
    return coordinates


def _interpolate_position(start, end, fraction):
    longitude_delta = ((end[0] - start[0] + 180) % 360) - 180
    longitude = start[0] + longitude_delta * fraction
    longitude = ((longitude + 180) % 360) - 180
    latitude = start[1] + (end[1] - start[1]) * fraction
    return longitude, latitude


def _resample_route(coordinates, sample_interval_meters):
    samples = [tuple(coordinates[0][:2])]
    cumulative_distance = 0.0
    next_sample_distance = sample_interval_meters

    for start, end in zip(coordinates, coordinates[1:]):
        segment_length = _haversine_distance(start, end)
        if segment_length <= 0:
            continue

        segment_end_distance = cumulative_distance + segment_length
        while next_sample_distance < segment_end_distance:
            fraction = (
                next_sample_distance - cumulative_distance
            ) / segment_length
            samples.append(_interpolate_position(start, end, fraction))
            next_sample_distance += sample_interval_meters

        cumulative_distance = segment_end_distance

    final_position = tuple(coordinates[-1][:2])
    if _haversine_distance(samples[-1], final_position) > 0.01:
        samples.append(final_position)

    if cumulative_distance <= 0:
        raise RouteGeometryError("Route geometry has no measurable length.")

    return samples, cumulative_distance


def _project_points(points, reference_longitude, reference_latitude):
    latitude_scale = math.cos(math.radians(reference_latitude))
    projected = []
    for longitude, latitude in points:
        longitude_delta = (
            (longitude - reference_longitude + 180) % 360
        ) - 180
        x = (
            _EARTH_RADIUS_METERS
            * math.radians(longitude_delta)
            * latitude_scale
        )
        y = (
            _EARTH_RADIUS_METERS
            * math.radians(latitude - reference_latitude)
        )
        projected.append((x, y))
    return projected


def _grid_for_points(points, cell_size):
    grid = {}
    for point in points:
        cell = (
            math.floor(point[0] / cell_size),
            math.floor(point[1] / cell_size),
        )
        grid.setdefault(cell, []).append(point)
    return grid


def _fraction_near_points(source_points, target_grid, search_distance):
    cell_radius = 1
    search_distance_squared = search_distance ** 2
    matched_count = 0

    for point in source_points:
        cell_x = math.floor(point[0] / search_distance)
        cell_y = math.floor(point[1] / search_distance)
        is_near_target = False

        for offset_x in range(-cell_radius, cell_radius + 1):
            for offset_y in range(-cell_radius, cell_radius + 1):
                nearby_points = target_grid.get(
                    (cell_x + offset_x, cell_y + offset_y), ()
                )
                for target_point in nearby_points:
                    distance_squared = (
                        (point[0] - target_point[0]) ** 2
                        + (point[1] - target_point[1]) ** 2
                    )
                    if distance_squared <= search_distance_squared:
                        is_near_target = True
                        break
                if is_near_target:
                    break
            if is_near_target:
                break

        if is_near_target:
            matched_count += 1

    return matched_count / len(source_points)


def route_overlap_ratio(
    geometry_a,
    geometry_b,
    tolerance_meters=100,
    sample_interval_meters=50,
):
    """Return a symmetric, length-weighted geometry overlap score."""

    _validate_positive_number("tolerance_meters", tolerance_meters)
    _validate_positive_number("sample_interval_meters", sample_interval_meters)

    coordinates_a = _coordinates_from_geometry(geometry_a)
    coordinates_b = _coordinates_from_geometry(geometry_b)
    samples_a, length_a = _resample_route(
        coordinates_a, sample_interval_meters
    )
    samples_b, length_b = _resample_route(
        coordinates_b, sample_interval_meters
    )

    reference_longitude = samples_a[0][0]
    reference_latitude = (
        samples_a[0][1] + samples_b[0][1]
    ) / 2
    projected_a = _project_points(
        samples_a, reference_longitude, reference_latitude
    )
    projected_b = _project_points(
        samples_b, reference_longitude, reference_latitude
    )

    search_distance = tolerance_meters + sample_interval_meters / 2
    grid_b = _grid_for_points(projected_b, search_distance)
    grid_a = _grid_for_points(projected_a, search_distance)

    coverage_a = _fraction_near_points(
        projected_a, grid_b, search_distance
    )
    coverage_b = _fraction_near_points(
        projected_b, grid_a, search_distance
    )

    return (
        coverage_a * length_a + coverage_b * length_b
    ) / (length_a + length_b)


def deduplicate_candidates(
    candidates,
    tolerance_meters=100,
    duplicate_threshold=0.85,
    sample_interval_meters=50,
):
    """Keep the first candidate from each materially distinct corridor."""

    if (
        isinstance(duplicate_threshold, bool)
        or not isinstance(duplicate_threshold, (int, float))
        or not math.isfinite(duplicate_threshold)
        or duplicate_threshold < 0
        or duplicate_threshold > 1
    ):
        raise ValueError("duplicate_threshold must be between 0 and 1.")

    unique_candidates = []
    for candidate in candidates:
        geometry = candidate["geometry"]
        overlaps_existing_route = any(
            route_overlap_ratio(
                geometry,
                existing["geometry"],
                tolerance_meters=tolerance_meters,
                sample_interval_meters=sample_interval_meters,
            ) >= duplicate_threshold
            for existing in unique_candidates
        )
        if not overlaps_existing_route:
            unique_candidates.append(candidate)

    return unique_candidates
