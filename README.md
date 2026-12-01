# Deztrox Finance Operations Agent

A read-only finance operations MVP for Saffron Valley Foods. It reconciles November bank credits, calculates receivables ageing as of 30 November 2026, and generates a Friday vendor payment recommendation run.

**Safety boundary:** the application cannot move money or post receipts to Tally or any other ledger.

## Features

- Load the supplied Tally, customer, vendor, credit-note, bank and AP files.
- Parse the Coastal bank collections PDF and text-based Nagpur invoice PDFs.
- Use a manually verified override for the image-only NGP-0091 scan.
- Reprocess results whenever source files are uploaded or replaced in the data workspace.
- Include a safe additive demo bank-credit upload that visibly changes reconciliation and receivables without replacing the supplied statement.
- Match exact references, partial receipts, multi-invoice settlements, supported TDS and early-payment discounts.
- Flag duplicates, conflicting references, ambiguous customer identities and unexplained receipts.
- Calculate invoice-level and customer-level receivables ageing.
- Prioritise vendor bills while preserving the ₹10 lakh Northstar reserve.
- Optionally invoke a Groq tool-calling agent for exception investigation, with local invoice search, customer search, payment-history lookup and structured human-review requests.
- Provide a separate read-only Finance Agent Playground for questions about the currently loaded finance data.
- Present a visual-first dashboard with compact transaction, receivables, payables and exception tables.
- Keep detailed allocation evidence, invoice ageing and payment controls in expandable detail sections.
- Download `matches.csv`, `ageing.csv`, `friday_payment_run.csv` and `exceptions.csv`.
- Clearly mark receivables as provisional because no July-October receipt history or Tally opening balances were supplied.

## Requirements

Use Python 3.12. A local Python 3.12 installation is recommended for repeatable setup.

## Run locally on Windows PowerShell

```powershell
cd deztrox-finance-agent
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
streamlit run app.py
```

The dashboard works without an LLM API key. For optional AI investigations and the Finance Agent Playground, add your Groq key to `.env`:

```env
GROQ_API_KEY=your_key_here
GROQ_MODEL=openai/gpt-oss-20b
```

Do not commit `.env` or `.streamlit/secrets.toml`.

## Input files

Bundled input data is under `data/source_files/`; Nagpur PDFs are under `data/nagpur_branch_invoices/`. Upload a replacement file using the same filename, or upload a ZIP containing replacement CSV/PDF files. The app overlays uploaded inputs for the current run and recalculates all outputs. The sidebar also provides `demo_bank_credits.csv`, an additive demonstration file. Download it from the app, then upload it in the same panel. It adds 15 clearly labelled synthetic transactions. The dataset demonstrates nine straightforward invoice matches, two partial receipts, a reference/customer conflict, a possible duplicate payment, an unmatched advance and a non-customer interest credit. With the bundled baseline, the dashboard shows 41 unique bank credits (up from 26), and the provisional receivables figure changes from ₹13,04,890 to ₹2,85,350. These are scenario outcomes for demonstration only, not real customer receipts or a revised client balance. Remove the uploaded file with the × control to return to the original baseline.

Keep the supplemental files `northstar_email_transactions.csv`, `approval_overrides.csv` and `nagpur_invoice_overrides.csv` unless their underlying source evidence changes. The override files preserve the CFO email additions and the manual transcription of the scanned NGP-0091 invoice. The optional `demo_bank_credits.csv` file is additive and is only read when uploaded into the workspace.

## UI design and safety

- The primary views use KPI cards and charts before compact tables.
- Reconciliation's main table is transaction-level. Expand/select a transaction to inspect per-invoice allocations.
- Receivables ageing is based on due dates and remains provisional without pre-November receipt history/opening balances.
- The Finance Agent Playground is read-only and answers from the current structured data snapshot. It cannot change records.
- The agent's candidate invoice and confidence are advisory. Every AI investigation remains subject to human approval.
- No bank-payment, Tally-posting or other ledger-write tools are implemented.

## Run tests

```powershell
pytest -q
```

## Deploy

1. Push this folder to a private GitHub repository.
2. Deploy `app.py` on Streamlit Community Cloud.
3. Add `GROQ_API_KEY`, `GROQ_MODEL` and `APP_PASSWORD` in the app's secrets/settings.
4. Do not put the `.env` file or real client finance data in a public repository.
5. Validate that the hosted app can read the source files and that upload/reprocessing works.

Example secrets:

```toml
GROQ_API_KEY = "your_key_here"
GROQ_MODEL = "openai/gpt-oss-20b"
APP_PASSWORD = "choose-a-unique-password"
```

## Output definitions

- `matches.csv`: one row per allocation. A single bank credit allocated to multiple invoices creates multiple rows with the same transaction ID.
- `ageing.csv`: outstanding invoices only, with customer identity, due date, amount and ageing bucket.
- `friday_payment_run.csv`: all open bills, including paid/held/recommended statuses and explanations.
- `customer_ageing_summary.csv`: customer-level ageing totals for the dashboard.
- `exceptions.csv`: data-quality and human-review issues.

The submission form's exact required columns should be checked before final hand-in. Rename/reorder output fields if its schema differs. The initial AR figure is provisional because the provided bank statements cover November only; pre-November receipts and opening balances are missing.

## Project layout

```text
app.py
src/
  agent.py
  ingestion.py
  normalization.py
  payables.py
  receivables.py
  reconciliation.py
  workflow.py
  workspace.py
data/
  source_files/
  nagpur_branch_invoices/
outputs/
tests/
DECISIONS.md
AI_USE.md
README.md
requirements.txt
```
