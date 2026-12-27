"""Tests 338 onward. Run python test_payment.py from the DelayDesk root."""
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from corvia import services
from harness.officer_bot import OfficerBot
from starter.payment import issue_payment, payment_key


def fixture(cid, comp=600, care=0, n=1):
    """Synthetic trusted loader. Never substitute model-generated input here."""
    return {
        "claim_id": cid, "revision": 1, "duplicate_payment": False,
        "event": {"next_step": "CHECK_PAYOUT", "outcome": "PAY" if comp else "CARE_ONLY",
                  "reason": "ELIGIBLE_DELAY" if comp else "DELAY_UNDER_3H",
                  "compensation_eur": comp, "care_eur": care, "total_payout_eur": comp+care},
        "facts": {"intermediary": False, "escalation": False, "extraordinary_reduction": False},
        "eligible_passengers": [{"pax_no": i, "name": f"Demo {i}"} for i in range(1, n+1)] if comp else [],
        "care_recipient": {"pax_no": 1, "name": "Demo 1"},
        "payout": {"method": "SEPA", "iban": "AT611904300234573201"},
        "evidence": ["Synthetic flight record"],
    }


def settle(case, reviewer=None):
    return issue_payment(case["claim_id"], lambda cid: case, reviewer)


def check(n, ok, label):
    if not ok:
        raise AssertionError(f"TEST {n} failed: {label}")
    print(f"TEST {n} PASSED - {label}", flush=True)


def blocked(n, case, label, reviewer=None):
    before = services.list_payments()
    try:
        settle(case, reviewer)
    except ValueError:
        check(n, services.list_payments() == before, label)
    else:
        raise AssertionError(f"TEST {n}: expected a block")


def edit(amount):
    def respond(cid, request):
        args = dict(request["action_requests"][0]["args"], compensation_eur=amount)
        return {"decisions": [{"type": "edit", "edited_action": {"name": "submit_decision", "args": args}}]}
    return respond


def worker(mode):
    if mode == "crash":
        original = services.send_payment
        def crash(**kwargs):
            original(**kwargs)
            os._exit(73)  # Only the worker exits. Ledger append already completed.
        with patch.object(services, "send_payment", side_effect=crash):
            settle(fixture("CRASH", 1200, 25, 2), OfficerBot().review)
    elif mode == "race":
        settle(fixture("RACE", 250))
    else:
        raise ValueError("Unexpected worker")


