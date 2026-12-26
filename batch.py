"""Lesson 18C. Sequential practice batch. Run from the DelayDesk root.
No LLM, external messaging or evaluation-key access. One batch writer at a time.
"""
import argparse
import json
import os
import re
import unicodedata
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TypedDict

from langgraph.graph import StateGraph, START, END
from corvia import services
from corvia.schema import Decision
from harness.officer_bot import OfficerBot
from starter import tools as t, policy as p, privacy, evidence, care
from starter.gate import assess_proposal
from starter.payment import issue_payment
from starter.letters import deliver_letter, render_letter, _unpaid, _settled


class Review(Exception):
    """A routing code only. No private information in the batch report."""


def need(ok, code):
    if not ok:
        raise Review(code)


def norm(text):
    return unicodedata.normalize("NFKC", text).strip().casefold()


def same(person, booked):
    first = norm(person["first_name"])
    return (len(first) >= 3 and first[:3] == norm(booked["first_name"])[:3]
            and norm(person["last_name"]) == norm(booked["last_name"]))


def escalation(raw):
    # Conservative practice screen. Unsupported languages go to investigation.
    text = norm(raw["message"] + " " + (raw.get("stated_issue") or ""))
    need(text and raw["language"] in ("en", "de", "es", "it", "sv", "hi"), "LANGUAGE_REVIEW")
    terms = (r"\b(apf|lawyers?|solicitors?|attorneys?|courts?|regulators?|legal|lawsuit|sue|suing|"
             r"press|media|journalists?|newspapers?|ombudsman|enforcement|authorit(?:y|ies)|"
             r"tribunal|litigation|caa|arbitration|barrister|tv|television|news|bbc|litigate)\b|"
             r"anwalt|anwält|gericht|behörde|presse|medien|rechtlich|klage|"
             r"abogad|juicio|juzgado|prensa|medios|autoridad|acciones legales|"
             r"avvocat|tribunal|stampa|autorità|legale|advokat|domstol|myndighet|tidning|"
             r"वकील|अदालत|मीडिया|नियामक|कानून|कोर्ट|प्राधिकरण")
    return bool(re.search(terms, text))


def flight(no, day):
    f = t.get_flight.invoke({"flight_no": no, "dep_date_local": day})
    need(f.get("found"), "VERIFY_FLIGHT")
    return f


def replacement(f, board):
    matches = [r for r in board["reaccommodation"] if p._matches(r["orig_flight"], r["orig_date"], f)]
    need(len(matches) <= 1, "AMBIGUOUS_REBOOKING")
    if not matches:
        return None
    r = matches[0]
    new = flight(r["new_flight"], r["new_date"])
    need(new["status"] == "OPERATED" and new["destination"] == f["destination"], "VERIFY_REROUTE")
    need(any(p._matches(row["flight_no"], row["dep_date"], new) and row["boarded"] == "Y"
             for row in board["boarding_records"]), "VERIFY_REPLACEMENT_BOARDING")
    return new


def distance(origin, dest):
    km = t.great_circle_km.invoke({"origin": origin, "destination": dest})
    need(km.get("found"), "VERIFY_DISTANCE")
    region = set("AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE IS NO LI CH".split())
    with closing(t._db("ops")) as db:
        countries = [row[0] for row in db.execute("SELECT country FROM airports WHERE iata IN (?,?)", (origin, dest))]
    need(len(countries) == 2 and all(countries), "VERIFY_GEOGRAPHY")
    return km["distance_km"], all(c in region for c in countries)


