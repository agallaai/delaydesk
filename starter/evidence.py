"""Evidence collection for DelayDesk claims investigations."""

import re

from pathlib import Path
from contextlib import closing
from datetime import timedelta

from starter.tools import (
    DATA,
    _db,
    get_delay_causes,
    get_metar,
    check_atfm,
    search_occ_log
)

from starter.policy import _utc


def get_airport_icao(iata: str) -> str | None:
    """Retrieve an ICAO airport code from operations data."""

    with closing(_db("ops")) as db:

        query = """
            SELECT icao
            FROM airports
            WHERE iata = ?
        """

        row = db.execute(
            query,
            (iata.strip().upper(),)
        ).fetchone()

    return row["icao"] if row else None


def get_evidence_window(
    sector: dict
) -> dict | None:
    """Calculate the handbook evidence investigation window."""

    try:

        start = (
            _utc(sector["sched_dep_utc"])
            - timedelta(hours=1)
        )

        end = (
            _utc(sector["off_block_utc"])
            + timedelta(hours=1)
        )

    except (KeyError, ValueError, OverflowError):

        return None

    if end <= start:

        return None

    return {
        "start_utc": start.isoformat(),
        "end_utc": end.isoformat()
    }

def _centres(
    sector: dict
) -> set[str] | None:
    """Retrieve applicable airspace centres from route guide."""

    route = {
        sector["origin"],
        sector["destination"]
    }

    # Current route guide covers Vienna routes
    if "VIE" not in route:

        return None

    path = (
        Path(DATA)
        / "docs"
        / "ops"
        / "route_airspace.md"
    )

    try:

        text = path.read_text(
            encoding="utf-8"
        )

    except (OSError, UnicodeError):

        return None

    # Check expected route-guide structure
    if (
        "All other outstations" not in text
        or "LOVV" not in text
    ):

        return None

    # Vienna Area Control Centre
    centres = {"LOVV"}

    # Extract the outstation
    outstation = route - {"VIE"}

    for line in text.splitlines():

        parts = line.split("|")

        if len(parts) != 4:

            continue

        # Retrieve airport codes in the route column
        airports = set(
            re.findall(
                r"\b[A-Z]{3}\b",
                parts[1]
            )
        )

        # Check whether the route matches
        if outstation & airports:

            centres.update(
                re.findall(
                    r"\b[A-Z]{4}\b",
                    parts[2]
                )
            )

    return centres

def collect_atc_evidence(
    sector: dict,
    airports: set[str],
    window: dict
) -> dict:
    """Retrieve and correlate applicable ATFM regulations."""

    # Step 1: Retrieve en-route control centres
    centres = _centres(sector)

    # Step 2: Combine airport and airspace locations
    locations = sorted(
        airports | (centres or set())
    )

    # Step 3: Invoke existing ATFM tool
    data = check_atfm.invoke({
        "locations": locations,
        **window
    })

    # Step 4: Select matching regulations
    rows = [

        row

        for row in data.get("regulations", [])

        if row["location"] in locations

        and row["overlap_minutes"] > 0
    ]

    # Step 5: Accepted ATC reasons
    accepted_reasons = {
        "I",
        "S",
        "C",
        "W"
    }

    atc = [

        row["regulation_id"]

        for row in rows

        if row["reason_code"] in accepted_reasons
    ]

    # Step 6: Airport-specific weather regulations
    weather = [

        row["regulation_id"]

        for row in rows

        if row["location"] in airports

        and row["reason_code"] == "W"
    ]

    # Step 7: Determine whether search was complete
    complete = (
        centres is not None
        and data.get("complete") is True
        and not data.get("error")
    )

    # Step 8: Return structured evidence
    return {
        "locations": locations,

        "atc_ids": atc,

        "weather_ids": weather,

        "atc_proven": (
            True if atc
            else False if complete
            else None
        )
    }

def collect_weather_evidence(
    airports: set[str],
    window: dict,
    weather_ids: list[str]
) -> dict:
    """Correlate METAR observations and weather regulations."""

    hits = []

    accepted_indicators = {
        "FG",
        "SN",
        "TS"
    }

    # Investigate both relevant airports
    for station in sorted(airports):

        data = get_metar.invoke({
            "station": station,
            **window
        })

        for row in data.get("reports", []):

            indicators = set(
                row["indicators"]
            )

            if (

                row["station"] == station

                and accepted_indicators.intersection(
                    indicators
                )
            ):

                hits.append(
                    f"METAR:{station}:{row['obs_utc']}"
                )

    return {

        "weather_proven": (
            True
            if hits or weather_ids
            else None
        ),

        "metar_refs": hits
    }

