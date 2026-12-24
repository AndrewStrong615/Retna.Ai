"""A copy of the record for the patient (migration 054).

A patient has a right to a copy of their record (45 CFR 164.524), and "send her records to Dr. Alvarez" was a task the front desk could not do. The copy writes itself
from what is on the chart: the signed notes with their corrections, the lists, treatments, prescriptions, scans with their pictures, letters that went, phone calls and
bills. The front desk makes it with one press and hands it over; this app sends nothing. Whoever makes it does not see the medical part on the screen.

The rules: only what is signed or stands on the chart, word for word, nothing summarised. Not in it, and said so on its first page: visits that are not signed or were
cancelled, drafts and dictations, pictures that were taken off the chart, notes between the staff. What could not be put in (a picture that storage does not give) is
said in the copy and to the person who made it, never left out in silence. Before real use a lawyer or privacy officer has to confirm what belongs in it.
"""
import base64
import datetime as dt
import hashlib
import io
import tempfile
import zipfile
from html import escape
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from fastapi.responses import Response, StreamingResponse
from PIL import Image, ImageOps
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, model_validator

from . import audit, auth, coding, db, glasses, imaging, join_charts, letters, pressure, storage
from .main import FRONT, _chart, app, conn_for
from .textcheck import required_text

EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}
KINDS = {"fundus_photo": "Photo of the retina", "oct_macula": "OCT scan of the macula", "oct_nerve": "OCT scan of the optic nerve", "visual_field": "Visual field test", "outside_report": "Report from elsewhere"}
FILES = {"dicom": "dcm", "jpeg": "jpg", "png": "png", "pdf": "pdf"}
PAIRS = [("va_sc", "Vision without correction"), ("va_cc", "Vision with correction"), ("iop", "Eye pressure (mmHg)"), ("refraction", "Glasses measurement"), *letters.EXAM]
WHOLE = {"eom": "Eye movements", "test_results": "Tests", "dilation_time": "Dilating drops given", "assessment_text": "Assessment", "plan_text": "Plan"}
ANSWERS = {"today": "The doctor asked the patient to come in the same day.", "week": "The doctor asked the patient to come in that week.", "refill": "The doctor ordered a refill.",
           "callback": "The doctor was going to call the patient.", "spoke": "The doctor spoke with the patient.", "booked": "The booked visit was right as it was."}
CLAIMS = {"paid": "decided by the insurer", "denied": "refused by the insurer", "submitted": "sent to the insurer, no decision yet", "accepted": "sent to the insurer, no decision yet"}
PAID = {"payment": "Payment", "refund": "Money back", "writeoff": "Not charged"}
LONGEST = 1400      # pixels of a picture shown in the page; the original is a file of its own beside it


def day(d) -> str:
    return f"{d:%B} {d.day}, {d.year}" if d else ""


def of_day(x) -> dt.date | None:
    """The clinic's day of a moment (the connection's time zone is the clinic's)."""
    return x.date() if isinstance(x, dt.datetime) else x


def eye(e) -> str:
    return f", {EYES[e]}" if e in EYES else ""


# ---------- what is in it ----------

