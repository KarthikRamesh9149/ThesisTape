# Six financial events, two workflows

**14 December 2026 · Hold the 400-question run.** The test produced seven complete reports and one with qualifications. Two attempts failed and the reviewers withheld two more. Only four of the twelve attempts met both readers’ full standard. The original [FinanceGym score](../audit.md) is 15.9 overall, 23.0 historical and 4.7 forward. These development questions use different grading criteria. There is no new FinanceGym score.

The most informative comparison is the last four events. A single frozen version attempted each event using both workflows. Each workflow delivered three reports and passed both readers’ full standard twice. The adaptive workflow missed the requested quarter for P&G. Neither workflow delivered Chipotle. This sample gives no evidence that either workflow can reliably finish the full benchmark and improve on 15.9.

## First attempts

The [six questions](../repair21/independent.json) were separate from the official 400. Each workflow started with the question, cutoff and access to the same dated research tools. The single workflow used one model across roles. The adaptive workflow delegated planning and evidence selection to a smaller model and could add a forecast step. Original question order and outcomes were retained when execution stopped. Corrections applied only to unattempted slots. No case and workflow combination was rerun.

| Event | Single | Adaptive | What mattered |
|---|---|---|---|
| Deere | Withheld | Complete, below standard | The adaptive report omitted parts of the segment revenue comparison and the financing risk for dealers. |
| Swiss National Bank | Failed | Complete, readers split | The single workflow treated a calendar date as mandatory. One reader identified an omission in the adaptive answer. |
| Procter & Gamble | Passed | Qualified, below standard | The adaptive answer used earlier data, missed the September quarter and gave no preferred direction. |
| Microsoft and Activision | Passed | Passed | Both explained the competition concern, the risk to distributors and the next regulatory decision. |
| Canadian labour market | Complete, below standard | Passed | The single report needed a clearer explanation of sampling uncertainty. A standalone “No” answered an internal question and made the report confusing. |
| Chipotle | Withheld | Failed | The single report both denied and provided a quarterly breakdown. The adaptive forecast reached its output limit before returning a usable response. |

“Passed” means complete and accepted by both readers on the stricter local test. “Qualified” means the system released a report with gaps. Missing reports receive zero. The deployment history matters here. The Deere single attempt ran on `7efc2b2`. The adaptive Deere attempt and both Swiss attempts ran on `72becbe`. The other eight ran on `e3087f8`. The twelve attempts describe work completed across three versions. They cannot estimate one version’s success rate.

## What the readers saw

Two agents independently read each released report with anonymous identifiers, the question and its cited excerpts. They worked in opposite orders before checking future outcomes. Both agents in each pair used the same model family. They agreed exactly on 70 of 80 diagnostic marks. The other ten differed by one point. Neither human assessors nor FinanceGym judges participated.

| Released report | Historical out of 16, readers A / B | Forward out of 12, readers A / B | Both accepted |
|---|---:|---:|---|
| Deere adaptive | 11 / 10 | 11 / 11 | No |
| SNB adaptive | 14 / 14 | 11 / 11 | No |
| P&G single | 16 / 15 | 10 / 10 | Yes |
| P&G adaptive | 2 / 2 | 5 / 4 | No |
| Microsoft adaptive | 14 / 15 | 12 / 12 | Yes |
| Microsoft single | 14 / 14 | 11 / 10 | Yes |
| Canada single | 13 / 12 | 9 / 9 | No |
| Canada adaptive | 16 / 16 | 11 / 11 | Yes |

For each report, readers marked four historical and three forward criteria. The separate ten-item diagnostic examined sourcing, reconciliation, consequences and forecast reasoning. Each reader required at least 12/16 and 9/12, no material omission or error, no zero diagnostic item and at least 3/4 on both the financial reconciliation and the causal explanation. High scores on the first two totals alone did not guarantee a pass.

## Outcome check after grading

Seven reports made a clear directional call. All seven calls matched the later release, across five distinct events. The five other attempts had no clear call or no release. Excluding those attempts would overstate the evidence. Direction alone cannot measure the completeness of a financial report.

| Event | Later observation, used only for evaluation |
|---|---|
| Deere | [Production and precision agriculture operating margin](https://www.sec.gov/Archives/edgar/data/315189/000155837023019292/de-20231122xex99d1.htm) rose to 26.4% from 23.4% a year earlier. |
| SNB | The [June decision](https://www.snb.ch/public/asset/en/www-snb-ch/publications/communication/press-releases/2023/pre_20230622/publications0_en/pre_20230622.en.pdf) raised the policy rate to 1.75%. |
| P&G | Organic growth slowed from [7% in September](https://www.sec.gov/Archives/edgar/data/80424/000008042423000094/fy2324q1jas8-kexhibit991.htm) to [4% in December](https://www.sec.gov/Archives/edgar/data/80424/000008042424000013/fy2324q2ond8-kexhibit991.htm). Only the single report made a clear call. |
| Microsoft | The [CMA referred the transaction for an in-depth investigation](https://www.gov.uk/cma-cases/microsoft-slash-activision-blizzard-merger-inquiry) on 15 September 2022. |
| Canada | The [first November labour release](https://www150.statcan.gc.ca/n1/daily-quotidien/231201/dq231201a-eng.htm) showed unemployment rising by 0.1 percentage points to 5.8%. |
| Chipotle | [Restaurant-level operating margin](https://ir.chipotle.com/2024-04-24-CHIPOTLE-ANNOUNCES-FIRST-QUARTER-2024-RESULTS) rose to 27.5% from 25.6%. Neither workflow earned forecast credit. |

## Repairs and the launch decision

The twelve first attempts used 67 recorded model responses at an estimated US$1.2975735 against the US$3.84 limit. All reservations closed, including the incomplete output. The [spending check](../../screen_spend.py) revalidates the private evidence on every official start or resume. It counts existing spend once and retains recovery funds. The account exports and raw receipts stay private.

On the last four events the adaptive workflow cost US$0.4011301 and the single workflow US$0.452698. The failed adaptive forecast ended early. Apparent savings include that failure. There is no basis yet to select a workflow on price.

The post-test code at `7b4ca86` has only offline evidence. The [regression tests](../../../../tests/test_financegym_screen_repair.py) check distinct SEC link labels, full issuer names, financial tables, the forecast size limit, missing evidence and quarter comparisons. Replays recovered five dated Deere passages and routed the original Swiss question to repair. The P&G replay used separately saved SEC documents and recovered the pricing, volume and gross-margin evidence. It did not repeat live discovery. Chipotle reached a new review request with the annual and quarterly figures intact. The adaptive forecast allowance increased from 1,450 to 2,200 tokens with the writer and reviewer funds protected. No new model output has demonstrated that it completes.

All 400 archived inputs reached the writer in an offline rehearsal. The rehearsal rejected missing, duplicate, reordered and partial exports. It generated zero new reports. The next useful evidence would be a fresh comparison on one frozen version, with the original ThesisTape reports graded alongside new answers to the same questions at the same cutoffs. Count every failure, compare both historical and forward analysis and test recovery under the full spending limit. The launch goal is a convincing gain over 15.9.
