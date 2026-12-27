"""Create one clean public DelayDesk simulation with investigation 1.3.1."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import uuid4
from unittest.mock import patch

import batch
import investigation as agent
from recover_batch import indexed, load, require, retry_model, write_rows

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "runs"
FINAL = RUNS / "final"


def preflight():
    require(agent.VERSION == "1.3.1", "Expected investigation.py 1.3.1")
    require(Path(batch.services.ROOT).resolve() == ROOT, "Simulator root differs from project root")
    require(not FINAL.exists() and not FINAL.is_symlink(), "runs/final exists. Preserving it. Inspect before proceeding.")
    for rel in ("submission/restart.md", "harness/score.py"):
        require((ROOT / rel).is_file(), "Missing " + rel)
    inbox = Path(batch.t.INBOX).resolve()
    require(inbox == (ROOT / "data/claims/inbox").resolve(), "Public run requires the default public inbox")
    ids = sorted(p.stem for p in inbox.glob("*.json"))
    require(len(ids)==60 and all(re.fullmatch(r"CLM-\d{2}-\d{5}", x) for x in ids),
            "Expected 60 public claim IDs")
    print("Public inbox verified. Model:",os.getenv("DELAYDESK_MODEL","openai:gpt-4.1-mini"))
    return ids


def verify(folder, ids):
    decisions = indexed(load(folder/"decisions.jsonl"))
    require(set(decisions)==set(ids), "Incomplete decision coverage")
    require(not load(folder/"review_queue.jsonl"), "Outstanding settlement review")
    sent = indexed(load(folder/"outbox.jsonl"))
    deferred = indexed(load(folder/"delivery_queue.jsonl"))
    require(not set(sent)&set(deferred) and set(sent)|set(deferred)==set(ids), "Delivery mismatch")
    for cid,d in decisions.items():
        require(load(folder/"decided"/(cid+".json"))==[d], "Decision mismatch "+cid)
    for name in ("ledger.jsonl","officer_log.jsonl"):
        rows = load(folder/name)
        require(rows and all(r["claim_id"] in decisions for r in rows), "Check "+name)
    print("Verified",len(decisions),"decisions,",len(sent),"sent,",len(deferred),"deferred")


def score(folder):
    subprocess.run([sys.executable, str(ROOT/"harness/score.py"), str(folder)],cwd=ROOT,check=True)
    data=json.loads((folder/"score_gold_public.json").read_text(encoding="utf-8"))
    require(data["decided"]==60 and data["level"]>=1 and data["duplicate_payments"]==0,
            "Public minimum not met. Inspect staging results.")
    return data


def run(ids,resume=None):
    if resume:
        require(re.fullmatch(r"practice18c_investigation_[a-f0-9]{12}",resume), "Use the printed staging name")
        folder=RUNS/resume
        require(folder.is_dir() and not folder.is_symlink(), "Invalid staging folder")
        require({p.name for p in folder.iterdir()}=={"investigations.jsonl","public_run.json"},
                "Resume is only allowed before settlement starts")
        require(json.loads((folder/"public_run.json").read_text())==ids, "Inbox changed")
        rows=indexed(load(folder/"investigations.jsonl"))
        require(set(rows)<=set(ids) and all(r.get("version")==agent.VERSION for r in rows.values()),"Unexpected investigations")
    else:
        folder=RUNS/("practice18c_investigation_"+uuid4().hex[:12])
        folder.mkdir(parents=True,exist_ok=False)
        (folder/"public_run.json").write_text(json.dumps(ids),encoding="utf-8")
        rows={}
        write_rows(folder/"investigations.jsonl",[])
    print("Staging directory:",folder,flush=True)
    label=folder.name.removeprefix("practice18c_")
    os.environ["DELAYDESK_RUN"]=folder.name
    require(Path(batch.services.run_dir()).resolve()==folder.resolve(),"Wrong simulation directory")
    model=None
    for i,cid in enumerate(ids,1):
        prev=rows.get(cid)
        if prev and prev["route"]=="POLICY":
            continue
        if prev and prev.get("reason") not in {"MODEL_UNAVAILABLE","INVALID_RESPONSE","A4_PROVIDER_ERROR","A4_INVALID_RESPONSE"}:
            continue
        if model is None:
            model=retry_model()
        row=agent.investigate(cid,model)
        require(row["claim_id"]==cid,"Claim mismatch")
        rows[cid]=row
        write_rows(folder/"investigations.jsonl",list(rows.values()))
        print(i,cid,row["route"],row.get("reason",row.get("issue")),flush=True)
        if row.get("reason") in {"MODEL_UNAVAILABLE","A4_PROVIDER_ERROR"}:
            break
    pending=[c for c in ids if rows.get(c,{}).get("route")!="POLICY"]
    if pending:
        print("No settlement started. Remaining:",len(pending))
        print("Only missing investigations and technical errors can be retried. Review all other holds.")
        print("python .\\run_final.py --resume",folder.name)
        raise SystemExit(2)
    print("All investigations ready. Starting settlement.",flush=True)
    with patch.object(batch,"write_rows",write_rows):
        batch.run(ids,label)
    verify(folder,ids)
    data=score(folder)
    require(not FINAL.exists() and not FINAL.is_symlink(),"Destination already exists")
    folder.rename(FINAL)
    print("Final public run:",FINAL,"score",data["score"],"level",data["level"])


if __name__=="__main__":
    p=argparse.ArgumentParser()
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument("--check",action="store_true",help="Verify inputs without calling the model")
    group.add_argument("--run",action="store_true",help="Start a new live public evaluation")
    group.add_argument("--resume",metavar="STAGING_NAME",help="Resume a pre-settlement investigation")
    args=p.parse_args()
    claims=preflight()
    if args.check:
        print("Preflight passed. No model calls or settlements.")
    else:
        run(claims,args.resume)
