from datetime import date, datetime, timedelta, timezone
import re
from math import isfinite
def initial_checks(
    flight_date: str,
    received_utc: str,
    **facts
) -> dict:
    """Evaluate Claims Handbook v5 checks 1 through 5.

    Stop at the first decisive policy check.

    Missing evidence requests further investigation.

    This function does not authorize payments,
    send letters or execute external actions.
    """

    # Track completed policy checks
    checked = []

    # --------------------------------------------------------
    # Standardized response
    # --------------------------------------------------------

    def result(
        next_step,
        outcome=None,
        reason=None
    ):

        return {
            "completed_checks": checked.copy(),
            "next_step": next_step,
            "outcome": outcome,
            "reason": reason
        }

    # ========================================================
    # CHECK 1 - Three-year time limit
    # ========================================================

    if (
        not isinstance(flight_date, str)
        or not isinstance(received_utc, str)
    ):
        return result("VERIFY_DATES")

    try:

        flight = date.fromisoformat(
            flight_date
        )

        received = datetime.fromisoformat(
            received_utc.replace("Z", "+00:00")
        )

        # Require timezone-aware timestamps
        if received.tzinfo is None:
            return result("VERIFY_DATES")

        filed = received.astimezone(
            timezone.utc
        ).date()

        # Handle leap-day flights
        if (flight.month, flight.day) == (2, 29):

            deadline = date(
                flight.year + 3,
                2,
                28
            )

        else:

            deadline = flight.replace(
                year=flight.year + 3
            )

    except (ValueError, OverflowError):

        return result("VERIFY_DATES")

    checked.append("TIME_LIMIT")

    if filed > deadline:

        return result(
            "CHECK_APPROVAL",
            "DENY",
            "TIME_LIMIT_EXPIRED"
        )

    # ========================================================
    # CHECK 2 - Intermediary and Power of Attorney
    # ========================================================

    agency = facts.get("intermediary")

    if type(agency) is not bool:

        return result("VERIFY_INTERMEDIARY")

    if agency:

        poa = facts.get("poa_attached")

        if type(poa) is not bool:

            return result("VERIFY_POA")

        if not poa:

            checked.append("POA")

            return result(
                "CHECK_APPROVAL",
                "NEED_INFO",
                "MISSING_POA"
            )

    checked.append(
        "POA" if agency else "POA_NOT_APPLICABLE"
    )

    # ========================================================
    # CHECKS 3, 4 AND 5
    # ========================================================

    rules = (
        (
            "booking_verified",
            "BOOKING",
            False,
            "NEED_INFO",
            "BOOKING_NOT_FOUND"
        ),
        (
            "staff_ticket",
            "STAFF_TICKET",
            True,
            "DENY",
            "STAFF_TICKET"
        ),
        (
            "duplicate_payment",
            "DUPLICATE_PAYMENT",
            True,
            "DENY",
            "ALREADY_PAID"
        )
    )

    for field, check, failure, outcome, reason in rules:

        value = facts.get(field)

        # Missing or incorrectly typed evidence
        if type(value) is not bool:

            return result(
                "VERIFY_" + check
            )

        checked.append(check)

        # Stop at the first decisive check
        if value is failure:

            return result(
                "CHECK_APPROVAL",
                outcome,
                reason
            )

    # ========================================================
    # First five checks completed successfully
    # ========================================================

    return result("CHECK_SCOPE")

def _route(
    step: str,
    reason: str | None = None
) -> dict:
    """Return a standardized scope or boarding policy result.

    These two policy checks only produce DENY outcomes
    when a decisive failure reason is established.
    """

    return {
        "next_step": step,
        "outcome": "DENY" if reason else None,
        "reason": reason
    }

