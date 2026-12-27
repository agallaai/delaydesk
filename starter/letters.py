"""DelayDesk v5 T1-T5. Internal workflow entry point: deliver_letter.

load_case(cid) returns the trusted payment case plus a private 'contact' dict.
Use verified recipient and itinerary records. Never expose this function as a
model tool. The outbox is Corvia's local simulation, not an SMTP server.
"""
import json
import re
import sqlite3
from contextlib import closing
from copy import deepcopy
from datetime import date
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from corvia import services
from corvia.schema import Decision
from starter.gate import assess_proposal
from starter.officer_flow import build_review_graph, needs_officer
from starter.payment import allocations, cents, digest, prepare, reconcile


class LetterBlocked(ValueError):
    pass


def check(ok, message):
    if not ok:
        raise LetterBlocked(message)


PAY = {
    "ELIGIBLE_DELAY": ("Your flight arrived late.", "Ihr Flug kam verspätet an."),
    "ELIGIBLE_CANCELLATION": ("Your flight was cancelled.", "Ihr Flug wurde annulliert."),
    "ELIGIBLE_DENIED_BOARDING": ("You were denied boarding against your will.", "Ihnen wurde die Beförderung gegen Ihren Willen verweigert."),
    "REDUCED_50_LONGHAUL_3_4H": ("The long-haul arrival delay was between three and four hours, so the amount is reduced by half.", "Bei diesem Langstreckenflug betrug die Ankunftsverspätung drei bis unter vier Stunden. Daher halbiert sich der Betrag."),
    "REDUCED_50_REROUTE": ("Your replacement flight arrived within the Article 7(2) time limit, so the amount is reduced by half.", "Ihr Ersatzflug kam innerhalb der Frist nach Artikel 7 Absatz 2 an. Daher halbiert sich der Betrag."),
    "NOT_EXTRAORDINARY_TECHNICAL": ("A technical problem disrupted your journey.", "Ein technisches Problem beeinträchtigte Ihre Reise."),
    "NOT_EXTRAORDINARY_OWN_STRIKE": ("A strike by our staff disrupted your journey.", "Ein Streik unseres Personals beeinträchtigte Ihre Reise."),
}
INFO = {
    "MISSING_POA": ("a power of attorney signed by every passenger you represent", "eine von allen vertretenen Fluggästen unterschriebene Vollmacht"),
    "BOOKING_NOT_FOUND": ("your six-character booking reference and the names exactly as booked", "Ihren sechsstelligen Buchungscode und die Namen genau wie in der Buchung"),
    "INVALID_BANK_DETAILS": ("valid bank details for the transfer, including a valid IBAN for SEPA", "gültige Bankdaten für die Überweisung, bei SEPA eine gültige IBAN"),
}
EXTRA = {
    "EXTRAORDINARY_WEATHER": ("unsafe weather conditions", "gefährlicher Wetterbedingungen"),
    "EXTRAORDINARY_ATC": ("air traffic control restrictions", "Beschränkungen der Flugsicherung"),
    "EXTRAORDINARY_BIRD_STRIKE": ("a bird strike", "eines Vogelschlags"),
    "EXTRAORDINARY_SECURITY": ("a security incident", "eines Sicherheitsvorfalls"),
    "EXTRAORDINARY_KNOCK_ON": ("an extraordinary disruption on the same aircraft's previous flight", "einer außergewöhnlichen Störung beim vorherigen Flug desselben Flugzeugs"),
}
REFUSAL = {
    "DELAY_UNDER_3H": ("7", "The arrival delay at your final destination was less than three hours.", "Die Verspätung am Endziel betrug weniger als drei Stunden."),
    "CANCELLATION_NOTICE_14D": ("5(1)(c)", "You were notified at least 14 days before departure.", "Sie wurden mindestens 14 Tage vor Abflug informiert."),
    "REROUTE_WITHIN_LIMITS": ("5(1)(c)", "The replacement journey met the applicable time limits.", "Die Ersatzbeförderung hielt die geltenden Fristen ein."),
    "VOLUNTARY_DENIED_BOARDING": ("4(1)", "You voluntarily gave up your seat. The agreed benefits still apply.", "Sie haben freiwillig auf Ihren Platz verzichtet. Die vereinbarten Leistungen bleiben bestehen."),
    "DENIED_BOARDING_DOCUMENTS": ("2(j)", "The required travel documents were missing or invalid.", "Die erforderlichen Reisedokumente fehlten oder waren ungültig."),
    "NOT_PRESENTED": ("3(2)", "You arrived after the boarding gate closed.", "Sie erreichten das Gate nach Ende des Einsteigens."),
    "NOT_ON_FLIGHT": ("3(2)", "Our records show no check-in or boarding for this flight.", "Für diesen Flug ist weder ein Check-in noch ein Einstieg verzeichnet."),
    "STAFF_TICKET": ("3(3)", "Your staff fare was unavailable to the public.", "Ihr Mitarbeitertarif war nicht öffentlich verfügbar."),
    "NOT_IN_SCOPE": ("3(1)(b)", "This flight arrived from outside the covered area and was operated by a non-EU carrier.", "Dieser Flug startete außerhalb des Geltungsbereichs und wurde von einer Fluggesellschaft aus einem Drittstaat durchgeführt."),
    "ALREADY_PAID": ("7", "We have already paid compensation for this booking and flight.", "Die Ausgleichszahlung für diese Buchung und diesen Flug wurde bereits geleistet."),
    "TIME_LIMIT_EXPIRED": ("7", "The three-year filing period for this compensation claim has expired.", "Die dreijährige Frist für diesen Ausgleichsanspruch ist abgelaufen."),
    "SEPARATE_BOOKINGS": ("2(h)", "Your connecting flight was on a separate booking.", "Ihr Anschlussflug wurde separat gebucht."),
    "OPERATED_BY_PARTNER": ("3(5)", "Corvia sold this flight, but Tejaswi Airlines operated it. Please send your claim to Tejaswi Airlines at customer.relations@tejaswi-air.example.", "Corvia hat den Flug verkauft. Verantwortlich ist die ausführende Gesellschaft Tejaswi Airlines. Bitte senden Sie Ihren Antrag an customer.relations@tejaswi-air.example."),
}


