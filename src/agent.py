from __future__ import annotations

import json
import os
from typing import Any, TypedDict

import pandas as pd
from rapidfuzz import fuzz

from .normalization import normalize_name, normalize_reference

SYSTEM_PROMPT = """You are the investigation agent for Saffron Valley Foods' finance operations.

You investigate bank-credit exceptions using the local read-only tools provided.

Your responsibilities:
1. Investigate ambiguous bank transactions.
2. Identify possible customer and invoice matches.
3. Compare bank payment amounts with invoice outstanding balances.
4. Inspect previous payment history where relevant.
5. Recommend a match, partial match, non-customer classification, or human review.

Rules:
- Always call tools to inspect evidence before making a recommendation.
- Never invent invoice numbers, amounts, customer identities, approval evidence, or accounting treatments.
- Matching amounts alone do not prove customer identity.
- A customer name in a bank description may differ from the registered customer name. Investigate possible relationships but never assume they are the same person.
- Distinguish invoice identification confidence from allocation approval.
- Never claim an invoice is fully settled if an outstanding balance remains.
- If evidence conflicts or is incomplete, explicitly request human review.
- Never make payments or post receipts to Tally.
- Never modify receivable balances or accounting records.

After gathering evidence through tools, you MUST produce a final structured JSON decision.

Return ONLY valid JSON using this structure:

{
  "decision": "match | partial_match | human_review | non_customer",
  "candidate_invoice": "invoice number or empty string",
  "confidence": 0.0,
  "reasoning": "Explanation of the evidence and decision",
  "proposed_action": "Recommended next step"
}

Confidence must be a number between 0 and 1.

If evidence is conflicting or insufficient, choose human_review.

A recommendation is not a ledger posting, payment, or final accounting approval.
"""
TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "find_invoice",
            "description": "Find invoices by invoice number or reference. Read-only.",
            "parameters": {"type": "object", "properties": {"invoice_reference": {"type": "string"}}, "required": ["invoice_reference"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_customer_invoices",
            "description": "Search customer and invoice records by customer name or description text. Read-only.",
            "parameters": {"type": "object", "properties": {"customer_query": {"type": "string"}}, "required": ["customer_query"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_customer_payment_history",
            "description": "Find other bank credits with similar customer descriptions. Read-only.",
            "parameters": {"type": "object", "properties": {"customer_query": {"type": "string"}}, "required": ["customer_query"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_human_review",
            "description": "Create a structured request for a person to resolve an ambiguous finance exception. Read-only; no ledger or payment action.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string"},
                    "information_needed": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["reason", "information_needed"],
            },
        },
    },
]

class AgentState(TypedDict, total=False):
    transaction: dict[str, Any]
    invoices: list[dict[str, Any]]
    all_matches: list[dict[str, Any]]
    investigation: dict[str, Any]
    policy_result: dict[str, Any]


def _tool_find_invoice(reference: str, invoices: pd.DataFrame) -> list[dict[str, Any]]:
    target = normalize_reference(reference)
    found = invoices[invoices["Voucher No"].map(normalize_reference) == target]
    cols = [c for c in ["Voucher No", "Party Name", "Party GSTIN", "Date", "Invoice Total", "Approved Credit Notes", "Calculated Outstanding"] if c in found]
    return found[cols].to_dict("records")


def _tool_search_customer(query: str, invoices: pd.DataFrame) -> list[dict[str, Any]]:
    scored = []
    query_norm = normalize_name(query)
    for _, row in invoices.iterrows():
        name = str(row.get("Party Name", ""))
        score = fuzz.WRatio(query_norm, normalize_name(name))
        if score >= 55:
            scored.append((score, row))
    scored.sort(key=lambda x: x[0], reverse=True)
    out = []
    seen = set()
    for score, row in scored[:8]:
        invoice_no = str(row.get("Voucher No", ""))
        if invoice_no in seen:
            continue
        seen.add(invoice_no)
        out.append({
            "similarity": score,
            "invoice_no": invoice_no,
            "customer": str(row.get("Party Name", "")),
            "gstin": str(row.get("Party GSTIN", "")),
            "invoice_amount": float(row.get("Invoice Total", 0) or 0),
            "outstanding": float(row.get("Calculated Outstanding", 0) or 0),
        })
    return out


def _tool_payment_history(query: str, matches: pd.DataFrame) -> list[dict[str, Any]]:
    q = normalize_name(query)
    if matches.empty:
        return []
    rows = []
    for _, row in matches.iterrows():
        desc = str(row.get("description", ""))
        if fuzz.partial_ratio(q, normalize_name(desc)) >= 60:
            rows.append({
                "date": str(row.get("transaction_date", "")),
                "bank_reference": str(row.get("bank_reference", "")),
                "description": desc,
                "amount": float(row.get("bank_credit_amount", 0) or 0),
                "status": str(row.get("status", "")),
            })
    return rows[:10]



def _groq_investigate(state: AgentState) -> dict[str, Any]:
    """
    Investigate a bank transaction using Groq tool calling.

    Workflow:
    1. Send transaction context to the LLM.
    2. Allow the LLM to call read-only finance tools.
    3. Return tool results to the LLM.
    4. Perform a separate final reasoning call.
    5. Validate the structured response.
    6. Fall back to human review if anything fails.
    """

    api_key = os.getenv("GROQ_API_KEY", "").strip()

    if not api_key:
        return {
            "available": False,
            "decision": "human_review",
            "confidence": 0.0,
            "reasoning": (
                "GROQ_API_KEY is not configured. "
                "This transaction remains in human review."
            ),
            "tool_calls": [],
        }

    try:
        from groq import Groq

    except ImportError:
        return {
            "available": False,
            "decision": "human_review",
            "confidence": 0.0,
            "reasoning": (
                "Groq package is not installed. "
                "Install it using pip install groq."
            ),
            "tool_calls": [],
        }

    # --------------------------------------------------
    # 1. Prepare transaction and finance data
    # --------------------------------------------------

    txn = state["transaction"]

    invoices = pd.DataFrame(
        state.get("invoices", [])
    )

    matches = pd.DataFrame(
        state.get("all_matches", [])
    )

    client = Groq(api_key=api_key)

    model = os.getenv(
        "GROQ_MODEL",
        "openai/gpt-oss-20b"
    )

    user_context = {
        "bank_transaction": txn,
        "deterministic_match_status": txn.get("status"),
        "deterministic_explanation": txn.get("explanation"),
        "instruction": (
            "Investigate this exception using the available "
            "read-only tools. Compare invoice outstanding "
            "balances against the bank credit. Do not make "
            "payments or accounting entries."
        ),
    }

    messages = [
        {
            "role": "system",
            "content": SYSTEM_PROMPT,
        },
        {
            "role": "user",
            "content": json.dumps(
                user_context,
                default=str
            ),
        },
    ]

    tool_log = []
    final_text = ""

    # --------------------------------------------------
    # 2. Tool execution loop
    # --------------------------------------------------

    max_tool_rounds = 6

    for iteration in range(max_tool_rounds):

        try:
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                tools=TOOL_SCHEMAS,
                tool_choice=(
                    "required" if iteration == 0 else "auto"
                ),
                temperature=0.1,
                max_tokens=1200,
            )

        except Exception as exc:
            return {
                "available": False,
                "model": model,
                "decision": "human_review",
                "confidence": 0.0,
                "reasoning": (
                    f"Groq investigation failed: "
                    f"{type(exc).__name__}: {str(exc)[:300]}. "
                    "Human review required."
                ),
                "tool_calls": tool_log,
            }

        message = response.choices[0].message

        if message.content:
            final_text = message.content

        tool_calls = message.tool_calls or []

        # The model has finished requesting tools.
        if not tool_calls:
            break

        # Preserve the assistant's tool-call message.
        messages.append(
            message.model_dump(exclude_none=True)
        )

        # --------------------------------------------------
        # 3. Execute requested read-only tools
        # --------------------------------------------------

        for call in tool_calls:

            name = call.function.name

            try:
                args = json.loads(
                    call.function.arguments or "{}"
                )

            except json.JSONDecodeError:
                args = {}

            if name == "find_invoice":

                result = _tool_find_invoice(
                    args.get("invoice_reference", ""),
                    invoices,
                )

            elif name == "search_customer_invoices":

                result = _tool_search_customer(
                    args.get("customer_query", ""),
                    invoices,
                )

            elif name == "get_customer_payment_history":

                result = _tool_payment_history(
                    args.get("customer_query", ""),
                    matches,
                )

            elif name == "request_human_review":

                result = {
                    "status": "HUMAN_REVIEW_REQUESTED",
                    "transaction_id": txn.get(
                        "transaction_id", ""
                    ),
                    "reason": args.get(
                        "reason",
                        "Evidence is incomplete or conflicting."
                    ),
                    "information_needed": args.get(
                        "information_needed", []
                    ),
                    "payment_or_ledger_action": False,
                }

            else:

                result = {
                    "error": f"Unknown tool: {name}"
                }

            # Record tool execution for the dashboard.
            tool_log.append({
                "tool": name,
                "arguments": args,
                "result": result,
            })

            # Return tool output to the model.
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "content": json.dumps(
                    result,
                    default=str
                ),
            })

    # --------------------------------------------------
    # 4. Explicit final reasoning call
    # --------------------------------------------------

    try:

        final_messages = messages + [
            {
                "role": "user",
                "content": (
                    "Complete your investigation using all "
                    "the evidence returned by your tools.\n\n"

                    "Do not call more tools.\n\n"

                    "Compare the bank credit amount with "
                    "candidate invoice outstanding balances.\n\n"

                    "Consider customer identity, invoice "
                    "references, previous receipts and "
                    "conflicting evidence.\n\n"

                    "Return ONLY valid JSON with these fields:\n"

                    "{"
                    '"decision": "match | partial_match | '
                    'human_review | non_customer", '

                    '"candidate_invoice": "invoice number or empty string", '

                    '"confidence": 0.0, '

                    '"reasoning": "explanation of evidence", '

                    '"proposed_action": "recommended next step"'
                    "}\n\n"

                    "If evidence is conflicting or insufficient, "
                    "choose human_review.\n"

                    "Never invent evidence or approve a financial "
                    "allocation based only on an amount match."
                ),
            }
        ]

        final_response = client.chat.completions.create(
            model=model,
            messages=final_messages,
            temperature=0.1,
            max_tokens=1000,
        )

        final_text = (
            final_response.choices[0].message.content or ""
        )

    except Exception as exc:

        return {
            "available": False,
            "model": model,
            "decision": "human_review",
            "confidence": 0.0,
            "reasoning": (
                f"Final reasoning failed: "
                f"{type(exc).__name__}: {str(exc)[:300]}. "
                "All collected evidence is retained for "
                "human review."
            ),
            "tool_calls": tool_log,
        }

    # --------------------------------------------------
    # 5. Parse and validate final JSON
    # --------------------------------------------------

    parsed = {}

    try:

        start = final_text.find("{")
        end = final_text.rfind("}")

        if start >= 0 and end > start:

            parsed = json.loads(
                final_text[start:end + 1]
            )

    except (json.JSONDecodeError, TypeError):

        parsed = {}

    # Only these decisions are permitted.
    valid_decisions = {
        "match",
        "partial_match",
        "human_review",
        "non_customer",
    }

    decision = parsed.get("decision")

    try:

        confidence = float(
            parsed.get("confidence", 0)
        )

    except (ValueError, TypeError):

        confidence = 0.0

    # --------------------------------------------------
    # 6. Safe fallback
    # --------------------------------------------------

    if (
        decision not in valid_decisions
        or not parsed.get("reasoning")
        or not 0 <= confidence <= 1
    ):

        return {
            "available": True,
            "model": model,
            "decision": "human_review",
            "proposed_invoice": "",
            "confidence": 0.0,
            "reasoning": (
                "The model returned an invalid or incomplete "
                "structured response. Human review required.\n\n"
                f"Raw response: {final_text[:1000]}"
            ),
            "proposed_action": "request_human_review",
            "tool_calls": tool_log,
        }

    # --------------------------------------------------
    # 7. Return validated investigation
    # --------------------------------------------------

    return {
        "available": True,
        "model": model,
        "decision": decision,
        "proposed_invoice": parsed.get(
            "candidate_invoice", ""
        ),
        "confidence": confidence,
        "reasoning": parsed["reasoning"],
        "proposed_action": parsed.get(
            "proposed_action",
            "request_human_review"
        ),
        "tool_calls": tool_log,
    }