def gather(conn, pid, since: dt.date | None) -> dict:
    """Everything the copy says, read from the chart as it is now (and logged as read)."""
    p = conn.execute("SELECT * FROM patients WHERE patient_id = %s FOR KEY SHARE", (pid,)).fetchone()      # nobody joins or separates this chart while it is copied
    if not p:
        raise HTTPException(404, "patient not found")
    audit.read(conn, "patients", [p], "patient_id")
    clinic = conn.execute("SELECT name, address_line, city, state, zip, phone FROM clinics WHERE clinic_id = current_clinic()").fetchone()
    chart, new = _chart(conn, pid), lambda d: since is None or d is None or d >= since      # a day nobody knows is not a reason to leave something out
    people = {u["user_id"]: u["full_name"] for u in conn.execute("SELECT user_id, full_name FROM users").fetchall()}
    visits = [e for e in chart["encounters"]() if e["status"] in ("signed", "billed") and new(e["date_of_service"])]
    ids = {e["encounter_id"] for e in visits}
    notes = [n for n in chart["notes"]() if n["encounter_id"] in ids]
    ours = lambda x: x["encounter_id"] in ids      # noqa: E731
    meds, problems = chart["medications"](), chart["problems"]()
    studies = [s for s in imaging.studies(conn, "s.patient_id = %s", (pid,)) if new(_taken(s))]
    keys = {i["instance_id"]: i for i in conn.execute("SELECT i.instance_id, i.object_key, i.preview_key FROM imaging_instances i JOIN imaging_studies s USING (study_id) WHERE s.patient_id = %s AND i.status = 'stored'", (pid,)).fetchall()}
    for s in studies:
        s["instances"] = [{**i, **keys[i["instance_id"]]} for i in s["instances"] if i["instance_id"] in keys]
        s["changed"] = s["read_status"] == "outdated"      # the words were about pictures that are not there any more: perhaps another person's
    return {"patient": p, "clinic": clinic, "today": db.today(conn), "since": since, "people": people, "visits": visits,
            "notes": {e: sorted((n for n in notes if n["encounter_id"] == e), key=lambda n: n["version"]) for e in ids},
            "allergies": chart["allergies"](), "asked": chart["asked"](),
            "medications": [m for m in meds if m["status"] == "active"],
            # typed in and taken off again the same day, with no visit behind it: a slip of the staff, perhaps from another chart
            "earlier": [m for m in meds if m["status"] != "active" and new(of_day(m["stopped_at"])) and (m["encounter_id"] or m["stopped_encounter"] or of_day(m["recorded_at"]) != of_day(m["stopped_at"]))],
            "problems": [x for x in problems if x["status"] == "active"], "over": [x for x in problems if x["status"] in ("resolved", "replaced") and new(of_day(x["ended_at"]))],
            "targets": pressure.current(conn, pid),
            "treatments": [t for t in chart["treatments"]() if not t["removed_at"] and (ours(t) if t["encounter_id"] else new(t["done_on"]))],
            "prescriptions": [r for r in chart["prescriptions"]() if ours(r)],
            "studies": [s for s in studies if s["instances"] or s["read"] and not s["image_revision"]],      # a read with no picture ever stored (made on the machine itself) is a finding too
            "letters": audit.read(conn, "letters", conn.execute("SELECT letter_id, to_name, sent_at, how, content FROM letters WHERE patient_id = %s AND sent_at IS NOT NULL AND (%s::date IS NULL OR sent_at::date >= %s) ORDER BY sent_at DESC",
                                                                (pid, since, since)).fetchall(), "letter_id"),
            "calls": [c for c in chart["calls"]() if new(of_day(c["taken_at"])) and not any(a["answer"] == "mistake" for a in c["answers"])],      # a mistake: another patient's call
            **_money(conn, pid, ids, new)}


def _taken(s) -> dt.date | None:
    return of_day(s["study_at"] or s["study_local"] or s["date_of_service"] or s["created_at"])


def _money(conn, pid, ids, new) -> dict:
    """Per signed visit the claim that counts now, what the insurers paid and what is the patient's part; and what the patient paid."""
    bills = conn.execute("SELECT b.claim_id, b.encounter_id, e.date_of_service, b.cpt_codes, b.total_charges, b.clearinghouse_status, b.closed_at, b.self_pay_amount, b.frequency_code, s.claim_id AS counts, s.share, s.written_off, s.second_paid, s.waiting, "
                         "(SELECT paid_amount FROM billing_claims c WHERE c.claim_id = s.claim_id) AS paid FROM encounters e JOIN billing_claims b USING (encounter_id, clinic_id) LEFT JOIN visit_shares s ON s.encounter_id = e.encounter_id "
                         "WHERE e.patient_id = %s AND e.encounter_id = ANY(%s) AND b.superseded_at IS NULL ORDER BY e.date_of_service DESC, b.created_at DESC", (pid, list(ids))).fetchall()
    # an entry that was taken back, and what took it back, are a slip of the pen; a write-off counts as long as its charge does
    paid = conn.execute("SELECT y.payment_id, y.kind, y.amount, y.method, y.taken_at FROM patient_payments y WHERE y.patient_id = %s AND y.kind <> 'void' AND NOT EXISTS (SELECT 1 FROM patient_payments v WHERE v.voids = y.payment_id) "
                        "AND (y.for_claim IS NULL OR EXISTS (SELECT 1 FROM visit_shares s JOIN billing_claims b USING (claim_id) WHERE s.claim_id = y.for_claim AND writeoff_counts(y, b))) ORDER BY y.taken_at DESC", (pid,)).fetchall()
    return {"bills": audit.read(conn, "billing_claims", bills, "claim_id"), "payments": [y for y in audit.read(conn, "patient_payments", paid, "payment_id") if new(of_day(y["taken_at"]))],
            "balance": conn.execute("SELECT balance FROM patient_balances WHERE patient_id = %s", (pid,)).fetchone()["balance"]}


