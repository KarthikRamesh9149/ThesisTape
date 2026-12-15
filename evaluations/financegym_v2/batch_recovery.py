"""One independently reviewed second attempt at a verified, withheld final-batch report."""

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from pydantic import Field, ValidationError

from scripts.baseline_evidence import StrictOutput
from scripts.disney_hulu_case import CaseError
from scripts.research_team import check_configuration, new_record
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import BudgetExhausted

from . import checkpoint
from . import workflow as w
from .dispatch_trace import Meter
from .evidence import Passage, digest
from .model_meter import RECOVERY_POLICY, recorded_output, reservation_cost, stage_model
from .prompt_packet import review_text

POLICY = RECOVERY_POLICY


class ItemEdit(StrictOutput):
    item: str
    claims: list[w.Claim] = Field(min_length=1, max_length=4)


class RecoveryPatch(StrictOutput):
    edits: list[ItemEdit] = Field(min_length=1, max_length=21)


def claim_groups(draft):
    groups = {a.need: a.claims for a in draft.answers}
    if draft.outlook:
        groups.update({k: [getattr(draft.outlook, k)] for k in w.FIELDS})
    return groups


def replace_items(draft, edits):
    groups = claim_groups(draft) | edits
    answers = [w.combine_claims(k, cs) for k, cs in groups.items() if k not in w.FIELDS]
    outlook = (
        w.Outlook(**{k: groups[k][0] for k in w.FIELDS})
        if all(k in groups for k in w.FIELDS)
        else None
    )
    return w.Draft(answers=answers, outlook=outlook)


class Resolution(StrictOutput):
    finding: str
    item: str
    witness: str = Field(min_length=1, max_length=800)


class RecoveryReview(w.Review):
    resolutions: list[Resolution]


@dataclass
class Recovery:
    folder: Path
    ticket: dict
    parent: dict
    original: dict
    passages: dict
    meter: Meter | None = None
    result: dict | None = None

    @property
    def cap(self):
        return Decimal(self.ticket["cap_usd"])

    @property
    def configuration(self):
        return checkpoint.configuration(self.ticket, list(self.passages.values()))


def full_links(line, memo):
    """Compare the same claim when the whole memo crosses the inline link limit."""
    if "[source-" not in line:
        return line
    pairs = re.findall(r"(?m)^\[source-(P\d+)\]: <(https://[^<>\s]+)>$", memo)
    urls = dict(pairs)
    if len(urls) != len(pairs):
        raise w.ModelContractError("Duplicate source definition")

    def expand(m):
        if m[2] != m[3] or m[2] not in urls:
            raise w.ModelContractError("Source reference differs from its citation")
        return f"{m[1]}(<{urls[m[2]]}>)"

    return re.sub(r"(\[(P\d+)(?:, [^\]\n]+)?\])\[source-(P\d+)\]", expand, line)


def original_context(session, primary, parent):
    """Recover exactly the inputs the last original reviewer actually received."""
    reviews, drafts = [], []
    stages = iter(
        stage
        for event, stage in primary.record["events"]
        if event in {"reserve", "skip"}
    )

    def recorded(stage, prompt, limit, *, keep_usd=None):
        if next(stages, None) != stage:
            raise CaseError("Original recovery evidence has a different dispatch order")
        output = recorded_output(
            (
                primary.record["calls"].get(stage)
                or primary.record.get("skipped_calls", {})[stage]
            ),
            stage,
            prompt,
            limit,
            keep_usd,
        )
        if output is None:
            return None
        if stage.startswith(("review.initial", "review.recheck")):
            reviews.append((stage, json.loads(prompt["input"])))
        return output

    replayed = w.research(
        session.task,
        session.bind(primary.record),
        recorded,
        arm=primary.record["ticket"]["arm"],
        capture_draft=drafts.append,
    )
    if (
        next(stages, None) is not None
        or not reviews
        or not drafts
        or json_bytes(replayed) != json_bytes(parent)
        or review_text(reviews[-1][1]) != parent["memo"]
    ):
        raise CaseError(
            "Withheld parent or its last reviewed draft failed evidence replay"
        )
    stage, original = reviews[-1]
    call = primary.record["calls"][stage]
    # Writer revisions can be append-only patches. Use the actual merged
    # structure from replay, then compare both the memo and each item below.
    draft = drafts[-1]
    needs = {
        k: w.Need.model_validate(parent["needs"][k])
        for k in sorted(parent["needs"], key=lambda k: int(k[1:]))
    }
    evidence = {k: Passage(**v) for k, v in parent["evidence"].items()}
    memo, blocks, _ = w.assemble(
        session.task, needs, draft, evidence, original["calculations"]
    )
    if (
        memo != parent["memo"]
        or {k: [c["text"] for c in v] for k, v in blocks.items()}
        != original["item_text"]
    ):
        raise CaseError(
            "The structured original does not reproduce the previously reviewed memo and claims"
        )
    return {
        **{k: original[k] for k in ("calculations", "item_text")},
        "annual_price_comparison": original.get("annual_price_comparison"),
        "draft": draft,
        "rendered": {
            k: [full_links(c["rendered"], memo) for c in group]
            for k, group in blocks.items()
        },
        "last_review_input_tokens": call["input_tokens_preflight"],
        "last_review_output_tokens": call["provider"]["usage"]["output_tokens"],
    }


