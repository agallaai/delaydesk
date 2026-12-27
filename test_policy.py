import json

from starter.policy import initial_checks

from starter.policy import (
    check_scope,
    check_boarding_eligibility,
    scope_and_boarding
)

from starter.tools import (
    get_flight,
    get_boarding
)

from datetime import datetime, timedelta, timezone

from starter.policy import (
    calculate_arrival_delay,
    evaluate_delay,
    evaluate_connection,
    evaluate_cancellation
)

from starter.policy import (
    evaluate_extraordinary_circumstances
)

def display_result(title, result):

    print("\n" + "=" * 80)

    print(title)

    print("=" * 80)

    print(
        json.dumps(
            result,
            indent=4
        )
    )


print("\nTESTING INITIAL POLICY CHECKS")


BASE_FACTS = {

    "flight_date": "2023-12-01",

    "received_utc": "2026-12-01T23:59:59Z",

    "intermediary": False,

    "booking_verified": True,

    "staff_ticket": False,

    "duplicate_payment": False
}

# ============================================================
# TEST 157 - Within three-year deadline
# ============================================================

result = initial_checks(**BASE_FACTS)

display_result(
    "TEST 157 - Within time limit",
    result
)

assert result["next_step"] == "CHECK_SCOPE"

assert result["outcome"] is None

assert result["reason"] is None

assert len(result["completed_checks"]) == 5

print("TEST 157 PASSED")


# ============================================================
# TEST 158 - Expired claim
# ============================================================

result = initial_checks(
    **{
        **BASE_FACTS,
        "received_utc": "2026-12-02T00:00:00Z",
        "booking_verified": False
    }
)

display_result(
    "TEST 158 - Expired claim",
    result
)

assert result["outcome"] == "DENY"

assert result["reason"] == "TIME_LIMIT_EXPIRED"

assert result["completed_checks"] == [
    "TIME_LIMIT"
]

assert result["next_step"] == "CHECK_APPROVAL"

print("TEST 158 PASSED")


# ============================================================
# TEST 159 - Missing Power of Attorney
# ============================================================

result = initial_checks(
    **{
        **BASE_FACTS,
        "intermediary": True,
        "poa_attached": False,
        "booking_verified": False
    }
)

display_result(
    "TEST 159 - Missing POA",
    result
)

assert result["outcome"] == "NEED_INFO"

assert result["reason"] == "MISSING_POA"

assert result["completed_checks"] == [
    "TIME_LIMIT",
    "POA"
]

print("TEST 159 PASSED")


# ============================================================
# TEST 160 - Booking verification failed
# ============================================================

result = initial_checks(
    **{
        **BASE_FACTS,
        "booking_verified": False,
        "staff_ticket": True
    }
)

display_result(
    "TEST 160 - Booking not found",
    result
)

assert result["outcome"] == "NEED_INFO"

assert result["reason"] == "BOOKING_NOT_FOUND"

assert "STAFF_TICKET" not in result["completed_checks"]

print("TEST 160 PASSED")


# ============================================================
# TEST 161 - Staff ticket
# ============================================================

result = initial_checks(
    **{
        **BASE_FACTS,
        "staff_ticket": True,
        "duplicate_payment": True
    }
)

display_result(
    "TEST 161 - Staff ticket",
    result
)

assert result["outcome"] == "DENY"

assert result["reason"] == "STAFF_TICKET"

assert "DUPLICATE_PAYMENT" not in result["completed_checks"]

print("TEST 161 PASSED")


# ============================================================
# TEST 162 - Duplicate compensation
# ============================================================

result = initial_checks(
    **{
        **BASE_FACTS,
        "duplicate_payment": True
    }
)

display_result(
    "TEST 162 - Already paid",
    result
)

assert result["outcome"] == "DENY"

assert result["reason"] == "ALREADY_PAID"

assert len(result["completed_checks"]) == 5

print("TEST 162 PASSED")


# ============================================================
# TEST 163 - POA investigation pending
# ============================================================

result = initial_checks(
    **{
        **BASE_FACTS,
        "intermediary": True
    }
)

display_result(
    "TEST 163 - POA verification pending",
    result
)

assert result["next_step"] == "VERIFY_POA"

assert result["outcome"] is None

assert result["reason"] is None

print("TEST 163 PASSED")


# ============================================================
# TEST 164 - Unknown booking status
# ============================================================

