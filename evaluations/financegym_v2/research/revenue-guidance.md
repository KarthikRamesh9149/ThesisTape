# How well did management guidance forecast the next quarter’s sales?

**Keep the existing forecast workflow.** Across 36 quarters, the midpoint of management’s guidance anticipated the direction of sales every time. Its average error was 3.84%. The adoption rule also required it to beat a seasonal forecast separately at each company. At Amazon, the seasonal forecast was more accurate. Only eight of the 36 results fell inside management’s published range. [Registered protocol](../evaluator/revenue_guidance/protocol.md) · [Results for every quarter](revenue-guidance-results.json)

| Company | Quarters | Average error, management midpoint | Average error, seasonal growth | Average error, repeat last quarter | Correct directions, midpoint / seasonal | Actual inside management range |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Amazon | 12 | 2.24% | 1.30% | 11.55% | 12 / 12 | 3 |
| NVIDIA | 12 | 8.35% | 23.23% | 17.18% | 12 / 8 | 2 |
| Salesforce | 12 | 0.92% | 1.35% | 3.07% | 12 / 11 | 3 |
| All three | 36 | 3.84% | 8.63% | 10.60% | 36 / 31 | 8 |

For example, in May 2022 NVIDIA guided to $8.10 billion of quarterly revenue, plus or minus 2%. It subsequently reported $6.70 billion. Guidance correctly anticipated that sales would fall from the previous quarter, yet its midpoint overshot actual sales by 20.9%. A forecast can get the direction right and still mislead a reader about the size of the change. [Original guidance](https://www.sec.gov/Archives/edgar/data/1045810/000104581022000073/q1fy23pr.htm) · [Original result](https://www.sec.gov/Archives/edgar/data/1045810/000104581022000136/q2fy23pr.htm)

## How the comparison worked

The study enrolled every fiscal quarter of 2023–2025 for three companies that give consolidated US-dollar revenue guidance. At each forecast cutoff, the estimator could read only the preceding release and the two historical releases needed for its calculations. It compared the midpoint with two simple alternatives. One repeated the latest sales figure. The other took sales from the target quarter a year earlier and applied the most recent year-over-year growth rate. We counted a direction as correct when the forecast and the subsequent change from the latest quarter had the same sign. Repeating the last quarter predicted flat sales every time and earned zero direction points. The average error is the mean absolute error as a percentage of each actual result. [Estimation and scoring code](../evaluator/guidance_study.py)

The enrollment and adoption rule were recorded at `f5cd760`, the scoring calculation at `4f0a8e9`, and the complete predictions and release receipts at `978e58c`, before scores were produced. These were retrospective forecasts of public outcomes. During extraction we corrected the reader for NVIDIA’s earnings-release wording and for Salesforce’s practice of printing quarterly and annual guidance in neighboring columns. The three parts of each table quotation identify the printed column header, row label and cell. The endpoints for a percentage tolerance were calculated from the published amount. [Sealed forecasts](../evaluator/revenue_guidance/forecasts.json) · [Original releases, dates, quotations and hashes](../evaluator/revenue_guidance/releases.json)

The search examined 65 original Form 8-K earnings exhibits through March 2026. Fifty-one full fiscal-quarter releases supplied the study history and outcomes. Each exhibit links to an EDGAR index with a filing date and acceptance timestamp. The outcome was the first full quarterly earnings release in this search. An earlier preliminary announcement can differ. We separately matched all 51 release figures to the original Form 10-Q or Form 10-K at their printed precision. For 15 fourth quarters we subtracted the first nine months from the full year. NVIDIA used two different revenue tags in its fiscal 2021 filings, so we checked the consolidated income-statement line in both originals. Using the more precise statement amounts as outcomes preserved the direction counts, the eight range hits and the adoption decision. [Statement amounts and calculation inputs](../evaluator/revenue_guidance/statement-check.json) · [SEC public data](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)

The three companies were selected because they issue guidance. Quarters within each company share business conditions. This study measures sales forecasts for those firms. The registered four-event pilot still has to measure whether the research agents produce better complete reports. [Pilot protocol](../evaluator/cross_domain/protocol.md)

## Reproduce offline

Run this command from the repository root. It verifies the archive digest, reads 141 saved SEC responses, reconstructs the full forecast and statement comparisons and checks the outputs against the sealed files. It blocks network connections and requires no API key.

```sh
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.guidance_replay verify
```