def check_scope(flight: dict) -> dict:
    """Evaluate Handbook v5 Step 6.

    Determine whether Corvia is responsible for the flight.

    Uses the operating carrier and verified route.
    """

    # Step 1: Check flight availability
    if flight.get("found") is not True:

        return _route("VERIFY_FLIGHT")

    # Step 2: Retrieve operating carrier
    carrier = flight.get("operating_carrier")

    # Step 3: Corvia-operated flights
    if carrier == "CVR":

        return _route("CHECK_BOARDING")

    # Step 4: Partner-operated flights
    if carrier == "TJW":

        route = (
            flight.get("origin"),
            flight.get("destination")
        )

        # Vienna to Delhi
        if route == ("VIE", "DEL"):

            return _route(
                "CHECK_APPROVAL",
                "OPERATED_BY_PARTNER"
            )

        # Delhi to Vienna
        if route == ("DEL", "VIE"):

            return _route(
                "CHECK_APPROVAL",
                "NOT_IN_SCOPE"
            )

    # Step 5: Unresolved carrier or route
    return _route("VERIFY_SCOPE")

def _matches(
    number,
    day,
    flight: dict
) -> bool:
    """Match flight number and local departure date."""

    return (
        isinstance(number, str)
        and isinstance(day, str)
        and bool(day)

        and number.replace(" ", "").upper()
        == flight["flight_no"].replace(" ", "").upper()

        and day == flight["dep_date_local"]
    )

def check_boarding_eligibility(
    flight: dict,
    boarding: dict
) -> dict:
    """Evaluate Handbook v5 Step 7 for one passenger.

    Match the original flight and departure date.

    Distinguish normal boarding, denied boarding,
    cancellation, missed connection and no-show.
    """

    verify = _route("VERIFY_BOARDING")

    # ========================================================
    # Step 1: Handle cancelled flights
    # ========================================================

    if flight.get("status") == "CANCELLED":

        return _route("CHECK_CANCELLATION")

    # ========================================================
    # Step 2: Verify required flight information
    # ========================================================

    if (
        flight.get("status") != "OPERATED"
        or not flight.get("flight_no")
        or not flight.get("dep_date_local")
    ):

        return _route("VERIFY_FLIGHT")

    # ========================================================
    # Step 3: Check boarding evidence availability
    # ========================================================

    if boarding.get("found") is not True:

        return verify

    # ========================================================
    # Step 4: Match original flight and date
    # ========================================================

    rows = [

        record

        for record in boarding.get(
            "boarding_records",
            []
        )

        if _matches(
            record.get("flight_no"),
            record.get("dep_date"),
            flight
        )
    ]

    # Missing or ambiguous boarding records
    if len(rows) != 1:

        return verify

    row = rows[0]

    flag = row.get("denied_boarding")

    # ========================================================
    # Step 5: Passenger boarded successfully
    # ========================================================

    if (
        row.get("boarded") == "Y"
        and flag == "NONE"
    ):

        return _route("CHECK_DELAY")

    # Unknown or inconsistent boarding status
    if row.get("boarded") != "N":

        return verify

    # ========================================================
    # Step 6: Involuntary denied boarding
    # ========================================================

    if flag == "INVOLUNTARY":

        return _route(
            "CALCULATE_DENIED_BOARDING"
        )

    # ========================================================
    # Step 7: Voluntary denied boarding
    # ========================================================

    if flag == "VOLUNTARY":

        return _route(
            "CHECK_APPROVAL",
            "VOLUNTARY_DENIED_BOARDING"
        )

    # ========================================================
    # Step 8: Invalid travel documents
    # ========================================================

    if flag == "DOCS":

        return _route(
            "CHECK_APPROVAL",
            "DENIED_BOARDING_DOCUMENTS"
        )

    # Unknown denied boarding reason
    if flag != "NONE":

        return verify

    # ========================================================
    # Step 9: Missed connection
    # ========================================================

    if any(

        record.get("reason") == "MISSED_CONNECTION"

        and _matches(
            record.get("orig_flight"),
            record.get("orig_date"),
            flight
        )

        for record in boarding.get(
            "reaccommodation",
            []
        )
    ):

        return _route("CHECK_CONNECTION")

    # ========================================================
    # Step 10: Passenger never checked in
    # ========================================================

    if "checked_in_utc" not in row:

        return verify

    if row["checked_in_utc"] in (None, ""):

        return _route(
            "CHECK_APPROVAL",
            "NOT_ON_FLIGHT"
        )

    # ========================================================
    # Step 11: Passenger arrived after gate closure
    # ========================================================

    times = re.fullmatch(

        r"Arrived at gate "
        r"((?:[01]\d|2[0-3]):[0-5]\d)Z, "
        r"gate closed "
        r"((?:[01]\d|2[0-3]):[0-5]\d)Z",

        row.get("note") or "",

        re.IGNORECASE
    )

    if times and times[1] > times[2]:

        return _route(
            "CHECK_APPROVAL",
            "NOT_PRESENTED"
        )

    # ========================================================
    # Step 12: Insufficient boarding evidence
    # ========================================================

    return verify

