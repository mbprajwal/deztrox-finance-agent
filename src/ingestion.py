from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd
import fitz

from .normalization import to_float

AS_OF_DATE = pd.Timestamp("2026-11-30")
RUN_DATE = pd.Timestamp("2026-12-04")


def read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path, encoding="utf-8-sig")


def parse_coastal_statement(pdf_path: Path) -> pd.DataFrame:
    """Extract the structured Coastal statement. The supplied statement contains credits only."""
    if not pdf_path.exists():
        return pd.DataFrame(columns=["Txn Date", "Description", "Ref No", "Withdrawal Amt", "Deposit Amt", "Closing Balance"])
    doc = fitz.open(pdf_path)
    lines = [line.strip() for page in doc for line in page.get_text("text").splitlines() if line.strip()]
    rows: list[dict[str, Any]] = []
    i = 0
    while i < len(lines):
        if re.fullmatch(r"\d{2}/\d{2}/\d{2}", lines[i]):
            if i + 4 < len(lines):
                txn_date, description, ref = lines[i], lines[i + 1], lines[i + 2]
                amount = to_float(lines[i + 3])
                balance = to_float(lines[i + 4])
                rows.append({
                    "Txn Date": pd.to_datetime(txn_date, format="%d/%m/%y", errors="coerce"),
                    "Description": description,
                    "Ref No": ref,
                    "Value Date": pd.NaT,
                    "Withdrawal Amt": 0.0,
                    "Deposit Amt": amount,
                    "Closing Balance": balance,
                    "Bank": "Coastal",
                    "Source File": pdf_path.name,
                })
                i += 5
                continue
        i += 1
    return pd.DataFrame(rows)


def parse_nagpur_invoice(pdf_path: Path) -> dict[str, Any] | None:
    """Parse a text-based Nagpur invoice. Image-only scans use the override CSV."""
    try:
        doc = fitz.open(pdf_path)
        text = "\n".join(page.get_text("text") for page in doc)
    except Exception:
        return None
    if not text.strip():
        return None

    def capture(pattern: str) -> str:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        return match.group(1).strip() if match else ""

    invoice_no = capture(r"Invoice\s*No\s*:\s*([A-Z0-9\-]+)")
    date = capture(r"Date\s*:\s*([0-9\-/]+)")
    party = capture(r"Bill\s*To\s*:\s*(.+)")
    gstin = capture(r"Buyer\s*GSTIN\s*:\s*([A-Z0-9]+)")
    total = capture(r"Invoice\s*Total\s*([\d,]+\.\d{2})")
    if not (invoice_no and date and party and gstin and total):
        return None
    return {
        "Date": pd.to_datetime(date, dayfirst=True, errors="coerce"),
        "Voucher No": invoice_no,
        "Party Name": party,
        "Party GSTIN": gstin,
        "Taxable Value": None,
        "CGST": None,
        "SGST": None,
        "IGST": None,
        "Invoice Total": to_float(total),
        "Invoice Source": pdf_path.name,
    }


def load_inputs(data_dir: Path) -> dict[str, pd.DataFrame]:
    src = data_dir / "source_files"
    sales = read_csv(src / "sales_register_tally_export.csv")
    customers = read_csv(src / "customer_master.csv")
    credit_notes = read_csv(src / "credit_notes.csv")
    vendors = read_csv(src / "vendor_master.csv")
    bills = read_csv(src / "ap_open_bills.csv")
    northstar = read_csv(src / "northstar_bank_current_ac_01-27nov2026.csv")
    email_txns = read_csv(src / "northstar_email_transactions.csv")
    # Optional additive upload used for workspace demonstrations. This file
    # contains only new rows and does not replace the bundled bank statement.
    demo_bank_credits = read_csv(src / "demo_bank_credits.csv")
    overrides = read_csv(src / "approval_overrides.csv")
    nagpur_overrides = read_csv(src / "nagpur_invoice_overrides.csv")

    northstar = pd.concat([northstar, email_txns, demo_bank_credits], ignore_index=True, sort=False)
    northstar["Txn Date"] = pd.to_datetime(northstar.get("Txn Date"), dayfirst=True, errors="coerce")
    northstar["Deposit Amt"] = pd.to_numeric(northstar.get("Deposit Amt"), errors="coerce").fillna(0.0)
    northstar["Withdrawal Amt"] = pd.to_numeric(northstar.get("Withdrawal Amt"), errors="coerce").fillna(0.0)
    northstar["Bank"] = "Northstar"
    northstar["Source File"] = "northstar_bank_current_ac_01-27nov2026.csv + CFO email supplement"

    coastal = parse_coastal_statement(src / "coastal_bank_collections_nov2026.pdf")
    banks = pd.concat([northstar, coastal], ignore_index=True, sort=False)
    banks["Txn Date"] = pd.to_datetime(banks["Txn Date"], errors="coerce")
    banks["Deposit Amt"] = pd.to_numeric(banks["Deposit Amt"], errors="coerce").fillna(0.0)
    banks["Withdrawal Amt"] = pd.to_numeric(banks["Withdrawal Amt"], errors="coerce").fillna(0.0)
    banks["Ref No"] = banks["Ref No"].fillna("").astype(str)

    # Parse text-based branch invoices, then add the visually checked scan extraction.
    pdf_rows: list[dict[str, Any]] = []
    for pdf in (data_dir / "nagpur_branch_invoices").glob("*.pdf"):
        row = parse_nagpur_invoice(pdf)
        if row:
            pdf_rows.append(row)
    if not nagpur_overrides.empty:
        for _, row in nagpur_overrides.iterrows():
            pdf_rows.append({
                "Date": pd.to_datetime(row["Date"], dayfirst=True, errors="coerce"),
                "Voucher No": row["Invoice No"],
                "Party Name": row["Party Name"],
                "Party GSTIN": row["Party GSTIN"],
                "Taxable Value": None,
                "CGST": None,
                "SGST": None,
                "IGST": None,
                "Invoice Total": to_float(row["Invoice Total"]),
                "Invoice Source": row["Source File"],
            })
    nagpur = pd.DataFrame(pdf_rows)

    return {
        "sales": sales,
        "customers": customers,
        "credit_notes": credit_notes,
        "vendors": vendors,
        "bills": bills,
        "banks": banks,
        "nagpur": nagpur,
        "approval_overrides": overrides,
    }
