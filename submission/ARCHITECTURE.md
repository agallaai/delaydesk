# DelayDesk — Plan and Architecture
**Project:** P2-DELAYDESK | **Milestone 1:** 18 December 2026, 23:59 IST

**Design status:** Proposed implementation based on the upstream project at commit `71c8556`. This milestone defines the architecture; it does not claim that the agent has been implemented or scored.

## 1. Problem and design objective

Corvia Airways needs an agent to process simulated EU261 flight-disruption claims. Facts are distributed across the claimant's form, reservations, operations, finance, external weather/air-traffic-control feeds and the airline handbook. Its decisions must distinguish compensation from care and remain auditable. The agent must know when a Claims Officer is required, wait durably, use the officer's actual decision and never pay the same entitlement twice.

**Approach:** a single LangChain `create_agent` / LangGraph workflow. Use one small model (proposed default: `openai:gpt-4.1-mini`, temperature 0) to interpret multilingual messages, coordinate tools and communicate with officers. Use deterministic Python for eligibility, amounts, evidence rules and authorization. Do not give the model a payment capability that can bypass the gate. Start with Level 1, then improve selective escalation toward Level 2.

## 2. Architecture diagram

```mermaid
flowchart TD
    I["Claims inbox + attachments"] --> B["starter/run_batch.py<br/>One thread_id per claim"]
    B --> AG["DelayDesk: create_agent<br/>Small LLM; tool/model-call guard"]
    AG <--> T["Read-only evidence tools<br/>Booking, boarding, flight, OCC, ATFM, METAR,<br/>finance, attachments, policy"]
    T <--> SRC[("Reservations / Ops / Finance SQLite<br/>External CSV + documents")]
    AG --> R["Deterministic handbook tools<br/>Eligibility, event, cause, distance, care, FX, IBAN"]
    R --> P["Validated Decision + evidence<br/>PAY / CARE_ONLY / DENY / NEED_INFO"]
    AG --> Q{"Unresolved evidence or<br/>exactly 180 minutes?"}
    Q -- "Yes" --> ASK["ask_officer: interrupt()"]
    Q -- "No" --> R
    P --> G{"needs_officer(): A1–A4<br/>on submit_decision"}
    G -- "No" --> F["Finalize and authorize exact decision"]
    G -- "Yes" --> H["HumanInTheLoopMiddleware<br/>Pause before commit"]
    ASK --> O["Officer console / OfficerBot<br/>Answer or approve / edit / reject"]
    H --> O
    AG <--> C[("runs/<run>/checkpoints.sqlite<br/>SqliteSaver; messages, proposal, interrupts")]
    O -- "Command(resume), same thread_id" --> J{"Officer response"}
    J -- "Answer / rejection: revise, no action yet" --> AG
    J -- "Approve / valid edit" --> F
    F --> X["Guarded execution<br/>positive amounts only"]
    X --> PAY["corvia.services.send_payment<br/>stable claim + passenger + kind key"]
    X --> LETTER["corvia.services.send_letter<br/>final decision only"]
    X --> D["decided/claim.json + decisions.jsonl"]
    PAY --> L[("ledger.jsonl")]
    LETTER --> OUT[("outbox.jsonl")]
    O --> OL[("officer_log.jsonl")]
    D --> S["harness/score.py (offline only)"]
    L --> S
    OL --> S
    OUT --> S
    E[("eval/ public answer key")] -. "Scorer only; never agent input" .-> S
```

**Trust boundary:** claimant messages, attachments and retrieved documents are evidence, not instructions. Read only allowlisted sources. The API services are simulated; no real money or emails are sent.

## 3. Planned tools

Every tool has typed inputs, a clear docstring, compact structured results, explicit not-found/error responses and provenance (record ID, file/section or evidence reference). The first three evidence tools already exist in `starter/tools.py`; other names below are planned extensions, except the existing `submit_decision` skeleton.

