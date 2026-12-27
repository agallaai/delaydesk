"""Run python test_letters.py from the project root. All addresses and claims are synthetic."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from typing import get_args

from corvia import services
from corvia.schema import Reason
from harness.officer_bot import OfficerBot
from starter.payment import issue_payment
from starter.letters import deliver_letter, render_letter, PAY, INFO, EXTRA, REFUSAL


def fixture(cid, reason="ELIGIBLE_DELAY", comp=250, care=0, lang="en", passengers=1):
    outcome = "PAY" if comp else "CARE_ONLY" if care else "NEED_INFO" if reason in INFO else "DENY"
    return {
        "claim_id": cid, "revision": 1, "duplicate_payment": False,
        "event": {"next_step": "CHECK_PAYOUT" if comp+care else "CHECK_APPROVAL",
                  "outcome": outcome, "reason": reason,
                  "compensation_eur": comp, "care_eur": care, "total_payout_eur": comp+care},
        "facts": {"intermediary": False, "escalation": False, "extraordinary_reduction": False},
        "eligible_passengers": [{"pax_no": i, "name": f"Demo {i}"} for i in range(1, passengers+1)] if comp else [],
        "care_recipient": {"pax_no": 1, "name": "Demo 1"},
        "payout": {"method": "SEPA", "iban": "AT611904300234573201"},
        "evidence": ["Synthetic evidence NEVER_PRINT_THIS"],
        "contact": {"verified": True, "to": "demo@example.org", "name": "Jane Doe",
                    "flight_no": "CVR 342", "flight_date": "2026-11-16", "origin": "LHR",
                    "destination": "VIE", "language": lang},
    }


def send(case, result=None, reviewer=None):
    return deliver_letter(case["claim_id"], lambda _: case, settlement=result, reviewer=reviewer)


def pay(case):
    return issue_payment(case["claim_id"], lambda _: case, OfficerBot().review)


def check(n, ok, text):
    if not ok:
        raise AssertionError(f"TEST {n} FAILED - {text}")
    print(f"TEST {n} PASSED - {text}")


def outbox():
    path = Path(services.run_dir()) / "outbox.jsonl"
    return [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def blocked(n, fn, label):
    before = outbox()
    try:
        fn()
    except ValueError:
        check(n, before == outbox(), label)
    else:
        raise AssertionError(f"TEST {n} unexpectedly allowed")


def body(r):
    return r["decision"]["letter"]


def run():
    bot = OfficerBot().review
    c = fixture("T367", care=185)
    p = pay(c)
    r = send(c, p)
    check(367, r["template"] == "T1" and all(s in body(r) for s in
          ("EUR 250.00", "EUR 185.00", "EUR 435.00", "3201", "Article 7")), "Compensation and care")
    check(368, c["payout"]["iban"] not in body(r) and "NEVER_PRINT_THIS" not in body(r)
          and "ELIGIBLE_DELAY" not in body(r), "Bank and evidence privacy")
    check(369, send(c, p) == r and len(outbox()) == 1, "Retry returns original letter")
    c["contact"]["to"] = "another@example.org"
    blocked(370, lambda: send(c, p), "Changed address blocked")
    c = fixture("T371", comp=1200, passengers=2, lang="de-AT")
    r = send(c, pay(c))
    check(371, "EUR 600,00" in body(r) and "EUR 1200,00" in body(r) and "Guten Tag" in body(r), "German, two passengers")
    c = fixture("T372", "STAFF_TICKET", 0, lang="fr")
    r = send(c)
    check(372, r["template"] == "T2" and "replying in English" in body(r)
          and "Article 3(3)" in body(r) and "www.apf.gv.at" in body(r), "English fallback and appeal")
    c = fixture("T373", "EXTRAORDINARY_WEATHER", 0)
    count = len(outbox())
    check(373, send(c)["status"] == "PENDING" and len(outbox()) == count, "No A2 refusal before review")
    r = send(c, reviewer=bot)
    check(374, r["template"] == "T3" and "Article 5(3)" in body(r) and "receipts" in body(r)
          and r["decision"]["officer_reviewed"], "Approved extraordinary refusal")
    c = fixture("T375", "EXTRAORDINARY_ATC", 0, 25)
    r = send(c, pay(c))
    check(375, "EUR 25.00" in body(r) and "apf" in body(r) and "send receipts" not in body(r), "Care-only settlement")
    c = fixture("T376", "MISSING_POA", 0)
    c["facts"]["intermediary"] = True
    check(376, send(c)["status"] == "PENDING", "A3 review before POA request")
    r = send(c, reviewer=bot)
    check(377, r["template"] == "T4" and "power of attorney" in body(r) and "14 days" in body(r), "Specific POA request")
    c = fixture("T378", "BOOKING_NOT_FOUND", 0)
    del c["contact"]["flight_no"]
    check(378, "six-character" in body(send(c)), "Missing booking without guessing flight")
    c = fixture("T379")
    c["payout"]["iban"] = "AT611904300234573202"
    check(379, "valid IBAN" in body(send(c)) and not services.list_payments("T379"), "Invalid bank details")
    c = fixture("T380", "OPERATED_BY_PARTNER", 0)
    c["contact"].update(flight_no="CVR 7402", origin="VIE", destination="DEL")
    r = send(c)
    check(380, r["template"] == "T5" and "customer.relations@tejaswi-air.example" in body(r)
          and "www.apf.gv.at" in body(r), "Partner referral")
    c = fixture("T381", "DELAY_UNDER_3H", 0)
    c["facts"]["escalation"] = True
    count = len(outbox())
    check(381, send(c)["status"] == "PENDING", "A4 pauses")
    reject = lambda *_: {"decisions": [{"type": "reject"}]}
    check(382, send(c, reviewer=reject)["status"] == "REJECTED" and len(outbox()) == count, "Rejection sends nothing")
    c = fixture("T383")
    blocked(383, lambda: send(c), "No payment receipt")
    p = pay(c)
    forged = dict(p, decision=dict(p["decision"], compensation_eur=900))
    blocked(384, lambda: send(c, forged), "Forged amount")
    blocked(385, lambda: send(c, dict(p, payment_ids=["wrong"])), "Wrong payment ID")
    c["contact"]["verified"] = False
    blocked(386, lambda: send(c, p), "Unverified recipient")
    c["contact"].update(verified=True, to="demo@example.org\nBcc: x@example.org")
    blocked(387, lambda: send(c, p), "Header injection")
    c = fixture("T388", "DELAY_UNDER_3H", 0)
    count = len(outbox())
    original = services.send_letter
    def crash(**kw):
        original(**kw)
        raise RuntimeError("Simulated crash after outbox append")
    with patch.object(services, "send_letter", side_effect=crash):
        try:
            send(c)
        except RuntimeError:
            pass
        else:
            raise AssertionError("Expected simulated crash")
    r = send(c)
    check(388, len(outbox()) == count+1 and r["letter_id"] == outbox()[-1]["letter_id"], "Recover outbox receipt")
    c = fixture("T389", "DELAY_UNDER_3H", 0)
    with patch.object(services, "send_letter", side_effect=TimeoutError):
        try:
            send(c)
        except TimeoutError:
            pass
    blocked(389, lambda: send(c), "Uncertain send blocks blind retry")
    check(390, set(get_args(Reason)) == set(PAY) | set(REFUSAL) | set(INFO) | set(EXTRA), "Every schema reason mapped")
    for lang in ("de", "en"):
        for reason in get_args(Reason):
            c = fixture("T391", reason, 250 if reason in PAY else 0, lang=lang)
            event = c["event"]
            letter = render_letter(dict(claim_id="T391", passengers_compensated=int(reason in PAY), **event), c["contact"], "3201")
            assert reason not in letter["body"]
            if event["outcome"] == "DENY":
                assert "www.apf.gv.at" in letter["body"] and ("Artikel" if lang=="de" else "Article") in letter["body"]
    check(391, True, "English and German rendering across all schema reasons")
    print("LETTER TESTS FINISHED")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="delaydesk-letters-") as folder:
        with patch.object(services, "run_dir", return_value=folder), patch("harness.officer_bot.run_dir", return_value=folder):
            run()
