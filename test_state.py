import json

from decimal import Decimal

from starter.state import (
    ClaimState,
    initialize_claim_state
)


def display_result(title, result):

    print("\n" + "=" * 80)
    print(title)
    print("=" * 80)

    print(
        json.dumps(
            result,
            indent=4,
            ensure_ascii=False
        )
    )


print("\nTESTING CLAIM STATE")


# ============================================================
# TEST 120 - Initialize claim
# ============================================================

state = initialize_claim_state("CLM-26-10433")

display_result(
    "TEST 120 - Initial claim state",
    state
)

assert state["claim_id"] == "CLM-26-10433"
assert state["stage"] == "NEW"
assert state["messages"] == []
assert state["retry_count"] == 0

print("TEST 120 PASSED")


# ============================================================
# TEST 121 - Verify pending investigation fields
# ============================================================

assert state["booking_verified"] is None
assert state["weather_verified"] is None
assert state["atfm_verified"] is None
assert state["bank_details_valid"] is None
assert state["duplicate_payment"] is None

print("TEST 121 - Pending investigation PASSED")


# ============================================================
# TEST 122 - Verify safe financial defaults
# ============================================================

assert state["compensation_eur"] is None
assert state["care_eur"] is None
assert state["total_payout_eur"] is None

assert state["payment_ids"] == []
assert state["letter_sent"] is False

assert state["decision_recorded"] is False
assert state["approval_status"] == "NOT_EVALUATED"

print("TEST 122 - Safe financial defaults PASSED")


# ============================================================
# TEST 123 - Simulate investigation
# ============================================================

state["stage"] = "INVESTIGATING"

state["booking_verified"] = True

state["passenger_count"] = 1

state["flight_id"] = "CVR342-2026-11-16"

state["origin"] = "LHR"

state["destination"] = "VIE"

state["flight_month"] = "2026-11"

state["distance_km"] = 1274.923707465301

state["evidence_refs"].append(
    "ops.flights:CVR342-2026-11-16"
)

display_result(
    "TEST 123 - Investigation state",
    state
)

assert state["booking_verified"] is True

assert state["origin"] == "LHR"

assert len(state["evidence_refs"]) == 1

print("TEST 123 PASSED")


# ============================================================
# TEST 124 - Independent claim states
# ============================================================

claim_a = initialize_claim_state("CLM-001")

claim_b = initialize_claim_state("CLM-002")

claim_a["evidence_refs"].append("EVIDENCE_A")

claim_a["delay_codes"].append("71")

claim_a["completed_checks"].append("BOOKING")

assert claim_b["evidence_refs"] == []

assert claim_b["delay_codes"] == []

assert claim_b["completed_checks"] == []

assert claim_a["claim_id"] != claim_b["claim_id"]

print("TEST 124 - Claim isolation PASSED")


# ============================================================
# TEST 125 - Financial calculation simulation
# ============================================================

financial_state = initialize_claim_state("DEMO-001")

financial_state["compensation_eur"] = "600.00"

financial_state["care_eur"] = "100.00"

total = (
    Decimal(financial_state["compensation_eur"])
    + Decimal(financial_state["care_eur"])
)

financial_state["total_payout_eur"] = str(total)

print("\nTEST 125 - Financial state")

print("Compensation:", financial_state["compensation_eur"])

print("Care:", financial_state["care_eur"])

print("Total:", financial_state["total_payout_eur"])

assert financial_state["total_payout_eur"] == "700.00"

print("TEST 125 PASSED")


# ============================================================
# TEST 126 - Approval simulation
# ============================================================

financial_state["stage"] = "AWAITING_APPROVAL"

financial_state["approval_rules"] = ["A1"]

financial_state["approval_status"] = "PENDING"

financial_state["proposal_revision"] = 1

assert financial_state["approved_revision"] is None

assert financial_state["payment_ids"] == []

assert financial_state["letter_sent"] is False

print("TEST 126 - Pending approval state PASSED")


# ============================================================
# TEST 127 - Invalid claim ID
# ============================================================

try:

    initialize_claim_state("   ")

except ValueError as error:

    print("\nExpected error:", error)

else:

    raise AssertionError(
        "Empty claim ID should have been rejected"
    )

print("TEST 127 - Invalid claim ID PASSED")


print("\nCLAIM STATE TESTS FINISHED")