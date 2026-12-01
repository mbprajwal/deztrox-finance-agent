from __future__ import annotations

import pandas as pd

AS_OF_DATE = pd.Timestamp("2026-11-30")


def build_ageing(invoices: pd.DataFrame) -> pd.DataFrame:
    df = invoices.copy()
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
    df["Due Date"] = pd.to_datetime(df["Due Date"], errors="coerce")
    df["Calculated Outstanding"] = pd.to_numeric(df["Calculated Outstanding"], errors="coerce").fillna(0.0).round(2)
    df["Days Past Due"] = (AS_OF_DATE - df["Due Date"]).dt.days.clip(lower=0).fillna(0).astype(int)
    df["Ageing Bucket"] = pd.cut(
        df["Days Past Due"],
        bins=[-1, 0, 30, 60, 90, 100000],
        labels=["Not Yet Due", "1-30 Days", "31-60 Days", "61-90 Days", "90+ Days"],
    ).astype(str)
    df["Ageing Bucket"] = df["Ageing Bucket"].replace("nan", "Not Yet Due")
    output = df[df["Calculated Outstanding"] > 0.01].copy()
    output["calculation_basis"] = "Provisional: only supplied November bank credits were applied; no pre-November receipt ledger was supplied."
    output = output.rename(columns={
        "Voucher No": "invoice_no",
        "Date": "invoice_date",
        "Party Name": "customer_name",
        "Party GSTIN": "customer_gstin",
        "Customer Code": "customer_code",
        "Credit Days": "credit_days",
        "Due Date": "due_date",
        "Invoice Total": "invoice_amount",
        "Approved Credit Notes": "approved_credit_notes",
        "Allocated Cash Receipts": "allocated_cash_receipts",
        "Calculated Outstanding": "outstanding_amount",
        "Days Past Due": "days_past_due",
        "Ageing Bucket": "ageing_bucket",
        "Invoice Source": "source",
    })
    columns = [
        "customer_code", "customer_name", "customer_gstin", "invoice_no", "invoice_date", "due_date",
        "credit_days", "invoice_amount", "approved_credit_notes", "allocated_cash_receipts",
        "outstanding_amount", "days_past_due", "ageing_bucket", "source", "calculation_basis",
    ]
    for col in columns:
        if col not in output:
            output[col] = None
    return output[columns].sort_values(["days_past_due", "customer_name", "invoice_date"], ascending=[False, True, True]).reset_index(drop=True)


def customer_ageing_summary(ageing: pd.DataFrame) -> pd.DataFrame:
    if ageing.empty:
        return pd.DataFrame(columns=["customer_code", "customer_name", "total_outstanding", "not_yet_due", "1_30_days", "31_60_days", "61_90_days", "90_plus_days"])
    pivot = ageing.pivot_table(
        index=["customer_code", "customer_name"],
        columns="ageing_bucket",
        values="outstanding_amount",
        aggfunc="sum",
        fill_value=0.0,
        observed=False,
    ).reset_index()
    pivot.columns.name = None
    for bucket in ["Not Yet Due", "1-30 Days", "31-60 Days", "61-90 Days", "90+ Days"]:
        if bucket not in pivot:
            pivot[bucket] = 0.0
    pivot["total_outstanding"] = pivot[["Not Yet Due", "1-30 Days", "31-60 Days", "61-90 Days", "90+ Days"]].sum(axis=1).round(2)
    pivot = pivot.rename(columns={
        "Not Yet Due": "not_yet_due", "1-30 Days": "1_30_days", "31-60 Days": "31_60_days",
        "61-90 Days": "61_90_days", "90+ Days": "90_plus_days",
    })
    return pivot[["customer_code", "customer_name", "total_outstanding", "not_yet_due", "1_30_days", "31_60_days", "61_90_days", "90_plus_days"]].sort_values("total_outstanding", ascending=False)