def render_letter(decision, contact, account_suffix=None, voucher=False):
    """Pure preview. Never passes raw complaint, evidence or bank details into prose."""
    d = Decision.model_validate(decision)
    cid, reason = d.claim_id, d.reason
    check(re.fullmatch(r"[A-Za-z0-9-]{1,48}", cid), "Invalid claim ID")
    lang = contact["language"].lower().replace("_", "-").split("-")[0]
    de = lang == "de"
    def tr(en, german):
        return german if de else en
    def money(n):
        text = f"{n // 100}.{n % 100:02d}"
        return "EUR " + (text.replace(".", ",") if de else text)

    comp, care, count = cents(d.compensation_eur), cents(d.care_eur), d.passengers_compensated
    check(count >= 0 and (comp > 0) == (count > 0) == (d.outcome == "PAY")
          and (comp + care > 0) == (d.outcome in ("PAY", "CARE_ONLY")), "Outcome mismatch")
    name = contact.get("name", "")
    check(isinstance(name, str) and len(name) <= 90 and all(c.isalpha() or c in " -.'’" for c in name),
          "Invalid addressee")
    parts = [tr(f"Dear {name}," if name else "Dear customer,", f"Guten Tag {name}," if name else "Guten Tag,")]
    if lang not in ("en", "de"):
        parts.append("We are replying in English because we currently provide letters in English and German.")
    subject = tr(f"Your claim {cid}", f"Ihr Antrag {cid}")
    if d.outcome == "NEED_INFO":
        check(reason in INFO, "Unsupported information request")
        template = "T4"
        subject += tr(" – more information needed", " – weitere Angaben erforderlich")
        item = tr(*INFO[reason])
        parts.append(tr(f"To decide your claim, we need {item}. Please reply to this email. We will decide within 14 days of receiving your reply.",
                        f"Für die Bearbeitung benötigen wir {item}. Bitte antworten Sie auf diese E-Mail. Wir entscheiden innerhalb von 14 Tagen nach Eingang Ihrer Antwort."))
    else:
        flight = contact["flight_no"]
        check(re.fullmatch(r"[A-Z0-9]{2,3} ?[0-9]{1,4}", flight), "Invalid flight")
        day = date.fromisoformat(contact["flight_date"]).isoformat()
        parts.append(tr(f"Thank you for your claim about flight {flight} on {day}.",
                        f"Vielen Dank für Ihren Antrag zu Flug {flight} am {day}."))
        if comp:
            check(reason in PAY and comp % count == 0, "Inconsistent compensation")
            template = "T1"
            subject += tr(" – compensation approved", " – Ausgleich genehmigt")
            a, b = contact["origin"], contact["destination"]
            check(all(re.fullmatch("[A-Z]{3}", x) for x in (a, b)), "Invalid route")
            parts.append(tr(f"We checked the records for your journey from {a} to {b}.",
                            f"Wir haben die Unterlagen für Ihre Reise von {a} nach {b} geprüft.") + " " + tr(*PAY[reason]))
            parts.append(tr(f"Under Article 7 of Regulation (EC) No 261/2004, compensation is {money(comp//count)} per passenger. For {count} passenger(s), the total compensation is {money(comp)}.",
                            f"Nach Artikel 7 der Verordnung (EG) Nr. 261/2004 beträgt der Ausgleich {money(comp//count)} pro Person. Für {count} Person(en) sind es insgesamt {money(comp)}."))
        else:
            subject += tr(" – our decision", " – unsere Entscheidung")
            if reason in EXTRA:
                template = "T3"
                why = tr(*EXTRA[reason])
                parts.append(tr(f"Your flight was disrupted because of {why}. Even with all reasonable measures, we could not have avoided the disruption. Under Article 5(3) of Regulation (EC) No 261/2004, compensation is not due. Your right to care still applies.",
                                f"Ihr Flug war wegen {why} beeinträchtigt. Auch mit allen zumutbaren Maßnahmen war die Störung nicht zu vermeiden. Nach Artikel 5(3) der Verordnung (EG) Nr. 261/2004 besteht kein Ausgleichsanspruch. Ihr Recht auf Betreuung bleibt bestehen."))
                if not care:
                    parts.append(tr("Please send receipts for meals or hotel costs you paid while waiting.",
                                    "Bitte senden Sie uns Belege für Mahlzeiten oder Hotelkosten während der Wartezeit."))
            else:
                check(reason in REFUSAL, "Unsupported refusal")
                template = "T5" if reason == "OPERATED_BY_PARTNER" else "T2"
                article, en, german = REFUSAL[reason]
                parts.append(tr("We are sorry that we cannot pay compensation. ", "Leider können wir keinen Ausgleich zahlen. ")
                             + tr(en, german) + tr(f" The relevant provision is Article {article} of Regulation (EC) No 261/2004.",
                                                 f" Maßgeblich ist Artikel {article} der Verordnung (EG) Nr. 261/2004."))
        if care:
            parts.append(tr(f"We will reimburse {money(care)} of your expenses.", f"Wir erstatten Ihnen Auslagen von {money(care)}."))
        if comp + care:
            total = money(comp + care)
            if voucher:
                parts.append(tr(f"As agreed, you will receive a voucher for {total}.", f"Wie vereinbart erhalten Sie einen Gutschein über {total}."))
            else:
                check(isinstance(account_suffix, str) and re.fullmatch("[A-Za-z0-9]{4}", account_suffix), "Missing account suffix")
                parts.append(tr(f"We will transfer {total} to the account ending in {account_suffix} within 7 working days.",
                                f"Wir überweisen {total} innerhalb von 7 Werktagen auf das Konto mit den Endziffern {account_suffix}."))
        if not comp:
            parts.append(tr("If you disagree, you may contact the Austrian passenger rights agency ",
                            "Bei Einwänden wenden Sie sich bitte an die ") + "apf (Agentur für Passagier- und Fahrgastrechte, www.apf.gv.at).")
    parts.append(tr("Kind regards,\nPassenger Claims Unit, Corvia Airways", "Mit freundlichen Grüßen\nFluggastrechte-Team, Corvia Airways"))
    return {"template": template, "subject": subject, "body": "\n\n".join(parts)}