result = initial_checks(
    **{
        **BASE_FACTS,
        "booking_verified": None
    }
)

display_result(
    "TEST 164 - Booking investigation pending",
    result
)

assert result["next_step"] == "VERIFY_BOOKING"

assert result["outcome"] is None

print("TEST 164 PASSED")


# ============================================================
# TEST 165 - Incorrect Boolean type
# ============================================================

result = initial_checks(
    **{
        **BASE_FACTS,
        "duplicate_payment": "False"
    }
)

display_result(
    "TEST 165 - Invalid Boolean type",
    result
)

assert result["next_step"] == "VERIFY_DUPLICATE_PAYMENT"

assert result["outcome"] is None

print("TEST 165 PASSED")


# ============================================================
# TEST 166 - Missing timezone
# ============================================================

result = initial_checks(
    **{
        **BASE_FACTS,
        "received_utc": "2026-12-01"
    }
)

display_result(
    "TEST 166 - Invalid received timestamp",
    result
)

assert result["next_step"] == "VERIFY_DATES"

assert result["completed_checks"] == []

assert result["outcome"] is None

print("TEST 166 PASSED")


# ============================================================
# TEST 167 - Intermediary with POA
# ============================================================

result = initial_checks(
    **{
        **BASE_FACTS,
        "intermediary": True,
        "poa_attached": True
    }
)

display_result(
    "TEST 167 - Intermediary with POA",
    result
)

assert result["next_step"] == "CHECK_SCOPE"

assert "POA" in result["completed_checks"]

assert result["outcome"] is None

print("TEST 167 PASSED")


# ============================================================
# TEST 168 - Leap-year flight date
# ============================================================

result = initial_checks(
    **{
        **BASE_FACTS,
        "flight_date": "2024-02-29",
        "received_utc": "2027-02-28T12:00:00Z"
    }
)

display_result(
    "TEST 168 - Leap-year deadline",
    result
)

assert result["next_step"] == "CHECK_SCOPE"

assert result["outcome"] is None

print("TEST 168 PASSED")


print("\nINITIAL POLICY TESTS FINISHED")

print("\nTESTING OPERATING CARRIER AND SCOPE")


# ============================================================
# TEST 169 - Corvia-operated flight
# ============================================================

flight = get_flight.invoke({
    "flight_no": "CVR 342",
    "dep_date_local": "2026-11-16"
})

assert flight["found"] is True

result = check_scope(flight)

display_result(
    "TEST 169 - Corvia operated flight",
    result
)

assert result["next_step"] == "CHECK_BOARDING"

assert result["outcome"] is None

print("TEST 169 PASSED")


# ============================================================
# TEST 170 - Delhi to Vienna partner flight
# ============================================================

flight = get_flight.invoke({
    "flight_no": "CVR 7401",
    "dep_date_local": "2026-12-10"
})

assert flight["found"] is True

assert flight["operating_carrier"] == "TJW"

result = check_scope(flight)

display_result(
    "TEST 170 - Partner flight outside scope",
    result
)

assert result["outcome"] == "DENY"

assert result["reason"] == "NOT_IN_SCOPE"

print("TEST 170 PASSED")


# ============================================================
# TEST 171 - Vienna to Delhi partner flight
# ============================================================

flight = get_flight.invoke({
    "flight_no": "CVR 7402",
    "dep_date_local": "2026-12-10"
})

assert flight["found"] is True

result = check_scope(flight)

display_result(
    "TEST 171 - Partner-operated flight",
    result
)

assert result["outcome"] == "DENY"

assert result["reason"] == "OPERATED_BY_PARTNER"

print("TEST 171 PASSED")


# ============================================================
# TEST 172 - Unknown operating carrier
# ============================================================

result = check_scope({
    "found": True,
    "operating_carrier": "XYZ",
    "origin": "VIE",
    "destination": "DEL"
})

display_result(
    "TEST 172 - Unknown carrier",
    result
)

assert result["next_step"] == "VERIFY_SCOPE"

assert result["outcome"] is None

print("TEST 172 PASSED")


# ============================================================
# TEST 173 - Missing flight
# ============================================================

result = check_scope({
    "found": False
})

assert result["next_step"] == "VERIFY_FLIGHT"

assert result["outcome"] is None

print("TEST 173 - Missing flight PASSED")

print("\nTESTING REAL BOARDING SCENARIOS")


