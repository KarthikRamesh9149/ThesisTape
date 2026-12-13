# Housing and airline research test

**The test did not support a 400-question launch.** One of four assignments produced a report. It correctly anticipated the direction of housing starts and missed the central historical comparison. The adaptive route delivered one of two attempts. Neither adaptive report met the original usefulness rule.

This closes the two remaining event pairs from development wave B on candidate `ecaa26f399b550a81e06321e385538e9a7c86fb4`. The [registration](registration.json) fixes the prompts by hash, dated questions, rates, order and criteria. Single used Sol. Adaptive used Luna for planning and evidence work, with Sol for specialist analysis, writing and review. Each started with its own empty history. Neither was given an answer or a source. The earlier [Cisco and New Zealand comparison](../paired-check/README.md) used a different version.

| In execution order | Final status | Calls | Estimated USD | Peak USD including reservations | Historical /16 | Outlook /12 |
|---|---|---:|---:|---:|---:|---:|
| US housing, single | Withheld | 6 | 0.161202 | 0.177744 | 0 | 0 |
| US housing, adaptive | Qualified | 7 | 0.1450974 | 0.1662459 | 9 | 9 |
| Delta, adaptive | Withheld | 7 | 0.1473222 | 0.1674627 | 0 | 0 |
| Delta, single | Interrupted in archive retrieval | 2 | 0.022280 | 0.035388 | 0 | 0 |

The [operations record](operations.json) includes search counts, timing and per-stage costs. The adaptive housing elapsed time includes a pause after the revision receipt. No paid response was repeated. Each assignment had $0.55 of headroom. No observed reservation crossed $0.32. Increasing the cap would not have corrected the observed failures.

## What the reports missed

**Housing, 22 June 2023.** The single workflow found more of the permit data. Review quotes crossed claim boundaries and the revised analysis still lacked the requested multifamily comparison. The adaptive report explained how credit can delay construction. It gave segment starts and permit directions, without comparative permit rates or sampling uncertainty. The [20 June Census and HUD release](https://www.census.gov/construction/nrc/pdf/newresconst_202305.pdf) showed that total starts were up 21.7% and permits up 5.2% from April. The five-or-more-unit category excludes two-to-four-unit buildings. It cannot stand in for all multifamily activity.

The internal reading used a masked copy and all eight cited excerpts. The evaluator was familiar with the study design and knew that the first housing report had been withheld. This was a developer diagnostic. No independent grade is claimed. Before reviewing later outcomes the seven scores were 2, 1, 2, 4 and 4, 3, 2. The separate ten-item scores were 13/24 and 11/16. Unavailable reports received zero. The mark record has SHA-256 `e98017b5c61ff91d71875789bae7500c06f89d1650dd45e8fab25f4fd2297cb7`. The original floors were 12/16 and 9/12 with no material error. The revised test also requires at least 3/4 for both reconciliation and mechanism. No assignment passed both measures.

**Delta, 14 July 2023.** The adaptive workflow downloaded [the June quarter exhibit](https://www.sec.gov/Archives/edgar/data/27904/000168316823004828/delta_ex9901.htm) but missed the passenger line in its large mixed-period table. A change in capacity was also incorrectly rejected. Its repair used an unbound day and still left the revenue comparison unresolved. The single workflow lost its second search to a truncated archived PDF after two verified generations. This was an interruption, not a completed memo. The original downstream stages are absent.

The June exhibit had the missing bridge. Passenger revenue increased from $10,958m to $13,205m, about 21%, against 17% capacity growth. Fuel expense fell from $3,223m to $2,516m. Total revenue rose $1,754m while total operating expense rose $782m. The $972m difference reconciles operating income from $1,519m to $2,491m. The $707m fuel saving already contributes to the expense change.

## Outcome check after locking the local grades

The housing forecast went against a simple continuation of May's rise. The [first June estimate](https://www.census.gov/construction/nrc/pdf/newresconst_202306.pdf) was 1.434m versus the original 1.631m annual rate in May. The published 8% decline uses a revised May level. Only one released call was testable. Neither Delta attempt made a scoreable call. The unchanged-margin baseline correctly suggested no improvement. Reported margin fell from [16.0% in June](https://ir.delta.com/news/news-details/2023/Delta-Air-Lines-Announces-June-Quarter-2023-Financial-Results/default.aspx) to [12.8% in September](https://ir.delta.com/news/news-details/2023/Delta-Air-Lines-Announces-September-Quarter-2023-Financial-Results/default.aspx). Later data were used only for evaluation.

## Verification and repair

All three terminal decisions reproduced offline. The fourth replay reached its missing search with the two paid responses intact. The original close retained the full open slot. A separate reconciliation matched 22 dispatches to 22 unique receipts, including those two calls. No unsettled generation remained. The unused $0.527720 of that slot contributes to the $1.7240984 retired from this comparison. The [receipts](receipts.json) preserve the earlier close and evidence hashes. Both historical holds remain in the overall project accounting. Estimated development usage was $1.0046035 across the two comparisons under one $5 ceiling. No additional permission follows from these files.

The revised code isolates individual unreadable PDFs, recognises monthly Census construction releases, preserves inline statement scales and columns and checks direction against the local figure. New reviewers receive instructions to cite a short exact passage from the specific answer. [Two evidence replays](evidence-replay.json) used original bytes. Each supplied the missing passage and rejected the previous day's cutoff. The Census replay used the actual calendar lookup with a saved response. It does not establish live search success. The earlier Delta draft now retains its supported capacity sentence. The revised draft's unbound day is still rejected. No historical report or score was changed.

Run the following offline from the repository root.

```sh
python -B -m unittest tests.test_financegym_paired_retest tests.test_financegym_development_spend tests.test_financegym_change_binding tests.test_financegym_horizon_binding
python -B -c "from evaluations.financegym_v2.development_spend import report; print(report())"
```
