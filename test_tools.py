import json
import math
from decimal import Decimal

from starter.tools import (
    read_attachment,
    get_delay_causes,
    get_boarding,
    find_booking,
    get_flight,
    get_claim,
    check_atfm,
    get_metar,
    search_occ_log,
    search_policy,
    check_payment_history,
    great_circle_km,
    _haversine_km,
    _db,
    fx_rate,
    validate_iban
)
from datetime import datetime, timedelta, timezone


# Helper function to display results
def display_result(test_name, result):

    print("\n" + "=" * 80)
    print(test_name)
    print("=" * 80)

    print(
        json.dumps(
            result,
            indent=4,
            ensure_ascii=False
        )
    )


# ============================================================
# TOOL 1: READ ATTACHMENT
# ============================================================

print("\nTESTING READ_ATTACHMENT TOOL")


# Test 1: Valid attachment
result = read_attachment.invoke({
    "file_name": "CLM-26-10433_boarding_pass.txt"
})

display_result("TEST 1 - Valid attachment", result)


# Test 2: Missing attachment
result = read_attachment.invoke({
    "file_name": "missing_file.txt"
})

display_result("TEST 2 - Missing attachment", result)


# Test 3: Unsupported file extension
result = read_attachment.invoke({
    "file_name": "receipt.pdf"
})

display_result("TEST 3 - Unsupported file type", result)


# Test 4: Empty filename
result = read_attachment.invoke({
    "file_name": ""
})

display_result("TEST 4 - Empty filename", result)


# Test 5: Directory traversal protection
result = read_attachment.invoke({
    "file_name": "../sample.txt"
})

display_result("TEST 5 - Path validation", result)


# Test 6: Nested directory
result = read_attachment.invoke({
    "file_name": "folder/receipt.txt"
})

display_result("TEST 6 - Nested directory", result)


# ============================================================
# TOOL 2: GET DELAY CAUSES
# ============================================================

print("\nTESTING GET_DELAY_CAUSES TOOL")

con = _db("ops")

try:

    # Test 7: Retrieve a flight with delay codes
    flight = con.execute(
        """
        SELECT flight_id
        FROM delay_codes
        WHERE TRIM(iata_code) <> '93'
        ORDER BY minutes DESC
        LIMIT 1
        """
    ).fetchone()

    if flight:

        result = get_delay_causes.invoke({
            "flight_id": flight["flight_id"]
        })

        display_result(
            "TEST 7 - Flight with delay codes",
            result
        )


    # Test 8: Flight with delay code 93
    flight = con.execute(
        """
        SELECT flight_id
        FROM delay_codes
        WHERE TRIM(iata_code) = '93'
        ORDER BY minutes DESC
        LIMIT 1
        """
    ).fetchone()

    if flight:

        result = get_delay_causes.invoke({
            "flight_id": flight["flight_id"]
        })

        display_result(
            "TEST 8 - Aircraft rotation and code 93",
            result
        )

    else:
        print("No flights with delay code 93 found")


    # Test 9: Flight with multiple delay codes
    flight = con.execute(
        """
        SELECT flight_id, COUNT(*) AS total_codes
        FROM delay_codes
        GROUP BY flight_id
        HAVING COUNT(*) > 1
        ORDER BY total_codes DESC
        LIMIT 1
        """
    ).fetchone()

    if flight:

        result = get_delay_causes.invoke({
            "flight_id": flight["flight_id"]
        })

        display_result(
            "TEST 9 - Multiple delay codes",
            result
        )


    # Test 10: Flight without delay codes
    flight = con.execute(
        """
        SELECT f.flight_id
        FROM flights f
        LEFT JOIN delay_codes d
            ON f.flight_id = d.flight_id
        WHERE d.flight_id IS NULL
        LIMIT 1
        """
    ).fetchone()

    if flight:

        result = get_delay_causes.invoke({
            "flight_id": flight["flight_id"]
        })

        display_result(
            "TEST 10 - No delay codes",
            result
        )


    # Test 11: Invalid flight ID
    result = get_delay_causes.invoke({
        "flight_id": "INVALID_FLIGHT_999999"
    })

    display_result(
        "TEST 11 - Invalid flight ID",
        result
    )


    # Test 12: Empty flight ID
    result = get_delay_causes.invoke({
        "flight_id": ""
    })

    display_result(
        "TEST 12 - Empty flight ID",
        result
    )


finally:

    con.close()

print("\nALL TESTS FINISHED")

print("\nTESTING GET_BOARDING TOOL")


# ============================================================
# TEST 13: Retrieve the actual booking
# ============================================================

booking = find_booking.invoke({
    "pnr": "HTWRPP"
})

display_result(
    "TEST 13 - Booking verification",
    {
        "found": booking["found"],
        "passengers": booking.get("passengers", []),
        "segments": booking.get("segments", [])
    }
)


# ============================================================
# TEST 14: Retrieve passenger boarding evidence
# ============================================================

if booking["found"]:

    for passenger in booking["passengers"]:

        result = get_boarding.invoke({
            "pnr": "HTWRPP",
            "pax_no": passenger["pax_no"]
        })

        display_result(
            "TEST 14 - Passenger boarding evidence",
            result
        )

        assert result["found"] is True

        assert result["pax_no"] == passenger["pax_no"]


# ============================================================
# TEST 15: Invalid booking
# ============================================================

