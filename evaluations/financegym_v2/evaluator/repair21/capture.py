"""Run inside EACH archived version with an offline guard. Keep the output private."""

import json
import os
import sys
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from evaluations.financegym_v2 import batch, pilot
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evidence import digest
from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes
from scripts.team_meter import generation_request, recorded_output


def require(value, what):
    if not value:
        raise ValueError(what)


class Stopped(Exception):
    pass


def restore(key, row, root):
    folder = root / key
    ticket = row["ticket"]
    run = load(folder / "run.json")
    require(digest(json_bytes(run)) == row["run_hash"], "Checkpoint drift")
    session = batch._session(folder.parents[1], ticket)
    search = session.bind(run)
    recordings = {"inputs": {}, "outputs": {}, "queries": [], "reviews": []}
    stages = iter([s for event, s in run["events"] if event in ("reserve", "skip")])

    def discover(jobs, cutoff):
        hits = search(jobs, cutoff)
        recordings["queries"].append(
            {
                "terms": [j.model_dump() for j in jobs],
                "sources": [
                    [p.edition, p.locator, p.available, digest(p.text.encode())]
                    for p in hits
                ],
            }
        )
        return hits

    def replay(stage, prompt, limit, *, keep_usd=None):
        require(stage == next(stages, None), "Call order")
        call = run["calls"].get(stage) or run.get("skipped_calls", {})[stage]
        if row.get("unresolved", {}).get("stage") == stage:
            req = generation_request(prompt, max_output_tokens=limit)
            require(
                digest(json_bytes(req)) == row["unresolved"]["request_sha256"],
                "Uncertain request changed",
            )
            raise Stopped
        output = recorded_output(call, stage, prompt, limit, keep_usd)
        recordings["outputs"][stage] = json.loads(output) if output else None
        return output

    request, assess = w.request, w.assess

    def observe(stage, model, inst, payload, *args, **kwargs):
        recordings["inputs"][stage] = deepcopy(payload)
        return request(stage, model, inst, payload, *args, **kwargs)

    def review(memo, blocks, issues, needs, review, calculations=None):
        faults = assess(memo, blocks, issues, needs, review, calculations)
        recordings["reviews"].append(
            deepcopy(
                {
                    "memo": memo,
                    "blocks": blocks,
                    "issues": issues,
                    "needs": list(needs),
                    "review": review.model_dump(),
                    "calculations": calculations,
                    "defects": faults,
                }
            )
        )
        return faults

    with patch.object(w, "request", observe), patch.object(w, "assess", review):
        try:
            result = w.research(session.task, discover, replay, arm=ticket["arm"])
        except Stopped:
            require(
                row["state"] == "blocked" and not (folder / "result.json").exists(),
                "Unexplained stop",
            )
        except w.ModelContractError:
            require(row["state"] == "failed", "Unexpected schema failure")
        else:
            require(
                digest(json_bytes(result)) == row["result_hash"],
                "Original report mismatch",
            )
    require(next(stages, None) is None, "Unconsumed stages")
    return recordings


def main():
    os.umask(0o077)
    require(getattr(sys, "thesistape_offline", False), "Missing offline guard")
    name, root, output = sys.argv[1:]
    root = Path(root)
    rows = load(root / "ledger.json")["rows"]
    records = {
        k: restore(k, v, root) for k, v in rows.items() if k.startswith(name + "/")
    }
    require(bool(records), "Unknown wave")
    Path(output).write_bytes(json_bytes(records))
    print(
        name,
        pilot.registration(),
        len(records),
        sum(len(a["outputs"]) for a in records.values()),
    )


if __name__ == "__main__":
    main()
