# 30 assignments and 44 specialist proposals

[Funding decision](README.md) · [Per-stage record](audit.json) · [Entry versus candidate](compare.json) · [Original evidence extracts](../preparation/quality-excerpts.json) · [Original grading](../preparation/development.md) · [Targeted challenges](diagnostics.json)

**The largest risk is losing an entire report.** Ten of the first 24 attempts had no release. Three of six targeted repeats had no release. Among 22 revisions only ten ended in a release. A review can be right to withhold a misleading answer, even when some of the objections against that answer are wrong.

## How to read the records

The number in the first column is `attempt` in [audit.json](audit.json), sorted by original path, independent of execution order. A, S and T mean adaptive, single and team. Single used Sol throughout. Team and adaptive used Luna for planning and evidence work, Sol for the specialist when used, author and separate reviewer. Each call's actual model and reservation are recorded. State and usefulness are the **old** results. Every change to a prompt, rendered text or retrieval context requires fresh generation and review. Nothing here upgrades a release. A partial address can earn credit under the original standard yet fail the new challenge.

[Reconstruction](../../evaluator/repair21/capture.py) runs each of five original code versions against its own checkpoint and stored searches, validating the stage, request and output. The local files `runs/repair21/{challenge,discovery,extension,revision,recovery}.json` contain the search jobs, returned editions, locators, dates and passage hashes, needs, actual stage packets, operations, original draft, objections, patch, exact rendered text and recheck. The original saved gateway data and terminal exports remain under `runs/financegym-v2/dec12-quality`. The audit binds each reconstruction by digest. It reports model, timing, cost, unresolved amount, evidence counts and context hash at each applicable stage. A source retrieved in a search is distinct from an admitted passage, a rendered citation and evidence that entails the assertion. Original material that never reached the journal cannot be reconstructed.

### Where the fixes live

| Check | Implementation and test | Evidence on saved data and boundary |
|---|---|---|
| Coverage | [Research policy](../../research_policy.py), [workflow](../../workflow.py), [analysis and bridge checks](../../assurance.py). Test `wrong_calculation_scope` and the exact [draft comparison](compare.json). | Seek a missing level, unit, comparative base or conflicting driver before rewriting. The new offset check flags three recorded drafts. A valid figure or two monetary strings can still leave the economic bridge incomplete. |
| Reading | [Dependency reader](../../dependencies.py), [dated regulator path](../../cma_documents.py), [CPI](../../statcan_cpi.py) and [table claims](../../table_claims.py). Tests `dependencies_isolate_publisher_and_edition`, `scoped_units` and `quoted_header_must_have_six_consecutive_dates`. | More table context, unchanged time gate. Additional passages cannot fix an absent original. A correct table heading cannot make a wrong row valid. |
| Binding | [Decode and assessment](../../workflow.py), [review witnesses](witnesses.json). Tests `typed_redundancy`, `months` and `unlocated_foreign_objection_cannot_license_edit`. | Coalesce identical allowed duplicates only. Conflicts, unknowns and absent evidence still fail. A local quote is necessary but cannot prove the interpretation. |
| Repair | [Proposition tracking](../../assurance.py), [bounded edit](../../workflow.py). Tests `flip`, `partial_append_preserves_whole_proposition`, `bad_edit_cannot_turn_anchor_into_negation` and `optional_edit_never_skips_verification`. | Reattach locked claims verbatim, bind full calculation inputs, refresh the outlook when the premise changes, restrict edits to diagnosed defects and recheck the final report. Economic contradictions can survive simple literal checks. |
| Forecast | [Scope and handoff](../../workflow.py), tests `one_sided_lead` and [policy reversal replay](policy.json). | Check each side separately. Pass a single good side only as a prompt for investigation. Never publish it as a balanced forecast by itself. |
| Cost | [Window control](../../evaluator/repair21/window.py), [recovery tests](../../../../tests/test_financegym_window21.py). | Preserve uncertain amounts and fail closed. There is no dispatch route in the new window. |