result = get_boarding.invoke({
    "pnr": "INVALID999",
    "pax_no": 1
})

display_result(
    "TEST 15 - Invalid booking",
    result
)

assert result["error"] == "BOOKING_NOT_FOUND"


# ============================================================
# TEST 16: Invalid passenger
# ============================================================

result = get_boarding.invoke({
    "pnr": "HTWRPP",
    "pax_no": 9999
})

display_result(
    "TEST 16 - Invalid passenger",
    result
)

if booking["found"]:
    assert result["error"] == "PASSENGER_NOT_FOUND"


# ============================================================
# TEST 17: Empty PNR
# ============================================================

result = get_boarding.invoke({
    "pnr": "",
    "pax_no": 1
})

display_result(
    "TEST 17 - Empty PNR",
    result
)

assert result["error"] == "INVALID_PNR"


# ============================================================
# TEST 18: Invalid passenger number
# ============================================================

result = get_boarding.invoke({
    "pnr": "HTWRPP",
    "pax_no": 0
})

display_result(
    "TEST 18 - Invalid passenger number",
    result
)

assert result["error"] == "INVALID_PASSENGER_NUMBER"

# ============================================================
# TEST 19-22: Actual disruption scenarios
# ============================================================

con = _db("res")

try:

    scenarios = {

        "TEST 19 - Involuntary denied boarding": """
            SELECT pnr, pax_no
            FROM boarding
            WHERE denied_boarding = 'INVOLUNTARY'
            LIMIT 1
        """,

        "TEST 20 - Voluntary denied boarding": """
            SELECT pnr, pax_no
            FROM boarding
            WHERE denied_boarding = 'VOLUNTARY'
            LIMIT 1
        """,

        "TEST 21 - Missed connection": """
            SELECT pnr, pax_no
            FROM reaccommodation
            WHERE reason = 'MISSED_CONNECTION'
            LIMIT 1
        """,

        "TEST 22 - Cancellation": """
            SELECT pnr, pax_no
            FROM reaccommodation
            WHERE reason = 'CANCELLATION'
            LIMIT 1
        """
    }

    for test_name, query in scenarios.items():

        passenger = con.execute(query).fetchone()

        if passenger is None:
            print(f"{test_name} - SKIPPED: No matching record")
            continue

        result = get_boarding.invoke({
            "pnr": passenger["pnr"],
            "pax_no": passenger["pax_no"]
        })

        display_result(test_name, result)

        assert result["found"] is True

        if test_name.startswith("TEST 19"):
            assert any(
                row["denied_boarding"] == "INVOLUNTARY"
                for row in result["boarding_records"]
            )

        elif test_name.startswith("TEST 20"):
            assert any(
                row["denied_boarding"] == "VOLUNTARY"
                for row in result["boarding_records"]
            )

        elif test_name.startswith("TEST 21"):
            assert any(
                row["reason"] == "MISSED_CONNECTION"
                for row in result["reaccommodation"]
            )

        elif test_name.startswith("TEST 22"):
            assert any(
                row["reason"] == "CANCELLATION"
                for row in result["reaccommodation"]
            )

finally:

    con.close()


print("\nGET_BOARDING TESTS FINISHED")



print("\nTESTING CHECK_ATFM TOOL")


# ============================================================
# TEST 23: Known regulation from actual CSV
# ============================================================

result = check_atfm.invoke({
    "locations": ["ENGM"],
    "start_utc": "2026-11-01T15:00:00Z",
    "end_utc": "2026-11-01T17:00:00Z"
})

display_result(
    "TEST 23 - Known ATFM regulation",
    result
)

assert result["found"] is True

assert any(
    row["regulation_id"] == "ENGM01A"
    for row in result["regulations"]
)


# ============================================================
# TEST 24: Actual CVR 192 investigation
# ============================================================

result = check_atfm.invoke({
    "locations": ["LGAV", "LOWW", "LOVV"],
    "start_utc": "2026-11-01T11:40:00Z",
    "end_utc": "2026-11-01T16:37:00Z"
})

display_result(
    "TEST 24 - Athens to Vienna ATFM verification",
    result
)

assert "error" not in result
assert result["complete"] is True
assert result["regulation_count"] == 0


# ============================================================
# TEST 25: Partial time overlap
# ============================================================

result = check_atfm.invoke({
    "locations": ["ENGM"],
    "start_utc": "2026-11-01T16:00:00Z",
    "end_utc": "2026-11-01T18:00:00Z"
})

display_result(
    "TEST 25 - Partial time overlap",
    result
)

assert any(
    row["regulation_id"] == "ENGM01A"
    and row["overlap_minutes"] == 50
    for row in result["regulations"]
)


# ============================================================
# TEST 26: Empty location list
# ============================================================

result = check_atfm.invoke({
    "locations": [],
    "start_utc": "2026-11-01T11:40:00Z",
    "end_utc": "2026-11-01T16:37:00Z"
})

display_result(
    "TEST 26 - Empty locations",
    result
)

assert result["error"] == "INVALID_LOCATIONS"


# ============================================================
# TEST 27: Invalid timestamp
# ============================================================

result = check_atfm.invoke({
    "locations": ["LOWW"],
    "start_utc": "INVALID_DATE",
    "end_utc": "2026-11-01T16:37:00Z"
})

display_result(
    "TEST 27 - Invalid timestamp",
    result
)

assert result["error"] == "INVALID_TIMESTAMP"


