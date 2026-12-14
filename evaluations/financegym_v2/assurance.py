"""Local protections between author, independent reviewer and a single bounded edit."""

import re

from scripts.sol_baseline import json_bytes

from .calculations import dependencies
from .evidence import digest

NUMBER = re.compile(
    r"(?:[$€£¥]|[+-])?\d+(?:[.,]\d+)*(?:%| bp[s]?| million| billion| trillion)?",
    re.IGNORECASE,
)
PERIOD = re.compile(
    r"\b(?:Q[1-4]|FY|20\d\d|quarter\w*|months?|years?|annual\w*)\b", re.IGNORECASE
)
DELTA = re.compile(
    r"\b(?:calculate|compute|reconcile|ratio of|growth contribution|percentage of|percentage.point|basis.point|how (?:far|much).{0,80}(?:offset|changed?|contribute|account)|dollar (?:gain|decline|change)|share of (?:total|the increase))\b",
    re.IGNORECASE,
)


def key(data):
    return digest(json_bytes(data))


def record(item, c, calcs, evidence):
    chain = {k: calcs[k] for k in dependencies(c["calculation_ids"], calcs)}
    sources = {pid: key(evidence[pid]) for pid in c["pids"]}
    body = {field: c[field] for field in ("text", "citations", "calculation_ids")}
    return dict(
        id=key([item, body, chain, sources]),
        item=item,
        **body,
        sources=sources,
        operations=chain,
        amount_tokens=NUMBER.findall(c["text"]),
        period_tokens=PERIOD.findall(c["text"]),
    )


def chart(blocks, review, failures, calculations, evidence, forward):
    records = {}
    for item, claims in blocks.items():
        for c in claims:
            row = record(item, c, calculations, evidence)
            row["status"] = "challenge" if item in failures else "reviewed"
            row["role"] = "answer" if item.startswith("R") else "outlook"
            row["objections"] = [
                f.reason
                for f in review.unsupported_claims
                if f.item == item and f.witness in c["text"]
            ]
            records[row["id"]] = row
    bases = [
        i
        for i, r in records.items()
        if r["item"] in forward or r["item"] == "base_case"
    ]
    for i, r in records.items():
        r["recheck_with"] = (
            [j for j in bases if j != i] if r["role"] == "outlook" else []
        )
    return records


def changes(prior, current, reasons, linked):
    removed = {}
    for identifier in prior.keys() - current.keys():
        item = prior[identifier]["item"]
        why = reasons.get(item) or (
            ["Reassess dependent forecast after changing its premise"]
            if item in linked
            else []
        )
        removed[identifier] = why
    return {
        "removed": removed,
        "added": sorted(current.keys() - prior.keys()),
        "stable": sorted(current.keys() & prior.keys()),
    }


def protect(blocks, review, failures, issues, witnessed, memo, forward, fields):
    """Do not let a free-form objection or invalid quote authorize a wholesale rewrite."""
    votes = {v.item: v for v in review.checks}
    anchored = {}
    for c in review.unsupported_claims:
        if any(c.witness in row["text"] for row in blocks.get(c.item, ())):
            anchored.setdefault(c.item, []).append(c.witness)
    editable = set(failures)
    frozen = {}
    for item, rows in blocks.items():
        if item not in editable:
            continue
        v = votes.get(item)
        if anchored.get(item):
            frozen[item] = [
                r for r in rows if not any(t in r["text"] for t in anchored[item])
            ]
        elif (
            v and v.grade == "partial" and witnessed(v.witness, rows, memo.splitlines())
        ):
            # Only a supported passage of a partial answer is locked. A wrong
            # denominator can still be challenged through an anchored objection.
            frozen[item] = [r for r in rows if v.witness in r["text"]] or rows
            # A request for a missing comparator must not erase the actuals
            # that the same item already established.
            if GAP.fullmatch(v.witness) and any(
                row["text"].startswith(v.witness) for row in frozen[item]
            ):
                frozen[item] = rows
        elif item in issues:
            # A rejected claim is absent from blocks. Keep the surviving direct
            # propositions when adding a missing comparison or fixing a citation.
            if v and v.grade == "direct":
                frozen[item] = rows
        elif (
            not v
            or v.grade == "direct"
            or not witnessed(v.witness, rows, memo.splitlines())
        ):
            editable.discard(item)
    linked = set()
    if "base_case" in editable or editable & set(forward):
        linked = set(fields)
        linked -= editable
    return (
        {k: v for k, v in frozen.items() if v and k.startswith("R")},
        editable,
        linked,
    )


def unranked(text):
    """Identify explicit abstentions in a proposed base case. Allow a no-change call."""
    return bool(
        re.search(
            r"\b(?:evidence|excerpts?|sources?|data) (?:do|does) not favou?r "
            r"(?:either (?:side|outcome|direction)|[^.!?;]{1,65}\bover\b)"
            r"|\bdoes not establish that (?:it|this|the scenario) is more likely than\b",
            text,
            re.IGNORECASE,
        )
    )


