# Does more of the forecast reach the reader?

[Architecture](../preparation/architecture.md) · [All 56 assignments](validation.csv) · [Reproduce](validation.py) · [Earlier 48 events](astra.md)

**Development comparison, 14 December 2026.** The official submission scored 15.9 overall, 23.0 on historical analysis and 4.7 on the outlook. These local tests ask whether the workflow can deliver more complete analysis and rank future outcomes. FinanceGym has not graded either revision. Its private rubric cannot be reconstructed from these measurements.

## Decision

**Keep the official run on hold.** On the latest 12 events, V2 made one more correct directional call and delivered two fewer reports. It scored higher on the historical and outlook checks. Missing answers, one wrong forecast threshold and unresolved economic-data coverage make the evidence too weak to predict a comfortable improvement on 15.9.

| Panel | Workflow | Delivered | History /16 | Outlook /12 | Correct | Clear direction | Strict passes | Estimated USD |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 5 | Original V1 | 14/16 | 6.72 | 5.22 | 3/16 | 5 | 1 | 2.280 |
| 5 | Adaptive V2 | 10/16 | 7.94 | 6.00 | 9/16 | 10 | 1 | 5.123 |
| 6 | Original V1 | 11/12 | 7.71 | 6.46 | 5/12 | 7 | 1 | 1.706 |
| 6 | Adaptive V2 | 9/12 | 10.25 | 7.21 | 6/12 | 8 | 2 | 3.529 |

All assignments count. A strict pass requires both readers to award at least 12 for history and 9 for outlook, identify no material error or substantive omission, award no zero on ten additional checks and meet both critical evidence and mechanism thresholds. In panel 5 one release in each arm was qualified. In panel 6 one V1 release was qualified. The [data](validation.csv) preserve the individual reader totals and the full comparison rule for each event.

## What the latest comparison showed

- **Forecasting.** Ten of twelve V2 writers received at least one complete specialist comparison. Sixteen proposed pairs passed, eight supplied only one usable side and none failed because of a malformed reference. In the prior panel no full pair passed. Different questions prevent attributing a change in accuracy to this fix alone.
- **Direction.** V2 alone was correct on two events, V1 alone on one, and nine were ties. The two-sided exact paired p-value is 1.00. A constant “yes” would get 8/12. Giving yes and no outcomes equal weight, V2 got 43.75% and V1 got 37.50%. The outcomes are too few and too uneven to establish consistent superiority.
- **Delivery.** The nine cases delivered by both averaged 13.67 for V2 versus 10.00 for V1 on history and 9.61 versus 7.83 on outlook. This gives a more favourable picture than the full denominator. The report on Boston Scientific survived the removal of a supplementary claim with an unverified unit. A separate review checked the remaining text. Three attempts at recovery yielded no additional releases.
- **Review.** Readers agreed exactly on 156 of 200 diagnostic marks and identified the same directional call or lack of a call for every report. At least one reader flagged omissions in seven of nine V2 releases and nine of eleven V1 releases. The separate audit flagged a major gap in V2's Verizon analysis and four V1 reports. Three grades on Ross Stores differed by at least two points. A further masked review confirmed the faulty reversal test. No primary grade was edited.
- **Evidence dates.** In the two panels, 1,015 recorded evidence entries passed the date checks, including repeated material across attempts. The separate factual audit verified 555 source quotations and 242 cited dates across 44 releases. These checks cannot exclude knowledge from model training. There were no truncated model responses or omitted outlook verdicts in the new runs.

### What went wrong in the follow-up

