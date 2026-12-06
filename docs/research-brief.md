# Research brief

**When does dividing financial research among AI agents improve the answer a reader receives?** A financial analyst has to establish what was known on a given date and decide what might follow. ThesisTape records the evidence behind both judgments. A reader can inspect the passages, see what each investigation cost and replay the report.

## One case from question to evidence

On 2 November 2023, a reader could ask what Disney expected to pay for NBCUniversal’s stake in Hulu. Disney had disclosed an expected initial payment of about USD 8.61 billion if the outstanding capital contributions remained unpaid. An appraisal of all of Hulu’s equity above the USD 27.5 billion floor could trigger another payment. The final price was still open. The research agent receives the November 2023 filing. A separate evaluator holds the June 2025 filing so the later outcome can be checked after the answer is written. [Saved memo](../evaluations/disney-sol-gateway/memo.md) · [Agent input](../cases/disney-hulu-2023-11-02/agent/manifest.json) · [Evaluator’s scoring sheet](../cases/disney-hulu-2023-11-02/evaluator/scoring.json)

To check the source hashes, SEC index dates and scoring citations from the repository root, run the following with Python 3.12. It uses only the standard library and the files in this repository.

```sh
python3.12 -m scripts.disney_hulu_case verify
```

## Evidence from completed experiments

| Experiment | Design | Finding |
| --- | --- | --- |
| [Historical financial events](../evaluations/paired/revisions/analyst_product/blind/evaluation.md) | Both configurations attempted the same 24 events. Masked graders assessed the reports before later outcomes were opened. | The team scored 9.55 percentage points below the single analyst on the local quality measure. The paired 90% bootstrap interval was −17.36 to −1.91 points. |
| [FinanceBench financial statements](../evaluations/financebench/evaluation.md) | One question per company across 24 issuers, with the same filing, tools and spending ceiling for each pair. | The team gave 15 correct, citation-supported answers and the single analyst gave 13. The 90% interval for the difference spanned −8.3 to +25.0 percentage points. |
| [FinanceGym submission](../evaluations/financegym/evaluation.md#external-evaluation) | The maintainers graded 400 reports against their withheld rubric. Single Astra produced 340 reports and recovery procedures supplied the other 60. | The maintainers reported **15.9 overall (±0.6 SE), 23.0 pre-cutoff and 4.7 post-cutoff**. Anticipating consequences was the harder task. |

The local event study weighted facts at 50%, reasoning at 25% and forecast direction at 25%. It compared complete configurations with different model assignments. The result supports the choice of a primary analyst for this submission. The contribution of dividing the work among agents remains an open question. [Evaluation protocol](../evaluations/paired/protocol.md) · [Candidate selection](../evaluations/financegym/selection.md)

## Where the system missed evidence

The Canadian demand report of 17 June 2025 cited a Statistics Canada tracker notice for a question about household spending. Two releases were already available. March retail sales rose 0.9% in volume terms, and the first-quarter GDP release reported that final domestic demand had stopped growing. The submitted memo identified an evidence gap and missed that distinction. A reviewer can score three decisions here. Did the system find the releases, interpret them correctly and answer the question? [Original memo](financegym-examples/canadian-demand.md) · [May retail release](https://www150.statcan.gc.ca/n1/daily-quotidien/250523/dq250523a-eng.htm) · [May GDP release](https://www150.statcan.gc.ca/n1/daily-quotidien/250530/dq250530a-eng.htm)

## Proposed study

Give a single agent and a research team the same model version, tools, dated archive, research instructions and total budget per question. The team divides evidence gathering, analysis and review among separate agents. Use fresh historical events and define the question parts and scoring rules before generating either report.

The primary measure would be the fraction of question parts each report answers correctly with dated evidence. Reviewers would score anonymised reports before seeing later outcomes. A separate assessment would compare conditional forecasts with what happened. Report the paired differences and their uncertainty, including missing answers, elapsed time and cost per case. This study would test whether the division of work itself helps.

[Reproduce the submitted reports](../README.md#verify-the-submission) · [System methodology (PDF)](../evaluations/financegym/methodology.pdf) · [Software citation](../CITATION.cff)
