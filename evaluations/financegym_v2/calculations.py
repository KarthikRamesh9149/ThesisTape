"""Multi-period financial calculations with source-linked operands and requested display precision."""

import re
from decimal import ROUND_HALF_UP, Decimal, localcontext
from types import SimpleNamespace
from typing import Literal

from pydantic import Field

from scripts import verified_arithmetic
from scripts.baseline_evidence import StrictOutput


class Mean(StrictOutput):
    operator: Literal["mean"]
    metric: str = Field(min_length=2, max_length=75)
    inputs: list[str] = Field(min_length=2, max_length=8)


class Plan(StrictOutput):
    operations: list[verified_arithmetic.Calculation | Mean] = Field(max_length=8)


INSTRUCTIONS = (
    verified_arithmetic.INSTRUCTIONS
    + """ For a multi-year average of a financial ratio, first
compute each period's ratio using its own numerator and denominator. Then request mean with the distinct
earlier C identifiers in inputs. Use the same unit for every period. The calculator counts the periods."""
)


def evaluate(op, opened, calculated, rule):
    if not isinstance(op, Mean):
        return verified_arithmetic.checked_operation(op, opened, calculated, rule)
    if len(set(op.inputs)) != len(op.inputs) or any(
        i not in calculated for i in op.inputs
    ):
        raise ValueError("Mean needs distinct earlier checked results")
    inputs = [calculated[i] for i in op.inputs]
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


def compile_plan(operations, passages, rule):
    first_mean = next(
        (n for n, op in enumerate(operations) if isinstance(op, Mean)), len(operations)
    )
    values, errors = verified_arithmetic.compile_plan(
        operations[:first_mean], passages, rule, normalize_labels=True
    )
    if first_mean == len(operations):
        return values, errors
    opened = {key: SimpleNamespace(text=p["text"]) for key, p in passages.items()}
    with localcontext() as ctx:
        ctx.prec = 28
        for i, op in enumerate(operations[first_mean:], first_mean + 1):
            key = f"C{i}"
            if re.search(r"\d", op.metric) or not re.fullmatch(
                r"[\w /%.$¥€£()–−-]+", op.metric
            ):
                op = op.model_copy(
                    update={"metric": op.operator.replace("_", " ").capitalize()}
                )
            try:
                values[key] = evaluate(op, opened, values, rule)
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
        return values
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