## Case register

For each row the first concrete defect or residual weakness is followed by the appropriate correction and what the replay still leaves unresolved. Numbers such as R2 refer to the original report's own requirements. The columns `before` and `after` in each audit step list failed checks on that historical review. They compare its contemporaneous code with current checks. Only [compare.json](compare.json) measures the additional change since `3591473` on identical drafts.

| ID | Case and old status | First failure or weakness | Check, replay finding and remaining task |
|---|---|---|---|
| 01 | Apple A · withheld | Draft lost the possessive quarter marker and the monetary comparison. A yes-to-no edit then left the opposite condition in three dependent items. | Binding accepts the exact quarter. Coverage still requires changes, and repair must reverse the invalidator too. R4, alternative and reversal stayed textually identical yet ceased to fit. No release. |
| 02 | UK pay A · complete | Evidence and writer gave 5.1% without clearly distinguishing pay population and measure. | Coverage now asks for metric basis. Verify private sector versus all employees and regular versus total pay. Pay-to-services mechanism survives, scope needs a reader. |
| 03 | Apple S · **qualified, not useful** | Writer gave segment levels without the requested changes. Both passes lacked the bridge even with P2 available. | Both now trip the missing comparison. Use $2,960m Services gain against $5,371m iPhone decline. Roughly 55% covered, $2,411m left. Reconcile another $1,672m decline to the group. |
| 04 | US payrolls S · complete | The gain of 206,000 and combined prior cuts of 111,000 were informative. Breadth and contrary signal lacked a measured threshold. | Retain the dated inputs and survey distinction. Forecast needs a contrary leading indicator. No reproduced structural failure. |
| 05 | US payrolls T · withheld | Reasoning inferred weak breadth from a list of winning industries. R1 corrected, R2 failed on recheck. | Right to challenge. Repair preserved R2's words. Require a diffusion or contribution measure, or qualify the inference. A list cannot support the breadth claim. |
| 06 | UK pay T · complete | Writer described sticky pay without the matching series. | Coverage check seeks the labelled wage series. The stricter wage item stays zero. Policy analysis alone cannot fill it. |
| 07 | NVIDIA A · withheld | Specialist's $30bn figure lay outside its cited quote. The recheck also rejected adjacent support in R1 and R2. | Keep the number blocked. Replaying local witnesses removes both spurious objections, a change already present at entry. Check actual contribution and margin consequences on fresh text. |
| 08 | Fed A · complete | Planning let a description of elevated inflation stand in for a trend. | Coverage needs the comparable inflation reading. Credit tightening mechanism retained, magnitude needed to substitute for a hike is still weak. |
| 09 | ASML A · complete | Initial period and unit context obscured the guidance comparison. | Reading now admits the correctly scoped fourth-quarter pair. Recheck previously passed. Quantify the amount of constrained shipments needed to miss guidance. |
| 10 | NVIDIA S · review failure | Draft did not establish incremental contribution. Exact duplicate C8 in both recheck outputs caused a format stop. | Binding decodes the duplicate, leaving R1 and R4 challenges. This removes a parsing failure only. No assumption that a paid recheck would pass. |
| 11 | Fed S · complete | Reasoning reached too far back for the policy comparison. First R2 objection clears on saved checks. | Retrieve the immediately preceding policy wording and relevant prices. Recheck was clean. A rate decision alone does not establish a price trend. |
| 12 | ASML S · complete | Strongest targeted example. Comparable sales, orders and guidance hurdle. Risk of customer acceptance delay underdeveloped. | Preserve as a positive control. Only release reaching at least 3/4 on both new challenges. Test how recognition timing affects scale. |
| 13 | NVIDIA T · complete | Writer used Data Center's share of revenue in place of its share of growth. Earlier omission and R1/R5 edit cleared. | Coverage asks for segment change divided by group change on the same basis. Zero on that diagnostic. Margin pressure and availability must be distinguished. |
| 14 | Fed T · withheld | Adjacent support triggered R2/R3 objections twice. | Both sets clear on the earlier local binding fix. Frozen decisions remain withheld. A new independent read must verify the real credit and inflation comparison. |
| 15 | ASML T · complete | Initial horizon failed. Final forecast gave little distinction between order deferral and cancellation. | Exact period and table checks retain the decision quarter. Forecast must tie each alternative to timing of recognition. |
| 16 | Capital One A · complete | Network migration explained, timing only loosely tied to closing. | Keep exchange terms separate from conditional savings. Seek a timetable or leading clearance milestone that changes the year-end view. |
| 17 | Canada CPI A · withheld | Search and selection found the April headline with March components. R2 still partial. | The contemporary monthly release and tables now pass supplied-source checks. Verify the same period for rent, interest and energy after cold discovery. |
| 18 | Target A · qualified | External visit estimates could not establish reported transaction or ticket changes. R2 still partial. | Retain the distinction. Retrieve the issuer's comparison before using the proxy. Find a leading disconfirmation signal independent of the eventual report. |
| 19 | Capital One S · complete | Draft had numerous gaps and a timing challenge. Repair passed, but an additional delay would reinforce the view. | Forecast check asks for earlier clearance that could reverse the call and how it affects value. A generic risk still earns little. |
| 20 | Canada CPI S · withheld | March tables and an April summary left the actual April decomposition unsupported. R2–R4 still partial. | Seek the April original. Never describe May observations as known. Earlier-component hypotheticals cannot replace the moves requested. |
| 21 | Target S · withheld | Evidence lacked transactions and ticket. Draft also used an ungrounded fiscal Q1 2024 label twice. | Reading still rejects the unsupported period. Use the literal next-quarter comparison or source the fiscal calendar. Restore both missing measures. |
| 22 | Capital One T · withheld | Inferring that disclosures omitted information from silence in P7/P8. Specific 31 December horizon lacked a witness. | Keep both blocks. Bound the negative claim to the excerpts and quote the question's year-end horizon. A corrected time label cannot cure the inference. |
| 23 | Canada CPI T · withheld | A movement verb affected the adjacent sentence's sign check. April components were also missing. | Earlier direction fix clears the false sign objection. New text still needs review and R2 remains partial. Food and broad energy require separate evidence. |
| 24 | Target T · qualified | Writer substituted possible combinations for the actual traffic and ticket results. | Two sound definitions merit limited use. Both realized changes remain missing. Retrieve the release and assess channel mix before interpreting pricing. |
| 25 | Apple A · complete, repeat | Initial source footnote check removed the $4,083m group decline. The revised release retained both category changes. | Earlier footnote handling recovers the initial total. Preserve its exact source through edits and check other categories. Acceptance by the compiler gives no proof of final inclusion. |
| 26 | Canada CPI S · complete, repeat | Gasoline used in the discussion without a full energy aggregate comparison. | Reading distinguishes the series. Confirm the aggregate and explain how it alters the easing decision. Fresh review required. |
| 27 | Target T · provider stop, repeat | Planning completed. Evidence dispatch returned HTTP 400, no usage receipt and no subsequent report. | Cost controls reproduce the refusal without a second request. $0.001302125 reserved. Provider settlement evidence needed. No inference about forecast quality. |
| 28 | Target A · withheld, repeat | After an omitted answer was repaired, support for the gross margin explanation, especially favourable mix, remained inadequate. | Keep objection. Split effects by markdown, freight, fulfilment and mix, citing each separately. Do not restore a challenged driver as a locked claim. |
| 29 | Canada CPI S · withheld, repeat | Header/unit loss, then wrong year in the quoted series, unanchored June 5 and inference that odds were only narrowly above even. | Binding restores the exact initial core comparison only. Keep the altered December and date blocked. Crossing 50% gives no distance from 50%. Base case lost its direct grade. |
| 30 | Capital One T · complete, repeat | Good mechanics, still exposed to weak timing and unmeasured network economics. | Keep as positive control for the earlier failed horizon. Require execution timing, approval dependencies and an observable countercase on another deal. |

