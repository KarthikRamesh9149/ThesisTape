# How often did ThesisTape deliver a useful forecast?

**15 December 2026 · Hold the paid benchmark.** [FinanceGym](https://financegym.github.io/#leaderboard) gave the [original submission](../../../financegym/evaluation.md) **15.9 overall**, 23.0 on historical evidence and 4.7 on forward analysis. The new development comparisons investigate missing answers. FinanceGym has not graded V2.

[Every assignment](development.csv) · [Replay the measurements](development.py) · [Previous comparison](confirmation.md)

## Decision

**Missed reports drove the shortfall.** Across the 40 planned events, the V1 comparison delivered 39 reports and called 23 outcomes correctly. Successive V2 revisions delivered 11 and called nine correctly. These totals span multiple revisions. Each round below shows the performance of one frozen system.

- On the **11 events where both delivered**, V2 called nine correctly and V1 called eight. On that subset, the readers gave V2 an average of 13.23/16 for history and 10.77/12 for outlook. V1 earned 8.77/16 and 8.41/12 on those same events. This subset excludes every V2 failure.
- On the **29 events where V2 produced no report**, V1 called 15 correctly. With every attempted event included, V2's one additional correct call on shared releases became a deficit of 14.
- On **eight open-ended 2025 questions** in round 23, V2 returned nothing and V1 delivered seven reports. Each of those seven had a major omission in the separate citation audit.

**The last eight planned events used the same research code and settings.** Only the accounting records changed between rounds 24 and 25. V2 delivered 1/8 and called 1/8 outcomes correctly, against 8/8 and 4/8 for V1. V2 averaged 1.75/16 on history and 1.38/12 on outlook, counting every miss. Seven reports still had omissions after review and correction. On four of them, the remaining allowance could not cover a separate recovery attempt and independent review. The eight attempts averaged USD 0.2690, which scales to USD 107.61 for 400 before allowing for a different task mix.

**Supplementary test.** After the planned study, we tested two more questions about companies’ guidance and operating volumes. V2 delivered 0/2 and called 0/2 outcomes correctly. V1 delivered 2/2 and called 0/2 correctly. This exploratory comparison stands alone. The D.R. Horton report lacked cumulative closings and the order backlog. The Freeport-McMoRan report lacked a verified reconciliation of annual and quarterly sales. Neither involved the same unchanged volume guidance layout as First Solar.

## All attempts

Both arms received the same question and cutoff on an event. Each built its own evidence packet. Complete and qualified releases count as delivered. Every withheld or failed attempt gets zero on all dimensions. A forecast counts as correct only if both readers found the same direction against the declared comparator and it matched the outcome. An ambiguous or absent call is a miss.

| Round and revision | Arm | Delivered | History /16 | Outlook /12 | Correct | Major gaps¹ | USD spent | USD for 400² |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 20 · `ca48b5a` | V1 | 8/8 | 9.31 | 8.94 | 5/8 | 6 | 1.453776 | 72.69 |
| 20 · `ca48b5a` | V2 | 4/8 | 6.81 | 5.75 | 4/8 | 1 | 2.5419418 | 127.10 |
| 21 · `3920697` | V1 | 8/8 | 5.44 | 7.94 | 7/8 | 7 | 1.217536 | 60.88 |
| 21 · `3920697` | V2 | 3/8 | 4.50 | 3.94 | 2/8 | 2 | 2.5362981 | 126.81 |
| 22 · `243c11f` | V1 | 8/8 | 7.06 | 7.25 | 5/8 | 7 | 1.460864 | 73.04 |
| 22 · `243c11f` | V2 | 3/8 | 5.12 | 3.75 | 2/8 | 1 | 2.3312737 | 116.56 |
| 23 · `d75523d` | V1 | 7/8 | 5.00 | 3.75 | 2/8 | 7 | 1.509048 | 75.45 |
| 23 · `d75523d` | V2 | 0/8 | 0.00 | 0.00 | 0/8 | 0 | 2.9918544 | 149.59 |
| 24 · `b8bd352` | V1 | 4/4 | 8.62 | 6.75 | 2/4 | 2 | 0.694448 | 69.44 |
| 24 · `b8bd352` | V2 | 1/4 | 3.50 | 2.75 | 1/4 | 0 | 0.9785172 | 97.85 |
| 25 · `47ffa6e` | V1 | 4/4 | 5.88 | 7.62 | 2/4 | 3 | 0.605664 | 60.57 |
| 25 · `47ffa6e` | V2 | 0/4 | 0.00 | 0.00 | 0/4 | 0 | 1.1736339 | 117.36 |
| 26 · `0cd3339` | V1 | 2/2 | 6.25 | 5.00 | 0/2 | 2 | 0.430176 | 86.04 |
| 26 · `0cd3339` | V2 | 0/2 | 0.00 | 0.00 | 0/2 | 0 | 0.5224532 | 104.49 |

¹ The separate citation audit's count of released reports with a major omission. Missing reports already count as zero. The two scoring readers can flag other problems independently.

² The observed mean cost, including failures and corrections, multiplied by 400. Each round is small and was chosen to probe difficult cases. Even estimates under USD 100 can exceed that limit if retries cluster. The replay also rotates each observed sequence of charges and peak reservations across 400 slots, including money set aside for review, protecting USD 0.20 for each later question. The calculation spends nothing.

## Where V2 spent its money

Across the planned and supplementary rounds, V2 attempts cost USD 13.0760. Of that, **USD 10.5576 (81%) went to questions with no released report**. The other USD 7.3715 of the development spend paid for the V1 comparisons.

| Stage | Estimated USD |
| --- | ---: |
| Planning, evidence selection and calculation inputs | 0.1051 |
| Forecast | 2.1209 |
| Writing and in-run corrections | 2.7356 |
| Independent review and rechecks inside the first attempt | 6.0820 |
| Separate recovery attempts, including their review | 2.0324 |

Each charge belongs to one row. The review prompts reused identical public evidence within a case when possible. All amounts already reflect the measured cache reads and writes. In rounds 20–23, the system started recovery 23 times. It made paid calls in 22 of them and released one additional report. The recovery writer worked from existing evidence.

## Why reports were withheld

In all 29 missing V2 reports from the planned comparison, the system’s own reviewer marked at least one item as directly answered. In 23 it identified an omitted question part or a missing item. In six it marked an unsupported claim or an incorrect item. These counts overlap. They describe the last review of the primary attempt, before any separate recovery attempt. They do not prove the other claims were correct.

The most promising next experiment is to keep the well-supported sections fixed while the system works on the failed sections. If the source is missing, search for the specific table or passage. If the evidence is already in the packet, use the same allowance to reconcile the figures or compare the competing explanations. Verify the complete report again before release. Test this policy against both alternatives at equal cost on new events. Record delivery and errors on all attempts.

## What failed and what changed

- **Round 20.** All four V2 releases called the direction correctly, but four more reports never reached the reader. The first fixes gave the researcher a second look at unused dated passages, repaired citation markup without rewriting claims and checked the sales effect of changing average spend per visit.
- **Round 21.** Some period labels were mistaken for quantities. Other failures included treating two ways of quoting a bid per share as incompatible units. The corrected calculation on the saved Macy’s evidence gives a 14.29% increase from $21 to $24. The retrieval changes check publication dates, column headings and original statistical releases before accepting a table.
- **Round 22.** A full-year label next to “quarter” could erase a legitimate source search. In a separate diagnostic, the repaired search found six contemporaneous passages on New Zealand GDP. One optional evidence selection reached its 512-token limit. The incomplete selection was discarded. The limit was raised to 1,024 for later cases.
- **Round 23.** All eight V2 reports were withheld. Missing transaction records, statement units and unsupported rankings mattered. A corrected SEC search read 24 Form 4 filings. Using the named person and transaction date, it isolated nine relevant rows for one event and eight for another. The statement reader now requires the quoted row, currency and scale. The takeover calculation on the saved source separates $30.43 of share-linked value from the $56.88 total. These diagnostic checks did not generate or regrade reports.
- **Rounds 24–25.** On [First Solar’s quarterly release](https://www.sec.gov/Archives/edgar/data/1274494/000162828024019623/ex991pressreleaseq1-2024.htm), the extractor returned the heading and dropped the adjacent annual guidance table. The new reader binds the year to the prior and current columns. Offline replay recovered an unchanged volume range of 15.6–16.3 GW. At a constant annual pace equal to the range midpoint, 78.3 ÷ ((15.6 + 16.3) ÷ 2) gives about 4.91 years. This estimates how long the backlog would cover sales at that pace. Actual delivery dates can differ. The original paid attempt stays at zero. In the housing and trade tests, the writer lacked the initial monthly readings needed to support the comparison.

## How to read the evidence

These were retrospective development events. AI assistants selected balanced positive and negative outcomes using public sources. Topics, evaluation evidence and outcomes were fixed before generation. The research system saw the question and cutoff. The evaluation columns in the CSV, including `event_definition`, `resolution`, `actual` and `sources`, are for scoring only. The cited resolution sources can be later than the cutoff. The prompts and dated retrieval tools excluded those scoring files.

The comparison arm used the original general single-Astra profile with a USD 0.30 maximum. It does not recreate every route from the official submission. V2 used Luna for planning and evidence, Astra 6.3 for forecasts and review, Sol 6.2 for writing and corrections, and Python for checks. Its maximum was USD 0.65 through round 23, USD 0.46 for rounds 24–25 and USD 0.42 for the supplementary round. In the first 40 cases, the peak amount needed through the initial review, including protected funds, fitted USD 0.42 in 39 cases. A per-case cap limits what can be attempted. It does not measure actual spend. These limits include retries. The comparison measures the complete workflows at their respective costs.

Two AI readers assessed anonymous releases in different orders without later outcomes. Four historical and three forward-looking criteria each earned 0–4 points. The readers also rated reconciliation, consequences and forecast diagnostics. They agreed exactly on 409 of 520 paired marks. A separate AI audit checked 274 cited source entries and 672 supporting quotations. Reviewers can share biases. The scores cannot be translated into FinanceGym points, and a correct call alone does not demonstrate foresight.

The offline replay checked 1,942 recorded passage dates. None fell after the relevant cutoff. This check cannot exclude knowledge from a model’s training. The factual auditor and both scoring readers found no material factual error in the 11 V2 releases. The auditor flagged major gaps in four of them. One assignment included an incomplete generation. The cost calculation includes all 559 receipts.

## Before committing to 400 questions

Keep the full run on hold until the workflow delivers every answer on repeated fresh comparisons, averages at least 12/16 on history and 9/12 on outlook with failures included, and consistently beats the control on correct forecasts. Require zero post-cutoff evidence, no material factual errors or omissions and a credible path to USD 0.25 per assignment including retries. The comparisons did not meet those conditions.

## Offline check on the benchmark archive

The [rehearsal](../../evaluator/rehearsal.py) replayed archived evidence and used deliberately empty draft responses. All 400 questions reached the writer and review stages. The extra evidence selector ran on 335 questions. The scheduler resumed after ten forced reloads, and the export check rejected missing, duplicate, reordered and partial results. The rehearsal made zero model calls. It tests routing and file integrity only. It cannot establish report quality or an official score.

## Cost and reproduction

Receipt-based estimated spend was **USD 20.4474843 of USD 20.95**. USD 0.5025157 remains, below the maximum commitment for one more comparison. Historical unresolved requests remain reserved separately inside the original development allowance. The future USD 100 benchmark budget was untouched.

Run from the repository root using the Python standard library.

```sh
python3 -B evaluations/financegym_v2/research/paired-confirmation/development.py
python3 -B -m unittest tests.test_financegym_development_study
```

The script checks the exported file hash, question pairs, scores, outcome URL format, charge totals, per-case caps and failure accounting. It reproduces the summaries from exported measurements. The `primary_` columns describe internal reviewer findings. The `committed_peak_usd` column includes the allowance held for a later review, which can be larger than the cost of calls dispatched. The private receipts, raw reports and original web captures stay outside the repository. Reproducing a provider response or an independent grade requires those original records.
