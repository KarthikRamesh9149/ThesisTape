# Can the repaired workflow deliver a better forecast?

**14 December 2026 · Keep the official run on hold.** FinanceGym scored the submitted version at **15.9 overall**, 23.0 on historical evidence and 4.7 on forward analysis. The [original evaluation](../../../financegym/evaluation.md) and [FinanceGym leaderboard](https://financegym.github.io/#leaderboard) are the reference points. Only FinanceGym can supply a comparable score for V2.

The tests answer three different questions. Can a specific defect be repaired? Does an untouched event get a better answer than the original workflow gave? Can the latest revision finish within budget? Each section keeps the original observations, including every missing report.

## Twelve new paired events

[All 24 assignments](prospective.csv) · [Reproduce the measurements](confirmation.py) · [Earlier delivery study](delivery.md)

At revision `5cf176a2d8da`, the original single-analyst profile and the adaptive workflow researched the same twelve questions with separate dated web histories. Four concerned transactions, four operating strategy and four international economic indicators. The selection balanced six positive and six negative outcomes. These were historical cases selected for development and excluded from the official 400. Later releases and the grading criteria stayed outside the generation prompts. Historical selection leaves a risk of prior model knowledge even when every retrieved document meets its cutoff.

| Measure | V1 control | V2 adaptive |
| --- | ---: | ---: |
| Reports released | 11/12 | 5/12 |
| Complete / qualified | 7 / 4 | 5 / 0 |
| Historical coverage and depth, out of 16 | 7.58 | 4.96 |
| Outlook reasoning, out of 12 | 5.79 | 3.54 |
| Identifiable directional forecasts | 6/12 | 3/12 |
| Correct directions across all questions | 3/12 | 0/12 |
| Median elapsed seconds per assignment | 98.7 | 319.4 |
| Recorded generations | 40 | 97 |
| Estimated USD from usage receipts | 2.135376 | 3.6867921 |

The V1 control used the original general profile with a USD 0.30 limit. V2 had up to USD 0.65 including recovery. The assignments compare whole workflows with different costs. The panel used USD 5.8221681 of a possible USD 11.40. The failed service request has a separate USD 0.059985 reservation.

Two AI readers independently scored anonymous reports. Four historical items and three outlook items each received 0–4 points. A direction counted only when both readers identified the same call and it matched the predeclared outcome. Missing reports earned zero on every item. A third AI reader checked 310 quotations and all 96 cited passage dates across the 16 releases. It found no cutoff breach or material factual contradiction, and flagged substantial evidence gaps in 12 reports. These were internal checks. They cannot reproduce the private scoring rubric.

V2 averaged 11.9 and 8.5 on the five reports that reached readers. Its seven missing reports accounted for 56 of 59 historical zero marks and 42 of 46 outlook zero marks across the two readers. The six withheld reports and one interrupted report all remain in the denominator. The two delivered transaction reports left the timing call unclear. The other three calls were wrong. V1 won three directional comparisons, V2 won none and nine tied. The two-sided exact paired probability was 0.25. This sample provides no reliable evidence of an advantage for V2.

## What changed

* **Evidence.** Prefer the original earnings table, filing period, first statistical release or central bank decision. Preserve month and unit headings and keep original estimates separate from revisions. An annual sales comparison now carries the matching interim and prior-year filing periods together.
* **Calculations.** Python checks currency, units, signs and source cells. It verifies share consideration, separates a change in percentage points from relative growth and computes residual sales against guidance. Conditional comparisons retain their same-currency assumption. The draft cannot supply a missing price as a fact.
* **Citations.** A misplaced quotation can move to one unambiguous match in the same dated edition. When the same PDF repeats a pair of verified table values, the report can also cite the rows Python actually used. The original citation, underlying figures, period, scale and independent review remain required.
* **Forecasts.** The specialist gets paired evidence and calculation dependencies. It weighs the main prediction against the strongest alternative, the determining event and a signal that would reverse the judgement. The reviewer checks that the answer and outlook agree. A stated closing target alone cannot establish that approvals will arrive in time.
* **Interrupted responses.** A confirmed, metered output limit discards the partial content. A funded correction can finish the required stage. An optional truncated forecast can continue through the writer and a full independent review. Ambiguous service failures retain their reservation. After an HTTP 503, the controller preserved 112 earlier receipts, completed unrelated work and left the affected UK GDP assignment interrupted. No second request replaced the disputed one.

Planning, retrieval and arithmetic proposals use GPT-6 Luna. GPT-6.3 Astra handles the forecast and independent release review. GPT-6.2 Sol writes and corrects the report. Python checks evidence, arithmetic, charges and the text released. These roles stayed fixed throughout the repairs.

## Following individual defects

These cases had already exposed defects. The retests can establish that a report now gets through review. Reusing a question cannot establish that the forecast will generalise. The [attempt ledger](regressions.csv) records every retry of the six earlier failures. Original [panel 8 scores](delivery.csv) never change. Each new attempt used the question and cutoff again, with original criteria and a revised workflow.

| Original panel 8 case | Subsequent result | What still matters |
| --- | --- | --- |
| Western Digital | Complete in panel 11 | Reviewers found no clear forecast. |
| VF Corporation | Complete in panel 11 | Clear direction, wrong outcome. |
| Australian unemployment | Complete in panel 11 | Correct direction. Both readers still noted an omission. |
| Great Britain retail volumes | Complete in panel 16 | Correct direction. The named month of the first estimate was a valid horizon. |
| Sonos | Qualified in panel 16 | Correct direction. The report omitted the actual sales required. |
| Canadian merchandise trade | Withheld or failed through panel 19 | The forecast depends on a recovery assumption that the available documents do not establish. |

[Panel 11 grades](adaptive-11.csv) · [Panel 16 grades](adaptive-16.csv)

For [Sonos](https://web.archive.org/web/20240524141550/https://finance.yahoo.com/news/sonos-inc-sono-reports-q2-214140624.html), Python later replayed the seven saved calculations and found that revenue of USD 678.503 million in the previous second half compared with about 734.469 to 834.469 million dollars required for the new range. That implies growth of roughly 8.25% to 22.99%, assuming the guidance and filings use the same currency. This explains the scale of the missing answer. The repair was checked offline and the earlier report remains qualified.

For Canada the arithmetic now shows why the gross export number can mislead. Exports rose by 3,646 million dollars and the gold-heavy group contributed roughly 2,000 million. The other exports rose by approximately 1,646 million, less than the 2,863 million import increase. That leaves a negative contribution of about 1,217 million after imports. A correct historical explanation does not settle the likelihood of a reversal. [Release and tables 2–3](https://www150.statcan.gc.ca/n1/daily-quotidien/240404/dq240404a-eng.pdf)

The last Canada correction also repeated calculations already locked to other answers, so the correction failed before the final review. The updated recovery code can isolate those extra proposed lines while preserving the original answers and all required checks. An offline replay reached the reviewer with the four objections intact. A separate diagnostic reader found that the revised outlook still assumed a modest reversal in the exceptional shipments and stable imports without enough evidence to favour that combination. The category also includes other precious metals. This remains a failed attempt.

## Follow-up to the twelve-event comparison

Only the six settled, withheld V2 cases were eligible for [panel 15](adaptive-15.csv). The interrupted request was excluded from retesting, while its zero remains in the original comparison. Four reached readers. The Canadian retail and Australian approvals forecasts were right, the Swiss policy call was wrong, and the Realty Income closing call was unclear. Two reports remained withheld.

* The Chesapeake Energy report lacked a dated basis for ranking timely completion above a delay.
* The Datadog report presented the difference between two margins in points while the calculation record labelled it as a percent. The calculator now preserves points for a difference between verified rate levels. Its offline replay returned roughly 25.04 percentage points using the rounded reported margin. This does not supply the missing revenue split by customer cohort.

The third reader checked all 27 cited source dates and 126 quotations in the four follow-up releases. The two graders agreed exactly on 37 of 40 marks. This follow-up cost USD 1.8610141. It is excluded from the paired win count.

## Four additional held-out events

Revision `f785018c5c17` received the two macroeconomic and two corporate questions in [the complete failure ledger](unreleased.csv). They were independent of the previous twelve and balanced two positive and two negative outcomes. This time only V2 ran. Each case had up to USD 0.46. The run ended with **0 of 4 releases**, 36 metered generations and estimated usage of USD 1.2689786. All four had an initial review and a revision followed by another review. Each still had an omission or evidence error. Funding could not cover the next proposed writer and reviewer reservations together. No final repair call was made. Each case earned zero under the development rule, with no released text to grade.

The following results come from **offline checks after the test**. The replay reused the earlier planner and research responses, supplied verified original documents to the corresponding saved evidence pools and stopped at the writer input. It did not test fresh online discovery, generate new reports or replace the original grades.

| Case | What the paid draft missed | What reached the writer in the offline check |
| --- | --- | --- |
| [CSX, linked quarterly report](https://www.sec.gov/Archives/edgar/data/277948/000027794824000030/qfr_q12024.htm) | The filing cover linked to a second exhibit with per-unit revenue and volumes. | Prior unit revenue applied to the volume gain gives an estimated 35.861 million dollars. Lower revenue per unit cost about 28.741 million, absorbing about 80.15%. Rounding explains the difference between the estimated 7.12 million net gain and the reported 7 million. |
| [US producer prices, April](https://www.bls.gov/news.release/archives/ppi_05142024.pdf) | The secondary account lacked sector detail. The calculator did not use the publisher’s approximate fraction. | The BLS headline, sector discussion and Table 1 reached the writer. Three quarters of a 0.5% rise gives a proxy of 0.375 percentage points for services. BLS qualified that share as nearly three quarters, so the exact contribution remains unknown. |
| [US job openings, September](https://www.bls.gov/news.release/archives/jolts_10292024.pdf) | Rounded news figures could not establish the exact halfway target. A headcount in parentheses also failed verification. | Tables 1, 2 and 4 supply seasonally adjusted openings, hires and quits. The midpoint of 7,861,000 and 7,443,000 openings is 7,652,000. The narrative check now recognises an unchanged headcount in its original context. |
| [Crocs and HEYDUDE, second quarter](https://web.archive.org/web/20240801173945/https://www.retaildive.com/news/crocs-expects-holiday-bounce-heydude/723038/) | The writer described the direction without estimating the offset. | Reversing the rounded growth rates implies an increase of about 80.8 million dollars at one brand and a decline of about 42 million at the other. The decline erased about 52% of the increase. Rounded channel values imply declines near 35 million in wholesale and 6.9 million in direct sales. |

The sales estimate requires matching quarter, issuer names, signs, amounts and a consistent channel split within a dated account. It is less reliable than a direct table. The statistical readers support specific archive layouts. A different layout, missing first edition or conflicting observation can still leave a question unanswered.

## Complete development accounting

| Scope | Estimated USD |
| --- | ---: |
| Repeated checks on the six earlier failures, panels 11, 12, 14, 16, 17 and 19 | 5.8532737 |
| Twelve paired events, panel 13 | 5.8221681 |
| Retest of its six settled withheld reports, panel 15 | 1.8610141 |
| Four additional events, panel 18 | 1.2689786 |
| **Combined estimate from 380 recorded generations** | **14.8054345** |

One additional request produced a service error without a usage receipt. Its USD 0.059985 maximum remains reserved separately. Private provider records, balances, keys and raw source downloads are excluded from this evidence package. All nine panels used the same development allowance.

## What fits the budget?

The future 400-question limit is **USD 100**, averaging 25 cents per question including revisions and failed attempts. The launcher checks the original total even after a restart. Credit, overall project exposure, outstanding reservations and funds protected for unstarted questions can impose a lower limit. The limit does not add to the existing development allowance.

V2 spent about 30.72 cents per assignment on the twelve paired cases. At that rate 400 would cost **USD 122.89**, before allowing for the disputed service response. Independent review and rechecks accounted for about 59% of V2's estimated charges. Cutting the review would remove the check that caught unsupported forecasts. The useful saving is to catch those errors before the first review and avoid a second rewrite.

The cost check rotates each recorded series through 400 slots. It protects 20 cents per unstarted question and tests each observed peak against available funds, including the cost of work already done. It assumes the same costs recur. It cannot predict which events will be difficult or establish that a funded report will pass. Across the twelve rotations of the paired sample, required funding was USD 122.80–123.20. None fit USD 100. The four later costs would require roughly USD 127 if repeated, even though none of those reports passed. The USD 87.80 sensitivity case protects room for a separate reserve when total available credit is limited.

## Reproduce the measurements offline

Run from the repository root using Python 3.12.

```sh
python3 -B evaluations/financegym_v2/research/paired-confirmation/confirmation.py
python3 -B -m unittest tests.test_financegym_delivery_study
```

The check verifies file fingerprints, participant counts, revision identifiers, grades, missing answers, outcome labels and charge totals. It reconstructs the comparison and cost calculations from the supplied tables. Replaying provider requests and checking the exact private web receipts requires the local records. The tables include later outcomes for evaluation only. They must never be used as research inputs.

Before an official run, require a fresh matched comparison against V1, delivery of every report, average historical marks of at least 12/16, outlook marks of at least 9/12, stronger forecasting across multiple samples, no material factual error or cutoff breach, and adequate funding under the ceiling. No individual development result can establish a score above 15.9.
