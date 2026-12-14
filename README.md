# ThesisTape

ThesisTape produces financial research memos using information available on a chosen date. It searches company filings, economic releases and archived web pages. Readers can follow a claim to its source passage, inspect the model cost and replay the saved report.

[Project overview](docs/research-brief.md) · [Read a submitted memo](docs/financegym-examples/intel-altera.md) · [Replay the 400 reports](#verify-the-submission)

## FinanceGym submission

FinanceGym’s maintainers reported the following scores for the **400 reports submitted on 20 November 2026**. The first score measures overall rubric performance. The other two distinguish what the reports established by the cutoff from how well they anticipated what followed.

| Overall | Pre-cutoff | Post-cutoff | Estimated model cost per question |
| ---: | ---: | ---: | ---: |
| **15.9** (±0.6 standard error) | **23.0** | **4.7** | **USD 0.2259** |

The largest weakness was forward-looking analysis. All 400 reports can be replayed, and 120 lack a dedicated Outlook section. The full evaluation explains the grading source, release decisions and USD 90.38 in estimated model costs across benchmark attempts. [Results and limitations](evaluations/financegym/evaluation.md) · [Submitted reports (JSONL)](https://raw.githubusercontent.com/KarthikRamesh9149/ThesisTape/6c04ea66823dbb2f94551c081cf69b936156d820/evaluations/financegym/results/answers.jsonl)

### Read two submitted reports

| Report | What to inspect |
| --- | --- |
| [Intel’s Altera divestiture, 20 August 2025](docs/financegym-examples/intel-altera.md) | The memo distinguishes an agreed sale from cash received and explains what would have to happen for Intel’s competitive position to improve. |
| [Canadian domestic demand, 17 June 2025](docs/financegym-examples/canadian-demand.md) | The memo cites a Statistics Canada tracker notice. Its missing retail and demand figures make it a useful example of how a dated citation can still leave a question unanswered. |

Both are the original submitted texts. [Sample task IDs and hashes](docs/financegym-examples/README.md) · [Contemporary releases the Canada memo missed](docs/research-brief.md#where-the-system-missed-evidence)

## V2 development results

**V2 has no official score.** In [two development comparisons](evaluations/financegym_v2/research/paired-confirmation/delivery.md), the adaptive workflow delivered 9 of 12 reports on corporate and US economic events, then 6 of 12 on transactions, strategy and international data. It matched V1 on correct forecasts in the first group and trailed it in the second. Both comparisons count missing reports as zero.

The [three undelivered cases in the first group](evaluations/financegym_v2/research/paired-confirmation/delivery.md#known-case-regression-checks) now have reviewed reports. The original grades are unchanged. Consistent delivery on new questions remains the main obstacle to a full run.

[Latest 48 assignments](evaluations/financegym_v2/research/paired-confirmation/delivery.csv) · [Reproduce the results](evaluations/financegym_v2/research/paired-confirmation/delivery.py) · [Earlier 28 events](evaluations/financegym_v2/research/paired-confirmation/validation.md) · [First 48 events](evaluations/financegym_v2/research/paired-confirmation/astra.md) · [Readiness review](evaluations/financegym_v2/research/repair21/README.md) · [FinanceGym leaderboard](https://financegym.github.io/#leaderboard)

[Original architecture and model costs](ThesisTape-Architecture.pdf) · [Original workflow diagram](ThesisTape-Architecture.png) · [V2 workflow and routing](evaluations/financegym_v2/research/preparation/architecture.md) · [How the FinanceGym candidate was selected](evaluations/financegym/selection.md)

## What the agent comparison found

On **24 matched financial events**, the single analyst scored **79.7%** on the local evaluation and released **24/24** reports. The multi-agent team scored **70.1%** and released **22/24**. Each received the same dated documents and a USD 0.30 ceiling per event. Both anticipated the correct direction in 7 of 16 forward-looking cases. The project selected the single analyst as its primary FinanceGym researcher and used other configurations for recovery. [Paired results and uncertainty](evaluations/paired/revisions/analyst_product/blind/evaluation.md) · [Selection rule](evaluations/financegym/selection.md)

## How ThesisTape works

Both the single analyst and the team request passages from an archive bound to the question’s cutoff. In the team, researchers look for supporting and contrary evidence, an analyst drafts the memo, and a reviewer checks material claims. The run records the source editions, calculations and model usage alongside the final text. [Dated retrieval](scripts/temporal_web.py) · [Research engine](scripts/research_desk_agent.py) · [Report verifier](evaluations/financegym/evidence.py)

## Run the analyst desk

The saved example opens a memo about proposed US financing for TSMC Arizona. Select a numbered citation to inspect the passage behind a figure, or export the memo as Markdown. Exploring this example uses zero model calls. [Read the TSMC case on GitHub](evaluations/open_research/tsmc/evaluation.md)

![ThesisTape displaying the proposed TSMC grant and loans beside the dated government passage that supports those figures.](docs/media/analyst-desk.png)

```sh
git clone https://github.com/KarthikRamesh9149/ThesisTape.git
cd ThesisTape
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-baseline.txt -r requirements-retrieval.txt
.venv/bin/python -B -m scripts.analyst_desk --port 8765
```

Open [the local desk](http://127.0.0.1:8765/). The [research guide](docs/research-guide.md#ask-a-historical-finance-question) covers live investigations and spending limits.

## Verify the submission

From the repository root with the Python environment above, download the pinned questions once. The verification command then runs offline without an API key.

```sh
mkdir -p runs
curl -fsSL 'https://raw.githubusercontent.com/google-research/google-research/c878a53ec1764bcb91a6178dc5c315202a3b5fa2/finance_harness/FinanceGym/data/benchmark_400_public.jsonl' \
  -o runs/benchmark_400_public.jsonl
.venv/bin/python -B -m evaluations.financegym.evidence verify runs/benchmark_400_public.jsonl
```

A successful replay returns `"replayed_published_reports": 400` and the submission’s SHA-256. It checks the saved wording, dates, citations and recorded model usage. FinanceGym holds the grading rubrics. [Verification on GitHub Actions](https://github.com/KarthikRamesh9149/ThesisTape/actions/workflows/verify.yml) · [Artifact hashes](evaluations/financegym/results/manifest.json) · [Browse all reports offline](evaluations/financegym/README.md#browse-the-reports-offline)

### Run the research team

Follow the [team walkthrough](docs/research-guide.md#run-the-research-team) to replay how the filing and contrary-evidence researchers handled Disney’s Hulu acquisition. The [architecture plan](ThesisTape-Architecture.pdf) describes the roles and routing.

### Run the single-Sol baseline

The [single-agent walkthrough](docs/research-guide.md#run-the-single-sol-baseline) reproduces the saved Disney memo. The [agent’s source manifest](cases/disney-hulu-2023-11-02/agent/manifest.json) identifies the SEC filing it could use on 2 November 2023.

Maintained by [Karthik Ramesh](https://github.com/KarthikRamesh9149). [Cite the software](CITATION.cff)
