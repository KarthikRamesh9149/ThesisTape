"""End-to-end controls on the extra material exposed by a numerical research request."""

import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from evaluations.financegym_v2 import (
    assurance,
    batch_recovery,
    calculations,
    duty_schedule,
    evidence,
    gateway,
    issuer_events,
    web_session,
)
from evaluations.financegym_v2 import (
    workflow as w,
)
from scripts.disney_hulu_case import CaseError


def publication(raw):
    original = "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=OJ:L_example"
    cut = "20240801111011"
    return {
        "available": "2024-08-01",
        "kind": "wayback",
        "title": "Example regulation",
        "url": f"https://web.archive.org/web/{cut}/{original}",
        "proof": {
            "capture": cut,
            "original_sha256": evidence.digest(raw),
            "original_url": original,
        },
        "blocks": [
            "The applicable import duty rates are set out in the following table."
        ],
    }


class DatedSchedules(unittest.TestCase):
    html = b"""<table><tr><td>Company</td><td>Provisional countervailing duty</td><td>TARIC additional code</td></tr>
    <tr><td>Group A<table><tr><td>Automotive Co.</td></tr></table></td><td>14,9 %</td><td>93XT</td></tr>
    <tr><td>Group B</td><td>29,1 %</td><td>93XY</td></tr>
    <tr><td>Other cooperating companies (Annex)</td><td>20,8 %</td><td></td></tr></table>"""
    question = "How do the EU provisional duties affect Group A versus its peers?"

    def test_nested_tariff_rows_survive_gate_writer_and_offline_replay(self):
        item = publication(self.html)
        requests = []

        def fetch(url):
            requests.append(url)
            return self.html

        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            gw = gateway.PublicGateway(
                w.Task(self.question, "2024-08-02"), folder, folder, http=fetch
            )
            key = duty_schedule.capture(item["proof"])
            self.assertEqual(gw._read_archive(key), self.html)
            seen = set()
            response = {"sources": [item, item], "request": {"max_date": "2024-08-02"}}
            rows = duty_schedule.collect(
                response, gw.duty_captures, "2024-08-02", folder, seen, gw.health
            )
            self.assertEqual(requests, [key])
            self.assertEqual(len(rows), 3)
            self.assertIn("Group A Automotive Co. | 14,9 % | 93XT", rows[0].text)
            self.assertNotIn("29,1 %", rows[0].text)
            self.assertEqual(
                duty_schedule.collect(
                    response, gw.duty_captures, "2024-08-02", folder, seen, gw.health
                ),
                [],
            )
            selected = evidence.find_primary({}, rows, self.question, "2024-08-02")
            self.assertEqual(set(selected.values()), set(rows))
            self.assertFalse(
                evidence.find_primary({}, rows, self.question, "2024-07-31")
            )
            env = {"passages": [p.public() for p in rows], "search_health": gw.health}
            self.assertEqual(
                web_session.restore_passages(env, "2024-08-02", folder, self.question),
                rows,
            )
            with self.assertRaises(CaseError):
                duty_schedule.verify(rows, gw.health, "2024-07-31", folder)
            with self.assertRaises(CaseError):
                duty_schedule.verify(
                    [replace(rows[0], text="29,1 %"), *rows[1:]],
                    gw.health,
                    "2024-08-02",
                    folder,
                )
            with self.assertRaises(CaseError):
                duty_schedule.verify(rows, [], "2024-08-02", folder)
            next(folder.glob("duty-*.html")).write_bytes(self.html + b" ")
            with self.assertRaises(CaseError):
                duty_schedule.verify(rows, gw.health, "2024-08-02", folder)

    def test_missing_or_ambiguous_rate_never_attached(self):
        for bad in [
            self.html * 2,
            self.html.replace(b"14,9 %", b"14.9"),
            self.html.replace(b"93XT", b"93XY"),
            self.html.replace(b"93XT", b""),
            self.html.replace(b"Company", b"Revenue"),
        ]:
            self.assertFalse(duty_schedule.extract(bad, publication(bad), "2024-08-02"))
        with self.assertRaises(CaseError):
            duty_schedule.extract(
                self.html + b" ", publication(self.html), "2024-08-02"
            )


class ForecastAndEvidence(unittest.TestCase):
    def test_keep_short_period_guidance_ranges_as_one_complete_table(self):
        rows = [
            "Q2 FY25 Guidance Full Year FY25 Guidance",
            "Total revenue $928 - $937 million $3,915 - $4,010 million",
            "Full-year estimates are conditional.",
        ]
        body = (
            "<table>"
            + "".join("<tr><td>" + row + "</td></tr>" for row in rows)
            + "</table>"
        )
        q = "How will revenue guidance be affected?"
        self.assertEqual(issuer_events.revenue_outlook(body, q), [" | ".join(rows)])
        for bad in [
            body.replace("FY25", ""),
            body.replace("million", ""),
            body.replace("revenue", "expenses"),
            body.replace("Guidance", "Actual"),
        ]:
            self.assertFalse(issuer_events.revenue_outlook(bad, q))
        self.assertFalse(issuer_events.revenue_outlook(body, "Who sold their shares?"))

    def test_preserve_original_and_repaired_claims_without_expanding_provider_schema(
        self,
    ):
        def statement(i):
            return w.Claim(
                mode="fact",
                text=f"The operating result in period {i} improved.",
                citations=[{"passage": "P1", "quote": "Operating results"}],
            )

        def compile_one(row):
            return {"text": row.text, "citations": row.citations, "calculation_ids": []}

        old = w.Answer(need="R1", claims=[statement(i) for i in range(4)])
        new = w.Answer(need="R1", claims=[statement(i) for i in range(4, 8)])
        answer, problem = assurance.merge(
            old, new, [compile_one(x) for x in old.claims], compile_one
        )
        self.assertIsNone(problem)
        self.assertEqual(answer.claims, old.claims + new.claims)
        self.assertEqual(
            batch_recovery.replace_items(w.Draft(answers=[answer], outlook=None), {})
            .answers[0]
            .claims,
            answer.claims,
        )
        with self.assertRaises(ValueError):
            w.Answer(need="R1", claims=answer.claims)
        with self.assertRaises(ValueError):
            w.combine_claims("R1", answer.claims + [statement(9)])

    def test_only_an_exact_printed_amount_can_supply_currency_and_multiplier(self):
        def run(left, text, other="The quarterly outflow was US$188.3 million."):
            source = {"P1": {"text": text}, "P2": {"text": other}}
            op = calculations.Plan.model_validate(
                {
                    "operations": [
                        {
                            "left": "P1:" + left,
                            "right": "P2:188.3",
                            "unit": "USD million",
                            "metric": "Coverage gap",
                            "operator": "subtract",
                        }
                    ]
                }
            )
            return calculations.compile_plan(op.operations, source, None)

        ok, errors = run("US$250 million", "The company sold US$250 million of equity.")
        self.assertFalse(errors)
        self.assertEqual(ok["C1"]["value"], "61.7")
        for literal, wording in [
            ("$250 million", "$250 million"),
            ("US$250 million", "US$250 billion"),
            ("US$250 million", "US$1250 million"),
            ("US$250 million", "(US$250 million)"),
            ("US$250 million", "-US$250 million"),
            ("US$250 million", "C$250 million"),
        ]:
            values, issues = run(literal, "The proceeds were " + wording + ".")
            self.assertFalse(values)
            self.assertIn("C1", issues)