# ---------- the page ----------
# Every value goes through e(): the text is escaped where it is put in, and nothing else writes into the page.

def e(value) -> str:
    return escape("" if value is None else str(value).replace("\0", ""), quote=True)


def _table(head, rows) -> str:
    return "<table><thead><tr>" + "".join(f"<th>{e(h)}</th>" for h in head) + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{e(c)}</td>" for c in r) + "</tr>" for r in rows) + "</tbody></table>"


def _lines(lines) -> str:
    return "<ul>" + "".join(f"<li>{e(x)}</li>" for x in lines) + "</ul>"


def _section(title, *parts) -> str:
    inner = "".join(x for x in parts if x)
    return f"<section><h2>{e(title)}</h2>{inner}</section>" if inner else ""


def _visit(d, v) -> str:
    """One signed visit: the note as it was signed, then every correction as it was written."""
    signed = next(n for n in reversed(d["notes"][v["encounter_id"]]) if n["kind"] == "signed")
    c = signed["content"]
    f = {k: x for k, x in (c.get("findings") or {}).items() if x not in (None, "")}
    rows = [(label, f.pop(f"{k}_od", "–"), f.pop(f"{k}_os", "–")) for k, label in PAIRS if f"{k}_od" in f or f"{k}_os" in f]
    whole = [(label, f.pop(k)) for k, label in WHOLE.items() if k in f] + [(k.replace("_", " ").capitalize(), x) for k, x in f.items()]      # a box this page does not know yet is still in the copy
    billing, meds = c.get("billing") or {}, c.get("medication_list") or {}
    try:
        names = coding.icd10(v["date_of_service"])
    except LookupError:                                   # no official list covers that day: the words that were signed
        names = {}
    part = lambda title, lines: f"<h4>{e(title)}</h4>{_lines(lines)}" if lines else ""      # noqa: E731
    words = lambda title, text: f"<h4>{e(title)}</h4><p class='words'>{e(text)}</p>" if text else ""      # noqa: E731
    return ("<article class='visit'>" + f"<h3>Visit on {e(day(v['date_of_service']))}</h3><p class='by'>Signed by {e(d['people'].get(v['provider_id'], 'the physician'))} on {e(day(of_day(v['signed_at'])))}.</p>"
            + words("Reason for the visit", v["chief_complaint"])
            + "".join(f"<div class='fix'><h4>Correction, added on {e(day(of_day(n['created_at'])))} by {e(d['people'].get(n['created_by'], 'the physician'))}</h4><p class='words'>{e(n['content'].get('text'))}</p></div>"
                      for n in d["notes"][v["encounter_id"]] if n["kind"] == "amendment")
            + (_table(("", "Right eye", "Left eye"), rows) if rows else "")
            + "".join(words(label, x) for label, x in whole)
            + part("Diagnoses", [called + ("" if EYES.get(x.get("eye"), "") in called else eye(x["eye"])) + f" ({x['code']})" for x in billing.get("icd10_codes") or [] for called in [names.get(x["code"]) or x.get("description") or "Diagnosis"]])
            + part("Codes of this visit", [" ".join(x for x in ("-".join((p["code"], *(p.get("modifiers") or []))), p.get("description")) if x) for p in [*([billing["visit_code"]] if billing.get("visit_code") else []), *(billing.get("procedures") or []), *(billing.get("diagnostics") or [])]])
            + part("Treatments at this visit", [t["name"] + eye(t["eye"]) + (f": {t['drug']}" if t["drug"] else "") for t in d["treatments"] if t["encounter_id"] == v["encounter_id"]])
            + part("Prescribed at this visit", [m["name"] + eye(m.get("eye")) + (f": {m['sig']}" if m.get("sig") else "") for m in c.get("medications") or []])
            + part("Medicines changed or stopped at this visit", [f"{x['from']} was changed to {x['to']}" for x in meds.get("changed") or []] + [f"Stopped: {x['was']}{eye(x.get('eye'))}" for x in meds.get("stopped") or []])
            + part("Tests and referrals ordered", [o["title"] + eye(o.get("eye")) for o in c.get("orders") or []])
            + words("Next visit", c.get("follow_up")) + "</article>")