def allowances(original, item_count, finding_count, *, arm="team"):
    # A new writer only emits edited items. Reserve a complete review using measured
    # prior review volume, room for the correction and the additional finding witnesses.
    if arm == "adaptive":
        writer = min(4096, 1000 + 650 * item_count)
    else:
        writer = min(2600, 600 + 500 * item_count)
    reviewer = min(
        3000,
        max(
            1200,
            (5 * original["last_review_output_tokens"] + 3) // 4 + 128 * finding_count,
        ),
    )
    anticipated_input = original["last_review_input_tokens"] + writer + 512
    if arm == "adaptive":
        # A prior answer-only review underestimates the five outlook checks.
        reviewer = max(
            reviewer, min(4096, 1450 + 150 * item_count + 100 * finding_count)
        )
    protected = reservation_cost(
        min(anticipated_input, 272000), reviewer, stage_model("review.recheck", arm)
    )
    return writer, reviewer, protected


def dependent_outlook(original, targets):
    """Only a disputed central forecast can open its dependent outlook fields."""
    if original.outlook is None or "base_case" not in targets:
        return set()
    return set(w.FIELDS) - targets


def calculation_ids(claims):
    return {cid for c in claims for cid in re.findall(r"\{\{(C[1-9]\d*)\}\}", c.text)}


def calculation_constraints(groups, editable, calculations):
    """Expose the same ownership constraints that apply_correction enforces."""
    assigned = {k: calculation_ids(cs) for k, cs in groups.items()}
    free = set(calculations).difference(*assigned.values())
    return {
        "keep_on_original_item": {
            k: sorted(assigned.get(k, set())) for k in sorted(editable)
        },
        "unused_available": sorted(free),
    }


def retain_scoped_edits(groups, patch, targets, editable):
    """Keep a separable repair when it also repeats another answer's calculations.

    Only ignore proposed extra lines whose checked calculations all remain on
    untouched answers. Never discard an original line, a forecast, a new
    calculation, or the sole response to a finding. The full reviewer still
    has to witness changed text for every open finding.
    """
    locked = {
        cid
        for name, claims in groups.items()
        if name not in editable
        for cid in calculation_ids(claims)
    }
    if not locked:
        return patch, []
    edits = []
    excluded = []
    for edit in patch.edits:
        if (
            edit.item not in targets
            or edit.item in w.FIELDS
            or len(edit.claims) < 2
            or calculation_ids(groups.get(edit.item, ()))
        ):
            edits.append(edit)
            continue
        keep = []
        ignored = []
        for c in edit.claims:
            ids = calculation_ids([c])
            if (
                ids
                and ids <= locked
                and c.mode in {"fact", "interpretation"}
                and not w.PROJECTED.search(c.text)
            ):
                ignored.append(
                    {
                        "item": edit.item,
                        "duplicated_locked_ids": sorted(ids),
                        "proposal_sha256": digest(json_bytes(c.model_dump())),
                    }
                )
            else:
                keep.append(c)
        if not keep or not ignored:
            edits.append(edit)
        else:
            edits.append(edit.model_copy(update={"claims": keep}))
            excluded.extend(ignored)
    return patch.model_copy(update={"edits": edits}), excluded


