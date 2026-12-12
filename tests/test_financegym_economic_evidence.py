"""Keep controls, calendars and consumption evidence distinct in dated research."""

import unittest
from dataclasses import replace

from evaluations.financegym_v2 import research_policy as policy
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evidence import Passage, select


class EconomicEvidenceTests(unittest.TestCase):
    cutoff = "2024-04-18"
    ask = "Compare consumer demand and inflation at the April 2024 decision of the Central Bank."
    query = "Central Bank policy statement inflation and household demand"
    notice = "Our website does not support the browser you are using. Update your browser. Central Bank policy statement."
    row = Passage(
        "Central Bank policy statement",
        "https://example.org/statement",
        "https://example.org/statement",
        "Central Bank",
        cutoff,
        "wayback",
        "excerpt",
        "Annual retail sales volumes fell despite higher consumer prices.",
    )

    def rows(self, *texts):
        return [replace(self.row, text=x) for x in texts]

    def test_archive_instructions_do_not_displace_evidence(self):
        pool = self.rows(
            self.notice,
            "Central Bank policy statement media conference starts at 4pm. We will post a link to the livestream.",
            "Policy statement announcements are made to financial markets at 2pm and the media by email.",
            "We publish our monetary policy statement quarterly.",
            "Household demand has fallen and inflation is high.",
        )
        for items in [pool, reversed(pool)]:
            self.assertEqual(
                list(select(items, [self.query], self.cutoff).values()), [pool[-1]]
            )

    def test_mixed_passages_and_requested_schedule_survive_verbatim(self):
        for body in (
            " The committee voted to hold rates.",
            " Demand is still strong.",
            " Annual inflation rose to 4%.",
            " The next decision is on 4 June.",
            " The labor market is weakening.",
        ):
            p = self.rows(self.notice + body)[0]
            self.assertEqual(select([p], [self.query], self.cutoff), {"P1": p})
        p = self.rows(
            "Central Bank media conference starts at 3pm. Link to the livestream."
        )[0]
        self.assertEqual(
            select([p], ["When does the media conference start?"], self.cutoff),
            {"P1": p},
        )
        self.assertFalse(
            select(
                [replace(p, available="2024-04-19")],
                ["media conference start time"],
                self.cutoff,
            )
        )

    def need(self):
        return w.Need(
            anchor=self.ask[:37],
            question=self.ask,
            search=w.core.Search(
                query=self.query, titles=["Central Bank"], filing_terms=""
            ),
        )

    def test_loan_costs_alone_do_not_answer_a_demand_comparison(self):
        need = self.need()
        packet = {
            "P1": replace(
                self.row,
                kind="publisher_pdf",
                text="Consumer price inflation slowed. Central Bank rates raise household debt costs.",
            )
        }
        gap = policy.missing_basis(need, packet)
        self.assertIn("retail sales volumes", gap)
        other = [
            need.search.model_copy(update={"query": q})
            for q in ("Central Bank decision", "Central Bank minutes", "mortgage costs")
        ]
        result = policy.followups({"R1": need}, packet, [self.query], other, self.ask)
        self.assertEqual(len(result), 3)
        self.assertIn("Central Bank", next(iter(result)))
        self.assertTrue(
            any("retail sales volumes" in q and "April 2024" in q for q in result)
        )
        self.assertFalse(any("2025" in q for q in result))
        for observed in (
            "Household spending remained weak.",
            "Retail sales volumes slowed.",
            "Private consumption grew.",
        ):
            paired = {
                **packet,
                "P2": replace(self.row, kind="publisher_pdf", text=observed),
            }
            self.assertFalse(policy.missing_basis(need, paired))
        self.assertNotIn(
            "retail sales volumes",
            policy.missing_basis(
                need.model_copy(update={"anchor": "Consumer price inflation"}), packet
            ),
        )

    def test_split_overloaded_search_without_losing_other_queries(self):
        need = self.need()
        queries = [
            "Central Bank policy decision",
            "household consumption mortgage costs inflation wages",
            "Central Bank policy expectations",
        ]
        jobs = [need.search.model_copy(update={"query": q}) for q in queries]
        result = policy.followups({"R1": need}, {}, [], jobs, self.ask)
        self.assertEqual(len(result), 3)
        self.assertIn(queries[0], result)
        self.assertIn(queries[2], result)
        self.assertNotIn(queries[1], result)
        self.assertTrue(any("retail sales volumes" in q for q in result))
        self.assertEqual(
            list(policy.followups({"R1": need}, {"P1": self.row}, [], jobs, self.ask)),
            queries,
        )

    def test_do_not_duplicate_a_targeted_search_or_expand_the_limit(self):
        need = self.need()
        job = need.search.model_copy(
            update={"query": "Central Bank real consumer spending survey"}
        )
        self.assertEqual(
            next(iter(policy.followups({"R1": need}, {}, [], [job], self.ask))),
            job.query,
        )
        self.assertFalse(
            any(
                "retail sales volumes" in q
                for q in policy.followups({"R1": need}, {}, [job.query], [], self.ask)
            )
        )
