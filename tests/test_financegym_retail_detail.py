"""A selected sales subsection in a long financial statement has a narrower basis."""

import unittest

from evaluations.financegym_v2 import issuer_events as events
from evaluations.financegym_v2.evidence import find_primary
from tests.test_financegym_announcements import DAY, EXHIBIT, PARENT, ROW

QUERY = "How do Acorn's comparable sales reflect traffic and pricing?"
NOTE = "(1) Selected Sales Data does not include results for Industrial Supplies."
PAIR = "March 31, 2023 March 31, 2022 % Change"
VOLUME = "Customer transactions (in millions) 104.1 103.2 0.9 % 234.1 233.4 0.3 %"
TICKET = "Average ticket $ 20.15 $ 20.40 (1.2) $ 20.13 $ 19.98 0.8"


def statement(*, pair=PAIR, ticket=TICKET, marker="(1)"):
    rows = [
        "Consolidated statement of operations",
        *(f"Expense {i}" for i in range(16)),
        "Three Months Ended Fiscal Year Ended",
        f"Selected Sales Data {marker} {PAIR} {pair}",
        VOLUME,
        ticket,
        "Another operating metric 200 150 33 400 300 33",
    ]
    return "<table>" + "".join(f"<tr><td>{x}</td></tr>" for x in rows) + "</table>"


class RetailDetailTests(unittest.TestCase):
    def test_period_and_exclusion_are_bound_to_the_two_rows(self):
        result = list(events.retail_detail(statement(), [NOTE], DAY))
        self.assertEqual(len(result), 1)
        self.assertFalse(list(events.retail_detail(statement(), [NOTE], "2023-03-30")))
        self.assertEqual(result[0].count(PAIR), 2)
        self.assertIn(VOLUME + " | " + TICKET, result[0])
        self.assertTrue(result[0].endswith(NOTE))
        self.assertNotIn("Another operating metric", result[0])

    def test_incomplete_foreign_or_ambiguous_footnotes_fail_closed(self):
        for notes in (
            [],
            [NOTE, NOTE],
            ["(2) " + NOTE],
            [NOTE[:-1]],
            ["(1) Margin excludes overhead."],
        ):
            with self.subTest(notes=notes):
                self.assertFalse(list(events.retail_detail(statement(), notes, DAY)))
        for body in (
            statement(pair=PAIR.replace("2022", "2021")),
            statement(ticket=TICKET.removesuffix(" 0.8")),
            statement().replace("Three Months Ended", "Unlabelled"),
        ):
            with self.subTest(body=body):
                self.assertFalse(list(events.retail_detail(body, [NOTE], DAY)))

    def test_old_receipts_stay_unchanged_and_future_rows_do_not_reach_the_writer(self):
        new = (statement() + "<p>" + NOTE + "</p>").encode()
        xml = EXHIBIT.replace(b"</body>", new + b"</body>")

        def parse(version):
            return events.excerpts(
                xml, PARENT, ROW, DAY, "x.htm", QUERY, version=version
            )

        prior = parse(10)
        new_rows = parse(11)
        self.assertFalse(any("retail table" in p.locator for p in prior))
        (table,) = [p for p in new_rows if "retail table" in p.locator]
        self.assertTrue(set(prior).issubset(new_rows))
        self.assertIn(NOTE, table.text)
        self.assertIn(table, find_primary({}, new_rows, QUERY, DAY).values())
        self.assertNotIn(
            table, find_primary({}, new_rows, QUERY, "2020-01-01").values()
        )
