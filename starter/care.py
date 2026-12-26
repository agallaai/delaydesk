"""Deterministic care reimbursement calculations."""

from datetime import timedelta

from decimal import (
    Decimal,
    InvalidOperation,
    ROUND_HALF_UP
)

from starter.policy import _utc

def _money(value) -> Decimal:
    """Convert a non-negative financial value to Decimal."""

    try:

        amount = Decimal(str(value))

    except InvalidOperation:

        raise ValueError(
            "Invalid amount"
        ) from None

    if (
        not amount.is_finite()
        or amount < 0
    ):

        raise ValueError(
            "Invalid amount"
        )

    return amount

def check_care_eligibility(
    event_type: str,
    flight: dict,
    band: int
) -> tuple[bool, int]:
    """Determine care eligibility and the applicable meal cap."""

    # Step 1: Cancellation and involuntary denied boarding
    if event_type in (
        "CANCELLATION",
        "DENIED_BOARDING"
    ):

        return True, 25

    # Step 2: Validate event and band
    if (
        event_type != "DELAY"
        or band not in (250, 400, 600)
    ):

        raise ValueError(
            "Verify event or distance band"
        )

    # Step 3: Calculate departure delay
    delay = (

        _utc(
            flight.get("off_block_utc")
        )

        - _utc(
            flight.get("sched_dep_utc")
        )
    )

    # Step 4: Retrieve applicable care threshold
    thresholds = {
        250: 2,
        400: 3,
        600: 4
    }

    threshold = thresholds[band]

    # Step 5: Determine eligibility
    eligible = (
        delay >= timedelta(hours=threshold)
    )

    # Step 6: Determine meal cap
    meal_cap = (
        25
        if delay >= timedelta(hours=4)
        else 12
    )

    return eligible, meal_cap

def convert_to_eur(
    amount,
    currency: str,
    month: str,
    lookup
) -> Decimal:
    """Convert a receipt amount using the flight month's rate."""

    # Step 1: Retrieve exchange rate
    result = lookup({
        "currency": currency,
        "month": month
    })

    # Step 2: Ensure exchange rate is available
    if result.get("found") is not True:

        raise ValueError(
            "FX rate unavailable"
        )

    # Step 3: Validate exchange rate
    rate = _money(
        result.get("units_per_eur")
    )

    if rate == 0:

        raise ValueError(
            "Invalid FX rate"
        )

    # Step 4: Convert to EUR without early rounding
    return _money(amount) / rate

def calculate_care(
    event_type: str,
    flight: dict,
    band: int,
    month: str,
    items: list[dict],
    lookup
) -> Decimal:
    """Calculate eligible care reimbursement.

    Inputs must contain reviewed receipt allocations.

    Apply meal limits per passenger, hotel limits per
    room-night and transport limits per eligible ride.
    """

    # ========================================================
    # Step 1: Determine care eligibility
    # ========================================================

    eligible, meal_cap = check_care_eligibility(
        event_type,
        flight,
        band
    )

    # ========================================================
    # Step 2: Define Handbook v5 caps
    # ========================================================

    caps = {
        "meal": meal_cap,
        "hotel": 160,
        "taxi": 50
    }

    groups = {}

    seen = set()

    # ========================================================
    # Step 3: Process reviewed expenses
    # ========================================================

    if eligible:

        for item in items:

            # Known missing or ineligible receipt
            if item.get("verified") is False:

                continue

            # Investigation is incomplete
            if item.get("verified") is not True:

                raise ValueError(
                    "Receipt review pending"
                )

            receipt = item.get("receipt")

            unit = item.get("unit")

            kind = item.get("type")

            # Validate receipt allocation
            if (
                not receipt
                or not unit
                or kind not in caps
            ):

                raise ValueError(
                    "Verify receipt and allocation"
                )

            # =================================================
            # Step 4: Prevent duplicate receipt allocations
            # =================================================

            key = (
                receipt,
                kind,
                unit
            )

            if key in seen:

                raise ValueError(
                    "Duplicate receipt allocation"
                )

            seen.add(key)

            # =================================================
            # Step 5: Convert expense into EUR
            # =================================================

            eur = convert_to_eur(
                item["eligible_amount"],
                item["currency"],
                month,
                lookup
            )

            # =================================================
            # Step 6: Group by expense type and unit
            # =================================================

            group = (
                kind,
                unit
            )

            groups[group] = (
                groups.get(
                    group,
                    Decimal(0)
                )
                + eur
            )

    # ========================================================
    # Step 7: Apply caps after grouping
    # ========================================================

    total = sum(

        (
            min(
                amount,
                Decimal(caps[kind])
            )

            for (kind, unit), amount
            in groups.items()
        ),

        Decimal(0)
    )

    # ========================================================
    # Step 8: Round final reimbursement
    # ========================================================

    return total.quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

def calculate_total_payout(
    event: dict,
    care
) -> dict:
    """Combine compensation and care into a proposed outcome.

    This function does not authorize payment.
    """

    # Step 1: Preserve unresolved policy routing
    if event.get("next_step") != "CHECK_CARE":

        return event.copy()

    # Step 2: Validate prior decision
    if (
        event.get("outcome") is not None
        or not event.get("reason")
    ):

        raise ValueError(
            "Verify prior decision"
        )

    # Step 3: Retrieve financial values
    comp = _money(
        event.get(
            "compensation_eur",
            "0.00"
        )
    )

    care = _money(care)

    # Step 4: Calculate total payout
    total = comp + care

    # Step 5: Determine proposed outcome
    if comp > 0:

        outcome = "PAY"

    elif care > 0:

        outcome = "CARE_ONLY"

    else:

        outcome = "DENY"

    # Step 6: Return updated financial assessment
    return {

        **event,

        "compensation_eur": f"{comp:.2f}",

        "care_eur": f"{care:.2f}",

        "total_payout_eur": f"{total:.2f}",

        "a1_required": total >= 600,

        "outcome": outcome,

        "next_step": (
            "CHECK_PAYOUT"
            if total
            else "CHECK_APPROVAL"
        )
    }