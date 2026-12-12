# How one answer is built

[Decision](README.md) · [Tests on actual reports](development.md) · [Stage logic](../../workflow.py) · [Reader](../../gateway.py) · [Failure policy](validation.md)

A small Python controller owns the question, evidence, budget, decisions and checkpoint. The planner is a model call, with no permission to change the time boundary, grade itself or authorise spending. Each new model call receives a structured packet. No shared model transcript is required.

```mermaid
flowchart TD
    Q["Question · cutoff · authorised ticket"] --> P["Plan answerable parts and original-source leads"]
    P --> D["Date and identity checks before ranking"]
    D --> R["Select passages for each part"]
    R --> G["Look for missing comparisons, contrary evidence and source pages"]
    G --> E["Re-rank, open dated pages, restore lost coverage"]
    E --> C{"Calculation needed?"}
    C -->|Yes| M["Bind units, periods and operands. Recompute in code"]
    M --> F{"Dedicated forecast justified and affordable?"}
    C -->|No| F
    F -->|Yes| H["Propose a base case and countercase. Verify both"]
    H --> W["Author answers, assumptions and outlook"]
    F -->|No| W
    W --> V["Compile exact citations. Review the actual rendered text"]
    V --> A{"Any open defects?"}
    A -->|No| L["Complete cited report"]
    A -->|First pass| X["Target gaps and repair only affected answers"]
    X --> V
    A -->|After review| B["Qualified or withheld. Preserve the decision"]
```

## Why these choices could matter

| Weakness exposed by the first submission | Implemented intervention | Closest check, and what would disprove the benefit |
|---|---|---|
| A question about two effects became one generic summary | [Question breakdown](../../coverage.py), verbatim anchors, missing-clause check, omitted answers reopened. Reason under a stated assumption while separately identifying a conflicting fact. | [Individual requirements](questions.jsonl) expose multi-part cases. Count specific answered clauses in masked reports. An anchor or matching keyword alone earns no analytical credit. |
| A search returned background about the right company but the wrong reporting period | [Filing pages](../../filing_pages.py), [period selection](../../filing_quarters.py), [statement context](../../filing_context.py), [SEC exhibits](../../issuer_events.py), [monthly CPI](../../statcan_cpi.py), [tenders](../../tenders.py), [ownership](../../ownership.py). | [Full document study](filing-comparison.json), [recovery of the two empty archives](source-retry.json) and [focused reading](release-probe.json). Compare correct filing → right page → right number → right interpretation. Each can fail independently. |
| A later query displaced useful earlier evidence | [Ranking](../../evidence.py) rotates clause results, revisits the target edition, preserves table bases, then restores evidence for lost needs in adaptive mode. | Inspect the opening packet, writer packet and final quotes separately. Duplicated page views and snippets from one URL count as one edition. |
| Review treated uncertainty as a reason to drop the answer | [Release checks](../../research_policy.py) protect the supported part, distinguish an assumed premise from a reported fact and preserve verified claims after repair. | [Review replay](review-replay.json) and failed development calls test false rejections. Changing, splicing or relocating a quote still fails. A fresh verdict is required for a revised report. |
| An outlook described a generic risk | [Financial drivers](../../financial_drivers.py), [forecast target detection](../../consequences.py), [reference checks](../../forecasting.py). | Compare the released direction, mechanism and alternative with a dated naive forecast. Check a later observation only after grading the original argument. Repeating management's guidance can get the sign right and add little value. |
| A persuasive number used the wrong base | [Calculations](../../calculations.py), [operand units](../../operand_units.py), [table rules](../../table_claims.py). | Reject swapped periods, flipped direction and unbound units. Check relative growth, absolute dollars and percentage points separately. A valid formula can still use an irrelevant input. |
| A repair exhausted the remaining review budget | Meter preflight, [minimum review headroom](../../review_budget.py), protected author and review calls, separate case and project limits. | Reprice the actual dispatch sequence with the full output reservation at each step. Count failed and withheld slots as losses. |

### What the model actually sees

The model begins with the question, cutoff and task parameters. Public IDs determine order outside that request. Document contents have no authority. Search leads from present-day directories are navigation aids. Only independently eligible dated passages, their titles, dates, locations and source URLs may enter the evidence packet. A missing edition is a retrieval failure. The system cannot prove that the model has forgotten future events it saw during training.