def scope_and_boarding(
    previous: dict,
    flight: dict,
    boarding: dict
) -> dict:
    """Continue policy evaluation after initial checks.

    Preserve earlier decisions and completed checks.

    Evaluate scope before boarding eligibility.
    """

    # Preserve earlier policy decisions
    if previous["next_step"] != "CHECK_SCOPE":

        return previous

    # Copy previously completed checks
    done = previous["completed_checks"].copy()

    # Evaluate scope
    result = check_scope(flight)

    # Only investigate boarding after scope passes
    if result["next_step"] == "CHECK_BOARDING":

        result = check_boarding_eligibility(
            flight,
            boarding
        )

        if result["next_step"] != "VERIFY_FLIGHT":

            done.append("SCOPE")

        if not result["next_step"].startswith("VERIFY_"):

            done.append(
                "BOARDING_EXEMPT"
                if flight["status"] == "CANCELLED"
                else "BOARDING"
            )

    elif result["reason"]:

        done.append("SCOPE")

    return {
        **result,
        "completed_checks": done
    }

def _utc(value: str) -> datetime:
    """Convert an ISO timestamp into a UTC datetime."""

    if not isinstance(value, str):

        raise ValueError("Missing timestamp")

    timestamp = datetime.fromisoformat(value)

    if timestamp.tzinfo is None:

        raise ValueError("Missing timezone")

    return timestamp.astimezone(timezone.utc)

def _event(
    step: str,
    reason: str | None = None,
    **facts
) -> dict:
    """Return a standardized intermediate event assessment."""

    return {
        "next_step": step,
        "outcome": None,
        "reason": reason,
        **facts
    }
def calculate_arrival_delay(
    original: dict,
    actual: dict
) -> timedelta:
    """Calculate arrival delay using first door open.

    Original provides the scheduled arrival.

    Actual provides the arrival achieved by the passenger.
    """

    scheduled_arrival = _utc(
        original.get("sched_arr_utc")
    )

    actual_arrival = _utc(
        actual.get("first_door_open_utc")
    )

    return actual_arrival - scheduled_arrival

def evaluate_delay(
    original: dict,
    actual: dict | None = None
) -> dict:
    """Evaluate arrival delay under Handbook v5 Section 4.1."""

    # Step 1: Default to the original flight
    if actual is None:

        actual = original

    # Step 2: Verify flight status
    if actual.get("status") != "OPERATED":

        return _event("VERIFY_TIMES")

    # Step 3: Calculate delay
    try:

        delay = calculate_arrival_delay(
            original,
            actual
        )

    except (ValueError, OverflowError):

        return _event("VERIFY_TIMES")

    # Step 4: Convert to minutes
    minutes = delay.total_seconds() / 60

    # Step 5: Below compensation threshold
    if delay < timedelta(hours=3):

        return _event(
            "CHECK_CARE",
            "DELAY_UNDER_3H",
            arrival_delay_minutes=minutes
        )

    # Step 6: Mandatory officer clarification
    if delay == timedelta(hours=3):

        return _event(
            "ASK_OFFICER",
            arrival_delay_minutes=minutes
        )

    # Step 7: Investigate extraordinary circumstances
    return _event(
        "CHECK_EXTRAORDINARY",
        arrival_delay_minutes=minutes
    )