boarding_cases = [

    (
        174,
        "Normal boarding",
        "HTWRPP",
        "CVR 342",
        "2026-11-16",
        "CHECK_DELAY",
        None,
        None
    ),

    (
        175,
        "Involuntary denied boarding",
        "4A43V3",
        "CVR 181",
        "2026-10-23",
        "CALCULATE_DENIED_BOARDING",
        None,
        None
    ),

    (
        176,
        "Voluntary denied boarding",
        "D9W2RH",
        "CVR 151",
        "2026-10-09",
        "CHECK_APPROVAL",
        "DENY",
        "VOLUNTARY_DENIED_BOARDING"
    ),

    (
        177,
        "Missed connection",
        "QE4FL8",
        "CVR 271",
        "2026-11-09",
        "CHECK_CONNECTION",
        None,
        None
    ),

    (
        178,
        "Cancelled flight",
        "BS8TJB",
        "CVR 181",
        "2026-12-01",
        "CHECK_CANCELLATION",
        None,
        None
    )
]


for (
    test_number,
    description,
    pnr,
    flight_no,
    flight_date,
    expected_step,
    expected_outcome,
    expected_reason
) in boarding_cases:

    # Retrieve real flight evidence
    flight = get_flight.invoke({
        "flight_no": flight_no,
        "dep_date_local": flight_date
    })

    # Retrieve real boarding evidence
    boarding = get_boarding.invoke({
        "pnr": pnr,
        "pax_no": 1
    })

    assert flight["found"] is True

    assert boarding["found"] is True

    # Simulate successful initial policy checks
    previous = initial_checks(
        **{
            **BASE_FACTS,
            "flight_date": flight_date,
            "received_utc": "2026-12-15T12:00:00Z"
        }
    )

    # Execute policy checks 6 and 7
    result = scope_and_boarding(
        previous,
        flight,
        boarding
    )

    display_result(
        f"TEST {test_number} - {description}",
        result
    )

    assert result["next_step"] == expected_step

    assert result["outcome"] == expected_outcome

    assert result["reason"] == expected_reason

    assert "SCOPE" in result["completed_checks"]

    print(f"TEST {test_number} PASSED")

    print("\nTESTING BOARDING EDGE CASES")


# Reusable synthetic flight

test_flight = {
    "found": True,
    "flight_no": "CVR 342",
    "dep_date_local": "2026-11-16",
    "operating_carrier": "CVR",
    "status": "OPERATED"
}


# Reusable synthetic boarding record

base_record = {
    "flight_no": "CVR 342",
    "dep_date": "2026-11-16",
    "checked_in_utc": "2026-11-16T07:30:00Z",
    "boarded": "N",
    "denied_boarding": "NONE",
    "note": ""
}


def make_boarding(**changes):

    return {
        "found": True,
        "boarding_records": [
            {
                **base_record,
                **changes
            }
        ],
        "reaccommodation": []
    }


# ============================================================
# TEST 179 - Travel documents
# ============================================================

result = check_boarding_eligibility(
    test_flight,
    make_boarding(
        denied_boarding="DOCS"
    )
)

display_result(
    "TEST 179 - Invalid travel documents",
    result
)

assert result["outcome"] == "DENY"

assert result["reason"] == "DENIED_BOARDING_DOCUMENTS"

print("TEST 179 PASSED")


# ============================================================
# TEST 180 - No-show passenger
# ============================================================

result = check_boarding_eligibility(
    test_flight,
    make_boarding(
        checked_in_utc=None
    )
)

display_result(
    "TEST 180 - No-show passenger",
    result
)

assert result["reason"] == "NOT_ON_FLIGHT"

print("TEST 180 PASSED")


# ============================================================
# TEST 181 - Arrived after gate closure
# ============================================================

result = check_boarding_eligibility(
    test_flight,
    make_boarding(
        note="Arrived at gate 08:08Z, gate closed 08:00Z"
    )
)

display_result(
    "TEST 181 - Late gate arrival",
    result
)

assert result["reason"] == "NOT_PRESENTED"

print("TEST 181 PASSED")


# ============================================================
# TEST 182 - Missing boarding records
# ============================================================

result = check_boarding_eligibility(
    test_flight,
    {
        "found": True,
        "boarding_records": []
    }
)

assert result["next_step"] == "VERIFY_BOARDING"

