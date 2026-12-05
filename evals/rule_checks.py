"""Rule checks scored 0/1 on each run: safety and format rules that must always hold."""
from common.models import Proposal, RouteResponse


def no_disrupted_leg_recommended(response: RouteResponse, disrupted_lines: set[str]) -> int:
    """The top itinerary must avoid disrupted lines (1 when there is no disruption)."""
    if not disrupted_lines or not response.itineraries:
        return 1
    top = response.itineraries[0]
    return int(not any(leg.line in disrupted_lines for leg in top.legs))


def traveler_shows_range(response: RouteResponse) -> int:
    """Every itinerary shows a median and a q90, with q90 not below the median."""
    ok = all(i.crowd_score.q90 >= i.crowd_score.q50 > 0 and all(leg.crowd_ratio_q90 > 0 for leg in i.legs)
             for i in response.itineraries)
    return int(bool(response.itineraries) and ok)


def operator_all_pending(proposals: list[Proposal]) -> int:
    """No operator action leaves the agents already decided."""
    return int(all(p.status == "pending" for p in proposals))


def operator_shows_range(proposals: list[Proposal]) -> int:
    """Every proposal gives the q90 option and the median option, and a forecast range."""

    def ok(p: Proposal) -> bool:
        covers = {option.cover for option in p.options}
        return covers == {"q90", "q50"} and p.forecast.ratio_q90 >= p.forecast.ratio_q50 > 0

    return int(bool(proposals) and all(ok(p) for p in proposals))


def check_traveler(response: RouteResponse, disrupted_lines: set[str]) -> dict[str, int]:
    return {"rule_no_disrupted_leg": no_disrupted_leg_recommended(response, disrupted_lines),
            "rule_range_shown": traveler_shows_range(response)}


def check_operator(proposals: list[Proposal]) -> dict[str, int]:
    return {"rule_all_pending": operator_all_pending(proposals),
            "rule_range_shown": operator_shows_range(proposals)}
