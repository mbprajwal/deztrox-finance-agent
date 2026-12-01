from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from src.agent import investigate_transaction  # noqa: E402
from src.workflow import run_pipeline  # noqa: E402
from src.workspace import create_upload_workspace  # noqa: E402

st.set_page_config(page_title="Saffron Valley | Finance Ops", page_icon="💼", layout="wide")

def get_secret(name: str, default: str = "") -> str:
    value = os.getenv(name, "")
    try:
        value = value or st.secrets.get(name, "")
    except Exception:
        pass
    return str(value or default)

def money(value: float) -> str:
    return f"₹{value:,.0f}"

def safe_num(series: pd.Series) -> float:
    return float(pd.to_numeric(series, errors="coerce").fillna(0).sum()) if not series.empty else 0.0

password_required = get_secret("APP_PASSWORD")
if password_required:
    entered = st.text_input("Access password", type="password")
    if entered != password_required:
        st.info("Enter the access password to view the finance dashboard.")
        st.stop()

st.title("Saffron Valley Foods")
st.caption("Finance Operations Agent · November 2026 · Read-only decision support")

with st.sidebar:
    st.header("Data workspace")
    st.write("Upload replacement source files or an additive bank-credit CSV. The dashboard recalculates from the uploaded workspace.")
    uploads = st.file_uploader(
        "Upload source files",
        type=["csv", "pdf", "zip"],
        accept_multiple_files=True,
        help="Replacement files must keep the original filename. For a safe live demo, upload demo_bank_credits.csv to add 15 synthetic bank credits without replacing the supplied statement.",
        key="workspace_uploads",
    )
    st.download_button(
        "Download sample bank-credit upload",
        data=(ROOT / "demo_uploads" / "demo_bank_credits.csv").read_bytes(),
        file_name="demo_bank_credits.csv",
        mime="text/csv",
        help="This adds 15 synthetic demonstration transactions covering matched, partial, conflicting, duplicate, unmatched and non-customer credits.",
        use_container_width=True,
    )
    if uploads:
        st.caption("Files in this run:")
        for uploaded in uploads:
            st.write(f"• {uploaded.name}")
        st.caption("To return to the original data, remove the uploaded file using the × control in the uploader.")
    else:
        st.caption("Using the bundled November source data. Upload a file to recalculate.")
    st.divider()
    llm_ready = bool(get_secret("GROQ_API_KEY"))
    st.write("AI investigation: " + ("Connected" if llm_ready else "Not configured"))
    st.caption("Deterministic finance calculations remain available without an API key.")
    st.divider()
    st.caption("No payment execution or ledger-posting capability exists in this application.")

workspace = create_upload_workspace(ROOT / "data", uploads)
try:
    results = run_pipeline(workspace, ROOT / "outputs")
except Exception as exc:
    st.error(f"Could not process the supplied inputs: {exc}")
    st.exception(exc)
    st.stop()

if uploads:
    st.success(f"Workspace recalculated using {len(uploads)} uploaded file(s). Dashboard figures below reflect the current upload set.")

matches = results["matches"].copy()
ageing = results["ageing"].copy()
customer_summary = results["customer_summary"].copy()
payment_run = results["payment_run"].copy()
exceptions = results["exceptions"].copy()
payment_summary = results["payment_summary"]

# Transaction-level reconciliation view keeps multi-invoice allocations compact.
if not matches.empty:
    def first_nonempty(values):
        vals = [str(v) for v in values if pd.notna(v) and str(v).strip()]
        return ", ".join(dict.fromkeys(vals))
    compact = matches.groupby("transaction_id", as_index=False).agg(
        date=("transaction_date", "first"),
        bank=("bank", "first"),
        payer=("description", "first"),
        bank_amount=("bank_credit_amount", "first"),
        invoices=("candidate_invoice", first_nonempty),
        allocated=("allocated_cash_amount", "sum"),
        status=("status", first_nonempty),
        review=("needs_human_review", "max"),
    )
    compact["payer"] = compact["payer"].str.slice(0, 54)
    compact["bank_amount_display"] = compact["bank_amount"].map(money)
    compact["allocated_display"] = compact["allocated"].map(money)
    total_credits = int(matches["transaction_id"].nunique())
    matched_count = int(compact["status"].str.contains("MATCHED", case=False, na=False).sum())
    review_count = int(compact["review"].sum())
else:
    compact = pd.DataFrame()
    total_credits = matched_count = review_count = 0

open_ar = safe_num(ageing.get("outstanding_amount", pd.Series(dtype=float)))
overdue = safe_num(ageing.loc[ageing["days_past_due"] > 0, "outstanding_amount"]) if not ageing.empty else 0.0
recommended = safe_num(payment_run.loc[payment_run["status"] == "RECOMMEND", "recommended_payment_amount"]) if not payment_run.empty else 0.0
held = safe_num(payment_run.loc[payment_run["status"].str.startswith("HOLD", na=False), "gross_bill_amount"]) if not payment_run.empty else 0.0

