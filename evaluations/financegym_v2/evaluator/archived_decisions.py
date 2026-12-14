"""Offline post-selection measurements for the archived-decision follow-up.

Inputs are previously saved public results. No discovery, credentials or transport.
The announcement check is a separate retrospective diagnostic on familiar cases.
"""

import argparse
import json
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError

from scripts.sol_baseline import json_bytes

from .. import batch, pilot, workflow
from .. import cma_documents as cma
from ..evidence import digest
from ..quality_account import require
from . import rehearsal
from .repair21 import reach
from .repair21.verify import load, verify

# Score only after the actual author request has been captured. One original per row.
ANNOUNCEMENTS = {
    "markets": (
        "https://www.gov.uk/government/news/cma-blocks-merger-between-sainsburys-and-asda",
        {
            "block": ["has blocked"],
            "alternative remedy excluded": ["no effective way"],
            "scope": ["national and local"],
            "motorists": ["motorists", "125 locations"],
            "price counterargument": ["cut some prices", "price rises"],
        },
    ),
    "sports": (
        "https://www.gov.uk/government/news/cma-requires-jd-sports-to-sell-footasylum",
        {
            "sale": ["instructed", "to sell"],
            "approval": ["approve the purchaser"],
            "substitution": ["closest alternative"],
            "survey": ["surveyed", "43%"],
            "discounts": ["fewer discounts"],
        },
    ),
}


def announcement(writer, name, cutoff):
    original, criteria = ANNOUNCEMENTS[name]
    groups = {}
    for p in writer:
        stamp = cma.NEWS.fullmatch(p["edition"])
        if p["kind"] == "wayback" and stamp and stamp[2] == original:
            require(
                cma._date(stamp[1])
                and stamp[1][:8] == p["available"].replace("-", "")
                and p["available"] <= cutoff,
                "Misdated release",
            )
            groups.setdefault(p["edition"], []).append(p)
    # Do not assemble disconnected phrases across paragraphs or different snapshots.
    version = max(groups, default=None)
    passages = groups.get(version, [])
    witnesses = {}
    for label, phrases in criteria.items():
        hit = next(
            (
                p
                for p in passages
                if all(term in p["text"].casefold() for term in phrases)
            ),
            None,
        )
        witnesses[label] = (
            {"locator": hit["locator"], "sha256": digest(hit["text"].encode())}
            if hit
            else None
        )
    return {
        "edition": version,
        "witnesses": witnesses,
        "facts": sum(bool(v) for v in witnesses.values()),
    }


def contextual_replay(root, name, old):
    """Hold the upstream input stable. No missing document is supplied to the writer."""
    rows, _, receipt = reach.saved(root / "controlled", name)
    require(receipt == old["receipt_sha256"], "Changed controlled packet")
    q, cutoff, _ = reach.PROBES[name]
    before = announcement(reach.handoff(rows, q, cutoff), name, cutoff)
    page = (root / (name + ".html")).read_bytes()
    raw_edition = before["edition"]
    capture = cma.NEWS.fullmatch(raw_edition)
    expected = f"https://web.archive.org/web/{capture[1]}id_/{capture[2]}"
    served = []

    def replay(link, *, max_bytes):
        if link != expected:
            raise OSError("Offline. No case lookup or attachments supplied.")
        require(len(page) <= max_bytes, "Release too large")
        served.append(link)
        return page

    base = [
        p
        for p in rows
        if p.edition != raw_edition or not p.locator.startswith("archived paragraph ")
    ]
    leads = [p for p in base if p.edition == raw_edition]
    additions, _ = cma.documents(leads, q, cutoff, replay, {})
    require(served == [expected] and additions, "Failed controlled reading")
    _, blocks = cma.parse_article(page)
    for p in additions:
        require(
            p.edition == p.url == raw_edition
            and cma.release_paragraph(p, cutoff)
            and p.text == blocks[int(p.locator.split()[-1]) - 1],
            "Paragraph or citation mismatch",
        )
    after = announcement(reach.handoff(base + additions, q, cutoff), name, cutoff)
    return {
        "receipt_sha256": receipt,
        "release_sha256": digest(page),
        "before": before,
        "after": after,
    }


