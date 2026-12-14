# When does a missing report erase better research?

[Measurements for all 48 assignments](delivery.csv) · [Offline calculation](delivery.py) · [Previous comparisons](validation.md) · [Workflow](../preparation/architecture.md)

**Decision on 14 December 2026 — hold the paid benchmark.** The official result remains 15.9 overall, 23.0 historical and 4.7 forward. The local comparisons measure coverage, directional calls and whether readers receive a report. FinanceGym has not graded V2. The [official benchmark](https://financegym.github.io/) uses a private rubric.

## Two independent sets of questions

| Study | Workflow | Delivered | History /16 | Outlook /12 | Correct calls | Clear calls | Both readers passed | Estimated USD |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 7 | V1 single analyst | 12/12 | 7.71 | 7.13 | 6/12 | 8 | 1 | 1.739 |
| 7 | V2 adaptive | 9/12 | 8.92 | 7.96 | 6/12 | 9 | 1 | 3.995 |
| 8 | V1 single analyst | 11/12 | 6.79 | 6.04 | 4/12 | 7 | 0 | 2.048 |
| 8 | V2 adaptive | 6/12 | 5.79 | 3.58 | 2/12 | 2 | 0 | 4.362 |

Study 7 used [747ab92](https://github.com/KarthikRamesh9149/ThesisTape/commit/747ab929fcf542508a2daf4dceaccb4c55bedda1) for eight corporate events and four US economic releases. Study 8 used [3ff9ea0](https://github.com/KarthikRamesh9149/ThesisTape/commit/3ff9ea06b48569ce7a19494d04a14f90e4e2d5e8) for four transactions, four business strategy decisions and four international releases. Each study had six affirmative outcomes and six negative outcomes by design. This retrospective sampling gives a demanding comparison with a constant prediction. It does not represent FinanceGym's task mix. The event sets and workflow revisions both changed. Differences across panels cannot identify an effect of a particular repair.

The same question and cutoff went to each workflow. Both used separately retrieved, dated evidence. Only the evaluator received the outcome definitions and later sources. The original single-analyst configuration ran with a USD 0.30 ceiling. The adaptive workflow had up to USD 0.85 including review and recovery. This compares two tested configurations with unequal budgets. Claims about the causal effect of orchestration or search allocation require a separate cost-matched experiment.

## What reached readers

In study 7, three unreleased answers produced all 18 forward zeros and 24 of the 25 historical zeros across both readers. On the nine V2 reports delivered, the mean scores were 11.89 and 10.61. Eight of those reports still had at least one substantive omission flagged. The apparent advantage among delivered reports overstates performance across all assigned questions.

In study 8, six unreleased V2 reports accounted for 36 of 44 forward zeros. The four delivered transaction reports described conditions for closing without making a clear call on the deadline. The two readers independently classified all four as unclear. On the six questions where both workflows delivered, both got two directions right. The two additional correct calls for V1 came on questions where V2 did not deliver.

| Panel | V2 complete | Qualified | Withheld | Failed | Recovered / attempted | V2 median elapsed time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 7 | 5 | 4 | 2 | 1 | 2/5 | 291.7 s |
| 8 | 5 | 1 | 5 | 1 | 3/8 | 373.6 s |

Within the first panel, V2 won two directional comparisons and lost two. Within the second it won none and lost two. The exact paired two-sided probabilities were 1.0 and 0.5. Neither comparison establishes a repeatable advantage.

## What was repaired

* **Fiscal quarters.** Bind the literal forecast and comparison quarters to the question. A mixed correction can contain several historical claims but only one claim per outlook field. A repair cannot drop an affected answer and carry forward the previous review.
* **Fed projections.** Retrieve the policy decision and dated projections separately. Require the median column, meeting month, year-end definition and target year on one verified edition. The longer-run median cannot fill a blank annual cell.
* **Inflation.** Preserve the original CPI-U paragraphs with both unadjusted index levels. Use the incoming and departing months on the same basis. An index-level calculation now tests whether a repeated monthly change could mean a tie after rounding.
* **Other failures.** Distinguish SEC form identifiers from monetary inputs. Require documentary proof for a change stated in parentheses. Limit specialist output to two short citations per side. For a deal deadline, the writer and reviewer are prompted to consider a late close separately from eventual approval.

The transfer study also exposed unresolved issues. Some multi-step estimates lacked checked operands. A claim about Australian labour participation cited words missing from the selected passage. The specialist exhausted its output limit on one case. All remain scored as observed. A green test suite cannot establish that the next writer will find and use the right evidence.

## Known-case regression checks

The three cases missing from panel 7 all produced complete, reviewed reports after repair. They are known questions. The previous zeros remain in the table. The results below describe separate releases on two later revisions. Those releases are not one clean three-case pass on a frozen version.

| Case | Initial decision | First repaired attempt | Further attempt | Reader history /16 | Reader outlook /12 |
| --- | --- | --- | --- | ---: | ---: |
| Wingstop | Failed | Complete | None | 11.0 | 7.5 |
| Federal Reserve | Withheld | Complete | None | 12.5 | 11.5 |
| US consumer prices | Withheld | Withheld | Complete | 13.5 | 11.0 |

[The first repair](https://github.com/KarthikRamesh9149/ThesisTape/commit/a72f4ed9d0fc) used 24 paid calls for USD 1.2439569 across all three cases. The independent readers agreed on slower domestic same-store growth for Wingstop and an unchanged rate ceiling for the Fed. They identified missing store counts and an incomplete revenue comparison in one report, and missing growth and inflation projections in the other.

The inflation revision assumed a repeat of a 0.2% monthly decline and allowed a tie with the prior 3.1% annual rate. The reviewer rejected that caveat. Using only the [November 2023 release, page 4](https://www.bls.gov/news.release/archives/cpi_12122023.pdf#page=4) and the [December 2022 release, page 4](https://www.bls.gov/news.release/archives/cpi_01122023.pdf#page=4), the conditional annual rate is `100 × (307.051 × 0.998 ÷ 296.797 − 1)`, or 3.248% before rounding to 3.2%. Changes between −0.25% and −0.15% put the annual rate between 3.196% and 3.300%. Even the low end excludes a tie. That calculation cannot tell us how likely a repeat is.

[The subsequent CPI check](https://github.com/KarthikRamesh9149/ThesisTape/commit/11349455e947) used eight paid calls for USD 0.3329391. Both readers saw a tentative call for an increase. One flagged omitted energy and core price details. Across the three final reports, the separate audit verified 119 excerpts, 99 cited references and 24 source dates. Each direction matched the recorded outcome. This small, selected sample cannot establish accuracy on new cases.

Subsequent offline changes carry the original verified price calculation through recovery, check years and adjustment bases and clarify the forecast specialist's citation limits. Their evidence comes from tests and replay. No extra paid regrade is attributed to those changes.

## Reading and reproducing the results

Run `python -B evaluations/financegym_v2/research/paired-confirmation/delivery.py` from the repository root. It uses the standard library. It verifies the public file digest, paired questions, dates, version, assignment counts, grades, independent direction calls, receipt cost totals and scoring denominators. It does not regenerate reports or expose private provider records.

Two AI readers graded the released text with the source passages and hidden workflow labels, in opposite order. A separate AI audit checked 692 quoted passages covering 624 cited references and 215 source dates. Every checked date was within cutoff. These checks cover the supplied excerpts. They cannot rule out all model recall or research omissions. The readers agreed exactly on 168/210 and 137/170 diagnostic marks. They are machine assessments and may share biases.

Each reader gave four historical and three forecast criteria 0–4 points each. Space-separated marks in the data reproduce those sums. Missing reports score zero on every criterion. Qualified reports keep their earned marks. A correct call requires both readers to independently identify the same direction and the later outcome to match. Missing, disputed and unranked calls earn zero. A strict pass additionally requires both readers to flag no material error or substantive omission, meet the 12/16 and 9/12 thresholds, give no zero across ten diagnostics, and award at least 3/4 for both reconciliation and the forecast mechanism.

The two studies used 130 and 142 paid generations at estimated combined costs of USD 5.7334742 and USD 6.4103277. Repeating each V2 cost mix for 400 cases would imply USD 133.16 or USD 145.40 before extra contingency. These figures include incomplete attempts. They are neither price caps nor evidence that 400 releases are affordable. A failed or withheld case stops the [paid batch](../../batch.py), and export still requires every report.

Before a full run, require complete delivery on fresh comparisons, history of at least 12/16, outlook of at least 9/12 including failures, no material errors or late evidence and a consistent directional advantage. Recheck the available credits, commitments and completion reserve separately. No local grade converts into a projected leaderboard score.
