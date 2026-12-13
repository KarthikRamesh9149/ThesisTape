# What reached the writer in the two empty cases

**Hold the 400-question run.** On 13 December the archived search results supplied evidence for 398 of 400 questions. Replaying saved SEC responses for just the two empty searches brought the count to 400. The other 398 replay records were byte-for-byte identical. Forty-one writer inputs still relied exclusively on Wikipedia revisions. [Counts and hashes](results.json)

The [two-event comparison](../paired-check/README.md) remains the last paid evidence. Only two of four assignments released a report. One met the local usefulness standard. No independent scores are available for those reports. This engineering exercise produced zero new reports, made zero model calls and earned no benchmark score.

## What changed

The [rehearsal](../../evaluator/rehearsal.py) sends ordinary question text and cutoff dates through the workflow. For the empty searches, the [offline reader](../../evaluator/sec_handoff.py) uses the production gateway with saved HTTP responses, then repeats the workflow from the search receipts alone. No issuer IDs, dates of specific filings, URLs or reference answers are supplied as search hints. Only the two retries exercise fresh discovery logic. Both passes use scripted planning and deliberately empty drafts. The original reports and their citations are unchanged.

| Original position | Cutoff | Retrieved passages | Passages in writer input | Distinct documents in input |
|---|---|---:|---:|---:|
| 196 · NNN REIT | 25 June 2025 | 21 | 19 | 12 |
| 325 · QXO and Beacon | 16 March 2025 | 28 | 13 | 7 |

### NNN REIT

A cluster of director awards crowded out officers' transactions. Sampling different reporting dates first still lost a CFO observation. The revised [Form 4 reader](../../ownership.py) keeps the first sample for each date and defers repeat filings on days where that sample contains only director awards. This applies to longer searches for officers when the filing pool exceeds 12. The 12-filing limit remains. The final selection also gives relevant officer dispositions priority over repeat awards.

The writer saw the [CEO's sale](https://www.sec.gov/Archives/edgar/data/751364/000095017025041247/xslF345X05/ownership.xml) of 55,356 shares at $42.46 and the [CFO's disposition](https://www.sec.gov/Archives/edgar/data/751364/000095017025023185/ownership.xml) of 5,832 shares. The second transaction was coded D. Footnote 3 describes a forfeiture. Both supported descriptions compiled. Attributing either count to a CFO sale failed. The sample cannot establish whether the CFO sold shares elsewhere, why an officer traded or whether dividends were sustainable.

Previously a modified transaction sentence could pass the inner citation check in isolation. The enclosing receipt hash already protected the saved file. [Replay](../../web_session.py) now rebuilds ownership rows from the original XML and compares the complete selected rows. A separate check tests explicit buy and sell claims against the recorded code, named executive role and bound share count. This narrow check leaves broader interpretation to the reviewer.

### QXO and Beacon

The first packet identified a live offer but omitted a different price under discussion. Its antitrust evidence was a headline. The [tender reader](../../tenders.py) can replace boilerplate with a shorter omitted price discussion. It can also use a date next to a regulatory headline to find an earlier proxy filing in the same issuer's SEC index. It only fills vacant slots within the five primary filings. It follows no external news link and never chains a second lookup from a recovered notice.

The writer received all of the following together.

- The [amended tender filing](https://www.sec.gov/Archives/edgar/data/1236275/000095014225000745/eh250603847_totoa18.htm) described $124.25 a share. The [14 March proxy material](https://www.sec.gov/Archives/edgar/data/1236275/000095014225000746/eh250603848_dfan14a.htm) described the earlier rejection, discussions at $124.35 and uncertainty about reaching agreement.
- In a [12 February filing](https://www.sec.gov/Archives/edgar/data/1236275/000114036125003963/ny20042047x12_dfan14a.htm), QXO reported expiry of the US waiting period and early termination of Canada's waiting period. These are the bidder's statements.
- The [loan commitment](https://www.sec.gov/Archives/edgar/data/1236275/000114036125001940/ny20042047x1_exb1.htm) identified Goldman Sachs Bank, separate lender shares and conditions. Those terms alone do not establish board approval or closing.

The expanded selection sent 13 passages versus 16 with the first packet. Checking the underlying passages showed that the new packet kept the offer, rights plan, negotiation caveat and financing qualifications while adding the earlier regulatory disclosure and proposed price. Both cases were examined during development. This is a retrospective check.

## Verification

- Both writer inputs replayed identically from receipts. In each case the checks refused a future date, rewritten sentence, substituted URL, missing receipt, changed cutoff and unrelated quote. An edited ownership XML file also failed.
- The existing nine-company control set matched all 112 saved transaction rows, including 40 for named owners. This checks the archived rows. It does not establish how many eligible rows a new search would find.
- Both 400-row rehearsals passed ten forced reloads and rejected missing, duplicated, reordered and partial output. All 36 development and 72 additional evidence criteria were retrieved with supplied sources. Recompilation of the 51 historical drafts and eight more recent snapshots showed no new differences against the previous repair.

### Reproduce offline

Run in the project's Python environment from the repository root. The unit tests use local fixtures. The full comparison requires the original ordered question file and the saved SEC response cache. The nine-company check separately needs its local SEC originals. Raw responses and private run data stay outside Git.

```sh
python -m unittest tests.test_financegym_v2_ownership tests.test_financegym_sec_handoff tests.test_financegym_preparation
python -m evaluations.financegym_v2.evaluator.ownership_replay verify runs/financegym-v2/ownership-study/portable
out=$(mktemp -d)
python -m evaluations.financegym_v2.evaluator.rehearsal runs/dec12/questions.jsonl "$out/original"
python -m evaluations.financegym_v2.evaluator.rehearsal runs/dec12/questions.jsonl "$out/augmented" --sec-cache runs/dec13-funding/expanded
shasum -a 256 "$out/original/replay.jsonl" "$out/augmented/replay.jsonl"
```

Compare the two digests with `archive_only_sha256` and `augmented_sha256` in [results.json](results.json). The two attempts and their receipt hashes appear under `empty_pool_retries` in the augmented `rehearsal.json`. A missing response is a miss. The command never fetches a substitute.

The [readiness criteria](../repair21/README.md#all-17-readiness-gates) still apply. The next decision needs a genuine independent review of the anonymised reports, resolution of the earlier billing records and fresh authority for any new spending.
