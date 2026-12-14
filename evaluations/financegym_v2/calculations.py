"""Multi-period financial calculations with source-linked operands and requested display precision."""

import re
from decimal import ROUND_HALF_UP, Decimal, localcontext
from types import SimpleNamespace
from typing import Literal

from pydantic import Field

from scripts import verified_arithmetic
from scripts.baseline_evidence import StrictOutput

from . import operand_units, publisher_search


def cpi_repeat_scenario(question, cutoff, evidence):
    """Test one explicit assumption using only the two published unadjusted CPI-U levels."""
    ids = publisher_search.cpi_rollover_evidence(question, cutoff, evidence)
    if not ids:
        return {}

    def extract(key):
        passage = evidence[ids[key]]
        return passage["text"] if isinstance(passage, dict) else passage.text

    current, base = extract("current"), extract("comparison")

    def level(text):
        return Decimal(re.search(r"index level of (\d+\.\d{3}) ", text)[1])

    def rate(text):
        if "was unchanged" in text:
            return Decimal(0)
        change = re.search(
            r"(increased|decreased|rose|fell|declined) (\d+\.\d) percent", text
        )
        return Decimal(change[2]) * (1 if change[1] in {"rose", "increased"} else -1)

    annual, monthly = current.split("For the month,")
    prior, change = rate(annual), rate(monthly)
    numerator, denominator = level(current), level(base)
    if min(numerator, denominator) <= 0 or change <= -100:
        return {}
    # Include both half-tick endpoints. A tie is ruled out only when even the
    # conservative envelope stays strictly beyond the rounding boundary.
    with localcontext() as ctx:
        ctx.prec = 36
        half_tick = Decimal("0.05")

        def annual_rate(monthly_pct):
            return (numerator * (100 + monthly_pct) - 100 * denominator) / denominator

        implied = annual_rate(change)
        low, high = annual_rate(change - half_tick), annual_rate(change + half_tick)
        step = Decimal("0.1")
        printed = implied.quantize(step, rounding=ROUND_HALF_UP)
        outcome = (
            "higher"
            if low > prior + half_tick
            else "lower"
            if high < prior - half_tick
            else "rounding-sensitive"
        )
        return {
            "source_ids": ids,
            "formula": "100 * (current index * (1 + scenario monthly percent / 100) / comparison index - 1)",
            "assumption": "Hypothetical repeat of the latest published unadjusted monthly percent. This is not a forecast.",
            "current_index": str(numerator),
            "comparison_index": str(denominator),
            "previous_annual_pct": str(prior),
            "assumed_monthly_pct": str(change),
            "illustrative_annual_pct": str(printed),
            "annual_pct_bounds_at_half_tick": [str(low), str(high)],
            "versus_previous_annual_over_whole_interval": outcome,
        }


class Mean(StrictOutput):
    operator: Literal["mean"]
    metric: str = Field(min_length=2, max_length=75)
    inputs: list[str] = Field(min_length=2, max_length=8)


class Magnitude(StrictOutput):
    """Convert a signed cash flow or change to the explicitly requested absolute amount."""

    operator: Literal["absolute"]
    metric: str = Field(min_length=2, max_length=75)
    unit: str = Field(min_length=1, max_length=40)
    left: str
    right: None


class Plan(StrictOutput):
    operations: list[verified_arithmetic.Calculation | Mean | Magnitude] = Field(
        max_length=8
    )


INSTRUCTIONS = (
    verified_arithmetic.INSTRUCTIONS
    + """ For an offset question compute both changes on the same period basis in dollars, then the uncovered difference and share offset when meaningful. Prefer the original table to rounded media figures. Use the quarter columns instead of the year-to-date columns for a single quarter. For a multi-year average of a financial ratio, first
compute each period's ratio using its own numerator and denominator. Then request mean with the distinct
earlier C identifiers in inputs. Use the same unit for every period. The calculator counts the periods. For an explicitly requested magnitude (such as cash dividends paid from a signed cash flow), use absolute with one sourced left operand and null right; preserve the original sign otherwise.
If a period's sales are missing, a profit amount and its own explicitly paired margin in the same passage can imply estimated sales. Use divide with the printed amount on the left and the printed percent number on the right. Subtract the resulting C from each applicable annual sales boundary to estimate remaining sales. Keep rounded inputs approximate.
For a residual contribution subtract the component change directly from the total change. A change reported as an amount is already an operand. Never subtract a zero placeholder or multiply by an invented one to copy it. Subtract it directly using its own passage ID, currency and printed scale. Do not manufacture a period by adding the same quarter across different years. Compare that gross residual to the relevant net change with ratio_percent, and measure offsets separately. Use bare printed numerals and 'million dollars' for generic dollar results. The calculator converts verified scales and percent factors. Never invent a conversion operand."""
)


