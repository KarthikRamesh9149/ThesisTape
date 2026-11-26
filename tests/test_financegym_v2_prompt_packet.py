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


class ReviewPacketTests(unittest.TestCase):
    def create(self):
        rows = {f"P{i}": PromptPacketTests().row(i) for i in range(1, 8)}
        rows["P3"]["url"] = "https://archive.example.org/quarter?edition=v1#location"
        claim = "Retail volumes rose in March while domestic investment remained weak."
        other = "Employment gains partly offset the rise in unemployment."
        items = {
            "R1": [claim, other],
            "base_case": ["If permits stay weak, construction spending could decline."],
        }
        memo = "# Memo\n\n" + claim
        for k, row in rows.items():
            memo += f" [{k}, {row['locator']}](<{row['url']}>)"
        memo += "\n\n" + other + "\n\n" + items["base_case"][0]
        ctx = {
            "exact_memo": memo,
            "item_text": items,
            "passages": rows,
            "needs": {
                "R1": {
                    "anchor": "retail volumes",
                    "question": "What do the volumes imply?",
                    "search": {"query": "Retail data"},
                }
            },
        }
        return ctx

    def pack(self, ctx):
        prompt = {
            "model": "fixed",
            "instructions": "Grade the complete memo.",
            "input": json_bytes(ctx).decode(),
        }
        return json.loads(pack_prompt(prompt)["input"])

    def test_review_reconstructs_every_word_link_and_item_in_order(self):
        from evaluations.financegym_v2.prompt_packet import review_text

        ctx = self.create()
        packed = self.pack(ctx)
        self.assertIn("memo_layout", packed)
        self.assertIn("⟦R1.2⟧", packed["memo_layout"])
        self.assertIn("[P3, p. 3][P3]", packed["memo_layout"])
        self.assertEqual(review_text(packed), ctx["exact_memo"])
        self.assertEqual(packed["item_text"], ctx["item_text"])
        self.assertEqual(
            packed["needs"]["R1"],
            {k: v for k, v in ctx["needs"]["R1"].items() if k != "search"},
        )
        self.assertEqual(
            {k: v["text"] for k, v in packed["passages"].items()},
            {k: v["text"] for k, v in ctx["passages"].items()},
        )

    def test_ambiguous_literals_and_swapped_source_urls_are_never_rewritten(self):
        from evaluations.financegym_v2.prompt_packet import review_text

        ctx = self.create()
        ctx["item_text"]["R2"] = ctx["item_text"]["R1"][:1]
        ctx["exact_memo"] += "\n[P1, p. 2](<https://incorrect.example.org>)"
        packed = self.pack(ctx)
        self.assertEqual(review_text(packed), ctx["exact_memo"])
        self.assertIn(ctx["item_text"]["R1"][0], packed["memo_layout"])
        self.assertIn("https://incorrect.example.org", packed["memo_layout"])
        for literal in ("⟦R1.1⟧", "[P1, p. 1][P1]"):
            c = {**ctx, "exact_memo": ctx["exact_memo"] + literal}
            self.assertEqual(self.pack(c)["exact_memo"], c["exact_memo"])