def apply_correction(original, patch, targets, *, append_only=()):
    edits, prior = {}, claim_groups(original)
    dependent = dependent_outlook(original, targets)

    origin_ids = {k: calculation_ids(cs) for k, cs in prior.items()}
    used_anywhere = set().union(*origin_ids.values())
    for edit in patch.edits:
        if (
            edit.item in edits
            or edit.item not in (targets | dependent)
            or (edit.item in w.FIELDS and len(edit.claims) != 1)
        ):
            raise w.ModelContractError(
                "Recovery edits must belong to distinct affected items"
            )
        claims = edit.claims
        if edit.item in append_only:
            preserved = prior[edit.item]
            claims = [*preserved, *(c for c in claims if c not in preserved)]
        original_ids = origin_ids.get(edit.item, set())
        revised_ids = calculation_ids(claims)
        if original_ids - revised_ids or (revised_ids & used_anywhere) - original_ids:
            raise w.ModelContractError(
                "A recovery cannot remove or reassign a checked calculation from its original item"
            )
        edits[edit.item] = claims
    if dependent.intersection(edits) and (
        "base_case" not in edits
        or w.clean(edits["base_case"][0].text) == w.clean(prior["base_case"][0].text)
    ):
        raise w.ModelContractError(
            "A dependent outlook edit requires a changed base case"
        )
    return replace_items(original, edits)


def note_resolution(findings, res, seen):
    """A compound objection can require several independent quotes from one answer."""
    old = findings.get(res.finding)
    if old is None:
        raise w.ModelContractError("Unregistered recovery finding")
    item, quotes = seen.setdefault(res.finding, (res.item, []))
    text = w.clean(res.witness)
    if not text or item != res.item or any(text in q or q in text for q in quotes):
        raise w.ModelContractError("Duplicate or conflicting recovery finding")
    quotes.append(text)
    return old


def constrain_patch(prompt, editable):
    """Restrict a new adaptive correction to its actual items and claim limits."""
    if not editable:
        raise w.ModelContractError("Recovery has no editable items")
    schema = prompt["text"]["format"]["schema"]
    props = schema["$defs"]["ItemEdit"]["properties"]
    props["item"]["enum"] = sorted(editable)
    schema["properties"]["edits"]["maxItems"] = min(21, len(editable))
    if set(editable).issubset(w.FIELDS):
        props["claims"]["maxItems"] = 1
        prompt["instructions"] += (
            " Each editable item is an outlook field. Return exactly one claim per edited field."
            " Bind any supporting fact inside that claim and use its citations."
        )


def constrain_mixed_patch(prompt, editable):
    """Allow several answer claims but only one claim per outlook component."""
    schema = prompt["text"]["format"]["schema"]
    item = schema["$defs"].pop("ItemEdit")["properties"]["claims"]["items"]
    schema["properties"]["edits"] = {
        "type": "object",
        "required": sorted(editable),
        "properties": {
            key: {
                "type": "array",
                "items": item,
                "maxItems": 1 if key in w.FIELDS else 4,
            }
            for key in sorted(editable)
        },
        "additionalProperties": False,
    }
    prompt["instructions"] += (
        " For each item return an array of replacement claims. Use [] to leave"
        " the item unchanged. Each outlook field permits one complete claim."
    )


def read_mixed_patch(text, editable):
    try:
        data = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise w.ModelContractError("Invalid correction") from exc
    edits = data.get("edits") if isinstance(data, dict) else None
    if (
        not isinstance(edits, dict)
        or set(data) != {"edits"}
        or edits.keys() != editable
        or any(
            not isinstance(cs, list) or (key in w.FIELDS and len(cs) > 1)
            for key, cs in edits.items()
        )
    ):
        raise w.ModelContractError("Invalid correction structure")
    if not any(edits.values()):
        return None
    return RecoveryPatch(
        edits=[ItemEdit(item=key, claims=cs) for key, cs in edits.items() if cs]
    )


def constrain_review(prompt, needs, findings):
    """A finding names an objection. It cannot serve as an answer verdict."""
    allowed = sorted(set(needs) | set(w.FIELDS))
    defs = prompt["text"]["format"]["schema"]["$defs"]
    defs["Verdict"]["properties"]["item"]["enum"] = allowed
    resolution = defs["Resolution"]["properties"]
    resolution["finding"]["enum"] = sorted(findings)
    resolution["item"]["enum"] = sorted(
        {k for f in findings.values() for k in f["owners"]}
    )
    prompt["instructions"] += (
        " In checks, issue one verdict per answer and outlook component. Finding IDs belong only"
        " in resolutions. For each direct verdict copy one short continuous quote of 12 to 120"
        " characters from one string in the current item_text. Keep punctuation. Never splice"
        " even two true statements. Cite each distinct correction separately in resolutions."
    )


