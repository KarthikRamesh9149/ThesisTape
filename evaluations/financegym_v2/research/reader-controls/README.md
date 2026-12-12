# Checking evidence in independent reviews

**The review is awaiting a reader.** The repaired importer validates quotations. It cannot tell whether the reasoning earns a particular mark. No independent score, new release, funding decision or benchmark result follows from this test.

[Criteria and reproduced failure](protocol.md) · [Review workflow](../repair21/validation.md#independent-reading-at-zero-spend) · [Importer](../../evaluator/repair21/reader.py) · [Coordinator summary](../../evaluator/repair21/assessment.py) · [Regression tests](../../../../tests/test_financegym_reader_binding.py)

## What changed

The external grading tool used to accept `https://` as a report quotation because every source link appeared on the same line as a citation. We reproduced that problem on a 170-row mechanical control before the patch. No outside marks were involved.

The importer now reads the report text separately from the link. Each positive mark needs an exact quote in one claim, the source identifier cited there and an exact quote from that source’s prose or table. If a citation gives a location, it must match the saved passage. Inline links and numbered reference definitions must point to the right source. Grading still requires human judgment about accuracy, materiality, economic significance and omissions. A true quotation can support the wrong conclusion.

| Retrospective test on the unchanged packet | Result |
| --- | ---: |
| Development attempts checked against the saved development record | 30 |
| Released reports and cited passages | 17 and 123 |
| Paragraphs containing citations | 205 |
| Real claim and citation pairs passing the location check | 402/402 |
| URL fragment rejected for the same pairs | 402/402 |
| Citation label rejected for the same pairs | 402/402 |
| Fabricated URL-only sheet | Rejected |
| New independent marks | None |

The old and new controls are internal tests of quotation location. There is no new model evaluation. The new code is confined to the evaluator. The candidate registration, original grades, blinded package and financial closure are unchanged. The [17 readiness criteria](../repair21/README.md#all-17-readiness-gates) and [separate regulator result](../archived-decisions/README.md) still apply. The unresolved provider dispatch remains a hard stop and the $5 development window has no remaining authority.

## Coordinator workflow

Only the existing book, blank sheet and instructions in `runs/repair21/reader/for-reader/` belong with a reader. Keep the private mapping, ledger, outcomes and this analysis away from readers. Preserve the original blank copy. Reviewers should return individual sheets without discussing grades. Keep the two original returns privately, verify who completed each and check for independent work before using any result. Never count an author's own diagnostic marks as external evidence.

Run from the original operator checkout with the [offline environment](../repair21/validation.md#reproduction). The first command checks the packet without creating grades. The second runs portable tests on fictional inputs and the committed grouping metadata.

```sh
python -B -m evaluations.financegym_v2.evaluator.repair21.assessment runs/repair21/reader --check
python -B -m unittest tests.test_financegym_reader21 tests.test_financegym_reader_binding
```

Only after authentic completed forms arrive, run the following with their real paths. Omit the second `--sheet` for a single reader. The summary is private. Save it separately from the input files. It records fingerprints of the forms, book and mapping. A resaved copy of the same responses cannot serve as a second review.

```sh
python -B -m evaluations.financegym_v2.evaluator.repair21.assessment runs/repair21/reader \
  --sheet /private/path/first.csv --sheet /private/path/second.csv
```

Each returned sheet must have all 170 marks with a reason and an explicit material-error flag. Keep the row order and criterion wording fixed. For a positive grade, quote a continuous span of at least eight characters in each field. Copy the financial statement itself, excluding the link, page label and source ID. Include the exact cited ID in its own column. If a claim needs several sources or arithmetic, document the remaining checks in the reason. Inspect repeated quotations and implausible patterns before relying on the sheet.

The summary keeps first attempts (24) separate from targeted repeats (6). Each of the three routes has six matched first-attempt events. Report both the share of items addressed and average depth where addressed. Each unavailable report contributes six historical zeros and four forecast zeros. The overall denominators per sheet are 720 historical points and 480 forecast points. Missing reports never enter the 170 pairs of actual reader decisions. One returned form yields no inter-reader agreement estimate. Two forms yield a disagreement list, exact agreement and linearly weighted kappa. A constant common mark has undefined kappa. Resolve material errors and gaps greater than one point separately without overwriting the original responses.

The historical book can identify weaknesses. It cannot validate a different generation workflow or justify the paid benchmark. The [next funding decision](../repair21/validation.md#what-should-happen-next) still depends on the separate evidence and authorizations described there.
