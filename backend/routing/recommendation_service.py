import math
from decimal import Decimal
from numbers import Real


_METERS_PER_MILE = 1609.344
_MILE_TOLERANCE = 0.0001
_AVERAGE_TOLERANCE = 0.0001
_RISK_WEIGHTS = {
    "Low": 0,
    "Moderate": 1,
    "High": 2,
    "Severe": 3,
    "No Travel": 4,
}
_RISK_CATEGORIES = (
    "Low",
    "Moderate",
    "High",
    "Severe",
    "No Travel",
    "Unknown",
)


def _finite_nonnegative(value):
    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        return None
    try:
        numeric_value = float(value)
    except (OverflowError, TypeError, ValueError):
        return None
    if not math.isfinite(numeric_value) or numeric_value < 0:
        return None
    return numeric_value


def _summary_problem(candidate, summary):
    if not isinstance(summary, dict):
        return "Risk summary is missing or malformed."

    raw_risk_miles = summary.get("risk_miles")
    if not isinstance(raw_risk_miles, dict):
        return "Risk summary is missing its risk_miles breakdown."

    risk_miles = {}
    for category in _RISK_CATEGORIES:
        if category not in raw_risk_miles:
            return "Risk summary is missing a risk category."
        value = _finite_nonnegative(raw_risk_miles[category])
        if value is None:
            return (
                "Risk summary contains a non-numeric, non-finite, "
                "or negative mileage value."
            )
        risk_miles[category] = value

    numeric_fields = {}
    for field in (
        "total_route_miles",
        "known_weather_miles",
        "unknown_weather_miles",
    ):
        value = _finite_nonnegative(summary.get(field))
        if value is None:
            return (
                "Risk summary is missing or has an invalid {} value."
                .format(field)
            )
        numeric_fields[field] = value

    average = summary.get("average_risk_score")
    if average is None:
        if numeric_fields["known_weather_miles"] == 0:
            return "Risk summary has no known-weather miles."
        return "Risk summary is missing its average_risk_score."
    if isinstance(average, bool) or not isinstance(average, (Real, Decimal)):
        return "Risk summary has an invalid average_risk_score."
    try:
        average = float(average)
    except (OverflowError, TypeError, ValueError):
        return "Risk summary has an invalid average_risk_score."
    if not math.isfinite(average) or not 0 <= average <= 4:
        return "Risk summary has an invalid average_risk_score."

    if numeric_fields["known_weather_miles"] <= 0:
        return "Risk summary has no known-weather miles."

    total_from_categories = sum(risk_miles.values())
    known_from_categories = sum(
        risk_miles[category]
        for category in _RISK_WEIGHTS
    )
    if (
        abs(total_from_categories - numeric_fields["total_route_miles"])
        > _MILE_TOLERANCE
        or abs(
            numeric_fields["known_weather_miles"]
            + numeric_fields["unknown_weather_miles"]
            - numeric_fields["total_route_miles"]
        ) > _MILE_TOLERANCE
        or abs(
            known_from_categories - numeric_fields["known_weather_miles"]
        ) > _MILE_TOLERANCE
        or abs(
            risk_miles["Unknown"] - numeric_fields["unknown_weather_miles"]
        ) > _MILE_TOLERANCE
    ):
        return "Risk summary mileage totals are inconsistent."

    candidate_distance = _finite_nonnegative(
        candidate.get("distance_meters")
    )
    if candidate_distance is None:
        return "Candidate distance is invalid."
    candidate_miles = candidate_distance / _METERS_PER_MILE
    if (
        abs(candidate_miles - numeric_fields["total_route_miles"])
        > _MILE_TOLERANCE
    ):
        return "Risk summary distance does not match the candidate route."

    weighted_average = sum(
        risk_miles[category] * weight
        for category, weight in _RISK_WEIGHTS.items()
    ) / numeric_fields["known_weather_miles"]
    if abs(weighted_average - average) > _AVERAGE_TOLERANCE:
        return "Risk summary average is inconsistent with its mileage totals."

    return None