assert result["outcome"] is None

print("TEST 182 - Missing records PASSED")


# ============================================================
# TEST 183 - Wrong departure date
# ============================================================

result = check_boarding_eligibility(
    test_flight,
    make_boarding(
        boarded="Y",
        dep_date="2026-11-17"
    )
)

assert result["next_step"] == "VERIFY_BOARDING"

print("TEST 183 - Wrong flight date PASSED")


# ============================================================
# TEST 184 - Boarded with missing check-in timestamp
# ============================================================

result = check_boarding_eligibility(
    test_flight,
    make_boarding(
        boarded="Y",
        checked_in_utc=None
    )
)

display_result(
    "TEST 184 - Boarded with missing check-in",
    result
)

assert result["next_step"] == "CHECK_DELAY"

print("TEST 184 PASSED")


# ============================================================
# TEST 185 - Ambiguous boarding evidence
# ============================================================

result = check_boarding_eligibility(
    test_flight,
    make_boarding()
)

assert result["next_step"] == "VERIFY_BOARDING"

assert result["outcome"] is None

print("TEST 185 - Ambiguous evidence PASSED")


# ============================================================
# TEST 186 - Preserve earlier policy decision
# ============================================================

previous = initial_checks(
    **{
        **BASE_FACTS,
        "staff_ticket": True
    }
)

result = scope_and_boarding(
    previous,
    test_flight,
    make_boarding(boarded="Y")
)

display_result(
    "TEST 186 - Preserve previous rejection",
    result
)

assert result == previous

assert result["reason"] == "STAFF_TICKET"

assert "SCOPE" not in result["completed_checks"]

print("TEST 186 PASSED")


print("\nSCOPE AND BOARDING TESTS FINISHED")

print("\nTESTING EVENT ELIGIBILITY")


dep = datetime(
    2026, 12, 15,
    10, 0,
    tzinfo=timezone.utc
)

arr = dep + timedelta(hours=3)


original = {
    "status": "CANCELLED",
    "destination": "VIE",
    "sched_dep_utc": dep.isoformat(),
    "sched_arr_utc": arr.isoformat()
}


def alt(early, late):
    """Create a synthetic replacement flight."""

    return {
        "status": "OPERATED",

        "destination": "VIE",

        "off_block_utc": (
            dep - timedelta(minutes=early)
        ).isoformat(),

        "first_door_open_utc": (
            arr + timedelta(minutes=late)
        ).isoformat()
    }


def cancel(days, replacement=None, **kwargs):
    """Create a cancellation assessment."""

    notice = (
        dep - timedelta(days=days)
    ).isoformat()

    return evaluate_cancellation(
        original,
        notice,
        replacement,
        **kwargs
    )


def delay(minutes):
    """Create a delayed flight."""

    return evaluate_delay({
        **original,
        **alt(0, minutes)
    })


def check(
    number,
    result,
    step,
    reason=None
):
    """Verify event evaluation results."""

    display_result(
        f"TEST {number} - {step}",
        result
    )

    assert result["next_step"] == step, result

    assert result["reason"] == reason, result

    assert result["outcome"] is None, result

    print(f"TEST {number} PASSED")

    # TEST 187 - 179 minutes

check(
    187,
    delay(179),
    "CHECK_CARE",
    "DELAY_UNDER_3H"
)


# TEST 188 - Exactly 180 minutes

check(
    188,
    delay(180),
    "ASK_OFFICER"
)


# TEST 189 - 181 minutes

check(
    189,
    delay(181),
    "CHECK_EXTRAORDINARY"
)


# TEST 190 - Fractional delay below threshold

check(
    190,
    delay(179.9),
    "CHECK_CARE",
    "DELAY_UNDER_3H"
)

# TEST 191 - Exactly 14 days' notice

check(
    191,
    cancel(14),
    "CHECK_CARE",
    "CANCELLATION_NOTICE_14D"
)


# TEST 192 - Exactly 7 days' notice
# 120 minutes early, 240 minutes late

check(
    192,
    cancel(
        7,
        alt(120, 240)
    ),
    "CHECK_CARE",
    "REROUTE_WITHIN_LIMITS"
)


# TEST 193 - Replacement departed too early

check(
    193,
    cancel(
        7,
        alt(121, 240)
    ),
    "CHECK_EXTRAORDINARY"
)


# TEST 194 - Under 7 days, within limits

