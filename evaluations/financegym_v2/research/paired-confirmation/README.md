# Can ThesisTape improve on 15.9?

**15 December 2026.** The [latest development study](development.md) covers 42 fresh events. On 40 planned events across several revisions, V2 delivered 11 reports and called nine outcomes correctly. The V1 comparison delivered 39 and called 23 correctly. Each missing report scores zero. The study separates revisions, checks for late sources and measures how often another paid attempt produced a report. The two supplementary events are shown separately. [Assignments](development.csv) · [Replay](development.py)

[Reusing reviewed answers](repair.md) shows what survived in 28 of the 31 unsuccessful cases, which retries could be skipped and how the revised costs compare with the USD 100 limit.

**Earlier evidence, 14 December 2026.** The [fresh paired comparison](confirmation.md) found a delivery and forecasting deficit. V2 returned 5/12 reports against V1’s 11/12. The later four-case check returned no reports. Five of six older failures have since produced a reviewed report. The new evidence includes the [original assignments](prospective.csv), [regression attempts](regressions.csv), [four later failures](unreleased.csv) and [offline verification](confirmation.py).

**Previous comparison, 14 December 2026.** The [delivery study](delivery.md) covers two distinct groups of 12 events. It records all 48 assignments, including nine unreleased V2 reports. The [three original failures from panel 7](delivery.md#known-case-regression-checks) have since produced reviewed reports. The study keeps those retests separate. [Measurements](delivery.csv) · [Reproduce](delivery.py)

**Earlier comparisons, 14 December 2026.** [Two comparisons](validation.md) test delivery and forecast reasoning on 28 events. V2 made 6 correct calls and delivered 9 reports in the last 12 events. The V1 control made 5 correct calls and delivered 11 reports. [Measurements](validation.csv) · [Replay the comparison](validation.py)

**Previous evidence, 14 December 2026.** The [four-panel study](astra.md) records all [96 assignments](astra.csv) on 48 fresh events. The two workflows tied on correct forecasts and V2 released fewer reports. [Replay the measurements](astra.py)

**Earlier comparison.** The [ten-event comparison](fresh.md) found a gain on historical questions but fewer correct calls. Its [measurements](fresh.csv) preserve all 126 assignments across 12 development groups.

**14 December 2026.** The [earlier six-event test](dec14.md) found unresolved delivery and coverage problems. This page records the earlier two-event comparison.

**Update after the masked reviews.** The [updated scorecard](scorecard.md) records the six agent readings, the provider evidence that resolved all ten historical reservations, and the remaining delivery and coverage problems. The comparison below preserves the evidence and accounting available at the time of the paid tests.

**Earlier two-event decision.** This version released one report out of two on each route. The only adaptive release missed an important part of the question. The later code repairs passed local checks but have no new generation or independent grades. Even without a first-place target, this is weak evidence for spending on 400 questions. The [batch runner](../../batch.py) stops when a question remains unresolved after any permitted recovery.

The relevant baseline is the [original submission](../audit.md) with 15.9 overall, 23.0 historical and 4.7 forward. The aim for this decision is a clear improvement on that submission. FinanceGym uses [private item-level rubrics](https://financegym.github.io/#leaderboard). A local reader's score cannot be converted into an official percentage.

## Final development comparison

The [registration](registration.json) identifies the tested commit `8d48470b64da295bff871874f2e4d82ccb7e7200`, workflow, prompt fingerprints, four assignments, cost limits and decision criteria. These were the last two unused development questions from the original design. Both routes had the same date and source permissions, separate web histories and the same maximum of $0.55 per attempt. The order reversed on the second question. Single used Sol throughout. Adaptive used Luna for planning and evidence work and Sol for analysis, writing and review. These are comparisons of whole workflows.

| Question and route | Final result | Historical /16 | Outlook /12 | Generations | Estimated USD | Seconds |
|---|---|---:|---:|---:|---:|---:|
| Airbnb, single | Withheld | 0 | 0 | 6 | 0.135068 | 212 |
| Airbnb, adaptive | Withheld | 0 | 0 | 7 | 0.1344799 | 197 |
| General Mills, adaptive | Complete | 11 | 10 | 7 | 0.1356198 | 279 |
| General Mills, single | Qualified | 12 | 10 | 6 | 0.124548 | 265 |

Every row replayed against its saved responses and web receipts. Both exports were byte-identical to the reviewed versions. The independent reader packet contains two reports, 13 cited excerpts, two absent entries and 20 blank grading rows. The [diagnostic marks](diagnostics.json) are internal. The developer knew the study design, read the reports under anonymous labels and locked grades before checking outcomes. The assignment distinction between complete and qualified describes the internal review decision. A complete report can still omit a financially important answer.

Under the original rule, one single-agent report cleared both score thresholds of 12/16 and 9/12. Neither adaptive report did. On the separate ten-item diagnostic, the General Mills reports earned 13/24 and 11/16 on adaptive and 15/24 and 12/16 on single. Both omitted the change in consolidated operating profit. No report cleared the stricter usefulness test. Adaptive averaged 5.5/16 historical and 5/12 forward across all assigned questions. Single averaged 6/16 and 5/12. The adaptive pair cost $0.2700997 against $0.259616 for single. This sample gives no positive reason to prefer adaptive and is too small to establish superiority for either route.

### Airbnb on 4 August 2023

Both reports were withheld. An explicitly positive growth rate excluding currency effects appeared in parentheses next to reported growth. The parser treated it as potentially negative accounting notation. During revision the adaptive author also marked the exact phrase “the third quarter” as a question period. The validator accepted only the form without the article. Both mistakes interrupted the required answers. An unreleased draft cannot receive forecast credit.

**Outcome audit.** The [June 10-Q](https://www.sec.gov/Archives/edgar/data/1559720/000155972023000015/abnb-20230630.htm) showed $2,484m versus $2,104m. The [September 10-Q](https://www.sec.gov/Archives/edgar/data/1559720/000155972023000020/abnb-20230930.htm) showed $3,397m versus $2,884m. Growth eased from about 18.06% to 17.79%. Rounded releases can make the two rates look equal. There was no acceleration, consistent with the simple no-acceleration baseline.

### General Mills on 22 December 2023

Both reports distinguished price and mix from weaker volume. They correctly recognised that reported and organic sales fell 2%. One used segment results and the other mentioned the impairment. Both missed the complete company-wide comparison that [the dated release](https://investors.generalmills.com/press-releases/press-release-details/2023/General-Mills-Reports-Fiscal-2024-Second-quarter-Results-and-Updates-Full-year-Outlook/) provided. Reported operating profit rose 2% to $812m. Adjusted operating profit was $989m and rose 13% in constant currency. Those growth rates use different adjustments. Profit growth in one division cannot establish either consolidated rate.

**Outcome audit.** Both reports expected reported sales below the same quarter a year earlier. [Fiscal third-quarter net sales](https://investors.generalmills.com/press-releases/press-release-details/2024/General-Mills-Reports-Fiscal-2024-Third-quarter-Results/default.aspx) fell 1%. Continuing the sign of the previous quarter's decline would also have succeeded. This is one observed event, even though two reports addressed it.

## Subsequent repairs

The [replay record](replay-proof.json) preserves eight drafts. The new checks keep the currency label visible and bind only the numeric rate when the same quote explicitly establishes growth on both bases. A negative, unsupported or truncated comparison remains ineligible. A marked period with a leading article must match the question exactly. All 99 previously rendered claim occurrences survived. Four missing passages were recovered across the initial and revised Airbnb drafts. The changed reports would require fresh review. No grade was transferred.

The SEC reader now retains the original bullet comparing reported and adjusted profit. The saved [General Mills exhibit](https://www.sec.gov/Archives/edgar/data/40704/000119312523299294/d660865dex99.htm) supplied two relevant passages to each reconstructed writer input, previously zero. Replaying the preceding day rejected the filing. Earlier parser versions still verify the historical evidence. These are targeted tests of known failures. Neither event remains unseen.

## Cost and permission

| Closed development comparison | Calls | Usage estimate | Released | Useful under original internal rule |
|---|---:|---:|---:|---:|
| [Cisco and New Zealand](../paired-check/README.md) | 27 | $0.5287019 | 2/4 | 1/4 |
| [Housing and Delta](../paired-retest/README.md) | 22 | $0.4759016 | 1/4 | 0/4 |
| [Airbnb and General Mills](receipts.json) | 26 | $0.5297157 | 2/4 | 1/4 |

The costs add across versions. The quality results are separate experiments. The [closed accounting check](../../development_spend.py) matched 75 distinct model responses. Total estimated usage was $1.5343192. Unused capacity of $3.4656808 was retired. No new dispatch remains unaccounted for. The original $0.0095315 in disputed historical charges remains reserved. These figures describe token-based estimates and commitments. They do not establish the live credit balance.

All four final attempts needed a revision and a second review. [Recorded usage](operations.json) attributes $0.200546 of $0.5297157 to those repairs. At the two adaptive attempts' mean, 400 comparable attempts would use about $54.02 before any additional recovery. A stress scenario reserving a further $0.1095 for every other question adds $21.90. Together with $12 contingency that reaches $87.92. The upper bound at the tested $0.55 ceiling for every question would be $220 before contingency. A smaller shared pool requires explicit per-question limits and headroom for unfinished assignments. There is no evidence that one additional recovery would reliably release each withheld report.

## What would change the decision

Start with independent reading of the masked books, including the unavailable reports as zero. Then require fresh matched events on the exact repaired candidate that show usable answers, a grounded outlook and reliable recovery. Compare to V1 on the same questions and dates with the route hidden. Judge the financial meaning and omissions, and report costs for every attempt. Two successful forecast directions for one company cannot establish an improvement over V1. Confirm the older billing evidence and affordable completion before launch. The separate $2 screen compares a fixed team and single Sol, so it cannot establish the adaptive advantage. The six-event adaptive screen would cost at most $3.84 and requires its own authorisation. Neither was run.

### Reproduce the checks

```sh
python -B -m unittest tests.test_financegym_release_evidence tests.test_financegym_development_spend tests.test_financegym_paired_retest tests.test_financegym_announcements tests.test_financegym_change_binding tests.test_financegym_horizon_binding
python -B -c "from evaluations.financegym_v2.development_spend import report; print(report())"
python -B -m unittest discover -s tests -v
```

The first command checks the public evidence and release rules. Original paid replay and the sealed reports need the private local records and the tested checkout. No command grants funding.

## Independent review

The [coordinator command](../../evaluator/repair21/assessment.py) now verifies both the combined book from these three comparisons and the earlier 30-assignment book. Keep the two books separate. The coordinator needs the original private records. Each reviewer needs only a fresh, blank copy of the standalone HTML file or the three original files inside `for-reader`. Keep this analysis, file paths, private key, receipts and all other readers’ work out of the handoff.

Run these commands from the root of the original checkout. Choose a new filename for the form. The tool refuses to replace a file or add anything to the sealed packet.

```sh
packet=runs/dec13-final/all-blind
module=evaluations.financegym_v2.evaluator.repair21.assessment
python -B -m "$module" "$packet" --check
python -B -m "$module" "$packet" --form runs/Review.html
python -B -m "$module" "$packet" --sheet /path/to/returned/scores.csv
```

The reader opens the form offline, reads the instructions, selects a paragraph and its cited passage for each positive grade, and explains each mark. Save a draft before closing. Return only `scores.csv`. For two readers, use `--sheet` twice in the same command. Record reviewer independence and any prior exposure separately. Never use a developer diagnostic as an independent return.

The [verification code](../../evaluator/repair21/comparison_reader.py) checks the private mapping against its fingerprint, reconstructs all 12 assignments from the sealed studies and verifies each release and its excerpts. The five visible reports have 50 grading rows. The seven unavailable reports receive 70 zeros and contribute no human agreement observations. Score summaries stay separate by version and route. The command checks quote locations, while a person must assess relevance and financial meaning. No mark issued here predicts an official percentage.

For the older book set `packet=runs/repair21/reader` and choose a separate output file. The two books have different identifiers and cannot share a response sheet.