def collect_occ_evidence(
    sector: dict
) -> dict:
    """Retrieve OCC evidence and identify possible corrections."""

    # Step 1: Determine UTC departure date
    day = _utc(
        sector["sched_dep_utc"]
    ).date().isoformat()

    # Step 2: Retrieve OCC records
    log = search_occ_log.invoke({
        "date": day,
        "text": sector["flight_no"]
    })

    hits = log.get("matches", [])

    # Step 3: Retrieve operational remarks
    remark = (
        sector.get("remarks") or ""
    ).lower()

    # Step 4: Combine the evidence for screening
    text = " ".join(

        [remark]

        + [
            hit["entry"].lower()
            for hit in hits
        ]
    )

    # Step 5: Identify OCC correction indicators
    correction = (
        "actual cause" in text
        or "recode pending" in text
    )

    # Step 6: Identify a potential bird strike
    bird = (
        "bird strike" in remark
        and "inspection required" in remark
    )

    # Step 7: Collect evidence references
    refs = [

        f"{log['source']}:{hit['line']}"

        for hit in hits
    ]

    if remark:

        refs.append(
            "ops.flights.remarks:"
            + sector["flight_id"]
        )

    # Step 8: Return findings
    return {

        "occ_reviewed": (
            bool(hits)
            and not correction
        ),

        "correction_flag": correction,

        "bird_candidate": bird,

        "refs": refs
    }

def build_evidence_reviews(
    flight_id: str
) -> tuple[dict, dict]:
    """Collect evidence for a flight and its previous sectors."""

    # ========================================================
    # Step 1: Retrieve flight and rotation evidence
    # ========================================================

    flight = get_delay_causes.invoke({
        "flight_id": flight_id
    })

    if flight.get("found") is not True:

        raise ValueError(
            flight.get(
                "error",
                "FLIGHT_UNAVAILABLE"
            )
        )

    reviews = {}

    later = None

    # ========================================================
    # Step 2: Build maximum three-sector investigation chain
    # ========================================================

    chain = (
        [flight]
        + flight.get("previous_sectors", [])[:3]
    )

    for sector in chain:

        sid = sector["flight_id"]

        # Prevent circular references
        if sid in reviews:

            break

        # ====================================================
        # Step 3: Collect OCC evidence
        # ====================================================

        review = collect_occ_evidence(
            sector
        )

        reviews[sid] = review

        # ====================================================
        # Step 4: Verify aircraft rotation
        # ====================================================

        if later:

            review["rotation_verified"] = (

                bool(sector.get("aircraft_reg"))

                and sector["aircraft_reg"]
                == later["aircraft_reg"]

                and sector["destination"]
                == later["origin"]

                and bool(
                    sector.get("first_door_open_utc")
                    and later.get("off_block_utc")
                )

                and _utc(
                    sector["first_door_open_utc"]
                ) <= _utc(
                    later["off_block_utc"]
                )
            )

        later = sector

        # ====================================================
        # Step 5: Calculate investigation window
        # ====================================================

        window = get_evidence_window(
            sector
        )

        # ====================================================
        # Step 6: Obtain airport ICAO codes
        # ====================================================

        airports = {

            get_airport_icao(
                sector["origin"]
            ),

            get_airport_icao(
                sector["destination"]
            )
        }

        if not window or None in airports:

            continue

        # ====================================================
        # Step 7: Collect ATFM evidence
        # ====================================================

        atc = collect_atc_evidence(
            sector,
            airports,
            window
        )

        # ====================================================
        # Step 8: Collect weather evidence
        # ====================================================

        weather = collect_weather_evidence(
            airports,
            window,
            atc["weather_ids"]
        )

        # ====================================================
        # Step 9: Combine structured findings
        # ====================================================

        review.update(
            window=window,
            **atc,
            **weather
        )

        # ====================================================
        # Step 10: Collect evidence references
        # ====================================================

        review["refs"].extend(

            "ATFM:" + regulation_id

            for regulation_id in atc["atc_ids"]
        )

        review["refs"].extend(
            weather["metar_refs"]
        )

    return flight, reviews