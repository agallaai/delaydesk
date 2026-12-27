# DelayDesk | Five-minute recording guide

Open the architecture diagram, a PowerShell terminal at the project root and the final score. Keep account details, names, addresses, API keys and raw claim text off screen. Rehearse the restart once. The scorer reads the existing final output. The restart demo creates a separate practice directory.

## 0:00–0:35 • The operational problem

Show the report's outcome table.

“An airline claim can involve more than a flight delay. The passenger may have rebooked, already received compensation, or asked for meals and a hotel. I built DelayDesk to investigate the evidence, make a decision and pause whenever an officer needs to sign off. My final public run scored 100, with all 60 decisions matching the reference.”

## 0:35–1:20 • What the agent controls

Show the diagram and trace the investigation branch.

“The model has eleven tools scoped to one claim. It can read a redacted message or look for a prior flight in an aircraft rotation. It can’t move money. In early trials the model skipped evidence and misclassified escalation language. I moved mandatory lookups into Python and isolated the escalation screen from the tool transcript. The agent has a bounded number of turns and a final opportunity to classify the disruption.”

## 1:20–2:05 • Two claims, different outcomes

```powershell
Get-Content .\runs\final\decisions.jsonl | ForEach-Object { $_ | ConvertFrom-Json } |
    Where-Object { $_.claim_id -in 'CLM-26-10472','CLM-26-10490' } |
    Format-Table claim_id,outcome,reason,compensation_eur,care_eur,officer_action
```

“The cancellation reached the €600 threshold, so it needed A1 approval. The weather case was different. Compensation was refused for extraordinary circumstances, triggering A2. The passenger still received €185 for care. Python computes the two amounts separately, then checks the total and the approval rules.”

## 2:05–3:15 • Pause and restart

```powershell
python .\restart_demo.py CLM-26-10472
```

Point to the two process IDs, matching checkpoint and interrupt IDs, zero actions before approval, and the replay result.

“Here the review has already been stored in SQLite. The worker exits abruptly before approval. A new process finds the pending claim and resumes the same interrupt. OfficerBot supplies approval in this simulation. We get one payment, one letter and one decision. A third process replays the claim. The ledger, outbox, decision file and officer log stay unchanged.”

If discussing edits, show the edit branch in starter/officer_flow.py. Explain that an edited amount requires revalidation. This recorded restart demonstrates approval only. A live manual edit needs its own demonstration.

## 3:15–4:05 • A real failure and the fix

Show the recovery paragraph of the report.

“An earlier run stopped with 57 decisions. Two claims already had payment and letter receipts, and a third had an invalid model response. I recovered the first two in a copy with new payments and letters blocked. That brought us to 59 decisions without moving more money. The remaining claim was reinvestigated. I added safer file writes and a bounded structured-response retry, then ran a fresh batch for submission.”

## 4:05–5:00 • Verify the result and state the limits

```powershell
python .\harness\score.py .\runs\final
```

“The final run produced 32 payments at the claim level, 21 denials, four care-only decisions and three information requests. There were 43 ledger entries because a claim can include several payments. The simulator sent 56 letters and held four for contact verification. The public scorer found zero duplicate payments, zero wrongful denials and no overpayment or underpayment. This meets the public Level 3 checks. Hidden claims remain a separate evaluation. My next priority would be reviewing ambiguous escalation language and measuring model cost and latency.”