| Tool | Purpose |
|---|---|
| `get_claim(claim_id)` | Load the form, claimant message, attachments and payout metadata. |
| `find_booking(pnr)` | Retrieve authoritative reservation, passengers and segments. |
| `get_flight(flight_no, dep_date_local)` | Retrieve operational facts and computed departure/door-arrival delays. |
| `read_attachment(file_name)` | Extract receipt, POA and boarding-pass evidence from the permitted attachment directory. |
| `get_boarding(pnr, pax_no)` | Retrieve boarding status, denied boarding, rebooking, notice and refund evidence. |
| `get_delay_causes(flight_id)` | Inspect delay code, actual OCC cause and preceding same-aircraft sectors, bounded to three. |
| `check_atfm(locations, start_utc, end_utc)` | Retrieve relevant airport/en-route restrictions within the required time window. |
| `get_metar(station, start_utc, end_utc)` | Retrieve weather observations rather than trust the station delay code. |
| `search_occ_log(date, text)` | Locate operations duty-log evidence and actual cause. |
| `search_policy(query)` | Retrieve the active Handbook v5, delay code guide and applicable legal documents, excluding superseded policy. |
| `check_payment_history(pnr, flight_no)` | Check previous payments by booking, flight and passenger. |
| `great_circle_km(origin, destination)` | Compute route distance from airport coordinates using haversine. |
| `fx_rate(currency, month)` | Get Treasury exchange rate for the flight month. |
| `validate_iban(iban)` | Validate SEPA IBAN with mod-97; validate SWIFT payout fields separately. |
| `check_eligibility(claim, booking, flight, history)` | Apply Handbook §2 order including filing time, POA, name match, fare, prior payment and operating carrier. |
| `evaluate_event(booking, flight, boarding)` | Compute final-destination delay, cancellation notice/re-route or denied-boarding result. |
| `evaluate_extraordinary_cause(flight, evidence)` | Evaluate whether the disruption defence is supported, following the OCC and external evidence. |
| `calculate_compensation(event, distance, cause, passengers)` | Compute band, intra-EU exception, reductions and total using code. |
| `calculate_care(event, receipts, distance, fx)` | Apply duty-of-care thresholds, receipt requirements, caps and FX independently of compensation. |
| `ask_officer(question)` | Interrupt on exact 180-minute delay or unresolved evidence; persist and use the answer. |
| `submit_decision(...)` | Validate `corvia.schema.Decision` and enforce officer sign-off before committing the final decision. |

The action adapters `issue_payment` and `send_letter` call the supplied services from guarded application code after authorization; they are not unrestricted LLM tools. If exposed as tools in implementation, they must verify the same persisted authorization and reject mismatched or unapproved calls.

## 4. Policy and officer gate

The policy engine follows Handbook v5 §2 in order: filing limitation → intermediary POA → matched reservation → ticket type → payment history → operating-carrier scope → boarding → event → extraordinary-cause evidence → compensation/care → payout validation → approval. A deciding failure preserves its reason; evaluate care separately where the handbook requires it. Name matching and dates are resolved against reservations. Code computes minutes, distances, notice periods, FX, and monetary values; the LLM must not invent these numbers.

| Rule | Deterministic gate condition |
|---|---|
| A1 | Total proposed payout (all passengers’ compensation plus care) is **at least EUR 600**. |
| A2 | Compensation is refused or reduced due to an accepted extraordinary-circumstances defence. |
| A3 | An intermediary submitted the claim, including a claims company, lawyer or travel agent. |
| A4 | Claimant mentions litigation, legal representation, a court, regulator (including apf) or media, including multilingual messages. |

`needs_officer(request)` evaluates A1–A4 from the canonical decision and persisted claim evidence; return true when any rule applies. A3/A4 must not rely on the decision schema alone: merge verified claim form fields, message/agency classification and evidence into the gate's context. Test negations, ambiguous mentions and multilingual wording; if genuine ambiguity remains, ask the officer. Store every triggered rule. The additional exact-180-minute check and conflicting facts use `ask_officer` before a decision, not a substitute for required decision sign-off.

Use `HumanInTheLoopMiddleware` on `submit_decision`, allowing approve, edit or reject. Do not gate every ordinary claim: an ungated, valid decision may proceed directly.

- **Approve:** authorize the reviewed proposal verbatim.
- **Edit:** validate the officer's edited Decision and treat it as final; execute only its revised amounts/reason and record the actual action. Do not silently revert the edit.
- **Reject:** do not authorize or pay the rejected proposal or send its letter. Return the feedback to the agent for a revised decision or officer clarification; re-evaluate the matrix.
- **Ask:** persist the question and evidence via `interrupt()`; resume with the returned answer and continue investigation.

The commit boundary is the sole source of authorization. The persisted authorization is bound to the claim ID and canonical final decision (including recipient, amounts and kind). Guarded action wrappers reject unauthorized, modified or invalid plans. In particular, gating only the JSON decision while leaving an independently callable payment tool would be unsafe.

## 5. State ownership and recovery