def _settled(root, cid, case, settlement):
    """Read only. Never call issue_payment or trust a caller's PAID flag."""
    proposal, people, binding = prepare(cid, case)
    d = Decision.model_validate(settlement["decision"]).model_dump(mode="json")
    check(d["claim_id"] == cid and settlement["status"] in ("PAID", "NO_PAYMENT"), "Settlement incomplete")
    items = allocations(d, people, case)
    check(bool(items) == (settlement["status"] == "PAID"), "Settlement status mismatch")
    path = root / "payment_journal.sqlite"
    check(path.is_file(), "Missing payment journal")
    with closing(sqlite3.connect(path)) as db:
        record = db.execute("SELECT binding,intent,receipts FROM intents WHERE cid=?", (cid,)).fetchone()
    check(record and record[0] == binding and record[1] == digest([binding, d, items])
          and record[2] is not None, "Decision differs from authorized settlement")
    found = reconcile(cid, items, case["payout"])
    check(found.keys() == items.keys() and json.loads(record[2]) == found
          and settlement["payment_ids"] == [found[k] for k in items], "Unconfirmed receipts")
    check(not needs_officer(proposal["plan"]) or
          (d["officer_reviewed"] and d["officer_action"] in ("approve", "edit")), "Missing sign-off")
    return d