def volume_plan(question, passages, cutoff):
    """Decompose higher volume against lower unit revenue at prior-year prices."""
    from .issuer_events import volume_cells, volume_question

    if not volume_question(question) or not re.search(
        r"\b(?:lost|offset|absorbed|eroded|gave back)\b", question, re.IGNORECASE
    ):
        return None
    matches = [
        (k, cells)
        for k, p in passages.items()
        if p.get("available")
        and p["available"] <= cutoff
        and (cells := volume_cells(p, question))
    ]
    if len(matches) != 1:
        return None
    pid, cells = matches[0]
    current, prior, sales, previous, price, base = (
        int(n.replace(",", "")) for n in cells[1:]
    )
    if not (current > prior and base > price) or len(set(cells[1:])) != 6:
        return None
    # Volumes in thousands and dollars per unit are rounded independently.
    if any(
        2 * abs(n * rate - 1000 * revenue) > 1001 + n + rate
        for n, rate, revenue in ((current, price, sales), (prior, base, previous))
    ):
        return None
    v, v0, r, r0, p, p0 = (pid + ":" + n for n in cells[1:])
    return Plan(
        operations=[
            verified_arithmetic.Calculation(
                metric=label, operator=operator, left=left, right=right, unit=output
            )
            for label, operator, left, right, output in (
                ("Additional volume", "subtract", v, v0, "thousand units"),
                (
                    "Approximate volume benefit at prior unit revenue",
                    "multiply",
                    "C1",
                    p0,
                    "million dollars",
                ),
                (
                    "Reduction in revenue per unit",
                    "subtract",
                    p0,
                    p,
                    "dollars per unit",
                ),
                (
                    "Approximate unit revenue offset on current volume",
                    "multiply",
                    "C3",
                    v,
                    "million dollars",
                ),
                (
                    "Approximate share of volume benefit absorbed",
                    "ratio_percent",
                    "C4",
                    "C2",
                    "percent",
                ),
                (
                    "Approximate net from rounded operating figures",
                    "subtract",
                    "C2",
                    "C4",
                    "million dollars",
                ),
                ("Change in reported revenue", "subtract", r, r0, "million dollars"),
                ("Reported revenue growth", "change_percent", r, r0, "percent"),
            )
        ]
    )


def retail_spread(op, passages):
    """Convert an explicit monthly movement in words into a signed rate.

    The model supplies the sign. Check both rates against the same official
    edition. A level, price, volume comparison or forecast cannot supply it.
    """
    if (
        op.operator != "subtract"
        or op.unit.casefold() != "percentage points"
        or not re.search(r"\b(?:gap|spread|difference)\b", op.metric, re.IGNORECASE)
        or re.search(r"\b(?:volume|real|annual|quarterly)\b", op.metric, re.IGNORECASE)
    ):
        return None
    rates = []
    for spec in (op.left, op.right):
        token = re.fullmatch(
            r"(P[1-9]\d*):([−-]?)([0-9]{1,2}(?:\.[0-9]{1,2})?)%?", spec or ""
        )
        if not token or token[1] not in passages:
            return None
        p = passages[token[1]]
        if (
            p.get("kind") != "publisher_pdf"
            or p.get("publisher") != "Statistics Canada"
            or not re.fullmatch(
                r"https://www150\.statcan\.gc\.ca/n1/daily-quotidien/(\d{6})/dq\1[a-z]-eng\.pdf",
                p.get("edition", ""),
            )
            or not p.get("available")
            or p.get("locator") != "p. 1"
        ):
            return None
        pattern = re.compile(
            rf"\b(?P<series>(?:Core retail|Retail) sales)(?:—which exclude [^—.]{{4,130}}—| )"
            rf"(?P<verb>rose|grew|increased|were up|fell|declined|decreased|were down)(?: by)? {re.escape(token[3])}%(?: to \$[\d.]+ (?:billion|million))?"
            r" in (?P<month>January|February|March|April|May|June|July|August|September|October|November|December)(?=[,.]|$)"
        )
        hits = [
            m
            for m in pattern.finditer(p["text"])
            if not re.search(
                r"\b(?:volume|real|annual|year over year|forecast|expected|not|if)\b[^.!?]{0,90}$",
                p["text"][: m.start()],
                re.IGNORECASE,
            )
        ]
        if len(hits) != 1:
            return None
        m = hits[0]
        negative = m["verb"] in {"fell", "declined", "decreased", "were down"}
        if bool(token[2]) != negative:
            return None
        rates.append(
            (
                token[1],
                m["month"],
                m["series"].startswith("Core"),
                token[3],
                Decimal(token[3]) * (-1 if negative else 1),
                m[0],
            )
        )
    first, second = rates
    row = passages[first[0]]
    if (
        first[1] != second[1]
        or first[2] == second[2]
        or any(
            row[k] != passages[second[0]][k]
            for k in ("available", "edition", "locator")
        )
        or not any(
            re.search(
                rf"\bRetail\s*trade,\s*{first[1]} 20\d\d\b",
                passages[x[0]]["text"],
                re.IGNORECASE,
            )
            for x in rates
        )
    ):
        return None

    def name(r):
        return "core" if r[2] else "total"

    return {
        "label": f"Monthly retail sales growth, {name(first)} less {name(second)}",
        "expression": f"({first[4]}) − ({second[4]})",
        "operator": "subtract",
        "unit": "percentage points",
        "evidence_ids": list(dict.fromkeys(v[0] for v in rates)),
        "value": str(first[4] - second[4]),
        "left": first[0] + ":" + first[3],
        "right": second[0] + ":" + second[3],
        "signed_terms": [[x[0], x[5]] for x in rates],
    }


