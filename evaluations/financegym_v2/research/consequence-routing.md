# Which financial consequences reach the writer?

In 24 production plans, the revised workflow sent 13 of 15 requested future effects to the writer’s planning context. The previous rule sent four. Both were evaluated on exactly the same model outputs. This measures which topics the research workflow carries forward. A separate experiment must measure what a completed report says and whether the forecast proves correct. [Saved plans](../evaluator/consequence_routing/plans.json) · [Results by question](consequence-planner-results.json)

A question can ask how a policy will affect both investment and hiring without using the word “forecast.” The workflow now identifies each requested effect in the original question and supplies its wording to the evidence researcher, forecast specialist, author and independent reviewer. Newly discovered obligations also reach the revision and second review. The agents still read the entire question. A request to quote an earlier management forecast stays a historical task.

| Question set | Requested future effects routed, previous → revised | Historical questions incorrectly routed, previous → revised |
| --- | ---: | ---: |
| First validation, 48 public questions | 3/27 → 24/27 | 0/16 → 0/16 |
| Fresh confirmation after the corrections, 48 more questions | 3/45 → 33/45 | 2/10 → 0/10 |
| Production planner, first 24 validation questions | 4/15 → 13/15 | 3/9 → 0/9 |

The first validation used the candidate frozen at `f4e0b95`. It missed the conditions for a successor product to sustain a valuation and for a deal to close. It also dropped the verb “offset” from a margin target. After those corrections the same 27 targets all matched. On fresh confirmation, the revised rule identified 20 of 27 explicitly or implicitly forward-looking questions. Seven were missed, including a possible sovereign downgrade and the link between a leading indicator and recession risk. Of 11 ambiguous questions, two were routed. These counts use project judgments of what the user asked. [Original labels and procedure](../evaluator/consequence_routing/protocol.md) · [First validation](consequence-validation.json) · [Confirmation](consequence-confirmation.json)

The planner received the question and cutoff for each of its 24 calls. One first response failed the plan contract. That position earned zero, with no paid retry. The 24 calls cost an estimated USD 0.008909. The receipt-backed replay reproduced all 24 statuses without constructing a provider. The model-writing and answer-grading stages were outside this experiment. [Confirmation protocol](../evaluator/consequence_routing/confirmation.md) · [Spend records](test-charges.json)

To reproduce the current routing comparisons offline, set `questions` to the pinned public JSONL and run these commands from the project root.

```sh
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.consequence_study "$questions" confirmation | cmp - evaluations/financegym_v2/research/consequence-confirmation.json
.venv/bin/python -B -m evaluations.financegym_v2.evaluator.consequence_study "$questions" validation --plans evaluations/financegym_v2/evaluator/consequence_routing/plans.json | cmp - evaluations/financegym_v2/research/consequence-planner-results.json
```