# ============================================================
# TEST 28: Reversed time range
# ============================================================

result = check_atfm.invoke({
    "locations": ["LOWW"],
    "start_utc": "2026-11-01T18:00:00Z",
    "end_utc": "2026-11-01T12:00:00Z"
})

display_result(
    "TEST 28 - Invalid time range",
    result
)

assert result["error"] == "INVALID_TIME_RANGE"


# ============================================================
# TEST 29: Location normalization and duplicates
# ============================================================

result = check_atfm.invoke({
    "locations": ["engm", " ENGM ", "ENGM"],
    "start_utc": "2026-11-01T15:00:00Z",
    "end_utc": "2026-11-01T17:00:00Z"
})

display_result(
    "TEST 29 - Location normalization",
    result
)

assert result["locations_checked"] == ["ENGM"]

assert result["found"] is True


# ============================================================
# TEST 30: Known weather regulation
# ============================================================

result = check_atfm.invoke({
    "locations": ["LLBG"],
    "start_utc": "2025-01-01T17:00:00Z",
    "end_utc": "2025-01-01T22:00:00Z"
})

display_result(
    "TEST 30 - Weather regulation",
    result
)

assert any(
    row["regulation_id"] == "LLBG01A"
    and row["reason_code"] == "W"
    for row in result["regulations"]
)


print("\nCHECK_ATFM TESTS FINISHED")

from starter.tools import get_metar


print("\nTESTING GET_METAR TOOL")


# ============================================================
# TEST 31: Delhi weather investigation
# ============================================================

result = get_metar.invoke({
    "station": "VIDP",
    "start_utc": "2026-12-02T20:10:00Z",
    "end_utc": "2026-12-03T07:08:00Z"
})

display_result(
    "TEST 31 - Delhi weather investigation",
    result
)

assert "error" not in result
assert result["station"] == "VIDP"
assert result["report_count"] == len(result["reports"])


# ============================================================
# TEST 32: Vienna weather investigation
# ============================================================

result = get_metar.invoke({
    "station": "LOWW",
    "start_utc": "2026-12-02T20:10:00Z",
    "end_utc": "2026-12-03T07:08:00Z"
})

display_result(
    "TEST 32 - Vienna weather investigation",
    result
)

assert "error" not in result
assert result["station"] == "LOWW"


# ============================================================
# TEST 33: Invalid station
# ============================================================

result = get_metar.invoke({
    "station": "DEL",
    "start_utc": "2026-12-02T20:10:00Z",
    "end_utc": "2026-12-03T07:08:00Z"
})

display_result(
    "TEST 33 - Invalid station",
    result
)

assert result["error"] == "INVALID_STATION"


# ============================================================
# TEST 34: Empty station
# ============================================================

result = get_metar.invoke({
    "station": "",
    "start_utc": "2026-12-02T20:10:00Z",
    "end_utc": "2026-12-03T07:08:00Z"
})

display_result(
    "TEST 34 - Empty station",
    result
)

assert result["error"] == "INVALID_STATION"


# ============================================================
# TEST 35: Invalid timestamp
# ============================================================

result = get_metar.invoke({
    "station": "VIDP",
    "start_utc": "INVALID_DATE",
    "end_utc": "2026-12-03T07:08:00Z"
})

display_result(
    "TEST 35 - Invalid timestamp",
    result
)

assert result["error"] == "INVALID_TIMESTAMP"


# ============================================================
# TEST 36: Reversed time range
# ============================================================

result = get_metar.invoke({
    "station": "VIDP",
    "start_utc": "2026-12-03T07:08:00Z",
    "end_utc": "2026-12-02T20:10:00Z"
})

display_result(
    "TEST 36 - Reversed time range",
    result
)

assert result["error"] == "INVALID_TIME_RANGE"


# ============================================================
# TEST 37: Station normalization
# ============================================================

result = get_metar.invoke({
    "station": " vidp ",
    "start_utc": "2026-12-02T20:10:00Z",
    "end_utc": "2026-12-03T07:08:00Z"
})

display_result(
    "TEST 37 - Station normalization",
    result
)

assert result["station"] == "VIDP"


# ============================================================
# TEST 38: No weather records
# ============================================================

result = get_metar.invoke({
    "station": "VIDP",
    "start_utc": "2000-01-01T00:00:00Z",
    "end_utc": "2000-01-01T05:00:00Z"
})

display_result(
    "TEST 38 - No archived weather observations",
    result
)

assert "error" not in result
assert result["found"] is False
assert result["report_count"] == 0


# ============================================================
# TEST 39: Timestamp without timezone
# ============================================================

result = get_metar.invoke({
    "station": "VIDP",
    "start_utc": "2026-12-02T20:10:00",
    "end_utc": "2026-12-03T07:08:00"
})

display_result(
    "TEST 39 - Missing timezone",
    result
)

assert result["error"] == "INVALID_TIMESTAMP"


print("\nGET_METAR TESTS FINISHED")




print("\nTESTING SEARCH_OCC_LOG TOOL")


# ============================================================
# TEST 40: Bird strike investigation
# ============================================================

result = search_occ_log.invoke({
    "date": "2026-10-14",
    "text": "CVR 251"
})

display_result(
    "TEST 40 - Bird strike investigation",
    result
)

assert result["found"] is True

assert any(
    "bird strike" in row["entry"].lower()
    for row in result["matches"]
)


