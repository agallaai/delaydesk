import json

from starter.evidence import (
    get_airport_icao,
    get_evidence_window,
    _centres,
    build_evidence_reviews
)

from starter.policy import (
    evaluate_delay,
    evaluate_extraordinary_circumstances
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


print("\nTESTING AUTOMATED EVIDENCE COLLECTION")

# ============================================================
# TEST 218 - ICAO airport lookup
# ============================================================

assert get_airport_icao("DEL") == "VIDP"

assert get_airport_icao("VIE") == "LOWW"

assert get_airport_icao("LHR") == "EGLL"

assert get_airport_icao("ATH") == "LGAV"

assert get_airport_icao("BUD") == "LHBP"

print("TEST 218 - ICAO lookup PASSED")


# ============================================================
# TEST 219 - Input normalization
# ============================================================

assert get_airport_icao("  del  ") == "VIDP"

assert get_airport_icao("vie") == "LOWW"

print("TEST 219 - ICAO normalization PASSED")


# ============================================================
# TEST 220 - Unknown airport
# ============================================================

assert get_airport_icao("ZZZ") is None

print("TEST 220 - Unknown airport PASSED")


# ============================================================
# TEST 221 - Delhi investigation window
# ============================================================

result = get_evidence_window({

    "sched_dep_utc": "2026-12-02T21:10:00Z",

    "off_block_utc": "2026-12-03T06:08:00Z"
})

display_result(
    "TEST 221 - Evidence window",
    result
)

assert (
    result["start_utc"]
    == "2026-12-02T20:10:00+00:00"
)

assert (
    result["end_utc"]
    == "2026-12-03T07:08:00+00:00"
)

print("TEST 221 PASSED")


# ============================================================
# TEST 222 - Missing off-block timestamp
# ============================================================

result = get_evidence_window({

    "sched_dep_utc": "2026-12-02T21:10:00Z",

    "off_block_utc": None
})

assert result is None

print("TEST 222 - Missing timestamp PASSED")


# ============================================================
# TEST 223 - London airspace
# ============================================================

result = _centres({
    "origin": "LHR",
    "destination": "VIE"
})

print("\nLondon airspace:", result)

assert result == {
    "LOVV",
    "EDUU",
    "LFFF"
}

print("TEST 223 PASSED")


# ============================================================
# TEST 224 - Athens airspace
# ============================================================

result = _centres({
    "origin": "ATH",
    "destination": "VIE"
})

print("\nAthens airspace:", result)

assert result == {"LOVV"}

print("TEST 224 PASSED")

# ============================================================
# TEST 225 - Delhi weather correlation
# ============================================================

delhi_flight, delhi_reviews = build_evidence_reviews(
    "CVR402-2026-12-03"
)

delhi = delhi_reviews[
    "CVR402-2026-12-03"
]

display_result(
    "TEST 225 - Delhi weather investigation",
    delhi
)

assert delhi["weather_proven"] is True

assert "VIDP02D" in delhi["weather_ids"]

assert len(delhi["metar_refs"]) == 8

assert delhi["occ_reviewed"] is True

assert delhi["correction_flag"] is False

print("TEST 225 PASSED")


# ============================================================
# TEST 226 - Delhi evidence references
# ============================================================

assert any(
    ref.startswith("METAR:VIDP:")
    for ref in delhi["refs"]
)

assert "ATFM:VIDP02D" in delhi["refs"]

assert any(
    "occ_log_2026-12-02.md" in ref
    for ref in delhi["refs"]
)

print("TEST 226 - Evidence traceability PASSED")

# ============================================================
# TEST 227 - Aircraft rotation
# ============================================================

rotation_flight, rotation_reviews = (
    build_evidence_reviews(
        "CVR252-2026-10-14"
    )
)

display_result(
    "TEST 227 - Aircraft rotation",
    rotation_reviews
)

assert "CVR252-2026-10-14" in rotation_reviews

assert "CVR251-2026-10-14" in rotation_reviews

assert (
    rotation_reviews[
        "CVR251-2026-10-14"
    ]["rotation_verified"]
    is True
)

print("TEST 227 PASSED")


# ============================================================
# TEST 228 - Bird strike identification
# ============================================================

previous = rotation_reviews[
    "CVR251-2026-10-14"
]

assert previous["bird_candidate"] is True

assert previous["occ_reviewed"] is True

assert previous["correction_flag"] is False

print("TEST 228 - Bird strike identification PASSED")

# ============================================================
# TEST 229 - Athens ATFM investigation
# ============================================================

athens_flight, athens_reviews = (
    build_evidence_reviews(
        "CVR192-2026-11-01"
    )
)

athens = athens_reviews[
    "CVR192-2026-11-01"
]

display_result(
    "TEST 229 - Athens ATFM investigation",
    athens
)

assert athens["locations"] == [
    "LGAV",
    "LOVV",
    "LOWW"
]

assert athens["atc_ids"] == []

assert athens["atc_proven"] is False

print("TEST 229 PASSED")


# ============================================================
# TEST 230 - ATFM policy integration
# ============================================================

event = evaluate_delay(
    athens_flight
)

assert event["arrival_delay_minutes"] == 183

assert event["next_step"] == "CHECK_EXTRAORDINARY"

result = evaluate_extraordinary_circumstances(
    event,
    athens_flight,
    athens_reviews
)

display_result(
    "TEST 230 - ATFM policy integration",
    result
)

assert result["extraordinary"] is False

assert (
    result["next_step"]
    == "CALCULATE_COMPENSATION"
)

assert result["a2_required"] is False

print("TEST 230 PASSED")

# ============================================================
# TEST 231 - Multiple contributing causes
# ============================================================

mixed_flight, mixed_reviews = (
    build_evidence_reviews(
        "CVR343-2026-11-01"
    )
)

display_result(
    "TEST 231 - Mixed delay investigation",
    mixed_reviews
)

assert len(mixed_flight["delay_codes"]) == 2

assert "CVR192-2026-11-01" in mixed_reviews

assert (
    mixed_reviews[
        "CVR192-2026-11-01"
    ]["rotation_verified"]
    is True
)

print("TEST 231 PASSED")


# ============================================================
# TEST 232 - Preserve earlier delay decision
# ============================================================

event = evaluate_delay(
    mixed_flight
)

assert event["arrival_delay_minutes"] == 177

assert event["next_step"] == "CHECK_CARE"

result = evaluate_extraordinary_circumstances(
    event,
    mixed_flight,
    mixed_reviews
)

display_result(
    "TEST 232 - Policy precedence",
    result
)

assert result == event

assert result["reason"] == "DELAY_UNDER_3H"

print("TEST 232 PASSED")

# ============================================================
# TEST 233 - Weather causation still unresolved
# ============================================================

event = evaluate_delay(
    delhi_flight
)

assert event["arrival_delay_minutes"] == 545

result = evaluate_extraordinary_circumstances(
    event,
    delhi_flight,
    delhi_reviews
)

display_result(
    "TEST 233 - Unresolved weather causation",
    result
)

assert result["next_step"] == "VERIFY_CAUSE"

assert result["extraordinary"] is None

print("TEST 233 PASSED")


# ============================================================
# TEST 234 - Bird strike requires further assessment
# ============================================================

event = evaluate_delay(
    rotation_flight
)

result = evaluate_extraordinary_circumstances(
    event,
    rotation_flight,
    rotation_reviews
)

display_result(
    "TEST 234 - Bird strike assessment pending",
    result
)

assert result["next_step"] == "VERIFY_CAUSE"

assert result["extraordinary"] is None

print("TEST 234 PASSED")


# ============================================================
# TEST 235 - Invalid flight ID
# ============================================================

try:

    build_evidence_reviews(
        "INVALID_FLIGHT_999999"
    )

except ValueError as error:

    print("\nExpected error:", error)

else:

    raise AssertionError(
        "Invalid flight should not produce evidence"
    )

print("TEST 235 PASSED")


print("\nAUTOMATED EVIDENCE TESTS FINISHED")