def _ranking_explanation(row, previous_row):
    summary = row["risk_summary"]
    explanation = [
        "Severe miles: {}.".format(row["severe_miles"]),
        "High miles: {}.".format(row["high_miles"]),
        (
            "Average risk: {} over {} known-weather miles."
            .format(
                row["average_risk_score"],
                summary["known_weather_miles"],
            )
        ),
        "Duration: {} seconds.".format(row["duration_seconds"]),
        (
            "{} Unknown miles are excluded from the average "
            "and are not scored as zero risk."
        ).format(summary["unknown_weather_miles"]),
    ]

    if previous_row is None:
        explanation.insert(0, "Ranked first by the agreed priority order.")
        return explanation

    comparisons = (
        ("Severe miles", row["severe_miles"], previous_row["severe_miles"]),
        ("High miles", row["high_miles"], previous_row["high_miles"]),
        (
            "average risk",
            row["average_risk_score"],
            previous_row["average_risk_score"],
        ),
        (
            "duration",
            row["duration_seconds"],
            previous_row["duration_seconds"],
        ),
    )
    for label, current, previous in comparisons:
        if current < previous:
            explanation.insert(
                0,
                "Ranks ahead of {} because it has lower {}."
                .format(previous_row["route_id"], label),
            )
            break
        if current > previous:
            explanation.insert(
                0,
                "Ranks after {} because it has higher {}."
                .format(previous_row["route_id"], label),
            )
            break
    else:
        explanation.insert(
            0,
            "All ranking metrics tie; original input order is preserved.",
        )

    return explanation


def recommend_routes(candidates, risk_summaries):
    """Rank route candidates by risk and duration without defaulting missing data."""

    summary_matches = {}
    for item in risk_summaries:
        if not isinstance(item, dict):
            continue
        route_id = item.get("route_id")
        if isinstance(route_id, str):
            summary_matches.setdefault(route_id, []).append(item)

    candidate_ids = {
        candidate["route_id"]
        for candidate in candidates
    }
    unmatched_summary_ids = []
    for item in risk_summaries:
        if not isinstance(item, dict):
            continue
        route_id = item.get("route_id")
        if (
            isinstance(route_id, str)
            and route_id not in candidate_ids
            and route_id not in unmatched_summary_ids
        ):
            unmatched_summary_ids.append(route_id)

    ranked = []
    unranked = []
    for input_index, candidate in enumerate(candidates):
        route_id = candidate["route_id"]
        matches = summary_matches.get(route_id, [])
        if not matches:
            unranked.append({
                "route_id": route_id,
                "reason": "No matching risk summary was supplied.",
            })
            continue
        if len(matches) != 1:
            unranked.append({
                "route_id": route_id,
                "reason": "Multiple risk summaries match this route ID.",
            })
            continue

        risk_summary = matches[0].get("risk_summary")
        problem = _summary_problem(candidate, risk_summary)
        if problem:
            unranked.append({
                "route_id": route_id,
                "reason": problem,
            })
            continue

        risk_miles = risk_summary["risk_miles"]
        duration = _finite_nonnegative(candidate.get("duration_seconds"))
        if duration is None:
            unranked.append({
                "route_id": route_id,
                "reason": "Candidate duration is invalid.",
            })
            continue

        ranked.append({
            "input_index": input_index,
            "candidate": candidate,
            "risk_summary": risk_summary,
            "route_id": route_id,
            "provider": candidate["provider"],
            "duration_seconds": duration,
            "severe_miles": float(risk_miles["Severe"]),
            "high_miles": float(risk_miles["High"]),
            "average_risk_score": float(risk_summary["average_risk_score"]),
        })

    ranked.sort(key=lambda row: (
        row["severe_miles"],
        row["high_miles"],
        row["average_risk_score"],
        row["duration_seconds"],
        row["input_index"],
    ))

    ranked_response = []
    for rank, row in enumerate(ranked, start=1):
        previous_row = ranked[rank - 2] if rank > 1 else None
        ranked_response.append({
            "rank": rank,
            "route_id": row["route_id"],
            "provider": row["provider"],
            "duration_seconds": row["duration_seconds"],
            "severe_miles": row["severe_miles"],
            "high_miles": row["high_miles"],
            "average_risk_score": row["average_risk_score"],
            "known_weather_miles": row["risk_summary"][
                "known_weather_miles"
            ],
            "unknown_weather_miles": row["risk_summary"][
                "unknown_weather_miles"
            ],
            "ranking_explanation": _ranking_explanation(row, previous_row),
        })

    recommended_route = None
    if ranked:
        recommended_route = dict(ranked[0]["candidate"])
        recommended_route["risk_summary"] = ranked[0]["risk_summary"]
        recommended_route["rank"] = 1
        recommended_route["ranking_explanation"] = (
            ranked_response[0]["ranking_explanation"]
        )
        recommendation_explanation = (
            "Route {} is recommended using Severe miles, High miles, "
            "average risk over known miles, then duration."
            .format(ranked[0]["route_id"])
        )
    else:
        recommendation_explanation = (
            "No route has a complete, consistent risk summary with "
            "known-weather miles."
        )

    if not ranked:
        response_status = "no_recommendation"
    elif unranked:
        response_status = "partial"
    else:
        response_status = "complete"

    return {
        "status": response_status,
        "recommended_route": recommended_route,
        "ranked_routes": ranked_response,
        "unranked_routes": unranked,
        "unmatched_risk_summary_ids": unmatched_summary_ids,
        "recommendation_explanation": recommendation_explanation,
    }
