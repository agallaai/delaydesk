# DelayDesk restart proof

I ran the following command from the project root with the DelayDesk environment active.

```powershell
python .\restart_demo.py CLM-26-10472 --report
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
Run restart_demo_0ad24bf48a50 | claim CLM-26-10472 | Corvia simulation
TEST 425 PASSED - PID 12864 paused in submit_decision, rules ['A1'], EUR 600.00
Checkpoint 1f2015fc-c404-63cd-8000-715d99bb0a18 and interrupt adbc2d2506523607face58731a9efbf3
Before termination: 0 approvals, 0 payments, 0 letters, 0 decisions
TEST 426 PASSED - paused PID 12864 terminated abruptly, exit code 86
PID 42376 lists pending claims: [CLM-26-10472]
Recovered checkpoint 1f2015fc-c404-63cd-8000-715d99bb0a18 and interrupt adbc2d2506523607face58731a9efbf3
TEST 427 PASSED - same pending review, zero prior side effects
TEST 428 PASSED - OfficerBot approved the recovered request, no pending nodes
TEST 429 PASSED - 1 payment(s), EUR 600.00, 1 approval, 1 letter, 1 decision
Receipt IDs: PAY-54B8FE3D13, LTR-0188F225
TEST 430 PASSED - PID 5432 replayed the claim, all four artifacts unchanged
```

The review checkpoint lives in `runs/restart_demo_0ad24bf48a50/payment_reviews.sqlite`.
The claim ID is the thread ID. The payment journal and ledger protect against duplicate
financial effects. This demonstration covers a process failure while approval is pending.
It does not simulate losing the database itself.
