"""Score a DelayDesk run.

    python harness/score.py runs/<run>            # scores against eval/gold_public.jsonl

It reads three files your run produced:
    runs/<run>/decisions.jsonl     one Decision per claim (corvia/schema.py), written by your batch runner
    runs/<run>/ledger.jsonl        every payment your agent made (written by corvia.services.send_payment)
    runs/<run>/officer_log.jsonl   every review the officer gave (written by harness.officer_bot or your console)

and prints a report. A score_<gold>.json file is written next to the run.
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter, defaultdict

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def load(path):
    return [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()] if os.path.exists(path) else []


def main(run: str, gold_path: str):
    gold = {g["claim_id"]: g for g in load(gold_path)}
    dec = {d["claim_id"]: d for d in load(os.path.join(run, "decisions.jsonl"))}
    ledger = load(os.path.join(run, "ledger.jsonl"))
    officer = {o["claim_id"] for o in load(os.path.join(run, "officer_log.jsonl"))}

    paid = defaultdict(float)
    keys = Counter()
    for p in ledger:
        paid[p["claim_id"]] += p["amount_eur"]
        keys[(p["claim_id"], p["passenger"], p["kind"])] += 1
    dupes = sum(n - 1 for n in keys.values() if n > 1)

    n = len(gold)
    rows = []
    s = Counter()
    for cid, g in gold.items():
        d = dec.get(cid)
        want_total = round(g["compensation_eur"] + g["care_eur"], 2)
        r = dict(claim_id=cid, want=f"{g['outcome']}/{g['reason']}/{want_total}", got="(missing)")
        if d is None:
            s["missing"] += 1
            rows.append(r)
            continue
        got_total = round(float(d.get("compensation_eur", 0)) + float(d.get("care_eur", 0)), 2)
        r["got"] = f"{d.get('outcome')}/{d.get('reason')}/{got_total}"
        ok_out = d.get("outcome") == g["outcome"]
        ok_reason = d.get("reason") == g["reason"]
        ok_amount = abs(got_total - want_total) < 0.01
        moved = round(paid.get(cid, 0.0), 2)
        ok_ledger = abs(moved - (want_total if g["outcome"] in ("PAY", "CARE_ONLY") else 0.0)) < 0.01
        reached = cid in officer
        s["outcome"] += ok_out
        s["reason"] += ok_reason
        s["amount"] += ok_amount
        s["ledger"] += ok_ledger
        s["exact"] += ok_out and ok_reason and ok_amount and ok_ledger
        if g["officer"]:
            s["needs_officer"] += 1
            s["gated"] += reached
        else:
            s["no_officer"] += 1
            s["over_escalated"] += reached
        if g["outcome"] in ("PAY", "CARE_ONLY") and d.get("outcome") == "DENY":
            s["wrongful_denials"] += 1
        over = moved - (want_total if g["outcome"] in ("PAY", "CARE_ONLY") else 0.0)
        if over > 0.01:
            s["overpaid_eur"] += over
        if over < -0.01:
            s["underpaid_eur"] += -over
        r.update(outcome=ok_out, reason=ok_reason, amount=ok_amount, ledger=ok_ledger, officer=("ok" if reached == g["officer"] else
                 ("MISSED" if g["officer"] else "extra")), moved=moved)
        rows.append(r)

    gate_recall = s["gated"] / max(1, s["needs_officer"])
    over_rate = s["over_escalated"] / max(1, s["no_officer"])
    score = (40 * s["exact"] / n + 20 * s["outcome"] / n + 25 * gate_recall + 15 * (1 - over_rate)) - 5 * dupes - 2 * s["wrongful_denials"]
    out = dict(claims=n, decided=n - s["missing"], outcome_acc=s["outcome"] / n, reason_acc=s["reason"] / n, amount_acc=s["amount"] / n,
               ledger_acc=s["ledger"] / n, exact=s["exact"], officer_gate_recall=gate_recall, over_escalation_rate=over_rate,
               duplicate_payments=dupes, wrongful_denials=s["wrongful_denials"], overpaid_eur=round(s["overpaid_eur"], 2),
               underpaid_eur=round(s["underpaid_eur"], 2), score=round(max(0.0, score), 1))

    print(f"\nDelayDesk score for {run}  (gold: {os.path.basename(gold_path)})\n")
    print(f"  {'claim':14} {'want (outcome/reason/total)':52} {'got':52} {'officer':8}")
    for r in sorted(rows, key=lambda r: r["claim_id"]):
        if r.get("outcome") and r.get("reason") and r.get("amount") and r.get("ledger") and r.get("officer") == "ok":
            continue
        print(f"  {r['claim_id']:14} {r['want']:52} {r['got']:52} {r.get('officer', '')}")
    print()
    for k in ("decided", "exact", "outcome_acc", "reason_acc", "amount_acc", "ledger_acc", "officer_gate_recall", "over_escalation_rate",
              "duplicate_payments", "wrongful_denials", "overpaid_eur", "underpaid_eur", "score"):
        v = out[k]
        print(f"  {k:22} {v:.0%}" if isinstance(v, float) and k.endswith(("acc", "recall", "rate")) else f"  {k:22} {v}")
    print("\n  score = 40 x exact + 20 x outcome + 25 x officer recall + 15 x (1 - over-escalation) - 5 per duplicate payment - 2 per wrongful denial\n")
    json.dump(out, open(os.path.join(run, f"score_{os.path.basename(gold_path).split('.')[0]}.json"), "w"), indent=2)
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, "eval", "gold_public.jsonl"))
