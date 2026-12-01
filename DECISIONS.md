# DECISIONS.md

## Scope chosen

The deliverable is one read-only finance operations application with three working outputs:

1. November bank-credit reconciliation (`matches.csv`).
2. Customer receivables ageing as of 30 November 2026 (`ageing.csv`).
3. A prioritised, non-executable Friday vendor payment proposal (`friday_payment_run.csv`).

DSO optimisation and distributor stop-supply decisions are deferred. The supplied files are sufficient to calculate a provisional receivables position, but not to guarantee a DSO reduction by 31 December or to make safe credit-stop decisions. Those decisions need more customer payment history, sales trends, dispute information and CFO approval.

The application does not call a bank API, move money, post receipts to Tally, or write to any ledger. The bank API specification was not supplied. File upload and reprocessing are used instead.

## Bank reconciliation decisions

- The population includes every November credit found in both bank statements, including the two Northstar credits supplied in the CFO email on 1 December. The population has 26 unique bank credits. The output has 28 rows because one Konkan receipt is allocated across three invoices.
- Northstar cheque deposit NSB-005 for cheque 004512 is marked reversed because the statement contains a 9 November cheque-return debit for the same cheque. The 28 November NSB-019 credit is treated as the successful repayment against INV-0988.
- Northstar interest credit NSB-006 and the PAO/CBIC GST refund NSB-018 are shown but excluded from customer collections.
- Coastal credit CSB-005 and the matching Northstar debit are an inter-account sweep. The Coastal credit is shown but excluded from customer collections.
- Konkan Distributors' ₹1,40,000 receipt is allocated across INV-1007, INV-1008 and INV-1033 because the open balances sum exactly to the receipt and the customer narrative identifies the customer.
- Deccan Retail Chain's short receipts on INV-1014 and INV-1032 are treated as supported TDS u/s 194Q because the customer master explicitly records that treatment and the differences equal 0.1% of taxable value. The withheld amount is recorded separately from cash received.
- Godavari Agencies' ₹43,218 receipt against INV-1038 is treated as a 2% early-payment discount because the receipt is within the stated 10-day discount window. The ₹82,320 receipt against INV-1018 is treated as a partial payment: its 2% shortfall occurred outside the stated 10-day window, so no discount is assumed and ₹1,680 remains outstanding.
- Coastal's ₹55,020 receipt against NGP-0089 is treated as a partial payment. ₹2,000 remains due.
- Sai Krupa's ₹36,750 bank credit states INV-1043, but that invoice belongs to Nandi Foods. The description and amount suggest Sai Krupa's INV-1034. This is a reference/customer conflict and is not automatically allocated.
- The ₹14,750 UPI credit with narrative `RAMESH K` is associated with Om Sai's contact name, but two invoices remain plausible. It stays in the human-review queue.
- A second ₹73,500 receipt referencing Patil & Sons INV-1012 arrives after the invoice has already been settled. It is flagged as a possible duplicate payment or unallocated advance.
- The four Nagpur invoices are incorporated. NGP-0087, NGP-0089 and NGP-0090 are extracted from text PDFs. NGP-0091 is an image-only scan and was manually transcribed from the visible invoice: Patil & Sons, dated 16 November 2026, total ₹31,360. If that scan is replaced, its override must be re-verified.

## Receivables decisions

- Only credit notes with a populated approver are applied, unless an explicit approval override is provided by the CFO.
- CN-0042 (₹1,05,000 against Metro INV-0995) is included based on Meera Iyer's explicit approval email received on 1 December 2026. The source CSV is not modified; the approval is preserved in `approval_overrides.csv`.
- Duplicate Tally row INV-1027 is counted once provisionally because the repeated invoice number, customer, date and amount are identical.
- Customer codes C01 and C13 share a GSTIN. The original C01 record is provisionally used, with 30-day credit terms, because the CFO said C13 was added later by Sales. This remains a master-data assumption requiring confirmation.
- The calculated open receivables position is the sum of invoice balances after approved credit notes and confirmed/adjusted November allocations. Items in the human-review queue are not silently allocated.
- The first run calculates provisional AR of ₹13,04,890, which is ₹2,35,110 below the team's approximate ₹15,40,000 figure. This is not a final ledger balance: only November bank statements were supplied, with no July-October receipt history or Tally opening/outstanding balances. Older invoices may have been paid in prior periods. Obtain the historical receipt ledger or bank statements before relying on this figure.

