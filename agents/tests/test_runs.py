"""End-to-end runs on the stubs with LLM_OFFLINE=true: `uv run python -m unittest agents.tests.test_runs`."""
import os
import unittest

os.environ.setdefault("LLM_OFFLINE", "true")

from common.models import Proposal, RouteRequest, RouteResponse  # noqa: E402

import agents  # noqa: E402


class TravelerRunTest(unittest.TestCase):
    def test_route_is_ranked_and_avoids_disrupted_line(self):
        request = RouteRequest.model_validate(
            {"from": {"lat": 48.84, "lon": 2.26}, "to": {"lat": 48.85, "lon": 2.37}, "depart_at": "2026-12-05T22:50"})
        response = agents.run_traveler(request)
        self.assertIsInstance(response, RouteResponse)
        self.assertEqual([i.rank for i in response.itineraries], list(range(1, len(response.itineraries) + 1)))
        self.assertNotIn("9", {leg.line for leg in response.itineraries[0].legs})
        summary = agents.get_run_summary(response.run_id)
        self.assertTrue(summary.plan)
        self.assertTrue(any(step.timestral_call for step in summary.steps))


class OperatorRunTest(unittest.TestCase):
    def test_proposals_are_pending_with_two_options(self):
        proposals = agents.run_operator({"start": "2026-12-05T22:00", "end": "2026-12-05T23:30",
                                         "reason": "Match at Parc des Princes"})
        self.assertTrue(proposals)
        for proposal in proposals:
            self.assertIsInstance(proposal, Proposal)
            self.assertEqual(proposal.status, "pending")
            self.assertEqual({o.cover for o in proposal.options}, {"q90", "q50"})


class NumberGuardTest(unittest.TestCase):
    def test_invented_numbers_are_caught(self):
        from agents.subagents import only_known_numbers

        facts = {"arrival_scheduled": "23:21", "crowd_q90": 1.93}
        self.assertTrue(only_known_numbers("Arrivée à 23:21, jusqu'à 1,9 fois plus de monde.", facts))
        self.assertFalse(only_known_numbers("Jusqu'à 2,41 fois plus de monde.", facts))


if __name__ == "__main__":
    unittest.main()
