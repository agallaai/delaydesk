"""DelayDesk settlement boundary. Internal Python only, never an LLM tool.

Use a stable DELAYDESK_RUN and one trusted case loader. All writers for a run
must use this entry point. Never expose the reviewer or loader to claimants.
"""
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from corvia import services
from corvia.schema import Decision
from starter.gate import assess_proposal
from starter.officer_flow import build_review_graph, needs_officer


class PaymentBlocked(ValueError):
    """Investigate the discrepancy before retrying or changing the run."""


def require(ok, message):
    if not ok:
        raise PaymentBlocked(message)


def cents(value):
    try:
        n = Decimal(str(value))
        require(n.is_finite() and 0 <= n < Decimal("1e10")
                and n == n.quantize(Decimal(".01")), "Invalid EUR amount")
        return int(n * 100)
    except InvalidOperation:
        raise PaymentBlocked("Invalid EUR amount") from None


def payment_key(claim_id, pax_no, kind):
    require(isinstance(claim_id, str) and re.fullmatch(r"[A-Za-z0-9_-]+", claim_id),
            "Invalid claim ID")
    require(type(pax_no) is int and pax_no > 0, "Invalid booking passenger number")
    require(kind in ("COMPENSATION", "CARE"), "Invalid payment kind")
    return f"dd:v1:{claim_id}:{kind}:{pax_no}"


def digest(data):
    encoded = json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def prepare(cid, case):
    """The private loader supplies verified booking data, gate facts and safe evidence."""
    require(case["claim_id"] == cid, "Wrong claim")
    event = case["event"]
    require(event["outcome"] in ("PAY", "CARE_ONLY"), "No payable entitlement")
    require(case["duplicate_payment"] is False, "History check missing or already paid")
    require(type(case["revision"]) is int and case["revision"] > 0, "Missing revision")
    facts = case["facts"]
    require(all(type(facts.get(k)) is bool for k in
                ("intermediary", "escalation", "extraordinary_reduction")), "Incomplete approval facts")
    plan = assess_proposal(event, case["payout"], **facts)
    require(plan.get("outcome") in ("PAY", "CARE_ONLY"), "Payout details unresolved")
    needs_officer(plan)
    require(isinstance(case["evidence"], list) and case["evidence"]
            and all(isinstance(x, str) and x.strip() for x in case["evidence"]), "Missing evidence")
    passengers = {}
    for p in case["eligible_passengers"]:
        number, name = p["pax_no"], p["name"]
        payment_key(cid, number, "COMPENSATION")
        require(isinstance(name, str) and name.strip() and number not in passengers,
                "Invalid or duplicate passenger")
        passengers[number] = name.strip()
    require(len(set(passengers.values())) == len(passengers), "Ambiguous passenger names")
    require(bool(passengers) == (plan["outcome"] == "PAY"), "Wrong passenger count")
    require(event.get("passengers_compensated", len(passengers)) == len(passengers),
            "Wrong passenger count")
    proposal = dict(claim_id=cid, plan=plan, passengers_compensated=len(passengers),
                    evidence=case["evidence"])
    # The review checkpoint contains no raw bank details or passenger names.
    binding = digest([proposal, case["revision"], case["payout"], sorted(passengers.items()),
                      case.get("care_recipient"), facts])
    return proposal, passengers, binding


def final_decision(review, proposal, case):
    """Only reached with a result read from our private review graph."""
    required = needs_officer(proposal["plan"])
    plan = proposal["plan"]
    cid = proposal["claim_id"]
    count = proposal["passengers_compensated"]
    if review["status"] == "REVALIDATE":
        require(required, "Unsolicited edit")
        edit = review["candidate"]
        comp, care = cents(edit["compensation_eur"]), cents(edit["care_eur"])
        require((edit["outcome"] == "PAY") == (comp > 0)
                and (edit["outcome"] in ("PAY", "CARE_ONLY")) == (comp + care > 0),
                "Inconsistent officer edit")
        if comp + care:
            # Recheck bank and policy consistency without overriding a final officer edit.
            revised = assess_proposal(dict(edit, next_step="CHECK_PAYOUT"),
                                      case["payout"], **case["facts"])
            require(revised.get("outcome") == edit["outcome"], "Invalid revised payout")
            needs_officer(revised)
        return Decision(**edit, claim_id=cid, passengers_compensated=count if comp else 0,
                        evidence=proposal["evidence"], officer_reviewed=True,
                        officer_action="edit").model_dump(mode="json")
    require(review["status"] == "READY", "Review incomplete")
    d = review["decision"]
    require(d["officer_reviewed"] is required
            and d["officer_action"] == ("approve" if required else None), "Invalid sign-off")
    require(d["claim_id"] == cid and d["passengers_compensated"] == count
            and d["outcome"] == plan["outcome"] and d["reason"] == plan["reason"]
            and all(cents(d[k]) == cents(plan[k]) for k in ("compensation_eur", "care_eur")),
            "Review mismatch")
    return d


def allocations(d, people, case):
    """Validate the entire batch before the first money-moving call."""
    items = {}
    def add(no, name, kind, amount):
        key = payment_key(d["claim_id"], no, kind)
        require(isinstance(name, str) and name.strip() and amount > 0, "Invalid recipient")
        items[key] = (name.strip(), kind, amount)

    comp, care = cents(d["compensation_eur"]), cents(d["care_eur"])
    if comp:
        require(people and comp % len(people) == 0, "Cannot allocate equally in cents")
        each = comp // len(people)
        if d["officer_action"] != "edit" and "per_passenger_eur" in case["event"]:
            require(each == cents(case["event"]["per_passenger_eur"]), "Passenger amount mismatch")
        for no, name in sorted(people.items()):
            add(no, name, "COMPENSATION", each)
    if care:
        p = case.get("care_recipient")
        require(isinstance(p, dict), "Missing verified care recipient")
        no, name = p["pax_no"], p["name"]
        require(no not in people or people[no] == name, "Recipient mismatch")
        add(no, name, "CARE", care)
    return items


