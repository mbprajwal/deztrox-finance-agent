# AI_USE.md

## Where AI is used

The application uses a bounded, tool-calling finance investigation agent for ambiguous bank-credit exceptions. The agent is orchestrated as a small LangGraph workflow and can call local read-only functions:

- `find_invoice`: search the invoice register by reference.
- `search_customer_invoices`: find likely customer/invoice records from a bank narrative.
- `get_customer_payment_history`: inspect similar bank descriptions already processed.
- `request_human_review`: produce a structured review request when evidence is incomplete or conflicting. It does not create a ledger entry or payment instruction.

The model is configured through `GROQ_API_KEY` and `GROQ_MODEL`. The default model in `.env.example` is `openai/gpt-oss-20b`.

## What AI does not do

- It does not calculate invoice balances, credit-note amounts, TDS, discounts, ageing or cash availability. Those are calculated in Python.
- It does not write to source files, Tally or any ledger.
- It does not initiate, schedule or approve a vendor payment.
- It cannot override the policy gate. LLM suggestions remain subject to human review and deterministic validation.
- It does not create or infer missing bank APIs or vendor bank details.

## Deterministic logic

Python performs invoice/reference normalisation, duplicate detection, exact and partial matching, multi-invoice allocation, supported TDS/discount checks, receivables ageing, bill due-date calculations and cash-reserve protection.

## Human review

The agent is invoked only for exceptions. It can propose an explanation and candidate match after inspecting local tools. Conflicting references, multiple plausible invoices, duplicate receipts, unapproved adjustments and changed vendor bank details remain review items.

## Data handling

Without `GROQ_API_KEY`, the application works in deterministic mode and does not send data to an LLM provider. When AI investigation is enabled, the selected bank transaction and relevant invoice/payment-history snippets returned by local tools are sent to Groq for inference. Do not use this external inference path with confidential production finance data unless the company has approved the provider and data-processing arrangement.

## Verification

AI output is not treated as accounting evidence by itself. The final application state is guarded by explicit rules, and the user must independently verify any proposed allocation. AI-generated explanations should be checked against the cited bank transaction and invoice data before inclusion in any finance record.
