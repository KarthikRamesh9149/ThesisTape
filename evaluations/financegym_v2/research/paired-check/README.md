# Two-event development comparison · 13 December 2026

**Hold further paid testing.** Only two of four attempts produced a report, and only one met the original usefulness rule on developer review. Both released forecasts matched a simple baseline. A human can now grade the frozen work anonymously. No claim about a leaderboard score follows from this exercise.

## What ran

The paid candidate was `5a7602cf0aafd6eb19270355365434bc82ba4fc1`. The [original questions and decision rules](../repair21/validation.md#the-next-sequence) were used under a new single-use development registration. Its SHA-256 is `8ed370cca4b8dd05cc98cd38c2792c6156b187e9cc6f30f8d6657d51954d0978`. The earlier [closed window](../repair21/closed.json) stayed closed. This comparison ran before external review, with a one-time exception for the old billing stop. Neither exception nor balance carries forward.

Single used Sol throughout. Adaptive used Luna for planning and evidence work and Sol for the forecast, writing and review. The routes searched separately against identical question cutoffs. Order alternated by event. This compares complete workflows. It cannot isolate the effect of routing from the model mix or search results.

| Assignment in order | Release | Generations | Estimated USD | Elapsed seconds | History /16 | Outlook argument /12 |
|---|---|---:|---:|---:|---:|---:|
| Cisco, single | Withheld | 6 | 0.1435720 | 302 | 0 | 0 |
| Cisco, adaptive | Complete | 8 | 0.1336864 | 255 | 13 | 11 |
| New Zealand, adaptive | Qualified | 7 | 0.1301035 | 258 | 11 | 10 |
| New Zealand, single | Withheld | 6 | 0.1213400 | 222 | 0 | 0 |

All four paid records replayed on the frozen implementation. No replacements. The two accepted exports were 11,849 and 11,411 characters. The [operations record](operations.json) separates research, writing, review and correction costs. The [redacted receipts](receipts.json) contain token usage and one-way response digests. They omit raw provider identifiers, account information, messages and credentials.

The developer scored anonymous copies before looking up outcomes, with prior knowledge of the design. The locked mark digest was `a6d5658132db6f33edc6e893b921ed9e2ec9bfd6e7e5baa8c89c6e4de9f9dc6c`. No external grades have been received. Missing submissions score zero. The original floors are 12/16 and 9/12 with no material error. Cisco met them. On the separate ten-item diagnostic the released reports scored 19/24 and 14/16 for Cisco, 15/24 and 12/16 for New Zealand. The stricter decision also requires four complete and useful releases. That requirement failed before any comparison of costs per useful report.

## What the reports got right and missed

**Cisco, 19 May 2023.** Adaptive explained how filling existing orders can lift sales while new orders shrink. It compared product and service revenue and gave a checkable outlook. The analysis did little to explain what supply relief would do to margins. Single lost its base case when the author converted a relative quarter to an unsourced quarter label.

**New Zealand, 25 May 2023.** Adaptive explained why borrowers would feel higher interest rates with a lag. It lacked direct support for the comparison of household demand and inflation. Single used a specific meeting day that the cited text did not establish. Its earlier archived statement was from a different decision.

**Outcomes, for evaluation only.** Cisco's [next quarterly release](https://investor.cisco.com/news/news-details/2023/CISCO-REPORTS-FOURTH-QUARTER-AND-FISCAL-YEAR-2023-EARNINGS/default.aspx) showed revenue up 16% year over year. The [next New Zealand decision](https://www.rbnz.govt.nz/news-and-events/news/2023/07/official-cash-rate-remains-on-hold) left the rate at 5.50%. Both predictions were directionally correct, as were both predeclared rules, continuing the sign of growth and keeping rates unchanged. There were two independent events, two usable directions and two absent reports. These later sources were excluded from generation and the reader packet.

## What changed after the paid test

The revised workflow fingerprint is `a0f03c90d628df4323342147e9da1df752e3c1afbb611ccc7b3e2444cde98820`. All work below used zero model calls.

* [Period validation](../../question_horizon.py) can preserve a uniquely determined relative forecast horizon and remove an unsupported day from a month-specific policy decision. It never promotes an archive timestamp to a fact. [Regression tests](../../../../tests/test_financegym_horizon_binding.py) cover conflicting quarters, deadlines, units, dates and amounts.
* Across eight original and revised draft snapshots, 87 previously compiled claim occurrences survived and 12 more compiled. All eight fit the reader limit. Both released final texts stayed identical. The withheld attempts remain failures. Changed drafts require new review. In 51 older drafts the V2.1 totals stayed at 563 claim occurrences and 25 accepted forecast pairs.
* In a separate replay that pooled searches only within each original attempt, seven navigation or scheduling excerpts dropped to zero across the two New Zealand top-16 selections. Cisco's two lists stayed identical. The original adaptive pool still lacked measured spending. [Search changes](../../../../tests/test_financegym_economic_evidence.py) preserve delivery information when requested and can focus one existing search on a missing comparator.
* The Reserve Bank's [May decision](https://www.rbnz.govt.nz/news-and-events/news/2023/05/official-cash-rate-set-to-remain-restrictive) describes weakening durable spending. Direct calendar and PDF requests returned HTTP 403. The [Stats NZ reader](../../stats_nz.py) retrieved four original [workbooks](official-workbooks.json) across two quarters. All four passed on publication day and failed one day earlier. It binds the workbook's publication line, local modification date, file hash, series, reference quarter, row and column. It skips unfamiliar layouts. The second quarter tested was a development check on the same series.
* At the May cutoff [retail volumes](https://www.stats.govt.nz/information-releases/retail-trade-survey-march-2023-quarter/) were down 1.4% quarter over quarter, seasonally adjusted, while [all-groups CPI](https://www.stats.govt.nz/information-releases/consumers-price-index-march-2023-quarter/) rose 1.2% quarter over quarter and 6.7% year over year. These measures support weaker goods demand alongside persistent inflation. Retail is only one part of household consumption. In an offline test with saved needs, first-search evidence and fixed intermediate replies, both routes' actual writer prompts contained both table extracts and citation targets. The test stopped before generation. Correct use and retention after review remain unmeasured.

## Spending and decision

The 27 generation receipts imply **$0.5287019** using recorded rates. This is a token-derived estimate. There are zero new unresolved charges. Each attempt stayed below $0.32. The $1.28 sublimit closed with $0.7512981 retired. Of the $10 outer maximum, $9.4712981 went unused. Those amounts overlap. No authority remains. The [accounting checks](../../comparison_spend.py) retain the older $0.008229375 and $0.001302125 reservations. Cumulative recorded usage is $146.8792930, or $146.8888245 including those holds. No live credit balance is inferred.

Adaptive cost $0.2637899 and single $0.2649120 across the two events. Repeating the mean adaptive cost 400 times gives $52.76 before additional recoveries, validation costs and reserves. Two observations cannot establish affordability. The earlier [cost stress tests](../repair21/validation.md#accounting) and stop conditions still apply.

### Update to the [17 readiness checks](../repair21/README.md#all-17-readiness-gates)

| Checks | Evidence and remaining dependency |
|---|---|
| 1–3 · Format, questions, dates | The 400-row rehearsal rejected all four damaged exports. Input coverage checks still pass. Four new workbook boundary checks pass. Broader live date and answer audits remain open. |
| 4–6 · Evidence, history, outlook | Supplied-source transfer remains 36/36 and 72/72. The added evidence reached both writer prompts. One thin historical comparison, two missing reports and no forecast advantage leave quality unproven. |
| 7–10 · Arithmetic, citations, review, retention | Signed numeric checks passed on both packet reconstructions. Both released texts survived. No independent semantic marks, margin repair or new release decision has been established. |
| 11–13 · Delivery, cost, recovery | Delivery failed at 2/4. All new attempts reconcile. The earlier billing evidence is incomplete. No cost or delivery guarantee. |
| 14–17 · Rehearsal, generalisation, export, engineering | Offline rehearsal reached 398 writer handoffs, ten reloads and zero provider calls. All 400 original outputs replayed. A clean independent test and subsequent export verification are still separate steps. |

**Next, $0.** Have an independent reader assess the anonymous reports, preserve unavailable rows and reconcile the ten historical requests. Review the prior 30-assignment packet separately. Do not share this outcome analysis with a blind reader. If funding is later approved, use a new, separately registered development comparison on fresh events with the same $1.28 maximum and stop on the first safety or cost violation. Require four complete and useful reports or return to development. Never repeat the same events as unseen tests.

**Hold the $2 experiment.** It compares single Sol and the fixed Luna/Sol team. It cannot establish an adaptive advantage. The separate [six-event adaptive screen](../repair21/independent.json) would cost at most $3.84 under its own future approval. Neither screen authorises a paid benchmark or publication. Independent quality, delivery, paired improvement over V1 and affordability gates remain unmet.

### Offline checks

Run from the project root in the pinned Python environment. The first command verifies the shareable cost and operations record. The second additionally requires the private original workbook directory. Neither accesses a provider.

```sh
python -m evaluations.financegym_v2.evaluator.paired_development
python -m evaluations.financegym_v2.evaluator.paired_development --workbooks runs/dec13-pair/verification/public-nz
python -m unittest tests.test_financegym_comparison_spend tests.test_financegym_economic_evidence tests.test_financegym_horizon_binding tests.test_financegym_stats_nz
```
