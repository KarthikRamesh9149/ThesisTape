# Validation, controls and next decision

[Scorecard](README.md) · [Development results](development.md) · [Architecture](architecture.md) · [Task analysis](tasks.md) · [Research and public scoring](benchmark.md)

## Historical control and why it was misleading

The [V1 archive](../../../financegym/evaluation.md) reconstructs all 400 released strings from 471 retained attempts and 1,729 confirmed generations. The original SHA-256 is `5daeb98a17509bda30fa5f394ab3fc5ed440a22ceb1a407dbe0ff70165ab1057`. The [report audit](../audit.md) separates 361 releases through the registered routes from 39 obtained during recovery. Estimated model cost across benchmark attempts was $90.38. Only 37 released reports contained a checked calculation. Some questions require none.

The private feedback was 15.9 overall with 0.6 SE, 23.0 historical and 4.7 forward. We do not know which current or former judge configuration produced this. The only reliable calibration observation is that V1 was poor. The internal check labelled 127 reports complete. Of these, 35 lacked an Outlook. Across all reports 106 lacked an Answer, 120 lacked an Outlook and 33 lacked both. Among 340 direct single-Astra releases, 98 of the 107 missing outlooks had none at first draft. Nine were lost later. Of 85 lost main answers, the premise check was implicated in 69. The maintainers counted 133 reports with a premise challenge or gap. The 273 internal gap labels use a different definition.

A crude arithmetic diagnostic illustrates the bottleneck. If 51% of historical items get any credit, averaging 1.8 of 4 on them gives 22.95%. The same calculation at 14% forward coverage gives 6.3%, above the observed 4.7%. The discrepancy matters. The conditional average was reported across addressed items, item counts vary by question and published means weight questions equally. A heading counter, original acceptance test or multiplication of pooled averages cannot predict the private grade. A financing memo can have every section and still fail to say whether the buyer has enough available cash for the second transaction.

V1 recorded 1,126 unsuccessful SEC index lookups in 353 questions and 437 of 1,430 searches with a rate-limit response. The submitted reports cited a median of four editions out of seven retrieved. Forty-nine cited only encyclopedia material. The 41 encyclopedia-only contexts in [this rehearsal](rehearsal.json) come from a different selection process. Comparing those counts does not establish a reduction in reliance. In archived evidence, editions first found by later **search rounds before the cutoff** increased from 449 to 593 at matched limits, and 564 at expanded limits, out of 614. Wider context can displace another useful document. Literal preservation declined from 279 to 273 of 348 tested sentences in the earlier replay. Keep this adverse signal separate from content grades. [Reproduction code](../../evaluator/checks.py)

## How to evaluate