# ============================================================
# TEST 41: Flight number without spaces
# ============================================================

result = search_occ_log.invoke({
    "date": "2026-10-14",
    "text": "CVR251"
})

display_result(
    "TEST 41 - Flight number normalization",
    result
)

assert result["found"] is True


# ============================================================
# TEST 42: Aircraft registration
# ============================================================

result = search_occ_log.invoke({
    "date": "2026-10-14",
    "text": "OE-CVA"
})

display_result(
    "TEST 42 - Aircraft registration search",
    result
)

assert result["found"] is True

assert result["match_count"] >= 2


# ============================================================
# TEST 43: ATFM investigation
# ============================================================

result = search_occ_log.invoke({
    "date": "2026-11-01",
    "text": "CVR 192"
})

display_result(
    "TEST 43 - ATFM investigation",
    result
)

assert result["found"] is True

assert any(
    "ATFM" in row["entry"]
    for row in result["matches"]
)


# ============================================================
# TEST 44: Delhi fog investigation
# ============================================================

result = search_occ_log.invoke({
    "date": "2026-12-02",
    "text": "CVR 402"
})

display_result(
    "TEST 44 - Delhi fog investigation",
    result
)

assert result["found"] is True

assert any(
    "fog" in row["entry"].lower()
    for row in result["matches"]
)


# ============================================================
# TEST 45: Weather keyword search
# ============================================================

result = search_occ_log.invoke({
    "date": "2026-12-02",
    "text": "fog"
})

display_result(
    "TEST 45 - Weather keyword search",
    result
)

assert result["found"] is True


# ============================================================
# TEST 46: ATFM regulation ID
# ============================================================

result = search_occ_log.invoke({
    "date": "2026-12-02",
    "text": "VIDP02D"
})

display_result(
    "TEST 46 - ATFM regulation ID search",
    result
)

assert result["found"] is True


# ============================================================
# TEST 47: Nonexistent keyword
# ============================================================

result = search_occ_log.invoke({
    "date": "2026-10-14",
    "text": "NONEXISTENT_FLIGHT_999999"
})

display_result(
    "TEST 47 - No matching evidence",
    result
)

assert result["found"] is False
assert result["match_count"] == 0


# ============================================================
# TEST 48: Missing OCC log
# ============================================================

result = search_occ_log.invoke({
    "date": "2000-01-01",
    "text": "CVR 251"
})

display_result(
    "TEST 48 - Missing OCC log",
    result
)

assert result["error"] == "OCC_LOG_NOT_FOUND"


# ============================================================
# TEST 49: Invalid date
# ============================================================

result = search_occ_log.invoke({
    "date": "2026-02-30",
    "text": "CVR 251"
})

display_result(
    "TEST 49 - Invalid date",
    result
)

assert result["error"] == "INVALID_DATE"


# ============================================================
# TEST 50: Empty search query
# ============================================================

result = search_occ_log.invoke({
    "date": "2026-10-14",
    "text": "   "
})

display_result(
    "TEST 50 - Empty search query",
    result
)

assert result["error"] == "EMPTY_QUERY"


# ============================================================
# TEST 51: Partial flight number protection
# ============================================================

result = search_occ_log.invoke({
    "date": "2026-10-14",
    "text": "CVR 25"
})

display_result(
    "TEST 51 - Partial flight number",
    result
)

assert result["found"] is False


# ============================================================
# TEST 52: Literal regex characters
# ============================================================

result = search_occ_log.invoke({
    "date": "2026-10-14",
    "text": ".*"
})

display_result(
    "TEST 52 - Literal regex search",
    result
)

assert result["found"] is False


print("\nSEARCH_OCC_LOG TESTS FINISHED")

print("\nTESTING SEARCH_POLICY TOOL")


# Define handbook filename
handbook = "company/claims_handbook_v5.md"


# ============================================================
# TEST 54: Exactly 180 minutes
# ============================================================

result = search_policy.invoke({
    "query": "exactly 180 minutes"
})

display_result(
    "TEST 54 - Exactly 180 minutes",
    result
)

assert result["found"] is True

assert any(
    row["source"] == handbook
    and "180" in row["text"]
    and "officer" in row["text"].lower()
    for row in result["matches"]
)


# ============================================================
# TEST 55: Officer approval threshold
# ============================================================

result = search_policy.invoke({
    "query": "A1"
})

display_result(
    "TEST 55 - Officer approval threshold",
    result
)

assert result["found"] is True

assert any(
    row["source"] == handbook
    and "600" in row["text"]
    and "A1" in row["text"]
    for row in result["matches"]
)


# ============================================================
# TEST 56: Extraordinary circumstances
# ============================================================

result = search_policy.invoke({
    "query": "extraordinary circumstances"
})

display_result(
    "TEST 56 - Extraordinary circumstances",
    result
)

assert result["found"] is True


# ============================================================
# TEST 57: Bird strike policy
# ============================================================

result = search_policy.invoke({
    "query": "bird strike"
})

display_result(
    "TEST 57 - Bird strike policy",
    result
)

assert result["found"] is True

assert any(
    "bird" in row["text"].lower()
    for row in result["matches"]
)


# ============================================================
# TEST 58: Denied boarding
# ============================================================

result = search_policy.invoke({
    "query": "denied boarding"
})

display_result(
    "TEST 58 - Denied boarding",
    result
)

assert result["found"] is True


# ============================================================
# TEST 59: Arrival delay measurement
# ============================================================

