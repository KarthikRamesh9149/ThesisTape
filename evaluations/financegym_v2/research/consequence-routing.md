# Which financial consequences reach the writer?

On 64 public questions reserved for the latest change, the workflow carried forward 43 of 65 annotated future effects, up from 39. It fully covered 28 of the 43 questions that called for an outlook, up from 25. The remaining 22 missed targets still matter. An independent grade of the finished reports is needed to measure whether the forecasts are accurate. [Protocol frozen before editing](../evaluator/consequence_routing/transfer.md) · [Results by question](consequence-transfer.json)

A question can ask how a policy will affect both investment and hiring without using the word “forecast.” The workflow now identifies each requested effect in the original question and supplies its wording to the evidence researcher, forecast specialist, author and independent reviewer. Newly discovered obligations also reach the revision and second review. The agents still read the entire question. A request to quote an earlier management forecast stays a historical task.

| Earlier experiments | Requested future effects routed, previous → revised | Historical questions incorrectly routed, previous → revised |
| --- | ---: | ---: |
| First validation, 48 public questions | 3/27 → 24/27 | 0/16 → 0/16 |
| Fresh confirmation after the corrections, 48 more questions | 3/45 → 33/45 | 2/10 → 0/10 |
| Production planner, first 24 validation questions | 4/15 → 13/15 | 3/9 → 0/9 |

The first validation used the candidate frozen at `f4e0b95`. It missed the conditions for a successor product to sustain a valuation and for a deal to close. It also dropped the verb “offset” from a margin target. After those corrections the same 27 targets all matched. On fresh confirmation, the revised rule identified 20 of 27 explicitly or implicitly forward-looking questions. Seven were missed, including a possible sovereign downgrade and the link between a leading indicator and recession risk. Of 11 ambiguous questions, two were routed. These counts use project judgments of what the user asked. [Original labels and procedure](../evaluator/consequence_routing/protocol.md) · [First validation](consequence-validation.json) · [Confirmation](consequence-confirmation.json)

The planner received the question and cutoff for each of its 24 calls. One first response failed the plan contract and earned zero. The 24 calls cost an estimated USD 0.008909. On those same first responses, the latest workflow routed 15/15 targets, up from 13/15. On the previously examined 48-question confirmation it routed 45/45, up from 33/45. These two comparisons include development examples. [Saved plans](../evaluator/consequence_routing/plans.json) · [Confirmation protocol](../evaluator/consequence_routing/confirmation.md) · [Spend records](test-charges.json)

The fresh 64-question set excludes all 120 questions in the earlier study. The developer labeled the requested effects using only the question and cutoff. The evaluator and labels were committed at `3bd8f69`, and the earlier router’s outputs were sealed at `680e150` before the replacement router was committed at `0b311c9`. One of 16 historical questions was routed incorrectly on both versions. Historical passages carried forward as forecasts fell from five to three of 64. Neither version routed any of the five ambiguous questions. These counts use the developer’s labels. [Frozen labels and test](../evaluator/consequence_routing/transfer.md) · [Per-question differences](consequence-transfer.json)

Set `questions` to the pinned public JSONL. Run the first command on the current checkout. The two earlier studies reproduce from revision `d9ee690`.

```sh
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.consequence_transfer "$questions" | cmp - evaluations/financegym_v2/research/consequence-transfer.json
# Historical comparisons at d9ee690
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.consequence_study "$questions" confirmation | cmp - evaluations/financegym_v2/research/consequence-confirmation.json
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.consequence_study "$questions" validation --plans evaluations/financegym_v2/evaluator/consequence_routing/plans.json | cmp - evaluations/financegym_v2/research/consequence-planner-results.json
```
