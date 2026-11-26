# Funding a 400-question run

The pooled policy lets the active question spend up to $0.25 while retaining at least $0.15 for each later question. For a future $75 balance shared with a $2 pilot, the registered generation pool is $67.50. The launcher also protects a $5 contingency and an older $0.008229375 reservation. About $0.49 would remain beyond those commitments. At the recorded spend, this scenario needs a cumulative project limit of at least $217.43, rounded up to cents. These are hypothetical funding inputs. Actual credits and lifetime headroom must be confirmed before a paid run. [Funding rehearsal](funding-rehearsal.json) · [$67.50 registration](400-team-registration-shared-75.json)

A separate $70 registration is available if there is enough headroom. A $70 pool requires at least $75.008229375 available before generation while that reservation remains open. Charging the next pilot against the same credits reduces what is available for generation. [Separate $70 registration](400-team-registration.json)

## How the cap works

Before a case starts, the launcher subtracts all earlier settled charges and the floors for every later question from the registered pool. The active ticket receives the smaller of that amount and the registered per-question ceiling. For example, if there are 19 later cases and $3 left, the launcher protects $2.85 and grants the active case $0.15. With $3.10 left it can grant $0.25.

The funding check uses the historical project ledger, V2 test ledger, confirmed credits and the $5 contingency. One process holds the project and batch locks during generation. Within each case, the existing meter reserves the maximum cost of a model call at the frozen rates, validates its receipt and releases unused funds. The next case uses the settled cost. A reservation without a receipt stops subsequent dispatches. On resume or export, the launcher verifies earlier journals in benchmark order and recomputes every issued ticket. The audit records what was spent before the question, the effective case cap and how much was protected for later questions.

## Prepare and replay offline

Use the pinned public question file obtained by the repository's FinanceGym verification workflow. Both commands below run with network access disabled.

```sh
questions=runs/financegym-v2/nov26/benchmark_400_public.jsonl

.venv/bin/python -B -m evaluations.financegym_v2.batch prepare "$questions" \
  --arm team --per-question-usd 0.25 --pool-usd 67.50 --unstarted-floor-usd 0.15 --recover-withheld

.venv/bin/python -B -m evaluations.financegym_v2.batch replay-pilot-budget "$questions" \
  --arm team --per-question-usd 0.25 --pool-usd 67.50 --unstarted-floor-usd 0.15
```

The replay uses the published pilot cost audit. Add `--verify-receipts` in the private checkout to recompute that audit from the eight original assignments before comparing the four team sequences. For flat mode, supply only `--per-question-usd`. The eventual `funded-run` and `export` commands take the same budget options as `prepare`. A change to the policy, case order, or candidate changes its registration.

## What the original receipts show

These four team sequences used fixed source documents. The cost replay places them in the first four positions of the 400-case schedule. The final review was the most expensive point in each sequence when counting money already spent and the reservation needed for that review.

| Registered pilot case | Largest required balance | Settled cost | Observed decision |
| --- | ---: | ---: | --- |
| US advance GDP | $0.1720039 | $0.1516049 | Withheld |
| Berkshire Hathaway | $0.1606984 | $0.1404454 | Withheld |
| Federal Reserve | $0.1727108 | $0.1520563 | Withheld |
| Nintendo | $0.1637927 | $0.1423477 | Complete |

All four recorded sequences fit the pooled scenario. Each exceeded the $0.15 flat cap at the recorded request size. Total settled cost was $0.5864543. This exercise prices all four sequences independently of the release decision. The default batch stops at the first withheld or failed report. With `--recover-withheld` in the registration, it may use the remaining case budget for one localized correction and a fresh independent review of the complete memo. An unaffordable or unsuccessful recovery stops the batch. The remaining 396 cases and production public-web report quality have no score from this experiment.