def evaluate(op, passages, opened, calculated, rule):
    if op.operator == "subtract" and (row := retail_spread(op, passages)):
        return row
    if not isinstance(op, Mean):
        op = operand_units.printed_operands(op, opened, passages)
    if isinstance(op, Magnitude):
        return operand_units.magnitude(op, passages, opened, calculated)
    if not isinstance(op, Mean):
        return operand_units.checked(op, passages, opened, calculated, rule)
    if len(set(op.inputs)) != len(op.inputs) or any(
        i not in calculated for i in op.inputs
    ):
        raise ValueError("Mean needs distinct earlier checked results")
    inputs = [calculated[i] for i in op.inputs]
    if len(
        {(r["operator"], r["expression"], tuple(r["evidence_ids"])) for r in inputs}
    ) != len(inputs):
        raise ValueError("A repeated calculation cannot stand for another period")
    units = {r["unit"] for r in inputs}
    if len(units) != 1:
        raise ValueError("Mean requires inputs in the same unit")
    value = sum(Decimal(r["value"]) for r in inputs) / len(inputs)
    return {
        "operator": "mean",
        "label": op.metric,
        "unit": inputs[0]["unit"],
        "inputs": op.inputs,
        "value": format(value, "f"),
        "expression": "(" + " + ".join(op.inputs) + f") ÷ {len(inputs)}",
        "evidence_ids": sorted({key for r in inputs for key in r["evidence_ids"]}),
    }


def direct_change(op, operations, passages, values, errors):
    """Prove a residual against a *printed* component, never a synthetic zero.

    A malformed identity operation stays invalid and its C number is never
    usable. A downstream request for total change less that component can use
    the change as printed, provided the amounts are independently bound.
    """
    if (
        op.operator != "subtract"
        or op.left not in values
        or values[op.left]["operator"] != "subtract"
        or op.right not in errors
    ):
        return op
    rejected = operations[int(op.right[1:]) - 1]
    if rejected.operator != "subtract" or not re.fullmatch(
        r"P[1-9]\d*:[0-9]+(?:\.[0-9]+)?", rejected.left
    ):
        return op
    pid, amount = rejected.left.split(":")
    if (
        pid not in passages
        or rejected.right != pid + ":0"
        or not re.search(
            r"\b(?:increase|gain|growth|rise|change)\b", rejected.metric, re.IGNORECASE
        )
        or not re.search(
            r"\b(?:exclud\w*|outside|without|other|residual|non[- ])",
            op.metric,
            re.IGNORECASE,
        )
    ):
        return op
    text = passages[pid]["text"]
    # Do not conflate levels, reversals or a reported decrease with a positive
    # contribution. Require an explicit currency change and its unambiguous scale.
    token = re.escape(amount)
    change = rf"(?<![0-9.,(−-])\${token} (thousand|million|billion|trillion)(?:\s*or\s+\d+(?:\.\d+)?\s*%)?\s*increase\b"
    matches = list(re.finditer(change, text, re.IGNORECASE))
    if len(matches) != 1:
        return op
    # Recovery is narrower than accepting an ordinary sourced operand.
    # Require a reported result in this clause, including joined PDF words.
    before = re.split(r"(?<=[.!?;])\s+", text[: matches[0].start()])[-1]
    after = re.split(r"(?<=[.!?;])\s+", text[matches[0].end() :], maxsplit=1)[0]
    if not re.search(
        r"\b(?:(?:posted|recorded|reported|saw|registered|showed|posting|reporting|recording|registering|showing)\s+(?:an?\s+)?|postinga)$",
        before,
        re.IGNORECASE,
    ) or re.search(
        r"\b(?:no|not|never|without|negative|minus|denied|denies|expect\w*|"
        r"could|would|may have|might|will|if|forecast\w*|project\w*|anticipat\w*|"
        r"guidance|target\w*|previous|prior|next|last year)\b|n['’]t\b",
        before + " " + after,
        re.IGNORECASE,
    ):
        return op
    scale = operand_units.unit("$ " + matches[0][1].lower())
    if operand_units.unit(rejected.unit) != scale:
        return op
    return op.model_copy(update={"right": rejected.left})


