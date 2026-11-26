import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from evaluations.financegym_v2.evaluator import (
    guidance_filings,
    guidance_replay,
    guidance_study,
    issuer_guidance,
)


class RevenueGuidanceStudyTests(TestCase):
    def test_originals_reproduce_registered_predictions_scores_and_statements(self):
        result = guidance_replay.replay(guidance_replay.ARCHIVE)
        self.assertEqual(result["enrolled"], 36)
        self.assertEqual(
            result["statement_matches"], result["release_headlines_checked"]
        )
        self.assertEqual(result["statement_matches"], 51)
        self.assertFalse(result["passed_registered_rule"])
        precise = result["scored_with_statement_precision"]
        self.assertFalse(precise["passed_registered_rule"])
        self.assertEqual(precise["pooled"]["inside_guidance"], 8)

    def test_a_changed_archive_cannot_be_used_for_replay(self):
        with TemporaryDirectory() as tmp:
            changed = Path(tmp) / "changed.zip"
            changed.write_bytes(guidance_replay.ARCHIVE.read_bytes() + b".")
            with self.assertRaisesRegex(ValueError, "archive changed"):
                guidance_replay.replay(changed)

    def test_forecast_never_observes_the_target_and_checks_vintages(self):
        rows = json.loads((guidance_study.DATA / "releases.json").read_bytes())
        original = guidance_study.forecast(rows)[0]
        target = next(
            r for r in rows if (r["issuer"], r["period"]) == ("Amazon", "FY2023Q1")
        )
        # Even an extreme change to the outcome cannot alter that quarter's prediction.
        target["actual_usd_bn"] = "9000"
        self.assertEqual(guidance_study.forecast(rows)[0], original)
        target["available"] = original["cutoff"]
        frozen = json.loads((guidance_study.DATA / "forecasts.json").read_bytes())
        with self.assertRaisesRegex(ValueError, "outcome release"):
            guidance_study.evaluate(frozen, rows)
        target["available"] = "2099-01-01"
        with self.assertRaisesRegex(ValueError, "identity or order"):
            guidance_study.forecast(rows)

    def test_index_requires_an_explicit_unique_exhibit_and_uses_utc_cutoff(self):
        row = {
            "accession": "0001018724-23-000004",
            "cik": "1018724",
            "filed": "2023-02-02",
            "submissions_available": "2023-02-02",
        }

        def get_index(kind, stamp, extra=b""):
            def get(url, *, max_bytes):
                self.assertEqual(
                    url,
                    guidance_filings.url_base(row) + row["accession"] + "-index.htm",
                )
                return (
                    (
                        f"<html><div>{row['accession']}</div><div>Filing Date {row['filed']}</div><div>Accepted {stamp}</div>"
                        f'<table><tr><td><a href="earnings.htm">exhibit</a></td><td>{kind}</td></tr>'
                    ).encode()
                    + extra
                    + b"</table></html>"
                )

            return get

        stamp = "2023-02-02 20:00:00"
        get = get_index("EX-99.1", stamp)
        self.assertIsNone(guidance_filings.original(row, "2023-02-02", get))
        admitted = guidance_filings.original(row, "2023-02-03", get)
        self.assertEqual(admitted["accepted_utc"], "2023-02-03T01:00:00+00:00")
        for kind in ("EX-99", "EX-99.2"):
            self.assertIsNone(
                guidance_filings.original(row, "2023-02-03", get_index(kind, stamp))
            )
        duplicate = b'<tr><td><a href="other.htm">other</a></td><td>EX-99.1</td></tr>'
        self.assertIsNone(
            guidance_filings.original(
                row, "2023-02-03", get_index("EX-99.1", stamp, duplicate)
            )
        )

    def test_quarterly_guidance_requires_the_consolidated_row_and_matching_column(self):
        table = b"""<table><tr><td></td><td colspan="3">Q1 FY24 Guidance</td><td colspan="3">FY24 Guidance</td></tr>
        <tr><td>Subscription revenue</td><td colspan="3">$6.1 - $6.2 billion</td><td colspan="3">$24 - $25 billion</td></tr>
        <tr><td>Revenue (1)</td><td colspan="3">$8.1 - $8.2 billion</td><td colspan="3">$34 - $35 billion</td></tr></table>"""
        guide = issuer_guidance.next_guidance("", 2023, 4, table)
        self.assertEqual(
            (guide["target"], guide["low_usd_bn"], guide["high_usd_bn"]),
            ("FY2024Q1", "8.1", "8.2"),
        )
        for invalid in (
            table.replace(b"Q1 FY24", b"Q2 FY24"),
            table.replace(b"Revenue (1)", b"Sales Cloud revenue"),
            table.replace(b">FY24 Guidance", b">Q1 FY24 Guidance"),
        ):
            self.assertIsNone(issuer_guidance.next_guidance("", 2023, 4, invalid))
        contrary = "first quarter fiscal 2024 revenue guidance of $9.1 to $9.2 billion"
        self.assertIsNone(issuer_guidance.next_guidance(contrary, 2023, 4, table))

    def test_percentage_tolerance_is_converted_only_for_the_stated_scope(self):
        stem = "outlook for the second quarter of fiscal 2024 is as follows: Revenue is expected to be $10 billion, plus or minus 2 percent"
        out = issuer_guidance.next_guidance(stem, 2024, 1)
        self.assertEqual((out["low_usd_bn"], out["high_usd_bn"]), ("9.8", "10.2"))
        self.assertIn("plus or minus 2 percent", out["quote"])
        self.assertIsNone(
            issuer_guidance.next_guidance("Gaming segment " + stem, 2024, 1)
        )
        self.assertIsNone(issuer_guidance.next_guidance(stem, 2025, 1))
        self.assertIsNone(
            issuer_guidance.report_period(
                "NVIDIA",
                "NVIDIA preliminary quarterly financial results for the second quarter of fiscal 2024",
            )
        )