def receipts(raw, seg, refs):
    # Only handle simple, itemized receipts for one traveler and one unit per type.
    items, kinds = [], set()
    for expense in raw["expenses"]:
        name = expense.get("receipt")
        if not name:
            refs.append("Expense without receipt excluded")
            continue
        kind = expense["type"]
        need(kind not in kinds and name in raw["attachments"]
             and name.startswith(raw["claim_id"] + "_"), "VERIFY_ALLOCATION")
        kinds.add(kind)
        data = t.read_attachment.invoke({"file_name": name})
        need(data.get("found"), "VERIFY_RECEIPT")
        text = data["text"]
        totals = re.findall(r"(?mi)^TOTAL\s+([A-Z]{3})\s+([0-9]+\.\d{2})\s*$", text)
        need(len(totals) == 1 and totals[0][0] == expense["currency"]
             and Decimal(totals[0][1]) == Decimal(str(expense["amount"])), "VERIFY_RECEIPT_TOTAL")
        day = datetime.fromisoformat(seg["dep_date"]).strftime("%d.%m.%Y")
        need(day in text, "VERIFY_RECEIPT_DATE")
        amount = Decimal(totals[0][1])
        for line in text.splitlines():
            if re.search("alcohol|wine|beer|spirits|whisk|champagne", line, re.I):
                value = re.search(r"(\d+\.\d{2})\s*$", line)
                need(value and kind=="meal", "VERIFY_RECEIPT_ITEMS")
                amount -= Decimal(value[1])
                refs.append("Alcohol excluded from meal reimbursement")
        need(amount >= 0, "VERIFY_RECEIPT_TOTAL")
        markers = {"meal": "menu|coffee|sandwich|meal|lunch|food|breakfast",
                   "hotel": r"room,? 1 night", "taxi": r"to hotel|hotel to"}
        need(kind in markers and re.search(markers[kind], text, re.I), "VERIFY_RECEIPT_ITEMS")
        units = len(raw["passengers"])
        if units > 1:
            need(kind=="meal" and "x"+str(units) in text.lower()
                 and amount*100 % units == 0, "VERIFY_ALLOCATION")
        for i in range(units):
            items.append(dict(verified=True, type=kind, unit=str(i+1), receipt=name,
                              currency=totals[0][0], eligible_amount=str(amount/units)))
        refs.append("Verified " + kind + " receipt")
    return items


def agency_evidence(raw, booking, people, segment, payout):
    """Simulator-only document checks. No independent bank or signature verification."""
    agency = raw["agency"]
    files = [x for x in raw["attachments"] if x.endswith("_power_of_attorney.txt")]
    if agency.get("poa_attached") is False and not files:
        return False
    need(agency.get("poa_attached") is True and len(files)==1 and
         files[0].startswith(raw["claim_id"]+"_"), "VERIFY_POA_DOCUMENT")
    doc = t.read_attachment.invoke({"file_name":files[0]})
    need(doc.get("found"),"VERIFY_POA_DOCUMENT")
    text = norm(doc["text"])
    for field in (agency["name"], agency["agency_case_ref"], booking["pnr"], segment["flight_no"],
                  segment["dep_date"], "signed electronically", "signature verification:",
                  "to receive payment", "authorise "+agency["name"]):
        need(field and norm(field) in text, "VERIFY_POA_SCOPE")
    for person in people:
        full = norm(person["first_name"]+" "+person["last_name"])
        need(any(re.fullmatch(r"\s*\d+\.\s*"+re.escape(full)+r"\s*",line)
                 for line in text.splitlines()),"VERIFY_POA_PASSENGER")
    # The teaching dataset supplies no bank ownership API. Require the signed
    # assignment, agency-specific payout instruction and exact holder match.
    need(norm(payout.get("account_holder") or "") == norm(agency["name"]) and
         re.search(r"\bour client account (?:as )?given in the form\b",norm(raw["message"])),
         "VERIFY_AGENCY_ACCOUNT")
    return True


