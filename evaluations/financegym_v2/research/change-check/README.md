# Can a real number support the wrong statement?

**Yes.** Before the fix, ThesisTape accepted a 25-basis-point cut when the cited article described an increase. A paragraph about a company's product and service revenue could swap the two growth rates and still pass. Both numbers appeared in the citation. The previous direction check only ran when the sentence group contained one source number.

On 13 December we tested these faults by **deliberately editing the prose or moving a value between two measures**. We kept the cited sources, quotations and cutoffs fixed. Eleven controls came from stored development drafts and four were written for this check using dated statistical tables. No one generated fresh reports or changed a submitted answer. The errors below are diagnostic edits, not an estimate of the live error rate.

| Check | Before (a9be6a7) | Revised |
|---|---:|---:|
| Accurate controls accepted | 15/15 | 15/15 |
| Direction reversals blocked | 0/13 | 13/13 |
| Comparison period changes blocked | 0/11 | 11/11 |
| Wrong series blocked | 0/16 | 16/16 |
| Drafts and compiled claims replayed | 59 and 662 | 59 and 662 |

The 16 series changes covered product and service revenue (4), public and private payrolls (2), margins (2), and values versus volumes (8). The [replay](../../evaluator/change_replay.py) counts a rejection only for the specific comparison check. A broken citation, missing file or other exception aborts the test. The first implementation missed one of the margin swaps. Separating the two clauses fixed it. These examples informed the implementation and are unsuitable for an independent performance claim.

## What the checker can establish

The [compiler](../../change_binding.py) considers a figure in its local clause and the exact location of its supporting quote. When the same value occurs twice, the measure, direction and comparison period must fit together at one plausible occurrence. The checker rejects explicit contradictions. Unlabelled tables, causal interpretation, dates outside those comparisons and forecasts still need review.

A separate control covers negative percentages in verified Stats NZ retail tables. If an author writes that sales volumes fell by 1.4% and the quote identifies a volume change of −1.4%, the compiler renders the signed change. It preserves the actual citation. A positive verb, different measure or unrelated row cannot supply the missing sign. [Tests](../../../../tests/test_financegym_change_binding.py) also cover 24 combinations with equal amounts, 72 altered variants, short quotes and a reviewer marking an answer direct despite a conflicting claim.

The hash across all 59 rendered memo, claim, citation and issue records was identical before and after the repair. It was `9f474e4118d06b2ede5844288cf0e9cf989c51809302dd6455f1ad38cc8b6b82`. No old decision changes. The [paid comparison](../paired-check/README.md) remains at two releases out of four.

## Reproduction

Run in the pinned Python environment, with the project's offline guard enabled. Only the second command requires operator-held original materials. It verifies the saved drafts and workbooks first. The evaluator reads the private record without sending it anywhere.

```sh
python -B -m unittest tests.test_financegym_change_binding
python -B -m evaluations.financegym_v2.evaluator.change_replay runs/dec13-pair/drafts.json runs/repair21 runs/dec13-pair/verification/public-nz
```

The baseline used the same evaluator loaded against a separate local checkout of a9be6a7. The candidate workflow fingerprint was `fdc4a01f28a6b4e4efe688f511e9bb5c09475a070302bab8d433e089b19d3223`. Both 400-row engineering replays matched the [previous results](../sec-handoff/results.json) byte for byte at the individual question level. No independent grade or new spending authority follows.
