"""Source and unit boundaries for directly reported interim and component comparisons."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from unittest import TestCase

from evaluations.financegym_v2 import batch_recovery as br
from evaluations.financegym_v2 import evidence
from evaluations.financegym_v2 import labour_tables as lt
from evaluations.financegym_v2 import publisher_search as ps
from evaluations.financegym_v2 import reported_changes as rc
from evaluations.financegym_v2 import workflow as w
from tests import test_financegym_ppi_archive as ppi

Q = "What did the August 2023 JOLTS report say? Using seasonally adjusted total nonfarm counts, how many job openings would recover half the drop from July to August?"
DAY = "2023-10-03"
REF = date(2023, 8, 1)
URL = lt.ROOT + "10032023.pdf"
COVER = "For release 10:00 a.m. (ET) Tuesday, October 3, 2023 USDL-23-1234 Technical information: help www.bls.gov/jlt Media contact: news JOB OPENINGS AND LABOR TURNOVER - AUGUST 2023 The number of job openings was little changed."
BAND = "Aug. 2022 May 2023 June 2023 July 2023 Aug. 2023p Change from: July 2023 - Aug. 2023p"
TABLE = f"Table 1. Job openings levels and rates by industry and region, seasonally adjusted1 Industry and region Levels (in thousands) Rates2 {BAND} {BAND} Total. . . . . 9,200 8,300 8,120 8,000 7,855 -145 5.6 4.8 4.7 4.6 4.5 -0.1"


def pdf(text, n=1):
    return evidence.Passage(
        "BLS",
        URL + f"#page={n}",
        URL,
        "Bureau of Labor Statistics",
        DAY,
        "publisher_pdf",
        f"p. {n}",
        text,
        (text,),
    )


class SurveyTables(TestCase):
    def test_date_and_header_are_independent(self):
        self.assertIn(URL, ps.calendar_urls(ps.LABOUR, Q, date.fromisoformat(DAY)))
        self.assertIn((ps.LABOUR, lt.PATH), ps.routes(Q))
        self.assertIsNone(lt.release(URL, "2023-10-02"))
        self.assertIsNone(lt.release(URL + "?other=1", DAY))
        self.assertIsNone(lt.release(URL.replace("www.", "else."), DAY))
        self.assertIsNone(
            lt.headline(
                COVER.replace("August".upper(), "JULY"), date.fromisoformat(DAY)
            )
        )
        self.assertEqual(lt.headline(COVER, date.fromisoformat(DAY)), REF)
        self.assertFalse(lt.period("JOLTS July 2023 versus August 2023"))
        self.assertFalse(lt.period("US payrolls August 2023"))
        a, b = pdf(COVER), pdf(TABLE + " INDUSTRY Industry data.", 8)
        kept = lt.extract([a, b], REF, DAY)
        self.assertEqual(kept[-1].text, TABLE)
        self.assertFalse(lt.extract([b], REF, DAY))
        self.assertEqual(
            lt.extract([a, replace(b, url=URL + "#page=6")], REF, DAY), (a,)
        )
        self.assertEqual(
            lt.extract([a, replace(b, page_views=("mismatch",))], REF, DAY), (a,)
        )
        self.assertFalse(lt.extract([a, b], REF, "2023-10-02"))
        self.assertFalse(
            lt.extract(
                [a, b, replace(b, locator="p. 9", url=URL + "#page=9")], REF, DAY
            )
        )

    def test_count_threshold_rejects_altered_columns_units_rate_only_and_duplicates(
        self,
    ):
        p = {"P1": pdf(TABLE, 8).public()}
        vals = rc.derive(Q, DAY, p)
        self.assertEqual(vals["C19"]["value"], "7927500")
        ref = w.core.Ref(passage="P1", quote=TABLE[-137:])
        claim = w.Claim(
            mode="interpretation",
            text="The midpoint is {{C19}} job openings.",
            citations=[ref],
        )
        self.assertIn(
            "7,927,500 job openings",
            w.compile_claim(claim, w.Task(Q, DAY), p, vals)["text"],
        )
        with self.assertRaises(ValueError):
            rc.bind(
                claim.model_copy(update={"text": "The midpoint is {{C19}} dollars."}),
                vals,
            )
        for old, new in (
            ("7,855", "7,854"),
            ("-145", "145"),
            ("-0.1", "-0.5"),
            ("thousands", "millions"),
            ("July 2023", "June 2023"),
            ("seasonally adjusted", "not seasonally adjusted"),
            ("Total.", "Private."),
        ):
            self.assertFalse(
                rc.derive(Q, DAY, {"P1": pdf(TABLE.replace(old, new), 8).public()})
            )
        for other in (
            Q.replace("half", "a third"),
            Q.replace("July", "April"),
            Q.replace("seasonally", "not seasonally"),
            Q.replace("total nonfarm", "private sector"),
        ):
            self.assertFalse(rc.derive(other, DAY, p))

    def test_narrative_headcount_requires_same_month_measure_and_direction(self):
        sentence = "Within separations, quits (2.9 million) and layoffs and discharges (1.4 million) changed little."
        body = COVER + " " + sentence
        self.assertTrue(
            rc.labour_count(
                "2.9 million",
                body,
                [sentence],
                "August quits changed little at ",
                ", despite lower confidence.",
                Q,
            )
        )
        for before in (
            "August layoffs and discharges changed little at ",
            "June quits changed little at ",
            "August quits dropped to ",
        ):
            self.assertFalse(
                rc.labour_count("2.9 million", body, [sentence], before, ".", Q)
            )


class EstimatedInputs(TestCase):
    def test_component_estimate_requires_one_official_qualified_share(self):
        q = "How many percentage points did services contribute to monthly US producer prices in March 2023?"
        text = (
            ppi.HEADER
            + " About one-half of the March advance in final demand prices is attributable to a 0.3-percent increase in the index for final demand services."
        )
        p = pdf(text).public() | {
            "edition": ppi.URL,
            "url": ppi.URL + "#page=1",
            "available": ppi.DAY,
        }
        calc = rc.derive(q, ppi.DAY, {"P1": p})
        self.assertEqual(Decimal(calc["C20"]["value"]), Decimal("0.1"))
        self.assertIn("proxy for about one-half", calc["C20"]["expression"])
        for patch in (
            {"available": "2023-04-14"},
            {"publisher": "Unknown"},
            {"locator": "p. 3"},
            {"text": text.replace("services.", "goods.")},
            {"text": text.replace("About", "Not about")},
        ):
            self.assertFalse(rc.derive(q, ppi.DAY, {"P1": p | patch}))
        self.assertFalse(rc.derive(q.replace("monthly", "annual"), ppi.DAY, {"P1": p}))

    def test_prior_sales_reverse_the_rate_and_require_consistent_channels(self):
        q = "What share of the Oak brand’s year-over-year revenue gain in the first quarter of 2023 did Birch’s decline erase, and what were the wholesale and direct sales?"
        text = "Q1 revenues rose 2% year over year. Birch brand revenue fell 10% to $90 million; DTC dropped 10% to $36 million and wholesale fell 10% to $54 million. The Oak brand rose 20% to $120 million."
        p = {
            "text": text,
            "title": "Birch and Oak report results",
            "kind": "wayback",
            "available": "2023-04-07",
            "url": "https://example.org/a",
            "edition": "https://example.org/a",
        }
        source = evidence.Passage(
            **p, publisher="example.org", locator="archived passage"
        )
        irrelevant = replace(source, text="Annual data.")
        self.assertEqual(
            rc.paired_revenue_source(q, "2023-04-10", [irrelevant] * 20 + [source]),
            source,
        )
        self.assertIsNone(rc.paired_revenue_source(q, "2023-04-06", [source]))
        self.assertIsNone(
            rc.paired_revenue_source(
                q,
                "2023-04-10",
                [source, replace(source, text=text.replace("$120", "$240"))],
            )
        )
        v = rc.derive(q, "2023-04-10", {"P1": p})
        self.assertEqual([Decimal(x["value"]) for x in v.values()], [20, 10, 4, 6, 50])
        claim = w.Claim(
            mode="interpretation",
            text="The offset is approximately {{C25}} percent.",
            citations=[
                w.core.Ref(passage="P1", quote="Q1 revenues rose 2% year over year")
            ],
        )
        checked = w.compile_claim(claim, w.Task(q, "2023-04-10"), {"P1": p}, v)
        self.assertIn("50 percent", checked["text"])
        with self.assertRaisesRegex(ValueError, "estimate"):
            rc.bind(
                claim.model_copy(
                    update={"text": "The offset is exactly {{C25}} percent."}
                ),
                v,
            )
        for old, new in (
            ("Q1", "Q3"),
            ("year over year", "sequentially"),
            ("rose 20%", "may rise 20%"),
            ("90 million", "80 million"),
            ("$120", "C$120"),
            ("10% to $54", "23% to $54"),
            ("Birch", "Ash"),
            ("10% to $90", "100% to $90"),
        ):
            with self.subTest(new=new):
                self.assertFalse(
                    rc.derive(
                        q, "2023-04-10", {"P1": p | {"text": text.replace(old, new)}}
                    )
                )
        self.assertFalse(rc.derive(q, "2023-04-06", {"P1": p}))
        self.assertFalse(
            rc.derive(
                q,
                "2023-04-10",
                {"P1": p, "P2": p | {"text": text.replace("$120", "$131")}},
            )
        )


class RecoveryIsolation(TestCase):
    def test_only_separable_extra_repetitions_can_be_skipped(self):
        ref = w.core.Ref(passage="P1", quote="Original source evidence.")
        locked = w.Claim(
            mode="fact", text="Profit rose {{C1}} percent.", citations=[ref]
        )
        earlier = w.Claim(mode="fact", text="An earlier observation.", citations=[ref])
        repair = w.Claim(
            mode="conditional",
            text="I would favour a rise if volumes recover.",
            citations=[ref],
        )
        groups = {"R1": [locked], "R2": [earlier]}

        def screen(cs, editable=None):
            patch = br.RecoveryPatch(edits=[br.ItemEdit(item="R2", claims=cs)])
            return br.retain_scoped_edits(groups, patch, {"R2"}, editable or {"R2"})

        changed, omitted = screen([locked, repair])
        self.assertEqual(changed.edits[0].claims, [repair])
        self.assertEqual(omitted[0]["duplicated_locked_ids"], ["C1"])
        self.assertEqual(groups, {"R1": [locked], "R2": [earlier]})
        for claims in (
            [locked],
            [repair, locked.model_copy(update={"mode": "conditional"})],
            [
                repair,
                locked.model_copy(update={"text": "A new {{C1}} or {{C2}} result."}),
            ],
        ):
            self.assertFalse(screen(claims)[1])
        self.assertFalse(screen([locked, repair], {"R1", "R2"})[1])
        groups["R2"] = [locked]
        self.assertFalse(screen([locked, repair])[1])
