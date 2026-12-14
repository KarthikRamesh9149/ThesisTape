# Can the writer see the regulator’s decision?

**Hold paid work.** The revised reader put the exact document and every required passage into the writer’s request for **5 of 6** public searches. The earlier run succeeded on 4. Search results vary, and these six questions were already familiar. No financial report was generated or marked in this experiment.

[Criteria fixed before measurement](protocol.md) · [Measurements and receipt hashes](report.json) · [V2.1 assessment](../repair21/README.md) · [Independent reading and funding rules](../repair21/validation.md)

## One public run, starting with the question

We used the unchanged [six prompts](../../evaluator/repair21/discovery.py), no starter documents, and the [original grading rules](../../evaluator/repair21/reach.py). Each cell requires the exact edition and all target passages. Each search used the historical cutoff. The subsequent writer check intercepted the real author request with scripted planning and no model response. The previous column comes from [public5](../repair21/reach.json).

| Decision | Prior writer | Current pool | Selected | Current writer | Search or document errors |
| --- | --- | --- | --- | --- | ---: |
| JD Sports and Footasylum, November 2021 | Miss | Yes | Yes | Yes | 2 |
| Sainsbury’s and Asda, April 2019 | Miss | Miss | Miss | Miss | 1 |
| Federal Reserve, March 2023 | Yes | Yes | Yes | Yes | 0 |
| Canada CPI, May 2024 | Yes | Yes | Yes | Yes | 2 |
| Amazon Q1 2024 disclosure | Yes | Yes | Yes | Yes | 0 |
| Bank of England, August 2024 | Yes | Yes | Yes | Yes | 0 |

For all six, moving the selection cutoff to the day before publication excluded the target. This tests filtering on the captured pool. It says nothing about hidden knowledge inside a model. Four background archive reads returned 503, including the older sportswear decision and the supermarket case lookup. A different Canadian release failed validation. All five errors remain in the receipts.

The [sportswear decision summary](https://web.archive.org/web/20211105051207/https://assets.publishing.service.gov.uk/media/6182ac988fa8f52978e14cc8/JD_Sports_Footasylum_Summary.pdf) reached the writer with the market, sale requirement and approval condition. The [supermarket announcement](https://web.archive.org/web/20190426234946/https://www.gov.uk/government/news/cma-blocks-merger-between-sainsburys-and-asda) reached the writer, but the required executive summary did not. Separate inspection found no eligible capture for that PDF in the 25–26 April directory query. The nearest copy found was in July. We did not supply that copy or today’s case page to the writer. A miss in these services cannot establish that no archive anywhere holds the file.

## What the code changed

The old reader selected a few action sentences. It could omit the evidence explaining the decision and carry over a link to another excerpt. The [reader](../../cma_documents.py) now takes at most one literal paragraph for each of six subjects, cites the actual snapshot and identifies the paragraph. It keeps the release when a separate index is present. A newer announcement prevents an earlier, provisional-only list from supplying the final remedy. A bare “Executive summary” is eligible under a final report or decision heading. The PDF itself still needs an eligible archive edition.

**Same-input comparison.** We took two stored release pages, removed the earlier extra paragraphs, and reran extraction while retaining the other inputs. We inspected the author payload for literal text in a single passage on one edition. The exercise is retrospective. These are ten visible facts, with no assessment of whether the writer understands them.

| Release | Earlier controlled packet | Revised controlled packet | Facts added |
| --- | ---: | ---: | --- |
| [JD Sports](https://web.archive.org/web/20211104232718/https://www.gov.uk/government/news/cma-requires-jd-sports-to-sell-footasylum) | 3/5 | 5/5 | The closest substitute and the consumer survey, alongside sale, buyer approval and discount risk |
| [Sainsbury’s](https://web.archive.org/web/20190426234946/https://www.gov.uk/government/news/cma-blocks-merger-between-sainsburys-and-asda) | 3/5 | 5/5 | The effect on motorists at over 125 locations and the response to promised price cuts, alongside prohibition, lack of a remedy and national and local scope |

**Failure experiment.** We separately forced the original news request to return a redirect. The fallback ignored the redirect destination, queried the archive directory for exactly the same original, and read a distinct earlier capture. The directory responses and alternative bytes came from the live public archive. Both used one index read and one document read, within the limit of one plus two. Replaying only those bytes offline delivered 5/5 facts for each announcement. These alternative captures never enter the strict table above. This tests a failure response and does not establish why a particular live search improved.

## Progress and reproducibility

| Local checkpoint | Work and limitation |
| --- | --- |
| `246b0a9` | Froze the test against `9d06e18`. The earlier [17 gates](../repair21/README.md#all-17-readiness-gates) remain in force. |
| `8a102fd` | Pinned the closed record for historical inspection. A changed engine cannot use its schedule. Missing records cause a hard stop. The verifier has no write path for a missing seal. |
| `1bbe730` | Changed regulator discovery and paragraph selection. Workflow registration `db9474ee41254d19dc582bca44ef34a2c7b52c4ae4f82467764b4ea6f91dad1b` differs from the retired study. |
| `ca40d06` | Saved the [new results](report.json) separately. Supplied document checks reproduced 36/36 and 72/72. All 400 offline entries reproduced the previous replay hash. The same two historical pools remained empty, so 398 reached the writer. Four corrupt export fixtures were rejected and ten restarts recovered. |

The paid decision remains unchanged. No reader marks, model reviews or new reports were available. The $5 allowance closed unused with $0 remaining authority. Existing reservations of $0.008229375 and $0.001302125 remain separate. Before any new funded work, reconcile the unresolved dispatch with provider evidence, obtain independent grades on the existing book and confirm funds. If those checks permit it, the [next experiment](../repair21/validation.md) needs fresh authority for at most $1.28 across two matched pairs. Halt on an ambiguous charge, unsafe source, unsupported material finding, mismatched identity or unaffordable completion. The pilot and official questions need separate approval.

Use the [pinned offline environment](../repair21/validation.md#reproduction). The portable tests check the historical result digest, invalid dates, redirects, extraction, cutoff and closure. A clean clone cannot reproduce operator-only inputs. To reproduce the saved measurements locally, retain the original public captures, development inputs and question file.

```sh
unset OPENAI_API_KEY OPENAI_ADMIN_KEY
export PYTHONHASHSEED=5901
export PYTHONPATH="$PWD/evaluations/financegym_v2/evaluator/no_network:$PWD"
python -B -m unittest tests.test_financegym_archive_decisions tests.test_financegym_v2_cma_documents tests.test_financegym_v21.EvidenceTests tests.test_financegym_window21
python -B -m evaluations.financegym_v2.evaluator.repair21.verify
python -B -m evaluations.financegym_v2.evaluator.archived_decisions runs/archived-decisions runs/repair21 runs/dec12/questions.jsonl > runs/archived-decisions/comparison.json
cmp runs/archived-decisions/comparison.json evaluations/financegym_v2/research/archived-decisions/report.json
```

The original [public discovery](../../evaluator/repair21/discovery.py) and [injected failure](../../evaluator/decision_recovery.py) tools require explicit public reads and fresh destinations. Repeating a search is a different observation. Raw pages, archive directories, prior answer packets and financial journals stay outside Git.
