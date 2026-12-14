<div align="center">

# What to Submit

### DelayDesk &nbsp;·&nbsp; `P2-DELAYDESK`

**Due Sunday 27 December 2026**

</div>

## Checklist

| # | Deliverable | Where | Details |
|:--|:--|:--|:--|
| 1 | **Code repository** | Your Git repo | README with setup and one command to run the batch. Never commit API keys. |
| 2 | **Batch run** | `runs/final/` | `decisions.jsonl`, `ledger.jsonl`, `officer_log.jsonl`, `outbox.jsonl` from one clean run over all 60 claims |
| 3 | **Score** | `runs/final/score_gold_public.json` | Output of `python harness/score.py runs/final` |
| 4 | **Architecture** | `submission/ARCHITECTURE.md` | A diagram, your tool list (one line each), the officer gate rules, where state lives |
| 5 | **Report** | `submission/REPORT.md` | See below |
| 6 | **Restart proof** | `submission/restart.md` | Terminal output: a claim pauses, the process is killed, a new process lists it as pending and resumes it |
| 7 | **Demo video** | Link in your README | 5 minutes |

## The report (`submission/REPORT.md`)

1. **Your tools**: which ones are pure code, which ones read text, and why.
2. **Results table**: your score, outcome accuracy, officer recall, over-escalation, wrong payments.
3. **Three claims your agent got right that are easy to get wrong**, with the evidence it used.
4. **Three claims it still gets wrong**, and why you think so.
5. **Your officer gate**: what you gated, what you did not, and one case where you changed your mind.
6. **Officer notes**: one note an officer left, and a later claim where the agent used it.
7. **What you tried that did not help.**

## How you are graded

| Area | Weight |
|:--|--:|
| Human in the loop works as specified: gate A1 to A4, approve, edit and reject, ask_officer, durable pause and resume, no double payment | 30% |
| Decision quality on the **30 hidden claims**, run by mentors with the officer bot | 25% |
| Tool design: deterministic calculations, clear tools, nothing hard-coded | 20% |
| Officer notes in long-term memory, used on later claims | 10% |
| Report and demo | 15% |

## Your demo video must show

1. The architecture in 30 seconds.
2. A claim that **pauses** for the officer. You, as the officer, **edit** the amount and leave a note.
3. You **kill the process** while another claim waits, start a new one, and **resume** it.
4. A later claim where the agent **uses the officer's note**.
5. Your score table, and one thing you learned about putting a human in an agent's loop.

## How mentors run your agent on hidden claims

```bash
DELAYDESK_RUN=hidden DELAYDESK_INBOX=<hidden inbox> DELAYDESK_ATTACHMENTS=<hidden attachments> python -m starter.run_batch
python harness/score.py runs/hidden <hidden gold>
```

Your agent must read the inbox and attachments paths from these environment variables (the starter already does).
