# The Canada draft reached the review budget limit

The team started with the original question, a 17 June 2025 cutoff and an empty web search journal. It spent USD 0.0641809 on four model calls and produced a draft using 27 dated passages from 13 source editions. The draft correctly distinguished March retail volumes, up 0.9%, from a preliminary estimate of April retail sales. Its independent review could not start within the assignment ceiling. Under the registered six-part rubric it earned **0/6 released coverage**. The draft remains an internal diagnostic. [Run protocol](../evaluator/canada_retest/protocol.md) · [Scoring sheet](../evaluator/editorial/criteria.md) · [Statistics Canada retail release](https://www150.statcan.gc.ca/n1/daily-quotidien/250523/dq250523a-eng.htm)

The working ceiling was USD 0.094. After the draft, USD 0.0298191 remained. The review request repeated each sentence in the report and the item checklist. It also repeated long archive URLs that the evidence packet already contained. The revised reviewer receives the exact sentences once, with a reading order and a reference to the source for every link. Removing already-executed search queries leaves the original question, the anchored research questions, every source and every material claim in the review.

| Review of the same draft | Original | Revised |
| --- | ---: | ---: |
| Input tokens counted by OpenAI | 10,611 | 8,821 |
| Reservation requested by the meter | USD 0.0535275 | USD 0.0298125 |
| Within the remaining case allowance | No | Yes |

Offline reconstruction reproduced all ten sentences and every hyperlink byte for byte. The new reservation allows 776 output tokens. A separate live reviewer then consumed all 776 tokens, cost USD 0.025402 and returned an incomplete response. The original run retains its zero. [Counted requests and release evidence](canada-review-budget.json) · [OpenAI token-counting documentation](https://help.openai.com/en/articles/4936856-understanding-and-counting-tokens)

All 47 previously usable independent reviews in the sealed test ledger used at least 958 output tokens. The production workflow now requires room for at least 900 before dispatching an independent review. This rejects the observed 776-token call before any generation charge. The USD 0.15 and USD 0.25 case allowances both cover the full 2,700-token request on this exact draft, including the actual cost of the four earlier calls. A complete live grade on the new candidate remains outstanding. [Provider result and funding checks](canada-review-outcome.json)

With the original private run journal, the previous commit history and the pinned public question file, this command replays the paid stages and checks both reservations without making a model call.

```sh
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.canada_retest.diagnose "$questions" | cmp - evaluations/financegym_v2/research/canada-review-budget.json
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.canada_retest.review_outcome "$questions" | cmp - evaluations/financegym_v2/research/canada-review-outcome.json
```