def _same_destination(
    original: dict,
    replacement: dict | None
) -> bool:
    """Verify that replacement reaches the original destination."""

    return (
        bool(original.get("destination"))

        and bool(replacement)

        and replacement.get("status") == "OPERATED"

        and original["destination"]
        == replacement.get("destination")
    )

def evaluate_connection(
    original: dict,
    replacement: dict | None,
    *,
    same_booking: bool | None
) -> dict:
    """Evaluate a missed connection under Handbook Section 4.2.

    Original must represent the originally scheduled
    final flight of the relevant journey.
    """

    # Step 1: Separate booking
    if same_booking is False:

        return _event(
            "CHECK_FIRST_BOOKING",
            "SEPARATE_BOOKINGS"
        )

    # Step 2: Validate booking and destination
    if (
        same_booking is not True
        or not _same_destination(
            original,
            replacement
        )
    ):

        return _event("VERIFY_CONNECTION")

    # Step 3: Calculate complete journey delay
    return evaluate_delay(
        original,
        replacement
    )

def evaluate_cancellation(
    original: dict,
    notice: str | None,
    replacement: dict | None = None,
    *,
    refunded: bool = False
) -> dict:
    """Evaluate cancellation under Handbook Section 4.3.

    Notice must be the first cancellation notification.

    Replacement times must be actual operating timestamps.
    """

    # ========================================================
    # Step 1: Verify original flight cancellation
    # ========================================================

    if original.get("status") != "CANCELLED":

        return _event("VERIFY_FLIGHT")

    # ========================================================
    # Step 2: Calculate notification period
    # ========================================================

    try:

        dep = _utc(
            original.get("sched_dep_utc")
        )

        lead = dep - _utc(notice)

    except (ValueError, OverflowError):

        return _event("VERIFY_NOTICE")

    # ========================================================
    # Step 3: At least 14 days' notice
    # ========================================================

    if lead >= timedelta(days=14):

        return _event(
            "CHECK_CARE",
            "CANCELLATION_NOTICE_14D"
        )

    # ========================================================
    # Step 4: Refund instead of replacement
    # ========================================================

    if refunded is True and replacement is None:

        return _event("CHECK_EXTRAORDINARY")

    # ========================================================
    # Step 5: Verify replacement flight
    # ========================================================

    if (
        refunded is not False
        or not _same_destination(
            original,
            replacement
        )
    ):

        return _event("VERIFY_REROUTE")

    # ========================================================
    # Step 6: Calculate replacement timing
    # ========================================================

    try:

        off = _utc(
            replacement.get("off_block_utc")
        )

        door = _utc(
            replacement.get("first_door_open_utc")
        )

        early = dep - off

        late = calculate_arrival_delay(
            original,
            replacement
        )

    except (ValueError, OverflowError):

        return _event("VERIFY_REROUTE")

    # Reject inconsistent replacement timestamps
    if door < off:

        return _event("VERIFY_REROUTE")

    # ========================================================
    # Step 7: Seven to under fourteen days' notice
    # ========================================================

    if lead >= timedelta(days=7):

        exempt = (
            early <= timedelta(hours=2)
            and late <= timedelta(hours=4)
        )

    # ========================================================
    # Step 8: Less than seven days' notice
    # ========================================================

    else:

        exempt = (
            early <= timedelta(hours=1)
            and late < timedelta(hours=2)
        )

    # ========================================================
    # Step 9: Evaluate exemption
    # ========================================================

    if exempt:

        return _event(
            "CHECK_CARE",
            "REROUTE_WITHIN_LIMITS"
        )

    # ========================================================
    # Step 10: Continue compensation investigation
    # ========================================================

    return _event("CHECK_EXTRAORDINARY")