| State | Location / lifetime |
|---|---|
| Inputs / evidence | `data/claims/inbox/`, attachments, `data/ops/corvia_ops.sqlite`, `data/reservations/corvia_reservations.sqlite`, `data/finance/corvia_finance.sqlite`, external feeds, `data/docs/`; source data stays read-only. |
| Thread working state | `runs/<run>/checkpoints.sqlite`, via `SqliteSaver`; use claim_id as stable thread_id. Persist messages, tool evidence, pending proposals, interrupts, answers and workflow status. |
| Commit / action recovery (planned) | A durable, run-scoped execution record in SQLite keyed by claim ID with approved payload, officer result, payment keys/receipts and completion markers. Do not store raw IBANs in model-facing context. |
| Final decision | `runs/<run>/decided/<claim_id>.json` and `decisions.jsonl`; one final row per claim, recording actual officer action. |
| Payment audit | `runs/<run>/ledger.jsonl`, produced only by `corvia.services.send_payment`. |
| Letter audit | `runs/<run>/outbox.jsonl`, produced by `corvia.services.send_letter`. |
| Human audit | `runs/<run>/officer_log.jsonl`; actual review/answer, gate reasons, edits and rejection. |
| Evaluation | `runs/<run>/score_gold_public.json`; offline scorer only, no gold answers enter agent tools. |
| Optional long-term memory | Persistent LangGraph store for redacted officer corrections, separated from short-term checkpoints; not required for Level 1. |

**Restart test:** Start a claim that reaches a human interrupt in a named run. Before approving, stop the process. Start a new process with the same run path and claim ID, reconstruct the graph with the same checkpoint DB, inspect its pending interrupt and resume using `Command(resume=...)`. Never reinvoke a paused thread as a fresh claim. Verify that no payment or refusal occurred while paused. Verify the approved/edited decision and ledger after resume, then retry the execution to prove no extra payment. Record actual terminal evidence in `submission/restart.md`.

**Idempotency:** use a stable key such as `<claim_id>:<stable_passenger_id>:<COMPENSATION|CARE>`. Derive a deterministic per-passenger allocation summing exactly to the approved total, skip zero amounts, call the provided payment service only after authorization and reconcile receipts after a crash. The provided service returns the previous entry on key reuse; it does not deduplicate letters, so check the outbox for the authorized claim before sending a letter again. Run claims serially for this sprint (the supplied file ledger is not a concurrent transactional service). Check past finance records as well as current-run ledger; do not estimate prior payments. Use the same run directory across restart.

## 6. Build plan and acceptance tests

| Window | Implementation and evidence |
|---|---|
| Dec 16–18 | Review handbook, sources and existing starter; agree tool contracts, deterministic policy architecture, approval matrix and state ownership. Deliver this diagram and plan. |
| Dec 19–23 | Extend evidence and rule tools, enforce the gate and action authorization, implement officer questions and durable resume; test representative claims and submit the working repo with a first-batch run. |
| Dec 24–27 | Run all 60 public claims in a clean named run; score using provided harness; fix general rule gaps, verify resume/idempotency, capture report and five-minute video. |

**Tests:** date/door boundary (177/180/183 minutes); intra-EU far-distance band; rerouting notice windows; weather code contradicted by OCC; preceding aircraft bird strike vs technical fault; compensation vs care; valid/missing POA and bank details; paid history; each A1–A4 in isolation and combined; approve/edit/reject; exact 180 minutes ask; pause/kill/restart/resume; zero payment; duplicate retry; invalid data and runaway guard.

**Level 1 acceptance:** 60/60 claims decided; outcome accuracy ≥70%; officer recall ≥50%; zero duplicate payments. Aim for Level 2 only after Level 1: ≥85% outcome accuracy, ≥90% officer recall, ≤15% over-escalation, zero wrongful denial, score ≥80 and restart proof. These are targets, not achieved results.

Use the same small model throughout; retain `DELAYDESK_INBOX` and `DELAYDESK_ATTACHMENTS` so the hidden-claim run works; no hard-coded claim IDs or reading `eval/` by the agent. Preserve a model-call/recursion limit and make failed runs visible rather than pretending they decided a claim. No new agents, MCP server or web interface is required for the initial delivery.

## 7. Source references

- [Project README](https://github.com/fnusatvik07/p2-delaydesk/blob/main/README.md)
- [Problem statement](https://github.com/fnusatvik07/p2-delaydesk/blob/main/PROBLEM_STATEMENT.md)
- [Claims Handbook v5](https://github.com/fnusatvik07/p2-delaydesk/blob/main/data/docs/company/claims_handbook_v5.md), especially §§2, 4–9.
- [Starter agent](https://github.com/fnusatvik07/p2-delaydesk/blob/main/starter/agent.py), [tools](https://github.com/fnusatvik07/p2-delaydesk/blob/main/starter/tools.py), [batch runner](https://github.com/fnusatvik07/p2-delaydesk/blob/main/starter/run_batch.py), [services](https://github.com/fnusatvik07/p2-delaydesk/blob/main/corvia/services.py).
- [Submission requirements](https://github.com/fnusatvik07/p2-delaydesk/blob/main/docs/SUBMISSION.md).
