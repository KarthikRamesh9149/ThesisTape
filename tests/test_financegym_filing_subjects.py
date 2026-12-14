"""Resolve a filing subject without supplying an unrelated ticker or insider employer."""

import unittest

from evaluations.financegym_v2 import issuer_events, ownership
from evaluations.financegym_v2.evaluator.issuer_replay import measure


def directory(*pairs):
    return {
        str(n): {"cik_str": n, "ticker": symbol, "title": name}
        for n, (symbol, name) in enumerate(pairs, 1)
    }


class FilingSubjects(unittest.TestCase):
    def test_insider_control_separates_lookup_candidate_and_both_author_selections(
        self,
    ):
        target = ("123", "S", "quinn")
        sale = {
            "edition": ownership.ARCHIVES + "123/entry/ownership.xml",
            "kind": ownership.KIND,
            "text": "Reporting owner: QUINN JANE. 2024-03-01: 100 units disposed. Code S (sale).",
        }
        rows = measure(target, {"123"}, [sale], [sale], [])
        self.assertTrue(rows["intended_index"] and rows["target_found"])
        self.assertTrue(rows["target_in_isolation"])
        self.assertFalse(rows["target_with_archive"])
        for bad in (
            dict(sale, edition=sale["edition"].replace("/123/", "/1230/")),
            dict(sale, text=sale["text"].replace("Code S", "Code F")),
            dict(sale, text=sale["text"].replace("QUINN", "LEE") + " Gift to Quinn."),
            dict(sale, text=sale["text"].replace("QUINN", "MCQUINN")),
        ):
            scores = measure(target, {"123"}, [bad], [bad], [bad])
            self.assertFalse(
                scores["target_found"]
                or scores["target_in_isolation"]
                or scores["target_with_archive"]
            )

    def test_named_month_ranges_and_cross_year_windows_are_clipped_to_cutoff(self):
        for question, start, end in (
            ("Sales between late 2022 and February 2023", "2022-09-01", "2023-02-28"),
            (
                "Trades from November 2023 through February 2024",
                "2023-11-01",
                "2024-02-29",
            ),
            ("Trades from early 2024 to November 2024", "2024-01-01", "2024-05-20"),
            ("Sales between mid-2023 and early 2024", "2023-05-01", "2024-04-30"),
            ("Sales during February 2024", "2024-02-01", "2024-02-29"),
            (
                "Compare Q4 2023 institutional purchases and insider sales",
                "2023-10-01",
                "2024-05-20",
            ),
            (
                "Compare Q4 2023 earnings with recent insider selling",
                "2024-02-21",
                "2024-05-20",
            ),
            (
                "Compare fiscal Q4 2023 insider sales with today's guidance",
                "2024-02-21",
                "2024-05-20",
            ),
        ):
            with self.subTest(question=question):
                self.assertEqual(
                    tuple(map(str, ownership.window(question, "2024-05-20"))),
                    (start, end),
                )

    def setUp(self):
        self.registry = directory(
            ("OAK", "Oak Networks Inc."),
            ("GIS", "Green Industries Corp."),
            ("SB", "Snow Brothers, Inc."),
            ("PXY", "Proxy Capital, Inc."),
            ("CT", "Cross Technologies"),
        )

    def ids(self, question, titles=()):
        return [
            ident for ident, _ in ownership.issuers(self.registry, titles, question)
        ]

    def test_segment_abbreviation_is_not_an_issuer(self):
        for tail in ("segment", "business unit", "division", "unit", "platform"):
            q = f"How does an insider sale of 10,000 Oak Networks shares compare with the Growth Information Systems (GIS) {tail}?"
            with self.subTest(tail=tail):
                self.assertEqual(self.ids(q), ["1"])
                self.assertEqual(self.ids(q, ["GIS"]), ["1"])
        self.assertFalse(
            self.ids(
                "Were insider sales linked to the Growth Information Systems (GIS) segment?"
            )
        )
        self.assertEqual(
            self.ids("How did Green Industries (NYSE: GIS) segment sales change?"),
            ["2"],
        )
        self.assertEqual(
            self.ids("Does $GIS report insider trades for this segment?"), ["2"]
        )

    def test_plural_possessives_and_issuer_titled_documents(self):
        for apostrophe in ("’", "'"):
            for lead in ("Following", "Given", "Evaluating", "Considering"):
                q = f"{lead} Snow Brothers{apostrophe} earnings report, what do the insider sales mean?"
                with self.subTest(apostrophe=apostrophe, lead=lead):
                    self.assertEqual(self.ids(q), ["3"])
                    self.assertIn("Snow Brothers", issuer_events.hints([], q))
        self.assertEqual(
            self.ids("Compare Oak Networks' and Snow Brothers' operating growth."),
            ["1", "3"],
        )
        self.assertEqual(
            self.ids(
                "How do Oak Networks’s insider trades compare with Snow Brothers’ earnings?"
            ),
            ["1", "3"],
        )

    def test_holder_competitor_or_broker_is_not_a_second_employer(self):
        for extra in (
            "the competitive threat posed by Proxy Capital’s launch",
            "recent price target reductions by Proxy Capital",
            "high concentration of ownership by Proxy Capital",
            "the recent downgrade from Proxy Capital",
            "rating changes by analysts at Proxy Capital",
        ):
            q = f"Do Oak Networks’ insider sales conflict with {extra}?"
            with self.subTest(extra=extra):
                self.assertEqual(self.ids(q), ["1"])
        self.assertEqual(
            self.ids("Compare insider sales at Oak Networks and at Proxy Capital."),
            ["1", "4"],
        )
        self.assertEqual(
            self.ids("Is the cash offer from Proxy Capital for Oak Networks credible?"),
            ["4", "1"],
        )

    def test_unresolved_and_ambiguous_names_do_not_authorise_a_shortcut(self):
        self.assertEqual(self.ids("Do Cross’s insider trades match guidance?"), [])
        duplicate = directory(("XYZ", "Blue Labs Inc"), ("XYZZ", "Blue Labs Corp"))
        self.assertEqual(
            ownership.issuers(duplicate, [], "Evaluate Blue Labs’ insider sales."), []
        )
