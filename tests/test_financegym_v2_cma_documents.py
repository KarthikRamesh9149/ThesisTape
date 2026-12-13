import json
import unittest
from dataclasses import replace
from unittest.mock import Mock

from evaluations.financegym_v2 import cma_documents as cma
from evaluations.financegym_v2.evidence import Passage


class CMAEvidence(unittest.TestCase):
    def test_regulator_aliases_require_uk_context(self):
        for label in (
            "UK competition authority",
            "UK's competition watchdog",
            "British competition regulator",
        ):
            self.assertTrue(cma.is_case(f"What did the {label} decide?"))
        for label in (
            "Australian competition authority",
            "German competition watchdog",
        ):
            self.assertFalse(cma.is_case(f"What did the {label} decide?"))

    case = "https://www.gov.uk/cma-cases/example-merger-inquiry"
    asset = "https://assets.publishing.service.gov.uk/media/6565c0e362180b0012ce82c8/notice.pdf"
    stamp = "20231129172240"
    cutoff = "2023-11-30"

    def setUp(self):
        self.url = f"https://web.archive.org/web/{self.stamp}/{self.case}"
        self.lead = Passage(
            "Example case",
            self.url,
            self.url,
            "www.gov.uk",
            "2023-11-29",
            "wayback",
            "index",
            "Possible remedies in an archived merger inquiry.",
        )

    def test_only_verified_case_capture_opens_and_future_attachments_stay_unread(self):
        seen = []

        def fetch(url, *, max_bytes):
            seen.append(url)
            if url == self.url.replace(self.stamp + "/", self.stamp + "id_/"):
                return f'<a href="{self.asset}">Notice of possible remedies (PDF)</a>'.encode()
            self.assertTrue(url.startswith("https://archive.org/wayback/available?"))
            return json.dumps(
                {
                    "archived_snapshots": {
                        "closest": {
                            "status": "200",
                            "available": True,
                            "timestamp": "20231214110324",
                            "url": "https://web.archive.org/web/20231214110324/"
                            + self.asset,
                        }
                    }
                }
            ).encode()

        found, _ = cma.documents(
            [self.lead], "What remedies did the UK CMA propose?", self.cutoff, fetch, {}
        )
        self.assertFalse(found)
        self.assertGreater(len(seen), 1)
        for changed in [
            replace(self.lead, kind="wiki"),
            replace(self.lead, available="2023-11-28"),
            replace(self.lead, edition=self.url.replace("gov.uk", "gov.uk.example")),
            replace(
                self.lead,
                edition=self.url.replace(self.stamp, "20231201172240"),
                available="2023-12-01",
            ),
        ]:
            no_request = Mock(
                side_effect=AssertionError("invalid index reached transport")
            )
            self.assertEqual(
                cma.documents(
                    [changed], "possible remedies", self.cutoff, no_request, {}
                ),
                ([], {}),
            )
            no_request.assert_not_called()

    def test_evidence_labels_cannot_redirect_to_outsiders_or_party_responses(self):
        parser = cma.Attachments()
        parser.feed(
            f'<a href="{self.asset}"><b>Notice of possible remedies</b> (PDF, 16KB)</a>'
            f'<a href="{self.asset.replace("notice.pdf", "other.pdf")}">Party response to provisional findings</a>'
            '<a href="https://other.example/remedies.pdf">Provisional findings</a>'
        )
        self.assertEqual(parser.links, {self.asset: "Notice of possible remedies"})

    def test_operating_terms_belong_to_the_cited_page_and_dated_original(self):
        text = "We are considering the following structural remedies: (a) prohibition of this merger and (b) divestiture of the overlapping business. 18. Other options may be proposed. The CMA invites comments on possible remedies by 17:00 on 12 December 2023."
        url = f"https://web.archive.org/web/{self.stamp}/{self.asset}"
        p = Passage(
            "Notice of possible remedies",
            url + "#page=4",
            url,
            "UK Competition and Markets Authority",
            "2023-11-29",
            "publisher_pdf",
            "p. 4",
            text,
            (text,),
        )
        question = "What remedies did the UK CMA consider?"
        found = cma.operative_passages([p], question, self.cutoff)
        self.assertEqual(len(found), 2)
        self.assertTrue(all(i.text in text and i.url == p.url for i in found))
        self.assertIn("divestiture", found[0].text)
        self.assertIn("12 December 2023", found[1].text)
        for bad in [
            replace(p, url=url + "#page=7"),
            replace(p, available="2023-12-01"),
            replace(p, edition=url.replace("service.gov.uk", "other.example")),
            replace(p, publisher="A news site"),
        ]:
            self.assertEqual(cma.operative_passages([bad], question, self.cutoff), [])