def changed_claims(current, previous, findings):
    """Index only newly rendered claims under the answer that actually changed."""
    options = {}
    for fid, finding in findings.items():
        choices = {}
        for owner in finding["owners"]:
            prior = w.clean(" ".join(previous.get(owner, ())))
            for n, text in enumerate(current.get(owner, ()), 1):
                for i, sentence in enumerate(
                    re.split(r"(?<=[.!?])\s+(?=[A-Z])", text), 1
                ):
                    if 12 <= len(sentence) <= 800 and w.clean(sentence) not in prior:
                        choices[f"{owner}.{n}.{i}"] = (owner, sentence)
        options[fid] = choices
    return options


def select_changes(prompt, options):
    """Bind each objection to the revised claim IDs it can legitimately use."""
    schema = prompt["text"]["format"]["schema"]
    del schema["$defs"]["Resolution"]
    properties = {}
    for fid, choices in options.items():
        by_owner = {}
        for cid, (owner, _) in choices.items():
            by_owner.setdefault(owner, []).append(cid)
        groups = [
            {
                "type": "array",
                "items": {"type": "string", "enum": ids},
                "maxItems": len(ids),
            }
            for ids in by_owner.values()
        ]
        if not groups:
            raise w.ModelContractError("Cannot review an unchanged finding")
        properties[fid] = groups[0] if len(groups) == 1 else {"anyOf": groups}
    schema["properties"]["resolutions"] = {
        "type": "object",
        "required": list(properties),
        "properties": properties,
        "additionalProperties": False,
    }
    prompt["instructions"] += (
        " For each prior finding, select the changed claims that fully resolve it."
        " changed_sentences maps these IDs to exact new wording."
        " Select only IDs listed for that finding, from a single owner."
        " Check the new wording against the original objection and the sources."
        " If any part remains unresolved, return [] for that finding and mark the"
        " shortcoming in checks. A wording change alone is insufficient."
    )