result = search_policy.invoke({
    "query": "first door open"
})

display_result(
    "TEST 59 - Arrival measurement",
    result
)

assert result["found"] is True

assert any(
    "door" in row["text"].lower()
    for row in result["matches"]
)


# ============================================================
# TEST 60: Care reimbursement
# ============================================================

result = search_policy.invoke({
    "query": "hotel"
})

display_result(
    "TEST 60 - Hotel reimbursement",
    result
)

assert result["found"] is True


# ============================================================
# TEST 61: ATFM policy evidence
# ============================================================

result = search_policy.invoke({
    "query": "ATFM"
})

display_result(
    "TEST 61 - ATFM evidence requirements",
    result
)

assert result["found"] is True

assert any(
    "ATFM" in row["text"]
    for row in result["matches"]
)

# ============================================================
# TEST 62: Superseded policy exclusion
# ============================================================

result = search_policy.invoke({
    "query": "compensation"
})

display_result(
    "TEST 62 - Superseded policy exclusion",
    result
)

assert result["found"] is True

assert all(
    "superseded" not in row["source"].lower()
    and "v4_2" not in row["source"].lower()
    for row in result["matches"]
)


# ============================================================
# TEST 63: Empty search query
# ============================================================

result = search_policy.invoke({
    "query": "   "
})

display_result(
    "TEST 63 - Empty query",
    result
)

assert result["error"] == "EMPTY_QUERY"


# ============================================================
# TEST 64: Unknown policy keyword
# ============================================================

result = search_policy.invoke({
    "query": "XYZNONEXISTENTPOLICY99999"
})

display_result(
    "TEST 64 - Unknown policy",
    result
)

assert result["found"] is False
assert result["match_count"] == 0


# ============================================================
# TEST 65: Case-insensitive search
# ============================================================

result1 = search_policy.invoke({
    "query": "BIRD STRIKE"
})

result2 = search_policy.invoke({
    "query": "bird strike"
})

assert result1["matches"] == result2["matches"]

print("TEST 65 - Case-insensitive search PASSED")


# ============================================================
# TEST 66: Maximum result limit
# ============================================================

result = search_policy.invoke({
    "query": "delay"
})

display_result(
    "TEST 66 - Result limit",
    result
)

assert result["found"] is True
assert result["returned_count"] <= 5

assert result["returned_count"] == len(
    result["matches"]
)


# ============================================================
# TEST 67: Relevance ranking
# ============================================================

result = search_policy.invoke({
    "query": "cancellation"
})

scores = [
    row["score"]
    for row in result["matches"]
]

assert scores

assert scores == sorted(scores, reverse=True)

print("TEST 67 - Relevance ranking PASSED")


# ============================================================
# TEST 68: Source citations
# ============================================================

result = search_policy.invoke({
    "query": "approval matrix"
})

display_result(
    "TEST 68 - Source citations",
    result
)

assert result["found"] is True

for row in result["matches"]:

    assert row["source"]
    assert row["line"] > 0
    assert row["text"]
    assert "section" in row

assert not result["unavailable_sources"], (
    result["unavailable_sources"]
)

print("\nSEARCH_POLICY TESTS FINISHED")

# ============================================================
# TEST 69: Complete approval matrix retrieval
# ============================================================

import re

result = search_policy.invoke({
    "query": "approval matrix"
})

display_result(
    "TEST 69 - Complete approval matrix",
    result
)

assert result["found"] is True

retrieved_rules = set()

for row in result["matches"]:

    if (
        row["source"]
        == "company/claims_handbook_v5.md"
    ):

        match = re.match(
            r"^\|\s*\*{0,2}(A[1-4])\*{0,2}\s*\|",
            row["text"]
        )

        if match:
            retrieved_rules.add(match.group(1))

print("Retrieved approval rules:", retrieved_rules)

expected_rules = {"A1", "A2", "A3", "A4"}

missing_rules = expected_rules - retrieved_rules

print("Missing approval rules:", missing_rules)

assert retrieved_rules == expected_rules

print("TEST 69 - Complete approval matrix PASSED")

print("\nTESTING CHECK_PAYMENT_HISTORY TOOL")

con = _db("fin")

try:

    # Display available payment categories
    categories = con.execute(
        """
        SELECT type,
               status,
               COUNT(*) AS record_count
        FROM compensation_payments
        GROUP BY type, status
        ORDER BY type, status
        """
    ).fetchall()

    display_result(
        "FINANCE DATABASE - Payment distribution",
        [dict(row) for row in categories]
    )

    # Define test scenarios
    scenarios = [
        (
            "TEST 70 - Settled compensation",
            "EU261_COMP",
            "SETTLED",
            "settled_compensation_ids"
        ),
        (
            "TEST 71 - Returned compensation",
            "EU261_COMP",
            "RETURNED",
            "returned_payment_ids"
        ),
        (
            "TEST 72 - Settled care payment",
            "CARE",
            "SETTLED",
            "settled_care_ids"
        ),
        (
            "TEST 73 - Settled goodwill payment",
            "GOODWILL",
            "SETTLED",
            "settled_goodwill_ids"
        )
    ]

    for test_name, payment_type, status, expected_field in scenarios:

        payment = con.execute(
            """
            SELECT payment_id,
                   pnr,
                   flight_no
            FROM compensation_payments
            WHERE type = ?
              AND status = ?
            ORDER BY payment_id
            LIMIT 1
            """,
            (payment_type, status)
        ).fetchone()

        if payment is None:

            print(
                f"{test_name} - SKIPPED: "
                "No matching record"
            )

            continue

        result = check_payment_history.invoke({
            "pnr": payment["pnr"],
            "flight_no": payment["flight_no"]
        })

        display_result(test_name, result)

        assert result["found"] is True

        assert result["payment_count"] >= 1

        assert payment["payment_id"] in result[expected_field]

        # Returned payments must not be classified
        # as settled compensation
        if status == "RETURNED":

            assert payment["payment_id"] not in (
                result["settled_compensation_ids"]
            )

        print(f"{test_name} PASSED")

