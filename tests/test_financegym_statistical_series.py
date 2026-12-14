"""Checks for dated labour releases and literal period references."""

from datetime import date
from unittest import TestCase

from evaluations.financegym_v2 import publisher_search as ps
from evaluations.financegym_v2 import workflow as w


class PublicationDates(TestCase):
    def setUp(self):
        self.cutoff = "2024-05-02"
        self.question = "How do wages affect the US Employment Cost Index for the March quarter of 2024?"
        self.url = "https://www.bls.gov/news.release/archives/eci_04302024.pdf"
        self.header = (
            "Transmission of material in this release is embargoed until USDL-24-0792 "
            "8:30 a.m. (ET) Tuesday, April 30, 2024 Technical information: www.bls.gov/eci "
            "EMPLOYMENT COST INDEX – MARCH 2024 Compensation costs for civilian workers "
            "increased, the U.S. Bureau of Labor Statistics reported today."
        )

    def test_path_is_only_a_lead(self):
        lead = ps.macro_lead(self.url, self.cutoff)
        self.assertEqual(lead, date(2024, 4, 30))
        source = ps.macro_edition(self.url, self.cutoff, lead, self.header)
        self.assertEqual(source["available"], "2024-04-30")
        self.assertIsNone(ps.macro_lead(self.url, "2024-04-29"))
        for before, after in [
            ("Tuesday", "Wednesday"),
            ("April 30", "April 29"),
            ("MARCH", "JUNE"),
            ("gov/eci", "gov/other"),
            ("USDL-24", "USDL-25"),
            ("EMPLOYMENT", "UNEMPLOYMENT"),
        ]:
            self.assertIsNone(
                ps.macro_edition(
                    self.url, self.cutoff, lead, self.header.replace(before, after)
                )
            )
        for changed in [
            self.url + "?raw",
            self.url + "#page=1",
            self.url.replace("0430", "0431"),
            self.url.replace("www.", "mirror."),
            self.url.replace("https:", "http:"),
        ]:
            self.assertIsNone(ps.macro_lead(changed, self.cutoff))

    def test_first_edition_never_uses_another_series_or_revisions(self):
        for tag, url, day, header in (
            (
                "prod2",
                "05022024",
                date(2024, 5, 2),
                "embargoed until USDL 24-0795 8:30 a.m. (ET) Thursday, May 2, 2024 www.bls.gov/productivity PRODUCTIVITY AND COSTS First Quarter 2024, Preliminary Bureau of Labor Statistics",
            ),
            (
                "ximpim",
                "04122024",
                date(2024, 4, 12),
                "U.S. IMPORT AND EXPORT PRICE INDEXES – MARCH 2024 Prices for U.S. imports Bureau of Labor Statistics embargoed until 8:30 a.m. (ET) Friday, April 12, 2024 www.bls.gov/mxp USDL-24-0656",
            ),
        ):
            addr = f"https://www.bls.gov/news.release/archives/{tag}_{url}.pdf"
            self.assertEqual(ps.macro_lead(addr, self.cutoff), day)
            self.assertEqual(
                ps.macro_edition(addr, self.cutoff, day, header)["available"],
                day.isoformat(),
            )
            self.assertIsNone(
                ps.macro_edition(
                    addr,
                    self.cutoff,
                    day,
                    header.replace("Preliminary", "Revised").replace(
                        "MARCH", "FEBRUARY"
                    ),
                )
            )
            self.assertIsNone(
                ps.macro_edition(addr.replace(tag, "eci"), self.cutoff, day, header)
            )

    def test_order_independent_nonfarm_context(self):
        query = "What did the US productivity gain mean for unit labour costs in nonfarm business?"
        self.assertEqual(ps.statistical_series(query), "prod2")
        self.assertEqual(
            ps.statistical_series(
                "How did U.S. nonfarm business sector labour productivity change?"
            ),
            "prod2",
        )
        self.assertIn(
            "https://www.bls.gov/news.release/archives/prod2_08012024.pdf",
            ps.statistical_leads(query, "2024-08-05"),
        )
        for other in (
            query.replace("US", "Canadian"),
            query.replace("nonfarm", "farm"),
            query.replace("productivity", "employment"),
            query.replace("unit labour costs", "workers"),
            query + " And the Employment Cost Index?",
        ):
            self.assertIsNone(ps.statistical_series(other))

    def test_bounded_candidates_and_request_dates(self):
        dates = ps.statistical_leads(self.question, self.cutoff)
        self.assertIn(self.url, dates)
        self.assertLessEqual(len(dates), 8)
        self.assertTrue(
            all(
                ps.macro_lead(x, self.cutoff)
                and ps.macro_lead(x, self.cutoff).weekday() < 5
                for x in dates
            )
        )
        self.assertFalse(
            ps.statistical_leads(
                "Does the Australian employment cost index help us?", self.cutoff
            )
        )
        self.assertFalse(
            ps.statistical_leads(self.question + " And US import prices?", self.cutoff)
        )
        self.assertFalse(
            ps.statistical_leads(self.question + " Compare US CPI.", self.cutoff)
        )
        self.assertNotIn(self.url, ps.statistical_leads(self.question, "2024-04-29"))

    def test_cost_rows_need_the_matching_edition_and_full_adjacent_column_sequence(
        self,
    ):
        from dataclasses import replace

        from evaluations.financegym_v2.evidence import Passage

        def page(n, text):
            return Passage(
                "BLS",
                self.url + f"#page={n}",
                self.url,
                "Bureau of Labor Statistics",
                "2024-04-30",
                "publisher_pdf",
                f"p. {n}",
                text[:35],
                (text,),
            )

        header = (
            "Table 1. Employment Cost Index for total compensation, by occupational group and industry1 [Seasonally adjusted] "
            "Occupational group and industry Indexes (Dec.2005=100) Percent changes for 3-months ended- "
            "Dec. 2023 Mar. 2024 Mar. 2022 Jun. 2022 Sep. 2022 Dec. 2022 Mar. 2023 Jun. 2023 Sep. 2023 Dec. 2023 Mar. 2024"
        )
        row = "Private industry workers All workers. . . . . . 161.9 163.7 1.4 1.5 1.1 1.1 1.2 1.0 0.9 0.9 1.1"

        def found(body, first=True):
            pages = [page(4, body)]
            if first:
                pages.append(page(1, self.header))
            return [
                x.text
                for x in ps.employment_cost_tables(pages, self.question, self.cutoff)
            ]

        body = header + " " + row
        self.assertEqual(found(body), [header, row])
        self.assertEqual(
            found(body + " 1 Includes workers in the survey."), [header, row]
        )
        for invalid in (
            body + " 1.9",
            body.replace("Mar. 2022", "Mar. 2021"),
            body.replace("Seasonally", "Not seasonally"),
            body.replace("3-months", "12-months"),
            body.replace("Table 1.", "Table 2."),
            body[:-4],
        ):
            self.assertEqual(found(invalid), [])
        self.assertFalse(found(body, False))
        self.assertFalse(
            list(
                ps.employment_cost_tables(
                    [
                        page(1, self.header),
                        replace(page(4, body), available="2024-05-12"),
                    ],
                    self.question,
                    self.cutoff,
                )
            )
        )

    def test_reporting_quarter_is_not_an_unchecked_number(self):
        phrase = "Aggregate production expanded across manufacturing."
        sources = {
            "P1": {"text": phrase, "url": self.url, "proof": {"locator": "p. 1"}}
        }

        def compile_it(label, suffix=""):
            claim = w.Claim(
                mode="fact",
                text="In the {{Q|"
                + label
                + "}}"
                + suffix
                + ", aggregate production expanded.",
                citations=[w.core.Ref(passage="P1", quote=phrase)],
            )
            return w.compile_claim(
                claim, w.Task(self.question, self.cutoff), sources, {}
            )

        self.assertIn(
            "March quarter of 2024", compile_it("March quarter of 2024")["text"]
        )
        for bad in [
            "March quarter of 2023",
            "June quarter of 2024",
            "March quarter of 2024 million",
        ]:
            with self.assertRaises(ValueError):
                compile_it(bad)
        with self.assertRaises(ValueError):
            compile_it("March quarter of 2024", "%")

    def test_capitalised_basis_or_forecast_label_preserves_the_requested_comparator(
        self,
    ):
        question = (
            "How did sales change in fiscal Q1 2025? Will they recover in fiscal Q2?"
        )
        task = w.Task(question, "2024-09-23")
        evidence = "Sales fell as the volume of wholesale orders contracted."
        source = {"P1": {"url": "https://example.org/earnings", "text": evidence}}

        def render(text, mode="conditional"):
            claim = w.Claim(
                text=text,
                mode=mode,
                citations=[w.core.Ref(passage="P1", quote=evidence)],
            )
            return w.compile_claim(claim, task, source, {})["text"]

        raw = "Fiscal Q2 sales might grow if orders recover."
        self.assertEqual(render(raw), raw)
        label = "The forecast is for the full {{Q|fiscal Q2}} versus the prior year."
        self.assertEqual(
            render(label, "fact"),
            "The forecast is for the full fiscal Q2 versus the prior year.",
        )
        for bad in (
            raw.replace("Fiscal", "Calendar"),
            raw.replace("Q2", "Q3"),
            raw.replace("Q2", "Q2 2026"),
            label.replace("fiscal", "calendar"),
            label.replace("versus", "million versus"),
            label.replace("forecast is for", "result was for"),
        ):
            with self.assertRaises((ValueError, w.core.CaseError)):
                render(bad, "fact" if "the full" in bad else "conditional")