## What a corrected review protects

Of the 51 saved review inputs, 42 would render exactly the same text under the replay. Nine changed and require a fresh review. The entry version matched 44. More complete rendering can invalidate a previously reusable verdict. The [stage record](audit.json) retains original and current issues, unsupported challenges, vote locations, identity changes, clause gaps and text hashes. The 498 unique judgments include 425 direct, 38 partial, 33 missing and two wrong. All ten specific objections have local text. An objection can have a real location and still misinterpret the evidence.

In 22 recorded edits, counting the previously undecodable recheck, there were 174 identical claim occurrences, 76 additions and 45 removals. The replay links the changes to affected items and the available instructions. Those instructions can be broad. The seven lost direct grades across the original 21 assessable pairs concern unchanged text, citations, sources and calculation dependencies. A later conclusion can invalidate earlier words. Apple is the clearest example. Protecting text alone would have preserved the wrong reversal. Semantic correctness on future edits is open.

The [older panel](witnesses.json) remains distinct. Among 47 reviews and 497 judgments, the older check flagged 22 direct witnesses and the current check flags 15. All 13 empty direct votes are caught. The difference predates this repair. In [controlled quote tests](diagnostics.json) 542 original locations were accepted and 1,626 blank, altered or unrelated controls rejected. Observed precision and recall are 100% for that artificial location test only. It measures neither factual support nor the rate of false objections on real reports.

