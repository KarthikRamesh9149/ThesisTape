"""Bound adaptive corrections to the unresolved parts of a dated report."""

import re

from scripts.research_desk_agent import Search

from . import research_policy
from .evidence import clean, select, tokens

_HINT = re.compile(r"(?:^|\s)Search terms:\s*(.+?)\s*$", re.IGNORECASE)

# A publisher name and a date alone are a poor match for a missing metric.
_CONTEXT = tokens(
    "January February March April May June July August September October November December "
    "first second third fourth quarter quarterly fiscal year annual period SEC earnings "
    "release results update Q1 Q2 Q3 Q4 months month reported report monthly survey "
    "statistics third fourth three six nine twelve"
)
_NOTICE = re.compile(
    r"\b(?:straight to your inbox|subscribe to|sign up for|soliciting material|"
    r"not an offer to (?:purchase|sell)|will contain important information about)\b",
    re.IGNORECASE,
)

PATCH_GUIDE = """
Correct only editable_answers and damaged outlook components. Each current_items entry gives
the exact claim and its source IDs. Treat the review, draft and new_passages_by_gap as leads.
Use original dated passages, including contrary evidence, to resolve the precise gap. For a
comparison, use the correct entity, measurement basis and period for both operands. Use checked
calculations with every input ID in the same claim, directly followed by the exact unit of the
result. Distinguish a cumulative figure from the latest quarter. Explain unavailable inputs
separately from supported facts. Keep the precise witness for each number, period and unit.
For an affected forecast, state the more likely direction under explicit assumptions, the dated
signal that favours it over the alternative and what would reverse it by the requested horizon.
Use conditional mode for a base case, alternative or reversal.
"""


def hint(reason):
    match = _HINT.search(reason)
    return clean(match[1]).strip(" \"'’“”.") if match else ""


def retained_answers(entry):
    """Private claim IDs for the next edit. This never authorises a release."""
    votes = {v["item"] for v in entry["review"]["checks"] if v["grade"] == "direct"}
    disputed = {v["item"] for v in entry["review"]["unsupported_claims"]}
    ids = {}
    for identifier, claim in entry["claims"].items():
        item = claim["item"]
        if (
            claim["role"] == "answer"
            and item in votes
            and item not in disputed
            and item not in entry["failures"]
            and claim["status"] == "reviewed"
            and not claim["objections"]
            and claim["sources"]
        ):
            ids.setdefault(item, []).append(identifier)
    return ids


def needs_calculation(review, needs, calculations):
    """A writer confined to a sealed packet cannot create an absent calculation."""
    if calculations:
        return False
    return any(
        v.item in needs
        and v.grade != "direct"
        and re.match(r"calculation needed:", v.reason.strip(), re.IGNORECASE)
        for v in review.checks
    )


def needs_external_evidence(review, owners):
    """The standalone recovery writer has no retrieval tool or new operands."""
    return any(
        v.item in owners and v.grade != "direct" and hint(v.reason)
        for v in review.checks
    ) or any(v.item in owners and hint(v.reason) for v in review.unsupported_claims)


def repair_queries(review, needs, fields, task, missing):
    """Route requests for facts. A wording or calculation objection alone needs no search."""
    jobs = {}
    for finding in [
        *review.unsupported_claims,
        *(v for v in review.checks if v.grade != "direct"),
    ]:
        key = finding.item
        query = hint(finding.reason)
        if (key not in needs and key not in fields) or not 5 <= len(query) <= 240:
            continue
        if research_policy.ungrounded(query, task):
            continue
        job = (
            needs[key].search
            if key in needs
            else Search(query=query, titles=[], filing_terms="")
        )
        jobs.setdefault(key, job.model_copy(update={"query": query}))
    recompute = {
        v.item
        for v in review.checks
        if v.grade != "direct"
        and re.match(r"calculation needed:", v.reason.strip(), re.IGNORECASE)
        and len(set(re.findall(r"\bP[1-9]\d*\b", v.reason))) >= 2
        and not re.search(
            r"\b(?:missing|obtain|unavailable|omits?|locate)\b", v.reason, re.IGNORECASE
        )
    }
    for key in needs:
        if key in missing and key not in jobs and key not in recompute:
            # Keep the original clause when a proposed search embeds an unsupported amount.
            jobs[key] = research_policy.safe_search(
                needs[key].search, task, needs[key].anchor
            )
    return {key: research_policy.safe_search(job, task) for key, job in jobs.items()}


