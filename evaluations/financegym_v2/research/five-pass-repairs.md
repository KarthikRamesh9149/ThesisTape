# Five-pass audit repairs

**24 November 2026.** The earlier audit reproduced a thousandfold scale error, a missed request that two model stages could both overlook, and a forecast rule that called every 2017–2019 meeting a hold. Those failure cases now have regression checks. The remaining decision is whether complete new reports earn better blind grades on both the historical and forward-looking parts of a question. The last organizer score for ThesisTape was 15.9. The leading overall result on the current FinanceGym board is 46.0. [FinanceGym leaderboard](https://financegym.github.io/#leaderboard)

## What changed

| Audit finding | Repair and observed result |
| --- | --- |
| Nintendo’s two original financial releases printed the same forecasts in millions and billions of yen. | The calculator reads each operand’s own unit, checks compatible currencies and records scale conversions in the displayed formula. All four combinations give **28.125%**. The tests also cover a missing scale, conflicting occurrences, different currencies, a linked calculation, rate spreads and multiplication by a percentage. [Forecast notice, page 1](https://www.nintendo.co.jp/ir/pdf/2024/241105_2e.pdf#page=1) · [Financial presentation, page 8](https://www.nintendo.co.jp/ir/pdf/2024/241105_5e.pdf#page=8) |
| The planner and reviewer could both skip Disney’s ownership question. | A check against the original question adds a missing request before search. Each new request gets an answer slot and a witnessed review. With both model stages scripted to overlook ownership, the workflow withheld the memo. When the repair supplied Disney’s 33% figure with its dilution qualification, the memo passed and retained the payment and equity-floor answers. A pair of named financial metrics is also checked for an amount or a documented qualification. [Disney filing, Item 8.01](https://www.sec.gov/Archives/edgar/data/1744489/000174448923000206/dis-20231101.htm) |
| Finding a statement page could still leave out the actual inputs. | The reader uses spare space in the existing excerpt budget for relevant lines from the issuer. On Coca-Cola it found signed dividends of **(7,616) million** on page 66 and shareholder earnings of **9,542 million** on page 63. The resulting payout ratio rounds to **0.80**. A separate regression rejects the **(838) million** equity-income adjustment in the same statement as the dividend payment. Best Buy’s three-year average net margin still rounds to **2.8%**. [FinanceBench public filings and questions](https://github.com/patronus-ai/financebench) |
| The issuer’s release or the preceding comparison was missing. | The public gateway reads dated Euronext announcements for ASML, verifies Amazon’s original earnings PDFs, and can identify an issuer and retrieve an eligible fiscal-period SEC filing. The Fed lookup retains earlier decision passages with their original PDF dates and hashes. For July 2023 the two Fed statements provide the change from **5.00%–5.25%** to **5.25%–5.50%**, a **25 basis point** increase. [June decision](https://www.federalreserve.gov/newsevents/pressreleases/monetary20230614a.htm) · [July decision](https://www.federalreserve.gov/newsevents/pressreleases/monetary20230726a.htm) |
| The outlook checker mistook a negated cut for a forecast and could accept two empty alternatives. | The check evaluates the direction of the requested measure, including explicit holds, negation and conditional drivers. The policy reference distinguishes an unsupported hold comparator from guidance and uses cited prior decisions to interpret the timing of gradual changes. |

## What the measurements show

The filing reader started each question with the correct public filing already identified. A network-isolated process selected excerpts with access to the public answer file and grading directory blocked. A separate process graded the saved selections. The previous candidate below is commit `73fca0b`. The text measure requires at least half the distinct five-word sequences from **each** annotated passage, using shorter sequences for short references.

| Filing measure | Previous candidate | Repaired candidate |
| --- | ---: | ---: |
| Every reference page delivered | 122/150 | **125/150** |
| Every reference passage matched | 88/150 | **93/150** |
| Every reference page, 22 questions from companies outside the original 24-company development cohort | 20/22 | **22/22** |
| Every reference passage, same 22 questions | 17/22 | **18/22** |

Three individual questions gained page coverage and five gained passage coverage. No question lost either measure. Complete passage coverage is still missing on 57 questions. Earlier audits had already examined these companies, so this repeat measures regression and recovery.

Seven natural-language queries started with an empty source library, a cutoff and an entity name. The evaluator checked the passages actually selected for the writer. Both requested facts had issuer, central-bank or SEC support in every case. Four cases repeat the audit. Three exercise other quarters or an additional issuer. The Fed comparison uses its earlier statement, and the ECB evidence comes from a dated snapshot of its own website. All nine previously registered publisher probes also delivered their expected passages. Four known-URL downloads matched the registered bytes. A separate offline replay reopened seven prior Fed statements and rejected a modified PDF. A source hit measures availability to the author. A newly generated memo can still misinterpret it. [Frozen questions](../evaluator/issuer-questions.json) · [Passage receipts](five-pass-repair-results.json)

| Next scheduled Fed decision | Policy reference | Always hold | Repeat previous action |
| --- | ---: | ---: | ---: |
| 2017–2019, previously audited | **15/23** | 13/23 | 7/23 |
| 2021–2025, existing development study | **35/39** | 22/39 | 32/39 |
| 2020, separate transfer study | **5/6** | 5/6 | 5/6 |

In 2017–2019 the revised rule anticipated three of seven increases and two of three cuts. The old rule missed all ten changes. In the 2021–2025 study the rule got three of seven changes in direction right, the same count as always forecasting a hold. In 2020 it missed the decline between January and April. The forecast horizon is the next scheduled meeting. The two intervening emergency decisions in March become available to subsequent forecasts after publication. The 2020 dates and horizon were fixed before grading. Predictions and their hashes were written before fetching the FRED outcomes. This small transfer sample supplies no evidence of an advantage over a hold rule in that period. No corporate forecast accuracy or official V2 score was measured. [Federal Reserve meeting history](https://www.federalreserve.gov/monetarypolicy/fomchistorical2020.htm) · [FRED upper target rate](https://fred.stlouisfed.org/series/DFEDTARU)

## Reproduce the checks

Use the project Python environment from the checkout root. These commands require the registered public source files, cached FinanceBench extracts and the historical replay inputs described in the project guide. The two fetch steps and the outcome download use free public HTTPS. Model credentials are unnecessary. Generate predictions before fetching outcomes. Each tool writes receipts beneath the chosen output folder.

```sh
R=runs/five-pass-recheck
mkdir -p "$R"
python -m unittest discover -s tests -p 'test_financegym_v2_five_pass.py'
for seed in 19 29 47 73 83; do
  PYTHONHASHSEED="$seed" python -m unittest discover -s tests || exit 1
  PYTHONHASHSEED="$seed" python -m evaluations.financegym_v2 verify --output "$R/verify-$seed.json" || exit 1
done
python -m evaluations.financegym_v2.evaluator.unit_study --output "$R/nintendo.json"
python -m evaluations.financegym_v2.evaluator.issuer_study fetch "$R/issuer"
python -m evaluations.financegym_v2.evaluator.issuer_study grade "$R/issuer"
python -m evaluations.financegym_v2.evaluator.filing_study rank runs/financegym-v2/repair/filings --output "$R/selection.json"
python -m evaluations.financegym_v2.evaluator.filing_study compare runs/financegym-v2/repair/filings --baseline runs/financegym-v2/repair/baseline-fast.json --candidate "$R/selection.json" --output "$R/filings.json"
python -m evaluations.financegym_v2.evaluator.policy_study predict runs/financegym-v2/repair/policy --output "$R/forecasts.json"
python -m evaluations.financegym_v2.evaluator.policy_study grade runs/financegym-v2/repair/policy --predictions "$R/forecasts.json" --output "$R/policy.json"
python -m evaluations.financegym_v2.evaluator.policy_transfer fetch "$R/transfer"
python -m evaluations.financegym_v2.evaluator.policy_transfer predict "$R/transfer"
python -m evaluations.financegym_v2.evaluator.policy_transfer fetch-outcomes "$R/transfer"
python -m evaluations.financegym_v2.evaluator.policy_transfer grade "$R/transfer"
python -m evaluations.financegym.evidence verify runs/step6-research/maintainer-intake/benchmark_400_public.jsonl
python -m evaluations.financegym.spend
python -m evaluations.financegym_v2 prepare
python -m evaluations.financegym_v2 prepare --source-mode public-web
```

The full 313-test suite passed five times with different Python hash seeds. All five offline verification exports matched the committed export byte for byte. The archived 400-report submission replayed successfully. Across those reports all 1,430 search receipts honored their cutoff, all 7,335 source entries passed the date checks, and five evaluator-only editions stayed isolated. These checks consumed **$0 in project API credits**. The estimated ledger leaves **$1.061635725** under the existing $140 lifetime cap before the launcher's $1 reserve. The registered **$2** pilot remains blocked. A funded, blind comparison of new reports is the next checkpoint. [Recorded verification](../offline-verification.json) · [Pilot design and funding](../README.md)