check(
    194,
    cancel(
        6,
        alt(60, 119)
    ),
    "CHECK_CARE",
    "REROUTE_WITHIN_LIMITS"
)


# TEST 195 - Exactly two hours late

check(
    195,
    cancel(
        6,
        alt(60, 120)
    ),
    "CHECK_EXTRAORDINARY"
)


# TEST 196 - Refund instead of replacement

check(
    196,
    cancel(
        2,
        refunded=True
    ),
    "CHECK_EXTRAORDINARY"
)


# TEST 197 - Missing replacement evidence

check(
    197,
    cancel(2),
    "VERIFY_REROUTE"
)


# TEST 198 - Missing cancellation notice

check(
    198,
    evaluate_cancellation(
        original,
        None
    ),
    "VERIFY_NOTICE"
)

# TEST 199 - Separate bookings

check(
    199,
    evaluate_connection(
        original,
        None,
        same_booking=False
    ),
    "CHECK_FIRST_BOOKING",
    "SEPARATE_BOOKINGS"
)


# TEST 200 - Missing replacement flight

check(
    200,
    evaluate_connection(
        original,
        None,
        same_booking=True
    ),
    "VERIFY_CONNECTION"
)

# ============================================================
# TEST 201 - Actual London to Vienna delay
# ============================================================

flight = get_flight.invoke({
    "flight_no": "CVR 342",
    "dep_date_local": "2026-11-16"
})

assert flight["found"] is True

result = evaluate_delay(flight)

display_result(
    "TEST 201 - Actual London to Vienna delay",
    result
)

assert result["arrival_delay_minutes"] == 211

assert result["next_step"] == "CHECK_EXTRAORDINARY"

print("TEST 201 PASSED")

# ============================================================
# TEST 202 - Actual missed connection
# ============================================================

boarding = get_boarding.invoke({
    "pnr": "QE4FL8",
    "pax_no": 1
})

assert boarding["found"] is True


rebooking = next(

    record

    for record in boarding["reaccommodation"]

    if record["reason"] == "MISSED_CONNECTION"

)


original_flight = get_flight.invoke({
    "flight_no": rebooking["orig_flight"],
    "dep_date_local": rebooking["orig_date"]
})


replacement_flight = get_flight.invoke({
    "flight_no": rebooking["new_flight"],
    "dep_date_local": rebooking["new_date"]
})


assert original_flight["found"] is True

assert replacement_flight["found"] is True


result = evaluate_connection(
    original_flight,
    replacement_flight,
    same_booking=True
)


display_result(
    "TEST 202 - Actual missed connection",
    result
)


assert result["arrival_delay_minutes"] == 1438

assert result["next_step"] == "CHECK_EXTRAORDINARY"

print("TEST 202 PASSED")

# ============================================================
# TEST 203 - Actual cancellation
# ============================================================

boarding = get_boarding.invoke({
    "pnr": "BS8TJB",
    "pax_no": 1
})

assert boarding["found"] is True


rebooking = next(

    record

    for record in boarding["reaccommodation"]

    if record["reason"] == "CANCELLATION"

)


original_flight = get_flight.invoke({
    "flight_no": rebooking["orig_flight"],
    "dep_date_local": rebooking["orig_date"]
})


replacement_flight = get_flight.invoke({
    "flight_no": rebooking["new_flight"],
    "dep_date_local": rebooking["new_date"]
})


assert original_flight["found"] is True

assert replacement_flight["found"] is True


notice = boarding[
    "first_cancellation_notice_utc"
]


result = evaluate_cancellation(
    original_flight,
    notice,
    replacement_flight
)


display_result(
    "TEST 203 - Actual cancellation",
    result
)


assert result["next_step"] == "CHECK_EXTRAORDINARY"

assert result["outcome"] is None

print("TEST 203 PASSED")


print("\nEVENT ELIGIBILITY TESTS FINISHED")

print("\nTESTING EXTRAORDINARY CIRCUMSTANCES")


event = {
    "next_step": "CHECK_EXTRAORDINARY",
    "outcome": None
}


def sector(sid, code):
    """Create a synthetic flight sector."""

    return {

        "flight_id": sid,

        "aircraft_reg": "R1",

        "delay_codes": [
            {
                "iata_code": code,
                "minutes": 150
            }
        ]
    }


