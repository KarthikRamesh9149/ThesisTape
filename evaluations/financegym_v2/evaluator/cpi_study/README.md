# Can recent core inflation improve a one-month forecast?

**Decision: retain the latest reading as the numerical baseline.** Taking the median of the seven most recent monthly core CPI readings got the *direction* right more often, but increased the average size of the forecast error. It failed the adoption rule set before outcomes were retrieved. The research agent does not use this experiment.

| Forecast pairs | Repeat the last reading | Seven-month median | Mean absolute error, last / median |
| --- | ---: | ---: | ---: |
| All 36 registered pairs | 11/36 directions correct | 19/36 | 0.083 / 0.092 percentage points |
| 30 pairs passing the archive timestamp check | 10/30 | 16/30 | 0.083 / 0.097 percentage points |

Across the 36 pairs the median gained 22.2 percentage points of directional accuracy. The paired 95% interval was +2.8 to +38.9 points. Its average absolute error increased by 0.008 percentage points, with an interval from a 0.019-point reduction to a 0.039-point increase. The 30-pair analysis leads to the same decision. The intervals resample calendar years within each era. Nine calendar years and three eras limit their precision. [Full results, exclusions and era breakdowns](results.json)

## What was fixed before grading

The target is the next month's first reported seasonally adjusted change in US CPI-U excluding food and energy, rounded to BLS's published tenth of a percent. Direction means acceleration, unchanged or deceleration relative to the current monthly rate. One forecast repeats the current rate. The competing forecast takes the median of the seven monthly rates printed together in the current release's Table A. The final column of the table gives the twelve-month change and is excluded.

The anchors are January, April, July and October of 2013–15, 2017–19 and 2021–23. Their next-month target releases are distinct. Neighboring anchors can share months in their seven-month histories. No 2024 transfer-pilot release is included. Passing required a positive lower accuracy interval, lower aggregate mean absolute error, and no deterioration in either metric within any era. [Frozen protocol](protocol.json)

## Source and timing checks

The experiment used the BLS archive index to locate both official editions of each release. The reference month, eight Table A values and embargo time were transcribed programmatically from the official HTML edition. The release's printed embargo date and time were independently checked in the corresponding PDF, using local optical character recognition where the text extraction failed. The predictor ran without network access, with the outcome directory and outcome manifest inaccessible. Its 36 predictions were written and hashed before any target release was downloaded. [BLS archive index](https://www.bls.gov/bls/news-release/cpi.htm) · [Anchor values and source hashes](anchors.json) · [Outcome values and source hashes](outcomes.json)

Each manifest gives the original PDF URL, SHA-256, embargo time, document creation and modification times, and the eight values in printed order. The HTML companion is at the same URL with the extension changed from `.pdf` to `.htm`. Across 72 releases, the PDF text extractor independently matched the full eight-value table row in 17, and PDF narratives independently confirmed the latest monthly value in 71. The remaining table values were read from the BLS HTML editions. Original PDF hashes and creation/modification times were verified for all 72.

The archived file can change after an embargo. Five anchor PDFs and one target PDF carry creation or modification times later than their announced publication time, from two minutes later to nearly two months later. The 36-pair result includes these as registered. The separately labeled 30-pair sensitivity excludes the entire pair if either file is later. This check was added after the registered run. PDF metadata and a publisher's dateline provide evidence about an edition's timing. They cannot independently establish the precise minute its bytes first appeared on a public server. [Per-release timestamp checks](results.json)

## Reproduce

From the repository root, the first two stages use the recorded BLS observations and Python's standard library. The seal stage reads the protocol and anchor manifest only. The grade stage rejects a predictions file whose hash differs from the pre-outcome seal.

```sh
study=evaluations/financegym_v2/evaluator/cpi_study
work=$(mktemp -d)
python3 "$study/replay.py" seal "$work/predictions.json"
python3 "$study/replay.py" grade "$work/predictions.json" "$work/results.json"
cmp "$study/results.json" "$work/results.json"
```

With the project's `pypdf` dependency installed, verify the 72 underlying public documents. The optional `--fetch` flag retrieves missing PDFs from BLS. Omitting it verifies an existing cache offline.

```sh
.venv/bin/python "$study/replay.py" verify-pdfs "$work/pdf-cache" --fetch
.venv/bin/python "$study/replay.py" verify-pdfs "$work/pdf-cache"
```

The study measures one US inflation series at one forecast horizon. The extra correct directions do not establish accuracy on corporate guidance, policy decisions, or FinanceGym's hidden rubrics.
