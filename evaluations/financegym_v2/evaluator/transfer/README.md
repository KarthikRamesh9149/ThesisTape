# Prospective transfer comparison

Three historical questions test whether the single and team workflows answer a new financial question and make a falsifiable forecast from the same source. Each pair receives one original publisher PDF. This controls evidence availability and leaves the choice of relevant pages to the workflow. Open-web discovery requires a separate experiment.

| Case | Forecast date | Evidence available to both arms | Later check |
| --- | --- | --- | --- |
| Delta Air Lines | 12 July 2024 | June-quarter financial results | September-quarter adjusted operating margin relative to July guidance |
| US consumer prices | 13 June 2024 | BLS May CPI release | June monthly core CPI change relative to May |
| Canadian retail | 25 May 2024 | Statistics Canada March retail release | Sign of the first published April current-dollar sales change |

The cases were selected for an unambiguous printed publication date, accessible original PDF, identifiable comparator and later public outcome. All three cutoffs precede the earliest official FinanceGym cutoff of 31 December 2024 in the frozen 400-question file. These cases are outside that set. They were chosen by a researcher who could see historical outcomes. The historical events can also predate a model’s training cutoff. Three paired comparisons cannot establish an official benchmark score or future leaderboard rank.

## Reproduce

From the repository root, use the project Python environment. The fetch command downloads six public PDFs into separate agent and evaluator caches. Verification and preparation run offline.

```sh
.venv/bin/python -m evaluations.financegym_v2.evaluator.transfer_study fetch
.venv/bin/python -m evaluations.financegym_v2.evaluator.transfer_study verify
.venv/bin/python -m evaluations.financegym_v2.evaluator.transfer_study prepare
```

The plan contains the frozen registration and six assignments with a combined $1.50 maximum. A separately authorized operator can use the printed registration with the launch command. The checkout, grader and freeze must match. The shared test-spend guard also checks earlier experimental charges and unresolved reservations.

```sh
.venv/bin/python -m evaluations.financegym_v2.evaluator.transfer_study funded-run --registration REGISTRATION_FROM_PREPARE --authorized-usd 1.50
```

## Blind evaluation

Generate the packet only after all six terminal decisions have receipts. Give the grader only the reader directory. Preserve the original blank sheet and edit a copy. Use 0, 0.5 or 1 for each of the four factual and three forecast-process items. Every positive mark and every directional call needs a verbatim excerpt from the report. Missing reports score zero. Freeze the reader’s recorded direction before comparing it with what later happened.

```sh
.venv/bin/python -m evaluations.financegym_v2.evaluator.transfer_grade prepare runs/financegym-v2/nov26/transfer-blind
.venv/bin/python -m evaluations.financegym_v2.evaluator.transfer_grade score runs/financegym-v2/nov26/transfer-blind --graded-sheet PATH_TO_COMPLETED_COPY
```

The resulting comparison reports pre-cutoff coverage, forecast reasoning and realized direction separately for each arm. An unexpected shock may invalidate a well-reasoned forecast. The outcome mark records that error without changing the prior reasoning grade. Both arms saw the same edition for each pair. Their shared outcome therefore counts as one event when interpreting results.