def _policy_gate(state: AgentState) -> dict[str, Any]:
    result = state.get("investigation", {})
    # The LLM may investigate and recommend, but it cannot override deterministic accounting controls.
    return {
        # Preserve the model's recommendation as a recommendation only.
        "decision": result.get("decision", "human_review"),
        "proposed_invoice": result.get("proposed_invoice", ""),
        "proposed_action": result.get("proposed_action", "request_human_review"),
        "confidence": float(result.get("confidence", 0.0) or 0.0),
        "requires_human_review": True,
        "can_post_to_ledger": False,
        "can_move_money": False,
        "reasoning": result.get("reasoning", "Evidence insufficient; human review required."),
        "tool_calls": result.get("tool_calls", []),
        "model": result.get("model", "Not available"),
        "available": result.get("available", False),
        "policy_status": "HUMAN_APPROVAL_REQUIRED",
        "policy_note": "The agent's invoice candidate and confidence are advisory. A reviewer must confirm identity and allocation. No receivable balance is changed, no payment is initiated, and no ledger entry is posted.",
    }


def investigate_transaction(transaction: dict[str, Any], invoices: pd.DataFrame, all_matches: pd.DataFrame) -> dict[str, Any]:
    """LangGraph investigation flow with local read-only tools and a hard human-review gate."""
    initial: AgentState = {
        "transaction": transaction,
        "invoices": invoices.to_dict("records"),
        "all_matches": all_matches.to_dict("records"),
    }

    try:
        from langgraph.graph import END, StateGraph

        graph = StateGraph(AgentState)

        def investigate_node(state: AgentState) -> dict[str, Any]:
            return {"investigation": _groq_investigate(state)}

        def gate_node(state: AgentState) -> dict[str, Any]:
            return {"policy_result": _policy_gate(state)}

        graph.add_node("investigate", investigate_node)
        graph.add_node("policy_gate", gate_node)
        graph.set_entry_point("investigate")
        graph.add_edge("investigate", "policy_gate")
        graph.add_edge("policy_gate", END)
        result = graph.compile().invoke(initial)
        return result["policy_result"]
    except ImportError:
        investigation = _groq_investigate(initial)
        return _policy_gate({"investigation": investigation})
