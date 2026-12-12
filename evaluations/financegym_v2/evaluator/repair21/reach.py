"""Evaluate only after unlabelled selection. Earlier snapshots are separate sensitivity checks."""

import sys
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from scripts.sol_baseline import json_bytes

from ... import workflow as w
from ...evidence import day
from ...quality_account import require
from .. import rehearsal
from .discovery import PROBES, packet, saved

TARGETS = {
    "sports": (
        "2021-11-04",
        "/JD_Sports_Footasylum_Summary.pdf",
        [
            "sports-inspired casual footwear",
            "sale of the entirety",
            "approved by the cma",
        ],
    ),
    "markets": (
        "2019-04-25",
        "/Executive_summary.pdf",
        ["decided to prohibit", "national basis", "local areas"],
    ),
    "fed": (
        "2023-03-22",
        "/monetary20230322a1.pdf",
        ["decided to raise", "4-3/4 to 5 percent"],
    ),
    "prices": (
        "2024-06-25",
        "/dq240625a-eng.pdf",
        [
            "rose 2.9% on a year-over-year basis in may",
            "gasoline 4.09 230.3 246.3 243.2 -1.3 5.6",
            "services, which rose 4.6%",
        ],
    ),
    "issuer": (
        "2024-04-30",
        "/amzn-20240331xex991.htm",
        [
            "net sales increased 13%",
            "$143.3 billion",
            "aws segment operating income was $9.4 billion",
            "$5.1",
        ],
    ),
    "mpc": (
        "2024-08-01",
        "/monetary-policy-summary-and-minutes-august-2024.pdf",
        ["majority of 5–4", "reduce bank rate", "to 5%"],
    ),
}


def handoff(rows, q, cutoff):
    writer = []
    req = w.request

    def observe(stage, model, instructions, payload, *args, **kwargs):
        if stage == "lead.memo":
            writer.extend(payload["passages"].values())
        return req(stage, model, instructions, payload, *args, **kwargs)

    if rows:
        with patch.object(w, "request", observe):
            trial = rehearsal.exercise(w.Task(q, cutoff), [q], rows)
            require(
                trial["writer_passages"] == len(writer),
                "Transport did not preserve number of passages",
            )
    return writer


def assess(folder, name):
    rows, health, sha = saved(folder, name)
    q, cutoff, _ = PROBES[name]
    selected = packet(rows, q, cutoff)
    received = handoff(rows, q, cutoff)
    public = [p.public() for p in rows]
    chosen = [p.public() for p in selected]
    date, suffix, terms = TARGETS[name]
    prev = (day(date) - timedelta(days=1)).isoformat()
    prior = packet(rows, q, prev)
    require(
        all(
            p.available <= prev and suffix.casefold() not in p.edition.casefold()
            for p in prior
        ),
        "Post-cutoff edition in earlier selection",
    )

    def stage(data):
        target = [
            p
            for p in data
            if p["kind"] in {"publisher_pdf", "sec_current_report"}
            and p["edition"].casefold().endswith(suffix.casefold())
            and date <= p["available"] <= cutoff
        ]
        txt = " ".join(p["text"].casefold() for p in target)
        return {
            "edition": bool(target),
            "terms": [v in txt for v in terms],
            "full": bool(target) and all(v in txt for v in terms),
        }

    return {
        "question": q,
        "cutoff": cutoff,
        "receipt_sha256": sha,
        "errors": sum(len(h.get("failures", {})) for h in health),
        "documents": len({p.edition for p in rows}),
        "edition_and_passages": stage(public),
        "selected": stage(chosen),
        "writer": stage(received),
        "originals": [
            p
            for p in sorted(
                {
                    p["edition"]
                    for p in received
                    if p["kind"] in {"publisher_pdf", "sec_current_report"}
                    or "/government/news/" in p["edition"]
                }
            )
        ],
        "negative_date": prev,
        "before_publication": False,
        "generated": None,
        "released": None,
    }


def run(root):
    suites = {}
    for folder in ("public2", "public3", "public4", "public5", "controlled"):
        scores = {
            name: assess(root / folder, name)
            for name in PROBES
            if (root / folder / (name + ".json")).exists()
        }
        suites[folder] = scores
    require(len(suites["public5"]) == 6, "Lost a required probe")
    return {
        "method": "Cold public search, then offline selection and delivery to the real writer boundary with empty planner follow-ups. No generated text. Earlier cutoff checks reselect from the same pool. public2 is the earlier cold pool. public3 and public4 are intermediate investigations. public5 is the final cold pool. controlled reuses recorded regulator pages. All pools use current selection. These are not paired live reports.",
        "suites": suites,
    }


if __name__ == "__main__":
    require(getattr(sys, "thesistape_offline", False), "Missing guard")
    print(json_bytes(run(Path(sys.argv[1]))).decode(), end="")