def _rx(r) -> list:
    def one(x):
        try:
            if r["kind"] == "glasses":
                return glasses.line(x)
        except (KeyError, TypeError, ValueError):
            pass
        return ", ".join(f"{k} {n}" for k, n in x.items() if n not in (None, ""))      # contact lenses: sphere, base curve, diameter as typed
    state = (r.get("standing") or {}).get("state")
    valid = "withdrawn" if r["withdrawn"] else f"until {day(r['expires_on'])}" if not state else f"no longer in use (written to be good until {day(r['expires_on'])})"
    return [day(of_day(r["created_at"])), "Glasses" if r["kind"] == "glasses" else "Contact lenses", one(r["od"]), one(r["os"]), r["notes"] or "", valid]


def _shown(data: bytes) -> str:
    """A picture small enough to stand in the page, inside the page itself, so that the page is whole wherever it is opened."""
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    im.thumbnail((LONGEST, LONGEST))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


def _pictures(d, paper: bool, keep) -> tuple[str, dict]:
    """The scans with what the doctor wrote about them. `keep(name, bytes)` puts an original beside the page. One picture in memory at a time."""
    out, n = [], {"pictures": 0, "missing": 0, "reports": 0}
    for s in d["studies"]:
        name, taken = KINDS.get(s["kind"], s["kind"]) + eye(s["eye"]), day(_taken(s))
        out.append(f"<article class='scan'><h3>{e(taken)}: {e(name)}</h3>" + (f"<p>{e(s['description'])}</p>" if s["description"] else ""))
        out.append("<p>The pictures changed after the doctor had read them, and they have not been read again yet.</p>" if s["changed"] else
                   f"<p class='words'><b>{e(s['reviewed_by_name'] or 'The physician')} wrote on {e(day(of_day(s['reviewed_at'])))}:</b> {e(s['interpretation'])}</p>" if s["read"] else "<p>No doctor's words are on file for this one yet.</p>")
        for i in s["instances"]:
            n["pictures"] += 1
            file = f"pictures/{n['pictures']:03d}_{_taken(s)}_{s['kind']}{'_' + i['laterality'] if i['laterality'] in EYES else ''}.{FILES[i['format']]}"
            label = f"{taken}, {EYES.get(i['laterality'], 'eye not recorded')}" if s["kind"] != "outside_report" else taken
            view = i["preview_key"] or (i["object_key"] if i["format"] in ("jpeg", "png") else None)
            original = shown = None
            try:
                if not paper:
                    original = storage.backend().get(i["object_key"])
                    keep(file, original)
                shown = view and _shown(original if original and view == i["object_key"] else storage.backend().get(view))
            except storage.ObjectMissing:
                if paper or original is None:      # in the file only the small picture for the page may be gone: the original is there
                    n["missing"] += 1
                    out.append(f"<p class='fix'><b>This picture is missing here ({e(label)}).</b> The file could not be read when this copy was made. Ask the clinic for it.</p>")
                    continue
            except (OSError, ValueError, Image.DecompressionBombError):      # stored, but not a picture this page can show
                pass
            where = f"The original is the file {file}." if not paper else ""
            more = f"A series of pictures: this {i['preview_note'].removeprefix('preview ')}. " if i["preview_note"] else ""
            if shown:
                out.append(f"<figure><img alt='{e(name)}' src='{shown}'><figcaption>{e(label)}. {e(more)}{e(where)}</figcaption></figure>")
            else:
                n["reports"] += 1
                out.append(f"<p>{'A PDF document' if i['format'] == 'pdf' else 'A picture that only a scan viewer can open'} ({e(label)}). {e(where or 'It cannot be printed with this page: ask the clinic for the file.')}</p>")
        out.append("</article>")
    return "".join(out), n


