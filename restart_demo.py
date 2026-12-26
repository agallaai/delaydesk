"""Lesson 19. Reproducible process-kill test for the Corvia simulator.
Run from the project root with python restart_demo.py --report
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
FILES = ["officer_log.jsonl", "ledger.jsonl", "outbox.jsonl", "decisions.jsonl"]


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def emit(line):
    print(line, flush=True)


def worker(phase, run, cid):
    os.environ["DELAYDESK_RUN"] = run
    from corvia import services
    from harness.officer_bot import OfficerBot
    from langgraph.checkpoint.sqlite import SqliteSaver
    from starter.officer_flow import build_review_graph
    from starter.payment import issue_payment, cents
    from starter.letters import deliver_letter
    if (ROOT / "batch.py").is_file():
        from batch import load_case, read_rows, write_rows
    else:
        from lesson18c_batch import load_case, read_rows, write_rows

    directory = Path(services.run_dir())
    db = directory / "payment_reviews.sqlite"
    cfg = {"configurable": {"thread_id": cid}}

    def pending():
        require(db.is_file(), "Missing review database")
        with SqliteSaver.from_conn_string(str(db)) as saver:
            graph = build_review_graph(saver)
            threads = sorted({cp.config["configurable"]["thread_id"] for cp in saver.list(None)})
            waiting = [tid for tid in threads if graph.get_state(
                {"configurable": {"thread_id": tid}}).interrupts]
            require(waiting == [cid], "Expected exactly one pending claim")
            state = graph.get_state(cfg)
            require(state.next == ("submit_decision",) and len(state.interrupts) == 1,
                    "Unexpected checkpoint position")
            plan = state.values["proposal"]["plan"]
            request = state.interrupts[0].value["action_requests"]
            require(len(request)==1 and request[0]["name"]=="submit_decision"
                    and request[0]["args"]["claim_id"] == cid
                    and plan["approval_status"]=="PENDING" and "A1" in plan["approval_rules"],
                    "Expected a payable A1 review")
            require(not any(read_rows(directory / name) for name in FILES),
                    "Found a side effect before approval")
            return dict(cid=cid, checkpoint=state.config["configurable"]["checkpoint_id"],
                        interrupt=state.interrupts[0].id, total=plan["total_payout_eur"],
                        rules=plan["approval_rules"], pid=os.getpid())

    if phase == "pause":
        def wait_for_officer(claim, request):
            # Called only after the actual graph has persisted its interrupt.
            snap = pending()
            require(claim == cid, "Unexpected claim")
            tmp = directory / "paused.tmp"
            tmp.write_text(json.dumps(snap),encoding="utf-8")
            tmp.replace(directory / "paused.json")
            # The Windows venv launcher can have a different PID from Python.
            # Only the paused interpreter receives the private pipe command.
            expected = f"STOP {run} {os.getpid()}".encode("ascii")
            if sys.stdin.buffer.readline().strip() != expected:
                os._exit(87)
            os._exit(86)  # abrupt exit without cleanup or finally blocks
        issue_payment(cid,load_case,wait_for_officer)
        raise RuntimeError("The selected claim did not pause")

    prior = json.loads((directory / "paused.json").read_text(encoding="utf-8"))
    if phase == "resume":
        current = pending()
        require(all(current[k] == prior[k] for k in prior if k != "pid"),
                "Pending identity changed")
        emit(f"PID {os.getpid()} lists pending claims: [{cid}]")
        emit(f"Recovered checkpoint {current['checkpoint']} and interrupt {current['interrupt']}")
        emit("TEST 427 PASSED - same pending review, zero prior side effects")
        reviewer = OfficerBot().review
    else:
        def reviewer(*args):
            raise RuntimeError("Replay attempted to ask the officer again")
        before = {f:(directory / f).read_bytes() for f in FILES}

    result = issue_payment(cid,load_case,reviewer)
    require(result["status"]=="PAID" and result["decision"]["officer_action"]=="approve",
            "Officer authorization missing")
    sent = deliver_letter(cid, load_case, settlement=result, reviewer=reviewer)
    require(sent["status"]=="SENT","No letter receipt")
    decision = sent["decision"]
    if phase=="resume":
        (directory/"decided").mkdir(exist_ok=True)
        write_rows(directory/"decided"/(cid+".json"),[decision])
        write_rows(directory/"decisions.jsonl",[decision])
    with SqliteSaver.from_conn_string(str(db)) as saver:
        state = build_review_graph(saver).get_state(cfg)
        require(not state.interrupts and not state.next and state.values["status"]=="READY",
                "Review did not finish")
    log,ledger,outbox,decisions = [read_rows(directory/name) for name in FILES]
    require(all(row["claim_id"]==cid for row in log+ledger+outbox+decisions), "Wrong claim")
    require(len(log)==1 and log[0]["action"]=="approve" and len(outbox)==1
            and decisions==[decision] and outbox[0]["letter_id"]==sent["letter_id"],"Audit mismatch")
    require(ledger and len({x["idempotency_key"] for x in ledger})==len(ledger)
            and [x["payment_id"] for x in ledger]==result["payment_ids"]
            and sum(cents(x["amount_eur"]) for x in ledger)==cents(prior["total"]),"Ledger mismatch")
    if phase=="resume":
        emit("TEST 428 PASSED - OfficerBot approved the recovered request, no pending nodes")
        emit(f"TEST 429 PASSED - {len(ledger)} payment(s), EUR {prior['total']}, 1 approval, 1 letter, 1 decision")
        emit("Receipt IDs: "+", ".join(result["payment_ids"]+[sent["letter_id"]]))
    else:
        require(all((directory/f).read_bytes()==before[f] for f in FILES),"Replay changed an artifact")
        emit(f"TEST 430 PASSED - PID {os.getpid()} replayed the claim, all four artifacts unchanged")


def demo(cid,report):
    run = "restart_demo_"+uuid4().hex[:12]
    folder = ROOT/"runs"/run
    folder.mkdir(parents=True,exist_ok=False)
    lines=[]
    def log(line):
        lines.append(line)
        emit(line)
    def command(phase):
        return [sys.executable,str(Path(__file__).resolve()),cid,"--worker",phase,"--run",run]

    log(f"Run {run} | claim {cid} | Corvia simulation")
    proc = subprocess.Popen(command("pause"),cwd=ROOT,stdin=subprocess.PIPE)
    try:
        end=time.monotonic()+120
        while not (folder/"paused.json").exists():
            require(proc.poll() is None,"Worker ended before a pending review was observed")
            require(time.monotonic()<end,"Timed out waiting for the officer interrupt")
            time.sleep(0.1)
        snapshot=json.loads((folder/"paused.json").read_text(encoding="utf-8"))
        pid = snapshot["pid"]
        require(snapshot["cid"] == cid and type(pid) is int and pid > 0,
                "Invalid worker marker")
        require(proc.poll() is None, f"Worker exited early with code {proc.returncode}")
        log(f"TEST 425 PASSED - PID {pid} paused in submit_decision, rules {snapshot['rules']}, EUR {snapshot['total']}")
        log(f"Checkpoint {snapshot['checkpoint']} and interrupt {snapshot['interrupt']}")
        log("Before termination: 0 approvals, 0 payments, 0 letters, 0 decisions")
        proc.communicate(input=f"STOP {run} {pid}\n".encode("ascii"),timeout=20)
        require(proc.returncode == 86, f"Unexpected worker exit {proc.returncode}, expected 86")
        log(f"TEST 426 PASSED - paused PID {pid} terminated abruptly, exit code 86")
    finally:
        if proc.poll() is None:
            try:
                proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    for phase in ("resume","replay"):
        result=subprocess.run(command(phase),cwd=ROOT,check=True,stdout=subprocess.PIPE,
                              text=True,timeout=180)
        for line in result.stdout.splitlines():
            log(line)
    trace="\n".join(lines)+"\n"
    (folder/"restart_trace.txt").write_text(trace,encoding="utf-8")
    if report:
        dest=ROOT/"submission"/"restart.md"
        dest.parent.mkdir(exist_ok=True)
        text=f"""# DelayDesk restart proof