finally:

    con.close()

# ============================================================
# TEST 74: No historical payment
# ============================================================

result = check_payment_history.invoke({
    "pnr": "NONEXISTENT999",
    "flight_no": "CVR 181"
})

display_result(
    "TEST 74 - No historical payment",
    result
)

assert "error" not in result
assert result["found"] is False
assert result["payment_count"] == 0
assert result["payments"] == []


# ============================================================
# TEST 75: Empty PNR
# ============================================================

result = check_payment_history.invoke({
    "pnr": "",
    "flight_no": "CVR 181"
})

display_result(
    "TEST 75 - Empty PNR",
    result
)

assert result["error"] == "INVALID_PNR"


# ============================================================
# TEST 76: Empty flight number
# ============================================================

result = check_payment_history.invoke({
    "pnr": "HTWRPP",
    "flight_no": ""
})

display_result(
    "TEST 76 - Empty flight number",
    result
)

assert result["error"] == "INVALID_FLIGHT_NUMBER"


# ============================================================
# TEST 77: Invalid flight number
# ============================================================

result = check_payment_history.invoke({
    "pnr": "HTWRPP",
    "flight_no": "INVALID_FLIGHT"
})

display_result(
    "TEST 77 - Invalid flight number",
    result
)

assert result["error"] == "INVALID_FLIGHT_NUMBER"


# ============================================================
# TEST 78: Input normalization
# ============================================================

result1 = check_payment_history.invoke({
    "pnr": "HTWRPP",
    "flight_no": "CVR 342"
})

result2 = check_payment_history.invoke({
    "pnr": " htwrpp ",
    "flight_no": " cvr342 "
})

display_result(
    "TEST 78 - Input normalization",
    result2
)

assert "error" not in result1
assert "error" not in result2

assert result1 == result2

print("TEST 78 - Input normalization PASSED")

# ============================================================
# TEST 79: Multiple payment records
# ============================================================

con = _db("fin")

try:

    payment = con.execute(
        """
        SELECT pnr,
               flight_no,
               COUNT(*) AS payment_count
        FROM compensation_payments
        GROUP BY pnr, flight_no
        HAVING COUNT(*) > 1
        ORDER BY payment_count DESC
        LIMIT 1
        """
    ).fetchone()

    if payment:

        result = check_payment_history.invoke({
            "pnr": payment["pnr"],
            "flight_no": payment["flight_no"]
        })

        display_result(
            "TEST 79 - Multiple payment records",
            result
        )

        assert result["found"] is True
        assert result["payment_count"] > 1

        assert result["payment_count"] == len(
            result["payments"]
        )

    else:

        print(
            "TEST 79 - SKIPPED: "
            "No multiple payment records found"
        )

finally:

    con.close()


print("\nCHECK_PAYMENT_HISTORY TESTS FINISHED")


print("\nTESTING GREAT_CIRCLE_KM TOOL")


# TEST 80 - Short distance
result = great_circle_km.invoke({
    "origin": "VIE",
    "destination": "BUD"
})

display_result("TEST 80 - Vienna to Budapest", result)

assert result["found"] is True
assert 180 < result["distance_km"] < 250

print("TEST 80 PASSED")


# TEST 81 - London to Vienna
result = great_circle_km.invoke({
    "origin": "LHR",
    "destination": "VIE"
})

display_result("TEST 81 - London to Vienna", result)

assert result["found"] is True
assert 1200 < result["distance_km"] < 1350

lhr_vie_distance = result["distance_km"]

print("TEST 81 PASSED")


# TEST 82 - Medium distance
result = great_circle_km.invoke({
    "origin": "LHR",
    "destination": "ATH"
})

display_result("TEST 82 - London to Athens", result)

assert result["found"] is True
assert 2300 < result["distance_km"] < 2600

print("TEST 82 PASSED")


# TEST 83 - Long distance
result = great_circle_km.invoke({
    "origin": "VIE",
    "destination": "DEL"
})

display_result("TEST 83 - Vienna to Delhi", result)

assert result["found"] is True
assert 5400 < result["distance_km"] < 5700

print("TEST 83 PASSED")


# TEST 84 - Reverse direction
result = great_circle_km.invoke({
    "origin": "VIE",
    "destination": "LHR"
})

display_result("TEST 84 - Reverse direction", result)

assert result["found"] is True

assert math.isclose(
    result["distance_km"],
    lhr_vie_distance,
    abs_tol=0.000001
)

print("TEST 84 PASSED")


# TEST 85 - Same airport
result = great_circle_km.invoke({
    "origin": "VIE",
    "destination": "VIE"
})

display_result("TEST 85 - Same airport", result)

assert result["found"] is True
assert result["distance_km"] == 0

