# DelayDesk | Final evaluation report

**Anand Galla · Corvia Airways simulation · Public evaluation**

The clean run scored **100.0/100** and passed all public Level 3 checks. All 60 claims reached settlement in one run. The scorer matched every outcome, reason and amount, including money moved. The mentors' 30 hidden claims remain unscored. Level 3 also requires at least 85 on those claims.

## Results

| Public measure | Result |
|---|---:|
| Decisions / exact matches | 60 / 60 |
| Outcome, reason, amount and ledger accuracy | 100% each |
| Officer gate recall | 100% |
| Over-escalation | 0% |
| Duplicate payments / wrongful denials | 0 / 0 |
| Overpaid / underpaid | €0 / €0 |
| Total simulated payout across claims | €13,415.70 |
| Ledger entries | 43 |
| Letters sent / deferred | 56 / 4 |
| Outstanding settlement reviews | 0 |

| Outcome | Claims | Example |
|---|---:|---|
| PAY | 32 | CLM-26-10472 received €600 for an eligible cancellation. |
| DENY | 21 | CLM-26-10487 had already been paid. |
| CARE_ONLY | 4 | CLM-26-10490 received €185 for care despite extraordinary weather. |
| NEED_INFO | 3 | CLM-26-10427 needed corrected bank details. |

The payout total sums the printed claim totals. A single claim can generate multiple passenger payments and a separate care payment. The delivery queue accounts for four unsent letters. A decided claim can still need verified contact details.

## How to verify

From the repository root, run the scorer against the existing output. This does not issue payments or call the model.

```powershell
python .\harness\score.py .\runs\final
Get-Content .\runs\final\score_gold_public.json
```

The original execution used investigation version 1.3.1, openai:gpt-4.1-mini at temperature zero and the supplied OfficerBot. For a fresh reproduction, use an isolated checkout with project dependencies, a configured provider key, the public inbox and no existing runs/final. Live calls incur provider charges.

```powershell
$env:DELAYDESK_MODEL = "openai:gpt-4.1-mini"
python .\run_final.py --check
python .\run_final.py --run
```

The runner populated a new staging directory, verified the decision set and delivery records, ran the official scorer, then renamed that directory to [runs/final](../runs/final/). The clean run used staging suffix 1c1071ed22b7. The recovery experiment described below used a different directory. The scorer alone reads the answer key.

## What changed during development

The deterministic implementation already scored 100 on the public dataset. The integrated version matched it. The LLM selects evidence, labels the reported disruption and screens for escalation. Python independently reconstructs the facts that control settlement. These results show that integration preserved public settlement accuracy. They do not establish an accuracy gain from the model or measure its issue labels independently.

| Ten-claim investigation trial | Ready | What blocked progress |
|---|---:|---|
| Initial | 3/10 | Four A4 disagreements and three missing evidence checks |
| 1.1.0 | 1/10 | Nine A4 disagreements |
| 1.2.0 | 8/10 | One omitted policy lookup and one exhausted turn budget |
| 1.3.0 | 10/10 | All ten proceeded to settlement |

Each row describes one observed trial. The results motivated three changes. First, a separate A4 request receives only the sanitized complaint and screening instructions. Second, Python retrieves omitted mandatory evidence within the tool budget. Third, a tool-free final turn lets the model classify the disruption before the investigation budget runs out. Version 1.3.1 added a bounded structured response retry.

## Two failure tests

**Officer pause.** The [restart demonstration](restart.md) stopped the process while CLM-26-10472 awaited A1 review. A new interpreter recovered the same checkpoint and interrupt. After approval, the simulator produced one €600 payment and one letter. A third process replayed the claim without changing the four audited files.

**Partial settlement.** An earlier full run stopped with 57 decisions. The ledger and outbox already contained receipts for CLM-26-10505 and CLM-26-10649 when file operations reported permission errors. The logs did not identify the locked file. Replaying those decisions in a recovery copy brought the count to 59 while keeping 43 payments and 55 letters. Reinvestigation of CLM-26-10475 produced a voluntary denied boarding refusal, adding one letter and no payment. The recovered copy scored 100. The subsequent clean submission run also scored 100.

## Limits and follow-up

- The simulator recorded 56 letters. Four deferred recipients require verification before dispatch. Inspect delivery_queue.jsonl for current reasons.
- A phrase such as “power of attorney” can trigger the conservative attorney keyword check. An intermediary may separately require A3. The public officer recall metric cannot verify which individual rule was necessary.
- Redaction is heuristic. A real deployment needs independent privacy testing, controlled tracing and restricted storage for journals and recipient data.
- The public runner checks for exactly 60 public inputs. For a different inbox, use the investigation entry point with explicit IDs and matching inbox and attachment environment variables. Hidden performance, provider cost and latency were not measured here.

See [Architecture](ARCHITECTURE.md) for the officer boundary, state locations and failure behavior.
