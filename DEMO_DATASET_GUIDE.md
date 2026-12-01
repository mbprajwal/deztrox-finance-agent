# Comprehensive demo upload guide

The file `demo_uploads/demo_bank_credits.csv` contains 15 synthetic November 2026 bank-credit rows. It is additive: the workspace loader overlays it as `data/source_files/demo_bank_credits.csv` and does not replace the original bank statement.

## Scenarios included

- 9 invoice-reference and payer matches.
- 2 partial receipts.
- 1 reference/customer conflict (Sai Krupa description against INV-1043, with INV-1034 as the suggested candidate).
- 1 possible duplicate payment (Patil & Sons against an already settled invoice).
- 1 unmatched advance from an unidentified payer.
- 1 bank-interest credit excluded from customer collections.

## Expected demonstration results

When uploaded alongside the bundled baseline:

- Unique bank credits increase from 26 to 41.
- The synthetic rows include 9 `MATCHED`, 2 `PARTIAL_MATCHED`, 1 `REVIEW_REFERENCE_CUSTOMER_CONFLICT`, 1 `REVIEW_POSSIBLE_DUPLICATE_PAYMENT`, 1 `UNMATCHED`, and 1 `EXCLUDED_NON_CUSTOMER_CREDIT`.
- Provisional receivables change from ₹13,04,890 to ₹2,85,350 because the synthetic sample intentionally settles or partially settles several existing open invoices.

These are deliberately synthetic scenarios for a product demonstration. They are not actual bank transactions, customer confirmations, or an updated client balance. State this clearly in the Loom recording.

## Loom flow

1. Show the baseline dashboard before uploading.
2. Download `demo_bank_credits.csv` from the sidebar and upload it.
3. Show the bank-credit count increase from 26 to 41.
4. Filter reconciliation by `MATCHED` and then `PARTIAL_MATCHED`.
5. Open the Sai Krupa and Patil & Sons exceptions to show why the engine asks for human review.
6. Show the unmatched advance and excluded interest credit.
7. Show the receivables dashboard change and explain that this is a synthetic demonstration overlay.
8. Remove the uploaded file to restore the original baseline.
