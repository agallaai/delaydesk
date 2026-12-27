"""Run from the DelayDesk project root. Synthetic data only."""
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from harness.officer_bot import OfficerBot
from starter.officer_flow import build_review_graph, needs_officer


def run_tests(folder):
    db = str(Path(folder) / "officer.sqlite")
    bot = OfficerBot()
    def invoke(cid, value):
        # Reopen the database and rebuild the graph on every call.
        with SqliteSaver.from_conn_string(db) as saver:
            graph = build_review_graph(saver)
            return graph.invoke(value, {"configurable": {"thread_id": cid}}, version="v2")

    def proposal(cid, plan):
        return {"proposal": {"claim_id": cid, "plan": plan,
                "passengers_compensated": 1 if plan["outcome"] == "PAY" else 0,
                "evidence": ["Synthetic cancellation fixture"]}}

    def passed(n, label):
        print(f"TEST {n} PASSED - {label}")

    plan = dict(outcome="PAY", reason="ELIGIBLE_CANCELLATION",
                compensation_eur="600.00", care_eur="0.00", total_payout_eur="600.00",
                approval_rules=["A1"], approval_status="PENDING", next_step="REVIEW_DECISION")
    cid = "DEMO-315"
    q = invoke(cid, {"question": "Can you confirm which arrival record is correct?"})
    assert q.interrupts[0].value["type"] == "question"
    answer = bot.review(cid, q.interrupts[0].value)
    result = invoke(cid, Command(resume=answer)).value
    assert result["answer"] == answer["answer"] and result["status"] == "REASSESS"
    assert result["decision"] is None
    passed(315, "Answer recorded without approval")

    cid = "DEMO-316"
    pending = invoke(cid, proposal(cid, plan))
    request = pending.interrupts[0].value
    assert request["action_requests"][0]["name"] == "submit_decision"
    assert not pending.value.get("decision")
    passed(316, "A1 pauses before submission")
    result = invoke(cid, Command(resume=bot.review(cid, request))).value
    assert result["decision"]["officer_action"] == "approve"
    assert result["decision"]["officer_reviewed"] and result["status"] == "READY"
    passed(317, "OfficerBot approval after database reopen")

    low = dict(plan, compensation_eur="250.00", care_eur="185.00", total_payout_eur="435.00",
               approval_rules=[], approval_status="NOT_REQUIRED", next_step="PREPARE_DECISION")
    cid = "DEMO-318"
    result = invoke(cid, proposal(cid, low))
    assert not result.interrupts and result.value["decision"]["officer_reviewed"] is False
    passed(318, "Ordinary EUR 435 proposal bypasses review")

    for n, rule in enumerate(["A2", "A3", "A4"], 319):
        cid = f"DEMO-{n}"
        denial = dict(plan, outcome="DENY", compensation_eur="0.00", total_payout_eur="0.00",
                      reason="EXTRAORDINARY_WEATHER" if rule == "A2" else "STAFF_TICKET",
                      approval_rules=[rule])
        assert invoke(cid, proposal(cid, denial)).interrupts
        passed(n, rule + " pauses a zero payout")

    def resume(cid, choice):
        return invoke(cid, Command(resume={"decisions": [choice]})).value

    result = resume("DEMO-319", {"type": "reject", "message": "Review evidence"})
    assert result["status"] == "REJECTED" and result["decision"] is None
    passed(322, "Reject blocks submission")

    cid = "DEMO-323"
    req = invoke(cid, proposal(cid, plan)).interrupts[0].value["action_requests"][0]
    args = dict(req["args"], compensation_eur=400, officer_reviewed=True)
    result = resume(cid, {"type": "edit", "edited_action": {"name": req["name"], "args": args}})
    assert result["status"] == "REVALIDATE" and result["decision"] is None
    assert result["candidate"]["compensation_eur"] == 400 and "officer_reviewed" not in result["candidate"]
    passed(323, "Edit cannot self-authorize")

    def blocked(n, call, message):
        try:
            call()
        except ValueError as err:
            assert message in str(err), err
            passed(n, message)
        else:
            raise AssertionError(f"TEST {n} unexpectedly allowed")

    blocked(324, lambda: invoke("DEMO-320", Command(resume=answer)), "Expected one sign-off")
    blocked(325, lambda: needs_officer(dict(low, total_payout_eur="600.00")), "Inconsistent total")
    blocked(326, lambda: invoke("DEMO-326", proposal("WRONG", plan)), "Wrong claim thread")
    assert len((Path(folder) / "officer_log.jsonl").read_text(encoding="utf-8").splitlines()) == 2
    passed(327, "One bot question and one bot approval logged")

    # Local integration with the student's gate.py, no payout credentials needed.
    from starter.gate import assess_proposal
    actual = assess_proposal({"outcome": "DENY", "reason": "STAFF_TICKET",
                              "next_step": "CHECK_APPROVAL"}, None,
                             intermediary=True, escalation=True, extraordinary_reduction=False)
    assert actual["approval_rules"] == ["A3", "A4"]
    assert invoke("DEMO-328", proposal("DEMO-328", actual)).interrupts
    passed(328, "Local gate.py early denial with A3 and A4")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        # OfficerBot imports run_dir directly. Keep practice logs out of scored runs.
        with patch("harness.officer_bot.run_dir", return_value=folder):
            run_tests(folder)
