# Is the filing about the right company?

On 13 December 2026, we revisited all 41 archived writer inputs that relied entirely on Wikipedia revisions. In the earlier software, two questions received only the wrong company's SEC evidence. One search treated a business segment acronym as a stock symbol. Another retrieved a competitor's trades. Both now reach a filing for the company in the question and a sale by the named officer.

## Same questions, same source bytes

We froze 19 checks before collecting filings. Seventeen had a named target in the company register. Two had no safe issuer match. The other 22 questions were outside the selected SEC checks. All 41 stayed in the exercise. The evaluator loaded the target register only after the searches and writer requests were complete.

| Stage | Before | Revised |
|---|---:|---:|
| Intended issuer index opened | 8 | 13 |
| Eligible original from that issuer | 5 | 9 |
| That issuer reached the writer without other sources | 5 | 9 |
| Only other issuers reached the writer in the SEC exercise | 2 | 0 |
| Target transaction or announcement found | 4 | 8 |
| Target passage in the SEC-only writer request | 4 | 8 |
| Target passage retained alongside the original search results | 4 | 8 |

All four initial target cases were retained. The four gains were Toll Brothers, United Therapeutics, Janux Therapeutics and Celestica. A trade match requires the issuer's SEC identifier, the requested transaction code and, when specified, a named party in the reporting-owner field of the same row. A transaction by one of several named people counts as one case with some support. For announcements the check requires the issuer and a relevant topic in the same excerpt. These checks establish a useful lead. They cannot prove that every requested trade was found, that a series totals the reported amount, or that a forecast is sound.

For example, the Toll Brothers packet included the CFO's sale and different transaction types for the CEO. The CFO's sale cannot support a statement that both officers sold. The Tractor Supply packet included company evidence but lacked the named CEO sale. Four other issuer lookups returned no eligible evidence. Short names and unresolved companies remain misses. We did not loosen name matching to guess the company.

## What changed

- The [directory lookup](../../ownership.py) recognises plural possessives and issuer names next to the word “shares”. It excludes segment abbreviations and common descriptions of an analyst, shareholder or rival. An explicit exchange symbol remains eligible. A company must resolve unambiguously and each original must satisfy its existing checks.
- The reader keeps the end of a cross-year month range. A dated trading comparison can extend the 90-day search without losing recent dates. A fiscal or earnings quarter alone cannot do that. The limit stays at 12 Form 4 filings per issuer and no filing may be newer than the cutoff.
- The [announcement reader](../../issuer_events.py) uses the same name extraction. The [tests](../../../../tests/test_financegym_filing_subjects.py) include competing names, collisions, dates, attribution and an unrelated footnote containing a target surname.

The name change alone raised the isolated target count from four to six. The date change raised it from six to eight. The separate [400-row rehearsal](../sec-handoff/README.md) remains unchanged. This additional experiment used SEC-only discovery and a second pass with the original search pool. It did not replace any report, run a paid planner or simulate a grade.

## Reproduction and limits

The study added 160 public SEC reads to one previously saved directory. No payment, login or model was required. The source snapshot was shared across both versions, including their different selections. The [offline evaluator](../../evaluator/issuer_replay.py) checks the hashes of the transport, cohort and scoring register, reconstructs both writer requests and reopens the receipts without a network. The baseline used the same evaluator against 325b6a1. See [results and digests](results.json).

```sh
python -B -m unittest tests.test_financegym_filing_subjects
python -B -m evaluations.financegym_v2.evaluator.issuer_replay runs/dec13-numeric/augmented/replay.jsonl runs/dec13-issuer/transport runs/dec13-issuer/targets.json
```

Run from the repository root in the pinned environment. The second command requires the original local input records and SEC cache. A changed or incomplete cache stops the comparison. These are developer-inspected cases. Whether a new model uses the evidence correctly and preserves it during review remains unmeasured.