GAP = re.compile(
    r"^(?:The )?(?:supplied|available|provided) (?:excerpts|passages|sources|documents) "
    r"do not (?:establish|show|give|report|identify|provide|specify) [^.!?;]+[.]",
    re.IGNORECASE,
)


def refresh_gap(claim, compiled, witness, compile_one):
    """Only retire a complete, verbatim packet disclaimer. Keep the factual suffix."""
    match = GAP.match(compiled["text"])
    raw = GAP.match(claim.text)
    if not match or not raw or match[0] != witness:
        return claim
    if (
        ("," in raw[0] or re.search(r"\bor\b", raw[0]))
        and raw[0] == witness
        and not re.search(
            r"\d|[{}%$:]|\b(?:but|although|because|despite|while|whereas)\b",
            raw[0],
            re.IGNORECASE,
        )
    ):
        # A new filing may settle only one part of a multipart caveat. Preserve
        # all of its words and the original citations, limiting only the scope.
        lead = re.compile(r"^(?:The )?(?:supplied|available|provided) ", re.IGNORECASE)
        scoped = lead.sub("The initially cited ", claim.text, count=1)
        if len(scoped) > 780:
            return claim
        changed = claim.model_copy(update={"text": scoped})
        try:
            check = compile_one(changed)
        except ValueError:
            return claim
        if (
            check["text"] == lead.sub("The initially cited ", compiled["text"], count=1)
            and all(
                check[k] == compiled[k]
                for k in ("citations", "calculation_ids", "pids")
            )
            and check["pids"]
        ):
            return changed
        return claim
    # A period copied from the question is allowed. A quoted value or a
    # calculation is never removable under this rule.
    header = re.sub(
        r"\{\{Q\|(?:first|second|third|fourth)[ -]quarter 20\d\d\}\}",
        "",
        raw[0],
        flags=re.IGNORECASE,
    )
    if re.search(
        r"\d|[{}%$,:]|\b(?:but|although|because|despite|while|whereas)\b",
        header,
        re.IGNORECASE,
    ):
        return claim
    rest = claim.text[raw.end() :].strip()
    if not rest:
        return None
    if len(rest) < 12:
        return claim
    fact = claim.model_copy(update={"text": rest})
    try:
        after = compile_one(fact)
    except ValueError:
        return claim
    if after["text"] != compiled["text"][match.end() :].strip() or any(
        after[k] != compiled[k] for k in ("citations", "calculation_ids")
    ):
        return claim
    return fact


def scope_prior_gap(claim, witness, compile_one):
    """A reviewer may protect the next sentence of a multi-sentence caveat.

    Preserve the caveat, including any gaps the new evidence leaves open.
    Limit its scope to the originally cited sources, then recompile and recheck.
    """
    if claim.mode != "interpretation" or not witness:
        return claim
    match = re.match(
        r"^The (?:supplied|provided) ((?:excerpts|passages) do not "
        r"(?:verify|establish|show|give|report|identify|provide|specify) [^.!?;]+\.) ",
        claim.text,
    )
    if (
        not match
        or witness not in claim.text[match.end() :]
        or witness in match[0]
        or re.search(
            r"\d|[{}%$:]|\b(?:but|although|because|despite|while|whereas)\b",
            match[0],
            re.IGNORECASE,
        )
    ):
        return claim
    prefix = "The initially cited "
    text = prefix + claim.text[match.start(1) :]
    if len(text) > 780:
        return claim
    candidate = claim.model_copy(update={"text": text})
    try:
        old, changed = compile_one(claim), compile_one(candidate)
    except ValueError:
        return claim
    if (
        not old["pids"]
        or not old["text"].startswith(match[0])
        or changed["text"] != prefix + old["text"][match.start(1) :]
        or any(old[k] != changed[k] for k in ("pids", "citations", "calculation_ids"))
    ):
        return claim
    return candidate


def merge(
    original,
    update,
    frozen,
    compile_one,
    *,
    new_passages=(),
    gap_witness="",
    protected_suffix="",
):
    """Reinsert checked claims using their original input, never an approximation."""
    keep = []
    for claim in original.claims:
        try:
            old = compile_one(claim)
        except ValueError:
            continue
        if any(
            all(row[k] == old[k] for k in ("text", "citations", "calculation_ids"))
            for row in frozen
        ):
            keep.append(claim)
    if len(keep) != len(frozen):
        return original, "Cannot reconstruct all supported claims"
    extras = []
    for claim in update.claims:
        if claim in keep:
            continue
        # A superficially similar replacement could contradict preserved text.
        try:
            candidate = compile_one(claim)
        except ValueError:
            extras.append(
                claim
            )  # compiler will localize it, never publish a silent omission
            continue
        if any(
            r["text"] in candidate["text"] or candidate["text"] in r["text"]
            for r in frozen
        ):
            return original, "A patch rewrote a protected proposition"
        extras.append(claim)
    if (gap_witness or protected_suffix) and new_passages:
        for claim in extras:
            try:
                added = compile_one(claim)
            except ValueError:
                continue
            if set(added["pids"]).intersection(new_passages) and not GAP.match(
                added["text"]
            ):
                if not gap_witness:
                    if claim.mode == "fact":
                        keep = [
                            scope_prior_gap(c, protected_suffix, compile_one)
                            for c in keep
                        ]
                        break
                    continue
                keep = [
                    refreshed
                    for old in keep
                    if (
                        refreshed := refresh_gap(
                            old, compile_one(old), gap_witness, compile_one
                        )
                    )
                    is not None
                ]
                break
    if len(keep) + len(extras) > 4:
        # The model gets at most four claims per patch. Internally preserve the
        # earlier supported claims too, through the same compiler and review.
        from .workflow import combine_claims

        return combine_claims(original.need, keep + extras), None
    return update.model_copy(update={"claims": keep + extras}), None


