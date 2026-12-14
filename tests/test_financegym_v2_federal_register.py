import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from evaluations.financegym_v2 import federal_register as fr
from evaluations.financegym_v2.evidence import (
    Passage,
    day,
    digest,
    find_primary,
    select,
)
from scripts.disney_hulu_case import CaseError

QUESTION = "How will the U.S. aluminum tariff affect imports of aluminum articles?"
ISSUE = "2025-03-05"
DOC = "2025-03596"
CUTOFF = "2025-03-11"
FIXTURE = Path(__file__).with_name("fixtures") / "federal_register/2025-03596.pdf"


class FederalRegisterTests(TestCase):
    def test_contingent_product_duty_keeps_the_decision_clause_within_budget(self):
        question = "How did the US tariff decision treat steel imports?"
        edition = (
            "https://web.archive.org/web/20250730140000/https://www.whitehouse.gov/"
            "presidential-actions/2025/07/imports-of-steel/"
        )
        text = "After receiving the review, the President may determine whether a higher duty on steel is warranted."
        original = Passage(
            "Steel proclamation",
            edition + "#:~:text=After",
            edition,
            "www.whitehouse.gov",
            "2025-07-30",
            "wayback",
            "archived passage",
            text,
        )
        recommendation = replace(
            original, text="The Secretary recommended a duty on steel."
        )
        other_sector = replace(
            original,
            text="Steel will remain unchanged. The President will decide whether to impose duties on oil.",
        )
        pool = [recommendation, other_sector, original]
        self.assertEqual(
            list(find_primary({}, pool, question, "2025-07-31").values()), [original]
        )
        edition_only = replace(original, url=edition)
        self.assertEqual(
            fr.deferred_duty([edition_only], question, day("2025-07-31"), 1000),
            edition_only,
        )
        self.assertEqual(
            find_primary({"P1": original}, pool, question, "2025-07-31"), {}
        )
        self.assertIsNone(fr.deferred_duty(pool, question, day("2025-07-29"), 1000))
        self.assertIsNone(
            fr.deferred_duty(pool, question, day("2025-07-31"), len(text) - 1)
        )
        for bad in (
            replace(original, available="2025-07-29"),
            replace(original, publisher="other.example"),
            replace(original, kind="wikimedia_revision"),
            replace(original, url=edition + "?link=another-page"),
            replace(original, edition=edition.replace("2025/07/", "2025/08/")),
            replace(
                original, edition=edition.replace("presidential-actions", "fact-sheets")
            ),
            replace(
                original, edition=edition.replace("20250730140000", "20250730990000")
            ),
            other_sector,
            replace(
                original,
                text="Steel imports remain eligible, but the President will decide whether to impose a duty on oil.",
            ),
            recommendation,
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(
                    fr.deferred_duty([bad], question, day("2025-07-31"), 1000)
                )

    def test_original_issue_returns_decision_figures_and_effective_date(self):
        raw = FIXTURE.read_bytes()
        self.assertEqual(
            digest(raw),
            "b7cde2c946480f735f5d86c74aff96507d4e4e76aa4ea67bdb960c3265a09275",
        )
        rows = fr.passages(raw, ISSUE, DOC, CUTOFF)
        writer = select(
            rows,
            [
                QUESTION,
                "When does the aluminum tariff take effect and what is the rate?",
            ],
            CUTOFF,
        )
        self.assertTrue(any("25%" in p.text for p in writer.values()))
        self.assertTrue(any("March 12, 2025" in p.text for p in writer.values()))
        self.assertEqual({p.available for p in rows}, {ISSUE})
        self.assertEqual({p.edition for p in rows}, {fr.edition_url(ISSUE, DOC)})
        self.assertEqual({p.locator for p in rows}, {"p. 1", "p. 2", "p. 3"})

    def test_finds_duty_cell_without_accepting_future_or_other_publisher(self):
        rows = fr.passages(FIXTURE.read_bytes(), ISSUE, DOC, CUTOFF)
        (chosen,) = fr.duty_evidence(rows, QUESTION, day(CUTOFF), 1000)
        self.assertIn("25%", chosen.text)
        self.assertIn(chosen, rows)
        self.assertEqual(fr.duty_evidence(rows, QUESTION, day("2025-03-04"), 1000), [])
        self.assertEqual(fr.duty_evidence(rows, QUESTION, day(CUTOFF), 30), [])
        self.assertEqual(
            fr.duty_evidence(
                [replace(chosen, edition="https://other.example/current")],
                QUESTION,
                day(CUTOFF),
                1000,
            ),
            [],
        )
        self.assertEqual(
            fr.duty_evidence(rows, "How were US steel sales?", day(CUTOFF), 1000), []
        )

    def test_identity_date_and_single_edition_are_checked_against_original(self):
        raw = FIXTURE.read_bytes()
        for data, date, number, end in [
            (raw, ISSUE, DOC, "2025-03-04"),
            (raw, "2025-03-04", DOC, CUTOFF),
            (raw, ISSUE, "2025-11111", CUTOFF),
            (raw.replace(b"D:20250305", b"D:20260305"), ISSUE, DOC, CUTOFF),
        ]:
            with (
                self.subTest(date=date, number=number, end=end),
                self.assertRaises(ValueError),
            ):
                fr.passages(data, date, number, end)

    def test_search_returns_only_gpo_content_and_cache_is_hash_verified(self):
        self.assertIsNone(
            fr.search_term("Do EU aluminum tariffs give us an advantage in Germany?")
        )
        self.assertIsNone(fr.search_term("Is American steel demand improving?"))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)

            def index(url, **_):
                self.assertIn("publication_date", url)

                def row(date, number):
                    pdf = fr.edition_url(date, number)
                    return {
                        "publication_date": date,
                        "document_number": number,
                        "pdf_url": pdf,
                        "title": "CURRENT INDEX METADATA",
                    }

                return json.dumps(
                    {
                        "results": [
                            row("2025-04-08", "2025-11111"),
                            row(ISSUE, DOC)
                            | {"pdf_url": "https://untrusted.example/discovery"},
                            row(ISSUE, DOC),
                        ]
                    }
                ).encode()

            def source(url, **_):
                self.assertEqual(url, fr.edition_url(ISSUE, DOC))
                return FIXTURE.read_bytes()

            result, errors = fr.search(QUESTION, CUTOFF, root, index, source)
            self.assertTrue(result)
            self.assertEqual(errors, {})
            self.assertNotIn("CURRENT INDEX METADATA", str(result))

            def offline(*_, **__):
                self.fail("Replay attempted network")

            self.assertEqual(
                fr.search(QUESTION, CUTOFF, root, offline, offline), (result, {})
            )
            (path,) = root.glob("*.pdf")
            path.write_bytes(path.read_bytes() + b"changed")
            with self.assertRaises(CaseError):
                fr.search(QUESTION, CUTOFF, root, offline, offline)