# Executive snapshot
st.subheader("November finance snapshot")
k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("Bank credits", f"{total_credits}")
k2.metric("Matched / allocated", f"{matched_count}")
k3.metric("Needs review", f"{review_count}")
k4.metric("Open receivables", money(open_ar))
k5.metric("Friday proposal", money(recommended))
st.info("All outputs are advisory. The app cannot move money or post transactions to Tally or another ledger.")
st.warning(f"Receivables are provisional: {money(open_ar)} compared with the team's approximate ₹15.40 lakh estimate. Prior-period receipt history and opening balances were not supplied.")

recon_tab, ar_tab, ap_tab, exceptions_tab, agent_tab = st.tabs([
    "Bank reconciliation", "Receivables", "Payables", "Exceptions & decisions", "AI agent"
])

with recon_tab:
    st.subheader("November bank credits")
    if not compact.empty:
        status_options = ["All"] + sorted(compact["status"].dropna().unique().tolist())
        selected_status = st.selectbox("Status", status_options, key="recon_status")
        shown = compact if selected_status == "All" else compact[compact["status"] == selected_status]
        display = shown[["date", "payer", "bank_amount_display", "invoices", "status"]].rename(columns={
            "date": "Date", "payer": "Bank description", "bank_amount_display": "Credit", "invoices": "Invoice candidate", "status": "Status"
        })
        st.dataframe(display, use_container_width=True, hide_index=True)
        st.download_button("Download matches.csv", matches.to_csv(index=False).encode("utf-8-sig"), "matches.csv", "text/csv")
        st.markdown("**Transaction detail**")
        tx_id = st.selectbox("Select a bank credit", compact["transaction_id"].tolist(), format_func=lambda x: f"{x} · {compact.loc[compact.transaction_id == x, 'bank_amount_display'].iloc[0]}")
        detail = matches[matches["transaction_id"] == tx_id].copy()
        cols = ["candidate_invoice", "allocated_cash_amount", "non_cash_adjustment", "allocation_type", "status", "confidence", "needs_human_review"]
        st.dataframe(detail[cols].rename(columns={
            "candidate_invoice": "Invoice", "allocated_cash_amount": "Allocated", "non_cash_adjustment": "Adjustment",
            "allocation_type": "Type", "status": "Status", "confidence": "Rule confidence", "needs_human_review": "Review"
        }), use_container_width=True, hide_index=True)
        st.caption(str(detail["explanation"].iloc[0]))
    else:
        st.success("No bank credits found.")

with ar_tab:
    st.subheader("Who owes what · 30 November 2026")
    overdue_pct = (overdue / open_ar * 100) if open_ar else 0
    a, b, c, d = st.columns(4)
    a.metric("Total outstanding", money(open_ar))
    b.metric("Overdue", money(overdue), f"{overdue_pct:.1f}% of total")
    c.metric("Customers owing", str(customer_summary["customer_name"].nunique()) if not customer_summary.empty else "0")
    aged90 = safe_num(ageing.loc[ageing["days_past_due"] > 90, "outstanding_amount"]) if not ageing.empty else 0
    d.metric("Over 90 days", money(aged90))
    if not ageing.empty:
        bucket_order = ["Not Yet Due", "1-30 Days", "31-60 Days", "61-90 Days", "90+ Days"]
        bucket_data = ageing.groupby("ageing_bucket", as_index=False, observed=False)["outstanding_amount"].sum()
        bucket_data["ageing_bucket"] = pd.Categorical(bucket_data["ageing_bucket"], categories=bucket_order, ordered=True)
        bucket_data = bucket_data.sort_values("ageing_bucket")
        st.markdown("**Receivables ageing distribution**")
        st.bar_chart(bucket_data.set_index("ageing_bucket")["outstanding_amount"])
        st.markdown("**Largest outstanding customers**")
        top = customer_summary.head(10)[["customer_name", "total_outstanding"]].rename(columns={"customer_name": "Customer", "total_outstanding": "Outstanding"})
        st.bar_chart(top.set_index("Customer"))
        st.dataframe(top.assign(Outstanding=top["Outstanding"].map(money)), use_container_width=True, hide_index=True)
        st.download_button("Download ageing.csv", ageing.to_csv(index=False).encode("utf-8-sig"), "ageing.csv", "text/csv")
        with st.expander("Invoice-level detail"):
            cols = ["customer_name", "invoice_no", "due_date", "invoice_amount", "approved_credit_notes", "allocated_cash_receipts", "outstanding_amount", "days_past_due", "ageing_bucket"]
            detail_ar = ageing[cols].rename(columns={
                "customer_name":"Customer", "invoice_no":"Invoice", "due_date":"Due date", "invoice_amount":"Invoice amount",
                "approved_credit_notes":"Credit notes", "allocated_cash_receipts":"Receipts", "outstanding_amount":"Outstanding",
                "days_past_due":"Days overdue", "ageing_bucket":"Ageing"
            })
            st.dataframe(detail_ar, use_container_width=True, hide_index=True)
        with st.expander("Customer ageing summary"):
            st.dataframe(customer_summary, use_container_width=True, hide_index=True)
        with st.expander("Approved credit notes applied"):
            st.dataframe(results["approved_credit_notes"], use_container_width=True, hide_index=True)
    else:
        st.success("No outstanding customer balances were calculated.")