def contradiction(old, new, forward):
    """High precision guard. Broader consistency is assessed by the fresh reviewer."""

    def lean(rows):
        match = (
            re.match(
                r"(?i)^\s*(?:my (?:answer|view) is )?(yes|no)(?=\s*[,.:!—-]|$)",
                rows[0]["text"],
            )
            if rows
            else None
        )
        return match[1].lower() if match else None

    def contents(blocks, item):
        return [c["text"] for c in blocks.get(item, ())]

    for item in {*forward, "base_case"}:
        a, b = lean(old.get(item)), lean(new.get(item))
        if a and b and a != b:
            return [
                k
                for k in ("alternative", "reversal")
                if contents(old, k) == contents(new, k)
            ]
    return []


RATE_EFFECT = re.compile(
    r"\bhow (?:far|much)\b[^?!;]{0,110}\b(?:weigh(?:ed)? on|drag(?:ged)? on|hold back|held back|pull(?:ed)? down)\b"
    r"(?=[^?!;]{0,110}\b(?:worldwide|global|total|group|overall|consolidated|company|systemwide|growth|rates?)\b)",
    re.IGNORECASE,
)
RATE_GAPS = (
    "For rates on a common period, measure and basis, calculate two benchmark gaps "
    "if all three rates are available. Subtract the named segment rate from the "
    "overall rate, then subtract the overall rate from the rest-of-business rate. "
    "Show both in percentage points. For amounts in currency use the reported components "
    "on the same basis. Do not infer a weighted contribution or an "
    "individual region's effect without its own figures and the required weights."
)


def analysis_plan(question):
    rate_effect = bool(RATE_EFFECT.search(question))
    return {
        "compute_if_inputs_exist": rate_effect or bool(DELTA.search(question)),
        "basis": "For each named measure find period, scope, comparator, units and denominator together. Keep price vs volume, levels vs changes, total vs segment, survey bases and recurring vs one-off effects separate.",
        "bridge": RATE_GAPS
        if rate_effect
        else "Check the reported total against the sum of named changes and show the residual. Compare like periods. A contribution is a change divided by the relevant change, not a share of sales. Never infer a missing component from a proxy without the identity.",
        "decision": "For each question give a conclusion, strongest dated comparator, why, affected party, cash flow or policy channel, lag and strongest opposing signal. For transactions distinguish gross savings, implementation costs, timing, approvals and net accretion. Orders and recognised sales can move differently.",
        "forecast": "One base case per requested decision with named subject, measure and horizon, dated benchmark and evidence, direction, supported magnitude or reason to avoid a point estimate, uncertainty, causal link, downstream effect, alternative, observable disconfirmation. Separate a forecast from the last observation. Reconcile competing evidence.",
    }


def bridge_gap(anchor, claims):
    """A single increase cannot answer how much of a second movement it absorbed."""
    if not re.search(
        r"\bhow (?:far|much|large)\b.{0,170}\boffset\b", anchor, re.IGNORECASE
    ):
        return None
    if not re.search(
        r"\b(?:in dollars|in (?:USD|CAD|EUR|GBP)|dollar (?:gain|amount|decline|terms))\b",
        anchor,
        re.IGNORECASE,
    ):
        return None
    body = " ".join(c["text"] for c in claims)
    amounts = re.findall(
        r"(?i)(?:[$£€]|(?:USD|CAD|EUR|GBP) )\s*\d[\d,.]*|\b\d[\d,.]*\s*(?:million|billion|dollars)\b",
        body,
    )
    if len(amounts) < 2 and not any(c["calculation_ids"] for c in claims):
        return "Missing monetary bridge. Show the two like-period changes and the amount left over, or a directly sourced net dollar offset."
    return None


def review_axes(votes, blocks, issues, review, failures):
    """Classify the intervention, never infer substantive correctness from quote overlap."""
    out = {}
    for item in set(votes) | set(issues) | set(failures):
        unresolved = bool(failures.get(item))
        if item in issues:
            action = "source, arithmetic or structure"
        elif any(c.item == item for c in review.unsupported_claims):
            action = "disputed proposition"
        elif not blocks.get(item):
            action = "coverage gap"
        elif unresolved and item in votes and votes[item].grade == "partial":
            action = "incomplete scope"
        elif unresolved:
            action = "review challenge"
        else:
            action = "no recorded challenge"
        out[item] = action
    return out
