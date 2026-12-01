from pathlib import Path

from src.workflow import run_pipeline

ROOT = Path(__file__).resolve().parents[1]


def _run():
    return run_pipeline(ROOT / "data")


def test_every_november_credit_is_represented():
    result = _run()
    assert result["bank_credits"]["Deposit Amt"].gt(0).all()
    assert result["bank_credits"]["Ref No"].nunique() == 26
    assert result["matches"]["transaction_id"].nunique() == 26


def test_bounced_cheque_and_repayment_are_not_double_counted():
    result = _run()
    matches = result["matches"].set_index("transaction_id")
    assert matches.loc["Northstar-NSB-005", "status"] == "REVERSED_BY_BANK_RETURN"
    assert matches.loc["Northstar-NSB-019", "candidate_invoice"] == "INV-0988"
    assert matches.loc["Northstar-NSB-019", "status"] == "MATCHED"


def test_nagpur_invoices_are_loaded_and_matched():
    result = _run()
    invoices = set(result["invoices"]["Voucher No"])
    assert {"NGP-0087", "NGP-0089", "NGP-0090", "NGP-0091"}.issubset(invoices)
    matches = result["matches"].set_index("transaction_id")
    assert matches.loc["Coastal-CSB-001", "candidate_invoice"] == "NGP-0087"
    assert matches.loc["Coastal-CSB-003", "status"] == "PARTIAL_MATCHED"
    assert matches.loc["Coastal-CSB-004", "candidate_invoice"] == "NGP-0091"


def test_multi_invoice_tds_discount_and_conflict_behaviour():
    result = _run()
    matches = result["matches"]
    konkan = matches[matches["transaction_id"] == "Northstar-NSB-008"]
    assert set(konkan["candidate_invoice"]) == {"INV-1007", "INV-1008", "INV-1033"}
    assert len(konkan) == 3
    assert matches.loc[matches["transaction_id"] == "Northstar-NSB-009", "status"].iloc[0] == "MATCHED_WITH_ADJUSTMENT"
    assert matches.loc[matches["transaction_id"] == "Northstar-NSB-014", "status"].iloc[0] == "MATCHED_WITH_ADJUSTMENT"
    sai = matches[matches["transaction_id"] == "Northstar-NSB-016"].iloc[0]
    assert sai["status"] == "REVIEW_REFERENCE_CUSTOMER_CONFLICT"
    assert sai["candidate_invoice"] == "INV-1034"


def test_meera_credit_note_override_is_applied():
    result = _run()
    approved = result["approved_credit_notes"].set_index("CN No")
    assert approved.loc["CN-0042", "Approved By"] == "Meera Iyer (CFO)"
    metro_invoice = result["invoices"].set_index("Voucher No").loc["INV-0995"]
    assert metro_invoice["Approved Credit Notes"] == 105000
    assert metro_invoice["Calculated Outstanding"] == 0


def test_payables_reserve_and_holds():
    result = _run()
    run = result["payment_run"].set_index("bill_no")
    assert run.loc["B-503", "status"] == "PAID"
    assert run.loc["B-512", "status"] == "PAID"
    assert run.loc["B-506", "status"] == "HOLD_BANK_DETAILS_VERIFICATION"
    assert run.loc["B-508", "status"] == "HOLD_DUPLICATE"
    assert run.loc["B-510", "status"] == "HOLD_MISSING_APPROVAL"
    assert run.loc["B-513", "status"] == "HOLD_GRN_DISCREPANCY"
    assert run.loc["B-511", "status"] == "RECOMMEND"
    assert run.loc["B-515", "recommended_payment_amount"] == 235200
    summary = result["payment_summary"]
    assert summary["reserve_preserved"] is True or bool(summary["reserve_preserved"])
    assert summary["projected_northstar_balance"] >= 1_000_000


def test_receivables_calculated_from_only_confirmed_allocations():
    result = _run()
    assert round(result["ageing"]["outstanding_amount"].sum(), 2) == 1_304_890.00
    # The explicit-reference/customer conflict must remain unpaid until a person reviews it.
    sai_invoice = result["invoices"].set_index("Voucher No").loc["INV-1034"]
    assert sai_invoice["Calculated Outstanding"] == 36750


def test_comprehensive_additive_demo_upload_changes_dashboard_inputs(tmp_path):
    import shutil

    workspace = tmp_path / "data"
    shutil.copytree(ROOT / "data", workspace)
    shutil.copy(
        ROOT / "demo_uploads" / "demo_bank_credits.csv",
        workspace / "source_files" / "demo_bank_credits.csv",
    )
    result = run_pipeline(workspace)
    demo = result["matches"].loc[result["matches"]["bank_reference"].str.startswith("DEMO-")]

    assert demo["transaction_id"].nunique() == 15
    assert result["matches"]["transaction_id"].nunique() == 41
    statuses = demo.groupby("status")["transaction_id"].nunique().to_dict()
    assert statuses["MATCHED"] == 9
    assert statuses["PARTIAL_MATCHED"] == 2
    assert statuses["REVIEW_REFERENCE_CUSTOMER_CONFLICT"] == 1
    assert statuses["REVIEW_POSSIBLE_DUPLICATE_PAYMENT"] == 1
    assert statuses["UNMATCHED"] == 1
    assert statuses["EXCLUDED_NON_CUSTOMER_CREDIT"] == 1

    sai = demo.loc[demo["bank_reference"] == "DEMO-010"].iloc[0]
    assert sai["candidate_invoice"] == "INV-1034"
    assert sai["allocated_cash_amount"] == 0
    assert bool(sai["needs_human_review"])

    duplicate = demo.loc[demo["bank_reference"] == "DEMO-011"].iloc[0]
    assert duplicate["status"] == "REVIEW_POSSIBLE_DUPLICATE_PAYMENT"
    assert round(result["ageing"]["outstanding_amount"].sum(), 2) == 285350.00