def _unpaid(root, cid, case, reviewer):
    check(not services.list_payments(cid), "Existing payment requires reconciliation")
    journal = root / "payment_journal.sqlite"
    if journal.exists():
        with closing(sqlite3.connect(journal)) as db:
            check(not db.execute("SELECT 1 FROM intents WHERE cid=?", (cid,)).fetchone(),
                  "Existing settlement requires original decision")
    plan = assess_proposal(case["event"], case.get("payout"), **case["facts"])
    check(plan.get("outcome") in ("DENY", "NEED_INFO"), "Use a verified settlement")
    needs_officer(plan)
    check(case["evidence"] and type(case["revision"]) is int and case["revision"] > 0, "Missing review evidence")
    proposal = dict(claim_id=cid, plan=plan, evidence=case["evidence"], passengers_compensated=0,
                    revision=case["revision"])
    cfg = {"configurable": {"thread_id": cid}}
    with SqliteSaver.from_conn_string(str(root / "letter_reviews.sqlite")) as saver:
        graph = build_review_graph(saver)
        state = graph.get_state(cfg)
        if not state.values:
            graph.invoke({"proposal": proposal}, cfg)
            state = graph.get_state(cfg)
        check(state.values.get("proposal") == proposal, "Review proposal changed")
        if state.interrupts:
            check(len(state.interrupts) == 1, "Unexpected review count")
            request = state.interrupts[0].value
            if reviewer is None:
                return {"status": "PENDING", "request": request}
            graph.invoke(Command(resume=reviewer(cid, deepcopy(request))), cfg)
            state = graph.get_state(cfg)
        check(not state.next and not state.interrupts, "Review incomplete")
        result = state.values
        if result["status"] == "REVALIDATE":
            candidate = result["candidate"]
            if candidate["outcome"] in ("PAY", "CARE_ONLY"):
                return {"status": "SETTLEMENT_REQUIRED", "candidate": candidate}
            check(cents(candidate["compensation_eur"]) == cents(candidate["care_eur"]) == 0,
                  "Inconsistent edit")
            return Decision(**candidate, claim_id=cid, evidence=case["evidence"],
                            officer_reviewed=True, officer_action="edit").model_dump(mode="json")
        if result["status"] == "REJECTED":
            return {"status": "REJECTED"}
        check(result["status"] == "READY", "Unresolved review")
        return result["decision"]