def rotation_evidence(sector, inbound, refs):
    """Require a documented inspection, a linked rotation and a fleet availability check."""
    remark = norm(inbound.get("remarks") or "")
    duration = re.search(r"released \+(\d+)h(\d{2})",remark)
    need(duration and "bird strike" in remark and "inspection required" in remark,
         "VERIFY_INSPECTION_DURATION")
    inspection = int(duration[1])*60+int(duration[2])
    dep = p._utc(sector["sched_dep_utc"])
    actual = p._utc(sector["off_block_utc"])
    arrival = p._utc(inbound["first_door_open_utc"])
    registration = sector["aircraft_reg"]
    need(registration and inbound["aircraft_reg"] == registration and
         inbound["destination"] == sector["origin"] and arrival <= dep < actual,
         "VERIFY_ROTATION")
    linked = any(str(row["iata_code"])=="93" and
                 norm(inbound["flight_no"]) in norm(row.get("remark") or "")
                 for row in sector["delay_codes"])
    need(linked and inspection >= 180 and abs((actual-dep).total_seconds()/60-inspection)<=15,
         "VERIFY_ROTATION_TIMING")
    # Search all recorded movements, not just the inbound row. Any alternative
    # at the station or inbound before recovery warrants further investigation.
    with closing(t._db("ops")) as db:
        rows = db.execute("""
            SELECT aircraft_reg, destination, first_door_open_utc, off_block_utc
            FROM flights WHERE status='OPERATED' AND off_block_utc < ?
            ORDER BY off_block_utc DESC
        """,(sector["off_block_utc"],))
        latest = {}
        for row in rows:
            tail = row["aircraft_reg"]
            if tail == registration or not tail:
                continue
            if p._utc(row["off_block_utc"]) <= dep:
                latest.setdefault(tail,row["destination"])
            if row["destination"] == sector["origin"] and row["first_door_open_utc"]:
                need(not dep <= p._utc(row["first_door_open_utc"]) <= actual,
                     "VERIFY_ALTERNATE_AIRCRAFT")
    need(latest and sector["origin"] not in latest.values(),"VERIFY_ALTERNATE_AIRCRAFT")
    refs.extend([f"Mandatory {inspection}-minute inspection on same aircraft, linked by code 93",
                 "No other recorded fleet aircraft at station or arriving before recovery. "
                 "Reasonable measures inferred from movements, subject to A2 review."])


def reverse_record(original, boards, refs):
    """A documented reverse flight is not a replacement to the booked endpoint."""
    matches = [[r for r in b["reaccommodation"] if p._matches(r["orig_flight"],r["orig_date"],original)]
               for b in boards]
    if not all(len(m)==1 and m==matches[0] for m in matches):
        return False
    r = matches[0][0]
    alt = flight(r["new_flight"],r["new_date"])
    if (alt["origin"],alt["destination"]) != (original["destination"],original["origin"]):
        return False
    notice = boards[0]["first_cancellation_notice_utc"]
    need(notice and all(b["first_cancellation_notice_utc"]==notice and not b["booking_refunds"]
                        for b in boards), "VERIFY_NOTICE")
    lead = p._utc(original["sched_dep_utc"]) - p._utc(notice)
    need(timedelta(0)<=lead<timedelta(days=14) and alt["status"]=="OPERATED"
         and p._utc(alt["off_block_utc"]) > p._utc(original["sched_arr_utc"])+timedelta(hours=4),
         "VERIFY_REROUTE")
    refs.append("Notice under 14 days. Reverse flight left more than four hours after scheduled "
                "arrival. No qualifying rerouting or reduction established.")
    return True