1. **Freeze before generation.** Name the population, cohort, exclusions, source policy, baseline, case and pool commitments, scenario for interrupted calls, criteria, aggregation and stopping rule. Freeze the exact public text and cutoff independently from evaluation annotations and later outcomes. Preserve every admitted event. Record all attempts and unreleased reports. Never use the reader's requirements as planning hints. All 400 public questions and nine development events have now been seen.
2. **Score what was released.** In the masked [reader protocol](../../evaluator/reader_panel.py), mark each obligation 0–4 for absence or material error, mention, partial evidence, substantial explanation or complete precise treatment. Require a verbatim visible excerpt for positive grades and named evidence verification for 3–4. If a report is withheld, failed, blocked or never generated, score the entire slot zero. A reader reviews the first 12,000 characters, including links. That is the inspected public implementation limit. Enforce the shorter candidate contract internally. Check the final text hash. Do not score a raw draft or an ideal edited example.
3. **Separate evaluation roles.** Use an individual with financial expertise who has not seen the mapping or outcomes. For a stronger validation, collect two independent mark sheets without discussion. Lock originals, record differences per item and report disagreement by axis. Resolve material factual disagreement with the source, preserving both earlier ratings. Avoid revealing estimates, reviewer decisions, cost, future events, the grading narrative in this directory or brand labels until both assessments are sealed. Familiar public events can still bias the reader. A second model sharing the author's training cannot establish independence.
4. **Resolve later.** Determine the dated base claim and horizon before reading each realised primary release. Compare like with like, matching initial release to initial release and quarter to quarter. Grade the sign separately. A direction-only hit can miss the mechanism. For multi-outcome questions require the other effects too. Prospectively compare to management guidance, unchanged policy and recent trends. If reporting probabilities, define events first, then evaluate Brier loss, reliability bins with counts, and paired score differences. These trials did not measure calibrated confidence.
5. **Infer at event level.** Aggregate equally over questions using [the public formula](benchmark.md). Preserve missing slots in each arm. Report both standalone axes, the item-zero rate, mean conditional on nonzero, severe errors, release, resource use and paired differences on matched events. Resample questions jointly with seed 42 and 1,000 draws for parity with the inspected code. Also resample by event or issuer and time block as sensitivity checks. Use the one-sided 95% lower bound on the local mean and a two-sided 95% interval for the paired difference. Never count multiple judges, revisions, prompts from the same event or retrieval variations as new independent observations.
6. **Test for a useful gain.** Keep the [existing funding rule](../v2-build-plan.md#proposed-decision-thresholds). Mean ≥ max(50, current comparable leader + 4), one-sided lower bound above that leader, paired lower bound above zero against frozen V1 on matching questions, historical ≥68 and forward ≥22. Target at most 15% and 55% zero items on each axis. Zero observed material leakage, unsupported central figures, fabricated citations and silent main-answer loss. Report uncertainty around all proportions. A strong single control must remain in contention. A small pilot cannot clear a population gate. If there is no independently annotated matched set, record the comparison as unavailable.

**Packets prepared, no human grades.** In this checkout `runs/dec12/reader-final/for-reader` holds the earlier paired material. `runs/dec12/masked-dev/for-reader` holds a separate 30-slot packet with 17 visible reports and 123 cited passages. Only that inner folder is for a reader. Both packets are local and unshared. Keys stay at the parent level. The independent grade can disconfirm the optimistic development checks. It cannot turn a tuned event into a new generalisation result.

## Budget and exact scope

The older project had **$142.9165188 estimated settled and $0.008229375 outstanding**, or $142.924748175 exposed. This includes the $3.9863839 V2 ledger, which retains its $4 limit and no open V2 test reservations. The former cumulative ceiling was $142.938364275. Two [opening contract receipts](development-receipts.json) used $0.0045057 inside that limit. The [amended authority](quality-authority.json) permits exactly $5 total preparation exposure from the earlier opening amount. The restricted ceiling $147.924748175 adds only $4.986383900 to the former ceiling. The opening probes count once. No authority flows to the existing pilot, benchmark or a subsequent project.

| Development accounting | USD |
|---|---:|
| Two planning probes | 0.0045057 |
| Other confirmed direct generation, including repairs and unsuccessful attempts | 3.4295666 |
| Total estimated from reported usage | 3.4340723 |
| Unresolved development reservation | 0.001302125 |
| Maximum current incremental exposure | **3.435374425** |
| Unused preparation capacity, closed | 1.564625575 |
| Lifetime exposure including both holds | 146.360122600 |

The [audit](../../quality_account.py) reprices 191 confirmed research generations plus the two earlier probes. Research-only totals for the 191 calls are 1,020,886 input tokens, no reported cached tokens and 182,910 output tokens including 8,120 reasoning tokens. There were 147 Sol and 44 Luna generations. The historical hold remains. These are token-based estimates, not a billing statement or a live balance. The [receipt export](quality-receipts.json) stores hashes in place of provider IDs. It includes registration and opening-request hashes, hold groups, token counts, reservations and older estimates. Audit checks exact assignments and maximum simultaneous exposure under the exclusive project lock. It does not attempt a provider replay.

**Stop condition observed in practice.** A retail evidence request returned HTTP 400 `invalid_prompt`. The provider supplied no generation receipt. The code cannot infer billing or the cause from that error. The saved record contains a funded preflight for 4,817 input tokens and 1,400 output tokens with a hold of $0.001302125. There was no second attempt. Independent completed slots were restored from the original source and call receipts. The original interrupted checkpoint, log digest and pre-interruption ledger fingerprint remain. The tranche is closed to new calls, with the exception explicitly counted as an outstanding liability. Do not delete the checkpoint, repeat it, relabel it as zero spend or use the unused development allowance. Reconcile using provider-side records or formal billing confirmation before a new funding decision. The spending guard rejects a new live commitment while this record is open.

### Future cost, conditional on new authority

[Cost scenarios](budget.json) · [Recorded prior public-web costs](../public-web-cost.json) · [Direct rates and roles](architecture.md)

| Assumption repeated over 400 questions | Estimated generation USD |
|---|---:|
| Ten adaptive development attempts, including withheld | 42.57 |
| Ten team attempts, including one interruption | 40.66 |
| Ten single attempts, including failures | 53.96 |
| Prior public-web team average, failures included | 56.22 |
| Prior reviewed paths at their mean | 59.61 |
| Same plus 100 full extra repair reservations of $0.1095 each | 70.56 |
| Prior maximum observed charge repeated | 76.52 |
| All consume the $0.32 individual maximum without pooling | 128.00 |

The most useful planning range is roughly $60–71, anchored on reviewed earlier work with zero to 100 extra repair reservations. It is a scenario, without a calibrated probability. The direct development average is biased low by failure and easy cases. The adaptive path averaged about 28 hours extrapolated sequentially and single about 38. These times exclude outages, operator reconciliation and unknown retry waits. They are not completion deadlines.

Consider a **$78 cumulative pool** including any allowed recovery, $0.32 maximum per case, $0.18 protected per later question, $12 contingency, and up to $6 set aside for validation. The $0.195 average leaves $6 over the protected floors initially. It would need a separately confirmed cumulative ceiling of at least $242.37 and confirmation of funds and current pricing. Any paid search, grading, additional pilot or unpriced service reduces available room. No assumption of a Batch discount. The $6 is a proposal, not a funded study or a promise of statistical power.

Replaying previous charges in order at the proposed limits supports 400 slots under the reviewed stress mix with one extra repair in four. Under an extra repair on **every** historical slot the schedule stops after 86 slots. These counters assume a path could keep going past prior withholds. In operation a failed slot can halt generation earlier. The maximum pooled spend is $78. It limits loss at the expense of possible incompleteness. At the older $0.25 cap and $0.15 floor, the same budget can bind on the second high-reservation task. Never substitute a cheaper unregistered configuration, increase the pool automatically or score an omitted row as delivered.

## Runbook for a future decision

1. Obtain an independent blind read of the existing packet and reconcile the unresolved retail request. Record the cause if available. Test the same stage offline with a source of similar length and benign content. If the provider cannot identify the failure, document the limitation and count it in the admission decision. Confirm the old hold separately. Refresh the board, submit rules, rate card, model support, remaining balance and owner authority. No spending is currently authorised.
2. The next proposed live screen is the [existing four-event protocol](../../evaluator/cross_domain/protocol.md). Preserve the ECB, Boeing, FTC and EIA questions, the rotating order, empty web context, two original arms, $0.25 per slot and **$2 in total**. [Eight dated source witnesses](transfer-sources.json) have been reopened offline. No task or answer has been purchased under this protocol. Fresh authority must cover the exhausted legacy cap and project headroom explicitly. Do not mutate the design to give adaptive credit for a win by team.
3. After any authorised future execution, require eight complete releases and a masked reader before reveal. Require team historical ≥68%, forward ≥22%, historical at least as high as single, better forward average and a gain on at least two events. Its own forward score averages reasoning and realised direction equally. This differs from the development protocol and the public benchmark. Failure sends the failed stage back for diagnosis. Passing qualifies a larger trial only.
4. For a separate adaptive comparison, reserve unseen events with international and multi-party coverage. Use common event dates and equal cost ceilings. A possible $4 follow-up funds at most six paired cases at $0.32 per arm before other costs. Six events cannot prove a four-point advantage. Estimate the needed number of distinct pairs using variance from the screen and prospectively freeze power and size. For example a 15-point sample SD and a desired four-point paired difference imply roughly 111 independent pairs for conventional 80% power, using `((1.96 + 0.84) × 15 / 4)²`. This is an illustration, not a variance estimate. If adequate validation is unaffordable, request a revised decision, narrower scientific objective or more evidence. Do not waive the funding gate.
5. Only after separate approval of a full run, commit a clean workflow and new registration. Freeze the 400 ordered public questions, retrieval bounds, model names, service tier, case and pooled limits, reviewer rules and authorised recovery. Preflight the signed manifest, project exposure, held funds, pricing and all necessary credentials before constructing a provider. Keep the assignment journal in one protected location. Preserve reproducible dated source bytes, publication evidence and call receipts for every case. On failure stop and identify the last confirmed stage, retain any holds and verify the original prefix before resuming. Recover completed calls once and never resend a request whose charge is uncertain.
6. Before release, reconstruct the entire file offline twice with identical hashes. Require 400 unique, correctly ordered exact question and cutoff pairs, each with the full reviewed report. Verify all links against saved editions, numerical evidence and any optional document/time fields. Review high-risk claims manually. Recheck the final [submission fields](https://financegym.github.io/#submit), including name, organisation, system link, actual models, run date, contact and description of the point-in-time method. Present the exact file, hash, costs and disclosure to the owner. Wait separately for authority to transmit anything. No official report, future job, email or staged submission was created here.

## Reproducing the checks

The engineering and measurement snapshot is `22058c815d9d28de8b1799fd23d414db40324340`. It follows `3d2b88c` for locked decisions, `485063b` for outcome assessment and `89ac3b1` for test isolation. The workflow fingerprint is `b2a3040e66e1599a6fb562881ae2d4aa18de88d74c10a56ff1fffd257678245a`. The independent checkout regenerated the task notes, original report digest, [rehearsal rows](replay.jsonl), aggregate development judgments, receipt accounting and integrity checks. Replay SHA-256 was `f5b567bfb1a04e1096f6917dd360d55c061b76b9a10f401203239e73e01f4e27`. The [verifier](../../evaluator/verify_preparation.py) distinguishes re-execution from consistency checks on external experiments. No private operator journal was copied into Git.

**Environment.** The original study checks the Python, SQLite and PDF runtime. The local updated Python 3.12.16 and Poppler 26.11 installation failed those checks. I restored the original versions in an isolated, ignored directory. The runs used CPython 3.12.14, SQLite 3.53.1, pydantic 2.14.3, pypdf 7.1.1 and pdftoppm 26.05.0. The macOS arm64 build was [python-build-standalone 20260814](https://github.com/astral-sh/python-build-standalone/releases/tag/20260814), SHA-256 `4572133a5542f306b9bdb155da5800f9e38950cd0a98d469b832ce256fe299ea`. The [conda-forge Poppler package](https://conda.anaconda.org/conda-forge/osx-arm64/poppler-26.05.0-hd83632c_3.conda) hash was `ef68570a8e06e890c1e800e4ce25fe6108b16d7482bdd2de6bf751b3be97183e`. The older registrations remain unchanged.

**Offline commands.** From the repository root, use the [original question download](../../../../README.md#verify-the-submission), name that file `runs/dec12/questions.jsonl` and ensure `python` and `pdftoppm` resolve to the versions above with project dependencies installed. Equivalent commands below omit local interpreter paths. The [Python guard](../../evaluator/no_network/sitecustomize.py) removes the API variable, blocks the project credential file and denies outbound Python socket operations. It is a test hook, not an operating-system sandbox. The commands require no API credentials.

```sh
set -eu
q=runs/dec12/questions.jsonl
printf '%s  %s\n' 1be781afd34abff47c3ebeb452ed9e46a23b94c087c69b9cfbd3a58d21193fac "$q" | shasum -a 256 -c -
export PYTHONHASHSEED=5901
export PYTHONPATH="$PWD/evaluations/financegym_v2/evaluator/no_network:$PWD"
python -B -c 'import sys; assert sys.thesistape_offline'
python -B -m evaluations.financegym.evidence verify "$q"
python -B -m evaluations.financegym_v2.evaluator.verify_preparation "$q"
python -B -m evaluations.financegym_v2.preparation_spend
python -B -m evaluations.financegym_v2.evaluator.development_results
python -B -m unittest discover -s tests -v
ruff check evaluations/financegym_v2 tests/test_financegym*.py
```

The operator working copy passed 619 of 619 tests in 193.222 seconds. The independent local clone at the same commit used seed 99107. It ran 619 tests in 314.044 seconds with 612 passing, seven explicit skips and no failures. The missing inputs were a Berkshire receipt, two publisher PDFs, three signed-stop journal tests and one private chip-generation journal test. Each passed in the operator checkout. Lint passed in the scoped tree. An earlier 618-test run failed because a historical mock inherited the newly blocked spending state. The mock now pins the original state and a separate test insists the real open-dispatch check still blocks new work. No production bypass was added.

**Additional operator checks.** These use local dated files and logs. The [result summaries](development.json) and hashes allow audit without publishing third-party source archives or raw provider traffic. Use fresh output paths. No command below sends a generation request.

```sh
out=$(mktemp -d)
root=runs/dec12
old=runs/financegym-v2/repair
python -B -m evaluations.financegym_v2.evaluator.rehearsal "$q" "$out"
python -B -m evaluations.financegym_v2.evaluator.task_inventory "$q" "$out"
python -B -m evaluations.financegym_v2.evaluator.source_retry "$q" "$out/replay.jsonl" "$root/extra-xml"
python -B -m evaluations.financegym_v2.evaluator.filing_study rank "$old/filings" --output "$out/rank.json"
python -B -m evaluations.financegym_v2.evaluator.filing_study compare "$old/filings" --baseline "$old/baseline-text.json" --candidate "$out/rank.json" --output "$out/filing-comparison.json"
python -B -m evaluations.financegym_v2.evaluator.preparation_audit --aggregate "$root/src/google-research/finance_harness/FinanceGym/financegym/judge/aggregate.py" --private-contract runs/financegym-v2/dec12-contract --grades "$root/previous-grade150.json" "$out/filing-comparison.json"
python -B -m evaluations.financegym_v2.evaluator.latest_study
python -B -m evaluations.financegym_v2.evaluator.release_probe "$root"
python -B -m evaluations.financegym_v2.evaluator.review_witnesses
python -B -m evaluations.financegym_v2.evaluator.paired_web_replay
python -B -m evaluations.financegym_v2.evaluator.development_replay runs/financegym-v2/dec12-quality "$root"
python -B -m evaluations.financegym_v2.evaluator.development_results --originals runs/financegym-v2/dec12-quality
python -B -m evaluations.financegym_v2.evaluator.affordability
python -B -m evaluations.financegym_v2 verify --output "$out/offline-current.json"
```

**How to interpret these reproductions.** The [selection study](filing-comparison.json) uses a supplied filing and a text-bearing control (`716b96620aa0279d94d6f4ead28f11a3144f25d9a62f6462544031caf589297b`). A pages-only control lacked passages, so it was excluded from text comparison. The historical control found all pages in 61/150 cases and all text in 40/150. By the start of this assignment the counts were 125 and 100. The latest figures are 126 and 101. The earlier [24-company slice](known-filings.json) now locates all 28 pages across all 24, with complete matching text for 19. Treat those as seen examples. [Six latest-quarter tests](latest.json) recovered 12/12 requested fields. The [focused probe](release-probe.json) recovered 21/21 selected observations across five issuers, rejected five macro releases one day early, read two eligible CPI PDFs and rejected an August copy with a later edition date. A printed release date alone does not validate a revised PDF. The separate [archive recovery](source-retry.json) supplied original SEC sources for both empty evidence pools. None of those retrieval results guarantees that a writer will use the right number or reach the right conclusion.