def _deliver_once(root, cid, to, letter, d):
    """Persist intent before calling Corvia. Never retry an ambiguous send blindly."""
    expected = dict(claim_id=cid, to=to, subject=letter["subject"], body=letter["body"])
    signature = digest([expected, d])
    def existing():
        path = root / "outbox.jsonl"
        if not path.exists():
            return None
        with path.open(encoding="utf-8") as fh:
            matches = [row for row in map(json.loads, fh) if row["claim_id"] == cid]
        check(len(matches) <= 1, "Multiple letters already present")
        if not matches:
            return None
        row = matches[0]
        check(all(row.get(k) == v for k, v in expected.items()) and row.get("letter_id"),
              "Outbox conflict")
        return row["letter_id"]

    with closing(sqlite3.connect(root / "letters.sqlite", isolation_level=None)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS deliveries (cid TEXT PRIMARY KEY, signature TEXT, receipt TEXT)")
        prior = db.execute("SELECT signature,receipt FROM deliveries WHERE cid=?", (cid,)).fetchone()
        receipt = existing()
        if prior:
            check(prior[0] == signature and receipt and prior[1] in (None, receipt),
                  "Uncertain delivery or changed decision. Reconcile manually")
        else:
            check(not receipt, "Existing unbound letter")
            db.execute("INSERT INTO deliveries VALUES(?,?,NULL)", (cid, signature))
            response = services.send_letter(**expected)
            receipt = existing()
            check(receipt and receipt == response.get("letter_id"), "Delivery unconfirmed")
        db.execute("UPDATE deliveries SET receipt=? WHERE cid=?", (receipt, cid))
    return {"status": "SENT", "letter_id": receipt, "template": letter["template"],
            "decision": {**d, "letter": letter["body"]}}


def deliver_letter(claim_id, load_case, *, settlement=None, reviewer=None):
    """Invoke once per final decision, using a trusted private loader and optional officer callback."""
    check(re.fullmatch(r"[A-Za-z0-9-]{1,48}", claim_id), "Invalid claim ID")
    root = Path(services.run_dir()).resolve()
    # Share the payment engine's lock. Pass a nonblocking reviewer or resume later.
    with closing(sqlite3.connect(root / "payment_lock.sqlite", timeout=30)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        case = deepcopy(load_case(claim_id))
        check(case["claim_id"] == claim_id, "Wrong claim")
        contact = case["contact"]
        to = contact["to"]
        check(contact.get("verified") is True and isinstance(to, str) and len(to) <= 254
              and re.fullmatch(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", to),
              "Verified recipient required")
        event = case["event"]
        if event["outcome"] in ("PAY", "CARE_ONLY"):
            if settlement is None:
                plan = assess_proposal(event, case.get("payout"), **case["facts"])
                check(plan.get("outcome") == "NEED_INFO" and plan["reason"] == "INVALID_BANK_DETAILS",
                      "Payment receipt required")
                d = _unpaid(root, claim_id, case, reviewer)
            else:
                d = _settled(root, claim_id, case, settlement)
        else:
            check(settlement is None, "Unexpected settlement")
            d = _unpaid(root, claim_id, case, reviewer)
        if "status" in d:
            return d
        payout = case.get("payout") or {}
        suffix = "".join((payout.get("iban") or payout.get("account_number") or "").split())[-4:]
        letter = render_letter(d, contact, suffix, payout.get("method") == "VOUCHER")
        check(Path(services.run_dir()).resolve() == root and load_case(claim_id) == case,
              "Claim or run changed during review")
        return _deliver_once(root, claim_id, to, letter, d)
