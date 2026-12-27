import json
import re

from decimal import Decimal

from datetime import (
    datetime,
    timezone,
    timedelta
)

from starter.care import (
    check_care_eligibility,
    convert_to_eur,
    calculate_care,
    calculate_total_payout
)

from starter.tools import (
    fx_rate,
    INBOX,
    ATTACH
)

from starter.privacy import (
    load_private_claim,
    build_safe_tools
)


def check(number, actual, expected):

    assert actual == expected, (
        number,
        actual,
        expected
    )

    print(
        f"TEST {number} PASSED",
        actual
    )


# Synthetic Treasury rates
def lookup(query):

    return {
        "found": True,

        "units_per_eur": {
            "EUR": "1",
            "INR": "97.37"
        }[query["currency"]]
    }


# Create synthetic flight
def flight(minutes):

    dep = datetime(
        2026, 12, 1,
        10, 0,
        tzinfo=timezone.utc
    )

    return {

        "sched_dep_utc": dep.isoformat(),

        "off_block_utc": (
            dep + timedelta(minutes=minutes)
        ).isoformat()
    }


# Create synthetic reviewed expense
def item(
    kind,
    amount,
    unit="p1",
    rid="r1",
    currency="EUR"
):

    return {

        "type": kind,

        "eligible_amount": amount,

        "unit": unit,

        "receipt": rid,

        "verified": True,

        "currency": currency
    }


# Reusable care calculation
def care(
    items,
    m=120,
    band=250,
    kind="DELAY"
):

    return calculate_care(

        kind,
        flight(m),
        band,
        "2026-12",
        items,
        lookup
    )


print("\nTESTING CARE REIMBURSEMENT")

meal = [
    item("meal", 40)
]


threshold_cases = [

    (250, 119, 0),

    (250, 120, 12),

    (400, 179, 0),

    (400, 180, 12),

    (600, 239, 0),

    (600, 240, 25)
]


for number, (
    band,
    minutes,
    expected
) in enumerate(
    threshold_cases,
    start=259
):

    result = care(
        meal,
        minutes,
        band
    )

    check(
        number,
        result,
        expected
    )

# TEST 265 - Cancellation meal reimbursement

check(
    265,
    care(
        meal,
        0,
        kind="CANCELLATION"
    ),
    25
)


# TEST 266 - Involuntary denied boarding

check(
    266,
    care(
        meal,
        0,
        kind="DENIED_BOARDING"
    ),
    25
)


# TEST 267 - Multiple meals for one passenger

check(
    267,
    care([
        item("meal", 8),
        item("meal", 9, rid="r2")
    ]),
    12
)


# TEST 268 - Hotel cap

check(
    268,
    care([
        item(
            "hotel",
            200,
            "room1-night1"
        )
    ]),
    160
)


# TEST 269 - Separate taxi rides

check(
    269,
    care([
        item(
            "taxi",
            80,
            "ride1"
        ),
        item(
            "taxi",
            20,
            "ride2",
            "r2"
        )
    ]),
    70
)


# TEST 270 - Foreign currency conversion

check(
    270,
    care([
        item(
            "hotel",
            9737,
            "room1-night1",
            currency="INR"
        )
    ]),
    100
)


# TEST 271 - Missing receipt

check(
    271,
    care([
        {
            "verified": False
        }
    ]),
    0
)

event = {

    "next_step": "CHECK_CARE",

    "outcome": None,

    "reason": "DELAY_UNDER_3H"
}


# TEST 272 - No compensation or care

check(
    272,
    calculate_total_payout(
        event,
        0
    )["outcome"],
    "DENY"
)


# TEST 273 - Care reimbursement only

check(
    273,
    calculate_total_payout(
        event,
        12
    )["outcome"],
    "CARE_ONLY"
)


pay = {

    **event,

    "compensation_eur": "500.00",

    "reason": "ELIGIBLE_DELAY"
}


# TEST 274 - Exactly EUR 600 payout

check(
    274,
    calculate_total_payout(
        pay,
        100
    )["a1_required"],
    True
)


# TEST 275 - Compensation with care

check(
    275,
    calculate_total_payout(
        pay,
        99
    )["outcome"],
    "PAY"
)


# TEST 276 - Hotel, meal and taxi

check(
    276,
    care(
        [
            item(
                "hotel",
                128,
                "room1"
            ),
            item(
                "meal",
                22,
                rid="r2"
            ),
            item(
                "taxi",
                35,
                "ride1",
                "r3"
            )
        ],
        0,
        kind="CANCELLATION"
    ),
    185
)

# ============================================================
# TEST 277 - Real FX integration
# ============================================================

result = convert_to_eur(

    amount="9737",

    currency="INR",

    month="2026-12",

    lookup=fx_rate.invoke
)

check(
    277,
    result,
    Decimal("100.00")
)

# ============================================================
# TEST 278 - Real receipt verification
# ============================================================

claim_id = "CLM-26-10490"

raw = load_private_claim(
    claim_id,
    INBOX
)

assert raw.get("claim_id") == claim_id


safe_tools = build_safe_tools(
    claim_id,
    INBOX,
    ATTACH
)


tools = {

    current_tool.name: current_tool

    for current_tool in safe_tools
}


reviewed_items = []


units = {
    "hotel": "room1-night1",
    "meal": "pax1",
    "taxi": "ride1"
}


for expense in raw["expenses"]:

    filename = expense["receipt"]

    assert filename in raw["attachments"]

    index = raw["attachments"].index(
        filename
    )

    receipt = tools[
        "get_safe_attachment"
    ].invoke({
        "index": index
    })

    assert "error" not in receipt

    text = receipt["text"]

    # Identify the receipt's TOTAL line
    match = re.search(
        r"\bTOTAL\s+([A-Z]{3})\s+(\d+(?:\.\d{1,2})?)\b",
        text,
        re.IGNORECASE
    )

    assert match is not None, filename

    receipt_currency = match.group(1).upper()

    receipt_amount = Decimal(
        match.group(2)
    )

    claimed_amount = Decimal(
        str(expense["amount"])
    )

    assert receipt_currency == expense["currency"]

    assert receipt_amount == claimed_amount

    kind = expense["type"]

    reviewed_items.append({

        "type": kind,

        "eligible_amount": str(receipt_amount),

        "currency": receipt_currency,

        "receipt": filename,

        "unit": units[kind],

        "verified": True
    })


check(
    278,
    len(reviewed_items),
    3
)

# ============================================================
# TEST 279 - Actual cancellation care calculation
# ============================================================

result = calculate_care(

    event_type="CANCELLATION",

    flight={},

    band=250,

    month="2026-12",

    items=reviewed_items,

    lookup=fx_rate.invoke
)


check(
    279,
    result,
    Decimal("185.00")
)

# ============================================================
# TEST 280 - Combined financial assessment
# ============================================================

synthetic_decision = {

    "next_step": "CHECK_CARE",

    "outcome": None,

    "reason": "ELIGIBLE_CANCELLATION",

    "compensation_eur": "250.00"
}


assessment = calculate_total_payout(
    synthetic_decision,
    result
)


print("\nFINAL FINANCIAL ASSESSMENT")


print(
    json.dumps(
        assessment,
        indent=4
    )
)


check(
    280,
    assessment["total_payout_eur"],
    "435.00"
)


print("\nCARE REIMBURSEMENT TESTS FINISHED")