def recovered_handoff(root, name, sha):
    """Independent offline replay of the two separately archived announcements.
    Only the recorded index and admissible alternate can be returned. No PDFs.
    """
    directory = root / "mechanism" / name
    record = json.loads((directory / "result.json").read_bytes())
    require(record["cold_sha256"] == sha, "Wrong discovery receipt")
    denied = record["simulated_unavailable"]
    stamp, original = cma.NEWS.fullmatch(denied).groups()
    require(original == ANNOUNCEMENTS[name][0], "Unexpected announcement")
    q, cutoff, _ = reach.PROBES[name]
    require(
        cma._date(stamp) and stamp[:8] <= cutoff.replace("-", ""),
        "Invalid time of injected failure",
    )
    blocked = f"https://web.archive.org/web/{stamp}id_/{original}"
    reads = record["live_archive_reads"]
    seen = []

    def replay(link, *, max_bytes):
        if link == blocked:
            raise HTTPError(link, 302, "simulated failure", {}, None)
        if link.startswith("https://archive.org/wayback/available?"):
            raise OSError("No case or PDF supplied")
        i = len(seen)
        require(
            i < len(reads) and reads[i]["request"] == link, "Changed archive sequence"
        )
        seen.append(link)
        entry = reads[i]
        if "failure" in entry:
            raise OSError("Recorded failure")
        raw = (directory / f"{i + 1}.bin").read_bytes()
        require(
            len(raw) <= max_bytes and digest(raw) == entry["sha256"],
            "Altered archive payload",
        )
        return raw

    reader = cma.capture_reader(replay)
    try:
        reader(blocked)
    except HTTPError as error:
        require(error.code == 302, "Wrong injected failure")
    rows, _ = cma.documents([], q, cutoff, reader, {})
    require(
        len(seen) == len(reads)
        and len(seen) <= 3
        and all(
            p.edition == record["alternate"] != denied
            and cma.release_paragraph(p, cutoff)
            and cma.NEWS.fullmatch(p.edition)[2] == original
            for p in rows
        ),
        "Wrong recovery identity",
    )
    profile = announcement(reach.handoff(rows, q, cutoff), name, cutoff)
    require(profile["edition"] == record["alternate"], "Writer lost the alternate")
    return {"measurement": record, "writer_from_replay": profile}


def compare(root, questions):
    """The code changed. Recheck current mechanics and compare with frozen evidence."""
    old = verify()
    current = pilot.registration()
    offline = json.loads((root / "offline.json").read_bytes())
    recent = json.loads((root / "verify" / "rehearsal.json").read_bytes())
    previous = load("rehearsal")
    # Reconstruct the new identities separately, not from values supplied by a result.
    plans = {
        arm: batch.prepare(
            questions,
            arm,
            Decimal(".32"),
            pool_usd=Decimal(78),
            unstarted_floor_usd=Decimal(".18"),
            recover_withheld=True,
        )
        for arm in workflow.ARMS
    }
    with TemporaryDirectory() as temp:
        schedule = rehearsal.scheduler(plans["adaptive"], Path(temp))
    require(
        schedule
        == {**previous["scheduler"], "journal_sha256": schedule["journal_sha256"]},
        "Changed scheduling behaviour",
    )
    require(
        offline == {**load("offline-current"), "registration": current}
        and offline["model_api_calls"] == 0,
        "Offline checks changed",
    )
    require(
        recent["workflow_sha256"] == current
        and recent
        == {
            **previous,
            "registrations": {arm: plan["registration"] for arm, plan in plans.items()},
            "workflow_sha256": current,
            "scheduler": schedule,
        }
        and recent["replay_sha256"]
        == digest((root / "verify" / "replay.jsonl").read_bytes()),
        "Replay changed",
    )
    return {
        "registration": current,
        "historical_registration": old["registration"],
        "old_results_carry_over": False,
        "offline_sha256": digest(json_bytes(offline)),
        "replay_sha256": recent["replay_sha256"],
        "writer_handoffs": recent["reached_writer"],
        "rows": recent["original_rows"],
        "negative_exports_rejected": recent["negative_exports_rejected"],
        "provider_calls": recent["provider_calls"],
    }


def run(root, prior, questions):
    comparison = compare(root, questions)
    earlier = load("reach")["suites"]
    cold = root / "cold"
    require(
        {p.stem for p in cold.glob("*.json")} == set(reach.PROBES),
        "Incomplete fresh captures",
    )
    strict = {name: reach.assess(cold, name) for name in reach.PROBES}
    diagnostics = {}
    for name in ANNOUNCEMENTS:
        q, cutoff, _ = reach.PROBES[name]
        rows, _, _ = reach.saved(cold, name)
        after = announcement(reach.handoff(rows, q, cutoff), name, cutoff)
        previous, _, sha = reach.saved(prior / "public5", name)
        require(
            sha == earlier["public5"][name]["receipt_sha256"], "Changed earlier receipt"
        )
        before = announcement(reach.handoff(previous, q, cutoff), name, cutoff)
        diagnostics[name] = {
            "cold": after,
            "prior_cold": before,
            "injected_redirect": recovered_handoff(
                root, name, strict[name]["receipt_sha256"]
            ),
            "fixed_input": contextual_replay(prior, name, earlier["controlled"][name]),
        }
    return {
        "checks": comparison,
        "strict": strict,
        "strict_writer_count": sum(v["writer"]["full"] for v in strict.values()),
        "release_diagnostic": diagnostics,
        "reliability": "One observation per previously seen question. No causal inference.",
        "decision": "HOLD",
        "report_generation": None,
        "independent_grade": None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("prior", type=Path)
    parser.add_argument("questions", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            run(args.root, args.prior, args.questions),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
