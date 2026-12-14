# Does the adaptive analyst improve on V1?

14 December 2026 · [96 assignments](astra.csv) · [Recalculate results](astra.py) · [Workflow](../preparation/architecture.md) · [Earlier tests](fresh.md)

**Keep the full benchmark on hold.** Four successive versions of the adaptive workflow faced 12 new events each. V1 and V2 each made 15 correct forecasts across 48 assignments per workflow. V2 released 28 reports, compared with 43 for V1. On the last 12 events, V2 got one forecast right and V1 got three. There is no evidence here of a consistent advantage over V1.

The most useful clue comes from the 26 events where both workflows delivered a report. V2 got 14 right and V1 got nine. V2 also averaged 10.73 for history and 10.38 for the outlook on this subset, compared with 8.27 and 7.19 for V1. This subset excludes most V2 failures and cannot predict performance on a new batch. On the 22 other events V1 gained six correct calls and V2 gained one.

## Every assignment counts

| Panel | Workflow | Delivered | History /16 | Outlook /12 | Correct | Ranked | Reports with gaps | Strict passes | Truncated calls | Est. USD |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | V1 | 10/12 | 8.12 | 7.33 | 5/12 | 7 | 8 | 2 | 0 | 1.849 |
| 1 | Adaptive | 7/12 | 6.25 | 5.71 | 4/12 | 6 | 7 | 0 | 1 | 2.853 |
| 2 | V1 | 10/12 | 5.17 | 5.17 | 2/12 | 5 | 10 | 0 | 0 | 2.060 |
| 2 | Adaptive | 8/12 | 7.58 | 7.08 | 5/12 | 7 | 7 | 1 | 1 | 3.462 |
| 3 | V1 | 12/12 | 7.92 | 6.88 | 5/12 | 7 | 11 | 1 | 0 | 1.981 |
| 3 | Adaptive | 7/12 | 6.08 | 6.62 | 5/12 | 7 | 6 | 1 | 0 | 3.482 |
| 4 | V1 | 11/12 | 5.38 | 4.92 | 3/12 | 6 | 11 | 0 | 0 | 1.613 |
| 4 | Adaptive | 6/12 | 5.38 | 4.83 | 1/12 | 4 | 5 | 1 | 0 | 3.424 |

Each row covers 12 events. A **ranked** call means that both readers saw the same preferred outcome. A **gap** means at least one reader flagged a substantive omission in a delivered report. All 48 outcomes were resolved. The two early truncations were incomplete generations. The last panel also had one service interruption, reported separately below.

Across the four revisions, V2 alone got eight events right, V1 alone got eight right, and they tied on 32. The two-sided paired sign test gives p = 1.00. In Panel 4, both workflows made the right call on one event, V1 alone made the right call on two, and neither got the other nine right. A tie can mean that both missed a forecast.

### The final panel against the development targets

| Measure | Target | Observation |
|---|---|---|
| Delivery | All 12 | Four complete and two qualified. Four withheld, one failed correction and one service interruption. |
| Historical analysis | At least 12/16 | 5.38/16 across all assignments. |
| Forecast reasoning | At least 9/12 | 4.83/12 across all assignments. |
| Forecast accuracy | Consistently ahead of V1 | V2 won one panel, tied one and lost two. |
| Dates | No later evidence | No late evidence date among 424 entries checked in saved results in Panel 4. |

