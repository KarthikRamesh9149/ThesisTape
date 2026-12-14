# Unseeded research on two historical events

The production team receives only a question and a cutoff. Its normal discovery tools must locate dated evidence on the public web. The two cases cover a proposed US tariff on Chinese semiconductors and General Motors’ US electric vehicle deliveries. Both cutoffs precede the earliest cutoff in the registered 400-question FinanceGym dataset. Neither question appears verbatim in that dataset.

The operator reserves $0.50 for both cases before the first dispatch. Each report has a $0.25 ceiling. A withheld or failed report stops further spending. The enrolled denominator remains two even if the stop rule prevents the second generation.

## Evidence and grading

The cutoff rubric and later outcomes live in separate evaluator files. Four original publisher PDFs are pinned by SHA-256, page count and release date. The verifier checks 11 passages against those bytes. The May and September 2024 Federal Register notices document the proposal and final determination. GM’s second-quarter release is dated 2 July 2024; the available presentation file’s metadata records 10 July. The GM question uses 12 July as its cutoff. The third-quarter release is dated 1 October. All four PDFs are evaluator materials. The generation command never reads those files or their source URLs.

An independent reader scores four factual items and three forecast process items. Assign 0, 0.5 or 1 and quote the submitted memo for each positive mark. Extract the base-case direction, or record “unclear” if there is no call. Copy the blank sheet before editing it. The scoring command seals the completed sheet before opening the outcome key. Missing, withheld and unattempted reports score zero in every dimension.

These are two selected historical events with public, identifiable outcomes. A model's training data may include them. This small team-only diagnostic does not measure an orchestration advantage or establish a FinanceGym rank.

## Commands

Run from the repository root. Fetch downloads official PDFs only. Prepare and verify run offline.

```sh
.venv/bin/python -m evaluations.financegym_v2.evaluator.web_holdout_study fetch
.venv/bin/python -m evaluations.financegym_v2.evaluator.web_holdout_study verify
.venv/bin/python -m evaluations.financegym_v2.evaluator.web_holdout_study prepare
```

After checking available credit and separate spending authorization, the operator can run the registered candidate. The shared test guard checks the full outstanding commitment against all recorded V2 charges.

```sh
.venv/bin/python -m evaluations.financegym_v2.evaluator.web_holdout_study funded-run --registration HASH_FROM_PREPARE --authorized-usd 0.50
.venv/bin/python -m evaluations.financegym_v2.evaluator.web_holdout_grade prepare runs/financegym-v2/nov26/unseeded-blind
.venv/bin/python -m evaluations.financegym_v2.evaluator.web_holdout_grade score runs/financegym-v2/nov26/unseeded-blind --graded-sheet COMPLETED_COPY
```

Give the reader only the packet’s reader directory, with the linked contemporaneous publisher sources. Keep receipts, staged PDFs, the operator directory, and the later outcome key private until scoring is sealed.
