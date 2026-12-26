import re

from decimal import Decimal, InvalidOperation
from typing import get_args

from corvia.schema import Reason
from starter.tools import validate_iban


# ============================================================
# STEP 1 - Validate monetary amounts
# ============================================================

def _amount(value) -> Decimal:

    try:

        amount = Decimal(str(value))

        if (
            not amount.is_finite()
            or amount < 0
            or amount != amount.quantize(Decimal("0.01"))
        ):
            raise ValueError("Invalid EUR amount")

        return amount

    except InvalidOperation:
        raise ValueError("Invalid EUR amount") from None


# ============================================================
# STEP 2 - Validate payout details
# ============================================================

def validate_payout(
    payout,
    *,
    intermediary,
    poa_valid=None,
    client_account=None,
    voucher_consent=None
) -> str:

    # Verify intermediary information

    if type(intermediary) is not bool:
        return "VERIFY_INTERMEDIARY"

    if intermediary and (
        poa_valid is not True
        or client_account is not True
    ):
        return "VERIFY_AGENCY_ACCOUNT"

    # Verify payout structure

    if not isinstance(payout, dict):
        return "INVALID_BANK_DETAILS"

    method = payout.get("method")

    # SEPA payment

    if method == "SEPA":

        iban = payout.get("iban")

        valid = (
            isinstance(iban, str)
            and validate_iban(iban).get("valid") is True
        )

    # SWIFT payment

    elif method == "SWIFT":

        bic = payout.get("bic")
        account = payout.get("account_number")

        valid = (
            isinstance(bic, str)
            and isinstance(account, str)
            and bool(account.strip())
            and bool(
                re.fullmatch(
                    r"[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?",
                    bic.strip().upper()
                )
            )
        )

    # Voucher payment

    elif method == "VOUCHER":

        if voucher_consent is True:
            return "VALID"

        return "REQUEST_MONEY_DETAILS"

    # Unsupported payment method

    else:
        return "INVALID_BANK_DETAILS"

    return "VALID" if valid else "INVALID_BANK_DETAILS"


# ============================================================
# STEP 3 - Assess financial proposal and approval matrix
# ============================================================

def assess_proposal(
    event,
    payout,
    *,
    intermediary,
    escalation,
    extraordinary_reduction,
    **payout_facts
) -> dict:

    outcome = event.get("outcome")
    reason = event.get("reason")

    # --------------------------------------------------------
    # 1. Require verified approval evidence
    # --------------------------------------------------------

    if any(
        type(value) is not bool
        for value in (
            intermediary,
            escalation,
            extraordinary_reduction
        )
    ):
        raise ValueError("Approval evidence incomplete")

    # --------------------------------------------------------
    # 2. Validate primary reason against project schema
    # --------------------------------------------------------

    if reason not in get_args(Reason):
        raise ValueError("Invalid primary reason")

    # --------------------------------------------------------
    # 3. Validate outcome
    # --------------------------------------------------------

    payable = outcome in ("PAY", "CARE_ONLY")

    if not payable and outcome not in ("DENY", "NEED_INFO"):
        raise ValueError("Unresolved outcome")

    # --------------------------------------------------------
    # 4. Enforce policy sequence
    # --------------------------------------------------------

    expected_step = (
        "CHECK_PAYOUT"
        if payable
        else "CHECK_APPROVAL"
    )

    if event.get("next_step") != expected_step:
        raise ValueError("Unexpected policy step")

    # --------------------------------------------------------
    # 5. Verify financial amounts
    # --------------------------------------------------------

    comp = _amount(
        event.get(
            "compensation_eur",
            None if payable else 0
        )
    )

    care = _amount(
        event.get(
            "care_eur",
            None if payable else 0
        )
    )

    total = comp + care

    if (
        (comp > 0) != (outcome == "PAY")
        or (total > 0) != payable
    ):
        raise ValueError("Inconsistent amounts")

    if (
        "total_payout_eur" in event
        and _amount(event["total_payout_eur"]) != total
    ):
        raise ValueError("Total mismatch")

    # --------------------------------------------------------
    # 6. Preserve extraordinary circumstances evidence
    # --------------------------------------------------------

    flag = event.get("a2_required", False)

    if type(flag) is not bool:
        raise ValueError("Unresolved A2")

    a2 = (
        flag
        or extraordinary_reduction
        or reason.startswith("EXTRAORDINARY_")
    )

    # --------------------------------------------------------
    # 7. Validate payout only for payable claims
    # --------------------------------------------------------

    if payable:

        status = validate_payout(
            payout,
            intermediary=intermediary,
            **payout_facts
        )

        if status == "INVALID_BANK_DETAILS":

            outcome = "NEED_INFO"
            reason = "INVALID_BANK_DETAILS"

            comp = Decimal("0.00")
            care = Decimal("0.00")
            total = Decimal("0.00")

        elif status != "VALID":

            return {
                "next_step": status,
                "outcome": None
            }

    # --------------------------------------------------------
    # 8. Evaluate approval matrix
    # --------------------------------------------------------

    rules = []

    # A1 - Total payout threshold

    if total >= Decimal("600.00"):
        rules.append("A1")

    # A2 - Extraordinary circumstances

    if a2:
        rules.append("A2")

    # A3 - Intermediary

    if intermediary:
        rules.append("A3")

    # A4 - Legal or media escalation

    if escalation:
        rules.append("A4")

    # --------------------------------------------------------
    # 9. Return sanitized routing information
    # --------------------------------------------------------

    return {
        "outcome": outcome,
        "reason": reason,
        "compensation_eur": f"{comp:.2f}",
        "care_eur": f"{care:.2f}",
        "total_payout_eur": f"{total:.2f}",
        "approval_rules": rules,

        "approval_status": (
            "PENDING"
            if rules
            else "NOT_REQUIRED"
        ),

        "next_step": (
            "REVIEW_DECISION"
            if rules
            else "PREPARE_DECISION"
        )
    }