"""Portable verification of the sealed evidence. Never attempts a new run or opens operator data."""

import json
import re
from collections import Counter
from decimal import Decimal

from ... import history, pilot
from ...evidence import digest
from ...quality_account import require
from . import stress, window
from .audit import P, read

ROOT = window.DOCS
SUMS = "86c31269c4df14269ce69ef21d544ec3658232b05618b7bc2219283e9705331d"


def load(name):
    return read(ROOT / (name + ".json"))


def verify():
    raw = (ROOT / "evidence.sha256").read_bytes()
    require(digest(raw) == SUMS, "Altered inventory")
    expected = {
        file: h for h, file in [line.split() for line in raw.decode().splitlines()]
    }
    require(
        expected == {f.name: digest(f.read_bytes()) for f in ROOT.glob("*.json")},
        "Altered evidence",
    )
    rules, slots = window.recorded_schedule()
    c = load("closed")
    require(
        c["id"] == window.ID
        and c["state"] == "closed"
        and c["engine"] == rules["engine"]
        and c["registration"] == rules["registration"]
        and c["manifest_sha256"] == window.MANIFEST
        and c["generation_count"] == 0
        and not c["charges"]
        and c["opening"] == c["closing"] == str(window.OLD)
        and c["ceiling"] == str(window.BOUND)
        and c["settled"] == c["remaining_authority"] == c["open_commitments"] == "0"
        and Decimal(c["settled_prior"]) + sum(map(Decimal, c["reserved_prior"]))
        == window.OLD
        and c["results"]
        == {
            s: {"identity": v, "pair_result": None, "status": "unattempted"}
            for s, v in slots.items()
        },
        "Broken closure",
    )
    separate = load("independent")["events"]
    formal = read(ROOT.parents[1] / "evaluator/cross_domain/questions.json")
    older = read(ROOT.parents[1] / "pilot-cases.json")
    require(
        len(separate) == 6
        and all(sorted(v["order"]) == ["adaptive", "single"] for v in separate)
        and len({v["question"] for v in separate + rules["events"] + formal + older})
        == 23,
        "Study contamination",
    )
    a = load("audit")
    cases = a["attempts"]
    notes = (P / "questions.jsonl").read_bytes().splitlines()
    public = b"".join(
        (
            json.dumps(
                {k: row[k] for k in ("task_id", "question", "cutoff")},
                ensure_ascii=False,
            )
            + "\n"
        ).encode()
        for row in map(json.loads, notes)
    )
    require(
        digest(public) == load("distribution")["dataset_sha256"], "Changed public tasks"
    )
    official = [json.loads(row)["question"] for row in public.splitlines()]
    seen = {r["question"] for r in cases.values()}
    require(len(official) == 400 and len(seen) == 9, "Changed original population")

    def fragments(q):
        tokens = re.findall(r"\w+", q.casefold())
        return set(zip(tokens, tokens[1:], tokens[2:], strict=False))

    reserved = [
        fragments(q) for q in official + [v["question"] for v in formal + older]
    ]
    for v in rules["events"] + separate:
        if v["wave"] == "A":
            require(v["question"] in seen, "Unknown reproduction")
        else:
            require(v["question"] not in seen, "Recycled event")
        candidate = fragments(v["question"])
        require(
            bool(candidate)
            and all(
                len(candidate & ref) / len(candidate | ref) < 0.20 for ref in reserved
            ),
            "Possible repeat requires review",
        )
        reserved.append(candidate)
    previous = read(P / "development.json")["attempts"]
    ledger = read(P / "quality-receipts.json")["rows"]
    require(
        len(cases) == 30 and cases.keys() == previous.keys() == ledger.keys(),
        "Missing attempt",
    )
    for k, row in cases.items():
        require(
            all(row[name] == val for name, val in previous[k].items())
            and all(
                row[name] == ledger[k]["ticket"][name]
                for name in ("question", "cutoff")
            ),
            "Historical grades or task changed",
        )
    counts = Counter(v["state"] for v in cases.values())
    steps = [s for v in cases.values() for s in v["steps"]]
    proposals = [h for v in cases.values() for h in v["proposals"]]
    grades = [j for s in steps for j in s.get("judgments", [])]
    losses = [ok for s in steps for ok in s.get("lost_identity_preserved", {}).values()]
    require(
        counts
        == {"complete": 14, "qualified": 3, "withheld": 11, "failed": 1, "blocked": 1}
        and sum(v["useful"] for v in cases.values()) == 16
        and sum(len(v["calls"]) for v in cases.values()) == 191
        and len(steps) == 51
        and len(grades) == 498
        and len(losses) == 7
        and all(losses)
        and sum(j["grade"] == "direct" and j["witness"] for j in grades) == 425,
        "Changed historical tests",
    )
    require(
        Counter(v["decision"] for v in proposals)
        == a["metrics"]["decisions"]
        == {"pair": 25, "one-sided lead": 11, "rejected": 8}
        and sum(v["original_pair"] for v in proposals) == 24
        and not any(v["duplicate_in_slot"] for v in proposals),
        "Forecast loss",
    )
    comparison = load("compare")
    require(
        (comparison["before"]["claims"], comparison["after"]["claims"]) == (561, 563)
        and not any(
            i["lost"] for row in comparison["changed"].values() for i in row.values()
        ),
        "Lost claim",
    )
    challenge = load("diagnostics")
    marks = challenge["rows"]
    require(
        marks.keys() == cases.keys()
        and all(
            len(v["marks"]) == 2 and (cases[k]["released"] or not any(v["marks"]))
            for k, v in marks.items()
        )
        and sum(v["marks"].count(0) for v in marks.values()) == 35
        and sum(v["marks"].count(0) for v in marks.values() if v["available"]) == 9
        and all(v["item_mark"] == 0 for v in challenge["v1_controls"]),
        "Challenge scoring changed",
    )
    panels = load("paired-filings")
    all_rows = load("filing-comparison")
    current = load("offline-current")
    known = load("known-filings")
    rehearsal = load("rehearsal")
    require(
        {item["candidate"] for item in [comparison, panels, known, all_rows]}
        == {rules["registration"]}
        == {current["registration"], rehearsal["workflow_sha256"]},
        "Wrong code under test",
    )
    old = read(P / "filing-comparison.json")
    require(
        all_rows["inputs_sha256"] == old["inputs_sha256"]
        and len(all_rows["rows"]) == 150
        and all(
            a["case"] == b["case"]
            and all(
                a["revised"][k] <= b["revised"][k]
                for k in ("all", "all_text_witnesses")
            )
            for a, b in zip(old["rows"], all_rows["rows"], strict=True)
        ),
        "Filing regression",
    )
    require(
        len(panels["incomplete_at_entry_or_exit"]) == 49
        and panels["after"] == all_rows["overall"]["revised"]
        and [
            sum(row["revised"][k] for row in all_rows["rows"])
            for k in ("all", "all_text_witnesses")
        ]
        == [150, 141]
        and known["total"]["all_pages"] == 24
        and all(
            sum(v["full_witness_sets_retrieved"] for v in current[k]) == n
            for k, n in (("transfer", 36), ("locked_transfer", 72))
        ),
        "Missing witnesses",
    )
    ops = load("operands")["cases"]
    require(
        len(ops) == 9
        and all(v["reproduced_with_selected_rows"] for v in ops.values())
        and sum(v["before"]["all"] for v in ops.values()) == 8,
        "Residual operand checks changed",
    )
    hits = load("reach")["suites"]["public5"]
    require(
        len(hits) == 6
        and sum(v["writer"]["full"] for v in hits.values()) == 4
        and not any(v["before_publication"] for v in hits.values())
        and all(
            v["day_before_rejected"]
            for v in load("release-probe")["publication_checks"].values()
        ),
        "Public discovery changed",
    )
    require(
        rehearsal["provider_calls"] == rehearsal["model_generated_reports"] == 0
        and rehearsal["scheduler"]["forced_prefix_reloads"] == 10
        and rehearsal["scheduler"]["slots"] == 400
        and rehearsal["reached_writer"] == 398
        and rehearsal["original_rows"] == 400
        and rehearsal["original_sha256"]
        == digest((history.RESULTS / "answers.jsonl").read_bytes())
        and set(rehearsal["negative_exports_rejected"])
        == {"missing", "duplicate", "reordered", "partial"},
        "Rehearsal or V1 drift",
    )
    require(stress.run() == load("stress"), "Cost assumptions changed")
    current = pilot.registration()
    return {
        "registration": rules["registration"],
        "current_registration": current,
        "same_workflow": current == rules["registration"],
        "originals": dict(counts),
        "forecast_proposals": len(proposals),
        "filing_passages": 141,
        "new_paid_reports": 0,
        "independent_grades": 0,
        "decision": "HOLD",
        "remaining_authority": "0",
    }


if __name__ == "__main__":
    print(json.dumps(verify(), sort_keys=True))
