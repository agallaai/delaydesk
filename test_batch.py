"""Lesson 18C regression tests for the public inbox. Use python test_batch18c.py."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from batch import read_rows, t, agency_evidence, Review, reverse_record


def check(n, condition, label):
    if not condition:
        raise AssertionError(f"TEST {n} FAILED - {label}")
    print(f"TEST {n} PASSED - {label}", flush=True)


def execute(root):
    # Run a fresh process every time, using a temporary simulated run directory.
    cmd = """import os
from corvia import services
services.ROOT = os.environ['DD_TEST_ROOT']
from batch import run
run([], 'regression')
"""
    subprocess.run([sys.executable, "-c", cmd], cwd=Path(__file__).resolve().parent,
                   env=dict(os.environ, DD_TEST_ROOT=str(root)),
                   check=True, timeout=600, stdout=subprocess.DEVNULL)


def verify(root):
    run = root / "runs" / "practice18c_regression"
    execute(root)
    files = ["decisions.jsonl","outbox.jsonl","ledger.jsonl","officer_log.jsonl",
             "review_queue.jsonl","delivery_queue.jsonl"]
    before = {f:(run/f).read_bytes() for f in files}
    decisions,letters,ledger,log,queue,deferred = [read_rows(run/f) for f in files]
    ids = {d["claim_id"] for d in decisions}
    sent = {x["claim_id"] for x in letters}
    held = {x["claim_id"] for x in deferred}
    officers = {x["claim_id"] for x in log if x["action"]=="approve"}
    check(407, ids and len(ids)==len(decisions) and not queue
          and ids=={p.stem for p in Path(t.INBOX).glob("*.json")}, "One decision per claim")
    check(408, not sent & held and sent|held==ids and len(sent)==len(letters)
          and len(held)==len(deferred), "Sent and deferred are disjoint")
    check(409, held and all(r["status"]=="NOT_SENT" for r in deferred)
          and all(bool(d["letter"])==(d["claim_id"] in sent) for d in decisions),
          "Held letters never marked sent")
    check(410, len({r["idempotency_key"] for r in ledger})==len(ledger), "Unique payment keys")
    check(411, {r["claim_id"] for r in ledger}==
          {d["claim_id"] for d in decisions if d["outcome"] in ("PAY","CARE_ONLY")},
          "Payments only for payable decisions")
    check(412, all(not d["officer_reviewed"] or d["claim_id"] in officers for d in decisions),
          "Officer approvals logged")
    agency = {r["claim_id"] for r in deferred if r["reason"]=="AGENCY_ADDRESS_REQUIRED"}
    check(413, agency and agency <= officers, "Intermediary decisions have sign-off")
    knock = [d for d in decisions if d['reason']=="EXTRAORDINARY_KNOCK_ON"]
    check(414, knock and all(d['claim_id'] in officers and any('inspection' in ref for ref in d['evidence'])
                             for d in knock), "Aircraft rotation has evidence and sign-off")
    check(415, all(read_rows(run/"decided"/(d["claim_id"]+".json"))==[d] for d in decisions),
          "Per-claim files match decisions")
    print("Replaying in a new process...",flush=True)
    execute(root)
    for i,f in enumerate(files,416):
        check(i,(run/f).read_bytes()==before[f], "Replay unchanged "+f)


def negative_cases():
    raw = dict(claim_id="DEMO", agency=dict(name="Example Agency", agency_case_ref="EX-123",poa_attached=True),
               attachments=["DEMO_power_of_attorney.txt"],message="Payment to our client account given in the form.")
    doc = """1. Alex Example
Authorise Example Agency to receive payment
EX-123 ABCDEF CVR 777 2026-12-01
Signed electronically
Signature verification: example"""
    def validate(person, holder):
        return agency_evidence(raw, {"pnr":"ABCDEF"},[dict(first_name=person,last_name="Example")],
                               dict(flight_no="CVR 777",dep_date="2026-12-01"),{"account_holder":holder})
    with patch.object(t,"read_attachment") as reader:
        reader.invoke.return_value = {"found":True,"text":doc}
        for n,person,holder,expected in [(422,"Morgan","Example Agency","VERIFY_POA_PASSENGER"),
                                         (423,"Alex","Other Company","VERIFY_AGENCY_ACCOUNT")]:
            try:
                validate(person,holder)
            except Review as exc:
                check(n,str(exc)==expected,expected)
            else:
                raise AssertionError("Unsafe agency data accepted")
    check(424, not reverse_record({},[{"reaccommodation":[]}],[]),"Missing record is not evidence of a reverse flight")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="dd-18c-") as tmp:
        verify(Path(tmp))
    negative_cases()