## Every specialist proposal

The row number before the dot is the assignment. Suffixes follow output order. P means a fully compiled pair. L means only the conditional countercase compiled, held separately as an unverified lead in the new path. X means neither side qualifies as a prospective pair. Unless explicitly indicated, P was also passed originally. The only newly recovered pair is **09.3**. The [audit](audit.json) gives both sides' exact status, scope, calculation and source IDs and proposal hashes. No within-assignment exact duplicate or truncation of a passing pair was found. Repeated analysis of the same fact is marked as overlap. Compiling checks the source and form. It cannot establish that a conditional hypothesis is true, impactful or economically sufficient. This interpretation is an unblinded assessment of content, not proof that the writer copied or relied on a proposal. An unavailable report gives no final coverage.

| ID | Check | Economic content and visible consequence |
|---|---|---|
| 01.1 | P | Services offset. The edit superseded the original yes with no and left the old reversal. Withheld. |
| 02.1 | P | Pay and sticky service prices affect the next cut. Direction and competing path reached the report. Pay population still ambiguous. |
| 05.1 | X | Revisions and hiring interpretation were historical. Relevant background, inappropriate forecast. Breadth overclaim blocked release. |
| 05.2 | P | Payroll cooling against resilience addressed the following print. No release. |
| 06.1 | X | MPC hold and near-target inflation are context. Decision covered directly, later call in 06.3. |
| 06.2 | X | Service-price rise and base effects are historical. Persistence matters to 06.3, reported qualitatively. |
| 06.3 | P | Next cut against sticky price risk. Reached final policy discussion, wage precision weak. |
| 07.1 | X | Group and division rates are historical. They cannot prove contribution without dollar changes. No release. |
| 07.2 | L | Product shipments versus delivery disruption. $30bn was outside P6's quotation. Keep only contrary lead, never implied support for the rejected figure. No release. |
| 08.1 | L | Historical credit warning plus uncertain future impact. Lending mechanism appears, with 08.3 providing a sharper decision. |
| 08.2 | X | Vote and contemplated pause describe the previous meeting. Policy background included. |
| 08.3 | P | Rate increase versus credit tightening substituting for the move. Covered, stress threshold vague. |
| 09.1 | L | Booking decline is historical, fab postponement a possible future explanation. Order weakness covered. |
| 09.2 | L | Accounting distinction plus conditions for revenue conversion. Recognition discussed, 09.3 gives the decision. |
| 09.3 | P | Sales versus delayed equipment acceptance. Earlier unit context lost this valid pair. The author still covered the direction independently. Explicit hurdle now available. |
| 13.1 | X | Sales growth rates are historical. Writer discussed dependence yet omitted incremental contribution. |
| 13.2 | P | Product availability and revenue path. Covered alongside margin risk, impact size underdeveloped. |
| 14.1 | L | Banking stress is history. Resilient credit could sustain inflation pressure. Overlaps 14.3. No release. |
| 14.2 | X | Historical vote and pause discussion. Relevant context only. No release. |
| 14.3 | P | Next rate increase versus hold. No release after the adjacent quotation dispute. |
| 15.1 | L | Booking decline and danger of extrapolating it. Direction discussed, conversion timing open. |
| 15.2 | L | Recognition explanation and delayed orders. Partial overlap with 15.1. Timing concept covered without clearly separating cancellations. |
| 15.3 | P | Quarter's sales against delayed acceptance. Covered. A more precise timing hurdle would help. |
| 16.1 | P | Network migration against limited acceptance. Covered as a conditional benefit. |
| 16.2 | P | Prospective share consideration and price risk. Exchange mechanism covered, dollar payout still conditional. |
| 16.3 | P | Review duration versus pro-competition case. Timing view covered, decision milestone weak. |
| 17.1 | P | Disinflation versus resurgent core prices. No release. |
| 17.2 | P | Shelter and energy risks. Hypotheses cannot substitute for observed component values. No release. |
| 18.1 | P | Savings versus margin pressure. Conditional mechanism reached the qualified report. Weak interim reversal. |
| 18.2 | P | Sales decline versus early improvement. Direction reached report. Visits cannot establish tickets. |
| 22.1 | P | Network economics against organic growth. No release. |
| 22.2 | L | Fixed exchange terms are historical. Falling share price remains a useful contingent risk. No release. |
| 22.3 | P | Approval timing against an accelerated competitive case. No release. |
| 23.1 | P | Policy direction and competing easing thesis. No release. A supported forecast can differ from the realized direction. |
| 23.2 | L | Food attribution is historical, changing energy pressure could matter. Needs actual weights and observations. No release. |
| 24.1 | X | Historical margin and shrink commentary. Covered cost relief without treating it as proof of lower store loss. |
| 24.2 | L | Traffic definition plus a visit proxy. Proxy is testable but cannot establish a transaction. Qualified report retained the caveat. |
| 24.3 | P | Comparable sales and the challenger from visits and fulfilment. Direction covered, channel attribution unresolved. |
| 25.1 | P | Segment changes and next-quarter reversal. Passed and economic call visible, group reconciliation incomplete. |
| 28.1 | P | Next operating margin against cost pressure. Cannot rescue the unsupported mix claim. No release. |
| 28.2 | P | Discretionary demand versus early recovery. No release. |
| 30.1 | P | Migration savings versus merchant acceptance. Benefit conditional in final. No quantified net value. |
| 30.2 | L | Share terms versus possible consideration change. Mechanics visible. Keep the risk conditional. |
| 30.3 | P | Clearance against stronger network competition. Covered, early timing signal weak. |

The production proposal holds scope, conditional call, countercase and citations. The separate decision record adds source and calculation dependencies and per-side status. The final outlook separates base case, mechanism, horizon, alternative and reversal. For economic review use one record per **decision**, including event and entity, metric versus comparator, horizon, evidence, direction, causal link, downstream party, scale or defensible limit, uncertainty, competing explanation and an observable switch. The latter distinctions are analyst requirements within prose. The model has yet to demonstrate reliable compliance with all of them. No assumption that the eleven possible leads improve a single answer is warranted.
