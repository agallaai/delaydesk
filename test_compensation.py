import json

from starter.policy import (
    get_compensation_band,
    calculate_delay_compensation,
    calculate_rerouting_compensation,
    calculate_claim_compensation
)


def passed(number, actual, expected):

    assert actual == expected, (
        number,
        actual,
        expected
    )

    print(
        f"TEST {number} PASSED",
        actual
    )


print("\nTESTING COMPENSATION ENGINE")

# ============================================================
# Reusable synthetic eligible delay
# ============================================================

base = {

    "next_step": "CALCULATE_COMPENSATION",

    "outcome": None,

    "extraordinary": False,

    "arrival_delay_minutes": 210
}


def claim(**changes):

    args = {

        "event": base,

        "event_type": "DELAY",

        "distance_km": 5546.2,

        "within_region": False,

        "eligible_pax": [1, 2]
    }

    return calculate_claim_compensation(
        **{
            **args,
            **changes
        }
    )
# ============================================================
# TESTS 236-240 - Distance boundaries
# ============================================================

band_cases = [

    (1500, False, 250),

    (1500.001, False, 400),

    (3500, False, 400),

    (3500.001, False, 600),

    (4000, True, 400)
]


for number, (
    km,
    region,
    expected
) in enumerate(
    band_cases,
    start=236
):

    result = get_compensation_band(
        km,
        region
    )

    passed(
        number,
        result,
        expected
    )

# ============================================================
# TEST 241 - Two passengers with long-haul reduction
# ============================================================

result = claim()

print("\nLong-haul compensation result")

print(
    json.dumps(
        result,
        indent=4
    )
)

passed(
    241,
    result["compensation_eur"],
    "600.00"
)


# ============================================================
# TEST 242 - Reduction reason
# ============================================================

passed(
    242,
    result["reason"],
    "REDUCED_50_LONGHAUL_3_4H"
)


def delayed(minutes):

    return claim(

        event={
            **base,
            "arrival_delay_minutes": minutes
        }
    )


# ============================================================
# TEST 243 - Exactly 180 minutes
# ============================================================

passed(
    243,
    delayed(180)["next_step"],
    "ASK_OFFICER"
)


# ============================================================
# TEST 244 - Just below four hours
# ============================================================

passed(
    244,
    delayed(239.99)["per_passenger_eur"],
    "300.00"
)


# ============================================================
# TEST 245 - Exactly four hours
# ============================================================

passed(
    245,
    delayed(240)["per_passenger_eur"],
    "600.00"
)

# ============================================================
# TESTS 246-251 - Replacement arrival boundaries
# ============================================================

rerouting_cases = [

    (250, 120, 125),

    (250, 121, 250),

    (400, 180, 200),

    (400, 181, 400),

    (600, 240, 300),

    (600, 241, 600)
]


for number, (
    band,
    minutes,
    expected
) in enumerate(
    rerouting_cases,
    start=246
):

    amount, reason = (
        calculate_rerouting_compensation(

            band=band,

            event_type="CANCELLATION",

            rerouted=True,

            minutes=minutes
        )
    )

    passed(
        number,
        amount,
        expected
    )

 # ============================================================
# TEST 252 - Cancellation without rerouting
# ============================================================

result = claim(
    event_type="CANCELLATION",
    rerouted=False
)

passed(
    252,
    result["compensation_eur"],
    "1200.00"
)


# ============================================================
# TEST 253 - Involuntary denied boarding
# ============================================================

result = claim(

    event={
        "next_step": "CALCULATE_DENIED_BOARDING",
        "outcome": None
    },

    event_type="DENIED_BOARDING",

    rerouted=True,

    replacement_minutes=120,

    distance_km=900
)

passed(
    253,
    result["compensation_eur"],
    "250.00"
)


# ============================================================
# TEST 254 - Preserve unresolved evidence
# ============================================================

result = claim(

    event={
        "next_step": "VERIFY_CAUSE"
    }
)

passed(
    254,
    result,
    {"next_step": "VERIFY_CAUSE"}
)

# ============================================================
# TESTS 255-258 - Financial validation
# ============================================================

invalid_cases = [

    # Duplicate passenger numbers
    {
        "eligible_pax": [1, 1]
    },

    # Unknown geographical classification
    {
        "within_region": None
    },

    # Missing replacement arrival delay
    {
        "event_type": "CANCELLATION",
        "rerouted": True
    },

    # Invalid numeric distance
    {
        "distance_km": float("nan")
    }
]


for number, changes in enumerate(
    invalid_cases,
    start=255
):

    try:

        claim(**changes)

    except ValueError as error:

        print(
            f"TEST {number} PASSED",
            error
        )

    else:

        raise AssertionError(
            f"TEST {number} should reject invalid input"
        )


print("\nCOMPENSATION TESTS FINISHED")