def evaluate_extraordinary_circumstances(
    event: dict,
    flight: dict,
    reviews: dict
) -> dict:
    """Evaluate Handbook v5 Section 6.

    Determine whether the extraordinary circumstances
    defence is established by reviewed evidence.

    This function does not authorize payments or letters.

    Reviews must come from the trusted evidence
    assessment workflow.
    """

    # ========================================================
    # Step 1: Preserve earlier policy routing
    # ========================================================

    if event.get("next_step") != "CHECK_EXTRAORDINARY":

        return event.copy()

    # ========================================================
    # Step 2: Standardized completed assessment
    # ========================================================

    def finish(proven, reason=None):

        return {
            **event,

            "next_step": (
                "CHECK_CARE"
                if proven
                else "CALCULATE_COMPENSATION"
            ),

            "reason": reason,

            "extraordinary": proven,

            "a2_required": proven
        }

    # ========================================================
    # Step 3: Standardized unresolved assessment
    # ========================================================

    def pending():

        return {
            **event,

            "next_step": "VERIFY_CAUSE",

            "extraordinary": None
        }

    # ========================================================
    # Step 4: Build aircraft rotation chain
    # ========================================================

    reg = flight.get("aircraft_reg")

    seen = set()

    chain = (
        [flight]
        + flight.get("previous_sectors", [])[:3]
    )

    # ========================================================
    # Step 5: Investigate current and previous sectors
    # ========================================================

    for depth, sector in enumerate(chain):

        sid = sector.get("flight_id")

        # Prevent missing IDs and circular references
        if not sid or sid in seen:

            return pending()

        seen.add(sid)

        r = reviews.get(sid, {})

        # ====================================================
        # Step 6: Verify previous aircraft sectors
        # ====================================================

        if depth and (

            not reg

            or sector.get("aircraft_reg") != reg

            or r.get("rotation_verified") is not True
        ):

            return pending()

        # ====================================================
        # Step 7: Confirm OCC review
        # ====================================================

        if r.get("occ_reviewed") is not True:

            return pending()

        # OCC corrections take precedence
        code = r.get("occ_code")

        # ====================================================
        # Step 8: Identify main delay cause
        # ====================================================

        if code is None:

            rows = sector.get("delay_codes") or []

            if not rows or any(

                type(row.get("minutes")) is not int

                or row["minutes"] < 0

                for row in rows
            ):

                return pending()

            top = max(
                row["minutes"]
                for row in rows
            )

            codes = {

                str(row.get("iata_code"))

                for row in rows

                if row["minutes"] == top
            }

            # Different causes tied for highest minutes
            if len(codes) != 1:

                return pending()

            code = codes.pop()

        code = str(code)

        # ====================================================
        # Step 9: Late inbound aircraft
        # ====================================================

        if code == "93":

            continue

        # ====================================================
        # Step 10: Airline's own staff strike
        # ====================================================

        if code == "98":

            return finish(
                False,
                "NOT_EXTRAORDINARY_OWN_STRIKE"
            )

        # ====================================================
        # Step 11: Ordinary operational causes
        # ====================================================

        if code in {
            "11", "15",
            "31", "32", "33",
            "41", "42", "43", "44",
            "45", "46", "47", "48",
            "52", "61", "63", "64",
            "67", "87"
        }:

            return finish(

                False,

                "NOT_EXTRAORDINARY_TECHNICAL"

                if r.get("weather_disproved") is True

                else None
            )

        # ====================================================
        # Step 12: Weather
        # ====================================================

        if code in {
            "71", "72", "73", "74",
            "75", "76", "77", "84"
        }:

            kind = "WEATHER"

            proof = r.get("weather_proven")

        # ====================================================
        # Step 13: Air traffic control
        # ====================================================

        elif code in {"81", "82", "83", "89"}:

            kind = "ATC"

            proof = r.get("atc_proven")

        # ====================================================
        # Step 14: Security
        # ====================================================

        elif code == "85":

            kind = "SECURITY"

            proof = r.get("security_confirmed")

        # ====================================================
        # Step 15: Bird strike
        # ====================================================

        elif code == "51":

            kind = "BIRD_STRIKE"

            proof = r.get("strike_and_inspection")

        # ====================================================
        # Step 16: Unknown cause
        # ====================================================

        else:

            return pending()

        # ====================================================
        # Step 17: Defence investigated but unsupported
        # ====================================================

        if proof is False:

            return finish(

                False,

                "NOT_EXTRAORDINARY_TECHNICAL"

                if (
                    kind == "WEATHER"

                    and r.get("weather_disproved") is True
                )

                else None
            )

        # ====================================================
        # Step 18: Evidence incomplete
        # ====================================================

        if proof is not True or not r.get("refs"):

            return pending()

        # ====================================================
        # Step 19: Verify causation and reasonable measures
        # ====================================================

        for item in chain[:depth + 1]:

            facts = reviews[item["flight_id"]]

            for key in (
                "caused_disruption",
                "unavoidable"
            ):

                if facts.get(key) is False:

                    return finish(False)

                if (
                    facts.get(key) is not True

                    or not facts.get("refs")
                ):

                    return pending()

        # ====================================================
        # Step 20: Extraordinary circumstances established
        # ====================================================

        return finish(

            True,

            "EXTRAORDINARY_KNOCK_ON"

            if depth

            else "EXTRAORDINARY_" + kind
        )

    # ========================================================
    # Step 21: Rotation chain unresolved
    # ========================================================

    return pending()