I ran the following command from the project root with the DelayDesk environment active.

```powershell
python .\\restart_demo.py {cid} --report
```

The first worker reached the real payment review interrupt. It waited for a response with
the review checkpoint already committed to SQLite. The parent sent the run ID and worker PID
through a private pipe. The paused interpreter called os._exit(86) without cleanup.
The parent verified exit code 86 before starting recovery.

A new interpreter enumerated threads in the same payment_reviews.sqlite file and verified
the original checkpoint and interrupt IDs before resuming. The project OfficerBot supplied
the approval. A third interpreter retried the completed claim and compared the officer log,
ledger, outbox and decisions file byte for byte. All payments and letters used Corvia's
local simulator in a dedicated run directory.

## Captured terminal output

```text
{trace}```

The review checkpoint lives in `runs/{run}/payment_reviews.sqlite`.
The claim ID is the thread ID. The payment journal and ledger protect against duplicate
financial effects. This demonstration covers a process failure while approval is pending.
It does not simulate losing the database itself.
"""
        # Preserve a report the user may already have edited.
        if dest.exists():
            dest=dest.with_name("restart_"+run+".md")
        with dest.open("x",encoding="utf-8") as f:
            f.write(text)
        emit("Saved "+str(dest))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("claim",nargs="?",default="CLM-26-10472")
    parser.add_argument("--report",action="store_true")
    parser.add_argument("--worker",choices=["pause","resume","replay"],help=argparse.SUPPRESS)
    parser.add_argument("--run",help=argparse.SUPPRESS)
    args=parser.parse_args()
    require(re.fullmatch(r"CLM-\d{2}-\d{5}",args.claim),"Invalid claim ID")
    if args.worker:
        require(re.fullmatch(r"restart_demo_[a-f0-9]{12}",args.run or ""),"Invalid demo directory")
        worker(args.worker,args.run,args.claim)
    else:
        demo(args.claim,args.report)
