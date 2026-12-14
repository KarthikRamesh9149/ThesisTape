import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from evaluations.financegym_v2 import federal_register as fr
from evaluations.financegym_v2.evidence import Passage, day, find_primary
from scripts.disney_hulu_case import CaseError

RELEASE = "2025-03-05"
DOC = "2025-03596"
CUTOFF = "2025-03-11"
QUESTION = "How will the U.S. adjust import tariffs on aluminum and when would the change take effect?"
URL = f"https://web.archive.org/web/20250306210300/https://www.federalregister.gov/documents/2025/03/05/{DOC}/imports-of-aluminum"
FIXTURE = Path(__file__).with_name("fixtures") / f"federal_register/{DOC}.pdf"


def archived(url=URL):
    return Passage(
        "Aluminum tariffs",
        url,
        url,
        "www.federalregister.gov",
        "2025-03-06",
        "wayback",
        "archived passage",
        "Search lead, not official evidence.",
    )


class NoticeLeads(unittest.TestCase):
    def test_verified_original_from_dated_link_and_offline_receipt(self):
        raw = FIXTURE.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            calls = []

            def fetch(url, *, max_bytes):
                calls.append(url)
                self.assertGreaterEqual(max_bytes, len(raw))
                return raw

            docs, errors = fr.archived_documents(
                [archived(), archived()], QUESTION, CUTOFF, directory, fetch
            )
            self.assertFalse(errors)
            self.assertEqual(calls, [fr.edition_url(RELEASE, DOC)])
            self.assertTrue(docs)
            self.assertEqual({p.edition for p in docs}, set(calls))
            self.assertNotIn("Search lead", str(docs))

            def offline(*args, **kwargs):
                self.fail("Reused archive receipt attempted another HTTP request.")

            self.assertEqual(
                fr.archived_documents(
                    [archived()], QUESTION, CUTOFF, directory, offline
                ),
                (docs, {}),
            )
            saved = next(directory.glob("*.pdf"))
            saved.write_bytes(raw + b"tamper")
            with self.assertRaises(CaseError):
                fr.archived_documents(
                    [archived()], QUESTION, CUTOFF, directory, offline
                )

    def test_untrusted_leads_never_nominate_a_url_or_launder_another_notice(self):
        for altered in (
            URL.replace("federalregister.gov", "federalregister.gov.example"),
            URL.replace("federalregister.gov", "federalregister.gov@other.example"),
            URL.replace("web.archive.org", "unrelated.example"),
            URL.replace("20250306", "20250401"),
            URL.replace("/03/05/", "/03/15/"),
            URL.replace(DOC, "invalid"),
            URL.replace("documents/", "documents/../"),
            URL + "?host=other",
        ):
            with self.subTest(altered=altered), tempfile.TemporaryDirectory() as tmp:

                def offline(*args, **kwargs):
                    self.fail("Invalid lead reached transport")

                self.assertEqual(
                    fr.archived_documents(
                        [archived(altered)], QUESTION, CUTOFF, Path(tmp), offline
                    ),
                    ([], {}),
                )
        with tempfile.TemporaryDirectory() as tmp:

            def wrong(*args, **kwargs):
                return FIXTURE.read_bytes()

            found, errors = fr.archived_documents(
                [archived(URL.replace(DOC, "2025-22222"))],
                QUESTION,
                CUTOFF,
                Path(tmp),
                wrong,
            )
            self.assertFalse(found)
            self.assertTrue(errors)
            self.assertFalse(list(Path(tmp).glob("*.json")))

    def test_comment_topics_stay_with_the_qualified_invitation_for_the_product_notice(
        self,
    ):
        q = "How would the proposed U.S. copper tariff change and what is open for public comment?"
        edition = fr.edition_url(RELEASE, DOC)
        draft = Passage(
            "Federal Register",
            edition + "#page=3",
            edition,
            "US GPO",
            RELEASE,
            "publisher_pdf",
            "p. 3",
            "",
        )
        scope = replace(draft, text="Copper: Increase rate to 30 percent in 2027;")
        topics = "With respect to proposed tariff modifications, interested persons are invited to comment on: D The effects on consumers. D For steel alone, whether the rate should be higher. D Whether the tariff lines cover the intended products."
        other = replace(
            draft,
            edition=fr.edition_url(RELEASE, "2025-11111"),
            text=topics + " D Completely unrelated rule.",
        )
        proposal = replace(
            draft,
            text=topics
            + " With respect to the exclusion process, interested parties may apply.",
        )
        selected = fr.scoped_duties([scope, proposal, other], q, day(CUTOFF), 1800)
        self.assertIn(topics, {p.text for p in selected})
        self.assertNotIn("Completely unrelated", str(selected))
        self.assertNotIn("may apply", str(selected))
        self.assertFalse(fr.comment_topics([other], {edition}, 1800))
        self.assertFalse(fr.comment_topics([proposal], {edition}, 65))

    def test_scoped_directive_classification_and_event_year(self):
        q = "When would a proposed U.S. copper tariff take effect and how should it change?"
        edition = fr.edition_url(RELEASE, DOC)
        base = Passage(
            "Federal Register",
            edition + "#page=2",
            edition,
            "US GPO",
            RELEASE,
            "publisher_pdf",
            "p. 2",
            "",
        )

        def at(text):
            return replace(base, text=text)

        directive = at(
            "Steel: Increase rate to 10 percent in 2026; Copper: Increase rate to 30 percent in 2027; Oil: Increase rate to 20 percent in 2026."
        )
        row = at(
            "Copper Refined bars 7403.11.00 bars and cathodes 30% 2027. Zinc bars 7901.11.00 20% 2027"
        )
        schedule = at(
            "Proposed increases in 2026 be effective July 1, 2026, and that increases in 2027 and 2028 be effective January 1 of the corresponding year."
        )
        distractors = [
            at(
                "Copper industry. A subsidiary means more than 50 percent of equity is owned."
            ),
            at(
                "Copper metal classifications 7403.11.00 and 7403.12.00 10% 2026 30% 2027"
            ),
            at("Copper bars; Steel classification 7203.11.00 10% 2026"),
            replace(directive, available="2025-05-01"),
            replace(directive, edition="https://untrusted.example/latest"),
        ]
        picked = fr.scoped_duties(
            [*distractors, directive, row, schedule], q, day(CUTOFF), 800
        )
        self.assertEqual(
            [p.text for p in picked],
            [
                "Copper: Increase rate to 30 percent in 2027",
                "Copper Refined bars 7403.11.00 bars and cathodes 30% 2027",
                "increases in 2027 and 2028 be effective January 1 of the corresponding year",
            ],
        )
        self.assertFalse(fr.scoped_duties(distractors, q, day(CUTOFF), 800))
        unrelated = replace(
            directive,
            publisher="Unrelated",
            edition="https://other.example/x",
            text="Unrelated report",
        )
        chosen = find_primary(
            {"P1": unrelated}, [unrelated, directive, row, schedule], q, CUTOFF
        )
        self.assertTrue({p.text for p in picked} <= {p.text for p in chosen.values()})