## Payables decisions

- The Friday run is dated 4 December 2026.
- MSME status for Nashik Spice Mills (V01) and Sharma Packaging (V02) is overridden to confirmed MSME based on the CFO's written statement. Rathi Chillies (V06) is taken from the vendor master. Kisan Agro Oils and Bharat Cartons remain non-MSME per the CFO's message and vendor master.
- B-503 (Nashik Spice Mills, ₹2,86,000) is marked paid because Northstar debit NSB-D014 matches vendor, PO 3312 and amount.
- B-512 (Kisan Agro Oils, ₹1,90,000) is marked paid because Northstar debit NSB-D029 matches vendor, KAO/541 and amount.
- B-508 and B-509 are held as duplicate vendor invoice records for DL/1187.
- B-510 is held because it has no approver.
- B-513 is held because the GRN records 46 of 50 bags received. The payable quantity/value needs reconciliation.
- B-506 is Sharma Packaging's ₹1,64,000 bill and is prioritised because the CFO specifically requested it. It is held because bank details changed recently and must be independently verified. The bank statement also contains a separate ₹1,45,600 debit to Sharma Packaging referencing BILL 7781 and the old account ending 4410; it is not automatically netted against SP/7802 because the invoice reference and amount do not match.
- B-514 is a separate ₹98,000 Sharma Packaging bill, not part of the CFO's stated ₹1,64,000 claim. It is also held pending bank-detail verification.
- B-515 is recommended at ₹2,35,200 after a 2% early-payment discount of ₹4,800. The stated 10-day term is still open for a 4 December run.
- The latest Northstar closing balance supplied is ₹18,60,750.55. The ₹10,00,000 minimum reserve leaves ₹8,60,750.55 available above reserve. Current recommendations total ₹5,53,200 (B-511 and B-515), leaving projected Northstar cash of ₹13,07,550.55. The reserve is preserved.
- This is a recommendation only. No payment instruction or bank-detail payload is produced.

## Limitations and review items

- The Coastal statement is a collections statement, not a complete bank statement of all Coastal outflows. No Coastal payment history is inferred.
- The bank API specification was not supplied, so the application is file-driven.
- A scanned replacement for NGP-0091 needs OCR or a refreshed manual extraction override.
- Open vendor bills do not contain contractual due-date confirmation, dispute resolution status or a complete vendor payment history. Payment priorities are provisional. MSME treatment is based on CFO confirmation/master data; statutory deadline validation is not performed in this MVP.
- The DSO target and distributor stop-supply decisions are not represented as guaranteed outcomes.


## Dashboard and agent UX decisions

- The dashboard is visual-first: headline KPIs and charts appear before compact tables. Detailed transaction allocations, invoice ageing and payables evidence are available in expandable or selected-record views.
- The reconciliation overview is one row per bank transaction. The detailed view preserves one row per invoice allocation, so multi-invoice credits do not repeat the full bank-credit amount as if it were allocated to each invoice.
- AI invoice candidate and confidence are passed through the policy gate for display, but the policy gate always requires human approval. The recommendation does not alter the deterministic reconciliation output.
- The Finance Agent Playground is a separate read-only question-answering surface. It receives a bounded snapshot of the currently loaded reconciliation, receivables, payables and exception data. It cannot call payment or ledger tools.
- Exceptions are shown as a concise queue with full evidence in an expanded view. Decision classifications distinguish confirmed instructions, provisional assumptions, pending verification and disabled actions.
