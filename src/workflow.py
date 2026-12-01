from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from .ingestion import load_inputs
from .payables import build_payment_run
from .receivables import build_ageing, customer_ageing_summary
from .reconciliation import reconcile


def run_pipeline(data_dir: Path, output_dir: Path | None = None) -> dict[str, Any]:
    inputs = load_inputs(data_dir)
    reconciliation = reconcile(inputs)
    ageing = build_ageing(reconciliation["invoices"])
    customer_summary = customer_ageing_summary(ageing)
    payment_run, payment_summary, payment_exceptions = build_payment_run(inputs)

    exceptions = reconciliation["exceptions"] + payment_exceptions
    if output_dir:
        output_dir.mkdir(parents=True, exist_ok=True)
        reconciliation["matches"].to_csv(output_dir / "matches.csv", index=False)
        ageing.to_csv(output_dir / "ageing.csv", index=False)
        payment_run.to_csv(output_dir / "friday_payment_run.csv", index=False)
        customer_summary.to_csv(output_dir / "customer_ageing_summary.csv", index=False)
        pd.DataFrame(exceptions).to_csv(output_dir / "exceptions.csv", index=False)

    return {
        "inputs": inputs,
        "matches": reconciliation["matches"],
        "invoices": reconciliation["invoices"],
        "ageing": ageing,
        "customer_summary": customer_summary,
        "payment_run": payment_run,
        "payment_summary": payment_summary,
        "exceptions": pd.DataFrame(exceptions),
        "approved_credit_notes": reconciliation["approved_credit_notes"],
        "bank_credits": reconciliation["bank_credits"],
    }