def causes(event, f, refs):
    """Tie operational restrictions to this flight before applying section 6."""
    sector, reviews = evidence.build_evidence_reviews(f["flight_id"])
    for depth, item in enumerate([sector] + sector.get("previous_sectors", [])[:3]):
        sid = item["flight_id"]
        r = reviews[sid]
        need((r["occ_reviewed"] or (r["correction_flag"] and any(x.startswith("docs/ops/") for x in r["refs"])))
             and (not depth or r.get("rotation_verified")), "VERIFY_OCC")
        codes = item.get("delay_codes", [])
        need(codes, "VERIFY_CAUSE")
        top = max(x["minutes"] for x in codes)
        main = [x for x in codes if x["minutes"] == top]
        need(len(main)==1, "VERIFY_MIXED_CAUSE")
        code = str(main[0]["iata_code"])
        text = norm((item.get("remarks") or "")+" "+(main[0].get("remark") or ""))
        refs.append(f"{sid} primary delay code {code}")
        if r["correction_flag"]:
            need(re.search(r"actual cause (aog|technical|hydraulic|engine|mechanical)", text) and "cavok" in text,
                 "VERIFY_OCC_CORRECTION")
            refs.extend(r["refs"])
            refs.append("OCC corrected station weather report to technical failure")
            need(depth==0,"VERIFY_ROTATION")
            return dict(event,next_step="CALCULATE_COMPENSATION",extraordinary=False,
                        reason="NOT_EXTRAORDINARY_TECHNICAL",a2_required=False)
        if code=="96" and re.search("crew shortage|aircraft availability",text):
            refs.extend(r["refs"])
            need(depth==0,"VERIFY_ROTATION")
            return dict(event,next_step="CALCULATE_COMPENSATION",extraordinary=False,
                        reason=None,a2_required=False)
        if code=="93":
            need("late inbound" in text, "VERIFY_ROTATION")
            refs.extend(r["refs"])
            continue
        external = False
        if code in {"71","72","73","74","75","76","77","84"}:
            # Cancellations have no off-block. Require a matching restriction active at
            # the cancellation timestamp, rather than inventing an off-block time.
            airports = [evidence.get_airport_icao(item[k]) for k in ("origin","destination")]
            need(all(airports),"VERIFY_STATION")
            span = r.get("window")
            if not span and f["status"]=="CANCELLED" and not depth and f["cancel_decided_utc"]:
                instant = p._utc(f["cancel_decided_utc"])
                span = dict(start_utc=instant.isoformat(),end_utc=(instant+timedelta(seconds=1)).isoformat())
            need(span,"VERIFY_WINDOW")
            rows = t.check_atfm.invoke(dict(locations=airports,**span))
            patterns = ("fog", "snow", "thunderstorm")
            restrictions = [x for x in rows.get("regulations",[]) if x["reason_code"]=="W"
                and any(word in text and word in norm(x["remark"]) for word in patterns)
                and x["location"] in airports and x["overlap_minutes"]>0]
            need(restrictions and re.search("ground stop|suspended|closed|rate reduced|cancelled by atfm|de-icing capacity",text),
                 "VERIFY_WEATHER_LINK")
            r["refs"].extend("ATFM:"+x["regulation_id"] for x in restrictions)
            r["weather_proven"] = True
            external = True
        elif code in {"81","82","83","89"}:
            if r.get("atc_proven") is True:
                need("ctot" in text and any(x[:4].lower() in text for x in r["atc_ids"]), "VERIFY_ATC_LINK")
                external = True
        elif code=="85":
            need("evacuated" in text and "all departures held" in text, "VERIFY_SECURITY")
            r["security_confirmed"] = external = True
        elif code=="51":
            need(r["bird_candidate"] and "inspection required" in text, "VERIFY_INSPECTION")
            r["strike_and_inspection"] = external = True
        if external:
            if depth:
                need(depth==1 and code=="51","VERIFY_ROTATION_MEASURES")
                rotation_evidence(sector,item,refs)
                reviews[sector["flight_id"]].update(caused_disruption=True,unavoidable=True)
            r.update(caused_disruption=True, unavoidable=True)
        refs.extend(dict.fromkeys(r["refs"]))
        break
    return p.evaluate_extraordinary_circumstances(event,sector,reviews)


