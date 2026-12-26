"""Lesson 15C. Internal StateGraph nodes. Never register the raw commit as an LLM tool."""
from decimal import Decimal
from typing import TypedDict

from langchain_core.tools import tool
from langgraph.graph import START, END, StateGraph
from langgraph.types import interrupt
from corvia.schema import Decision


class ReviewState(TypedDict, total=False):
    proposal: dict
    question: str
    answer: str
    status: str
    decision: dict | None
    candidate: dict | None


@tool
def ask_officer(question: str) -> str:
    """Ask one sanitized clarification question. An answer never grants approval."""
    if not question.strip():
        raise ValueError("Empty question")
    reply = interrupt({"type": "question", "question": question})
    if not isinstance(reply, dict) or reply.get("type") != "answer":
        raise ValueError("Expected an officer answer")
    answer = reply.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("Missing answer")
    return answer.strip()


def clarify(state):
    # The policy engine must reconsider this answer before making a new proposal.
    answer = ask_officer.invoke({"question": state["question"]})
    return {"answer": answer, "status": "REASSESS", "decision": None, "candidate": None}


def needs_officer(plan):
    """Consume only the trusted output of assess_proposal, never model arguments."""
    rules = plan.get("approval_rules")
    if not isinstance(rules, list) or not set(rules) <= {"A1", "A2", "A3", "A4"}:
        raise ValueError("Missing or invalid approval rules")
    expected = ("PENDING", "REVIEW_DECISION") if rules else ("NOT_REQUIRED", "PREPARE_DECISION")
    if (plan.get("approval_status"), plan.get("next_step")) != expected:
        raise ValueError("Incomplete or inconsistent gate")
    amounts = [Decimal(str(plan[k])) for k in ("compensation_eur", "care_eur", "total_payout_eur")]
    if any(not x.is_finite() or x < 0 or x != x.quantize(Decimal(".01")) for x in amounts):
        raise ValueError("Invalid amounts")
    comp, care, total = amounts
    if (comp > 0) != (plan["outcome"] == "PAY") or (total > 0) != (plan["outcome"] in ("PAY", "CARE_ONLY")):
        raise ValueError("Inconsistent outcome")
    if comp + care != total or (total >= 600) != ("A1" in rules):
        raise ValueError("Inconsistent total or A1")
    if plan["reason"].startswith("EXTRAORDINARY_") and "A2" not in rules:
        raise ValueError("Missing A2")
    return bool(rules)


def submit_decision(state, config):
    """Return a reviewed Decision for downstream recording. No service calls here."""
    proposal = state["proposal"]
    plan = proposal["plan"]
    required = needs_officer(plan)
    cid = config["configurable"]["thread_id"]
    if cid != proposal["claim_id"]:
        raise ValueError("Wrong claim thread")
    count = proposal["passengers_compensated"]
    if type(count) is not int or count < 0 or (count > 0) != (plan["outcome"] == "PAY"):
        raise ValueError("Check passenger count")
    d = Decision(claim_id=cid, outcome=plan["outcome"], reason=plan["reason"],
                 compensation_eur=plan["compensation_eur"], care_eur=plan["care_eur"],
                 passengers_compensated=count, evidence=proposal["evidence"])
    args = d.model_dump(mode="json")
    if not required:
        return {"status": "READY", "decision": args, "candidate": None}

    response = interrupt({
        "action_requests": [{"name": "submit_decision", "args": args,
                             "description": "Review " + ", ".join(plan["approval_rules"])}],
        "review_configs": [{"action_name": "submit_decision",
                            "allowed_decisions": ["approve", "edit", "reject"]}]
    })
    choices = response.get("decisions") if isinstance(response, dict) else None
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise ValueError("Expected one sign-off decision")
    choice = choices[0]
    action = choice.get("type")
    if action == "approve":
        return {"status": "READY", "decision": {**args, "officer_reviewed": True,
                                               "officer_action": "approve"}, "candidate": None}
    if action == "reject":
        return {"status": "REJECTED", "decision": None, "candidate": None}
    if action == "edit":
        edited = choice.get("edited_action")
        if not isinstance(edited, dict) or edited.get("name") != "submit_decision":
            raise ValueError("Unexpected edit target")
        changes = edited.get("args")
        if not isinstance(changes, dict) or changes.get("claim_id") != cid:
            raise ValueError("Edit belongs to another claim")
        fields = ("outcome", "reason", "compensation_eur", "care_eur")
        candidate = {k: changes[k] for k in fields}
        Decision.model_validate({**args, **candidate})
        return {"status": "REVALIDATE", "candidate": candidate, "decision": None}
    raise ValueError("Unknown officer action")


def build_review_graph(saver):
    builder = StateGraph(ReviewState)
    builder.add_node("clarify", clarify)
    builder.add_node("submit_decision", submit_decision)
    builder.add_conditional_edges(START, lambda s: "clarify" if s.get("question") else "submit_decision")
    builder.add_edge("clarify", END)
    builder.add_edge("submit_decision", END)
    return builder.compile(checkpointer=saver)