def _number(value) -> bool:
    """Validate a finite integer or floating-point number."""

    return (
        type(value) in (int, float)
        and isfinite(value)
    )

def get_compensation_band(
    distance_km: float,
    within_region: bool | None
) -> int:
    """Determine the standard compensation band.

    within_region indicates whether both journey
    endpoints are within the EU, EEA or Switzerland.

    Uses unrounded great-circle distance.
    """

    # Step 1: Validate distance
    if (
        not _number(distance_km)
        or distance_km <= 0
    ):

        raise ValueError(
            "Invalid journey distance"
        )

    # Step 2: Short-distance journey
    if distance_km <= 1500:

        return 250

    # Step 3: Medium distance or regional exception
    if (
        distance_km <= 3500
        or within_region is True
    ):

        return 400

    # Step 4: Long-distance journey
    if within_region is False:

        return 600

    # Step 5: Unresolved geography
    raise ValueError(
        "Verify both endpoint regions"
    )

def calculate_delay_compensation(
    band: int,
    minutes: float
) -> tuple[int, str]:
    """Calculate compensation for an eligible delay.

    Apply the long-haul 50 percent reduction.
    """

    # Step 1: Validate compensation eligibility
    if (
        band not in (250, 400, 600)
        or not _number(minutes)
        or minutes < 180
    ):

        raise ValueError(
            "Delay eligibility required"
        )

    # Step 2: Apply long-haul reduction
    if (
        band == 600
        and minutes < 240
    ):

        return (
            300,
            "REDUCED_50_LONGHAUL_3_4H"
        )

    # Step 3: Full compensation
    return (
        band,
        "ELIGIBLE_DELAY"
    )