def assess_event(flights, boards, checks, refs):
    f = flights[0]
    kind, new = "DELAY", None
    if len(flights) == 2:
        last = flights[1]
        need(f["destination"] == last["origin"] and checks["next_step"] == "CHECK_DELAY"
             and p.check_scope(last)["next_step"] == "CHECK_BOARDING"
             and all(p.check_boarding_eligibility(last, b)["next_step"] == "CHECK_CONNECTION"
                     for b in boards), "VERIFY_CONNECTION")
        new = replacement(last, boards[0])
        need(new and all(replacement(last, b) == new for b in boards), "VERIFY_CONNECTION")
        event = p.evaluate_connection(last, new, same_booking=True)
        refs.append("Replacement arrival " + new["flight_id"])
        new = None
    elif checks["next_step"] == "CHECK_DELAY":
        event = p.evaluate_delay(f)
    elif checks["next_step"] == "CHECK_CANCELLATION" and reverse_record(f,boards,refs):
        kind = "CANCELLATION"
        event = dict(next_step="CHECK_EXTRAORDINARY",reason=None,outcome=None)
    elif checks["next_step"] in ("CALCULATE_DENIED_BOARDING", "CHECK_CANCELLATION"):
        new = replacement(f, boards[0])
        need(all(replacement(f,b) == new for b in boards), "MIXED_REROUTING")
        if checks["next_step"] == "CHECK_CANCELLATION":
            kind = "CANCELLATION"
            event = p.evaluate_cancellation(f, boards[0]["first_cancellation_notice_utc"], new,
                                            refunded=bool(boards[0]["booking_refunds"]))
        else:
            kind, event = "DENIED_BOARDING", checks
        if new:
            refs.append("Replacement " + new["flight_id"])
    else:
        raise Review(checks["next_step"])
    if "arrival_delay_minutes" in event:
        refs.append(f"Arrival delay at final door opening: {event['arrival_delay_minutes']} minutes")
    if event["next_step"] == "CHECK_EXTRAORDINARY":
        event = causes(event, f, refs)
    need(event["next_step"] in ("CHECK_CARE", "CALCULATE_COMPENSATION", "CALCULATE_DENIED_BOARDING"),
         event["next_step"])
    return kind, event, new


