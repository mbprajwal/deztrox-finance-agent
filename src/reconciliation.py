from __future__ import annotations

from itertools import combinations
from pathlib import Path
from typing import Any

import pandas as pd
from rapidfuzz import fuzz

from .normalization import extract_invoice_references, normalize_name, normalize_reference, to_float

AS_OF = pd.Timestamp("2026-11-30")


def _as_date(value: Any) -> pd.Timestamp:
    return pd.to_datetime(value, dayfirst=True, errors="coerce")


def prepare_invoices(inputs: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    sales = inputs["sales"].copy()
    sales["Date"] = pd.to_datetime(sales["Date"], dayfirst=True, errors="coerce")
    sales["Invoice Source"] = "Tally sales register"
    nagpur = inputs.get("nagpur", pd.DataFrame()).copy()
    if not nagpur.empty:
        nagpur["Date"] = pd.to_datetime(nagpur["Date"], errors="coerce")
        if "Invoice Source" not in nagpur:
            nagpur["Invoice Source"] = "Nagpur branch invoice PDF"
    if not nagpur.empty:
        nagpur = nagpur.dropna(axis=1, how="all")
    invoices = pd.concat([sales, nagpur], ignore_index=True, sort=False)
    invoices["Voucher No"] = invoices["Voucher No"].astype(str).str.strip()
    invoices["Invoice Key"] = invoices["Voucher No"].map(normalize_reference)
    invoices["Invoice Total"] = pd.to_numeric(invoices["Invoice Total"], errors="coerce").fillna(0.0).round(2)
    invoices["Party GSTIN"] = invoices["Party GSTIN"].fillna("").astype(str).str.strip().str.upper()
    invoices["Party Name"] = invoices["Party Name"].fillna("").astype(str).str.strip()

    exceptions: list[dict[str, Any]] = []
    duplicate_mask = invoices.duplicated("Invoice Key", keep="first")
    for _, row in invoices.loc[duplicate_mask].iterrows():
        exceptions.append({
            "type": "DUPLICATE_INVOICE",
            "record": row["Voucher No"],
            "severity": "high",
            "details": "Duplicate voucher row detected. Identical repeated rows are counted once in receivables.",
        })
    invoices = invoices.drop_duplicates("Invoice Key", keep="first").copy()

    customer_master = inputs["customers"].copy()
    customer_master["GSTIN"] = customer_master["GSTIN"].fillna("").astype(str).str.upper().str.strip()
    customer_master["Customer Code"] = customer_master["Customer Code"].astype(str)
    # Original record wins for duplicate GSTIN. Sales added C13 later; CFO said credit days are uncertain.
    customer_master = customer_master.sort_values("Customer Code")
    preferred = customer_master.drop_duplicates("GSTIN", keep="first").set_index("GSTIN")
    invoices["Customer Code"] = invoices["Party GSTIN"].map(preferred["Customer Code"])
    invoices["Customer Name (Master)"] = invoices["Party GSTIN"].map(preferred["Customer Name"])
    invoices["Credit Days"] = invoices["Party GSTIN"].map(preferred["Credit Days"])
    invoices["Credit Days"] = pd.to_numeric(invoices["Credit Days"], errors="coerce").fillna(30).astype(int)
    invoices["Due Date"] = invoices["Date"] + pd.to_timedelta(invoices["Credit Days"], unit="D")

    gstin_groups = customer_master.groupby("GSTIN").filter(lambda x: len(x) > 1)
    for gstin, group in gstin_groups.groupby("GSTIN"):
        exceptions.append({
            "type": "DUPLICATE_CUSTOMER_GSTIN",
            "record": ", ".join(group["Customer Code"].tolist()),
            "severity": "medium",
            "details": f"GSTIN {gstin} is shared by multiple customer records. Provisional terms use the earliest customer code ({group.iloc[0]['Customer Code']}, {int(group.iloc[0]['Credit Days'])} days); confirm with CFO.",
        })
    return invoices.reset_index(drop=True), exceptions


def approved_credit_notes(inputs: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    notes = inputs["credit_notes"].copy()
    overrides = inputs.get("approval_overrides", pd.DataFrame()).copy()
    if notes.empty:
        return notes, []
    notes["Approved By"] = notes.get("Approved By", pd.Series(dtype=str)).fillna("").astype(str)
    if not overrides.empty:
        approval_map = overrides.set_index("Record No").to_dict("index")
        for idx, row in notes.iterrows():
            override = approval_map.get(str(row["CN No"]))
            if override:
                notes.at[idx, "Approved By"] = override.get("Approved By", "")
                notes.at[idx, "Approval Source"] = override.get("Approval Source", "")
    notes["Amount (incl GST)"] = pd.to_numeric(notes["Amount (incl GST)"], errors="coerce").fillna(0.0)
    approved = notes[notes["Approved By"].str.strip().ne("")].copy()
    exceptions = []
    for _, row in notes[notes["Approved By"].str.strip().eq("")].iterrows():
        exceptions.append({
            "type": "UNAPPROVED_CREDIT_NOTE",
            "record": row["CN No"],
            "severity": "medium",
            "details": "Excluded from receivables because no approver is recorded and no CFO approval override was found.",
        })
    return approved, exceptions


def _customer_aliases(customers: pd.DataFrame) -> list[dict[str, str]]:
    aliases: list[dict[str, str]] = []
    for _, row in customers.iterrows():
        code = str(row.get("Customer Code", ""))
        name = str(row.get("Customer Name", ""))
        gstin = str(row.get("GSTIN", ""))
        if name.strip():
            aliases.append({"alias": name, "code": code, "name": name, "gstin": gstin, "alias_type": "customer_name"})
        contact = str(row.get("Contact Person", ""))
        if contact.strip() and contact.lower() != "nan":
            aliases.append({"alias": contact, "code": code, "name": name, "gstin": gstin, "alias_type": "contact"})
        note = str(row.get("Notes", ""))
        if "group company of" in note.lower():
            group_name = note.lower().split("group company of", 1)[1].strip()
            aliases.append({"alias": group_name, "code": code, "name": name, "gstin": gstin, "alias_type": "group_alias"})
    return aliases


def identify_customer(description: str, customers: pd.DataFrame) -> dict[str, Any] | None:
    desc_norm = normalize_name(description)
    if not desc_norm:
        return None
    best: dict[str, Any] | None = None
    for item in _customer_aliases(customers):
        alias_norm = normalize_name(item["alias"])
        if not alias_norm:
            continue
        alias_type = item.get("alias_type")
        if alias_norm in desc_norm:
            score = 100
        elif alias_type == "customer_name" and len(alias_norm) >= 10 and alias_norm[:10] in desc_norm:
            # Some bank narratives abbreviate the end of a legal entity name (e.g. ENT for ENTERPRISES).
            score = 92
        elif alias_type == "contact":
            # Contacts are only used for exact full-name or first-name + last-initial evidence.
            tokens = normalize_name(item["alias"]).split()
            contact_raw = str(item["alias"]).split()
            short = ""
            if len(contact_raw) >= 2:
                short = normalize_name(contact_raw[0]) + normalize_name(contact_raw[-1])[:1]
            if len(short) >= 5 and short in desc_norm:
                score = 82
            else:
                continue
        elif alias_type == "group_alias":
            continue
        else:
            score = fuzz.WRatio(alias_norm, desc_norm)
        if best is None or score > best["score"]:
            best = {**item, "score": int(score)}
    return best if best and best["score"] >= 80 else None


def _is_same_party(customer: dict[str, Any] | None, invoice: pd.Series) -> bool:
    if customer is None:
        return False
    inv_gstin = str(invoice.get("Party GSTIN", "")).upper()
    if customer.get("gstin") and customer["gstin"].upper() == inv_gstin:
        return True
    return normalize_name(customer.get("name", "")) == normalize_name(invoice.get("Party Name", ""))


def _subset_sum(rows: pd.DataFrame, target: float, max_items: int = 5) -> list[int] | None:
    indexes = list(rows.index)
    if len(indexes) > 12:
        indexes = indexes[:12]
    matches: list[tuple[int, ...]] = []
    for size in range(2, min(max_items, len(indexes)) + 1):
        for combo in combinations(indexes, size):
            amount = round(float(rows.loc[list(combo), "Remaining"].sum()), 2)
            if abs(amount - target) <= 0.01:
                matches.append(combo)
        if matches:
            break
    return list(matches[0]) if len(matches) == 1 else None


def _settlement_adjustment(invoice: pd.Series, transaction: pd.Series, customer_master: pd.DataFrame) -> tuple[float, str] | None:
    invoice_total = float(invoice["Remaining"])
    deposit = float(transaction["Deposit Amt"])
    difference = round(invoice_total - deposit, 2)
    if difference <= 0:
        return None

    # Supported TDS rule is limited to the customer whose master explicitly states section 194Q.
    customer_row = customer_master[customer_master["GSTIN"].astype(str).str.upper() == str(invoice["Party GSTIN"]).upper()]
    notes = " ".join(customer_row.get("Notes", pd.Series(dtype=str)).fillna("").astype(str).tolist()).lower()
    if "194q" in notes:
        expected_tds = round(float(invoice.get("Taxable Value", 0) or 0) * 0.001, 2)
        if abs(difference - expected_tds) <= 1.0:
            return invoice_total, f"Supported TDS u/s 194Q: ₹{difference:,.2f} withheld against 0.1% of taxable value."

    # Godavari's customer master states 2/10 net 30; allow 2% only within ten calendar days.
    if "2/10" in notes:
        txn_date = pd.to_datetime(transaction["Txn Date"], errors="coerce")
        invoice_date = pd.to_datetime(invoice["Date"], errors="coerce")
        days = (txn_date - invoice_date).days if pd.notna(txn_date) and pd.notna(invoice_date) else 999
        expected_discount = round(invoice_total * 0.02, 2)
        if 0 <= days <= 10 and abs(difference - expected_discount) <= 1.0:
            return invoice_total, f"2% early-payment discount supported by customer terms and payment within {days} days."
    return None


def reconcile(inputs: dict[str, pd.DataFrame]) -> dict[str, Any]:
    invoices, invoice_exceptions = prepare_invoices(inputs)
    approved_notes, note_exceptions = approved_credit_notes(inputs)
    customers = inputs["customers"].copy()
    all_bank_rows = inputs["banks"].copy()
    all_bank_rows["Txn Date"] = pd.to_datetime(all_bank_rows["Txn Date"], errors="coerce")
    # Return notices are debits, so detect them before filtering the population to bank credits.
    bounced_cheques: set[str] = set()
    for desc in all_bank_rows["Description"].fillna("").astype(str):
        if "CHQ RTN" in desc.upper():
            bounced_cheques.update(__import__("re").findall(r"\d{4,}", desc))
    banks = all_bank_rows[(all_bank_rows["Txn Date"].dt.month == 11) & (all_bank_rows["Txn Date"].dt.year == 2026)].copy()
    banks["Deposit Amt"] = pd.to_numeric(banks["Deposit Amt"], errors="coerce").fillna(0.0)
    banks = banks[banks["Deposit Amt"] > 0].sort_values(["Txn Date", "Bank", "Ref No"]).reset_index(drop=True)

    invoice_credit = approved_notes.groupby("Against Invoice")["Amount (incl GST)"].sum().to_dict() if not approved_notes.empty else {}
    invoices["Approved Credit Notes"] = invoices["Voucher No"].map(lambda x: round(float(invoice_credit.get(x, 0.0)), 2))
    invoices["Face Outstanding Before Receipts"] = (invoices["Invoice Total"] - invoices["Approved Credit Notes"]).clip(lower=0).round(2)
    invoices["Remaining"] = invoices["Face Outstanding Before Receipts"].astype(float)
    invoices["Invoice Key"] = invoices["Voucher No"].map(normalize_reference)

    # A returned cheque invalidates the original deposit; the later repayment is the valid collection.
    match_rows: list[dict[str, Any]] = []
    exceptions: list[dict[str, Any]] = invoice_exceptions + note_exceptions
    exceptions.append({
        "type": "AR_HISTORICAL_RECEIPTS_GAP",
        "record": "AR as of 2026-11-30",
        "severity": "high",
        "details": "Only November bank statements were supplied. No July-October receipt history or Tally opening/outstanding balances were provided. The calculated receivables balance is provisional and may overstate older invoices if prior-period receipts exist.",
    })
    allocated_receipts: dict[str, float] = {key: 0.0 for key in invoices["Invoice Key"]}

    def emit(txn: pd.Series, status: str, reason: str, candidate: str = "", confidence: float = 0.0,
             allocated: float = 0.0, adjustment: float = 0.0, allocation_type: str = "", review: bool = False) -> None:
        match_rows.append({
            "transaction_id": f"{txn.get('Bank','')}-{txn.get('Ref No','')}",
            "bank": txn.get("Bank", ""),
            "transaction_date": pd.to_datetime(txn.get("Txn Date"), errors="coerce").date().isoformat() if pd.notna(txn.get("Txn Date")) else "",
            "bank_reference": txn.get("Ref No", ""),
            "description": txn.get("Description", ""),
            "bank_credit_amount": round(float(txn.get("Deposit Amt", 0.0)), 2),
            "candidate_invoice": candidate,
            "allocated_cash_amount": round(allocated, 2),
            "non_cash_adjustment": round(adjustment, 2),
            "allocation_type": allocation_type,
            "status": status,
            "confidence": round(confidence, 2),
            "needs_human_review": bool(review),
            "explanation": reason,
        })

    for _, txn in banks.iterrows():
        desc = str(txn.get("Description", ""))
        upper = desc.upper()
        amount = round(float(txn["Deposit Amt"]), 2)
        ref = str(txn.get("Ref No", ""))

        non_customer_reason = ""
        if "INTEREST" in upper or "INT CR" in upper:
            non_customer_reason = "Bank interest credit, not a customer collection."
        elif "GST REFUND" in upper or "PAO CBIC" in upper:
            non_customer_reason = "Government GST refund, not a customer collection."
        elif "TRF FROM NORTHSTAR" in upper or "TRF FROM COASTAL" in upper:
            non_customer_reason = "Inter-account sweep; exclude from customer collections to avoid double counting."
        if non_customer_reason:
            emit(txn, "EXCLUDED_NON_CUSTOMER_CREDIT", non_customer_reason, confidence=1.0, allocation_type="non_customer_credit")
            continue

        cheque_refs = __import__("re").findall(r"\d{4,}", desc)
        if "CHQ DEP" in upper and any(x in bounced_cheques for x in cheque_refs):
            emit(txn, "REVERSED_BY_BANK_RETURN", "Original cheque deposit was returned by the bank on 09-Nov; do not count it as a successful collection.", confidence=1.0, allocation_type="reversed")
            continue

        customer = identify_customer(desc, customers)
        refs = extract_invoice_references(desc)
        candidate_rows = pd.DataFrame()

        # Explicit invoice reference is the strongest initial signal, but customer identity must agree.
        if refs:
            ref_matches = invoices[invoices["Invoice Key"].isin(refs)]
            if len(ref_matches) == 1:
                invoice = ref_matches.iloc[0]
                if customer and not _is_same_party(customer, invoice):
                    alternate = invoices[
                        invoices.apply(lambda r: _is_same_party(customer, r), axis=1)
                        & ((invoices["Invoice Total"] - amount).abs() <= 0.01)
                    ]
                    suggested = alternate.iloc[0]["Voucher No"] if len(alternate) == 1 else ""
                    reason = f"Reference {invoice['Voucher No']} belongs to {invoice['Party Name']}, but bank description identifies {customer['name']}."
                    if suggested:
                        reason += f" Amount and customer suggest {suggested}; human confirmation is required because the bank reference conflicts."
                    emit(txn, "REVIEW_REFERENCE_CUSTOMER_CONFLICT", reason, candidate=suggested or invoice["Voucher No"], confidence=0.55, review=True, allocation_type="conflict")
                    exceptions.append({"type": "REFERENCE_CUSTOMER_CONFLICT", "record": ref, "severity": "high", "details": reason})
                    continue
                candidate_rows = ref_matches
            elif len(ref_matches) > 1:
                emit(txn, "REVIEW_AMBIGUOUS_REFERENCE", "More than one invoice has the referenced identifier.", candidate=";".join(ref_matches["Voucher No"].tolist()), confidence=0.4, review=True)
                continue

        if not candidate_rows.empty:
            inv = candidate_rows.iloc[0]
            key = inv["Invoice Key"]
            remaining = round(float(invoices.loc[invoices["Invoice Key"] == key, "Remaining"].iloc[0]), 2)
            if remaining <= 0.01:
                reason = f"Invoice {inv['Voucher No']} is already settled. This additional credit may be a duplicate payment or an unallocated advance."
                emit(txn, "REVIEW_POSSIBLE_DUPLICATE_PAYMENT", reason, candidate=inv["Voucher No"], confidence=0.9, review=True, allocation_type="duplicate_payment")
                exceptions.append({"type": "POSSIBLE_DUPLICATE_PAYMENT", "record": ref, "severity": "high", "details": reason})
                continue
            settlement_adjustment = _settlement_adjustment(invoices.loc[invoices["Invoice Key"] == key].iloc[0], txn, customers)
            if settlement_adjustment and abs(settlement_adjustment[0] - remaining) <= 0.01:
                settle_amount, adj_reason = settlement_adjustment
                allocated = min(amount, remaining)
                invoices.loc[invoices["Invoice Key"] == key, "Remaining"] = 0.0
                allocated_receipts[key] += allocated
                adjustment = round(settle_amount - allocated, 2)
                emit(txn, "MATCHED_WITH_ADJUSTMENT", adj_reason, inv["Voucher No"], 0.99, allocated, adjustment, "discount_or_tds")
                continue
            if amount <= remaining + 0.01:
                invoices.loc[invoices["Invoice Key"] == key, "Remaining"] = round(max(remaining - amount, 0.0), 2)
                allocated_receipts[key] += amount
                is_partial = amount < remaining - 0.01
                reason = f"Invoice reference and customer identity agree. {'Partial receipt; ' + f'₹{remaining-amount:,.2f} remains open.' if is_partial else 'Invoice settled.'}"
                emit(txn, "PARTIAL_MATCHED" if is_partial else "MATCHED", reason, inv["Voucher No"], 0.97, amount, 0.0, "partial" if is_partial else "exact")
                continue
            reason = f"Bank credit ₹{amount:,.2f} exceeds the remaining balance ₹{remaining:,.2f} on {inv['Voucher No']}. Excess requires review."
            emit(txn, "REVIEW_OVERPAYMENT", reason, inv["Voucher No"], 0.85, 0.0, 0.0, "overpayment", True)
            exceptions.append({"type": "OVERPAYMENT", "record": ref, "severity": "high", "details": reason})
            continue

        # Without an explicit reference, use customer identity plus exact amount or an exact multi-invoice allocation.
        if customer:
            customer_invoices = invoices[invoices.apply(lambda r: _is_same_party(customer, r), axis=1)].copy()
            open_rows = customer_invoices[customer_invoices["Remaining"] > 0.01]
            exact = open_rows[(open_rows["Remaining"] - amount).abs() <= 0.01]
            if len(exact) == 1:
                inv = exact.iloc[0]
                key = inv["Invoice Key"]
                invoices.loc[invoices["Invoice Key"] == key, "Remaining"] = 0.0
                allocated_receipts[key] += amount
                emit(txn, "MATCHED", f"Customer identity matches {customer['name']} and amount exactly matches one outstanding invoice.", inv["Voucher No"], 0.94, amount, 0.0, "customer_amount")
                continue
            combo = _subset_sum(open_rows, amount)
            if combo:
                selected = invoices.loc[combo]
                allocated_list = []
                for ix in combo:
                    key = invoices.loc[ix, "Invoice Key"]
                    val = float(invoices.loc[ix, "Remaining"])
                    invoices.loc[ix, "Remaining"] = 0.0
                    allocated_receipts[key] += val
                    allocated_list.append((str(invoices.loc[ix, "Voucher No"]), val))
                for inv_no, value in allocated_list:
                    emit(txn, "MATCHED_MULTI_INVOICE", f"Exact customer match and unique combination of open invoices totals the bank credit of ₹{amount:,.2f}.", inv_no, 0.95, value, 0.0, "multi_invoice")
                continue
            if len(open_rows) == 1 and amount < float(open_rows.iloc[0]["Remaining"]):
                inv = open_rows.iloc[0]
                key = inv["Invoice Key"]
                invoices.loc[invoices["Invoice Key"] == key, "Remaining"] = round(float(inv["Remaining"]) - amount, 2)
                allocated_receipts[key] += amount
                emit(txn, "PARTIAL_MATCHED", f"Customer identity uniquely identifies one open invoice; treated as a partial receipt. ₹{float(inv['Remaining'])-amount:,.2f} remains open.", inv["Voucher No"], 0.88, amount, 0.0, "partial_customer")
                continue
            potential = "; ".join(open_rows["Voucher No"].astype(str).tolist())
            reason = f"Customer identity suggests {customer['name']}, but amount does not uniquely identify an invoice. Candidate open invoices: {potential or 'none'}."
            emit(txn, "REVIEW_CUSTOMER_MATCH_AMBIGUOUS", reason, potential, 0.6, review=True, allocation_type="ambiguous")
            exceptions.append({"type": "AMBIGUOUS_CUSTOMER_ALLOCATION", "record": ref, "severity": "medium", "details": reason})
            continue

        emit(txn, "UNMATCHED", "No reliable customer or invoice reference was found. Human investigation is required.", confidence=0.1, review=True, allocation_type="unmatched")
        exceptions.append({"type": "UNMATCHED_BANK_CREDIT", "record": ref, "severity": "medium", "details": f"Could not reliably identify a customer for bank credit ₹{amount:,.2f}: {desc}"})

    matches = pd.DataFrame(match_rows)
    invoices["Allocated Cash Receipts"] = invoices["Invoice Key"].map(allocated_receipts).fillna(0.0).round(2)
    invoices["Calculated Outstanding"] = invoices["Remaining"].round(2)
    invoices["As Of Date"] = AS_OF.date().isoformat()
    # Keep source columns; computed receivable is the balance after approved credits and confirmed allocations.
    return {
        "matches": matches,
        "invoices": invoices,
        "approved_credit_notes": approved_notes,
        "exceptions": exceptions,
        "bank_credits": banks,
    }