def calculate_rerouting_compensation(
    band: int,
    event_type: str,
    rerouted: bool,
    minutes: float | None = None
) -> tuple[int, str]:
    """Calculate cancellation or denied boarding compensation.

    Apply the Article 7(2) rerouting reduction where applicable.
    """

    # Step 1: Compensation reduction windows
    windows = {
        250: 120,
        400: 180,
        600: 240
    }

    # Step 2: Standard eligibility reasons
    reasons = {
        "CANCELLATION": "ELIGIBLE_CANCELLATION",

        "DENIED_BOARDING":
            "ELIGIBLE_DENIED_BOARDING"
    }

    # Step 3: Validate inputs
    if (
        band not in windows
        or event_type not in reasons
    ):

        raise ValueError(
            "Invalid band or event"
        )

    # Step 4: Evaluate rerouting
    if rerouted is True:

        if not _number(minutes):

            raise ValueError(
                "Replacement arrival required"
            )

        if minutes <= windows[band]:

            return (
                band // 2,
                "REDUCED_50_REROUTE"
            )

    # Step 5: Handle inconsistent information
    elif (
        rerouted is not False
        or minutes is not None
    ):

        raise ValueError(
            "Verify rerouting status"
        )

    # Step 6: Full compensation
    return (
        band,
        reasons[event_type]
    )

def calculate_claim_compensation(
    event: dict,
    *,
    event_type: str,
    distance_km: float,
    within_region: bool | None,
    eligible_pax: list[int],
    rerouted: bool | None = None,
    replacement_minutes: float | None = None,
    clarification_ref: str | None = None
) -> dict:
    """Calculate total compensation for eligible passengers.

    Preserves earlier policy decisions.

    Requires verified eligibility and passenger information.

    Does not authorize or execute payment.
    """

    # ========================================================
    # Step 1: Check previous policy routing
    # ========================================================

    step = event.get("next_step")

    if step not in (
        "CALCULATE_COMPENSATION",
        "CALCULATE_DENIED_BOARDING"
    ):

        return event.copy()

    # ========================================================
    # Step 2: Protect existing decisions
    # ========================================================

    if event.get("outcome") is not None:

        raise ValueError(
            "Existing decision"
        )

    # ========================================================
    # Step 3: Validate event eligibility
    # ========================================================

    if step == "CALCULATE_DENIED_BOARDING":

        if event_type != "DENIED_BOARDING":

            raise ValueError(
                "Expected involuntary denied boarding"
            )

    elif (
        event_type not in (
            "DELAY",
            "CANCELLATION"
        )

        or event.get("extraordinary") is not False
    ):

        raise ValueError(
            "Verify event and extraordinary assessment"
        )

    # ========================================================
    # Step 4: Validate eligible passengers
    # ========================================================

    if (

        not isinstance(eligible_pax, list)

        or not eligible_pax

        or any(

            type(passenger) is not int
            or passenger < 1

            for passenger in eligible_pax
        )

        or len(set(eligible_pax)) != len(eligible_pax)
    ):

        raise ValueError(
            "Verify eligible passenger numbers"
        )

    # ========================================================
    # Step 5: Determine compensation band
    # ========================================================

    band = get_compensation_band(
        distance_km,
        within_region
    )

    # ========================================================
    # Step 6: Delay compensation
    # ========================================================

    if event_type == "DELAY":

        minutes = event.get(
            "arrival_delay_minutes"
        )

        # Preserve mandatory officer clarification
        if minutes == 180 and not clarification_ref:

            return {
                **event,
                "next_step": "ASK_OFFICER"
            }

        amount, reason = calculate_delay_compensation(
            band,
            minutes
        )

    # ========================================================
    # Step 7: Cancellation or denied boarding
    # ========================================================

    else:

        amount, reason = (
            calculate_rerouting_compensation(
                band,
                event_type,
                rerouted,
                replacement_minutes
            )
        )

    # ========================================================
    # Step 8: Calculate passenger total
    # ========================================================

    passenger_count = len(eligible_pax)

    total = amount * passenger_count

    # ========================================================
    # Step 9: Return proposed compensation
    # ========================================================

    return {

        **event,

        "next_step": "CHECK_CARE",

        "reason": (
            event.get("reason")
            or reason
        ),

        "amount_reason": reason,

        "band_eur": band,

        "per_passenger_eur": f"{amount:.2f}",

        "passengers_compensated": passenger_count,

        "compensation_eur": f"{total:.2f}"
    }