def read_selection(text, options):
    """Restore exact witnesses from model choices before normal release checks."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise w.ModelContractError("Invalid recovery review") from exc
    picks = data.get("resolutions") if isinstance(data, dict) else None
    if not isinstance(picks, dict) or picks.keys() != options.keys():
        raise w.ModelContractError("Expected one decision per finding")
    resolutions = []
    for fid, ids in picks.items():
        if not isinstance(ids, list):
            raise w.ModelContractError("Invalid recovery choices")
        for cid in ids:
            if not isinstance(cid, str) or cid not in options[fid]:
                raise w.ModelContractError("Unknown or unchanged recovery claim")
            owner, witness = options[fid][cid]
            resolutions.append(Resolution(finding=fid, item=owner, witness=witness))
    return RecoveryReview.model_validate({**data, "resolutions": resolutions})


def preservation_owners(previous, reason, needs):
    """Only restore the specific omitted answer, never reopen other preservation failures."""
    excluded = previous.get("excluded_draft_errors", {})
    return [
        key
        for key in needs
        if key in excluded
        and reason == w.preservation_reason(key)
        and any(
            v["item"] == key and v["grade"] != "direct"
            for v in previous["review"]["checks"]
        )
    ]


def recovery_context(task, original, passages):
    """Only restore a CPI scenario that was delivered to the verified original review."""
    hints = w.comparison_context(task, passages)
    saved = original.get("annual_price_comparison")
    if saved is not None:
        # Original replay has verified the page bytes. The recovery objects are
        # reconstructed from public excerpts and no longer have private page views.
        values = w.arithmetic_tools.cpi_repeat_scenario(
            task.question, task.cutoff, {k: p.public() for k, p in passages.items()}
        )
        if not values or values != saved.get("scenario_check"):
            raise CaseError("Recovery CPI inputs differ from the reviewed scenario")
        hints["annual_price_comparison"] = saved
    return hints


def _run(job, ask):
    parent = job.parent
    task = w.Task(parent["question"], parent["cutoff"])
    needs = {
        k: w.Need.model_validate(parent["needs"][k])
        for k in sorted(parent["needs"], key=lambda k: int(k[1:]))
    }
    # Sort reason keys so this binds identically before and after saving the original result.
    findings = {
        f"F{i}": {"item": key, "reason": reason}
        for i, (key, reason) in enumerate(
            (
                (k, reason)
                for k in sorted(parent["reasons"])
                for reason in parent["reasons"][k]
            ),
            1,
        )
    }
    for finding in findings.values():
        owner = finding["item"]
        if owner == "unsupported":
            finding["owners"] = sorted(
                {
                    c["item"]
                    for c in parent["history"][-1]["review"]["unsupported_claims"]
                    if c["reason"] == finding["reason"]
                    and c["item"] in {*needs, *w.FIELDS}
                }
            )
        elif owner == "preservation" and job.ticket["arm"] == "adaptive":
            finding["owners"] = preservation_owners(
                parent["history"][-1], finding["reason"], needs
            )
        elif owner == "outlook":
            finding["owners"] = list(w.FIELDS)
        elif owner == "omitted":
            clause = w.clean(finding["reason"])
            if not clause or clause not in w.clean(task.question):
                return {
                    **task.public(),
                    "state": "withheld",
                    "reasons": {"omitted": [clause]},
                }
            owners = [k for k, n in needs.items() if w.clean(n.anchor) == clause]
            if not owners and len(needs) < 16:
                obligation, query = w.coverage.request_text(clause, task.question)
                key = f"R{len(needs) + 1}"
                needs[key] = w.Need(
                    anchor=clause,
                    question=obligation[:340],
                    search=w.core.Search(query=query[:240], titles=[], filing_terms=""),
                )
                owners = [key]
            finding["owners"] = owners
        else:
            finding["owners"] = [owner] if owner in {*needs, *w.FIELDS} else []
        if not finding["owners"]:
            return {
                **task.public(),
                "state": "withheld",
                "reasons": {
                    "recovery": [
                        "Original finding has no verifiable question or item owner"
                    ]
                },
            }
    public_needs = {k: n.model_dump() for k, n in needs.items()}
    base = {
        **task.public(),
        "needs": public_needs,
        "passages": parent["evidence"],
        "calculations": job.original["calculations"],
        "prior_findings": findings,
    }

    arm = job.ticket["arm"]
    if arm == "adaptive" and (
        comparison := w.forecast_budget.growth_comparison(
            task.question, parent.get("comparison_rule")
        )
    ):
        base["growth_comparison"] = comparison

    def prompt(instructions, payload, schema):
        stage = "review.recheck" if schema is RecoveryReview else "lead.revise"
        data = w.typed_prompt(stage_model(stage, arm), instructions, payload, schema)
        if schema is RecoveryReview:
            constrain_review(data, needs, findings)
            if arm == "adaptive":
                w.require_all_verdicts(data, needs)
                select_changes(data, options)
        elif arm == "adaptive":
            if mixed_patch:
                constrain_mixed_patch(data, editable)
            else:
                constrain_patch(data, payload["editable_items"])
        packed = w.pack_prompt(data)
        return w.compact_links(packed) if arm == "adaptive" else packed

    targets = {k for finding in findings.values() for k in finding["owners"]}
    old = claim_groups(job.original["draft"])
    dependent = dependent_outlook(job.original["draft"], targets)
    editable = targets | dependent
    mixed_patch = (
        arm == "adaptive"
        and bool(editable & set(w.FIELDS))
        and bool(editable - set(w.FIELDS))
    )
    writer = {
        **base,
        "needs": {k: v for k, v in public_needs.items() if k in targets},
        "editable_items": sorted(editable),
        "previous_claims": {
            k: [c.model_dump() for c in old.get(k, ())] for k in sorted(editable)
        },
    }
    locked = (
        parent["history"][-1].get("retained_answers", {}) if arm == "adaptive" else {}
    )
    if locked.keys() & targets:
        writer["append_only"] = sorted(locked.keys() & targets)
    if arm == "adaptive" and job.original["calculations"]:
        writer["calculation_constraints"] = calculation_constraints(
            old, editable, job.original["calculations"]
        )
    link_rules = ""
    if dependent:
        writer["conditional_items"] = sorted(dependent)
        link_rules = (
            " The conditional items are editable only when you change the base case and the change"
            " affects their meaning. Check each forecast in the new base case against its mechanism,"
            " timing, alternative and reversal. Repair dependent statements that rely on a discarded"
            " prediction. If a ranking is uncertain, give a test that disproves the remaining mechanism"
            " or forecast. Simply resolving the ranking does not disprove an effect. Keep unaffected text."
        )
    if "append_only" in writer:
        link_rules += " For append_only items, submit only the missing addition. The system preserves every original claim and calculation."
    if arm == "adaptive":
        writer.update(recovery_context(task, job.original, job.passages))
        if timing := w.decision_leads.closing_decision(task.question):
            writer["closing_decision"] = timing
    writer_limit, review_limit, protected = allowances(
        job.original, len(editable), len(findings), arm=arm
    )
    draft_text = ask(
        "lead.revise",
        prompt(
            w.RULES
            + " Patch only the listed items. Give the complete replacement claims for each"
            " changed item, preserving its supported facts and checked calculations. Answer the scoped"
            " question directly, including an explicit forecast for any requested actor and measure."
            " An edited outlook item needs exactly one claim. Never rewrite unaffected items."
            " Return no memo or copied findings. For base_case, alternative and reversal use conditional mode and name"
            " the outcome you would expect if the stated conditions hold. Keep the most defensible"
            " ranking under explicit assumptions. A lack of confirmation is not evidence for the opposite."
            " A reviewer allegation is not evidence. Keep each claim under 500 characters."
            " Use separate complete claims for the comparison and its implications. Never end mid-sentence."
            + (
                " Keep each listed calculation on its original item only. Never copy a calculation "
                "from another item even if a reviewer asks for it. Use the cited inputs or direction "
                "of change instead. Only unused_available IDs can be added to a new item."
                if "calculation_constraints" in writer
                else ""
            )
            + link_rules,
            writer,
            RecoveryPatch,
        ),
        writer_limit,
        keep_usd=protected,
    )
    if draft_text is None:
        return checkpoint.failed(
            task, "Insufficient funding for recovery writer and protected review"
        )
    patch = (
        read_mixed_patch(draft_text, editable)
        if mixed_patch
        else RecoveryPatch.model_validate_json(draft_text)
    )
    if patch is None:
        return {
            **task.public(),
            "state": "withheld",
            "memo": parent["memo"],
            "memo_sha256": digest(parent["memo"].encode()),
            "reasons": {"recovery": ["Original withheld memo was unchanged"]},
        }
    excluded_edits = []
    if mixed_patch:
        patch, excluded_edits = retain_scoped_edits(old, patch, targets, editable)
    draft = apply_correction(job.original["draft"], patch, targets, append_only=locked)
    memo, blocks, issues = w.assemble(
        task, needs, draft, job.passages, job.original["calculations"]
    )
    w.forecast_budget.check_growth_reversal(base, blocks, issues)
    edited = {e.item for e in patch.edits}
    for key in sorted(locked.keys() & edited):
        updated = {
            w.assurance.record(key, c, base["calculations"], base["passages"])["id"]
            for c in blocks.get(key, ())
        }
        if set(locked[key]) - updated:
            issues.setdefault(key, []).append(
                "Recovery changed a reviewed fact, source or calculation"
            )
    for key in (job.original["rendered"].keys() | blocks.keys()) - edited:
        current_lines = [full_links(c["rendered"], memo) for c in blocks.get(key, ())]
        if current_lines != job.original["rendered"].get(key, []):
            raise w.ModelContractError(
                "A localized recovery changed an untouched rendered item"
            )
    if memo == parent["memo"] or issues:
        return {
            **task.public(),
            "state": "withheld",
            "memo": memo,
            "memo_sha256": digest(memo.encode()),
            "reasons": issues or {"recovery": ["Original withheld memo was unchanged"]},
        }
    review_input = {
        **base,
        "exact_memo": memo,
        **w.review_text_fields(needs, blocks),
        "previous_item_text": {
            k: job.original["item_text"].get(k, []) for k in sorted(targets | edited)
        },
        "compiler_issues": issues,
    }
    if excluded_edits:
        review_input["discarded_duplicate_calculations"] = excluded_edits
    options = None
    if arm == "adaptive":
        if "closing_decision" in writer:
            review_input["closing_decision"] = writer["closing_decision"]
        if "annual_price_comparison" in writer:
            review_input["annual_price_comparison"] = writer["annual_price_comparison"]
        excluded = parent["history"][-1].get("excluded_draft_errors")
        if excluded:
            review_input["excluded_draft_errors_not_evidence"] = excluded
        options = changed_claims(
            review_input["item_text"], review_input["previous_item_text"], findings
        )
        review_input["changed_sentences"] = {
            cid: sentence
            for choices in options.values()
            for cid, (_, sentence) in choices.items()
        }
        unchanged = [key for key, choices in options.items() if not choices]
        if unchanged:
            return {
                **task.public(),
                "state": "withheld",
                "memo": memo,
                "memo_sha256": digest(memo.encode()),
                "reasons": {
                    "recovery": [f"No changed claim for {key}" for key in unchanged]
                },
            }
    text = ask(
        "review.recheck",
        prompt(
            w.REVIEW
            + (w.REVIEW_SCOPE if arm == "adaptive" else "")
            + " Independently inspect each prior finding."
            + (
                ""
                if arm == "adaptive"
                else " For each resolved finding, identify its ID, the corrected item, and verbatim"
                " new wording addressing it. Assign unresolved findings a missing, partial or wrong"
                " verdict as warranted and omit their resolutions."
            )
            + " The prior finding itself is never a source."
            + (
                " Test the entire revised outlook against its new base case. Flag an alternative or"
                " reversal that depends on a forecast that was withdrawn. A linked edit cannot"
                " independently resolve a finding about another item."
                if dependent
                else ""
            ),
            review_input,
            RecoveryReview,
        ),
        review_limit,
        keep_usd=Decimal(0),
    )
    if text is None:
        return checkpoint.failed(
            task, "Insufficient funding for independent recovery review"
        )
    review = (
        read_selection(text, options)
        if options is not None
        else RecoveryReview.model_validate_json(text)
    )
    failures = w.assess(
        memo, blocks, issues, needs, review, job.original["calculations"]
    )
    if arm == "adaptive":
        w.require_retained_answers(
            parent["history"][-1].get("excluded_draft_errors", {}), review, failures
        )
    seen = {}
    for res in review.resolutions:
        old = note_resolution(findings, res, seen)
        witness = res.witness.strip()
        if not (
            res.item in old["owners"]
            and res.item in blocks
            and w.witnessed(witness, blocks[res.item], memo.splitlines())
            and w.clean(witness)
            not in w.clean(" ".join(job.original["item_text"].get(res.item, ())))
        ):
            failures.setdefault("recovery", []).append(
                f"{res.finding} lacks a changed, located answer"
            )
    for problem in parent["history"][-1]["review"]["unsupported_claims"]:
        item, criticized = problem["item"], w.clean(problem["witness"])
        for original_line in job.original["item_text"].get(item, ()):
            if criticized in w.clean(original_line) and any(
                w.clean(original_line) == w.clean(c["text"])
                for c in blocks.get(item, ())
            ):
                failures.setdefault("unsupported", []).append(
                    "A previously unsupported claim is still present verbatim: "
                    + original_line
                )
    for missing in sorted(findings.keys() - seen.keys()):
        failures.setdefault("recovery", []).append(
            f"No witnessed resolution for {missing}"
        )
    state = "withheld" if failures else "complete"
    # The same evidenced, partial-answer standard applies after a repair.
    # All original findings still need a changed, witnessed resolution.
    if arm == "adaptive" and failures and not (targets & failures.keys()):
        state = w.disposition(failures, issues, review, needs, blocks, memo)
    memo_sha = digest(memo.encode())
    return {
        **task.public(),
        "state": state,
        "memo": memo,
        "memo_sha256": memo_sha,
        "evidence": parent["evidence"],
        "needs": public_needs,
        "reasons": failures,
        "history": [
            {
                "inputs_sha256": digest(
                    json_bytes([task.public(), public_needs, parent["evidence"]])
                ),
                "reviewed_sha256": memo_sha,
                **(
                    {"discarded_duplicate_calculations": excluded_edits}
                    if excluded_edits
                    else {}
                ),
                "review": review.model_dump(),
                "failures": failures,
                "release_state": state,
            }
        ],
    }


def _replay(job):
    record = job.meter.record
    stages = iter(
        (event, stage)
        for event, stage in record["events"]
        if event in {"reserve", "skip"}
    )

    class Pending(Exception):
        pass

    def recorded(stage, prompt, limit, *, keep_usd):
        nxt = next(stages, None)
        if nxt is None:
            raise Pending
        event, name = nxt
        if name != stage:
            raise CaseError("Recovery request order changed")
        calls = record["skipped_calls"] if event == "skip" else record["calls"]
        return recorded_output(calls[name], stage, prompt, limit, keep_usd)

    try:
        rebuilt = _run(job, recorded)
    except Pending:
        if job.result is not None:
            raise CaseError("Recovery decision lacks a recorded stage") from None
        return
    except (ValidationError, w.ModelContractError) as exc:
        rebuilt = checkpoint.failed(
            w.Task(job.ticket["question"], job.ticket["cutoff"]), type(exc).__name__
        )
    if (
        next(stages, None) is not None
        or job.result is not None
        and json_bytes(job.result) != json_bytes(rebuilt)
    ):
        raise CaseError("Recovery result differs from receipt replay")
    return rebuilt


def inspect_job(folder, row, session, primary, parent, started_id):
    """An absent child is eligible only after its primary independently reproduces."""
    cap = Decimal(row["cap_usd"]) - primary.spent
    # This writer can change claims but cannot fetch evidence, run the
    # calculator or use money already reserved for the independent recheck.
    blocked = (
        row["arm"] == "adaptive"
        and parent.get("history")
        and any(
            parent["history"][-1].get(k)
            for k in (
                "requires_new_evidence",
                "requires_new_calculation",
                "revision_unfunded",
            )
        )
    )
    if (
        blocked
        or cap <= 0
        or not all(
            parent.get(k) for k in ("memo", "needs", "evidence", "history", "reasons")
        )
    ):
        if folder.exists() or started_id:
            raise CaseError("Ineligible recovery checkpoint")
        return None
    original = original_context(session, primary, parent)
    ticket = {
        **row,
        "cap_usd": str(cap),
        "source_mode": "original-verified-passages",
        "policy": POLICY,
        "parent_checkpoint": primary.record["checkpoint_id"],
        "parent_result_sha256": digest(json_bytes(parent)),
        "parent_settled_usd": str(primary.spent),
    }
    job = Recovery(
        folder,
        ticket,
        parent,
        original,
        {
            k: Passage(**parent["evidence"][k])
            for k in sorted(parent["evidence"], key=lambda k: int(k[1:]))
        },
    )
    record = checkpoint.saved_record(folder, ticket)
    if record is None:
        if started_id:
            raise CaseError(
                "Restore the original recovery checkpoint before continuing"
            )
        return job
    check_configuration(record, job.configuration)
    if started_id != record["checkpoint_id"] and (
        started_id or record["calls"] or record.get("skipped_calls")
    ):
        raise CaseError("Recovery checkpoint differs from started journal")
    job.meter = Meter(folder, record, None, continuing=True)
    job.result, _, error = checkpoint.inspect(job.meter)
    # Fully reconciled unusable output cannot authorize another attempt.
    if error:
        failed = checkpoint.failed(session.task, error)
        if job.result is None:
            job.result, _ = checkpoint.finish(job.meter, failed)
        if job.result != failed:
            raise CaseError(
                "Recovery billed-output failure conflicts with its terminal result"
            )
        return job
    rebuilt = _replay(job)
    if job.result is None and rebuilt is not None:
        job.result, _ = checkpoint.finish(job.meter, rebuilt)
    elif job.result is None and (
        record.get("finishing") or (folder / "result.json").exists()
    ):
        raise CaseError("Incomplete recovery decision cannot be verified")
    return job


def generate(job, provider, pause, journal, started, key):
    if job.meter is None:
        if job.folder.exists():
            job.folder.rmdir()
        record = new_record(job.configuration, job.folder, job.cap)
        job.meter = Meter(job.folder, record, provider, pause=pause)
    else:
        job.meter.provider, job.meter.pause = provider, pause
    if key not in started:
        started[key] = job.meter.record["checkpoint_id"]
        publish(journal, json_bytes(started))
    task = w.Task(job.ticket["question"], job.ticket["cutoff"])
    try:
        result = _run(job, job.meter)
    except (ValidationError, w.ModelContractError, BudgetExhausted) as exc:
        result = checkpoint.failed(task, type(exc).__name__)
    except CaseError:
        reason = checkpoint.billed_output_failure(job.folder, job.meter.record)
        if reason is None:
            raise
        result = checkpoint.failed(task, reason)
    job.result, _ = checkpoint.finish(job.meter, result)