STYLE = """.rec{max-width:820px;margin:0 auto;padding:24px;color:#111;background:#fff;font:15px/1.45 Inter,Arial,sans-serif}.rec h1{font-size:25px;margin:18px 0 4px}.rec h2{font-size:19px;margin:30px 0 8px;padding-bottom:4px;border-bottom:2px solid #111}
.rec h3{color:#111;text-transform:none;letter-spacing:0;font-size:16px;margin:18px 0 2px}.rec h4{font-size:14px;margin:12px 0 2px}.rec p{margin:0 0 6px;overflow-wrap:anywhere}.rec .words{white-space:pre-wrap}.rec ul{margin:0;padding-left:20px}.rec li{overflow-wrap:anywhere}.rec .by,.rec figcaption,.rec footer{color:#444;font-size:13px}
.rec table{width:100%;border-collapse:collapse;margin:6px 0;font-size:14px}.rec th{text-transform:none;letter-spacing:0;background:none;text-align:left;font-size:12px;color:#444;border-bottom:1px solid #111;padding:3px 10px 3px 0}.rec td{border-bottom:1px solid #ccc;padding:4px 10px 4px 0;vertical-align:top;overflow-wrap:anywhere}
.rec .fix{border:2px solid #111;padding:6px 12px;margin:8px 0}.rec .fix h4{margin-top:0}.rec figure{margin:10px 0}.rec img{max-width:100%;max-height:640px;display:block}.rec .visit+.visit{border-top:1px solid #ccc;margin-top:18px}
@page{margin:14mm;@bottom-right{content:"Page " counter(page) " of " counter(pages);font:9pt Arial}}
@media print{.rec{max-width:none;padding:0;font-size:11pt}.rec tr,.rec figure,.rec li,.rec .fix{break-inside:avoid}.rec h2,.rec h3,.rec h4{break-after:avoid}.rec img{max-height:150mm}}"""


