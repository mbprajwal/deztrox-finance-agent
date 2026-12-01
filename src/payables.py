from __future__ import annotations

import re
from typing import Any

import pandas as pd

from .normalization import normalize_name, normalize_reference, to_float

RUN_DATE = pd.Timestamp("2026-12-04")
MIN_CASH_RESERVE = 1_000_000.00


def _vendor_msme_map(vendors: pd.DataFrame) -> dict[str, str]:
    mapping = {}
    for _, row in vendors.iterrows():
        code = str(row["Vendor Code"])
        name = str(row["Vendor Name"])
        master_value = str(row.get("MSME (Udyam)", "Unknown")).lower()
        if code in {"V01", "V02"}:  # CFO confirmation in 01-Dec email
            mapping[code] = "Yes (CFO confirmed)"
        elif "yes" in master_value:
            mapping[code] = str(row.get("MSME (Udyam)"))
        elif "no" in master_value:
            mapping[code] = "No"
        else:
            mapping[code] = "Unknown"
    return mapping


def _matched_paid_bill(bill: pd.Series, vendors: pd.DataFrame, debits: pd.DataFrame) -> tuple[bool, str]:
    vendor = vendors[vendors["Vendor Code"].astype(str) == str(bill["Vendor Code"])]
    if vendor.empty:
        return False, ""
    vendor_name = str(vendor.iloc[0]["Vendor Name"])
    invoice_ref = normalize_reference(bill.get("Vendor Invoice No", ""))
    po_ref = normalize_reference(bill.get("PO No", ""))
    bill_amount = to_float(bill.get("Amount (incl GST)"))
    for _, txn in debits.iterrows():
        desc = str(txn.get("Description", ""))
        desc_norm = normalize_reference(desc)
        if normalize_name(vendor_name) not in normalize_name(desc):
            continue
        if abs(to_float(txn.get("Withdrawal Amt")) - bill_amount) > 0.01:
            continue
        if (invoice_ref and invoice_ref in desc_norm) or (po_ref and po_ref in desc_norm):
            return True, str(txn.get("Ref No", ""))
    return False, ""


