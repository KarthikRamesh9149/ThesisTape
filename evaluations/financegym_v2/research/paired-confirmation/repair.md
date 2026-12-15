# What can we keep when a report fails review?

**15 December 2026 · Offline results.** In the [last paid study](development.md), 31 of 42 V2 attempts produced no report. Those cases accounted for USD 10.56 of the USD 13.08 spent on V2. Replaying the original evidence and reviews identified **57 direct answers containing 107 cited claims across 28 of those 31 cases**. The remaining three had direct marks only for parts of their outlook.

Each case keeps its original grade. A direct mark means that the first workflow’s reviewer accepted that answer. It can still be wrong. These sections are private working material and the full report has to pass review before release.

## How the next correction works

1. Keep the original answer text, quotes, source identifiers and checked calculations. A claim’s fingerprint covers the text, citations, source hashes and calculation dependencies. If a new question part belongs under an accepted answer, the writer can add a claim there. Removing the earlier claim blocks release.
2. Give the researcher only the missing parts. For each gap, reuse dated passages and allow up to two new queries across the report. Add at most four passages totalling 2,400 characters, sharing a single passage ID when it helps several answers. A calculation with identified operands goes back to the calculator. An unsupported number suggested by a reviewer cannot seed a search.
3. Ask the writer for the affected answers and any outlook components that need revision. Keep every original passage and calculation available. Expand each compressed citation to check that its original destination is recoverable.
4. Review the entire revised report. If the budget cannot cover a correction and review, retain the last reviewed draft privately. A separate writer with no search or calculation tool cannot resolve a request for a new source or supply a missing calculation when there are no checked results. Skip that attempt.

## Evidence from replay

The private replay verified 42 original primary runs against their recorded prompts, sources and responses. On the 37 corrections, the new search policy requested the same query groups in 36 cases. For the differing group, only previously available local candidates were eligible. The selector added 109 passages. Selection alone does not show that any particular gap was answered.

Two further checks used the original dated SEC exhibits. The new issuer lookup matched a directory entry with reversed initials for [D.R. Horton](https://www.sec.gov/Archives/edgar/data/882184/000088218424000034/a6302024exhibit991.htm). The new exhibit reader resolved a number-only link on the same row as the earnings release description for [Freeport-McMoRan](https://www.sec.gov/Archives/edgar/data/831259/000083125924000036/a3q2024exhibit991.htm). The writer received four additional sections covering orders, closings, backlog and guidance for the first case and two covering operating volumes and guidance for the second. These checks did not generate or grade new reports.

## What the budget would cover

Of the original paid recovery attempts, 12 met the new skip rules. They cost USD 1.237604 and none produced a released report. Across 158 saved writing and review requests, serialized size fell 13.2%. The correction writer’s 37 requests alone shrank 35.7%. All 79 review inputs reproduced the original memo text and links exactly.

| Events used to scale costs to 400 | Original spend rate | Skip ineligible retries only | Also scale input costs by request size |
| --- | ---: | ---: | ---: |
| Last eight planned events | $107.61 | $101.67 | $97.57 |
| Two supplementary events | $104.49 | $104.49 | $101.02 |
| All 42 events across revisions | $124.53 | $112.75 | $108.59 |

The first column uses the original recorded costs including failures. The second subtracts each excluded recovery once. For the third, each saved primary request keeps its historical passages, model, output cost and cache price mix. The estimate multiplies its input cost by the ratio of new to old serialized bytes. To allow room for references, the estimate lists all previously added passage IDs under every requested gap. The search replay above is a separate test. The estimate takes no credit for smaller search results or shorter recovery requests.

Bytes are a proxy for tokens. Generated answers, cache hits, reviewer decisions, retries and peak reservations can change. The eight events include seven missing reports. The apparent USD 2.43 margin cannot establish that 400 useful reports fit within USD 100. A fresh, independently graded comparison must measure delivery, historical analysis, forecast quality, cutoff compliance and full cost including failed attempts before a launch decision. The official V1 score remains 15.9.

## Reproduce the totals

Run these commands from the repository root. The [case measurements](repair-cases.csv) and [request sizes](repair-requests.csv) are bound to the [paid study](development.csv) by event and round. The script verifies all three files and recalculates the table. Raw requests, reports and provider receipts remain private.

```sh
python3 -B evaluations/financegym_v2/research/paired-confirmation/repair.py
python3 -B -m unittest tests.test_financegym_development_study
```