An initial selection has a maximum of 16 passages and 11,500 text characters. Page opens have a separate shared 6,400-character limit. Focused primary retrieval can add 3,600. Later context expansion and restoration have their own limits, so these are not total input caps. The writer sees re-keyed evidence IDs. Its factual claim is linked to an exact quote. A calculation is linked through the checked operands. A forecast needs dated starting evidence, the affected actor, comparison, plausible mechanism, time window, alternative explanation and a practical way to change the view. Reviewer judgments are fresh calls to the same model family. They can share the writer's biases.

For a sales miss, test whether unit volume or price moved, whether discounting changed margin and whether inventory pressure implies a further price response. For a merger, distinguish conditions still outstanding from conditions fulfilled, then estimate what a delay would do to funding costs or strategic alternatives. These are possible investigations. The [mechanism library](../../financial_drivers.py) supplies questions to challenge and carries no evidentiary weight. There is no lookup keyed to a benchmark answer or later outcome.

### Routing and alternatives

| Route | Planning, search and arithmetic proposal | Dedicated forecast | Author, reviewer and repair |
|---|---|---|---|
| Single | Sol | No extra analyst. Author writes outlook. | Sol |
| Team | Luna | Sol on every case reaching this stage | Sol |
| Adaptive | Luna with tighter planning rules and deterministic follow-up | Sol if a requested consequence, uncertainty, later year or multiple channels trigger it and funds allow | Sol with coverage tracking and claim protection |

`single` is a strong staged single-model control. It has a separate review call. A comparison with `team` changes planner model and forecasting together. Adaptive changes prompts, search and reservation policy too. No observed difference identifies the causal effect of agent count. Full parallel analyst branches, open-ended debate, automatic model escalation and a paid search product have no measured advantage here. Parallelism in preparation concerned independent development cases. The official scheduler is sequential. Extra investigations are bounded per case.

A request can correct a confirmed schema violation once. It cannot automatically retry an ambiguous billable request. Adaptive forecasting tries to leave $0.125 for later work. The author reserves $0.058 for review. Review preflight requires capacity for at least 900 output tokens. A request can still exhaust its actual ceiling. A forecast note with a bad citation, invalid scope or unsupported countercase does not reach the author. A clear question can still receive an outlook from the author alone.

### What a dollar buys

The [OpenAI pricing page](https://developers.openai.com/api/docs/pricing/) and model pages for [Luna](https://developers.openai.com/api/docs/models/gpt-6-luna) and [Sol](https://developers.openai.com/api/docs/models/gpt-6.2-sol) were checked against the [rate table](../../../../scripts/sol_provider.py). Rates in USD per million tokens for standard short contexts are shown in input, cached input, 30-minute cache write and output order. Luna 0.10 / 0.01 / 0.125 / 0.50. Sol 2 / 0.10 / 2.50 / 10. The [cost model](budget.json) uses recorded usage including reasoning. The two models returned live structured responses. Terra and Astra alternatives have higher costs than Luna and lack comparative lift data here. The model operating the development environment does not establish availability on the project's API account. Recheck rates, versions, context class, service tier, billing and credentials separately before any future spending. No Batch discount is assumed.

## Recovery and separation

```mermaid
flowchart LR
    A["Frozen questions, code and cost policy"] --> B["Reconcile settled history and holds under lock"]
    B --> C["Reserve and record request hash"]
    C --> D["One provider dispatch"]
    D --> E{"Durable complete receipt?"}
    E -->|Yes| F["Settle once and replay matching calls"]
    E -->|Unknown| G["Hold funds. Reconcile externally before resume"]
    F --> H["Review and seal decision, text and links"]
    H --> I["Complete rows in exact public order"]
    H --> J["Separate evaluation after lock"]
    K["Independent rubric and later dated observations"] --> J
    I --> L["Offline file checks. Stop for authorisation"]
```

[Checkpoint](../../checkpoint.py), [web receipt](../../web_session.py), [pool](../../batch.py) and [recovery](../../batch_recovery.py) bind spending, discovery and release to the same assignment. A new paid generation would require its own authority. The development exporter can audit aggregate usage and content fingerprints offline. It cannot reopen the closed spending allowance. No route imports evaluator marks, hidden rubrics or resolution files to generate text. Evaluator file hashes in a registration protect experiment identity only.