def compile_plan(operations, passages, rule):
    opened = {key: SimpleNamespace(text=p["text"]) for key, p in passages.items()}
    values, errors = {}, {}
    with localcontext() as ctx:
        ctx.prec = 28
        for i, op in enumerate(operations, 1):
            key = f"C{i}"
            metric = re.sub(
                r"\b(?:FY\s?(?:19|20)\d{2}|[QH][1-4])\b",
                "",
                op.metric,
                flags=re.IGNORECASE,
            )
            metric = " ".join(metric.split()).strip()
            if (
                not metric
                or re.search(r"\d", metric)
                or not re.fullmatch(r"[\w /%.$¥€£()–−-]+", metric)
            ):
                metric = op.operator.replace("_", " ").capitalize()
            elif metric.endswith((" after", " in", " for", " from")):
                metric = metric.rsplit(" ", 1)[0]
            try:
                op = direct_change(op, operations, passages, values, errors)
                values[key] = evaluate(
                    op.model_copy(update={"metric": metric}),
                    passages,
                    opened,
                    values,
                    rule,
                )
                refs = op.inputs if isinstance(op, Mean) else (op.left, op.right)
                if any(values.get(ref, {}).get("assumption") for ref in refs):
                    values[key]["assumption"] = operand_units.DOLLAR_SCENARIO
                    values[key]["label"] = (
                        "Same dollar currency assumed for " + values[key]["label"]
                    )
            except (ValueError, ArithmeticError) as exc:
                errors[key] = str(exc)
    return values, errors


def for_display(question, values):
    places_requested = re.findall(
        r"\bround(?:ed)?(?:\s+(?:the\s+)?(?:answer|result))?\s+to\s+(zero|one|two|three|four|[0-4])\s+decimal places?\b",
        question,
        re.IGNORECASE,
    )
    if (
        len(places_requested) != 1
        or len(re.findall(r"decimal places?", question, re.IGNORECASE)) != 1
    ):
        # Keep the full values for arithmetic and the formula appendix.
        # The narrative should not imply precision beyond reported estimates.
        return {
            k: (
                {
                    **v,
                    "value": str(
                        Decimal(v["value"]).quantize(
                            Decimal("0.1"), rounding=ROUND_HALF_UP
                        )
                    ),
                }
                if v.get("rounded_inputs")
                and v["unit"] in {"million dollars", "percent"}
                else v
            )
            for k, v in values.items()
        }
    places = places_requested[0].casefold()
    n = (
        int(places)
        if places.isdigit()
        else ("zero", "one", "two", "three", "four").index(places)
    )
    # All dependent operations retain full precision; only the prose substitutes the
    # rounded value requested by the analyst. Preserve the original formulas for audit.
    with localcontext() as ctx:
        ctx.prec = 80
        unit = Decimal(1).scaleb(-n)
        return {
            k: {
                **r,
                "value": str(
                    Decimal(r["value"]).quantize(unit, rounding=ROUND_HALF_UP)
                ),
            }
            for k, r in values.items()
        }


def dependencies(used, calculations):
    needed = set(used)
    for k, r in reversed(calculations.items()):
        if k in needed:
            needed.update(
                i
                for i in r.get("inputs", (r.get("left"), r.get("right")))
                if i in calculations
            )
    return [k for k in calculations if k in needed]
