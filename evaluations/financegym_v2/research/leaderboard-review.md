# How the FinanceGym field earned its scores

**Research review for ThesisTape · 23 November 2026**
The public board has **49 rows across two judging versions**, representing **37 distinct named configurations and 11 framework families**. It has one named external contributor, Quan Wei, with two named configurations on each tab. Most rows are the organizers’ experiments. I checked every row, all 11 framework references, all seven papers linked directly from the table, the associated public implementations where identifiable, and the historical cost chart. Each row has its own observation below. The companion CSV contains the scores, matched comparisons, contributor labels and source links. [Official leaderboard](https://financegym.github.io/#leaderboard) · [Frozen board data](https://github.com/financegym/financegym.github.io/blob/c81722655cd542b596eb7e8ad4d2cc6ff6ecc833/assets/leaderboard.js) · [49-row comparison CSV](leaderboard-entries.csv)

**Decision for ThesisTape.** Invest first in recovering the decisive historical evidence and delivering it intact to the author. Give forecasts a separately accountable analyst. Make a reviewer prove that any rewrite preserves the supported answer. Compare that design against a strong finance-tool-equipped single OpenAI author before funding more agents. The published evidence for each decision differs in strength.

## How the comparison works

The Current panel has three judges. Each independently scores an item, the item scores are averaged, then each question gets equal weight. Previous is the older single-judge table. The paper describes Gemini-3.5-Flash in the original experiment, the current page calls Gemini-2.5-Flash its original judge, and the publication history records a pinned `gemini-flash-latest` on some earlier additions. Those names are insufficient to recover the exact judging settings for every historical row. Compare systems **within the same tab**. Use the website for standings and the paper for experiments explicitly described there. [Leaderboard protocol](https://financegym.github.io/#leaderboard) · [Panel transition](https://github.com/financegym/financegym.github.io/commit/c81722655cd542b596eb7e8ad4d2cc6ff6ecc833) · [Paper, §5.3](https://arxiv.org/pdf/2607.27853#page=10)

A score of 46.0 means the top system earned about 46% of the available rubric points on an average question. Pre and post are scored on different sets of items. Adding the two published numbers and dividing by two gives the wrong overall result. Public standard errors describe individual overall means. They do not provide the covariance needed to test a paired difference between two agents on the same 400 questions. [Scoring contract, §3.3](https://arxiv.org/pdf/2607.27853#page=7) · [Reference aggregation code](https://github.com/google-research/google-research/blob/b24f2136e8ef405b900b5619760126304f190941/finance_harness/FinanceGym/financegym/judge/aggregate.py)

FinanceGym gives participants the question and cutoff. Its in-house retrieval environment and full expert rubrics are withheld. The paper describes more than 100 million articles in the in-house corpus. Outside teams can supply a different point-in-time collection. A common backbone across different collections leaves source access as a confound. A public framework checkout shows features available at the revision linked here. A feature’s presence does not establish that the organizers enabled it in a particular run. I found published examples and selected trajectories in the FinanceHarness paper, and no public package pairing all 400 reports and item grades with each of the 49 rows in the board sources reviewed. [Dataset](https://huggingface.co/datasets/Rujun/FinanceGym) · [Official submission rules](https://financegym.github.io/#submit) · [In-house corpus and examples](https://arxiv.org/pdf/2607.27853) · [External baseline publication note](https://github.com/financegym/financegym.github.io/commit/3ff698451c783d1b0d60d95f95b6b3b15ac66361)

### What changes when the same named model gets finance tools

The table subtracts **ReAct** from **FinanceHarness** on the Current panel. For the ten pairs whose two rows have no external-contributor label, FinanceHarness scores higher overall in **10 of 10**. The median overall margin is **6.9** points. The median historical margin is **10.45** and the median forecasting margin is **1.4**. These are descriptive differences between displayed, rounded scores. The public data do not isolate the effect of any single tool. The dagger marks the additional comparison with different operators and retrieval environments. [Row data](https://github.com/financegym/financegym.github.io/blob/c81722655cd542b596eb7e8ad4d2cc6ff6ecc833/assets/leaderboard.js) · [External baseline provenance](https://github.com/financegym/financegym.github.io/commit/3ff698451c783d1b0d60d95f95b6b3b15ac66361)

| Same named backbone | Overall change | Pre change | Post change |
| --- | --- | --- | --- |
| Gemini-4-carbon | +14.7 | +21.1 | +4.8 |
| Gemini-4-neon | +15.8 | +22.0 | +6.1 |
| Claude-Opus-5.5 (xhigh) | +9.7 | +14.5 | +2.4 |
| Claude-Opus-5 | +10.3 | +15.4 | +2.2 |
| Claude-Opus-4.7 | +7.2 | +10.8 | +1.6 |
| Claude-Opus-4.8 | +6.3 | +10.0 | +0.6 |
| Gemini-3-Flash | +3.3 | +5.7 | -0.4 |
| Gemini-3.1-Pro | +4.9 | +7.5 | +1.1 |
| Gemini-3.5-Flash-Lite | +6.6 | +10.1 | +1.2 |
| gpt-oss-120b † | -0.4 | -0.1 | -1.2 |
| Mistral-Medium-3 | +4.2 | +6.1 | +1.0 |

The two Gemini-4 rows describe different targets. Carbon leads overall at **46.0** and on historical evidence at **65.1**. Neon leads forecasting at **16.8** and scores **45.7** overall. Both overall SEs are 0.8. ThesisTape’s confirmed scores are 15.9, 23.0 and 4.7. That puts the planning gaps to the best displayed score on each axis at **30.1 overall, 42.1 historical and 12.1 forward**. The email does not identify our judge panel, and neither public tab lists ThesisTape at this revision. A precise official rank comparison for v1 remains open. [Board data](https://github.com/financegym/financegym.github.io/blob/c81722655cd542b596eb7e8ad4d2cc6ff6ecc833/assets/leaderboard.js) · [ThesisTape evaluation email](https://mail.google.com/mail/u/0/#all/1a1f6f1ae070be17)

### Seven workflows on the same older Gemini-3-Flash backbone

| Workflow | Overall | Pre | Post | Chart estimate per question |
| --- | ---: | ---: | ---: | ---: |
| FinanceHarness | 34.9 | 50.4 | 10.6 | $0.118 |
| TTD-DR | 31.5 | 45.5 | 9.8 | $0.500 |
| GPT-Researcher | 30.4 | 42.2 | **12.0** | **$0.060** |
| ReAct | 30.2 | 43.7 | 9.8 | $0.200 |
| deepagents | 28.1 | 40.7 | 8.6 | $0.300 |
| OpenClaw | 27.7 | 40.2 | 8.3 | $0.350 |
| STORM | 27.4 | 39.3 | 9.4 | $0.200 |

FinanceHarness led on overall score. GPT-Researcher earned the best forecast score in this seven-way comparison and had the lowest published cost estimate. TTD-DR’s extra iteration bought 1.3 overall points over ReAct, all while its displayed post score stayed at 9.8. This makes a breadth-first research plan and a targeted retry worth testing separately. The unchanged historical cost graphic has **23** matched points, including none for the two current race leaders or either contributed configuration. These dollar estimates belong to those runs and providers. Our paid estimates must come from ThesisTape receipts. [Frozen cost chart](https://github.com/financegym/financegym.github.io/blob/c81722655cd542b596eb7e8ad4d2cc6ff6ecc833/index.html#L240) · [Official tab transition](https://github.com/financegym/financegym.github.io/commit/c81722655cd542b596eb7e8ad4d2cc6ff6ecc833) · [FinanceGym experimental setup](https://arxiv.org/pdf/2607.27853#page=10)

## What each framework contributes

### 1. FinanceHarness · 19 rows

The system gives an orchestrator a small initial toolset for finding, opening and citing sources. It can load finance tools or analytic workflows when the question warrants them. The runtime enforces the search and tool contracts. Its public code passes the task cutoff on the benchmark search and supports referencing an earlier tool result in a subsequent call. A consensus check, for example, can distinguish a reported analyst estimate from an issuer’s underlying guidance. The public repository also offers general-purpose market connectors, so eligibility has to be demonstrated for each instrument, vintage and source in a benchmark run. [Paper, §4](https://arxiv.org/pdf/2607.27853#page=8) · [Google benchmark adapter](https://github.com/google-research/google-research/blob/b24f2136e8ef405b900b5619760126304f190941/finance_harness/financeharness/tools/research/financegym_backend.py) · [Value chaining](https://github.com/google-research/google-research/blob/b24f2136e8ef405b900b5619760126304f190941/finance_harness/financeharness/runtime/chaining.py) · [Author’s consensus workflow](https://github.com/Yijia-Xiao/FinanceHarness/blob/12e2c36a9484cb93231cf1f16a455ea930fb1a82/financeharness/skills/consensus-check/SKILL.md)

The most informative experiment holds Qwen3.6-27B fixed. Search alone scored **25.3**. A basic harness scored **29.6**, the full untrained harness **32.4**, and reinforcement fine-tuning **32.8**. Their sector slices leave macro/rates and crypto weak, and causal and comparative reasoning were difficult. The paper’s two illustrative trajectories show how a tool result can feed a valuation and how a broad industry analysis splits into economic exposures. Their endpoint checks also cut failed visits sharply with little score change. That distinction matters for our design. Measure source recovery, true financial coverage and cost independently. Priority experiments are a finance-equipped single author, on-demand calculation with named inputs, and a way to open and locate dated passages. [Paper, Table 4](https://arxiv.org/pdf/2607.27853#page=13) · [Sector and reasoning ablations](https://arxiv.org/pdf/2607.27853#page=18) · [Illustrative trajectories, Appendix E](https://arxiv.org/pdf/2607.27853#page=42) · [Reader implementation](https://github.com/Yijia-Xiao/FinanceHarness/blob/12e2c36a9484cb93231cf1f16a455ea930fb1a82/financeharness/tools/research/visit_reader.py)

### 2. ReAct · 20 rows

The original paper alternates reasoning, an action and a new observation. Its public examples include Wikipedia-style multi-hop question answering. FinanceGym’s paper describes its own simplified control as a bounded loop with search and a final-answer action, capped at 30 steps for the original study. The code for the original benchmark and that general paper answer different questions. The old GPT-5.5 ReAct row scored 31.8 overall, 47.5 pre and 8.0 post. No paired closed OpenAI FinanceHarness run appears on the two public tabs. [ReAct paper](https://arxiv.org/abs/2210.03629) · [Authors’ question-answering example](https://github.com/ysymyth/ReAct/blob/6bdb3a1fd38b8188fc7ba4102969fe483df8fdc9/hotpotqa.ipynb) · [FinanceGym wrapper description](https://arxiv.org/pdf/2607.27853#page=10) · [All ReAct rows](https://github.com/financegym/financegym.github.io/blob/c81722655cd542b596eb7e8ad4d2cc6ff6ecc833/assets/leaderboard.js)

For ThesisTape, keep one strong OpenAI model in a simple dated search-and-answer loop. Then give the **same model** finance tools and the identical evidence budget, then add the proposed specialists. That measures the value of orchestration above both kinds of single-agent baseline. A minimally equipped, poorly prompted baseline could make extra agents appear more valuable than they are.

### 3. ReMo · 2 rows, plus its contributor’s 2 FinanceHarness controls

Quan Wei’s gpt-oss-120b runs are unusually relevant because an outside participant supplied the evidence system. On Current, ReMo exceeds that contributor’s plain FinanceHarness by **1.9 overall, 1.7 pre and 2.2 post**. On Previous the margins are **0.9, 1.1 and 0.9**. The contributor’s code wraps the finance solver with a critic, caps repeat rounds and injects selected prior lessons. `AutoGovern` and a later coverage-aware critic are separate options in the repository. Their presence does not identify which changes earned the published scores. The repo names a methods paper but its citation section is pending. The repository and benchmark adapter supply the inspectable method. [Current and Previous rows](https://github.com/financegym/financegym.github.io/blob/c81722655cd542b596eb7e8ad4d2cc6ff6ecc833/assets/leaderboard.js) · [ReMo release](https://github.com/quanwei0/ReMo/blob/42113120b8b6bc0a6205a6bb7fa4b8e8737bdbb9/README.md) · [Contributor’s finance adapter](https://github.com/quanwei0/ReMo/blob/42113120b8b6bc0a6205a6bb7fa4b8e8737bdbb9/benchmarks/financegym/solver.py)

The contributor separately reports an evaluation of an earlier ReMo run at **29.3** versus **31.9** for its baseline. Missed items increased from **50.1% to 53.4%**, and rewrites retained about **55%** of first-draft numbers. The organizers’ later public commit records an in-house regrade at **32.8**. The artifacts do not establish a causal connection between the coverage-critic change and the public improvement. The diagnosis is independently useful. Give our reviewer the previous draft and the passage behind each disputed claim. Measure how many verified claims survive and allow removal of demonstrably false claims. Use frozen, generic method guidance for blind runs. Cross-question notes about issuers or later developments could move information across cutoffs. [Contributor’s account of the two reviewer designs](https://github.com/quanwei0/ReMo/blob/42113120b8b6bc0a6205a6bb7fa4b8e8737bdbb9/benchmarks/financegym/README.md) · [Original critic](https://github.com/quanwei0/ReMo/blob/42113120b8b6bc0a6205a6bb7fa4b8e8737bdbb9/prompts/critic/financegym.txt) · [Maintainers’ 32.8 regrade](https://github.com/financegym/financegym.github.io/commit/4ac6282bab4d9cfc47983cfe7cc420c82f73bb7e)

Their search stack was a substantial independent engineering investment. The authors describe **145.3 million CC-NEWS articles**, about **three days on eight H100s** for embeddings and about **450 GB RAM** to serve the index. Their adapter disabled current financial feeds for the benchmark. For our budget, first test a smaller, explicitly dated news collection alongside issuer and economic releases. Measure recall by source family before considering larger infrastructure. [Corpus build and hardware](https://github.com/quanwei0/ReMo/blob/42113120b8b6bc0a6205a6bb7fa4b8e8737bdbb9/benchmarks/financegym/corpus_pipeline/README.md) · [Benchmark-specific source restrictions](https://github.com/quanwei0/ReMo/blob/42113120b8b6bc0a6205a6bb7fa4b8e8737bdbb9/benchmarks/financegym/README.md)

### 4. TTD-DR · 1 row

The Google paper uses a preliminary draft to guide follow-up searches. Evidence can refine the draft, with an additional method for improving candidate research steps. The original implementation description specifies Google ADK, search grounding and up to 20 retrieval-and-revision steps. The FinanceGym comparison places the method on its common Gemini-3-Flash backbone and historical retriever. I found the author paper, implementation description and project article. I could not verify an author-released repository for the **specific FinanceGym adapter** behind this row. [Original paper, §2 and §3.4](https://arxiv.org/abs/2507.16075) · [Google’s research article](https://research.google/blog/deep-researcher-with-test-time-diffusion/) · [FinanceGym assessment, Appendix C](https://arxiv.org/pdf/2607.27853#page=20)

**Experiment for us.** Have a factual draft expose one decisive gap, search once for that evidence and patch the affected sentences. Compare with no retry using the same initial draft and reserve. Record new supported coverage, supported claims lost, critical errors and extra dollars. A repeated general rewrite has little justification unless the narrower repair loses the comparison.

### 5. GPT-Researcher · 1 row

Its authors describe a planner that generates subquestions, workers that gather evidence per subquestion, source tracking, then a writer that brings findings together. The public curator and researcher modules separate selection from discovery. The repository has later optional recursive and multi-agent features. The leaderboard does not identify which newer settings were active in its run. The paper’s comparison describes this as a lighter pipeline than TTD-DR. [Repository architecture](https://github.com/assafelovic/gpt-researcher/blob/8b474fe7d92aca112601cb87e1ec0999103bc01a/README.md) · [Research loop](https://github.com/assafelovic/gpt-researcher/blob/8b474fe7d92aca112601cb87e1ec0999103bc01a/gpt_researcher/skills/researcher.py) · [Evidence curator](https://github.com/assafelovic/gpt-researcher/blob/8b474fe7d92aca112601cb87e1ec0999103bc01a/gpt_researcher/skills/curator.py) · [Benchmark interpretation](https://arxiv.org/pdf/2607.27853#page=21)

**Experiment for us.** Give each material subquestion a place in the writer’s evidence packet. On the same dated documents compare pooling the top overall passages with reserving room per material question part. Measure recovery of independently annotated evidence, final-report coverage and forecast score. GPT-Researcher’s 12.0 post score is a reason to test this mechanism. It cannot identify which component caused the advantage.

### 6. STORM · 1 row

Stanford’s system uses different perspectives to elicit questions, gathers evidence through source-grounded conversations, constructs an outline, then retrieves evidence for the individual sections. It was designed for broad, cited article writing. FinanceGym’s Gemini-3-Flash STORM scored **27.4 overall** against **30.2** for ReAct on the Previous tab. The linked system is the original STORM. The repository also contains a subsequent Co-STORM system. [STORM paper](https://arxiv.org/abs/2402.14207) · [Perspective and evidence collection](https://github.com/stanford-oval/storm/blob/fb951af7744dab086e34962e9bc6fe878e145f83/knowledge_storm/storm_wiki/modules/knowledge_curation.py) · [Per-section generation](https://github.com/stanford-oval/storm/blob/fb951af7744dab086e34962e9bc6fe878e145f83/knowledge_storm/storm_wiki/modules/article_generation.py)

**Experiment for us.** On genuine disagreements, commission one alternative perspective such as lender versus equity holder or management guidance versus market consensus. Require a dated fact that can discriminate between the views and a sentence explaining its effect. Compare question coverage with a plain parallel search. Reject extra perspectives that consume space while leaving the decision untouched.

### 7. OpenClaw · 1 row

The public runtime coordinates session state, model actions and tool results, with support for bounded subagent delegation and completion delivery. Its Gemini-3-Flash run scored **27.7 / 40.2 / 8.3**. The publication does not give an exact runtime commit or a full list of enabled extensions for that run. [Published system](https://github.com/financegym/financegym.github.io/blob/c81722655cd542b596eb7e8ad4d2cc6ff6ecc833/assets/leaderboard.js) · [Agent loop](https://github.com/openclaw/openclaw/blob/b62eec8f65876f8566e0ab192c58b12db650cc69/docs/concepts/agent-loop.md) · [Subagent lifecycle](https://github.com/openclaw/openclaw/blob/b62eec8f65876f8566e0ab192c58b12db650cc69/docs/tools/subagents.md)

**Experiment for us.** Keep only the operational ideas that address a failure we have seen. Each researcher returns the original source, passage location, covered question part and unresolved gap. The owner acknowledges receipt before drafting. Test a worker that times out after saving a passage. The author should receive that passage once on resume. Existing ThesisTape receipts already handle part of this responsibility.

### 8. deepagents · 1 row

The LangChain implementation combines planning, files for larger intermediate results, isolated worker contexts and summarization. The Current codebase is much larger than the publicly described FinanceGym configuration. Its Previous result **28.1 / 40.7 / 8.6** trails the same-backbone ReAct baseline on all three axes and has an overall SE of **1.1**. It shows why a task list marked complete is weak evidence of a good financial answer. [Graph construction](https://github.com/langchain-ai/deepagents/blob/43ed338e3fc5d5fcb7880cb9b2acce4b7b2e68a5/libs/deepagents/deepagents/graph.py) · [Subagent contracts](https://github.com/langchain-ai/deepagents/blob/43ed338e3fc5d5fcb7880cb9b2acce4b7b2e68a5/libs/deepagents/deepagents/middleware/subagents.py) · [Official row](https://github.com/financegym/financegym.github.io/blob/c81722655cd542b596eb7e8ad4d2cc6ff6ecc833/assets/leaderboard.js)

**Experiment for us.** Keep case-local evidence objects and allow the writer to reopen their passages after context compression. Test two subsidiaries with similar names and two releases describing different quarters. Require a citation to the correct edition and preservation of units in the final answer. Arbitrary filesystem access and additional worker hierarchies add no demonstrated benefit to this test.

### 9. Tongyi-DR · 1 row

Alibaba’s technical report and inference runner describe a research model trained on multistep information gathering, with search and page reading and a way to reconstruct useful state during long runs. The 30B-A3B entry led the three trained research agents on overall and post at **28.2 / 39.7 / 10.7**. FinanceGym replaced the original live-search tooling with corpus-backed equivalents. The benchmark authors identify this interface change as a plausible explanation for part of the performance difference. [Technical report](https://arxiv.org/abs/2510.24701) · [Authors’ inference runner](https://github.com/Alibaba-NLP/DeepResearch/blob/f72f75d8c3eb842f2bbbab096a12206ff66e270f/inference/run_multi_react.py) · [Exact model card](https://huggingface.co/Alibaba-NLP/Tongyi-DeepResearch-30B-A3B) · [Benchmark discussion](https://arxiv.org/pdf/2607.27853#page=20)

**Experiment for us.** Run every author, specialist and recovery route against the same dated gateway used for validation. Store a small case state containing established facts, open questions and links back to exact editions. Test whether a state refresh loses an early decisive observation. The method applies within our existing OpenAI-only model choices.

### 10. OpenResearcher · 1 row

The report and browser implementation support three distinct actions. Search locates candidate documents, open retrieves a document, and find locates evidence inside it. A fixed-model ablation on **BrowseComp-Plus**, a different benchmark, reports **43.86%** for search alone, **56.39%** with open, and **62.17%** with open and find. That is a mechanism worth testing in finance, where a footnote can change the meaning of a headline value. Its actual FinanceGym row is **27.2 / 39.9 / 8.1**. [OpenResearcher paper, §4.5](https://arxiv.org/abs/2603.20278) · [Browser implementation](https://github.com/TIGER-AI-Lab/OpenResearcher/blob/785fd6ba5fcbc068daa4a2f07bbe0964f2983c86/browser.py) · [Research model and data release](https://github.com/TIGER-AI-Lab/OpenResearcher/blob/785fd6ba5fcbc068daa4a2f07bbe0964f2983c86/README.md)

**Experiment for us.** Run a blinded passage-location test. Supply an SEC filing, a statistical release and a financial table with misleading nearby matches. Measure the fraction of decisive source spans that reach the writer, with and without opening and searching inside a verified edition. Include lost units, missing qualifications and the wrong fiscal period in the negative examples.

### 11. MiroThinker · 1 row

The board entry is **MiroThinker-1.7-mini**, which scored **21.2 / 29.6 / 7.8**. The paper also covers a larger 1.7 model and H1. Its methods include long tool trajectories, context control and verification. The mini model card advertises a 256K context and up to 300 tool calls. Those are capabilities, and the authors do not establish that the ranked task runs used that many calls. H1 verification results cannot be attributed to the mini entry. [1.7 and H1 paper](https://arxiv.org/abs/2603.15726) · [Exact mini model card](https://huggingface.co/miromind-ai/MiroThinker-1.7-mini) · [MiroFlow runtime](https://github.com/MiroMindAI/MiroThinker/blob/1c4253f6774bf40314271a827304b842100e054c/apps/miroflow-agent/src/core/orchestrator.py)

**Experiment for us.** Escalate reasoning or a page read only when the unresolved point could change a financial conclusion. Log whether it yielded a new verified fact or changed the forecast. A long trajectory with duplicate sources fails the efficiency test. Choose maximum steps from local gain-versus-cost curves, reserving enough for the final check.

## Every public row

Ranks follow the official default overall order, including the publisher’s ordering of ties. † indicates a named external contributor in the table. Unmarked rows have no named contributor on the displayed board. One historical update describes a submitted Gemini-3.5-Flash-Lite checkpoint despite its blank contributor field. Its contributor identity is unspecified. Dollar estimates below come only from points explicitly matched to **Previous** by name, family and score. The CSV’s signed differences subtract the named same-tab comparison from the row, and empty comparison fields indicate no suitable displayed counterpart. [Official rows](https://github.com/financegym/financegym.github.io/blob/c81722655cd542b596eb7e8ad4d2cc6ff6ecc833/assets/leaderboard.js) · [Checkpoint provenance](https://github.com/financegym/financegym.github.io/commit/f0a28ee6e678345c7745942c8cf4f1427f6b5335) · [Price chart](https://github.com/financegym/financegym.github.io/blob/c81722655cd542b596eb7e8ad4d2cc6ff6ecc833/index.html#L240)

The inventory was independently checked against the live JavaScript and the pinned site revision. Their bytes had the same SHA-256 digest, `c8472056e6b5128f6b2acfea42a6599605000a4be6bb015c3c2bc92de9baf437`. All 49 rank, system, contributor and four score fields match the snapshot. I also checked every reported same-tab difference and matched 23 chart prices by configuration and score. This check concerns the public tables. No competitor was rerun. [Snapshot used for verification](https://github.com/financegym/financegym.github.io/blob/c81722655cd542b596eb7e8ad4d2cc6ff6ecc833/assets/leaderboard.js)

### Current results

| Rank | Published system | Overall | Pre | Post | ±SE | Est. USD/query | What this row adds |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Gemini-4-carbon · FinanceHarness | 46.0 | 65.1 | 16.3 | 0.8 | — | Highest overall and pre. Largest absolute historical score to plan against. |
| 2 | Gemini-4-neon · FinanceHarness | 45.7 | 64.3 | 16.8 | 0.8 | — | Highest post. The 0.3 overall margin to carbon needs paired grades to interpret. |
| 3 | Claude-Opus-5.5 (xhigh) · FinanceHarness | 40.9 | 57.7 | 15.1 | 0.8 | — | Third overall. The xhigh setting belongs with the row when comparing cost or capability. |
| 4 | Claude-Opus-5 · FinanceHarness | 40.4 | 57.0 | 14.9 | 0.8 | — | The two leading Claude family harness runs are within 0.5 overall. |
| 5 | Claude-Opus-4.7 · FinanceHarness | 36.2 | 51.3 | 12.9 | 0.8 | — | Beats the 4.8 harness run on this panel. The version label alone does not choose the best author. |
| 6 | Claude-Opus-4.8 · FinanceHarness | 33.8 | 48.3 | 11.3 | 0.8 | — | Same framework as the top five. Its lower post score illustrates backbone sensitivity. |
| 7 | Gemini-4-carbon · ReAct | 31.3 | 44.0 | 11.5 | 0.6 | — | Best Current ReAct overall. Compare directly with the leader using the same named backbone. |
| 8 | Claude-Opus-5.5 (xhigh) · ReAct | 31.2 | 43.2 | 12.7 | 0.7 | — | Best Current ReAct post, tied with Opus 5. Only 0.1 overall below carbon ReAct. |
| 9 | Claude-Opus-5 · ReAct | 30.1 | 41.6 | 12.7 | 0.7 | — | Ties 5.5 ReAct on post despite a lower pre score. |
| 10 | Gemini-3-Flash · FinanceHarness | 30.0 | 43.2 | 9.4 | 0.7 | — | Historical score rises relative to its ReAct row. Forecast score falls 0.4. |
| 11 | Gemini-4-neon · ReAct | 29.9 | 42.3 | 10.7 | 0.7 | — | Compare with the neon harness row. Largest matched overall gain on this tab. |
| 12 | Gemini-3.1-Pro · FinanceHarness | 29.7 | 43.0 | 9.4 | 0.7 | — | Compare with its ReAct row. A Pro label does not guarantee an advantage over 3-Flash. |
| 13 | Claude-Opus-4.7 · ReAct | 29.0 | 40.5 | 11.3 | 0.6 | — | Same named model in both frameworks. Most of its gap is historical. |
| 14 | Gemini-3.5-Flash-Lite · FinanceHarness | 28.9 | 41.7 | 8.9 | 0.8 | — | Historical score rises 10.1 versus its ReAct run. The publication history describes a special checkpoint. |
| 15 | Claude-Opus-4.8 · ReAct | 27.5 | 38.3 | 10.7 | 0.7 | — | Forecast gains only 0.6 with the harness. Analyze the two axes independently. |
| 16 | gpt-oss-120b · ReMo † | 27.3 | 39.3 | 8.4 | 0.7 | — | External ReMo. The relevant comparison is the same contributor’s harness baseline. |
| 17 | Gemini-3-Flash · ReAct | 26.7 | 37.5 | 9.8 | 0.6 | — | Forecasts edge its harness counterpart. Use as a stop condition for expensive changes. |
| 18 | gpt-oss-120b · ReAct | 25.8 | 37.7 | 7.4 | 0.6 | — | In-house open-weight control. Its corpus differs from the external runs. |
| 19 | gpt-oss-120b · FinanceHarness † | 25.4 | 37.6 | 6.2 | 0.6 | — | External open-weight harness. No transferable inference about the effect of the harness versus in-house ReAct. |
| 20 | Gemini-3.1-Pro · ReAct | 24.8 | 35.5 | 8.3 | 0.5 | — | Lower scores than its 3-Flash ReAct counterpart on all three axes. |
| 21 | Gemini-3.5-Flash-Lite · ReAct | 22.3 | 31.6 | 7.7 | 0.5 | — | The paired harness score is available. Keep this backbone separate from other Flash variants. |
| 22 | Mistral-Medium-3 · FinanceHarness | 19.5 | 28.4 | 5.6 | 0.6 | — | Both configurations are near the bottom. A domain workflow alone does not establish first place. |
| 23 | Mistral-Medium-3 · ReAct | 15.3 | 22.3 | 4.6 | 0.5 | — | Lowest overall on this tab. Its 15.3 and our emailed 15.9 do not establish our public rank. |

### Previous results

| Rank | Published system | Overall | Pre | Post | ±SE | Est. USD/query | What this row adds |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Claude-Opus-5 · FinanceHarness | 44.9 | 63.8 | 15.7 | 0.9 | $3.311 | Highest overall on Previous. The quoted cost applies to this exact configuration and chart. |
| 2 | Claude-Opus-4.7 · FinanceHarness | 40.0 | 57.9 | 12.6 | 0.9 | $1.212 | Same-backbone historical comparator for the Opus 4.7 ReAct run. |
| 3 | Claude-Opus-4.8 · FinanceHarness | 38.3 | 55.2 | 11.9 | 0.9 | $0.680 | Third overall on this tab. No old-tab ReAct counterpart for this backbone. |
| 4 | Gemini-3.1-Pro · FinanceHarness | 35.0 | 50.5 | 11.5 | 0.8 | $0.325 | Highest overall of the old Gemini-3.1-Pro pair. Its ReAct counterpart has higher foresight. |
| 5 | Gemini-3-Flash · FinanceHarness | 34.9 | 50.4 | 10.6 | 0.8 | $0.118 | Highest overall in the seven-way Gemini-3-Flash comparison. |
| 6 | Gemini-3.5-Flash-Lite · FinanceHarness | 34.2 | 48.6 | 11.7 | 0.9 | — | No cost estimate in the chart. Board history records an internal checkpoint and an independent regrade. |
| 7 | Claude-Opus-4.7 · ReAct | 34.1 | 50.1 | 9.9 | 0.8 | $1.950 | Highest ReAct overall on this tab. Compare with 4.7 FinanceHarness above. |
| 8 | Gemini-3.1-Pro · ReAct | 33.2 | 46.8 | 12.8 | 0.7 | $0.800 | Highest post score among Previous ReAct rows. Its overall trails the same-backbone harness. |
| 9 | gpt-oss-120b · ReMo † | 32.8 | 48.1 | 9.0 | 0.9 | — | Externally contributed. The publication commit records an in-house regrade. |
| 10 | Qwen3.6-27B · FinanceHarness | 32.4 | 45.7 | 11.8 | 0.8 | $0.065 | Clean paper ablation on a fixed backbone. This row is the untrained full harness condition. |
| 11 | gpt-oss-120b · FinanceHarness † | 31.9 | 47.0 | 8.1 | 0.7 | — | Contributed harness control for ReMo. The receiver published no comparable cost. |
| 12 | GPT-5.5 · ReAct | 31.8 | 47.5 | 8.0 | 0.7 | $2.000 | Closed OpenAI ReAct reference. There is no matched closed OpenAI harness row here. |
| 13 | Gemini-3-Flash · TTD-DR | 31.5 | 45.5 | 9.8 | 0.7 | $0.500 | A draft-first workflow improved pre over same-model ReAct while matching post. |
| 14 | GLM-5 · ReAct | 30.4 | 44.7 | 8.5 | 0.9 | $0.150 | Highest old open-weight ReAct overall. Equal displayed overall to GPT-Researcher with a different backbone. |
| 15 | Gemini-3-Flash · GPT-Researcher | 30.4 | 42.2 | 12.0 | 0.8 | $0.060 | Best post in the seven-way Gemini-3-Flash cohort. Lowest chart estimate in that cohort. |
| 16 | Gemini-3-Flash · ReAct | 30.2 | 43.7 | 9.8 | 0.7 | $0.200 | Common baseline for the six other Gemini-3-Flash workflows. |
| 17 | DeepSeek-v3.2 · ReAct | 28.9 | 42.4 | 8.4 | 0.8 | $0.080 | Open-weight ReAct control. No same-tab harness counterpart for this backbone. |
| 18 | Tongyi-DR-30B-A3B · self-contained | 28.2 | 39.7 | 10.7 | 0.8 | $0.035 | Highest overall and post among the three trained agents. Test tool-interface fit. |
| 19 | Gemini-3-Flash · deepagents | 28.1 | 40.7 | 8.6 | 1.1 | $0.300 | Planning, context and delegation middleware. Lower overall than the same-model simple loop. |
| 20 | Gemini-3-Flash · OpenClaw | 27.7 | 40.2 | 8.3 | 0.7 | $0.350 | General-purpose runtime. The published estimate is higher than the same-model ReAct run. |
| 21 | Gemini-3-Flash · STORM | 27.4 | 39.3 | 9.4 | 0.6 | $0.200 | Perspective-led research. The board result supports testing selective use of perspectives. |
| 22 | OpenResearcher · self-contained | 27.2 | 39.9 | 8.1 | 0.7 | $0.035 | Highest pre among the three trained agents by 0.2. Explicit passage finding is a transferable experiment. |
| 23 | Qwen3-235B-A22B · ReAct | 26.8 | 39.7 | 7.3 | 0.7 | $0.080 | Large open-weight ReAct control. Parameter count alone did not give it this cohort’s lead. |
| 24 | Gemma-4-26B · ReAct | 25.7 | 37.6 | 7.7 | 0.6 | $0.030 | Lowest published per-query chart estimate. A cost reference without a matched harness arm. |
| 25 | MiroThinker-1.7-mini · self-contained | 21.2 | 29.6 | 7.8 | 0.6 | $0.035 | The mini checkpoint was ranked here. Higher-compute H1 results belong to a different system. |
| 26 | gpt-oss-120b · ReAct | 18.7 | 27.8 | 5.2 | 0.8 | $0.040 | In-house open-weight ReAct control. External harness rows also change the evidence system. |

## What this research changes in the build

1. **Strengthen the experiment’s control.** Test a finance-equipped single OpenAI author with the same dated sources, calculations, evidence allowance and spend as the proposed team. Also retain v1 and a simple ReAct-like control. This separates evidence access, finance tools, model choice and extra agents.
2. **Measure the entire evidence path.** Track whether the decisive original was discoverable, retrieved, opened, located, shown to the author, used correctly, and retained after review. The Canada case fails later in that sequence than the SEC failures.
3. **Create a dated news route.** A filing is authoritative for a transaction’s terms. An independent contemporary source may be decisive for market expectations, analyst disagreement, policy context or competitors. On a fixed budget, test incremental recall from news plus official releases against official releases alone.
4. **Make every repair earn its place.** Preserve supported claims across drafts. Allow correction and withdrawal when a source disproves an earlier claim. Measure gross additions, verified facts lost and net coverage. A second reviewer agreeing with the first is insufficient evidence of accuracy.
5. **Choose a financial outcome and follow it.** Test whether a measurable base case, horizon, mechanism and falsifier actually anticipates a sealed later development. A citation or forecast heading cannot establish that. Check the historical and forecast scores individually before letting either trade away the other.
6. **Use the organizers’ judge only for the ultimate claim.** Local judge agreement, confidence bounds and source tests can justify purchasing another run. The organizers’ private grading of a full candidate is the evidence required for first place. [Full implementation and validation plan](v2-build-plan.md)
