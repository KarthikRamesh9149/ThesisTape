# What improved before the next FinanceGym run?

**24 November 2026. Hold the 400-question run.** Across 150 public financial questions, the revised reader found every reference page twice as often as its predecessor. The strongest evidence of practical improvement is a calculation: the earlier reader missed Best Buy’s income statement, while the new reader recovered six figures and reproduced the published three-year margin of **2.8%**. The maintainers’ last ThesisTape grade is **15.9 overall**, and the current leader is **46.0**. The revised system still needs blind grades on new reports. [Filing results and calculation](filing-repair-results.json) · [FinanceGym rules and leaderboard](https://financegym.github.io/#leaderboard)

## Finding the evidence inside a filing

The control was the previous registered workflow at `ff9c073`. Both versions received the same questions and the same 84 original filings from 32 companies. Each searched the whole supplied filing, starting with the clauses of the question and using the same standard page-opening policy. Each saved its selected text before the evaluator opened the authors’ references. The selection processes had outbound network and reference-file access blocked. The filing evaluator tests reading ability once the researcher has the right document. [FinanceBench release](https://github.com/patronus-ai/financebench/tree/cc39aeb4afdf33909ee1412188bf89035950c2eb) · [Experiment and evaluator](../evaluator/filing_study.py)

| Questions | All reference pages, previous → revised | All reference passages matched in reader context, previous → revised |
| --- | ---: | ---: |
| Earlier 24 development questions | 11 → 23 | 4 → 17 |
| 104 other questions on those companies | 45 → 79 | 34 → 54 |
| 22 questions from eight other companies | 5 → 20 | 2 → 17 |
| **All 150** | **61 → 122** | **40 → 88** |

The reader now distinguishes a financial statement from an index that mentions its title. It finds complementary tables for ratios and carries a missing operand row forward with its original page citation. In the Best Buy case, fiscal 2017, 2016 and 2015 shareholder earnings were 1,228, 897 and 1,233 million dollars. Revenues were 39,403, 39,528 and 40,339 million. The calculator divided each year’s earnings by that year’s revenue, averaged the three percentages and rounded the answer as requested. The evaluator supplied the calculation plan to test whether the actual passages and calculator were sufficient. A paid pilot will test whether the agent proposes the right plan itself. [Best Buy filing, page 56](https://raw.githubusercontent.com/patronus-ai/financebench/cc39aeb4afdf33909ee1412188bf89035950c2eb/pdfs/BESTBUY_2017_10K.pdf#page=56)

The strict text check requires at least half the reference’s five-word sequences from **every** annotated passage on its cited page. A different presentation of a table or an equivalent page can fail it. JPMorgan’s original reference page was missed even though three returned pages explicitly gave the requested tangible book value per share of $66.56. Conversely, hitting a page can leave out a required row. Reading the entire selected pages would pass this text check on 113 questions. The passages actually returned passed it on 88. The revised system reached 153 of 187 individual reference pages and averaged 17,570 characters of evidence per question, about 7.3% more than before under the same maximum context allowances. [Question-level measurements](filing-repair-results.json)

The eight companies outside development scored 20/22 on strict pages in the first comparison. After inspecting the known Best Buy failure, the final operand-row change held that at 20/22 and moved their passage score from 16 to 17. The final comparison reuses that population. Equivalent pages receive no discretionary credit. [Population, control and selection fingerprints](filing-repair-results.json)

## Discovering original sources

The gateway starts with an empty library in public-web mode. It searches with the task cutoff, follows dated archive leads and checks eligible publisher release series when the index misses. Before admitting a PDF it checks the publisher, edition date, PDF timestamps, printed date, and the hash of the saved bytes. The US GDP series also requires the release-day embargo line, because the URL gives only a month. Source and query receipts are tied to each assignment and available for offline replay. [Gateway](../gateway.py) · [Web search receipts](../web_session.py)

The live test covers nine events from the Federal Reserve, Statistics Canada, Berkshire Hathaway, Nintendo and the US Bureau of Economic Analysis. Each test supplies a financial question, fixed human-written search terms and a topic title. The search receives no target URL. The evaluator checks discovery of the original, selection of that edition and whether the figures or decision wording reached the reader on the same page. All nine delivered the specified evidence, including cases where archived pages returned HTTP 503. Four pinned control PDFs also matched their original hashes. A repeated test initially missed the November 2023 Fed statement when public indexes returned no leads. The dated fallback recovered it with the indexes deliberately empty, using the real publisher PDF. Search results and publisher availability can change. These probes cover five release series and leave broader news, broker research and other jurisdictions unmeasured. [Live results, including required passages, failures and PDF hashes](discovery-repair-results.json)

## Testing the outlook against later outcomes

The writer now receives the explicit forward-looking parts of the question. Specialist suggestions reach the writer only after their supporting quotes have been verified. For a directional question the report must distinguish its main call and alternative. The reviewer checks the actor, comparison, horizon, mechanism and observable evidence that would change the call. A rising input cost, for example, can support a falling margin. [Forecast checks](../forecasting.py) · [Writer and reviewer](../workflow.py)

For the next Fed decision, the writer also gets a simple reference forecast grounded in published policy language. The test spans all 40 scheduled meetings from 2021 through 2025. Each of the first 39 statements produced a forecast for the following meeting. At prediction time the rule saw only each current statement. The evaluator subsequently compared each call with the change in the realized upper bound of the federal funds target range.

| Rule | Correct next decisions |
| --- | ---: |
| Always predict an unchanged target | 22/39 |
| Repeat the last decision | 32/39 |
| Read the statement’s forward guidance | **35/39** |

The rule caught 10 of 11 increases, 4 of 6 reductions and 21 of 22 holds. It improved three calls over repeating the last action. Both methods missed four turns. This retrospective test measures one part of a monetary-policy outlook. Whether complete reports anticipate company earnings, regulation or market consequences still needs independent grading. [Dated predictions, cited passages and misses](policy-repair-results.json) · [Fed statements](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm) · [FRED outcome series](https://fred.stlouisfed.org/series/DFEDTARU)

## Decision before spending

All 12 historical reference passages for the four registered pilot questions now reach the reader from the pinned library. All ten earlier Canada, Teck and Intel passage checks still pass. The first funded experiment would compare the team and a strong single agent over four events, at USD 0.25 per report and USD 2 total. Using `--source-mode public-web` on preparation and grading tests their ability to find the evidence themselves. Both modes share the same funding check and assignment locks. [Offline evidence checks](../offline-verification.json) · [Pilot and grading instructions](../README.md#the-first-paid-decision)

To advance beyond four pairs, all reports must complete. The team must average at least 68% historical and 22% forward credit on these local items, preserve average historical performance against the single agent, improve average forward performance and improve it on at least two events. Even passing that screen only justifies a broader comparison on fresh events. A full run also needs evidence on absolute quality, uncertainty and all-in cost. The current lifetime ledger has about USD 0.06 available for a reservation after the existing reserve. Project API spend on this work was USD 0. [Pilot rule](../pilot.py) · [Validation and budget plan](v2-build-plan.md)

## Reproduce

Run from the repository root with the pinned Python dependencies installed. Public source preparation uses HTTPS. Ranking, arithmetic, grading and verification run offline. The filing commands use a fresh control directory and a shared input cache. The policy evaluator includes the original FRED CSV, compressed and hash-pinned. Prediction denies access to it. Use `fetch-outcomes` in place of `restore-outcomes` to check the live public series when the endpoint is available.

```sh
project_dir=$(pwd)
py="$project_dir/.venv/bin/python"
study="$project_dir/runs/financegym-v2/reproduction"
mkdir -p "$study/control"
"$py" -B -m evaluations.financebench.corpus
"$py" -B -m evaluations.financegym_v2.evaluator.filing_study prepare "$study/filings"
git archive ff9c073 | tar -x -C "$study/control"
cp evaluations/financegym_v2/evaluator/filing_study.py "$study/control/evaluations/financegym_v2/evaluator/"
(cd "$study/control" && "$py" -B -m evaluations.financegym_v2.evaluator.filing_study rank "$study/filings" --output "$study/control.json")
"$py" -B -m evaluations.financegym_v2.evaluator.filing_study rank "$study/filings" --output "$study/candidate.json"
"$py" -B -m evaluations.financegym_v2.evaluator.filing_study compare "$study/filings" --baseline "$study/control.json" --candidate "$study/candidate.json" --output "$study/filing-grade.json"
"$py" -B -m evaluations.financegym_v2.evaluator.benchmark_audit publishers "$study/publishers.json"
mkdir -p "$study/policy"
curl -fsSL 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm' -o "$study/policy/calendar.html"
"$py" -B -m evaluations.financegym_v2.evaluator.policy_study fetch "$study/policy"
"$py" -B -m evaluations.financegym_v2.evaluator.policy_study predict "$study/policy" --output "$study/predictions.json"
"$py" -B -m evaluations.financegym_v2.evaluator.policy_study restore-outcomes "$study/policy"
"$py" -B -m evaluations.financegym_v2.evaluator.policy_study grade "$study/policy" --predictions "$study/predictions.json" --output "$study/policy-grade.json"
"$py" -B -m evaluations.financegym_v2 prepare --source-mode public-web
"$py" -B -m unittest discover -s tests
```
