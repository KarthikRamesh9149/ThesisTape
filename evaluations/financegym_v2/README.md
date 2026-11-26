# ThesisTape · FinanceGym research candidate

**Hold the 400-question paid run.** FinanceGym scored the original ThesisTape submission at 15.9 overall. The leader on the current three-judge leaderboard scores 46.0. V2 has yet to receive an official score. The latest matched test released one of two reports in each arm. The team earned 37.5% of the historical credit and the single agent earned 50%. [Paid results and readiness decision](research/paid-readiness.md) · [FinanceGym leaderboard](https://financegym.github.io/#leaderboard)

On 48 reserved public questions, the revised workflow identified 48 of 61 requested future effects, up from 47. It sent seven historical phrases to the forecaster, down from twelve. The first candidate had lost coverage on a different set of 48 questions. Both comparisons used developer annotations and generated no new reports. In the original Canada test the team wrote a draft and ran out of room to finish its review, earning 0/6 for released coverage. Replaying its original searches now delivers the quarterly domestic demand comparison alongside the four other economic observations. [Forecast routing](research/consequence-routing.md) · [Canada review and retrieval](research/canada-review-budget.md)

The receipt audit covers ten open-web team attempts across nine questions. The proposed $0.25 ceiling covers the calls actually made in all ten attempts. Two produced a released report. Replaying two initial Starbucks drafts also recovered six fiscal-period references that the compiler had rejected. The revised text needs a fresh review. [Budget and release outcomes](research/public-web-cost.json) · [Draft replay](research/period-claim-replay.json)

One forecasting proposal failed its adoption test. Across 36 quarters at Amazon, NVIDIA and Salesforce, management guidance anticipated the sales direction every time. Its midpoint lost to seasonal growth at Amazon, and only eight actuals fell inside the published range. The evaluator can reproduce all 36 comparisons from original SEC exhibits offline. [Revenue forecast study](research/revenue-guidance.md)

The test ledger records USD 3.9863839 of the USD 4 allowance, with no V2 reservations outstanding. The next funded test is a four-question, eight-report blind comparison capped at USD 2. The shared USD 67.50 generation pool fits a future USD 75 balance after the pilot and USD 5 contingency, subject to sufficient authorized lifetime headroom. [Registered comparison](research/cross-domain-registration.json) · [Funding rehearsal](research/funding-rehearsal.json)

On 150 public FinanceBench questions, the latest reader delivered every annotated page on **125** and matched every reference passage on **100**, up from 93 complete passage matches. All seven gains fit the previous evidence budget and preserved the earlier matches. On the supplied 109-page Best Buy annual report, public-web receipt replay reproduced the same arithmetic prompt and the 2.8% operating margin. The separate policy forecast baseline scored 35/39 for 2021–2025 and 5/6 on the 2020 series, tied with always predicting a hold in 2020. [Filing reader audit](research/filing-context-results.json) · [Dated forecast evaluation](research/five-pass-repairs.md)

The original submission stays reproducible from its original registration. This directory holds the second workflow, its independent test materials and a machine-readable [offline verification](offline-verification.json). The [design](research/v2-build-plan.md), [comparison of leaderboard systems and papers](research/leaderboard-review.md), [row-by-row leaderboard snapshot](research/leaderboard-entries.csv) and [audit of all 400 original reports](research/audit.md) record the evidence behind the design.

## Why the system changed

The maintainers found that 49% of historical rubric items and 86% of forward-looking items earned zero. They counted 120 reports without an Outlook and 133 that spent space questioning an unverified premise. When ThesisTape did address an item, it averaged 1.8 out of 4. The main opportunity is to cover more of what the analyst asked, with enough evidence to say something specific.

| Failure in the submitted system | Candidate behavior | Unpaid check |
| --- | --- | --- |
| A subordinate part disappeared between planning and publication | The main planner anchors each obligation to words in the original question. The reviewer reads the entire question independently and can add a missed obligation. | Removing a requirement or citing another answer's text blocks complete release. |
| The reviewer marked an empty answer as covered | The reviewer sees which answers are blank. When a quotation belongs elsewhere, the writer gets the item to correct and a pointer to dated evidence when available. | Across 47 saved reviews, 15 misplaced quotations still failed the check. Thirteen came with identifiable source passages for the writer to consult. [Review audit](research/review-witnesses.json) |
| A reference reached search but never reached the writer | Pool results from all requests, rank per question part, and reopen material publisher pages. Run focused searches inside selected originals for quantities such as net proceeds, operating guidance and unit costs. | All 400 original search histories replay. Ten financial witnesses on three development questions are checked in the writer's context. |
| One unsupported premise weakened the rest of the answer | Bind reported figures to original quotes, check dates and scale, and allow a clearly conditional interpretation when only the question supplies the premise. Retain unrelated answers during repair. | Mutations swap March for April, reverse a change, inflate a unit, or introduce an unsupported amount. |
| A watchlist stood in for a forecast | The team has a forecast specialist. The writer owns a direction, mechanism, horizon, alternative and observable reversal. The reviewer checks each against the exact memo. | A watchlist, absent horizon, reused witness or altered final memo fails the relevant gate. |
| Rejected reports disappeared from comparisons | Keep all registered assignments, their statuses and their costs. A grounded partial answer can be marked qualified. Missing or failed reports earn zero in the paired comparison. | Blind-grade import, cost reconciliation, interrupted dispatch and resume tests. |

## Workflow for one question

1. The orchestrator records distinct obligations, search requests, and whether arithmetic is needed. The input contains the question, cutoff and any supplied comparison rule.
2. The gateway applies the cutoff before any title, URL or excerpt is sent to a model. It can search the dated web archive, filings and versioned public publisher releases. Known publisher PDFs have a content hash, publication date, version-availability date and named page. The open-web gateway logs service failures. The four-event pilot can give both arms the same eligible library or let each find its own dated sources in public-web mode. Web searches and their exact results are saved for offline replay.
3. The evidence worker identifies gaps and requests a small number of targeted searches and page opens. Ranking gives each question part a turn. A deterministic calculator only accepts operands from the final evidence IDs or earlier checked operations.
4. The team uses Luna for planning and evidence triage, and Sol for forecast analysis, writing and independent review. The single-model control uses Sol for planning, triage, writing and review with the same evidence policy, limits and compiler. The team/control difference includes both routing and the extra forecast call. A later ablation is required to attribute a change to either one alone.
5. The writer returns independently cited claims. A fresh reviewer sees the exact rendered memo, the full question and the original passages. A material defect can trigger one targeted repair and recheck. Complete release requires direct coverage of every planned obligation and the five outlook components. A qualified release requires grounded text addressing every obligation, a complete outlook, some directly answered factual substance, and an explicit partial verdict. Material errors and unsupported claims block release.
6. Before opening a provider connection, the pilot verifies the dated inputs and checks every existing assignment against its receipts. It replays the request sequence for released reports. An interrupted run can finish saving a report or a budget decision offline. A confirmed refusal or truncated output keeps its recorded cost and receives zero. An unconfirmed dispatch retains its reservation and stops the pilot until reconciled.

If review identifies an omitted clause, the planner must tie the correction to that clause. The final review must find changed, supported text for it. A missing calculation can be added while retaining earlier calculation identifiers. Numeric checks bind the figure, currency and scale to the same occurrence in the dated source. For example, they reject changing billion yen into billion dollars and attaching the scale of 25 billion to a separate figure of 5 million.

## What the unpaid tests establish

The 400 original reports replay to SHA-256 `5daeb98a17509bda30fa5f394ab3fc5ed440a22ceb1a407dbe0ff70165ab1057`. Of 104 tasks whose initially recorded draft had an Answer section absent from the submitted memo, 85 had the saved evidence and draft needed for sentence-level comparison. In 84 of those 85, at least one original sentence passes the candidate's literal checks. Across 348 sentences, 272 pass the candidate checks and 279 pass the earlier literal compiler. Keeping a sentence for semantic review and awarding a financial answer credit are separate measurements.

Across the recorded primary searches, 614 task/edition pairs first appeared after the first two searches. The original writer received 449. The candidate's standard context received 564. With each original task's passage-count and text-length limits, the candidate received 593. These counts measure the reach of retrieved editions. They do not measure relevance or rubric grades.

The original writer contexts contained none of ten registered source passages across Canada, Teck and Intel. The new pipeline delivers all ten. Canada includes March retail volumes rising 0.9% and flat quarterly final domestic demand. Teck includes the mine extension and both output and unit-cost guidance. Intel includes the distinction between enterprise value and expected net proceeds. These are development examples selected because their original reports were audited. Independent evidence for the two Teck broker decisions remains a separate retrieval problem. The issuer release cannot establish a bank's target or rationale.

A second test uses 36 other real historical events in six strata with pre-existing, page-anchored grading criteria. It counts a criterion only if every required original witness reaches the candidate's context. It retrieved **34 of 36** complete witness sets on the 12 development events, and **69 of 72** on the 24 previously reserved events. They were used in earlier ThesisTape experiments. They measure transfer of evidence selection rather than new model performance. [Source corpus and its original split](../paired/protocol.md) · [Per-event measurements](offline-verification.json)

The [two editorial rewrites](evaluator/editorial/comparison.md) show what improving usefulness can look like. Canada went from 1/6 to 6/6 direct answers and Teck stayed at 5/5 while the support for its financial claims improved. An editor wrote and scored these examples. The Disney demonstration uses a real original filing and hand-authored model responses to exercise planning, writing, review and rendering.

On the four pilot questions, searching the pinned library using only the question text now delivers **12 of 12** historical scoring passages, up from **10 of 12**. The evaluator verified four separately held later releases. The subsequent paid experiments measured what the writers used and compared their forecasts with later releases. [Retrieval verification](offline-verification.json) · [Paid experiments](research/paid-readiness.md)

## Reproduce locally

From the repository root in the project Python environment, run the following. The fetch command contacts public publishers. The verification command blocks outbound socket connections and needs no credential.

```sh
.venv/bin/python -B -m evaluations.financegym_v2 fetch --with-evaluator
.venv/bin/python -B -m evaluations.financegym_v2 verify --output runs/financegym-v2/verification.json
.venv/bin/python -B -m evaluations.financegym_v2 demo
.venv/bin/python -B -m evaluations.financegym_v2 prepare
.venv/bin/python -B -m evaluations.financegym_v2 prepare --source-mode public-web
.venv/bin/python -B -m unittest discover -s tests
```

The agent and evaluator source bundles can also be restored offline. The role, file list and hashes are checked before any document is restored. Downloading a publisher file that differs from the registered bytes fails explicitly.

```sh
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.freeze restore agent runs/financegym-v2/agent-editions.zip
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.freeze restore evaluator runs/financegym-v2/evaluator-editions.zip
```

At the original offline checkpoint, 301 tests passed with outbound network and project-key access blocked. A fresh export restored both source bundles and reproduced that revision’s verification and eight pilot assignments byte for byte. [Current machine-readable verification](offline-verification.json) · [Current run decision](research/paid-readiness.md)

The 14 agent-side editions include two vintage Nintendo releases with timestamps on or before November 5, 2024. The copies of Nintendo's main results PDFs served today were revised in July 2025 and were excluded from the November 2024 case. The Statistics Canada jobs PDF was first released June 6 and the registered version is available from June 10. The four later outcome releases and a Canadian retail negative control are registered separately. A live free-source probe returned four archival sources for Intel and an SEC index 403. The verified issuer copy supplied the expected cash figure. Broker news coverage and globally reliable historical news discovery remain constraints. [Agent editions](editions.json) · [Evaluator editions](evaluator/editions.json) · [Live source probe](public-source-probe.json)

## Original pilot registration and decision rules

**Four events, eight reports, USD 2 maximum for the entire first experiment.** The questions concern US national accounts, Berkshire's insurance underwriting, a Federal Reserve decision and Nintendo's guidance. Each question predates the earliest cutoff in the official 400. The analyst sees only dated originals. The evaluator has 12 cited pre-cutoff criteria and four later releases. Assignments are paired and their order is seeded. The code, source and scoring registrations are hashed. [Pilot questions](pilot-cases.json) · [Evaluator criteria](evaluator/criteria.json)

Both arms have a USD 0.25 ceiling per report. The default uses the pinned library. To test independent discovery, select `--source-mode public-web` in the preparation, funded run and grading commands. Preparation prints a separate registration for that mode. The shared run directory prevents switching modes to reset spend. After the funded pilot completes, the operator exports anonymously labeled reports, the scoring guide and an empty grade sheet. Each historical item gives the original source, page link, edition hash and reference passage. Positive marks require a verbatim excerpt from the report. Direction credit requires a quote from the base case. The operator seals the returned sheet before comparing it with the subsequent releases. All eight assignments stay in the denominator. Mean differences and event-paired bootstrap intervals describe this small local comparison. The forecast proxy gives equal weight to forecast quality and the independently observed direction. FinanceGym uses its own expert items. [Reader guide](evaluator/grading-guide.md) · [Scoring implementation](evaluator/scoring.py)

```sh
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.grade prepare runs/financegym-v2/grading
# Give the reader the reader/ folder. Save the completed sheet as graded.json.
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.grade score runs/financegym-v2/grading --graded-sheet runs/financegym-v2/grading/reader/graded.json
```

- **Advance to a broader pilot** only if all eight reports complete, the team averages at least 68% historical and 22% forward credit on the local rubric, preserves average historical credit, and improves average forward credit with gains on at least two of the four events. A cheaper control can win the experiment. Four cases can detect an obvious failure and say little about a 400-question rank.
- **Use the remaining pilot funds** on a preregistered cross-domain sample, with dates and questions fixed before reading new answers. Include open-web discovery, beyond the controlled source library. Record each omission, wrong date, unsupported figure, false forecast, service failure, latency and charge. Preserve failures. Change one factor at a time. Reuse frozen answers for human grading, and price the next comparison from actual receipts.
- **Consider a full run** only after the broader sample shows substantive gains on both axes, strong factual grounding, generalization beyond examples used for tuning, and credible room above the live leader. The earlier design's 68 historical and 22 forward-looking targets are development ambitions in local units. They cannot predict a 46.0 official grade. Compare estimates by event and domain, and inspect uncertainty. A pilot incapable of distinguishing a gain from noise leaves the full-run decision open.
- **Budget at the original pilot checkpoint.** The first proposal allocated USD 10 to experiments, USD 60 to generation and USD 5 to contingency. The registered spending options now include a USD 67.50 generation pool for a shared USD 75 balance. The rehearsal accounts for a USD 2 paired pilot, the USD 5 reserve and an outstanding historical reservation. Reconcile actual credits and the lifetime project limit before dispatch. [Current budget policy](research/pooled-budget.md)
- **Submission** requires 400 original question/cutoff pairs, exact rendered reports, replayable costs and dates, and separate authorization to publish or send anything. Recheck FinanceGym's submission rules and current leading score at that time. [FinanceGym submission rules](https://financegym.github.io/#submission)

The recorded project estimate at this checkpoint was USD 138.9301349 settled and USD 0.008229375 outstanding. The existing USD 140 ceiling leaves USD 1.061635725 before the USD 1 project reserve. That cap blocked the first pilot at the November 24 checkpoint. On November 26 the owner authorized up to an additional USD 4 for tests. The portable ledger includes settled generations and outstanding reservations. [Test accounting](research/test-charges.json) The user's reported credit balance and future credits are distinct from this project ledger.