Five of the six V2 releases in Panel 4 still had an omission. Both graders gave the UK rate decision full marks on the main historical and forecast questions. The [Bank of England’s December decision](https://www.bankofengland.co.uk/monetary-policy-summary-and-minutes/2024/december-2024) confirmed the forecast of a hold. Three other explicit forecasts went in the wrong direction.

- **Estée Lauder.** Both reports expected growth to level off or slow. [Fiscal Q4 organic growth accelerated to 8% from 6%](https://www.sec.gov/Archives/edgar/data/1001250/000100125024000112/elq4fy2024exhibit991.htm). The source of recovery and its persistence are distinct questions.
- **Intuitive Surgical.** Both reports missed a small increase from [about 16% procedure growth](https://www.sec.gov/Archives/edgar/data/1035267/000103526724000133/q124ex-991earningsrelease.htm) to [about 17%](https://isrg.intuitive.com/news-releases/news-release-details/intuitive-announces-second-quarter-earnings-4/). The question concerned the published rate, so rounding matters.
- **Cisco and Splunk.** V2 leaned against a close by June. [Cisco announced completion on 18 March 2024](https://newsroom.cisco.com/c/r/newsroom/en/us/a/y2024/m03/cisco-completes-acquisition-of-splunk.html). The relevant uncertainty was time to approval under the outstanding conditions.

The other two V2 reports did not choose a direction. [Texas Instruments](https://investor.ti.com/news-releases/news-release-details/ti-reports-second-quarter-2024-financial-results-and-shareholder) reported higher Analog revenue than in [the prior quarter](https://investor.ti.com/news-releases/news-release-details/ti-reports-first-quarter-2024-financial-results-and-shareholder). [American Express’s consolidated table](https://www.sec.gov/Archives/edgar/data/4962/000000496224000051/q224exhibit992.htm) shows a decline of just $1 million. Both quarters rounded to $1.3 billion. A reader could not infer the correct sequential direction from the two rounded headlines.

### Output limits and cost

The current limits leave room for difficult evidence and corrections while protecting a separate review. They are ceilings per response. The actual bill depends on usage. One research response in Panel 1 and one recovery response in Panel 2 ran out of room.

| Stage | Previous output ceiling | Current output ceiling | Largest completed response in Panels 3 and 4 |
|---|---:|---:|---:|
| Evidence search | 1,400 | 2,800 | 521 |
| Forecast | 3,400 | 3,400 | 976 |
| Initial report | 4,000 | 4,000 | 2,363 |
| Initial review | 2,700 | 2,700 | 874 |
| Recovery correction | Up to 2,600 | Up to 4,096 | 1,388 |

After the changes, no returned generation was cut short in 254 calls across the last two panels. All 45 review calls in those panels covered every outlook field, up from 32 of 42 earlier. More output space alone would not resolve missing source tables, unsupported comparisons or poor predictions.

The 496 metered calls cost an estimated **US$20.7223028**, including failed and withheld attempts. The interrupted call has a separate maximum reservation of US$0.0584775. The V2 portion with usage receipts was US$13.2203508. Repeating the final panel’s observed V2 charges across 400 slots gives about US$114.14. This is an illustration. It includes early failures and assumes the same mix of cases. Actual completion, retries, funding reserves and future pricing can change that amount. A larger pool does not solve a delivery failure.

### Evidence needed before a new benchmark

1. Test one fixed release on a new mix of companies, deals and macroeconomic releases. Keep all failures and apply the same historical and forward targets.
2. Verify the period, units and comparator of each requested figure before drafting. Record whether a missing figure came from discovery, extraction or selection.
3. For the search-versus-reasoning study, start both branches with the same dated evidence. Match the remaining budget and record uncertainty before branching. Compare both forecasts with the first eligible outcome, including abstentions.
4. Repeat the independent grading and check that the actual released reports improve on V1. Count every assigned event. Establish the funding required for a complete run including retries before a launch decision.

## What changed

The original submission scored 15.9 overall, 23.0 on historical evidence and 4.7 on forward analysis. The [FinanceGym benchmark](https://financegym.github.io/#leaderboard) has its own questions and grading. These development marks have different units. There is no validated way to convert them into a FinanceGym score.

The earlier [65-event study](fresh.md) found that coverage, release reliability and forecast accuracy could move in different directions. We kept its records and used new events here. The [architecture](../preparation/architecture.md) assigns research to GPT-6 Luna, forecasts and independent checks to GPT-6.3 Astra, and writing and corrections to GPT-6.2 Sol. Python controls the evidence dates, arithmetic and spending.

### Where the first forecasts went wrong

- **[Oracle](https://investor.oracle.com/investor-news/news-details/2024/Oracle-Announces-Fiscal-2024-Fourth-Quarter-and-Fiscal-Full-Year-Financial-Results/default.aspx).** A captured release contained infrastructure growth of 42%. Ranking dropped the relevant sentence from the writer’s packet. The revised selector restores a dated observation for the requested measure. A management aspiration cannot supply a missing realised growth comparison.
- **[ASML](https://www.asml.com/news/press-releases/2024/q3-2024-financial-results-dd3ac76a9d4d0f8c).** The rounded €2.6 billion bookings headline concealed a table value of €2.633 billion. The comparison needs the table value where a small difference could reverse the call. The numeric checks flag the rounded threshold. Neither earlier forecast has been regraded.

For a question about acceleration, the analyst now checks the prior comparison, how demanding the next comparison is and which leading signal outweighs the strongest counterargument. Missing comparisons can trigger a focused search. When the evidence is adequate the forecast analyst can instead spend more effort weighing the evidence. The two groups of cases differ by design. Measuring the causal effect of that choice would require a separate matched-cost experiment with identical initial evidence.

### What happened between the four panels

1. **Panel 1.** We tested the upgraded forecast and review roles. One research response ended at 1,400 tokens. The V1 control encountered a malformed public PDF. Its case remained a failure. On restart the journal preserved 39 settled calls and left completed stages untouched. Five unavailable adaptive reports and two unavailable controls counted as zeros.
2. **Panel 2.** We allowed 2,800 research tokens and asked for shorter searches. The extractor preserved quarterly revenue guidance, business credit evidence and attributed transaction views. For an organic growth table the validator requires the signed contribution, matching column, cited period and a reconciled total. The 12 research calls finished within the new limit. A different failure remained. A long revision on Canada used all 2,600 tokens and the case received zero.
3. **Panel 3.** Up to 4,096 tokens are available for a large correction. Smaller edits have lower limits and a separate reserve protects the review. The review request names all required items and requires the corresponding number of verdicts. Repeated IDs or unmatched quotations still fail. The reader preserves named segments, comparative columns and their printed scale. It can restore a PDF dot leader only when the numbers and label identify one exact original row. The search also retains an older definitive agreement alongside recent notices.
4. **Panel 4.** The final comparison tested the same model roles and limits with focused evidence fixes. The extractor retained the operating discussion with its regional bullets. A scale printed above a business segment table could apply to a signed dollar amount only when the quoted header and row matched. The horizon checker recognised a decision tied to the exact month in the question. A new survey lookup required an eligible Canadian labour release covering the correct month. We also asked the calculator to check whether an available acquisition premium could support a price comparison. The API returned HTTP 503 on one V2 drafting call. We kept that report at zero, reserved the full possible cost of the lost request, verified 58 receipts and resumed only the 14 unrelated assignments. The final audit matched every earlier receipt. No replacement event entered the experiment.

### Rechecking the failures without changing their grades

The saved [Salesforce release](https://investor.salesforce.com/news/news-details/2024/Salesforce-Announces-Second-Quarter-Fiscal-2025-Results/default.aspx) contained a third-quarter forecast of $9.31–9.36 billion, up 7%. The earlier extraction omitted the bullet. A replay restored it to the writing packet and rejected it for an earlier cutoff. On Amazon and General Motors, replay of the longer segment tables recovered all four selected comparative figures per company. The saved US payroll correction could be bound to the actual PDF row after the typesetting fix. These are tests of evidence delivery and validation. They do not establish what a newly generated answer would say.

During Panel 3, five reports were withheld even though every generation completed within its token limit. The [Canadian Labour Force Survey](https://www150.statcan.gc.ca/n1/daily-quotidien/240607/dq240607a-eng.pdf) was available on 7 June. The writer had received older releases. The new route verified the PDF, put the May headline first on a replay of the question and rejected the date one day before publication. The Fed policy correction now passes the named-month check, and six saved Caterpillar correction claims pass compilation with their original evidence. The regional inventory explanation reaches the packet independently of the corrected scale. These replays do not replace missing reports in the comparison.

Two deal reports in Panel 2 could identify approvals but could not substantiate how much of the available time the approvals might consume. The dates of signing, closing and payment matter separately. A contractual target, a contested regulatory timetable and eventual clearance answer different questions.

### What the last failures led us to change

Six adaptive reports were unavailable. They still count as zero in Panel 4. The changes below were tested separately after the panel closed.

- **[Mondelēz](https://www.sec.gov/Archives/edgar/data/1103982/000110398224000052/mdlzearningsreleasecontent.htm).** The directory lookup split an accented name into separate words. The revised lookup found a unique issuer, then verified the original 30 April filing and found 11 dated passages. The Q1 contribution table ranked first on the replay. With a 29 April cutoff the filing was ineligible. Discovery still rejects ambiguous issuer matches.
- **[Marriott](https://www.sec.gov/Archives/edgar/data/1048286/000162828024019458/mar-2024q1xearningsrelease.htm).** The correction had compared worldwide growth of 4.2% with 1.5% in the US and Canada. It missed the comparison with 11.1% in international markets. The revised instructions request both comparisons on a common basis. The calculator reproduced gaps of 2.7 and 6.9 percentage points using the supplied operands. Estimating individual country contributions would require additional data.
- **US CPI.** The correction referred to the requested forecast month using a question marker. The compiler rejected it because the month lacked a year. A replay accepted the exact phrase in the forecast and rejected an altered month, a different time relation and an invented day or year.
- **US Steel.** The recovery returned two claims in a field that admits one. For a correction confined to the outlook, the request now constrains the output schema to one claim per field. The compiler still checks every proposed change independently.
- **US GDP.** The system could not verify the scale, period and measure of a proposed figure in the extracted table. We retained the rejection. Restoring table headers and row boundaries on this family of releases is an open issue.
- **Visa.** The interrupted drafting call has no generation receipt. It received no score. No answer was inferred from the earlier analyst notes.

A corrected extraction, a valid arithmetic operation or a tighter request schema does not establish that the whole report would now pass review. These changes need testing on untouched events.

## How the comparison works

- Each panel fixed 12 event questions, cutoff dates, historical obligations, directional outcomes and code before generation. Different panels used different events and revisions. The within-panel comparison is the relevant comparison. Earlier panels remain visible.
- Both workflows received the same question and cutoff. V1 used its original general single-Astra method and US$0.30 ceiling. Adaptive V2 had up to US$0.85 including one bounded recovery. They searched independently. Different costs, models and search results prevent attribution to one change.
- Two grading agents read anonymised packets in separate contexts and different orders. They could see the question, cited text and dated excerpts. They did not receive outcomes or the mapping of reports to workflows. The agents share a model family. A third agent checked factual support, dates and omissions. These are machine assessments and do not constitute independent human review.
- Each reader gave four historical and three forward-looking marks from zero to four, alongside ten diagnostic checks with source quotations. Historical analysis covers the specific evidence required by each question. The outlook covers the decision and horizon, causal mechanism, and countercase with a reversal signal. The published figures average the two totals across **all** assigned cases. Qualified reports were read. Failed and withheld reports received zero. A release can still have a substantive omission.
- Only after the readers finished did we check outcomes against the later public documents linked in the [event table](astra.csv). Both readers had to identify the same direction for a forecast to earn credit. An unranked or disputed call, failed run or withheld report earns no hit. An outcome without a reliable resolution is excluded from the accuracy denominator on both sides. No subsequent publication was added to a generation packet.
- The stricter diagnostic pass requires both readers to clear 12/16 and 9/12, with no serious error, missing diagnostic or substantive omission. Each also requires at least 3/4 for reconciliation and causal forecasting. This extra measure is reported separately.
- The comparison script checks every event pair and recomputes a two-sided exact sign test on discordant correct calls. The small, deliberately chosen samples and repeated iterations limit generalisation. The test is descriptive.

### Audit trail

Panel 1 had 131 exact matches out of 170 diagnostic grades. One reader interpreted the US core CPI call as unranked. A third reader favoured the interpretation that the report leaned toward an equal or lower monthly reading. Neither assessment earns a hit against the later increase. Panel 2 had 132 exact matches out of 180. A separate assessment of United’s conditional outlook gave 2/4 for direction and horizon. Panel 3 had 151 exact matches out of 190. The readers differed by two points on the amount of credit for conditional timing in the two V1 acquisition reports. They agreed that neither gave a unique preferred outcome. Two additional blind reviews found no material falsehood in those two items. Panel 4 had 144 exact matches out of 170. A third reader scored direction and horizon at 2/4 for each disputed Texas Instruments and American Express item and agreed both forecasts were unranked. We retained both original readers’ marks in all panels.

The receipt audit checked 1,784 dated evidence entries across saved results. The separate factual review checked 360 dated source references in 71 delivered reports. None had a date beyond its cutoff. In the last panel all seven major evidence gaps flagged by the factual review were in V1 reports. This narrower test concerns core support. The main readers also scored omissions in the interpretation and outlook.

The [post-panel code](../../workflow.py) passed the local offline rehearsal on the archived 400-question inputs. The writer received a packet immediately in 398 cases and after a second lookup in two. Ten forced restarts and four intentionally invalid exports exercised the controls. The rehearsal generated no reports or scores and made no provider calls.

One dated AMD transcript in Panel 2 labels an unrelated earnings figure as a future quarter. The [company’s 30 April 2024 release](https://ir.amd.com/news-events/press-releases/detail/1192/amd-reports-first-quarter-2024-financial-results) places that non-GAAP figure in the first quarter. The report did not rely on the anomalous sentence. Source dates and sentence-level accuracy are different checks. Even a complete date audit cannot rule out knowledge from a model’s training.

## Reproduce the public aggregates

```sh
python3 evaluations/financegym_v2/research/paired-confirmation/astra.py
```

The script needs only Python's standard library. It validates the CSV fingerprint, paired endpoints, reader totals, final states, token limits, charges and forecast hits. The saved dated evidence, independent grading packets and generation receipts remain in the private run archive. Replaying those checks requires that archive and the corresponding revision. The public CSV contains no credentials or provider request IDs.