def tests(folder):
    bot = OfficerBot()
    rows = services.list_payments
    case = fixture("LOW", 250, 185)
    r = settle(case)
    check(338, r["status"] == "PAID" and len(r["payment_ids"]) == 2
          and sum(x["amount_eur"] for x in rows("LOW")) == 435, "Compensation plus care")
    check(339, settle(case) == r and len(rows("LOW")) == 2, "Retry returns original receipts")
    case = fixture("HIGH")
    check(340, settle(case)["status"] == "PENDING" and not rows("HIGH"), "A1 blocks before approval")
    r = settle(case, bot.review)
    check(341, r["decision"]["officer_action"] == "approve" and len(rows("HIGH")) == 1, "Bot approval")
    check(342, settle(case, lambda *_: 1/0) == r, "Completed claim skips second review")
    case = fixture("REJECT")
    r = settle(case, lambda *_: {"decisions": [{"type": "reject"}]})
    check(343, r["status"] == "REJECTED" and not rows("REJECT"), "Rejection blocks payment")
    r = settle(fixture("EDIT"), edit(400))
    check(344, r["decision"]["officer_action"] == "edit" and rows("EDIT")[0]["amount_eur"] == 400,
          "Final officer amount replaces proposal")
    r = settle(fixture("GROUP", 1200, 25, 2), bot.review)
    check(345, [x["amount_eur"] for x in rows("GROUP")] == [600, 600, 25]
          and len(set(r["payment_ids"])) == 3, "Two passengers plus one care payment")
    case = fixture("WEATHER", 0, 25)
    case["event"]["reason"] = "EXTRAORDINARY_WEATHER"
    check(346, settle(case)["status"] == "PENDING" and not rows("WEATHER"), "A2 on care-only")
    settle(case, bot.review)
    check(347, [x["kind"] for x in rows("WEATHER")] == ["CARE"], "Care only after approval")
    case = fixture("AGENCY", 250)
    case["facts"].update(intermediary=True, poa_valid=True, client_account=True)
    check(348, settle(case)["status"] == "PENDING" and not rows("AGENCY"), "A3")
    case = fixture("MEDIA", 250)
    case["facts"]["escalation"] = True
    check(349, settle(case)["status"] == "PENDING" and not rows("MEDIA"), "A4")
    blocked(350, fixture("ANSWER"), "Question response cannot approve", lambda *_: {"type":"answer","approved":True})
    case = fixture("BADBANK", 250)
    case["payout"]["iban"] = "AT611904300234573202"
    blocked(351, case, "Invalid IBAN")
    blocked(352, dict(fixture("HISTORY", 250), duplicate_payment=True), "Historical duplicate")
    blocked(353, dict(fixture("UNKNOWN", 250), duplicate_payment=None), "Incomplete history check")
    blocked(354, fixture("SPLIT", 250.01, 0, 2), "No fractional-cent allocation")
    blocked(355, dict(fixture("MISSING", 250, 10), care_recipient=None), "No partial payment on bad care recipient")
    blocked(356, fixture("HIGH", 400), "Changed amount after settlement")
    blocked(357, dict(fixture("HIGH"), revision=2), "Stale review revision")
    case = fixture("ACCOUNT", 250)
    case["payout"] = dict(method="SWIFT", bic="ABCDUS33", account_number="12345678")
    settle(case)
    case["payout"]["account_number"] = "99995678"
    blocked(358, case, "Bank change even with identical last four digits")
    services.send_payment("OTHER","Demo 1","COMPENSATION",250,case["payout"],payment_key("COLLIDE",1,"COMPENSATION"))
    blocked(359, fixture("COLLIDE", 250), "Cross-claim key collision")
    case = fixture("DUP", 500, 0, 2)
    case["eligible_passengers"][1]["pax_no"] = 1
    blocked(360, case, "Repeated passenger number")
    case = fixture("DENIED", 250)
    case["event"]["outcome"] = "DENY"
    blocked(361, case, "Nonpayable outcome")
    args = [sys.executable, str(Path(__file__).resolve()), "--worker"]
    env = dict(os.environ, DD_PAYMENT_TEST_DIR=folder)
    child = subprocess.run(args+["crash"], env=env, timeout=60)
    check(362, child.returncode == 73 and len(rows("CRASH")) == 1, "Termination after first ledger write")
    original_id = rows("CRASH")[0]["payment_id"]
    result = settle(fixture("CRASH", 1200, 25, 2))
    check(363, result["payment_ids"][0] == original_id and len(rows("CRASH")) == 3
          and sum(x["amount_eur"] for x in rows("CRASH")) == 1225, "Recover first receipt, finish remainder")
    procs = [subprocess.Popen(args+["race"], env=env) for _ in range(2)]
    codes = [p.wait(timeout=60) for p in procs]
    check(364, codes == [0,0] and len(rows("RACE")) == 1, "Two engine workers, one payment")
    ledger = Path(folder) / "ledger.jsonl"
    records = rows()
    def rewrite(data):
        ledger.write_text("".join(json.dumps(row)+"\n" for row in data), encoding="utf-8")
    rewrite([row for row in records if row["claim_id"] != "HIGH"])
    blocked(365, fixture("HIGH"), "Missing recorded receipt cannot trigger repayment")
    rewrite([dict(row, amount_eur=999) if row["claim_id"]=="HIGH" else row for row in records])
    blocked(366, fixture("HIGH"), "Tampered ledger amount")
    print("PAYMENT TESTS FINISHED")


def isolated(folder, fn):
    with patch.object(services, "run_dir", return_value=folder), patch("harness.officer_bot.run_dir", return_value=folder):
        fn()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        isolated(os.environ["DD_PAYMENT_TEST_DIR"], lambda: worker(sys.argv[2]))
    else:
        with TemporaryDirectory(prefix="delaydesk-payments-") as tmp:
            isolated(tmp, lambda: tests(tmp))
