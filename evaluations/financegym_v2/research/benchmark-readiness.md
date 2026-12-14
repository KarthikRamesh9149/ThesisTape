# Can the next ThesisTape run beat FinanceGym?

**24 November 2026 · Hold the 400-question run.** FinanceGym’s maintainers scored the submitted ThesisTape reports at 15.9 overall, 23.0 on what was knowable at the cutoff and 4.7 on what followed. Gemini-4-carbon with FinanceHarness leads the current three-judge board at 46.0 overall, 65.1 historical and 16.3 forward. The numerical gap is 30.1 overall points. The maintainers’ email does not identify its judge panel, so this comparison cannot establish a same-panel change. The second ThesisTape workflow has no newly generated, independently graded reports. [Official leaderboard](https://financegym.github.io/#leaderboard) · [Leaderboard data](https://github.com/financegym/financegym.github.io/blob/main/assets/leaderboard.js) · [Official grading code](https://github.com/google-research/google-research/blob/b24f2136e8ef405b900b5619760126304f190941/finance_harness/FinanceGym/financegym/judge/aggregate.py)

The following measurements describe the candidate before the retrieval repairs. The follow-up includes all 150 FinanceBench questions, public-source discovery and a retrospective forecast test. [Subsequent repair results](retrieval-and-forecast-results.md)

## Can the researcher find the evidence?

I gave the candidate the correct company filing for each of 24 real FinanceBench questions. It searched the whole PDF using the question’s clauses, then applied its existing page-opening and original-document search. The companies and documents came from a previously registered ThesisTape study. The selector had no access to reference pages or answers. It saved its selections before a separate process opened the authors’ references. [FinanceBench source](https://github.com/patronus-ai/financebench/tree/cc39aeb4afdf33909ee1412188bf89035950c2eb) · [Cohort registration](../../financebench/registration.json) · [Measurements by question](benchmark-audit.json)

| Evidence found | Observed result |
| --- | --- |
| Annotated pages reached in the initial selection | 11 of 28 |
| Annotated pages reached after follow-up | 14 of 28 |
| Companies with all, some, or none of their reference pages | 11 all, 1 some, 12 none |
| Questions with every reference page, by type | 6/8 domain, 3/8 novel, 2/8 financial metrics |

For Best Buy’s three-year average net profit margin, the search opened 17 distinct pages of the correct filing and missed page 56, the authors’ income-statement reference. The median filing across the cohort was 147 pages. Another page may support the answer. A model may also formulate a better follow-up. This test measures a concrete failure in the initial research material, without assuming the final answer would fail. The same selections reproduced for all 24 companies before and after the downloader repair. [Selection and scoring code](../evaluator/benchmark_audit.py)

The earlier event-based test retrieved all the required passages for 69 of 72 criteria on 24 previously reserved events. Both findings matter. The earlier test established that the candidate can recover evidence from those event packets. The full-filing test shows where that strength stops transferring, especially when an analyst needs a row in a long financial statement. [Earlier measurements](../offline-verification.json)

A replay of all 400 submitted questions showed a different bottleneck. For 398 questions, every usable item in the saved primary search came through Wikipedia revisions, Wayback snapshots, or both. Forty had only Wikipedia, and two had no usable passages in that search. An archived page can be an issuer original. Reranking those saved results with the candidate selected a median of six document editions and could not introduce a source absent from the pool. This replay measures the previous search material. [Archive replay counts](benchmark-audit.json)

## Can the gateway retrieve new originals?

The previous default downloader rejected all four recognized publisher domains before making a request. The pilot, which supplies both systems with the same saved PDFs, could pass despite that fault. The repaired gateway sends eligible publisher PDFs through a dedicated downloader and retains the date, edition and content checks. A regression test reproduced the original failure with a real Berkshire release. Separate tests rejected a newer PDF served at an old URL, an oversized body, a partial response, and a changed destination. [Gateway](../gateway.py) · [Regression tests](../../../tests/test_financegym_v2.py)

A repeat of the live search also failed when an archive connection was refused while reopening a source. The gateway now reuses the verified initial archive response when available and proceeds to publisher discovery. A regression test exercised both loss of full text and loss of the archive service. A changed edition still raises an integrity error. [Gateway failure tests](../../../tests/test_financegym_v2.py)

In a live public-source check, all four publishers returned files matching the registered bytes. I also gave the gateway one search per publisher, an empty source library and no target URLs. It retrieved the expected Fed and Statistics Canada releases directly. It missed the targeted Berkshire and Nintendo PDFs. When the evaluator tried the missing links afterwards, all three files met the cutoff checks and yielded 22, 43 and 34 passages respectively. The alternative results included archived Reuters coverage for Berkshire and an archived Nintendo source. Their sufficiency for answering the questions was not graded. [Dated results, queries and source links](publisher-transport-audit.json)

## What would justify spending?

FinanceGym scores 2,464 private expert items across 400 questions. The maintainers found that 86% of forward-looking items received zero in the submitted run. V2 requires a forecast with a direction, mechanism and horizon. We have no measurement yet of how often the new memos anticipate the consequences the experts considered important. [Official rules](https://financegym.github.io/#leaderboard) · [Original submission audit](audit.md)

1. **Improve retrieval before scaling.** Test income-statement and table lookup against annotated pages or independently accepted equivalent evidence on untouched issuers. Separately test discovery with no supplied filings across economic releases, US and international disclosures, and dated independent reporting. The build plan proposes 90% decisive-evidence recall. Record both missed sources and missed pages inside a source. [Retrieval acceptance criteria](v2-build-plan.md)
2. **Use the USD 2 pilot to compare eight memos on four events.** The current paid command loads saved PDFs for both arms. A broader live trial needs its own metered, replayable connection to the gateway exercised here. Blind-grade both workflows’ historical answers and conditional outlooks, count failed reports as zero, and record spend including retries. I exercised the pilot decision with an illustrative input that gave both systems zero historical credit and the team just one extra forecast point on one report. It could advance to a broader trial with a paired interval that includes zero. It cannot authorize a full run. [Funded pilot](../pilot.py) · [Pilot decision and example](benchmark-audit.json)
3. **Require evidence on fresh, open-web questions before 400.** Compare the locked candidate against the original workflow and a strong single agent using the same cutoffs. Report absolute historical and forward grades, unanswered items, and uncertainty by event. The plan proposes 68 historical and 22 forward on a sealed local rubric, with a positive lower confidence bound on the paired gain over the old system. The prospective USD 60 generation allocation also requires measured all-in generation cost at or below USD 0.15 per question. Only a maintainer evaluation can establish the official rank. [Promotion criteria and budget](v2-build-plan.md)

This audit used USD 0 in project API credits. The project ledger records USD 138.9301349 settled and USD 0.008229375 outstanding. After the USD 1 reserve, about USD 0.06 is available under the existing USD 140 cap. The first paid experiment already exceeds that headroom. [Cost record](../../financegym/verification.json)

## Reproduce the audit

Run from the repository root in the project Python environment. The FinanceBench preparation step can download the authors’ pinned files if they are absent. Selection and grading run separately with outbound connections blocked. Only the last diagnostic uses live public search and publisher requests, whose results can change. None of these commands calls a model.

```sh
python -B -m evaluations.financebench.corpus
python -B -m evaluations.financegym_v2.evaluator.benchmark_audit select runs/financegym-v2/readiness-pages.json
python -B -m evaluations.financegym_v2.evaluator.benchmark_audit grade runs/financegym-v2/readiness-grade.json --selection runs/financegym-v2/readiness-pages.json
python -B -m unittest discover -s tests
python -B -m evaluations.financegym_v2.evaluator.benchmark_audit publishers runs/financegym-v2/readiness-publishers.json
```
