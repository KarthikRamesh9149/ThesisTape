# Why ThesisTape scored 15.9 on FinanceGym

23 November 2026 · Audit of the 400 reports sent on 20 November

FinanceGym graded the submission. Rujun Han praised the writing and sourcing. The largest loss came from questions the reports left unanswered, especially questions about what would happen next. The saved drafts and search records show where that happened. [Maintainer’s email](https://mail.google.com/mail/u/0/#all/1a1f6f1ae070be17)

## What the score means

| Official result | Score | What FinanceGym assessed |
| --- | ---: | --- |
| Overall | **15.9 / 100** | The share of available points earned per question, averaged across the 400 questions |
| Pre-cutoff | **23.0 / 100** | How well the report established and connected facts that were public by its cutoff |
| Post-cutoff | **4.7 / 100** | How well the report used those facts to anticipate developments the judges could check later |

Each question has several grading items. An item earns 0 for an omission, 1 for a mention, 2 for a partial treatment, 3 for substantive analysis and 4 for a fully supported answer. Each question gets equal weight in the overall mean. The published ±0.6 points is the standard error of that mean. The email gives aggregate results. The private item grades would be needed to say how many points a particular omission cost. [FinanceGym scoring method, section 3.3](https://arxiv.org/pdf/2607.27853#page=7)

The email says the leaderboard was updated. On 23 November I opened both public tabs. Current displayed 23 systems and a leading score of 46.0. Previous displayed 26. I found no entry under ThesisTape or Karthik Ramesh. The email establishes the official score. A public rank remains unverified. [Live leaderboard](https://financegym.github.io/#leaderboard) · [Table data at the revision checked](https://github.com/financegym/financegym.github.io/blob/c81722655cd542b596eb7e8ad4d2cc6ff6ecc833/assets/leaderboard.js)

## What happened inside the reports

### 1. A report could pass our checks while leaving out the answer

FinanceGym found that **49% of pre-cutoff items and 86% of post-cutoff items earned zero**. When ThesisTape addressed an item, it averaged **1.8 out of 4**, against **2.0** for the comparison system in the email. The identity of that comparison system was unspecified. Improving the detail of existing paragraphs would leave most of those zeroes untouched. [Maintainer’s feedback](https://mail.google.com/mail/u/0/#all/1a1f6f1ae070be17)

In the submitted Markdown, **106 reports lacked an Answer section**, **120 lacked an Outlook**, and **33 lacked both**. Even **35 of the 127 reports our system called complete** lacked an Outlook. A report can discuss the outlook under another heading. These counts measure document structure. The private rubric scores measure whether the expected substance actually appeared. [Per-report measurements](report-by-report.csv) · [Original reports](https://github.com/KarthikRamesh9149/ThesisTape/blob/6c04ea66823dbb2f94551c081cf69b936156d820/evaluations/financegym/results/answers.jsonl)

### 2. Forecasts often went missing in the first draft

All 400 first attempts used the single-Astra configuration. It made the author responsible for forecasting and skipped the separate forecast specialist and independent content review. ThesisTape published 340 reports directly from that route. Of those, 107 lacked an Outlook. **98 of the 107 already lacked one in the first draft.** The other nine started with one and lost it later. A writer could produce a few carefully supported paragraphs and finish without committing to a base case. [Primary workflow](https://github.com/KarthikRamesh9149/ThesisTape/blob/fbc8689a71b897352b854e786fe6a7155b135b64/scripts/research_desk_agent.py#L520) · [Publication rules in the code](https://github.com/KarthikRamesh9149/ThesisTape/blob/fbc8689a71b897352b854e786fe6a7155b135b64/scripts/research_desk_agent.py#L599)

### 3. A wording check could remove the main conclusion

FinanceGym counted **133 reports** that spent space questioning a premise or identifying an evidence gap. In the submitted text, **273** carried our standard warning about incomplete evidence. That warning was automatically attached to reports marked *qualified*. It answers a different question from the maintainers’ assessment of what the report discussed. A simple word search for “unverified” or “evidence gap(s)” in the analytical paragraphs identifies 113 reports. Paraphrased caveats require reading the text. [Wording rule](https://github.com/KarthikRamesh9149/ThesisTape/blob/fbc8689a71b897352b854e786fe6a7155b135b64/scripts/research_desk_agent.py#L217) · [Report wording and counts](report-by-report.csv)

The draft history shows a larger consequence than repetitive prose. Of the 340 reports published directly from the main route, **85 had an Answer in the first draft and lost the entire section before release**. In **69 of those 85**, the first check rejected an Answer paragraph because it did not use an accepted form of wording for a premise from the question. The final export still allowed the remaining paragraphs through. Some claims deserved qualification. A better response would repair the specific claim and preserve the supported conclusion. [Draft checks](https://github.com/KarthikRamesh9149/ThesisTape/blob/fbc8689a71b897352b854e786fe6a7155b135b64/scripts/research_desk_agent.py#L375) · [Final attribution check](https://github.com/KarthikRamesh9149/ThesisTape/blob/fbc8689a71b897352b854e786fe6a7155b135b64/scripts/question_attribution.py#L97)

### 4. The search system often failed to deliver the decisive document

The median was **7 distinct document editions retrieved and 4 cited**. Multiple links to passages in the same edition count once. Across 400 reports, 351 cited a Wayback capture, 298 cited a Wikipedia revision, and 49 cited only Wikipedia. These groups overlap. Wayback held some good company and government publications. The weakness was whether the right document and passage reached the writer. [Source verification](https://github.com/KarthikRamesh9149/ThesisTape/blob/fbc8689a71b897352b854e786fe6a7155b135b64/evaluations/financegym/verification.json)

The archive contains **1,126 searches with an SEC filing query across 353 questions**. Every one recorded HTTP 403, meaning access was denied on the SEC index lookup. Other sources could still answer the same search. Across all 1,430 searches, 437 recorded at least one rate-limit response and 119 returned no passages. The run continued with what it could retrieve. [Search records and per-question totals](report-by-report.csv) · [Retrieval implementation](https://github.com/KarthikRamesh9149/ThesisTape/blob/fbc8689a71b897352b854e786fe6a7155b135b64/scripts/temporal_web.py#L744)

## Two reports checked against the original dates

**Intel and Altera, line 18, cutoff 20 August 2025.** Our system marked this one complete. It made a useful distinction between selling an asset and winning customers from Nvidia. It also said the disclosures it had found did not establish the deal valuation or precise net payment. Intel’s April filing already gave an **$8.75 billion enterprise valuation** and **about $4.40 billion in expected net cash proceeds**. Of those proceeds, $1 billion was payable in installments under the original agreement. Intel’s August amendment said its changes should have no material effect on net proceeds. All three of this question’s SEC index searches returned 403. An analyst could have quantified the expected liquidity benefit and analysed the remaining competitive uncertainty using evidence available at the time. [Submitted Intel memo](https://github.com/KarthikRamesh9149/ThesisTape/blob/fbc8689a71b897352b854e786fe6a7155b135b64/docs/financegym-examples/intel-altera.md) · [April Form 8-K, Item 1.01](https://www.sec.gov/Archives/edgar/data/50863/000005086325000063/intc-20250414.htm) · [August amendment, Item 1.01](https://www.sec.gov/Archives/edgar/data/50863/000005086325000123/intc-20250411.htm)

**Canadian domestic demand, line 67, cutoff 17 June 2025.** Ten document editions were retrieved. The final memo’s three cited passages all came from one tracker notice. The memo treated weakening demand and May unemployment as unverified. On 30 May, Statistics Canada had already reported that final domestic demand was flat in Q1 after growing in Q4. On 6 June it had reported May unemployment at **7.0%, up 0.1 percentage points**. Even the saved search had found dated Desjardins and CBC articles discussing weak domestic demand. Neither article reached the writer’s selected passages. A contemporaneous outlook could reasonably have anticipated softer household demand and named a recovery in retail volumes as a reason to reconsider. This example shows that better passage selection can help even with the sources we already fetched. [Submitted Canada memo](https://github.com/KarthikRamesh9149/ThesisTape/blob/fbc8689a71b897352b854e786fe6a7155b135b64/docs/financegym-examples/canadian-demand.md) · [Quarterly national accounts](https://www150.statcan.gc.ca/n1/daily-quotidien/250530/dq250530a-eng.pdf) · [May Labour Force Survey](https://www150.statcan.gc.ca/n1/daily-quotidien/250606/dq250606a-eng.htm) · [Passage selection](https://github.com/KarthikRamesh9149/ThesisTape/blob/fbc8689a71b897352b854e786fe6a7155b135b64/scripts/research_desk_agent.py#L252)

The Canada draft also exposes a wording bug. The first draft and its attempted correction both marked the GDP and permits premise as uncertain. The only value taken from the question in that paragraph was “February 2025.” Our checker recognized some numeric date formats, failed to recognize that plain-English month and year, and rejected the whole paragraph both times. The paragraph’s useful distinction between construction permits and current spending disappeared with it. [Date recognition and premise check](https://github.com/KarthikRamesh9149/ThesisTape/blob/fbc8689a71b897352b854e786fe6a7155b135b64/scripts/research_desk_agent.py#L217)

## What I would change first

1. **Recover the strongest dated evidence for each part of the question.** If the SEC index fails, use a dated issuer filing or a permitted filing feed. For economic data, seek the statistical agency’s original release. Reserve room in the writer’s evidence for each requested topic. In the Canada case, a second article on domestic demand would have added more than a third passage from the same notice.
2. **Give the final report a coverage check.** Break the question into explicit parts. After every edit or deletion, check whether each part still has a substantive answer. When evidence for a premise is incomplete, distinguish a fact, a user-supplied assumption and a conditional conclusion. Repair an affected sentence locally and keep the conclusions the evidence supports.
3. **Require a forecast that a reader could test.** State what is most likely, why, over what time, and what observation would change the view. Ground the starting facts in dated sources. The benchmark reserves later events for judging. Adding an empty Outlook heading earns nothing.
4. **Test on fresh questions before paying for another benchmark run.** Use the two cases above to catch these known failures. Separately, freeze a small set of unseen historical questions and a checklist for each, run the old and revised workflows at the same cost limit, and have a reviewer grade anonymized reports. Track missing items, depth on items covered, forecast quality, unsupported claims, cutoff violations and cost. The earlier local score of 79.7% came from 24 events with a different scoring rule. It gave limited guidance about performance on the 400 open-ended questions. [Earlier comparison and scoring weights](https://github.com/KarthikRamesh9149/ThesisTape/blob/fbc8689a71b897352b854e786fe6a7155b135b64/evaluations/financegym/results/system-paper.md)

## How to reproduce the local findings

I checked the actual attachment in Sent Mail against the repository copy. Both contain 3,153,748 bytes and have SHA-256 `5daeb98a17509bda30fa5f394ab3fc5ed440a22ceb1a407dbe0ff70165ab1057`. Offline replay reproduced all 400 final reports from 471 saved attempts and 1,729 recorded generations. All 1,430 recorded searches used their question’s cutoff. All 7,335 returned passage entries carried a date on or before it. The audit used zero additional model API credits.

From the repository root, these commands reproduce the replay and rebuild the per-report CSV from the 16 sealed archive files.

```sh
.venv/bin/python -B -m evaluations.financegym.evidence verify runs/step6-research/maintainer-intake/benchmark_400_public.jsonl
python3 -B runs/financegym-feedback-audit/measure.py
```

The CSV uses one row per submitted question in the original order. Use `has_answer` and `has_outlook` to find missing named sections. The draft and validation columns refer to the first investigator, including when a different investigator ultimately supplied the published report. Empty draft fields indicate an unavailable or incomplete primary record. The scoring percentages and the maintainers’ count of 133 come from the email. The counts from the files are independently reproducible. The two case studies show specific omissions and do not assign unofficial grades.
