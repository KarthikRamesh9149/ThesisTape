"""Recompile the same generation twice under the opening and candidate workflow."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from scripts.sol_baseline import json_bytes

from ... import pilot
from ... import workflow as current
from ...quality_account import require
from .audit import draft, frozen

# Keep the study ID in the output and extract its public counterpart.
START = "35914737fb4b58f5a2f0927c80a3451e29110b79"
PUBLIC_START = "641222389c3c2050afad192c92da1fe311ff2dba"


def one(w, traces):
    rows = {}
    for name, b in traces.items():
        output = rows[name] = {"renders": [], "pairs": 0}
        for stage in ("review.initial", "review.recheck"):
            if stage not in b["inputs"]:
                continue
            x = b["inputs"][stage]
            task = w.Task(x["question"], x["cutoff"], x["comparison_rule"])
            evidence = {key: w.Passage(**val) for key, val in x["passages"].items()}
            rendered, blocks, issues = w.assemble(
                task,
                {k: w.Need.model_validate(v) for k, v in x["needs"].items()},
                w.Draft.model_validate(b["drafts"][stage]),
                evidence,
                x["calculations"],
            )
            output["renders"].append(
                {
                    "same": x["exact_memo"] == rendered,
                    "claims": {
                        k: [
                            w.digest(
                                json_bytes(
                                    [c["text"], c["citations"], c["calculation_ids"]]
                                )
                            )
                            for c in cs
                        ]
                        for k, cs in blocks.items()
                    },
                    "issues": issues,
                }
            )
        if b["inputs"].get("forecast.analyze"):
            x = b["inputs"]["forecast.analyze"]
            s = {
                pid: {**p, "proof": {"locator": p["locator"]}}
                for pid, p in x["passages"].items()
            }
            output["pairs"] = len(
                w.verified_forecasts(
                    w.OutlookNotes.model_validate(b["outputs"]["forecast.analyze"]),
                    x["needs"],
                    w.Task(x["question"], x["cutoff"], x.get("comparison_rule")),
                    s,
                    x["calculations"],
                )
            )
    return rows


def compare(root):
    from types import SimpleNamespace

    from ...evidence import Passage

    _, cases = frozen(root)
    for b in cases.values():
        b["drafts"] = {
            stage: draft(b, i).model_dump()
            for i, stage in enumerate(("review.initial", "review.recheck"))
            if stage in b["inputs"]
        }
    # Both environments use the same decoded historical drafts. Keep the original branch untouched.
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "prior.tar"
        subprocess.run(
            [
                "git",
                "archive",
                "-o",
                str(archive),
                PUBLIC_START,
                "scripts",
                "evaluations/financegym_v2",
            ],
            check=True,
        )
        subprocess.run(["tar", "-xf", str(archive), "-C", tmp], check=True)
        import inspect

        code = (
            """
import sys,json
assert getattr(sys,"thesistape_offline",False)
sys.path.insert(0,sys.argv[1])
from scripts.sol_baseline import json_bytes
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evidence import Passage
assert w.__file__.startswith(sys.argv[1])
w.Passage=Passage
"""
            + inspect.getsource(one)
            + "\nprint(json.dumps(one(w,json.load(sys.stdin))))"
        )
        raw = subprocess.run(
            [sys.executable, "-B", "-c", code, tmp],
            input=json_bytes(cases),
            capture_output=True,
            check=False,
        )
        require(raw.returncode == 0, raw.stderr.decode()[-320:])
        before = json.loads(raw.stdout)
    after = one(SimpleNamespace(**vars(current), Passage=Passage), cases)
    changes = {}
    for k, a in after.items():
        old = before[k]
        for i, (u, v) in enumerate(zip(old["renders"], a["renders"], strict=True)):
            if u != v:
                diff = {}
                for item in (
                    u["claims"].keys()
                    | v["claims"].keys()
                    | u["issues"].keys()
                    | v["issues"].keys()
                ):
                    p = set(u["claims"].get(item, []))
                    q = set(v["claims"].get(item, []))
                    if p != q or u["issues"].get(item) != v["issues"].get(item):
                        diff[item] = {
                            "added": sorted(q - p),
                            "lost": sorted(p - q),
                            "before": u["issues"].get(item, []),
                            "after": v["issues"].get(item, []),
                        }
                changes[f"{k}/{i}"] = diff

    def summary(s):
        renders = [y for v in s.values() for y in v["renders"]]
        return {
            "drafts": len(renders),
            "accepted_pairs": sum(x["pairs"] for x in s.values()),
            "claims": sum(len(c) for a in renders for c in a["claims"].values()),
            "equal_historical_text": sum(a["same"] for a in renders),
        }

    return {
        "old": START,
        "candidate": pilot.registration(),
        "before": summary(before),
        "after": summary(after),
        "changed": changes,
    }


if __name__ == "__main__":
    require(getattr(sys, "thesistape_offline", False), "Offline guard required")
    print(json_bytes(compare(Path(sys.argv[1]))).decode(), end="")