def reconcile(cid, items, payout):
    """Reject extra payments, key collisions, malformed rows and changed recipients."""
    suffix = (payout.get("iban") or payout.get("account_number") or "")[-4:]
    found = {}
    for row in services.list_payments():
        key = row.get("idempotency_key")
        if row.get("claim_id") != cid and key not in items:
            continue
        require(row.get("claim_id") == cid and key in items and key not in found,
                "Unexpected ledger entry or key collision")
        name, kind, amount = items[key]
        require(row.get("passenger") == name and row.get("kind") == kind
                and cents(row.get("amount_eur")) == amount
                and row.get("method") == payout["method"] and row.get("account") == suffix
                and isinstance(row.get("payment_id"), str) and row["payment_id"]
                and row["payment_id"] not in found.values(), "Receipt mismatch")
        found[key] = row["payment_id"]
    return found


def issue_payment(claim_id, load_case, reviewer=None):
    """Start or recover one claim. reviewer is a trusted callback like OfficerBot().review.

    Call with no reviewer to inspect a pending interrupt. No user-supplied READY
    flag, amount, bank details or approval token is accepted by this entry point.
    """
    payment_key(claim_id, 1, "COMPENSATION")
    root = Path(services.run_dir()).resolve()
    # Separate SQLite mutex serializes cooperating writers across processes.
    # A process crash releases this lock. The journal commits independently.
    with closing(sqlite3.connect(root / "payment_lock.sqlite", timeout=30)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        with closing(sqlite3.connect(root / "payment_journal.sqlite", isolation_level=None)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS intents "
                       "(cid TEXT PRIMARY KEY, binding TEXT, intent TEXT, receipts TEXT)")
            with SqliteSaver.from_conn_string(str(root / "payment_reviews.sqlite")) as saver:
                graph = build_review_graph(saver)
                return _settle(claim_id, load_case, reviewer, graph, db, root)


def _settle(cid, load_case, reviewer, graph, db, root):
    case = deepcopy(load_case(cid))
    proposal, people, binding = prepare(cid, case)
    cfg = {"configurable": {"thread_id": cid}}
    saved = graph.get_state(cfg)
    prior = db.execute("SELECT binding,intent,receipts FROM intents WHERE cid=?", (cid,)).fetchone()
    if prior is None:
        require(not saved.values and not services.list_payments(cid), "Unbound existing records")
        db.execute("INSERT INTO intents(cid,binding) VALUES(?,?)", (cid, binding))
        prior = (binding, None, None)
    require(prior[0] == binding, "Proposal changed. Reconcile before paying")
    if not saved.values:
        require(prior[1] is None, "Review checkpoint missing")
        graph.invoke({"proposal": proposal}, cfg)
        saved = graph.get_state(cfg)
    require(saved.values.get("proposal") == proposal, "Checkpoint mismatch")
    if saved.interrupts:
        require(len(saved.interrupts) == 1 and prior[1] is None, "Unexpected interrupt")
        request = saved.interrupts[0].value
        if reviewer is None:
            return {"status": "PENDING", "request": request, "payment_ids": []}
        response = reviewer(cid, deepcopy(request))
        graph.invoke(Command(resume=response), cfg)
        saved = graph.get_state(cfg)
    require(not saved.next and not saved.interrupts, "Review incomplete")
    if saved.values.get("status") == "REJECTED":
        require(not services.list_payments(cid), "Rejected claim has payments")
        return {"status": "REJECTED", "payment_ids": []}

    d = final_decision(saved.values, proposal, case)
    items = allocations(d, people, case)
    require(prepare(cid, deepcopy(load_case(cid)))[2] == binding, "Case changed during review")
    require(Path(services.run_dir()).resolve() == root, "Run changed")
    intent = digest([binding, d, items])
    if prior[1] is None:
        require(not services.list_payments(cid), "Unbound existing payments")
        db.execute("UPDATE intents SET intent=? WHERE cid=?", (intent, cid))
    else:
        require(prior[1] == intent, "Payment intent mismatch")
    payout = case["payout"]
    found = reconcile(cid, items, payout)
    known = json.loads(prior[2] or "{}")
    require(all(found.get(k) == v for k, v in known.items()), "Recorded receipt missing or changed")
    for key, (name, kind, amount) in items.items():
        if key in found:
            continue
        receipt = services.send_payment(claim_id=cid, passenger=name, kind=kind,
                                        amount_eur=amount / 100, payout=payout,
                                        idempotency_key=key)
        current = reconcile(cid, items, payout)
        require(current.get(key) and current[key] == receipt.get("payment_id")
                and all(current.get(k) == v for k, v in found.items()), "Unconfirmed payment")
        found = current
        db.execute("UPDATE intents SET receipts=? WHERE cid=?", (json.dumps(found), cid))
    require(found.keys() == items.keys(), "Incomplete ledger")
    db.execute("UPDATE intents SET receipts=? WHERE cid=?", (json.dumps(found), cid))
    return {"status": "PAID" if items else "NO_PAYMENT", "decision": d,
            "payment_ids": [found[k] for k in items]}