def write(d: dict, paper: bool, keep=lambda name, data: None) -> tuple[str, dict]:
    """The copy as one page, and what it holds in numbers."""
    p, c = d["patient"], d["clinic"]
    place = " ".join(x for x in (c["city"] and c["city"] + ",", c["state"], c["zip"]) if x)
    home = ", ".join(x for x in (p["address_line"], " ".join(x for x in (p["city"], p["state"], p["zip"]) if x)) if x)
    on_eye = lambda x: EYES.get(x["eye"], "")      # noqa: E731
    pictures, n = _pictures(d, paper, keep)
    none = (d["asked"].get("allergies") or {}).get("known_none")
    kinds = {"cash": "cash", "card": "card", "check": "check"}
    money = lambda x: "" if x is None else f"${x:,.2f}"      # noqa: E731

    def state(b):
        if b["counts"] and b["counts"] != b["claim_id"]:
            return "being corrected"
        if b["clearinghouse_status"] != "paid" and (b["self_pay_amount"] is not None or b["closed_at"]):
            return "billed to the patient" if b["self_pay_amount"] is not None else "closed"
        if b["frequency_code"] == "8" and b["clearinghouse_status"] == "paid":
            return "taken back from the insurer"
        return CLAIMS.get(b["clearinghouse_status"], "not billed yet") + (", a second insurer has been asked" if b["waiting"] else "")

    page = "".join((
        f"<header><b>{e(c['name'])}</b><br>{e(', '.join(x for x in (c['address_line'], place, c['phone']) if x))}</header>",
        "<h1>Copy of the medical record</h1>",
        f"<p><b>{e(p['first_name'])} {e(p['last_name'])}</b>, born {e(day(p['dob']))}{e({'F': ', female', 'M': ', male'}.get(p['sex'], ''))}</p>",
        f"<p>{e('. '.join(x for x in (home, p['phone']) if x))}</p>",
        f"<p>Made on {e(day(d['today']))}. " + (f"It holds what is dated {e(day(d['since']))} or later, and the lists of allergies, medicines and problems as they are now." if d["since"] else "It holds the whole record.") + "</p>",
        "<p>Not in it: visits that the doctor has not signed yet or that were cancelled, drafts, things that were filed here by mistake and taken off, and notes between the staff. "
        "If you think that something is missing or wrong, tell the clinic.</p>",
        "<p class='by'>Short forms: OD right eye, OS left eye, OU both eyes; qd, bid, tid, qid once, twice, three times, four times a day; qhs at bedtime; prn as needed.</p>",
        _section("Allergies", _lines(" ".join(x for x in (a["substance"], a["reaction"] and f"({a['reaction']})", a["severity"]) if x) for a in d["allergies"]) if d["allergies"]
                 else f"<p>{'The patient said that there are none.' if none else 'None are written down.'}</p>"),
        _section("Medicines", _table(("Medicine", "Eye", "How to use it", "On the list since"), [(m["name"], on_eye(m), m["sig"], day(of_day(m["recorded_at"]))) for m in d["medications"]]) if d["medications"] else "<p>None are on the list.</p>",
                 "<h3>Earlier medicines</h3>" + _table(("Medicine", "Eye", "How it was used", "On the list from", "until"), [(m["name"], on_eye(m), m["sig"], day(of_day(m["recorded_at"])), day(of_day(m["stopped_at"]))) for m in d["earlier"]]) if d["earlier"] else ""),
        _section("Problems", _table(("Problem", "Eye", "Code", "Since"), [(x["description"], on_eye(x), x["code"], day(of_day(x["recorded_at"]))) for x in d["problems"]]) if d["problems"] else "<p>None are on the list.</p>",
                 "<h3>Earlier problems</h3>" + _table(("Problem", "Eye", "Code", "Ended"), [(x["description"], on_eye(x), x["code"], day(of_day(x["ended_at"])) + (", replaced by a new line" if x["status"] == "replaced" else "")) for x in d["over"]]) if d["over"] else ""),
        _section("Measurements", _table(("Visit", *(f"{label}, {side}" for k, label in PAIRS[:3] for side in ("right", "left"))), rows) if (rows := _numbers(d)) else "",
                 _lines(f"Target pressure, {EYES[k]}: {t['mmhg']} mmHg, set by {t['by']} on {day(t['on'])}" for k, t in d["targets"].items() if t["mmhg"] is not None) if any(t["mmhg"] is not None for t in d["targets"].values()) else ""),
        _section("Visits", "".join(_visit(d, v) for v in d["visits"]) or "<p>No signed visit in this time.</p>"),
        _section("Treatments", _table(("Day", "Treatment", "Eye", "Drug", "Remark"), [(day(t["done_on"]), t["name"], on_eye(t), t["drug"], "" if t["encounter_id"] else t["note"] or "written down from what the patient or another clinic said") for t in d["treatments"]]) if d["treatments"] else ""),
        _section("Glasses and contact lens prescriptions", _table(("Written on", "For", "Right eye", "Left eye", "Remark", "Good"), [_rx(r) for r in d["prescriptions"]]) if d["prescriptions"] else ""),
        _section("Scans, photos and reports", pictures),
        _section("Letters to other doctors", "".join(f"<article><h3>{e(day(of_day(x['sent_at'])))}: to {e(x['to_name'])}, {e(x['how'])}</h3>"
                                                     + "".join(f"<h4>{e(s['title'])}</h4>" + "".join(f"<p class='words'>{e(t)}</p>" for t in s["lines"]) for s in x["content"].get("sections") or []) + "</article>" for x in d["letters"])),
        _section("Phone calls", "".join(f"<article><h3>{e(day(of_day(x['taken_at'])))}</h3><p class='words'>{e(x['said'])}</p>" + _lines(_answer(a) for a in x["answers"] if a["answer"] != "again") + "</article>" for x in d["calls"])),
        _section("Bills and payments",
                 _table(("Visit", "Codes", "Charge", "Paid by insurance", "Your part", "Where it stands"), [(day(b["date_of_service"]), ", ".join("-".join((x["code"], *(x.get("modifiers") or []))) for x in b["cpt_codes"]), money(b["total_charges"]),
                         money((b["paid"] or 0) + (b["second_paid"] or 0)) if b["paid"] is not None else "", money(b["share"]) + (f", of which {money(b['written_off'])} is not charged" if b["written_off"] else ""), state(b)) for b in d["bills"]]) if d["bills"] else "",
                 _table(("Day", "", "Amount", "How"), [(day(of_day(y["taken_at"])), PAID.get(y["kind"], y["kind"]), money(y["amount"]), kinds.get(y["method"], "")) for y in d["payments"]]) if d["payments"] else "",
                 (f"<p><b>{'Still to pay' if d['balance'] > 0 else 'Paid ahead'} on {e(day(d['today']))}: {money(abs(d['balance']))}</b></p>" if d["balance"] else "") if d["bills"] or d["payments"] else ""),
        f"<footer><p>End of the copy of the record of {e(p['first_name'])} {e(p['last_name'])}. {e(c['name'])}, {e(day(d['today']))}.</p></footer>"))
    return f"<div class='rec'><style>{STYLE}</style>{page}</div>", {"visits": len(d["visits"]), "letters": len(d["letters"]), **n}