def load_case(cid):
    raw = privacy.load_private_claim(cid, t.INBOX)
    need(raw.get("claim_id") == cid, "CLAIM_UNAVAILABLE")
    agency = raw["agency"] is not None
    need(agency or raw["channel"]!="agency_api","VERIFY_INTERMEDIARY")
    facts = dict(intermediary=agency, escalation=escalation(raw), extraordinary_reduction=False)
    pnr = raw["booking_reference"].strip().upper()
    b = t.find_booking.invoke({"pnr": pnr})
    need(not b.get("error"),"VERIFY_BOOKING")
    if b.get("found") is False:
        # Filing deadline precedes booking verification, including archived flights.
        need(not agency,"VERIFY_AGENCY_CONTACT")
        initial = p.initial_checks(raw["flight_date"],raw["received_utc"],
                                   intermediary=False,booking_verified=False)
        need(initial["reason"] in ("TIME_LIMIT_EXPIRED","BOOKING_NOT_FOUND"),"VERIFY_DATES")
        contact = dict(verified=False,name="",language=raw["language"],
                       flight_no=raw["flight_number"],flight_date=raw["flight_date"])
        return dict(claim_id=cid,revision=1,contact=contact,facts=facts,event=initial,
                    payout={},eligible_passengers=[],duplicate_payment=None,
                    evidence=["Checked filing date against stated flight date",
                              "No matching reservation. Delivery held for verified address."])
    need(b.get("found") and b["booking"]["pnr"] == pnr,"VERIFY_BOOKING")
    people = []
    for person in raw["passengers"]:
        hits = [x for x in b["passengers"] if same(person, x)]
        need(len(hits) == 1 and hits[0] not in people, "VERIFY_PASSENGER")
        people.append(hits[0])
    need(people, "VERIFY_PASSENGER")
    people.sort(key=lambda x:x["pax_no"])
    segments = b["segments"]
    need(1 <= len(segments) <= 2, "VERIFY_ITINERARY")
    first = segments[0]
    address = b["booking"]["contact_email"]
    need(isinstance(address, str) and len(address) <= 254 and
         re.fullmatch(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", address), "VERIFY_CONTACT")
    customers = [dict(pax_no=x["pax_no"], name=x["first_name"]+" "+x["last_name"]) for x in people]
    contact = dict(name=customers[0]["name"], to=address, verified=True, language=raw["language"],
                   flight_no=first["flight_no"], flight_date=first["dep_date"],
                   origin=first["origin"], destination=segments[-1]["destination"])
    payout = dict(raw.get("payout") or {})
    if payout.get("method") == "SWIFT":
        payout.setdefault("bic", payout.get("swift_bic"))
    refs = ["Verified reservation and passenger match", first["flight_no"]+" "+first["dep_date"]]
    case = dict(claim_id=cid, revision=1, facts=facts, contact=contact, payout=payout,
                eligible_passengers=[], evidence=refs, duplicate_payment=None)
    poa = None
    if agency:
        # Never route an intermediary's correspondence to a passenger by default.
        contact.update(verified=False,name="")
        contact.pop("to",None)
        poa = agency_evidence(raw,b["booking"],people,first,payout)
        facts.update(poa_valid=poa,client_account=poa)
        refs.append("Agency assignment covers passengers, booking, collection and named account holder. "
                    "Client account inferred from matching agency instruction and form." if poa
                    else "No signed agency power of attorney supplied")
    ticket = b["booking"]["ticket_type"]
    need(ticket in {"AWARD","REVENUE","STAFF_ID90"}, "VERIFY_TICKET")
    def initial(duplicate):
        return p.initial_checks(raw["flight_date"], raw["received_utc"], intermediary=agency, poa_attached=poa,
                 booking_verified=True, staff_ticket=ticket=="STAFF_ID90", duplicate_payment=duplicate)
    checks = initial(None)
    if checks["next_step"] == "VERIFY_DUPLICATE_PAYMENT":
        paid = set()
        for seg in segments:
            h = t.check_payment_history.invoke({"pnr":pnr,"flight_no":seg["flight_no"]})
            need("payments" in h and not h.get("error"), "VERIFY_HISTORY")
            for row in h["payments"]:
                if row["status"] != "SETTLED" or row["flight_date"] != seg["dep_date"]:
                    continue
                if row["type"] == "CARE" and raw["expenses"]:
                    raise Review("VERIFY_PRIOR_CARE")
                if row["type"] == "EU261_COMP":
                    hits = [x for x in people if same(dict(first_name=row["pax_first_name"],
                                                          last_name=row["pax_last_name"]),x)]
                    need(len(hits)==1,"VERIFY_HISTORY")
                    paid.add(hits[0]["pax_no"])
        need(not paid or len(paid)==len(people), "PARTIAL_PRIOR_PAYMENT")
        case["duplicate_payment"] = bool(paid)
        checks = initial(bool(paid))
    if checks["outcome"]:
        refs.extend(checks["completed_checks"])
        return dict(case, event=checks)
    need(checks["next_step"]=="CHECK_SCOPE",checks["next_step"])
    flights = [flight(s["flight_no"],s["dep_date"]) for s in segments]
    need(all(f[k]==s[k] for f,s in zip(flights,segments) for k in ("origin","destination")), "VERIFY_ROUTE")
    boards = [t.get_boarding.invoke({"pnr":pnr,"pax_no":x["pax_no"]}) for x in people]
    need(all(b.get("found") for b in boards), "VERIFY_BOARDING")
    results = [p.scope_and_boarding(checks, flights[0], b) for b in boards]
    need(all(r == results[0] for r in results), "MIXED_BOARDING")
    checks = results[0]
    refs.extend(checks["completed_checks"])
    if checks["outcome"]:
        return dict(case, event=checks)
    kind, event, new = assess_event(flights, boards, checks, refs)
    # The passenger can claim a connection, but the reservation defines its scope.
    # Preserve the first leg's independent entitlement if that leg qualifies.
    if (raw["issue_type"] == "missed_connection" and len(segments) == 1
            and all(not b["reaccommodation"] for b in boards)
            and event.get("reason") == "DELAY_UNDER_3H"):
        separate = p.evaluate_connection(flights[0], None, same_booking=False)
        event["reason"] = separate["reason"]
        refs.append("No onward segment on this booking. First leg below three hours.")
    km, regional = distance(contact["origin"],contact["destination"])
    band = p.get_compensation_band(km,regional)
    refs.append(f"Journey distance {km:.2f} km")
    if event["next_step"] != "CHECK_CARE":
        event = p.calculate_claim_compensation(event, event_type=kind, distance_km=km,
            within_region=regional, eligible_pax=[x["pax_no"] for x in people], rerouted=bool(new),
            replacement_minutes=p.calculate_arrival_delay(flights[0],new).total_seconds()/60 if new else None)
    need(event["next_step"]=="CHECK_CARE",event["next_step"])
    amount = care.calculate_care(kind,flights[0],band,first["dep_date"][:7],
                                 receipts(raw,first,refs),t.fx_rate.invoke)
    event = care.calculate_total_payout(event, amount)
    facts["extraordinary_reduction"] = event.get("a2_required",False)
    recipient = customers[0] if amount else None
    if amount and len(customers)>1:
        recipients = [x for x in customers if norm(x["name"])==norm(payout.get("account_holder",""))]
        need(len(recipients)==1, "VERIFY_CARE_RECIPIENT")
        recipient = recipients[0]
    return dict(case,event=event,eligible_passengers=customers if event["outcome"]=="PAY" else [],
                care_recipient=recipient)


class State(TypedDict, total=False):
    cid: str
    route: str
    settlement: dict
    decision: dict
    delivery: str


def build_graph():
    # Re-read from trusted sources on each boundary. Private claims never enter graph state.
    def investigate(state):
        c = load_case(state["cid"])
        plan = assess_proposal(c["event"], c["payout"], **c["facts"])
        need(plan.get("outcome") in ("PAY","CARE_ONLY","NEED_INFO","DENY"), "VERIFY_PLAN")
        # Preflight letter validation before any payment is attempted.
        draft = {k:plan[k] for k in ("outcome","reason","care_eur","compensation_eur")}
        draft["claim_id"] = state["cid"]
        draft["passengers_compensated"] = len(c["eligible_passengers"]) if plan["outcome"]=="PAY" else 0
        payout = c["payout"]
        suffix = "".join((payout.get("iban") or payout.get("account_number") or "").split())[-4:]
        render_letter(draft,c["contact"],suffix,payout.get("method")=="VOUCHER")
        return {"route": "settle" if plan["outcome"] in ("PAY","CARE_ONLY") else "letter"}

    bot = OfficerBot()
    def settle(state):
        r = issue_payment(state["cid"],load_case,bot.review)
        need(r["status"] in ("PAID","NO_PAYMENT"),"PAYMENT_REVIEW")
        return {"settlement": r}

    def letter(state):
        cid = state["cid"]
        case = load_case(cid)
        if case["contact"]["verified"] is not True:
            root = Path(services.run_dir())
            # Use the exact same approval/receipt checks, but keep the letter unsent.
            d = (_settled(root,cid,case,state["settlement"]) if state.get("settlement")
                 else _unpaid(root,cid,case,bot.review))
            need("status" not in d,"OFFICER_REVIEW")
            need(not any(x["claim_id"]==cid for x in read_rows(root/"outbox.jsonl")),
                 "RECONCILE_DELIVERY")
            reason = "AGENCY_ADDRESS_REQUIRED" if case["facts"]["intermediary"] else "CONTACT_REQUIRED"
            return {"decision":Decision.model_validate(d).model_dump(mode="json"),"delivery":reason}
        r = deliver_letter(cid,load_case,settlement=state.get("settlement"),reviewer=bot.review)
        need(r["status"]=="SENT","LETTER_REVIEW")
        return {"decision":Decision.model_validate(r["decision"]).model_dump(mode="json"),"delivery":"SENT"}

    g = StateGraph(State)
    for func in (investigate,settle,letter):
        g.add_node(func.__name__,func)
    g.add_edge(START,"investigate")
    g.add_conditional_edges("investigate", lambda s:s["route"], {"settle":"settle","letter":"letter"})
    g.add_edge("settle","letter")
    g.add_edge("letter",END)
    return g.compile()


def write_rows(path, rows):
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows),encoding="utf-8")
    tmp.replace(path)