def build_payment_run(inputs: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, dict[str, Any], list[dict[str, Any]]]:
    bills = inputs["bills"].copy()
    vendors = inputs["vendors"].copy()
    banks = inputs["banks"].copy()
    bills["Bill Date"] = pd.to_datetime(bills["Bill Date"], errors="coerce")
    bills["Amount (incl GST)"] = pd.to_numeric(bills["Amount (incl GST)"], errors="coerce").fillna(0.0)
    vendors["Vendor Code"] = vendors["Vendor Code"].astype(str)
    bills["Vendor Code"] = bills["Vendor Code"].astype(str)

    northstar = banks[(banks["Bank"] == "Northstar")].copy()
    if not northstar.empty:
        northstar["Txn Date"] = pd.to_datetime(northstar["Txn Date"], errors="coerce")
    debits = northstar[northstar["Withdrawal Amt"].fillna(0).astype(float) > 0].copy()
    balances = northstar.dropna(subset=["Closing Balance"]).copy()
    balances["Closing Balance"] = pd.to_numeric(balances["Closing Balance"], errors="coerce")
    if not balances.empty:
        latest_row = balances.sort_values("Txn Date").iloc[-1]
        current_balance = float(latest_row["Closing Balance"])
    else:
        current_balance = 0.0
    available_to_pay = max(0.0, current_balance - MIN_CASH_RESERVE)
    msme_map = _vendor_msme_map(vendors)

    # Identify exact duplicates by vendor + vendor invoice number + amount.
    duplicate_groups = bills.groupby(["Vendor Code", "Vendor Invoice No", "Amount (incl GST)"], dropna=False).filter(lambda x: len(x) > 1)
    duplicate_bill_numbers = set(duplicate_groups["Bill No"].astype(str))

    output: list[dict[str, Any]] = []
    exceptions: list[dict[str, Any]] = []
    for _, bill in bills.iterrows():
        vendor_rows = vendors[vendors["Vendor Code"] == str(bill["Vendor Code"])]
        vendor = vendor_rows.iloc[0] if not vendor_rows.empty else pd.Series(dtype=object)
        vendor_name = str(vendor.get("Vendor Name", "Unknown vendor"))
        terms = int(to_float(vendor.get("Payment Terms (days)"), 30))
        due_date = bill["Bill Date"] + pd.Timedelta(days=terms) if pd.notna(bill["Bill Date"]) else pd.NaT
        amount = round(float(bill["Amount (incl GST)"]), 2)
        msme_status = msme_map.get(str(bill["Vendor Code"]), "Unknown")
        bank_changed = bool(str(vendor.get("Bank Details Changed On", "")).strip() not in {"", "nan", "NaT"})
        paid, payment_ref = _matched_paid_bill(bill, vendors, debits)
        approval = str(bill.get("Approved By", "")).strip()
        grn_note = str(bill.get("GRN Note", "")).strip()
        discount_text = str(vendor.get("Early Pay Discount", ""))
        discount_pct = 0.0
        discount_days = 0
        discount_match = re.search(r"([\d.]+)%\s*if paid within\s*(\d+)\s*days", discount_text, flags=re.I)
        if discount_match:
            discount_pct = float(discount_match.group(1))
            discount_days = int(discount_match.group(2))
        days_from_bill = (RUN_DATE - bill["Bill Date"]).days if pd.notna(bill["Bill Date"]) else 999
        discount_eligible = bool(discount_pct and 0 <= days_from_bill <= discount_days)
        discount_amount = round(amount * discount_pct / 100, 2) if discount_eligible else 0.0
        proposed_amount = round(amount - discount_amount, 2)
        days_past_due = max(0, (RUN_DATE - due_date).days) if pd.notna(due_date) else 0

        status = "RECOMMEND"
        blockers: list[str] = []
        priority = "P3"
        if paid:
            status = "PAID"
            proposed_amount = 0.0
            blockers.append(f"Exact vendor, reference and amount matched bank debit {payment_ref}.")
        elif str(bill["Bill No"]) in duplicate_bill_numbers:
            status = "HOLD_DUPLICATE"
            proposed_amount = 0.0
            blockers.append("Duplicate vendor invoice number and amount appears on multiple bill records.")
        elif not approval or approval.lower() == "nan":
            status = "HOLD_MISSING_APPROVAL"
            proposed_amount = 0.0
            blockers.append("No approver is recorded on the bill.")
        elif grn_note and re.search(r"\b(\d+)\s+of\s+(\d+)\s+(bags|units|cases)", grn_note, re.I):
            status = "HOLD_GRN_DISCREPANCY"
            proposed_amount = 0.0
            blockers.append(f"Goods receipt discrepancy: {grn_note}. Quantity and payable amount need verification.")
        elif bank_changed:
            status = "HOLD_BANK_DETAILS_VERIFICATION"
            proposed_amount = 0.0
            blockers.append("Vendor bank details changed recently. Independently verify through a previously known contact before payment.")
        elif msme_status.startswith("Yes"):
            priority = "P1"
        elif days_past_due > 0:
            priority = "P2"
        elif discount_eligible:
            priority = "P2"
        else:
            priority = "P3"

        # CFO specifically asked for Sharma's ₹1.64 lakh bill to be in Friday's run.
        if str(bill["Bill No"]) == "B-506":
            priority = "P1"
            blockers.append("CFO specifically requested this ₹1.64 lakh Sharma Packaging bill in Friday's run; verify bank details and reconcile the separate ₹1.64 lakh claim.")
        elif str(bill["Bill No"]) == "B-514" and bank_changed:
            blockers.append("Additional Sharma Packaging bill is ₹98,000; it is separate from the CFO's ₹1.64 lakh claim.")

        output.append({
            "bill_no": str(bill["Bill No"]),
            "vendor_code": str(bill["Vendor Code"]),
            "vendor_name": vendor_name,
            "vendor_invoice_no": str(bill["Vendor Invoice No"]),
            "bill_date": bill["Bill Date"].date().isoformat() if pd.notna(bill["Bill Date"]) else "",
            "due_date": due_date.date().isoformat() if pd.notna(due_date) else "",
            "payment_terms_days": terms,
            "days_past_due": days_past_due,
            "gross_bill_amount": amount,
            "msme_status": msme_status,
            "discount_eligible": discount_eligible,
            "discount_amount": discount_amount,
            "recommended_payment_amount": proposed_amount,
            "priority": priority,
            "status": status,
            "bank_details_changed": bank_changed,
            "approval_status": approval if approval and approval.lower() != "nan" else "Missing",
            "grn_note": grn_note,
            "payment_blockers": " | ".join(blockers),
        })

    result = pd.DataFrame(output)
    # Allocate the protected cash envelope to eligible recommendations only.
    eligible = result[result["status"] == "RECOMMEND"].copy()
    priority_rank = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
    eligible["_rank"] = eligible["priority"].map(priority_rank).fillna(9)
    eligible = eligible.sort_values(["_rank", "due_date", "bill_date"])
    remaining_budget = available_to_pay
    for idx in eligible.index:
        value = float(result.loc[idx, "recommended_payment_amount"])
        if value <= remaining_budget + 0.01:
            result.loc[idx, "status"] = "RECOMMEND"
            remaining_budget = round(remaining_budget - value, 2)
        else:
            result.loc[idx, "status"] = "DEFER_CASH_RESERVE"
            result.loc[idx, "recommended_payment_amount"] = 0.0
            result.loc[idx, "payment_blockers"] = (str(result.loc[idx, "payment_blockers"]) + " | " if result.loc[idx, "payment_blockers"] else "") + "Would breach the ₹10 lakh Northstar cash reserve if paid in this run."

    recommended_total = round(result.loc[result["status"] == "RECOMMEND", "recommended_payment_amount"].sum(), 2)
    summary = {
        "run_date": RUN_DATE.date().isoformat(),
        "northstar_closing_balance": round(current_balance, 2),
        "minimum_cash_reserve": MIN_CASH_RESERVE,
        "available_to_pay": round(available_to_pay, 2),
        "recommended_total": recommended_total,
        "projected_northstar_balance": round(current_balance - recommended_total, 2),
        "reserve_preserved": current_balance - recommended_total >= MIN_CASH_RESERVE,
    }
    for _, row in result.iterrows():
        if row["status"].startswith("HOLD"):
            exceptions.append({"type": row["status"], "record": row["bill_no"], "severity": "high", "details": row["payment_blockers"]})
    return result.sort_values(["priority", "due_date", "vendor_name"]).reset_index(drop=True), summary, exceptions
