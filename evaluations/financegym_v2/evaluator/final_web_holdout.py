"""Prepare, verify and independently grade the final two-event public-web diagnostic."""

import argparse
import importlib.util
import json
import subprocess
from decimal import Decimal
from pathlib import Path

from scripts.sol_baseline import json_bytes

from .. import test_spend
from ..__main__ import offline
from ..evidence import ROOT, digest
from . import web_holdout_grade, web_holdout_study

DATA = Path(__file__).with_name("final_web_holdout")
CACHE = test_spend.RUNS / "nov26/final-web-oracles"
RUN_NAME = "final-web-holdout-pilot"


def isolated(module):
    """Load the registered harness with its own globals so the original study still replays."""
    spec = importlib.util.spec_from_file_location(module.__name__, module.__file__)
    copy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copy)
    return copy


def harness(data=DATA):
    manifest = (data / "lock.json").read_bytes()
    verified = subprocess.run(
        [
            "openssl",
            "dgst",
            "-sha256",
            "-verify",
            str(data / "signer.pem"),
            "-signature",
            str(data / "lock.sig"),
        ],
        input=manifest,
        check=False,
        capture_output=True,
    )
    if verified.returncode:
        raise ValueError("Invalid preregistration signature")
    lock = json.loads(manifest)
    if lock["adapter_sha256"] != digest(Path(__file__).read_bytes()):
        raise ValueError("The final diagnostic adapter has changed")
    if lock["protocol_sha256"] != digest((data / "README.md").read_bytes()):
        raise ValueError("The diagnostic protocol has changed")
    study, grader = isolated(web_holdout_study), isolated(web_holdout_grade)
    study.DATA = data
    study.RUN_NAME = RUN_NAME

    def locked(name):
        raw = (data / name).read_bytes()
        if digest(raw) != lock[name]:
            raise ValueError("File differs from the signed preregistration")
        return json.loads(raw)

    original_prepare = study.prepare

    def prepare():
        plan = original_prepare()
        if (data / "lock.json").read_bytes() != manifest:
            raise ValueError("The signed manifest changed during registration")
        return plan

    study.locked, study.prepare = locked, prepare
    grader.study = study
    return study, grader


def verify(study, cache=CACHE, download=False):
    rubric, outcomes = (
        study.locked("grader/rubric.json"),
        study.locked("grader/outcomes.json"),
    )
    cases = study.locked("questions.json")
    ids = {c["id"] for c in cases}
    if ids != set(rubric) or ids != set(outcomes) or len(ids) != 2:
        raise ValueError("The questions and grading keys do not match")
    sources = set()
    for case in ids:
        pre, post = rubric[case], outcomes[case]
        options = pre["direction_options"]
        if (
            len(pre["items"]) != 4
            or not post["items"]
            or "unclear" not in options
            or len(options) != len(set(options))
            or post["verdict"] not in set(options) - {"unclear"}
        ):
            raise ValueError("Invalid factual or directional rubric")
        sources.update((pre["source"]["sha256"], post["source"]["sha256"]))
    if len(sources) != 4:
        raise ValueError("Expected four distinct original publisher editions")
    return study.verify(cache, download=download)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    subs = p.add_subparsers(dest="action", required=True)
    for name in ("prepare", "verify", "fetch"):
        subs.add_parser(name)
    run = subs.add_parser("funded-run")
    run.add_argument("--registration", required=True)
    run.add_argument("--authorized-usd", type=Decimal, required=True)
    for name in ("blind", "score"):
        action = subs.add_parser(name)
        action.add_argument("directory", type=Path)
        if name == "score":
            action.add_argument("--graded-sheet", type=Path, required=True)
    a = p.parse_args()
    if a.action not in {"funded-run", "fetch"}:
        offline()
    study, grader = harness()
    if a.action == "prepare":
        plan = study.prepare()
        result = {
            k: plan[k] for k in ("registration", "maximum_usd", "seeded_editions")
        }
        result.update(
            enrolled=len(plan["assignments"]),
            per_case_usd=str(study.CAP),
            lock_sha256=digest((DATA / "lock.json").read_bytes()),
        )
    elif a.action in {"fetch", "verify"}:
        result = verify(study, download=a.action == "fetch")
    elif a.action == "funded-run":
        from scripts.sol_provider import OpenAIResponses, project_key

        result = study.launch(
            a.registration,
            a.authorized_usd,
            lambda: OpenAIResponses(project_key(ROOT.parents[1] / ".env.local")),
        )
    else:
        reports = grader.reader(test_spend.RUNS)
        if a.action == "blind":
            grader.packet(a.directory, reports)
            result = {"reader": str(a.directory / "reader"), "enrolled": len(reports)}
        else:
            result = grader.score(a.directory, reports, a.graded_sheet.read_bytes())
    print(json_bytes(result).decode(), end="")


if __name__ == "__main__":
    main()
