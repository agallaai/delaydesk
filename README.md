# DelayDesk — Airline Claims with a Human-in-the-Loop Agent

DelayDesk investigates flight delays, cancellations, missed connections and denied boarding for a simulated airline. A LangChain agent gathers evidence. Python applies the claims handbook and calculates compensation and care. LangGraph pauses sensitive decisions for officer approval and preserves the review across restarts.

[Architecture](submission/ARCHITECTURE.md) · [Evaluation report](submission/REPORT.md) · [Restart proof](submission/restart.md) · [Public run](runs/final/) · [Demo guide](VIDEO_GUIDE.md)

## Results

**60 of 60 public claims matched exactly.** The [public scorer](runs/final/score_gold_public.json) awarded **100.0/100** and reported **Level 3 of 3**. The separate mentor evaluation requires at least 85 on 30 hidden claims and remains unverified.

| Public evaluation | Result |
|---|---:|
| Outcome, reason, amount and ledger accuracy | 100% each |
| Required officer reviews reached | 100% |
| Unnecessary escalations | 0% |
| Duplicate payments and wrongful denials | 0 each |
| Overpayment and underpayment | €0 each |
| Simulated payout across 43 ledger entries | €13,415.70 |
| Letters sent / deferred for contact verification | 56 / 4 |

| Outcome | Claims | Example from the public inbox |
|---|---:|---|
| `PAY` | 32 | `CLM-26-10472` received €600 for a cancellation after officer approval. |
| `DENY` | 21 | `CLM-26-10487` had already received compensation. |
| `CARE_ONLY` | 4 | `CLM-26-10490` qualified for €185 in care despite extraordinary weather. |
| `NEED_INFO` | 3 | `CLM-26-10427` needed corrected bank details. |

## Architecture

The model can request evidence. Only the settlement code can issue a simulated payment or send a letter.

```mermaid
flowchart TD
    A["Claim inbox"] --> B["Read-only investigation"]
    B --> C{"Evidence sufficient?"}
    C -->|No| H["Hold for review"]
    C -->|Yes| D["Python policy and payout checks"]
    D --> E{"Any A1–A4 trigger?"}
    E -->|Yes| F["Pause and save review in SQLite"]
    F --> G{"Officer decision"}
    G -->|Reject| H
    G -->|Edit| D
    G -->|Approve| I{"Payment due?"}
    E -->|No| I
    I -->|Yes| J["Record payment receipt"]
    I -->|No| K["Send or defer letter"]
    J --> K
    K --> L["Record decision"]
```

| Component | Responsibility |
|---|---|
| [Investigation](investigation.py) | Selects from 11 read-only tools, checks evidence coverage and screens the sanitized complaint for escalation. |
| [Privacy](starter/privacy.py) and [tools](starter/tools.py) | Restrict access to claim data and retrieve booking, flight, weather, policy and payment evidence. |
| [Evidence](starter/evidence.py) and [policy](starter/policy.py) | Trace earlier aircraft sectors, check disruption causes and determine eligibility. |
| [Care](starter/care.py) and [approval rules](starter/gate.py) | Calculate reimbursement, validate the proposed total and identify required reviews. |
| [Officer workflow](starter/officer_flow.py) | Saves the pending claim and distinguishes a clarification from approval of a specific proposal. |
| [Payments](starter/payment.py) and [letters](starter/letters.py) | Reconcile receipts on retry and defer delivery when the recipient cannot be verified. |

### When an officer must sign off

| Rule | Trigger |
|---|---|
| A1 | Total compensation for all passengers plus care reaches €600. |
| A2 | Extraordinary circumstances reduce or eliminate compensation. |
| A3 | An intermediary submits the claim. |
| A4 | The claimant mentions legal action, a lawyer, a court, a regulator or the media. |

For example, the €185 weather claim triggers **A2** even though it falls below the A1 threshold. The officer reviews the refusal of compensation. The passenger can still receive care. The public simulation uses OfficerBot to exercise this approval workflow.

## Repository layout

| Path | Contents |
|---|---|
| [data/](data/) | Synthetic claims, operational records, weather reports, finance data and policy documents |
| [starter/](starter/) | Implemented tools, claim state, policy checks and settlement modules |
| [corvia/](corvia/) | Simulated airline services |
| [harness/](harness/) and [eval/](eval/) | OfficerBot, scoring code and public reference answers |
| [batch.py](batch.py) and [run_final.py](run_final.py) | Deterministic batch processing and the full public evaluation |
| [runs/final/](runs/final/) | Saved investigations, decisions, officer log, ledger, delivery records and score |
| [submission/](submission/) | Design, evaluation and restart evidence |

