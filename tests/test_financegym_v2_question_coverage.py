"""Regression checks over original public questions and deliberately incomplete plans."""

import unittest
from types import SimpleNamespace

from evaluations.financegym_v2 import coverage
from evaluations.financegym_v2.workflow import Need, Plan, Task, needs_for, research
from scripts.research_desk_agent import Search

# Public prompt excerpts are independent of submitted answers and private grading keys.
CASES = [
    (
        "How does Air France-KLM’s accelerated transition toward a 60.5% majority stake in SAS impact its strategic bandwidth and capital allocation for the privatization of TAP Air Portugal, given the group's 2026 full-control target and ongoing European airline consolidation?",
        "strategic bandwidth",
        "capital allocation",
    ),
    (
        "Assessing the Reserve Bank of Australia’s transition to a 'measured and gradual' easing cycle: How does Governor Michele Bullock’s emphasis on 'timing versus direction' and a 'shallower' cycle impact the RBA’s terminal rate projections and the timeline for achieving its 2-3% inflation target?",
        "terminal rate projections",
        "timeline for achieving",
    ),
    (
        "Evaluating the operational and financial resilience of Marks and Spencer following the April 2025 cyber attack: How will the suspension of online orders and the subsequent valuation drop impact the company's turnaround trajectory and its FTSE 100 standing?",
        "turnaround trajectory",
        "FTSE 100 standing",
    ),
    (
        "To what extent does the intensifying generic competition for Xarelto, Bayer's top-selling drug, threaten the group’s free cash flow and balance sheet stability as it continues to navigate multi-billion dollar legal liabilities and debt obligations inherited from the 2018 Monsanto acquisition?",
        "free cash flow",
        "balance sheet stability",
    ),
]


class QuestionCoverageTests(unittest.TestCase):
    def test_each_distinct_outcome_can_recover_its_missing_partner(self):
        for q, left, right in CASES:
            for kept, missed in [(left, right), (right, left)]:
                with self.subTest(kept=kept):
                    raw = Plan(
                        requires_calculation=False,
                        needs=[
                            Need(
                                anchor=kept,
                                question="Explain " + kept,
                                search=Search(query=kept, titles=[], filing_terms=""),
                            )
                        ],
                    )
                    needs = needs_for(Task(q, "2025-01-01"), raw)
                    fallback = coverage.missing(q, needs)
                    self.assertEqual(len(fallback), 1)
                    anchor = fallback[0]
                    self.assertIn(missed, anchor)
                    self.assertNotIn(kept, anchor)
                    self.assertIn(anchor, q)
                    request, search = coverage.request_text(anchor, q)
                    self.assertIn(missed, request)
                    self.assertTrue(search.startswith(anchor))
                    self.assertIn(q, search)
            both = {
                str(i): SimpleNamespace(anchor=a) for i, a in enumerate((left, right))
            }
            self.assertEqual(coverage.missing(q, both), [])

    def test_normal_team_path_routes_the_missing_outcome_to_discovery(self):
        def exercise(q, kept, missed):
            queries = []

            def planner(stage, prompt, limit):
                self.assertEqual(stage, "orchestrator.plan")
                return Plan(
                    requires_calculation=False,
                    needs=[
                        Need(
                            anchor=kept,
                            question="Explain " + kept,
                            search=Search(query=kept, titles=[], filing_terms=""),
                        )
                    ],
                ).model_dump_json()

            def no_sources(jobs, cutoff):
                queries.extend(job.query for job in jobs)
                return []

            result = research(Task(q, "2025-01-01"), no_sources, planner, arm="team")
            self.assertEqual(result["state"], "withheld")
            self.assertEqual(len(queries), 2)
            self.assertIn(missed, queries[1])

        for q, kept, missed in CASES:
            with self.subTest(kept=kept):
                exercise(q, kept, missed)

    def test_single_requests_with_preambles_or_noninitial_questions(self):
        for q, expected in [
            (
                "To what extent will import duties change as the industry develops?",
                "To what extent",
            ),
            ("To what degree is the recovery persistent?", "To what degree"),
            (
                "Given mixed evidence, under what economic conditions might borrowing costs rise?",
                "under what",
            ),
            (
                "A comparison of firms—how has the market recovered so quickly?",
                "how has",
            ),
            (
                "Reassessing supply: Does the July release support earlier guidance?",
                "Does the",
            ),
        ]:
            clauses = coverage.clauses(q)
            self.assertEqual(len(clauses), 1)
            self.assertTrue(clauses[0].startswith(expected))

    def test_incidental_conjunctions_and_relative_statements_do_not_split(self):
        cases = [
            "How would falling prices and declining demand affect the revenue outlook?",
            "How would a divestment impact the strategic pivot toward copper and iron ore?",
            "How would new rules strengthen its retail and corporate market share?",
            "What impact will leadership have on its market strategy and margin preservation efforts?",
            "How does the case impact the relationship between sovereign credit risk and domestic capital investment?",
            "How does the CEO describe the guidance—which generated press attention—and the budget?",
            "How should investors reconcile slower hiring, which hit a low in April, with valuation?",
            "How will a permit affect its profit outlook, which has improved since January?",
            "How does the agreement affect both research and development?",
        ]
        for q in cases:
            with self.subTest(q=q):
                self.assertEqual(coverage.clauses(q), [q[:-1]])
        self.assertEqual(
            len(coverage.clauses("Which company grew, and which has reported a loss?")),
            2,
        )
