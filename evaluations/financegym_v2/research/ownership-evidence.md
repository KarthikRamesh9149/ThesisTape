# Can ThesisTape substantiate an insider trade?

Fifty-two of the 400 public questions mention insiders, Form 4 or Rule 10b5-1. Ten of the corresponding V1 reports linked to the SEC's EDGAR archive. A link count measures sourcing. It cannot tell us whether each report answered the question. [Public questions](https://huggingface.co/datasets/Rujun/FinanceGym) · [Study results and source links](ownership-retrieval-results.json)

We tested whether a writer could cite the reporting person's actual transaction. In nine earlier cases the writer received at least one verified row for **all 22 combinations of company, transaction code and form table** recorded for the named owners in the study. All 112 selected filing rows matched their original disclosures. Forty concerned the people or family in the questions. The other 72 identified other insiders at the same companies. The study used public sources and made zero model calls. Report quality and forecast accuracy require separate tests. [Six initial cases](../evaluator/ownership-cases.json) · [Three additional cases](../evaluator/ownership-transfer.json)

| Search | Inputs supplied | Verified categories for the named owners | Selected rows checked |
| --- | --- | ---: | ---: |
| Apple, NVIDIA, JPMorgan Chase, Walmart, SoFi and Microsoft | Question, cutoff and issuer name | 15 of 15 | 67 of 67 |
| Amazon, Ford and Costco | Question and cutoff, with no separate issuer name or ticker | 7 of 7 | 45 of 45 |

Neither search received a source URL, accession number, reporting-person ID or later outcome. The retrieval tester used the question itself as its search query and specified Form 4 as the filing type. On the six initial cases, the previous gateway selected 78 passages with zero links to an eligible SEC filing. Both versions used the same questions and issuer-title hints for that comparison. Repeating the nine searches against the live web preserved all 22 categories. Some individual passages changed across live searches. [Per-company results, full receipt hashes and repeat counts](ownership-retrieval-results.json)

## What the audit checks

The reference set comes from the SEC's quarterly bulk tables. The evaluator identifies the issuer, reporting owner, transaction dates, amounts, direction, security and ownership type. One example of each eligible table and code counts toward coverage. The coverage denominator uses filings made before the cutoff day because the bulk table omits acceptance time. A same-day filing can substantiate a passage when its verified acceptance timestamp is eligible. The research gateway receives only dated original disclosures. The quarterly exports remain on the evaluator side. [SEC insider transactions data](https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets)

The audit also opens the cited row in the exact original XML. Some quarterly values are rounded to hundredths. For example, the JPMorgan filing reports 75,000 common shares at 182.7354 per share. The evaluator requires full precision from that row, then checks agreement with the separate export at its precision. A change to 182.7355 fails. The first pass on the three additional companies counted six of seven categories. Nine Amazon rows failed because the original share-class label contained extra spaces. Normalizing only label whitespace recovered all nine from identical saved passages. [JPMorgan filing, Table I](https://www.sec.gov/Archives/edgar/data/19617/000122520824002773/xslF345X05/doc4.xml) · [Verifier regressions](../../../tests/test_financegym_v2_ownership.py)

## What an analyst can infer

The gateway uses the SEC directory to locate a company, rechecks its identity in the dated filing, and checks both its filing date and UTC acceptance date. Within each filing it distinguishes common shares from derivatives, market or private sales from withholding, and direct from indirect ownership. The writer sees the reporting name, security, date, amount, price when supplied, table and relevant footnotes. The trading-plan checkbox describes the filing as a whole. An individual trade's footnote can support a more specific conclusion. [SEC transaction codes](https://www.sec.gov/edgar/searchedgar/ownershipformcodes.html)

The gateway inspects up to 12 filings per issuer. It gives priority to named owners and distinct actions. If an amendment covers the same reporting period, it conservatively uses the latest known correction for that period. These choices support citing examples. Whole-period totals, an absence of trades and an insider's motivation require additional evidence. Outside the historical study, the question text alone yielded a candidate SEC issuer on 31 of the 52 public questions. That count has not been independently graded for issuer correctness. The planner can also supply an issuer name. The study addresses US Form 4 disclosures. [Retrieval implementation](../ownership.py)

## Reproduce the result

Run these from the repository root. The first command downloads four checksum-pinned SEC exports and 71 original filings. The second disables networking and checks the 112 rows against both sources. The compact packet retains only the SEC passages selected for the writer and their provenance. [Frozen packet](../evaluator/ownership_witness/packets.json.gz) · [Replay implementation](../evaluator/ownership_replay.py)

```sh
store=runs/financegym-v2/ownership-proof
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.ownership_replay fetch "$store"
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.ownership_replay verify "$store"
```

For a fresh web comparison, download the reference tables once, then run each search and grade its results. Search providers can return a different selection over time. The frozen packet reproduces the reported selection.

```sh
study=runs/financegym-v2/new-ownership-study
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.ownership_study references "$study"
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.ownership_study fetch "$study"
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.ownership_study grade "$study"
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.ownership_study fetch "$study" --transfer
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.ownership_study grade "$study" --transfer
```
