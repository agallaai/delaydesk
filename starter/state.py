"""Shared workflow state for DelayDesk claims processing."""

from typing import Literal

from langgraph.graph import MessagesState


# ============================================================
# Workflow stages
# ============================================================

WorkflowStage = Literal[
    "NEW",
    "INVESTIGATING",
    "EVALUATING",
    "AWAITING_CLARIFICATION",
    "AWAITING_APPROVAL",
    "READY_TO_EXECUTE",
    "COMPLETED",
    "ERROR"
]


# ============================================================
# Approval status
# ============================================================

ApprovalStatus = Literal[
    "NOT_EVALUATED",
    "NOT_REQUIRED",
    "PENDING",
    "APPROVED",
    "REJECTED",
    "EDITED"
]


# ============================================================
# Main claim state
# ============================================================

class ClaimState(MessagesState):
    """Shared state for a single DelayDesk claim.

    Store structured findings and references.

    Raw banking details, email addresses and unredacted
    documents must remain outside model-facing state.
    """

    # --------------------------------------------------------
    # 1. Claim identity and workflow lifecycle
    # --------------------------------------------------------

    claim_id: str

    stage: WorkflowStage

    retry_count: int

    error_code: str | None

    # --------------------------------------------------------
    # 2. Booking and flight investigation
    # --------------------------------------------------------

    booking_verified: bool | None

    passenger_count: int | None

    flight_id: str | None

    origin: str | None

    destination: str | None

    flight_month: str | None

    # --------------------------------------------------------
    # 3. Operational evidence
    # --------------------------------------------------------

    delay_codes: list[str]

    previous_sector_ids: list[str]

    evidence_refs: list[str]

    weather_verified: bool | None

    atfm_verified: bool | None

    # --------------------------------------------------------
    # 4. Deterministic calculations
    # --------------------------------------------------------

    arrival_delay_minutes: float | None

    distance_km: float | None

    compensation_eur: str | None

    care_eur: str | None

    total_payout_eur: str | None

    # --------------------------------------------------------
    # 5. Policy evaluation
    # --------------------------------------------------------

    completed_checks: list[str]

    duplicate_payment: bool | None

    bank_details_valid: bool | None

    outcome: str | None

    reason_codes: list[str]

    # --------------------------------------------------------
    # 6. Officer approval
    # --------------------------------------------------------

    approval_rules: list[str]

    approval_status: ApprovalStatus

    proposal_revision: int

    approved_revision: int | None

    officer_reference: str | None

    # --------------------------------------------------------
    # 7. Payment and execution tracking
    # --------------------------------------------------------

    payment_ids: list[str]

    letter_sent: bool

    decision_recorded: bool


# ============================================================
# Initialize a new claim
# ============================================================

def initialize_claim_state(claim_id: str) -> ClaimState:
    """Create independent initial state for a new claim."""

    if not isinstance(claim_id, str) or not claim_id.strip():
        raise ValueError("A valid claim ID is required")

    claim_id = claim_id.strip()

    return ClaimState(

        # Conversation history
        messages=[],

        # Claim identity
        claim_id=claim_id,
        stage="NEW",
        retry_count=0,
        error_code=None,

        # Booking and flight
        booking_verified=None,
        passenger_count=None,
        flight_id=None,
        origin=None,
        destination=None,
        flight_month=None,

        # Operational evidence
        delay_codes=[],
        previous_sector_ids=[],
        evidence_refs=[],
        weather_verified=None,
        atfm_verified=None,

        # Calculations
        arrival_delay_minutes=None,
        distance_km=None,
        compensation_eur=None,
        care_eur=None,
        total_payout_eur=None,

        # Policy
        completed_checks=[],
        duplicate_payment=None,
        bank_details_valid=None,
        outcome=None,
        reason_codes=[],

        # Approval
        approval_rules=[],
        approval_status="NOT_EVALUATED",
        proposal_revision=0,
        approved_revision=None,
        officer_reference=None,

        # Execution
        payment_ids=[],
        letter_sent=False,
        decision_recorded=False
    )