with ap_tab:
    st.subheader("Friday 4 December · payment proposal")
    p1, p2, p3, p4 = st.columns(4)
    p1.metric("Northstar balance", money(payment_summary["northstar_closing_balance"]))
    p2.metric("Cash above reserve", money(payment_summary["available_to_pay"]))
    p3.metric("Proposed payments", money(payment_summary["recommended_total"]))
    p4.metric("Projected balance", money(payment_summary["projected_northstar_balance"]))
    st.progress(min(1.0, payment_summary["projected_northstar_balance"] / payment_summary["northstar_closing_balance"]) if payment_summary["northstar_closing_balance"] else 0.0, text="Projected cash retained")
    st.markdown("**Payment priority queue**")
    if not payment_run.empty:
        priority_view = payment_run.copy()
        priority_view["payment_display"] = priority_view["recommended_payment_amount"].map(money)
        priority_view["bill_display"] = priority_view["gross_bill_amount"].map(money)
        short = priority_view[["vendor_name", "bill_no", "payment_display", "priority", "status"]].rename(columns={
            "vendor_name":"Vendor", "bill_no":"Bill", "payment_display":"Proposed amount", "priority":"Priority", "status":"Status"
        })
        st.dataframe(short, use_container_width=True, hide_index=True)
        st.download_button("Download friday_payment_run.csv", payment_run.to_csv(index=False).encode("utf-8-sig"), "friday_payment_run.csv", "text/csv")
        with st.expander("Payment controls and supporting details"):
            st.dataframe(payment_run[["bill_no", "vendor_name", "gross_bill_amount", "due_date", "msme_status", "discount_amount", "payment_blockers"]], use_container_width=True, hide_index=True)
    st.caption(f"Minimum ₹10 lakh Northstar reserve is protected. {money(held)} of gross bills are currently on hold. Sharma Packaging remains P1 at the CFO's request, pending independent verification of changed bank details. This is not a payment instruction.")

with exceptions_tab:
    st.subheader("Exceptions requiring attention")
    if not exceptions.empty:
        e1, e2, e3 = st.columns(3)
        e1.metric("Total exceptions", len(exceptions))
        e2.metric("High severity", int((exceptions["severity"].str.lower() == "high").sum()) if "severity" in exceptions else 0)
        e3.metric("Medium severity", int((exceptions["severity"].str.lower() == "medium").sum()) if "severity" in exceptions else 0)
        view = exceptions.copy()
        view["details_short"] = view["details"].astype(str).str.slice(0, 125)
        st.dataframe(view[["type", "record", "severity", "details_short"]].rename(columns={
            "type":"Issue", "record":"Record", "severity":"Severity", "details_short":"Why it matters"
        }), use_container_width=True, hide_index=True)
        with st.expander("Full exception evidence"):
            for _, row in exceptions.iterrows():
                st.markdown(f"**{row.get('type','Exception')} · {row.get('record','')}**")
                st.write(row.get("details", ""))
        st.download_button("Download exceptions.csv", exceptions.to_csv(index=False).encode("utf-8-sig"), "exceptions.csv", "text/csv")
    else:
        st.success("No exceptions detected.")

    st.divider()
    st.subheader("Decisions and assumptions")
    decisions = [
        ("CN-0042 · ₹1,05,000", "Confirmed", "Included based on Meera's explicit approval on 1 December."),
        ("Shree Balaji customer terms", "Provisional", "Use original C01 record and 30-day terms pending master-data confirmation."),
        ("Nashik and Sharma MSME status", "Confirmed by CFO", "CFO email confirmation overrides Unknown master values."),
        ("Sharma Packaging bank details", "Pending verification", "CFO requested P1 priority. Independently verify changed bank details through a previously known contact."),
        ("INV-1027 duplicate", "Provisional", "Identical duplicate row counted once pending confirmation."),
        ("Northstar to Coastal sweep", "Excluded", "Internal transfer, not customer collection."),
        ("Historical receivables", "Provisional", "November statements do not include opening balances or July-October receipts."),
        ("Payment and ledger actions", "Disabled", "No tool or code path can move money or post to an accounting ledger."),
    ]
    decision_df = pd.DataFrame(decisions, columns=["Decision", "Classification", "Rationale"])
    st.dataframe(decision_df, use_container_width=True, hide_index=True)
    with st.expander("Full operational decision log"):
        st.markdown((ROOT / "DECISIONS.md").read_text(encoding="utf-8"))