print("TEST 85 PASSED")


# TEST 86 - Input normalization
result = great_circle_km.invoke({
    "origin": "  lhr  ",
    "destination": " vie "
})

display_result("TEST 86 - Input normalization", result)

assert result["found"] is True
assert result["origin"] == "LHR"
assert result["destination"] == "VIE"

assert math.isclose(
    result["distance_km"],
    lhr_vie_distance
)

print("TEST 86 PASSED")


# TEST 87 - Unknown airport
result = great_circle_km.invoke({
    "origin": "ZZZ",
    "destination": "VIE"
})

display_result("TEST 87 - Unknown airport", result)

assert result["found"] is False
assert result["error"] == "AIRPORT_NOT_FOUND"

print("TEST 87 PASSED")


# TEST 88 - Empty airport
result = great_circle_km.invoke({
    "origin": "",
    "destination": "VIE"
})

display_result("TEST 88 - Empty airport", result)

assert result["found"] is False
assert result["error"] == "INVALID_IATA"

print("TEST 88 PASSED")


# TEST 89 - ICAO instead of IATA
result = great_circle_km.invoke({
    "origin": "LOWW",
    "destination": "LHR"
})

display_result("TEST 89 - ICAO instead of IATA", result)

assert result["found"] is False
assert result["error"] == "INVALID_IATA"

print("TEST 89 PASSED")


# TEST 90 - Invalid characters
result = great_circle_km.invoke({
    "origin": "V1E",
    "destination": "LHR"
})

display_result("TEST 90 - Invalid characters", result)

assert result["found"] is False
assert result["error"] == "INVALID_IATA"

print("TEST 90 PASSED")


# TEST 91 - Mathematical correctness
distance = _haversine_km(
    0.0, 0.0,
    0.0, 90.0
)

expected_distance = math.pi * 6371 / 2

print("\nTEST 91 - Mathematical correctness")
print("Calculated distance:", distance)
print("Expected distance:", expected_distance)

assert math.isclose(
    distance,
    expected_distance,
    abs_tol=0.000001
)

print("TEST 91 PASSED")


# TEST 92 - International date line
distance = _haversine_km(
    0.0, 179.0,
    0.0, -179.0
)

print("\nTEST 92 - International date line")
print("Calculated distance:", distance)

assert 220 < distance < 225

print("TEST 92 PASSED")


print("\nGREAT_CIRCLE_KM TESTS FINISHED")

print("\nTESTING FX_RATE TOOL")


# TEST 93 - Indian Rupee
result = fx_rate.invoke({
    "currency": "INR",
    "month": "2026-12"
})

display_result("TEST 93 - Indian Rupee", result)

assert result["found"] is True
assert Decimal(result["units_per_eur"]) == Decimal("97.37")

print("TEST 93 PASSED")


# TEST 94 - British Pound
result = fx_rate.invoke({
    "currency": "GBP",
    "month": "2026-12"
})

display_result("TEST 94 - British Pound", result)

assert result["found"] is True
assert Decimal(result["units_per_eur"]) == Decimal("0.8548")

print("TEST 94 PASSED")


# TEST 95 - US Dollar
result = fx_rate.invoke({
    "currency": "USD",
    "month": "2025-01"
})

display_result("TEST 95 - US Dollar", result)

assert result["found"] is True
assert Decimal(result["units_per_eur"]) == Decimal("1.0538")

print("TEST 95 PASSED")


# TEST 96 - Euro identity rate
result = fx_rate.invoke({
    "currency": "EUR",
    "month": "2026-12"
})

display_result("TEST 96 - Euro identity rate", result)

assert result["found"] is True
assert Decimal(result["units_per_eur"]) == Decimal("1")
assert result["source"] == "identity"

print("TEST 96 PASSED")


# TEST 97 - Input normalization
result = fx_rate.invoke({
    "currency": "  inr  ",
    "month": " 2026-12 "
})

display_result("TEST 97 - Input normalization", result)

assert result["found"] is True
assert result["currency"] == "INR"
assert result["month"] == "2026-12"
assert Decimal(result["units_per_eur"]) == Decimal("97.37")

print("TEST 97 PASSED")


# TEST 98 - Unknown currency
result = fx_rate.invoke({
    "currency": "ZZZ",
    "month": "2026-12"
})

display_result("TEST 98 - Unknown currency", result)

assert result["found"] is False
assert result["error"] == "FX_RATE_NOT_FOUND"

print("TEST 98 PASSED")


# TEST 99 - Empty currency
result = fx_rate.invoke({
    "currency": "",
    "month": "2026-12"
})

display_result("TEST 99 - Empty currency", result)

assert result["found"] is False
assert result["error"] == "INVALID_CURRENCY"

print("TEST 99 PASSED")


# TEST 100 - Invalid currency characters
result = fx_rate.invoke({
    "currency": "US1",
    "month": "2026-12"
})

display_result("TEST 100 - Invalid currency", result)

assert result["found"] is False
assert result["error"] == "INVALID_CURRENCY"

print("TEST 100 PASSED")


# TEST 101 - Invalid month
result = fx_rate.invoke({
    "currency": "INR",
    "month": "2026-13"
})

display_result("TEST 101 - Invalid month", result)

assert result["found"] is False
assert result["error"] == "INVALID_MONTH"

print("TEST 101 PASSED")


# TEST 102 - Incorrect month format
result = fx_rate.invoke({
    "currency": "GBP",
    "month": "2026-1"
})