The Ross Stores forecast anticipated slower growth. That direction was right. Its proposed test for reversing the forecast was wrong. A slowdown relative to [Q2's 4% growth](https://investors.rossstores.com/node/22111) would be overturned by growth of 4% or more. The report used the year-earlier quarter's 5%. The [Q3 outcome](https://investors.rossstores.com/news-releases/news-release-details/ross-stores-reports-third-quarter-earnings-updates-fourth-4) was 1%. Excluding the V2 hit for that faulty threshold would leave both workflows with five hits. This is a sensitivity check. The frozen direction score remains 6/12.

Snowflake's repair used an unchanged sentence as proof of a correction. The Yum! Brands reviewer used one finding across different answer items, which the verification rules disallow. The US CPI repair added a year to the month requested by the question. These remain two withheld answers and one failed assignment.

### Changes after the paid comparison

The latest source recognises equivalent quarter wording and removes a redundant year from an unambiguous next-month forecast. It gives reviewers clearer instructions about changed wording and finding ownership. For adjacent-quarter questions on annual growth, the analyst and reviewer now receive the comparison basis. A targeted check flags a reversal that explicitly relies on a year-ago rate alone. The saved Ross and TJX statements triggered that check. Three valid named-quarter claims and both original CPI forecast statements compiled in isolation. Changed years, units and fiscal bases were rejected. An unrelated Yum! Brands quotation still failed its source check. **These final changes have offline evidence only.** They cannot receive credit for results reported above.

### What would change the decision

Run another independently graded set with balanced directions and more non-company questions, an agreed affordable cost per case and predeclared outcomes. Retain the same operational targets of full delivery, at least 12/16 historical and 9/12 forward on all assignments, no material or date errors, and a repeated directional advantage over V1. Test the value of additional search against further analysis at equal cost on identical initial evidence before drawing a conclusion about routing. At the observed panel 6 V2 cost, 400 cases would average about $117.65 in model usage before any extra margin for recovery. This does not establish an affordable ceiling.

## Earlier comparison and failure analysis

### The two tested revisions

Each version reads only sources available at the question's cutoff. Adaptive V2 uses Luna for planning, research and proposing calculations, GPT-6.3 Astra for forecasting and a separate review, and GPT-6.2 Sol for writing and corrections. Python selects eligible documents, performs the arithmetic, checks citations and decides whether the reviewed text can be released. V1 uses its registered single-analyst configuration. The [model bindings](../../model_meter.py) and dated source checks are enforced during dispatch and verified against the saved records.

- **Panel 5** tested `affa20c8e1cc`. It added a recovery path for invalid supplementary claims, checks on company identity and reporting period, dated economic tables, and an explicit comparison of the leading and contrary signal. The reviewer separates an optional improvement from an unanswered question or factual error.
- **Panel 6** tested `48c89556b61d`. The evidence selector for each forecast now accepts one ID from the actual packet. The claim must cite that ID. Repair requests explain which calculations belong to other answers. The controller also recognises a ranked forecast conditional on circumstances tracking guidance, a requested quarter with an unnecessary year, a month inside a named policy meeting, and older national accounts table headings.

### Why the first comparison needed a follow-up

Of 32 proposed comparisons, 21 had two independently compilable sides but unusable evidence labels. For example, a field for a single ID could contain two IDs and a colon. Eleven proposals had only one usable side. **No complete forecast pair reached the writer on any of the 16 questions.** The writer still had the source material and sometimes an explicitly one-sided lead. Eight cases needed recovery and two of those were released. No supplementary draft sentence was removed on this panel. Successful releases cannot be attributed to that feature.

On the nine questions that both workflows delivered, V2 averaged 12.61/16 on history and 9.33/12 on the outlook. V1 averaged 8.06 and 7.00. This comparison leaves out the six V2 non-deliveries and one case answered only by V2. The all-assigned averages above show the practical cost of withholding a report.

The two readers agreed on 178 of 240 diagnostic marks. Five marks differed by at least two points. A separate review identified a real ambiguity in the TJX question. Both reports treated last year's second-quarter rate as the hurdle for acceleration. The frozen test required the second quarter's annual growth to exceed the first quarter's annual growth. It rose from [3%](https://investor.tjx.com/news-releases/news-release-details/tjx-companies-inc-reports-q1-fy25-results-comp-store-sales) to [4%](https://investor.tjx.com/news-releases/news-release-details/tjx-companies-inc-reports-q2-fy25-results-comp-store-sales). Both received zero for direction. Removing the ambiguous question leaves 9/15 for V2 and 3/15 for V1. The remaining disagreement concerned how strongly a Karuna report endorsed management's closing timetable. The original grades were preserved.

The first panel favoured affirmative answers. A constant “yes” would have got 14/16. For the same assignment set, V2's six additional correct calls and zero losses against V1 give a two-sided exact paired p-value of 0.03125. This is a descriptive check on selected development questions with different models and budgets. It gives little evidence about a future hidden-rubric score.

The two panels cost an estimated **$12.6377457** in total, based on 289 provider receipts. Panels 5 and 6 routed 8/16 and 6/12 events respectively to further retrieval. The balance went to further analysis. These are observed choices by the controller. The experiment did not randomly assign a route.

### What the failed reports taught us

| Case | Observed problem | What was checked afterwards |
|---|---|---|
| Adobe | The draft ranked the outcome but used “track” in the condition. A later revision broke the source link, and recovery tried to copy a checked calculation from another item. | The original claim passed in isolation. The writer now receives the same calculation ownership rules the controller applies. |
| Lilly and TJX | A writer supplied the year with a forecast period that the question named only by quarter. | Both original claims compiled with the requested relative quarter. Changing the year still failed. |
| US GDP | A PDF put the final year directly against a column label. The writer got two detached rows. | Reopening the original [advance release](https://www.bea.gov/news/2023/gross-domestic-product-first-quarter-2023-advance-estimate) recovered −2.26 percentage points for inventories and 3.2% growth in real final sales to domestic purchasers on pages 8 and 7. A truncated witness, an altered year and a different URL all failed verification. |
| Bank of Canada | A marker covered July alone within the named policy decision. | The exact original conditional forecast compiled. Month, event and date substitutions have negative tests. |
| Carnival and SLB | Evidence did not fully establish the requested yield comparison or the likelihood of the closing schedule. | These cases remain withheld. A public timetable alone does not substantiate a probability. |

Offline checks use saved evidence and do not alter the original reports, release counts or grades.

## Method and limits

Before generation, we fixed each question, its historical evidence requirements, the comparison, outcome definition, cutoff and budget. Questions use real financial events from 2023 and 2024 and are distinct from the official 400, reserved studies and earlier development panels. They are purposefully selected. Screening question overlap cannot establish that a model has never encountered an event during training.

1. **Generate.** Both workflows start from the same question and cutoff. Each retrieves its own dated sources. Controls are capped at $0.30 and V2 at $0.85 per assignment including an eligible recovery. These are comparisons of complete systems. They cannot isolate the effect of routing, model choice or cost. Each revision has a separate set of events.
2. **Grade.** Two masked AI readers receive the question, the report and its cited evidence in opposite packet order. They independently grade four historical requirements and three outlook requirements from 0 to 4. We average the readers' totals and include every assignment. Missing, failed and withheld reports get zero. Qualified reports are included as delivered with their actual grades. Each positive diagnostic needs a quotation and its source and paragraph. A separate AI audit checks the supplied dates and evidence. Readers may share biases and can recognise stylistic differences. These reviews are automated and carry no official grade.
3. **Check consequences.** After the readers' grades are sealed, later official announcements resolve each event. Both readers have to identify the same preferred outcome to earn a hit. Unranked and disputed calls get zero. These are directional checks on one specific outcome per question. They do not replicate the many forecast criteria in a FinanceGym evaluation.
4. **Account.** Reprice the saved provider usage, verify request and response uniqueness, compare the receipt and final release hashes and keep all failed attempts in the totals. Prices here are usage estimates. Multiplying the average V2 charge by 400 is a planning illustration. Future funding needs also depend on peak reservations, changing retrieval costs, incomplete attempts and the mix of questions.

## Reproduce the tables

From the repository root, run the following with Python 3.12.

```sh
python3 evaluations/financegym_v2/research/paired-confirmation/validation.py
```

The [measurements](validation.csv) contain questions, cutoff dates, operational outcomes, reader totals, forecast directions, counts of verified citations, costs and resolution sources. The [script](validation.py) checks the file hash, matched questions, reporting states, bounds, coverage, grades, pair counts, source URL format and reconciliation against the panel totals. It also prints the answer distribution, results when both reports were released and a cost sensitivity check. It needs no API key. Raw paid requests and response identifiers stay outside the repository. Recalculating the tables does not regenerate or independently regrade the reports.