def acquire(
    review, needs, fields, task, evidence, candidates, previous, discover, missing
):
    """Reserve a turn for each gap before giving any one gap additional passages."""
    jobs = repair_queries(review, needs, fields, task, missing)
    if not jobs:
        return {}
    seen = {clean(q).casefold() for q in previous}
    fresh = {}
    for job in jobs.values():
        key = clean(job.query).casefold()
        if key not in seen:
            fresh.setdefault(key, job)
    if fresh:
        candidates.extend(
            p
            for p in discover(list(fresh.values())[:2], task.cutoff)
            if research_policy.admissible(p, task.cutoff)
        )

    # Reuse original dated sources, including unused hits from earlier lookups.
    # A duplicate with a new locator is not fresh information.
    used = {clean(p.text).casefold() for p in evidence.values()}
    pool = [
        p
        for p in candidates
        if research_policy.admissible(p, task.cutoff)
        and not (_NOTICE.search(p.text) and not re.search(r"[%$£€¥]|\d[,.]\d", p.text))
        and not (len(p.text) < 90 and p.text.endswith(":"))
        and clean(p.text).casefold() not in used
    ]
    pages = {
        (p.edition, p.locator) for p in evidence.values() if p.kind == "publisher_pdf"
    }
    ranked = {}
    for key, job in jobs.items():
        focus = tokens(job.query)
        topic = {
            t
            for t in focus - _CONTEXT - tokens(" ".join(job.titles))
            if not t.isdigit()
        }
        relevant = [
            p
            for p in pool
            if focus
            and len(focus & tokens(p.text)) >= min(2, len(focus))
            and len(topic & tokens(p.text))
            >= (2 if len(topic) >= 3 else min(1, len(topic)))
        ]
        ranked[key] = list(
            select(relevant, [job.query], task.cutoff, limit=8, chars=8000).values()
        )

        # The next fragment from an already cited PDF table may contain
        # the requested row while a whole page of chart labels ranks higher.
        def continuation(p, topic=topic):
            if (p.edition, p.locator) not in pages or p.kind != "publisher_pdf":
                return False
            heading = re.match(
                r"^([A-Za-z][A-Za-z -]{2,70}) (?:[-($]?[\d,.]+[A-Za-z%)]? ){3}", p.text
            )
            return bool(heading and topic & tokens(heading[1]))

        rows = [p for p in relevant if continuation(p)]
        if rows:
            ranked[key] = list(dict.fromkeys([*rows, *ranked[key]]))
    chosen = {}
    next_id = max((int(k[1:]) for k in evidence), default=0) + 1
    remaining = 2400
    for _ in range(4):
        for choices in ranked.values():
            for p in choices:
                token = clean(p.text).casefold()
                if token in used or len(p.text) > remaining:
                    continue
                pid = f"P{next_id}"
                next_id += 1
                evidence[pid] = p
                used.add(token)
                remaining -= len(p.text)
                chosen[p] = pid
                break
            if len(chosen) == 4:
                break
        if len(chosen) == 4:
            break
    # A single table can legitimately cover multiple gaps. Reuse its ID.
    return {
        k: [pid for p, pid in chosen.items() if p in choices]
        for k, choices in ranked.items()
    }


def revision(context, editable, blocks, additions):
    """Remove planning material and duplicate renderings, never a source or calculation."""
    patch = {
        k: v
        for k, v in context.items()
        if k
        not in {
            "current_memo",
            "scope",
            "economic_hypotheses_to_test",
            "research_checks",
            "analytical_tests_not_evidence",
            "one_sided_leads_to_test_not_forecasts",
            "forecast_notes_to_verify",
            "evidence_leads_to_verify",
        }
    }
    patch["needs"] = {
        k: {"anchor": v["anchor"], "question": v["question"]}
        for k, v in context["needs"].items()
    }
    patch["editable_answers"] = [k for k in patch["needs"] if k in editable]
    patch["new_passages_by_gap"] = additions
    patch["current_items"] = {
        key: [[c["text"], c["pids"]] for c in claims] for key, claims in blocks.items()
    }
    return patch
