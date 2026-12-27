from starter.gate import assess_proposal


print("\nTESTING PAYOUT AND APPROVAL MATRIX")


# ============================================================
# Test fixtures
# ============================================================

bank = {
    "method": "SEPA",
    "iban": "AT611904300234573201"
}


pay = {
    "next_step": "CHECK_PAYOUT",
    "outcome": "PAY",
    "reason": "ELIGIBLE_DELAY",
    "compensation_eur": "500.00",
    "care_eur": "99.99"
}


deny = {
    "next_step": "CHECK_APPROVAL",
    "outcome": "DENY",
    "reason": "STAFF_TICKET"
}


# ============================================================
# Test helpers
# ============================================================

def assess(event=pay, payout=bank, **facts):

    # These defaults represent verified test fixtures only.

    defaults = {
        "intermediary": False,
        "escalation": False,
        "extraordinary_reduction": False
    }

    return assess_proposal(
        event,
        payout,
        **{**defaults, **facts}
    )


def check(number, actual, expected):

    assert actual == expected, (
        number,
        actual,
        expected
    )

    print(f"TEST {number} PASSED", actual)


# ============================================================
# TEST 281 - Below approval threshold
# ============================================================

check(
    281,
    assess()["approval_rules"],
    []
)


# ============================================================
# TEST 282 - Exactly EUR 600
# ============================================================

check(
    282,
    assess(
        dict(pay, care_eur=100)
    )["approval_rules"],
    ["A1"]
)


# ============================================================
# TEST 283 - Extraordinary refusal
# ============================================================

check(
    283,
    assess(
        dict(
            deny,
            reason="EXTRAORDINARY_WEATHER"
        )
    )["approval_rules"],
    ["A2"]
)


# ============================================================
# TEST 284 - Intermediary
# ============================================================

check(
    284,
    assess(
        deny,
        intermediary=True
    )["approval_rules"],
    ["A3"]
)


# ============================================================
# TEST 285 - Legal escalation
# ============================================================

check(
    285,
    assess(
        deny,
        escalation=True
    )["approval_rules"],
    ["A4"]
)


# ============================================================
# TEST 286 - Multiple approval rules
# ============================================================

check(
    286,
    assess(
        dict(pay, care_eur=100),
        intermediary=True,
        poa_valid=True,
        client_account=True,
        escalation=True
    )["approval_rules"],
    ["A1", "A3", "A4"]
)


# ============================================================
# TEST 287 - Invalid IBAN
# ============================================================

bad = assess(
    payout=dict(
        bank,
        iban="AT611904300234573202"
    )
)

check(
    287,
    (
        bad["outcome"],
        bad["reason"],
        bad["total_payout_eur"]
    ),
    (
        "NEED_INFO",
        "INVALID_BANK_DETAILS",
        "0.00"
    )
)


# ============================================================
# TEST 288 - Valid SWIFT format
# ============================================================

swift = {
    "method": "SWIFT",
    "bic": "ABCDUS33",
    "account_number": "12345"
}

check(
    288,
    assess(payout=swift)["outcome"],
    "PAY"
)


# ============================================================
# TEST 289 - Missing SWIFT BIC
# ============================================================

check(
    289,
    assess(
        payout=dict(swift, bic="")
    )["outcome"],
    "NEED_INFO"
)


# ============================================================
# TEST 290 - Voucher without consent
# ============================================================

check(
    290,
    assess(
        payout={"method": "VOUCHER"}
    )["next_step"],
    "REQUEST_MONEY_DETAILS"
)


# ============================================================
# TEST 291 - Unverified intermediary account
# ============================================================

check(
    291,
    assess(
        intermediary=True
    )["next_step"],
    "VERIFY_AGENCY_ACCOUNT"
)


# ============================================================
# TEST 292 - Denial without bank details
# ============================================================

check(
    292,
    assess(deny, None)["reason"],
    "STAFF_TICKET"
)


# ============================================================
# TEST 293 - Standard long-haul reduction
# ============================================================

check(
    293,
    assess(
        dict(
            pay,
            reason="REDUCED_50_LONGHAUL_3_4H",
            compensation_eur=300,
            care_eur=0
        )
    )["approval_rules"],
    []
)


# ============================================================
# TESTS 294-296 - Invalid evidence and amounts
# ============================================================

invalid_cases = [
    lambda: assess(escalation=None),

    lambda: assess(
        dict(pay, total_payout_eur=1)
    ),

    lambda: assess(
        dict(pay, care_eur="NaN")
    )
]


for number, call in enumerate(invalid_cases, 294):

    try:
        call()

    except ValueError as exc:
        print(f"TEST {number} PASSED", exc)

    else:
        raise AssertionError(
            f"TEST {number} expected ValueError"
        )


# ============================================================
# TEST 297 - Preserve upstream A2 requirement
# ============================================================

check(
    297,
    assess(
        dict(pay, a2_required=True)
    )["approval_rules"],
    ["A2"]
)


# ============================================================
# TEST 298 - Previous care assessment integration
# ============================================================

result = assess(
    dict(
        pay,
        reason="ELIGIBLE_CANCELLATION",
        compensation_eur=250,
        care_eur=185,
        total_payout_eur=435
    )
)

check(
    298,
    result["next_step"],
    "PREPARE_DECISION"
)


import json

print("\nFINAL APPROVAL ASSESSMENT")

print(
    json.dumps(
        result,
        indent=4
    )
)

print("\nPAYOUT AND APPROVAL TESTS FINISHED")