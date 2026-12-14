"""Segment and release evidence stays attached to the printed period and column basis."""

from types import SimpleNamespace
from unittest import TestCase

from evaluations.financegym_v2 import batch_recovery, model_meter
from evaluations.financegym_v2 import forecast_budget as fb
from evaluations.financegym_v2 import issuer_events as ie
from evaluations.financegym_v2 import workflow as w


def table(rows):
    return "<table>" + "".join("<tr><td>" + s + "</td></tr>" for s in rows) + "</table>"


class TableDelivery(TestCase):
    def test_preceding_scale_and_signed_row_must_both_be_quoted(self):
        h = "(Millions of dollars) First Quarter 2024 First Quarter 2023 $ Change % Change"
        row = "Northern Systems $ 450 $ 470 $ (20) (4 %)"
        page = {
            "kind": ie.KIND,
            "locator": "EX-99.1 table · release",
            "text": f"Profit by Segment | {h} | {row}",
        }
        refs = [h, row]
        self.assertEqual(
            ie.dollar_table_basis(page, "$ (20)", refs), "(Millions of dollars)"
        )
        for literal in ("20", "(20)", "$ 20", "$ (4 %)", "$ 45", "$ 4500", "$ 2024"):
            self.assertIsNone(ie.dollar_table_basis(page, literal, refs))
        for quotes in (
            [h],
            [row],
            [h, "$ 450"],
            [h.replace("Millions", "Billions"), row],
        ):
            self.assertIsNone(ie.dollar_table_basis(page, "$ 450", quotes))
        for bad in ("EPS ", "Per-share ", "Rate ", "In billions "):
            line = bad + row
            other = {**page, "text": page["text"].replace(row, line)}
            self.assertIsNone(ie.dollar_table_basis(other, "$ 450", [h, line]))

    def test_regional_explanation_stays_with_named_segment(self):
        q = "Which factors explain changes in Northern Systems’ first-quarter sales?"
        block = "Northern Systems’ total sales were $600 million in the first quarter of 2024."
        bullets = [
            "•Prices increased in the western region.",
            "•Customers in Asia reduced their stock.",
        ]
        other = (
            "Other Systems’ total sales were $180 million in the first quarter of 2024."
        )
        self.assertEqual(
            ie.segment_narrative([block, *bullets, other, "•A distinct business."], q),
            [" ".join([block, *bullets])],
        )
        self.assertEqual(ie.segment_narrative([other, *bullets], q), [])
        self.assertEqual(
            ie.segment_narrative([block, *bullets], "What happened to cash?"), []
        )

    def test_correction_room_and_recheck_remain_funded_together(self):
        prior = {"last_review_input_tokens": 9000, "last_review_output_tokens": 420}
        compact = batch_recovery.allowances(prior, 1, 1, arm="adaptive")
        large = batch_recovery.allowances(prior, 6, 7, arm="adaptive")
        writer, reviewer, protected = large
        self.assertEqual(writer, 4096)
        self.assertLess(compact[0], writer)
        self.assertGreater(reviewer, compact[1])
        self.assertEqual(
            protected,
            model_meter.reservation_cost(
                9000 + writer + 512, reviewer, model_meter.ASTRA_63
            ),
        )
        self.assertEqual(batch_recovery.allowances(prior, 6, 7, arm="team")[0], 2600)

    def test_full_verdict_list_for_first_review_and_recovery(self):
        needs = {"R1": {}, "R2": {}, "R3": {}}
        for schema in (w.Review, batch_recovery.RecoveryReview):
            msg = w.typed_prompt(
                model_meter.ASTRA_63, "Review all claims.", {"needs": needs}, schema
            )
            w.require_all_verdicts(msg, needs)
            data = msg["text"]["format"]["schema"]
            checks = data["properties"]["checks"]
            self.assertEqual((checks["minItems"], checks["maxItems"]), (8, 8))
            self.assertEqual(
                data["$defs"]["Verdict"]["properties"]["item"]["enum"],
                [*needs, *w.FIELDS],
            )
            self.assertNotIn(
                "minItems", schema.model_json_schema()["properties"]["checks"]
            )

    def test_announcement_and_actual_timetable_are_distinct(self):
        q = "Will this acquisition close by the end of the year?"
        p = SimpleNamespace(
            kind="sec_current_report",
            text="The parties expect to close by December 2024 after regulatory review.",
        )
        self.assertTrue(fb.timing_gap(q, {"P1": p}))
        p.text = "The shareholder vote is scheduled for April 11, 2024."
        self.assertFalse(fb.timing_gap(q, {"P1": p}))
        p.kind = "wikimedia_revision"
        self.assertTrue(fb.timing_gap(q, {"P1": p}))
        self.assertFalse(fb.timing_gap("How have sales changed?", {}))

    def test_agreement_survives_more_recent_procedural_filings(self):
        rows = [
            [
                "123",
                str(n),
                "8-K",
                f"2024-01-0{n}",
                "16:00",
                "doc.htm",
                "1.01,8.01" if n == 1 else "8.01",
            ]
            for n in range(1, 7)
        ]
        q = "What must happen before this merger closes?"
        self.assertEqual(ie._rank(rows, q), [rows[5], rows[4], rows[0]])
        self.assertEqual(ie._rank(rows, "Earnings results"), [rows[5]])
        rows[4][-1] = "1.01"
        self.assertEqual(ie._rank(rows, q), [rows[5], rows[4], rows[3]])
        artifact = SimpleNamespace(
            kind="wikimedia_revision",
            text="This island was a popular holiday destination.",
        )
        self.assertFalse(fb.deal_background(q, artifact))
        self.assertTrue(
            fb.deal_background("Describe historic tourism on this island", artifact)
        )
        self.assertTrue(
            fb.deal_background(
                q, SimpleNamespace(kind="sec_current_report", text=artifact.text)
            )
        )
        artifact.text = "The two companies announced the transaction on Friday."
        self.assertTrue(fb.deal_background(q, artifact))

    def test_only_leaders_change_in_a_unique_printed_pdf_row(self):
        label = "Average hours (private)"
        series = " 36.5 31.2 34.0 36.5"
        row = label + ". " * 58 + "." + series
        src = {
            "kind": "publisher_pdf",
            "locator": "p. 7",
            "text": "April May June July " + row,
        }
        ref = w.core.Ref(passage="P8", quote=label + ". " * 12 + "." + series)
        found = w.printed_leader(ref, {"P8": src})
        self.assertEqual(found.quote, row)
        self.assertEqual(w.core.evidence_id(found, {"P8": src}), "P8")
        for text in (
            row.replace("private", "public"),
            row.replace("34.0", "34.8"),
            row + "7",
            row + " " + row,
            row.replace(". . .", "foreign words"),
            row.replace(". ", ". " * 4),
        ):
            self.assertIs(w.printed_leader(ref, {"P8": {**src, "text": text}}), ref)
        self.assertIs(w.printed_leader(ref, {"P8": {**src, "kind": "wayback"}}), ref)

    def test_segment_units_do_not_come_from_another_table_on_the_same_page(self):
        task = w.Task("What were the segment earnings?", "2024-06-30")
        row = "Net sales $ 220 $ 300"
        p = {
            "url": "https://example.com/report",
            "text": "(in millions) | 2023 2024 | South | "
            + row
            + " | Margin 20 % 15 %",
            "kind": ie.KIND,
            "locator": "EX-99.1 segment table · example",
            "proof": {"locator": "table"},
        }
        other = {**p, "text": "(in billions)"}

        def evaluate(text, refs):
            c = w.Claim(
                mode="fact",
                text=text,
                citations=[w.core.Ref(passage=pid, quote=q) for pid, q in refs],
            )
            return w.compile_claim(c, task, {"P1": p, "P2": other}, {})

        base = "The segment posted {{P1|$ 300}} million in sales."
        refs = [("P1", row), ("P1", "(in millions)")]
        self.assertIn("300", evaluate(base, refs)["text"])
        with self.assertRaises(ValueError):
            evaluate(
                base.replace("million", "billion"),
                [("P1", row), ("P2", "(in billions)")],
            )
        with self.assertRaises(ValueError):
            evaluate(
                "The segment earned {{P1|20}} million.",
                [("P1", "Margin 20 % 15 %"), refs[1]],
            )
        with self.assertRaises(ValueError):
            evaluate(base, [refs[0]])
        heading = "(in millions; except percentages; unaudited)"
        p["text"] = p["text"].replace("(in millions)", heading)
        self.assertIn("300", evaluate(base, [refs[0], ("P1", heading)])["text"])
        with self.assertRaises(ValueError):
            evaluate(base, [refs[0]])
        with self.assertRaises(ValueError):
            evaluate(
                "Sales reached {{P1|20}} million.",
                [("P1", "Margin 20 % 15 %"), ("P1", heading)],
            )

    def test_earnings_without_keyword(self):
        q = "In the second quarter how did operating losses at Summit West change?"
        self.assertTrue(ie.relevant(q))
        self.assertFalse(ie.operating_results("When was the issuer acquired?"))
        self.assertFalse(ie.operating_results("Does the second quarter end on Monday?"))

    def test_slice_ends_before_a_different_segment(self):
        q = "How did Summit West revenue and margin change in Q2?"
        rows = [
            "Three Months Ended June 30,",
            "2023 2024",
            "Summit West",
            "Net sales $ 245 $ 300",
            "Operating income $ 25 $ 30",
            "Eastern Division",
            "Net sales $ 7,100 $ 8,820",
            "Operating income $ 790 $ 781",
        ]
        html = "<p>Performance (in millions) (unaudited)</p>" + table(rows)
        self.assertEqual(
            ie.segment_sections(html, q),
            ["(in millions) (unaudited) | " + " | ".join(rows[:5])],
        )
        self.assertFalse(
            ie.segment_sections(
                html, "How did the Northern Division's revenue change in Q2?"
            )
        )
        self.assertFalse(ie.segment_sections(table(rows[2:]), q))
        later = ie.segment_sections(table(["Prior (in millions)"]) + table(rows), q)
        self.assertEqual(later, [" | ".join(rows[:5])])

    def test_column_identity_and_period_for_each_table(self):
        question = (
            "Did AB North America segment sales rise after first-quarter results?"
        )
        headers = [
            "ABNA ABE Other Total",
            "Three Months Ended March 31, 2024",
            "Net sales $ 49 $ 43 $ 10 $ 102",
            "Purchases $ 2 $ 3 $ 1 $ 6",
        ]
        prior = [
            s.replace("2024", "2023").replace("49", "45").replace("102", "98")
            for s in headers
        ]
        (row,) = ie.segment_sections(table(headers + prior), question)
        self.assertEqual(row, " | ".join(headers[:3] + prior[:3]))
        self.assertFalse(ie.segment_sections(table(headers + prior[1:]), question))
        self.assertFalse(
            ie.segment_sections(
                table(headers + prior),
                "How did XX North America segment sales change this quarter?",
            )
        )

    def test_named_adjusted_comparison_preserves_group_header_and_scope(self):
        rows = [
            "Three Months Ended",
            "($M) March 31, 2024 March 31, 2023 Change % Change",
            "EBIT-adjusted margin 4 % 6 % (2 ppts) (33) %",
            "ABNA EBIT-adjusted $ 220 $ 250 $ (30) (12) %",
            "ABNA EBIT-adjusted margin 5 % 8 % (3 ppts) (37.5) %",
            "ABE profit $ 300 $ 300 $ 0 0 %",
        ]
        (p,) = ie.segment_sections(
            table(rows),
            "How did AB North America adjusted EBIT margin change in the first quarter?",
        )
        self.assertEqual(p, " | ".join(rows[:2] + rows[3:5]))