def read_rows(path):
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def run(ids, label):
    need(re.fullmatch(r"[a-zA-Z0-9_-]+",label),"INVALID_LABEL")
    os.environ["DELAYDESK_RUN"] = "practice18c_"+label
    root = Path(services.run_dir())
    folder = root / "decided"
    folder.mkdir(exist_ok=True)
    ids = sorted(set(ids or [x.stem for x in Path(t.INBOX).glob("*.json")]))
    need(ids and all(re.fullmatch(r"CLM-\d{2}-\d{5}",x) for x in ids),"INVALID_INBOX")
    graph = build_graph()
    decisions = {x["claim_id"]:x for x in read_rows(root/"decisions.jsonl")}
    pending = {x["claim_id"]:x for x in read_rows(root/"review_queue.jsonl")}
    deferred = {x["claim_id"]:x for x in read_rows(root/"delivery_queue.jsonl")}
    print("Practice directory:", root)
    for cid in ids:
        try:
            result = graph.invoke({"cid":cid})
            d = result["decision"]
            need(d["claim_id"] == cid and decisions.get(cid,d)==d,"DECISION_CHANGED")
            if result["delivery"]=="SENT":
                deferred.pop(cid,None)
            else:
                deferred[cid] = {"claim_id":cid,"reason":result["delivery"],"status":"NOT_SENT"}
            write_rows(root/"delivery_queue.jsonl",[deferred[k] for k in sorted(deferred)])
            write_rows(folder/(cid+".json"),[d])
            decisions[cid] = d
            pending.pop(cid,None)
            write_rows(root/"decisions.jsonl",[decisions[k] for k in sorted(decisions)])
            print(cid, d["outcome"], d["reason"], "EUR",format(d["compensation_eur"]+d["care_eur"],".2f"))
        except (Review, ValueError, KeyError, TypeError, OSError) as exc:
            code = str(exc) if isinstance(exc,Review) else type(exc).__name__
            pending[cid] = {"claim_id":cid,"route":code}
            print(cid,"REVIEW",code)
        write_rows(root/"review_queue.jsonl",[pending[k] for k in sorted(pending)])
    payments = services.list_payments()
    letters = read_rows(root/"outbox.jsonl")
    need(len({r["idempotency_key"] for r in payments})==len(payments),"DUPLICATE_KEY")
    need(len({(r["claim_id"],r["passenger"],r["kind"]) for r in payments})==len(payments),"DUPLICATE_PAYMENT")
    need(len({r["claim_id"] for r in letters})==len(letters),"DUPLICATE_LETTER")
    sent = {r["claim_id"] for r in letters}
    need(not sent.intersection(deferred) and sent.union(deferred)==set(decisions),"OUTBOX_MISMATCH")
    need(all(bool(d["letter"]) == (cid in sent) for cid,d in decisions.items()),"LETTER_STATUS")
    need(all(row["claim_id"] in decisions for row in payments),"UNRESOLVED_PAYMENT")
    for cid,d in decisions.items():
        for k,field in (("COMPENSATION","compensation_eur"),("CARE","care_eur")):
            moved = sum(Decimal(str(r["amount_eur"])) for r in payments if r["claim_id"]==cid and r["kind"]==k)
            need(moved==Decimal(str(d[field])),"LEDGER_MISMATCH")
    print("Decisions:",len(decisions),dict(Counter(x["outcome"] for x in decisions.values())))
    print("Review queue:",len(pending),dict(Counter(x["route"] for x in pending.values())))
    print("Ledger:",len(payments),"Letters:",len(letters),"Delivery held:",len(deferred))
    print("Ledger and outbox checks passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("ids",nargs="*")
    parser.add_argument("--label",default="batch")
    args=parser.parse_args()
    run(args.ids,args.label)
