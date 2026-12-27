# DelayDesk | Implemented architecture

The workflow separates investigation, adjudication and execution. A model can ask for evidence and flag uncertainty. Only Python can invoke Corvia's simulated payment and letter services. The approved decision determines what can be executed.

![Investigation, officer review, authorized execution and persistent state](delaydesk_architecture.png)

## 1. Investigation boundary

The final entry point is `run_final.py`. It reads public claim IDs, creates a fresh staging directory and calls `investigation.investigate` per claim. The original plan proposed a single create_agent workflow. The implementation uses an explicit LangChain tool loop and separate LangGraph state graphs for settlement and review. This makes it possible to reserve the last classification turn and handle receipt reconciliation independently.

The private loader checks the requested identity. Python binds the following 11 read-only tools to the current claim. The model cannot pass an arbitrary claim ID, booking reference or filename.

| Purpose | Tools |
|---|---|
| Restricted customer evidence | `get_safe_claim`, `get_safe_message`, `get_safe_attachment` |
| Booking and boarding | `booking_summary`, `booking_events` |
| Operational evidence | `flight_status`, `delay_codes`, `previous_sectors`, `route_distance` |
| History and policy | `prior_payments`, `approval_policy` |

The attachment tool accepts a zero-based index. Sanitized text remains untrusted. Python validates requested tool names, arguments, result sizes and errors. Four required lookups cover claim summary, message, booking and approval policy. At least one additional distinct tool must supply evidence. Python can fill missing lookups after investigation starts. Missing or unsafe evidence can hold the claim.

The budget is 12 tool calls and up to six logical model turns, including an independent A4 screen when needed. Provider-level transport retries are separate. The typed issue label is DELAY, CANCELLATION, BOARDING, CONNECTION or OTHER. No model response can authorize a payment.

## 2. From evidence to a decision

Python first screens for A4. A positive finding preserves the officer requirement. Otherwise a separate model request sees the sanitized complaint without the earlier tool transcript. Conflicting, unsupported or uncertain findings stop the claim before settlement. The final runner waits for every investigation to reach POLICY.

In `batch.py`, the settlement StateGraph calls `load_case` again. It matches the booking and passengers and applies the filing, representation, ticket, prior payment, carrier and boarding checks. It evaluates the event and supporting evidence, computes compensation and care separately, then validates payout details. The issue label is advisory. The settlement graph independently selects its policy branch.

Operational checks can trace an inbound aircraft, inspect OCC records and compare ATFM regulations and METAR observations. Arithmetic, dates, distance, currency conversion and payout consistency remain in code. A missing record can require review. A compensation refusal can still leave care payable.

## 3. Officer gate

| Rule | Trigger |
|---|---|
| A1 | Total compensation across passengers plus care reaches €600 |
| A2 | Extraordinary circumstances cause a reduction or refusal of compensation |
| A3 | An intermediary submitted the claim |
| A4 | The claimant mentions legal action, a lawyer, a court, a regulator or the media |

`assess_proposal` calculates the plan. `needs_officer` checks the rule set, review state, amounts and consistency. `submit_decision` verifies the claim thread and interrupts when review is required. The decision review also applies to nonpayable proposals. The public batch uses OfficerBot to supply responses.

| Response | Workflow effect |
|---|---|
| Approve | Mark the reviewed decision ready |
| Edit | Return an amended candidate for validation. The edit alone cannot authorize payment. |
| Reject | Block execution of that proposal |
| Answer a clarification | Supply information only. The separate ask_officer tool uses its own interrupt. |

The automated batch can queue unresolved policy cases. The clarification tool is a separate review capability. The public run does not demonstrate that every ambiguity is automatically resolved in conversation.

## 4. Where state lives

All names below are relative to the run directory. The final runner renames the verified staging directory to `runs/final`.

| Location | Responsibility |
|---|---|
| In-memory LangChain messages | Temporary tool transcript for one investigation |
| `public_run.json`, `investigations.jsonl` | Input IDs, tool names, routes, screening flags and investigation progress |
| `payment_reviews.sqlite`, `letter_reviews.sqlite` | LangGraph review checkpoints keyed by claim ID in their respective databases |
| `payment_journal.sqlite`, `payment_lock.sqlite` | Proposal binding, payment intent and receipt tracking, plus cooperating-writer serialization |
| `letters.sqlite` | Delivery signature and receipt used to reconcile retries |
| `ledger.jsonl`, `outbox.jsonl`, `officer_log.jsonl` | Simulator payment, letter and officer records |
| `decisions.jsonl`, `decided/` | Aggregate and individual claim decisions |
| `review_queue.jsonl`, `delivery_queue.jsonl` | Unresolved settlement cases and held letters |
| `score_gold_public.json` | Official public evaluation output |

## 5. Execution and recovery

Payment keys distinguish the claim, passenger and payment kind. Before issuing a missing payment, the engine compares the authorized proposal and existing journal to ledger entries. It validates the amount, recipient, method and existing receipt. A missing or conflicting recorded receipt blocks repayment.

Letter delivery verifies its recipient and any required settlement receipts. An uncertain prior send requires reconciliation. A held letter stays outside the outbox. Completed decisions must match the union of sent and deferred claims, with no overlap.

The public runner retries temporary failures when replacing local batch records. It does not automatically replay external actions on a file-write error. Pre-settlement resume handles missing investigations and selected technical failures. After settlement starts, `recover_batch.py` works on a separate copy and blocks new service calls during receipt repair. Its recovery procedure is scoped to the supported failure types. SQLite, JSONL and service actions have separate commit boundaries.

The scorer runs after reconciliation. The public runner refuses to replace an existing final directory. The [report](REPORT.md) and [restart proof](restart.md) describe the observed results.