display_result("TEST 102 - Incorrect month format", result)

assert result["found"] is False
assert result["error"] == "INVALID_MONTH"

print("TEST 102 PASSED")


# TEST 103 - Historical rate unavailable
result = fx_rate.invoke({
    "currency": "INR",
    "month": "2000-01"
})

display_result("TEST 103 - Historical rate unavailable", result)

assert result["found"] is False
assert result["error"] == "FX_RATE_NOT_FOUND"

print("TEST 103 PASSED")


# TEST 104 - Different historical months
october = fx_rate.invoke({
    "currency": "INR",
    "month": "2026-10"
})

november = fx_rate.invoke({
    "currency": "INR",
    "month": "2026-11"
})

december = fx_rate.invoke({
    "currency": "INR",
    "month": "2026-12"
})

print("\nTEST 104 - Historical exchange rate comparison")

print("October:", october["units_per_eur"])
print("November:", november["units_per_eur"])
print("December:", december["units_per_eur"])

assert Decimal(october["units_per_eur"]) == Decimal("95.02")
assert Decimal(november["units_per_eur"]) == Decimal("97.40")
assert Decimal(december["units_per_eur"]) == Decimal("97.37")

print("TEST 104 PASSED")


# TEST 105 - Actual currency conversion
result = fx_rate.invoke({
    "currency": "INR",
    "month": "2026-12"
})

assert result["found"] is True

amount_inr = Decimal("9737")
rate = Decimal(result["units_per_eur"])

amount_eur = amount_inr / rate

print("\nTEST 105 - Currency conversion")

print("Original amount INR:", amount_inr)
print("Exchange rate:", rate)
print("Converted amount EUR:", amount_eur)

assert amount_eur == Decimal("100")

print("TEST 105 PASSED")


print("\nFX_RATE TESTS FINISHED")

print("\nTESTING VALIDATE_IBAN TOOL")


# TEST 106 - Valid Austrian IBAN
result = validate_iban("AT611904300234573201")

display_result("TEST 106 - Valid Austrian IBAN", result)

assert result["valid"] is True

print("TEST 106 PASSED")


# TEST 107 - Valid German IBAN
result = validate_iban("DE89370400440532013000")

display_result("TEST 107 - Valid German IBAN", result)

assert result["valid"] is True

print("TEST 107 PASSED")


# TEST 108 - Valid British IBAN
result = validate_iban("GB82WEST12345698765432")

display_result("TEST 108 - Valid British IBAN", result)

assert result["valid"] is True

print("TEST 108 PASSED")


# TEST 109 - Lowercase normalization
result = validate_iban("at611904300234573201")

display_result("TEST 109 - Lowercase IBAN", result)

assert result["valid"] is True

print("TEST 109 PASSED")


# TEST 110 - Spaces in IBAN
result = validate_iban("AT61 1904 3002 3457 3201")

display_result("TEST 110 - IBAN with spaces", result)

assert result["valid"] is True

print("TEST 110 PASSED")


# TEST 111 - Incorrect checksum
result = validate_iban("AT611904300234573202")

display_result("TEST 111 - Invalid checksum", result)

assert result["valid"] is False
assert result["error"] == "INVALID_CHECKSUM"

print("TEST 111 PASSED")


# TEST 112 - Missing IBAN
result = validate_iban(None)

display_result("TEST 112 - Missing IBAN", result)

assert result["valid"] is False
assert result["error"] == "MISSING_IBAN"

print("TEST 112 PASSED")


# TEST 113 - Empty IBAN
result = validate_iban("   ")

display_result("TEST 113 - Empty IBAN", result)

assert result["valid"] is False
assert result["error"] == "MISSING_IBAN"

print("TEST 113 PASSED")


# TEST 114 - IBAN too short
result = validate_iban("AT61")

display_result("TEST 114 - Short IBAN", result)

assert result["valid"] is False
assert result["error"] == "INVALID_LENGTH"

print("TEST 114 PASSED")


# TEST 115 - IBAN too long
result = validate_iban("AT61" + "0" * 31)

display_result("TEST 115 - Long IBAN", result)

assert result["valid"] is False
assert result["error"] == "INVALID_LENGTH"

print("TEST 115 PASSED")


# TEST 116 - Invalid check digit format
result = validate_iban("AT6X1904300234573201")

display_result("TEST 116 - Invalid check digits", result)

assert result["valid"] is False
assert result["error"] == "INVALID_FORMAT"

print("TEST 116 PASSED")


# TEST 117 - Special characters
result = validate_iban("AT61-1904300234573201")

display_result("TEST 117 - Special characters", result)

assert result["valid"] is False
assert result["error"] == "INVALID_FORMAT"

print("TEST 117 PASSED")


# TEST 118 - Invalid zero check digits
result = validate_iban("AT001904300234573201")

display_result("TEST 118 - Zero check digits", result)

assert result["valid"] is False
assert result["error"] == "INVALID_CHECKSUM"

print("TEST 118 PASSED")


# TEST 119 - Sensitive information protection
iban = "AT611904300234573201"

result = validate_iban(iban)

display_result("TEST 119 - PII protection", result)

assert result["valid"] is True
assert iban not in str(result)
assert "iban" not in result
assert result == {"valid": True}

print("TEST 119 PASSED")


print("\nVALIDATE_IBAN TESTS FINISHED")