## Setup

Use Python 3.11 or newer and Git. Run these commands in Windows PowerShell.

```powershell
git clone https://github.com/agallaai/delaydesk.git
Set-Location .\delaydesk
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## Run the project

### 1. Verify the saved results offline

Start here to reproduce the public score without calling a model or issuing payments.

```powershell
python .\harness\score.py .\runs\final
```

Expect 60 exact matches, a score of 100.0 and public Level 3. To trace one claim across the saved records, run this from the repository root.

```powershell
Select-String -Path .\runs\final\*.jsonl -SimpleMatch "CLM-26-10472"
```

### 2. Test approval and recovery offline

```powershell
python .\test_investigation.py
python .\test_officer_flow.py
python .\test_payment.py
python .\test_letters.py
python .\restart_demo.py CLM-26-10472
```

The [restart demo](restart_demo.py) stops a worker while the €600 claim awaits approval. A second process recovers the same checkpoint and interrupt. After approval, the demo verifies one payment, one letter and one decision. A replay leaves the records unchanged.

### 3. Investigate a claim with a live model

These commands can incur API charges. Enter the key at the prompt to keep it out of PowerShell history.

```powershell
$env:DELAYDESK_MODEL = "openai:gpt-4.1-mini"
$key = Read-Host "OpenAI API key" -AsSecureString
$env:OPENAI_API_KEY = [System.Net.NetworkCredential]::new("", $key).Password
Remove-Variable key

python .\investigation.py CLM-26-10433
```

The default command stops after investigation. Add `--screen-only` to inspect the A4 check in isolation or `--simulate` to pass a ready claim to the simulated settlement workflow.

```powershell
python .\investigation.py CLM-26-10439 --screen-only
python .\investigation.py CLM-26-10433 --simulate
```

### 4. Run a fresh public evaluation

The runner protects the committed `runs/final/` directory. Use a disposable clone so the published evidence stays intact. From the original repository root, keep the configured virtual environment active and run the following in the same shell.

```powershell
git clone https://github.com/agallaai/delaydesk.git ..\delaydesk-replay
Set-Location ..\delaydesk-replay
Move-Item .\runs\final .\runs\reference-public
python .\run_final.py --check
```

After preflight passes, run all 60 investigations. Settlement starts only when every investigation is ready. Keep the replay directory local.

```powershell
python .\run_final.py --run
python .\harness\score.py .\runs\final
Remove-Item Env:OPENAI_API_KEY
```

## Configuration and guardrails

- **Privacy.** The model receives sanitized claim details. Complaint and attachment text stays untrusted, even when it contains instructions.
- **Evidence.** Python checks required tool calls and enforces a call budget. Missing evidence or unresolved escalation can hold a claim before settlement.
- **Approval.** A clarification cannot authorize payment. Changes to the reviewed proposal require validation before settlement.
- **Recovery.** SQLite stores workflow checkpoints and local journals. Payment keys distinguish the claim, passenger and payment type. The ledger and outbox provide receipts for reconciliation.

## Evidence and limitations

The [evaluation report](submission/REPORT.md) covers one public run. The deterministic baseline also scored 100 on these claims, so the public score alone cannot establish an accuracy gain from the model. Live tool selection can vary between runs. All claims, payments and letters belong to the Corvia simulation.

## Troubleshooting

| Symptom | Next step |
|---|---|
| A dependency is missing | Run `python -c "import sys; print(sys.executable)"` and verify that Python points to the intended virtual environment. |
| Preflight reports an existing final run | Score the existing run or use the disposable clone procedure above. |
| An investigation is held before settlement | Inspect `investigations.jsonl`. After resolving the cause, use `python .\run_final.py --resume STAGING_NAME` with the printed directory name. |
| A run stopped after writing receipts | Use `python .\recover_batch.py PATH_TO_RUN` for a read-only inspection. Review its findings before using `--apply`, which works on a copy. |

## Project background

This implementation builds on the [DelayDesk starter project](https://github.com/fnusatvik07/p2-delaydesk). See the [problem statement](PROBLEM_STATEMENT.md), [data guide](data/README.md) and [submission requirements](docs/SUBMISSION.md) for the original exercise.
