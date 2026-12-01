from pathlib import Path

from src.agent import investigate_transaction
from src.workflow import run_pipeline

ROOT = Path(__file__).resolve().parents[1]


def test_agent_falls_back_to_human_review_without_api_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    result = run_pipeline(ROOT / "data")
    row = result["matches"].loc[result["matches"]["needs_human_review"]].iloc[0].to_dict()
    agent_result = investigate_transaction(row, result["invoices"], result["matches"])
    assert agent_result["requires_human_review"] is True
    assert agent_result["can_post_to_ledger"] is False
    assert agent_result["can_move_money"] is False
    assert agent_result["available"] is False


def test_policy_gate_preserves_agent_recommendation_fields():
    from src.agent import _policy_gate

    result = _policy_gate({"investigation": {
        "available": True,
        "decision": "human_review",
        "proposed_invoice": "INV-1034",
        "proposed_action": "confirm payer identity",
        "confidence": 0.84,
        "reasoning": "Amount and customer evidence suggest INV-1034.",
        "tool_calls": [],
    }})

    assert result["proposed_invoice"] == "INV-1034"
    assert result["confidence"] == 0.84
    assert result["proposed_action"] == "confirm payer identity"
    assert result["requires_human_review"] is True
    assert result["can_move_money"] is False
    assert result["can_post_to_ledger"] is False