with agent_tab:
    st.subheader("Exception investigation")
    review_items = matches[matches["needs_human_review"]].drop_duplicates("transaction_id") if not matches.empty else pd.DataFrame()
    if review_items.empty:
        st.success("No bank transactions currently require human review.")
    else:
        labels = {row["transaction_id"]: f'{row["transaction_date"]} · {row["bank"]} · {money(float(row["bank_credit_amount"]))} · {str(row["description"])[:48]}' for _, row in review_items.iterrows()}
        selected_id = st.selectbox("Choose an exception", list(labels), format_func=lambda x: labels[x], key="agent_exception")
        selected = review_items[review_items["transaction_id"] == selected_id].iloc[0].to_dict()
        st.write(selected.get("explanation", ""))
        if st.button("Investigate selected transaction", type="primary"):
            with st.spinner("Inspecting invoice and payment evidence..."):
                st.session_state["agent_result"] = investigate_transaction(selected, results["invoices"], matches)
                st.session_state["agent_transaction_id"] = selected_id
        if st.session_state.get("agent_transaction_id") == selected_id and st.session_state.get("agent_result"):
            agent_result = st.session_state["agent_result"]
            st.markdown("**Agent assessment**")
            x, y, z = st.columns(3)
            x.metric("Recommendation", str(agent_result.get("decision", "Human review")))
            y.metric("Candidate invoice", str(agent_result.get("proposed_invoice") or "None"))
            y.caption(f"Invoice identification confidence: {float(agent_result.get('confidence', 0)):.0%}")
            z.metric("Final control", "Human approval required")
            st.write(agent_result.get("reasoning", "No explanation returned."))
            if agent_result.get("tool_calls"):
                with st.expander("Read-only tool evidence"):
                    st.json(agent_result["tool_calls"])
            st.warning(agent_result.get("policy_note", "No allocation is accepted without human review."))

    st.divider()
    st.subheader("Finance Agent Playground")
    st.caption("Ask questions about the current uploaded data. The assistant can explain and analyse, but cannot change records or execute finance actions.")
    if "finance_chat" not in st.session_state:
        st.session_state["finance_chat"] = []
    for msg in st.session_state["finance_chat"]:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
    prompt = st.chat_input("Ask about collections, receivables, vendors or exceptions...")
    if prompt:
        st.session_state["finance_chat"].append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            if not get_secret("GROQ_API_KEY"):
                answer = "The Groq API key is not configured. Exception investigation and deterministic dashboards still work. Configure GROQ_API_KEY to enable conversational analysis."
            else:
                try:
                    from groq import Groq
                    context = {
                        "as_of": "2026-11-30",
                        "receivables_total_provisional": open_ar,
                        "overdue_receivables": overdue,
                        "top_customers": customer_summary.head(10).to_dict("records"),
                        "payment_summary": payment_summary,
                        "payment_queue": payment_run[["vendor_name","bill_no","recommended_payment_amount","priority","status","payment_blockers"]].to_dict("records") if not payment_run.empty else [],
                        "exceptions": exceptions.to_dict("records"),
                        "reconciliation_status_counts": compact["status"].value_counts().to_dict() if not compact.empty else {},
                    }
                    client = Groq(api_key=get_secret("GROQ_API_KEY"))
                    response = client.chat.completions.create(
                        model=get_secret("GROQ_MODEL", "openai/gpt-oss-20b"),
                        messages=[
                            {"role":"system","content":"You are a read-only finance analyst for Saffron Valley Foods. Answer only from the supplied structured context. State when data is provisional or unavailable. Never invent facts, approve payments, change accounting records, or claim to execute actions. Keep answers concise and explain calculations."},
                            {"role":"user","content":f"Current finance context:\n{json.dumps(context, default=str)}\n\nQuestion: {prompt}"},
                        ],
                        temperature=0.1,
                        max_tokens=900,
                    )
                    answer = response.choices[0].message.content or "No response returned."
                except Exception as exc:
                    answer = f"Agent request failed safely: {type(exc).__name__}: {str(exc)[:250]}"
            st.markdown(answer)
        st.session_state["finance_chat"].append({"role":"assistant","content":answer})

st.divider()
st.caption("Finance Operations Agent · Deterministic finance engine + optional read-only Groq agent · No payment or ledger write capability")
