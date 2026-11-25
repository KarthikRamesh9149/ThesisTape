import json
import unittest
from copy import deepcopy

from evaluations.financegym_v2.prompt_packet import pack_prompt
from scripts.sol_baseline import json_bytes


class PromptPacketTests(unittest.TestCase):
    def prompt(self, passages=None):
        payload = {"question": "What changed?", "cutoff": "2023-02-15"}
        if passages is not None:
            payload["passages"] = passages
        return {
            "instructions": "Check all quoted evidence.",
            "input": json_bytes(payload).decode(),
            "model": "fixed",
        }

    def row(self, n):
        edition = "https://example.org/quarterly-releases/february2023.pdf"
        return {
            "text": f"Capital: €2.4 billion\n  line {n}.",
            "locator": f"p. {n}",
            "title": "2023 quarterly results and management discussion",
            "available": "2023-02-15",
            "kind": "publisher_pdf",
            "publisher": "Issuer",
            "edition": edition,
            "url": edition + f"#page={n}",
            "proof": {"verified": True},
        }

    def test_roundtrip_preserves_witnesses_metadata_urls_and_instructions(self):
        passages = {f"P{n}": self.row(n) for n in range(1, 11)}
        passages["P2"]["url"] = "https://archive.example.org/other-view#2"
        passages["P3"]["available"] = "2023-02-14"
        original = self.prompt(passages)
        before = deepcopy(original)
        packed = pack_prompt(original)
        self.assertEqual(original, before)
        self.assertTrue(packed["instructions"].startswith(original["instructions"]))
        self.assertEqual(packed["model"], original["model"])
        context = json.loads(packed["input"])
        documents = context.pop("source_documents")
        self.assertEqual(len(documents), 2)
        for entry in context["passages"].values():
            shared = documents[entry.pop("doc")]
            if "url_suffix" in entry:
                entry["url"] = shared["edition"] + entry.pop("url_suffix")
            entry.update(shared)
        self.assertEqual(context, json.loads(original["input"]))
        self.assertLess(len(json_bytes(packed)), len(json_bytes(original)))
        self.assertEqual(pack_prompt(packed), packed)

    def test_planning_and_empty_evidence_remain_byte_identical(self):
        for passages in (None, {}):
            prompt = self.prompt(passages)
            self.assertIs(pack_prompt(prompt), prompt)

    def test_existing_schemas_and_tiny_packets_preserve_original_fields(self):
        for row in (self.row(1), {"doc": "preexisting", "text": "specimen"}):
            original = self.prompt({"P1": row})
            packed = pack_prompt(original)
            self.assertEqual(packed["instructions"], original["instructions"])
            self.assertEqual(json.loads(packed["input"]), json.loads(original["input"]))
