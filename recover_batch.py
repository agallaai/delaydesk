"""Recover a stopped DelayDesk 1.3.1 simulation in a fresh practice directory."""
import argparse
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from uuid import uuid4


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def load(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def indexed(rows):
    by_id = {r["claim_id"]: r for r in rows}
    require(len(rows) == len(by_id) and all(re.fullmatch(r"CLM-\d{2}-\d{5}", c) for c in by_id),
            "Duplicate or invalid claim IDs")
    return by_id


def write_rows(path, rows):
    """Use a unique temporary file and retry only local file I/O, never service calls."""
    payload = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    for attempt in range(7):
        tmp = path.with_name("." + path.name + "." + uuid4().hex + ".tmp")
        try:
            with tmp.open("x", encoding="utf-8", newline="\n") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            return
        except PermissionError as exc:
            if attempt == 6:
                raise RuntimeError(f"Persistent permission error writing {path.name}, "
                                   f"OS code {getattr(exc,'winerror',exc.errno)}") from exc
            time.sleep(0.1 * 2**attempt)
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except PermissionError:
                pass


def inspect(root):
    inv = indexed(load(root/"investigations.jsonl"))
    dec = indexed(load(root/"decisions.jsonl"))
    review = indexed(load(root/"review_queue.jsonl"))
    sent = indexed(load(root/"outbox.jsonl"))
    deferred = indexed(load(root/"delivery_queue.jsonl"))
    ledger = load(root/"ledger.jsonl")
    paid = {r["claim_id"] for r in ledger}
    require(inv and all(r.get("route") in ("HOLD","POLICY") for r in inv.values()),"Invalid investigation rows")
    require((set(dec)|set(review)|set(sent)|set(deferred)|paid) <= set(inv), "Unexpected claim ID")
    require(not set(sent).intersection(deferred), "Sent and deferred overlap. Inspect before recovery.")
    keys = [r["idempotency_key"] for r in ledger]
    require(len(set(keys)) == len(keys), "Duplicate payment keys")
    held = {c for c in inv if inv[c]["route"]=="HOLD"}
    require(not held.intersection(set(dec)|set(sent)|paid|set(deferred)), "Held claim already has effects")
    require(all(inv[c].get("reason")=="INVALID_RESPONSE" for c in held),
            "Only INVALID_RESPONSE can be reinvestigated here. Resolve other holds separately.")
    require(all(r["route"]=="PermissionError" for r in review.values()), "Review queue includes other failures")
    print("Investigated",len(inv),"decisions on disk",len(dec),"ledger rows",len(ledger),
          "sent",len(sent),"deferred",len(deferred))
    delivery = set(sent)|set(deferred)
    print("Delivery without decision",sorted(delivery-set(dec)))
    print("Decision without delivery status",sorted(set(dec)-delivery))
    print("Ledger without decision",sorted(paid-set(dec)))
    print("Reinvestigate",sorted(held),"Permission errors",sorted(review))
    todo = (set(inv)-set(dec)) | set(review) | (set(dec)-delivery)
    return inv, dec, todo, held, ledger, sent


def retry_model():
    from langchain.chat_models import init_chat_model
    name = os.getenv("DELAYDESK_MODEL","openai:gpt-4.1-mini")
    if name.startswith("openai:"):
        require(os.getenv("OPENAI_API_KEY"),"Set OPENAI_API_KEY in this terminal")
    return init_chat_model(name,temperature=0,timeout=45,max_retries=1)


def recover(source, apply):
    import batch
    import investigation as agent
    require(agent.VERSION=="1.3.1","Use investigation.py 1.3.1")
    runs = (Path(batch.services.ROOT)/"runs").resolve()
    source = Path(source).resolve()
    require(source.parent == runs and re.fullmatch(r"practice18c_(?:investigation|recovery)_[a-f0-9]{12}",source.name),
            "Supply the original practice investigation directory")
    inv, prior, todo, held, ledger, sent = inspect(source)
    if not apply:
        print("Read-only inspection complete. No model calls or changes.")
        return
    require(todo, "No unresolved claims")
    for name in ("payment_journal.sqlite","payment_reviews.sqlite","letters.sqlite","officer_log.jsonl"):
        require((source/name).is_file(), "Missing "+name)
    require(not any(p.is_symlink() for p in source.rglob("*")), "Unexpected symlink in run")
    label="recovery_"+uuid4().hex[:12]
    root=runs/("practice18c_"+label)
    print("Recovery copy",root,flush=True)
    shutil.copytree(source,root)
    os.environ["DELAYDESK_RUN"]=root.name
    require(Path(batch.services.run_dir()).resolve()==root, "Simulator directory mismatch")
    batch.write_rows=write_rows
    # Existing payment and delivery journals remain authoritative. Never resubmit
    # an existing key or an existing letter, even if replay logic regresses.
    from unittest.mock import patch
    original_pay=batch.services.send_payment
    original_send=batch.services.send_letter
    def pay(**kw):
        require(kw["claim_id"] in held and not any(
            r["idempotency_key"]==kw["idempotency_key"] for r in load(root/"ledger.jsonl")),
            "Refused duplicate or out-of-scope payment")
        return original_pay(**kw)
    def send(**kw):
        require(kw["claim_id"] in held and kw["claim_id"] not in indexed(load(root/"outbox.jsonl")),
                "Refused duplicate or out-of-scope letter")
        return original_send(**kw)
    repair = todo - held
    if repair:
        require(all(inv[c]["route"]=="POLICY" for c in repair),"Unexpected repair route")
        def blocked(**kw):
            raise RuntimeError("Receipt repair attempted a new payment or letter. Stopped.")
        with patch.object(batch.services,"send_payment",blocked),patch.object(batch.services,"send_letter",blocked):
            batch.run(sorted(repair),label)
    restored=indexed(load(root/"decisions.jsonl"))
    require(set(restored)==set(inv)-held and not load(root/"review_queue.jsonl"),"Repair incomplete")
    require(load(root/"ledger.jsonl")==ledger and indexed(load(root/"outbox.jsonl"))==sent,
            "Unexpected change to existing effects")
    print("Receipt repair verified:",len(restored),"decisions. Ledger and outbox unchanged.")
    if held:
        model=retry_model()
        ready=[]
        for cid in sorted(held):
            row=agent.investigate(cid,model)
            print("New investigation",cid,row["route"],row.get("reason",""),row.get("response_error",""))
            if row["route"]=="POLICY":
                ready.append(cid)
            inv[cid]=row
        write_rows(root/"investigations.jsonl",list(inv.values()))
        if set(ready)!=held:
            print("Partial recovery only. Held claims were not settled. Do not score this copy yet.")
            raise SystemExit(2)
        with patch.object(batch.services,"send_payment",pay),patch.object(batch.services,"send_letter",send):
            batch.run(sorted(ready),label)
    now=indexed(load(root/"decisions.jsonl"))
    require(set(now)==set(inv) and not load(root/"review_queue.jsonl"),"Recovery incomplete")
    require(all(now[c]==d for c,d in prior.items()),"Previous decision changed")
    require(load(root/"ledger.jsonl")[:len(ledger)]==ledger,"Prior payments changed")
    current=indexed(load(root/"outbox.jsonl"))
    require(all(current[c]==r for c,r in sent.items()),"Prior letters changed")
    for cid,d in now.items():
        require(load(root/"decided"/(cid+".json"))==[d],"Decision file mismatch "+cid)
    print("Recovery verified. Original directory preserved.")
    print('python .\\harness\\score.py ".\\runs\\'+root.name+'"')


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("--apply",action="store_true",help="Copy stopped run, reinvestigate invalid responses and reconcile")
    args=parser.parse_args()
    try:
        recover(args.source,args.apply)
    except PermissionError as exc:
        print("Access failed:",Path(exc.filename).name if exc.filename else "unknown file",
              "OS code",getattr(exc,"winerror",exc.errno),file=sys.stderr)
        raise