def _numbers(d) -> list[tuple]:
    rows = []
    for v in d["visits"]:
        note = d["notes"][v["encounter_id"]]
        f = next(n for n in reversed(note) if n["kind"] == "signed")["content"].get("findings") or {}
        found = [f.get(f"{k}_{side}") for k, _ in PAIRS[:3] for side in ("od", "os")]
        if any(x not in (None, "") for x in found):
            rows.append((day(v["date_of_service"]) + (" (see the correction)" if any(n["kind"] == "amendment" for n in note) else ""), *found))
    return rows


def _answer(a) -> str:
    return " ".join(x for x in (f"{day(of_day(a['answered_at']))}, {a['doctor']}:", ANSWERS.get(a["answer"]), "; ".join(r["line"] for r in a["refills"]), a["words"]) if x)


# ---------- routes ----------

ROW = "c.copy_id, c.form, c.since, c.asked_by, c.asked_name, c.contents, c.made_at, c.given_to, c.given_how, c.given_at, m.full_name AS made_by_name, g.full_name AS given_by_name"
FROM = "FROM record_copies c JOIN users m ON m.user_id = c.made_by LEFT JOIN users g ON g.user_id = c.given_by"


@app.get("/patients/{patient_id}/record-copies")
def record_copies(patient_id: UUID, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Before a copy is made: what will not be in it, and the copies there have been. Nothing medical: the front desk is not shown the chart."""
    p = conn.execute("SELECT * FROM patients WHERE patient_id = %s", (patient_id,)).fetchone()
    if not p:
        raise HTTPException(404, "patient not found")
    audit.read(conn, "patients", [p], "patient_id")
    tell = [f"The visit of {day(v['date_of_service'])} is not signed yet and will not be in the copy." for v in audit.read(conn, "encounters", conn.execute(
        "SELECT encounter_id, date_of_service FROM encounters WHERE patient_id = %s AND status NOT IN ('signed', 'billed', 'cancelled') ORDER BY date_of_service", (patient_id,)).fetchall(), "encounter_id")]
    if join_charts.mixed_up(conn, patient_id, user["role"]):
        tell.insert(0, "This chart was joined with another person's by mistake, and nobody has gone through it since. Have that done first: the copy could hold something of the other person.")
    if join_charts.others(conn, p, user["role"]):
        tell.insert(0, "There seems to be a second chart of this person. Its contents are not in the copy. Look at it on the patient's page first.")
    return {"patient_id": patient_id, "first_name": p["first_name"], "last_name": p["last_name"], "dob": p["dob"], "today": db.today(conn), "tell": tell,
            "copies": audit.read(conn, "record_copies", conn.execute(f"SELECT {ROW} {FROM} WHERE c.patient_id = %s ORDER BY c.made_at DESC", (patient_id,)).fetchall(), "copy_id")}


class CopyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    form: Literal["file", "paper"]
    since: dt.date | None = None
    asked_by: Literal["patient", "representative", "doctor", "other"] = "patient"
    asked_name: required_text(2, 200) | None = None

    @model_validator(mode="after")
    def named(self):
        if self.asked_by != "patient" and not self.asked_name:
            raise ValueError("write the name of who asked for the copy")
        return self


@app.post("/patients/{patient_id}/record-copies", status_code=201)
def make_copy(patient_id: UUID, body: CopyIn, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Write the copy and hand it back: a file (the page, and every picture as it was stored) or the page to print. That it was made is on file before the answer
    leaves; if a picture's storage cannot be reached there is no copy. ponytail: holds a database connection while the pictures are read; move that behind the commit if copies become frequent."""
    if body.since and body.since > db.today(conn):
        raise HTTPException(422, "the first day is in the future")
    d, out, paper = gather(conn, patient_id, body.since), tempfile.TemporaryFile(), body.form == "paper"
    try:
        if paper:
            page, contents = write(d, True)
            out.write(page.encode())
        else:
            with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
                page, contents = write(d, False, lambda name, data: z.writestr(name, data))
                z.writestr("record.html", "<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'><title>Copy of the medical record</title></head>"
                           f"<body>{page}</body></html>", zipfile.ZIP_DEFLATED)
        # a picture taken off the chart while it was being copied (wrong patient) must not go out
        gone = conn.execute("SELECT 1 FROM unnest(%s::uuid[]) x (id) WHERE NOT EXISTS (SELECT 1 FROM imaging_instances i WHERE i.instance_id = x.id AND i.status = 'stored')",
                            ([i["instance_id"] for s in d["studies"] for i in s["instances"]],)).fetchone()
    except storage.StorageError:
        out.close()
        raise HTTPException(503, "The pictures cannot be reached at the moment, so no copy was made. Try again in a few minutes.") from None
    if gone:
        out.close()
        raise HTTPException(409, "A picture was taken off the chart while the copy was being made, so no copy was made. Try again.")
    out.seek(0)
    digest = hashlib.file_digest(out, "sha256").hexdigest()
    row = conn.execute("INSERT INTO record_copies (patient_id, form, since, asked_by, asked_name, contents, sha256) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING copy_id",
                       (patient_id, body.form, body.since, body.asked_by, body.asked_name, Jsonb(contents), digest)).fetchone()
    size = out.tell()
    out.seek(0)
    headers = {"X-Record-Copy": str(row["copy_id"]), "X-Content-Type-Options": "nosniff"}
    if paper:
        with out:
            return Response(out.read(), status_code=201, media_type="text/html; charset=utf-8", headers={**headers, "Content-Security-Policy": "sandbox"})

    def chunks():
        with out:
            while data := out.read(1 << 20):
                yield data
    return StreamingResponse(chunks(), status_code=201, media_type="application/zip", headers={**headers, "Content-Length": str(size), "Content-Disposition": 'attachment; filename="record.zip"'})


class GivenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to: required_text(2, 200)
    how: Literal["in person", "mailed", "faxed", "sent another way"] = "in person"


@app.post("/record-copies/{copy_id}/given")
def copy_given(copy_id: UUID, body: GivenIn, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Somebody has it now: to whom and how, once."""
    row = conn.execute("UPDATE record_copies SET given_to = %s, given_how = %s, given_by = %s, given_at = now() WHERE copy_id = %s AND given_at IS NULL RETURNING copy_id",
                       (body.to, body.how, user["sub"], copy_id)).fetchone()
    if not row:
        raise HTTPException(*((409, "this copy has already been recorded as given") if conn.execute("SELECT 1 FROM record_copies WHERE copy_id = %s", (copy_id,)).fetchone() else (404, "copy not found")))
    return {"copy_id": copy_id, "given_to": body.to}