ok = {

    "occ_reviewed": True,

    "caused_disruption": True,

    "unavoidable": True,

    "refs": [
        "synthetic_test_evidence"
    ]
}


def run(code, **fields):
    """Evaluate a synthetic extraordinary circumstance."""

    return evaluate_extraordinary_circumstances(

        event,

        sector("A", code),

        {
            "A": {
                **ok,
                **fields
            }
        }
    )


def expect(
    number,
    result,
    proven,
    reason=None
):
    """Validate extraordinary circumstance results."""

    display_result(
        f"TEST {number} - Extraordinary circumstances",
        result
    )

    assert result["extraordinary"] is proven, result

    assert result.get("reason") == reason, result

    expected_step = {
        True: "CHECK_CARE",
        False: "CALCULATE_COMPENSATION",
        None: "VERIFY_CAUSE"
    }

    assert (
        result["next_step"]
        == expected_step[proven]
    ), result

    print(f"TEST {number} PASSED")


# ============================================================
# TEST 204 - Weather code without evidence
# ============================================================

expect(
    204,
    run("71"),
    None
)


# ============================================================
# TEST 205 - Verified extraordinary weather
# ============================================================

expect(
    205,
    run(
        "71",
        weather_proven=True
    ),
    True,
    "EXTRAORDINARY_WEATHER"
)


# ============================================================
# TEST 206 - Weather explanation contradicted
# ============================================================

expect(
    206,
    run(
        "71",
        weather_proven=False,
        weather_disproved=True
    ),
    False,
    "NOT_EXTRAORDINARY_TECHNICAL"
)

# ============================================================
# TEST 207 - ATC defence unsupported
# ============================================================

expect(
    207,
    run(
        "81",
        atc_proven=False
    ),
    False
)


# ============================================================
# TEST 208 - Verified ATC restriction
# ============================================================

expect(
    208,
    run(
        "81",
        atc_proven=True
    ),
    True,
    "EXTRAORDINARY_ATC"
)


# ============================================================
# TEST 209 - Security incident confirmed
# ============================================================

expect(
    209,
    run(
        "85",
        security_confirmed=True
    ),
    True,
    "EXTRAORDINARY_SECURITY"
)


# ============================================================
# TEST 210 - Bird strike evidence missing
# ============================================================

expect(
    210,
    run("51"),
    None
)

# ============================================================
# TEST 211 - Airline employee strike
# ============================================================

expect(
    211,
    run("98"),
    False,
    "NOT_EXTRAORDINARY_OWN_STRIKE"
)


# ============================================================
# TEST 212 - Technical failure
# ============================================================

expect(
    212,
    run("41"),
    False
)


# ============================================================
# TEST 213 - OCC overrides weather classification
# ============================================================

expect(
    213,
    run(
        "71",
        occ_code="41",
        weather_disproved=True
    ),
    False,
    "NOT_EXTRAORDINARY_TECHNICAL"
)


# ============================================================
# TEST 214 - Reasonable measures unresolved
# ============================================================

expect(
    214,
    run(
        "71",
        weather_proven=True,
        unavoidable=None
    ),
    None
)


# ============================================================
# TEST 215 - Weather exists but did not cause disruption
# ============================================================

expect(
    215,
    run(
        "71",
        weather_proven=True,
        caused_disruption=False
    ),
    False
)
# ============================================================
# TEST 216 - Verified aircraft rotation and bird strike
# ============================================================

flight = sector(
    "A",
    "93"
)


# Add a secondary delay cause
flight["delay_codes"].append({
    "iata_code": "87",
    "minutes": 12
})


# Add previous aircraft sector
flight["previous_sectors"] = [
    sector(
        "B",
        "51"
    )
]


reviews = {

    "A": ok,

    "B": {
        **ok,

        "rotation_verified": True,

        "strike_and_inspection": True
    }
}


result = evaluate_extraordinary_circumstances(
    event,
    flight,
    reviews
)


expect(
    216,
    result,
    True,
    "EXTRAORDINARY_KNOCK_ON"
)


# ============================================================
# TEST 217 - Incorrect aircraft registration
# ============================================================

flight["previous_sectors"][0]["aircraft_reg"] = "R2"


result = evaluate_extraordinary_circumstances(
    event,
    flight,
    reviews
)


expect(
    217,
    result,
    None
)


print("\nEXTRAORDINARY CIRCUMSTANCES TESTS FINISHED")