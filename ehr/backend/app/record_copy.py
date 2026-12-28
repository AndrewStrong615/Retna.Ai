"""A copy of the record for the patient (migration 054).

A patient has a right to a copy of their record (45 CFR 164.524), and "send her records to Dr. Alvarez" was a task the front desk could not do. The copy writes itself
from what is on the chart: the signed notes with their corrections, the lists, treatments, prescriptions, scans with their pictures, letters that went, phone calls and
bills. The front desk makes it with one press and hands it over; this app sends nothing. Whoever makes it does not see the medical part on the screen.

The rules: only what is signed or stands on the chart, word for word, nothing summarised. Not in it, and said so on its first page: visits that are not signed or were
cancelled, drafts and dictations, what was taken off the chart as a mistake, notes between the staff. What could not be put in (a picture that storage does not give, or
that is damaged) is said in the copy and to the person who made it, never left out in silence.

The copy leaves while it is written, picture by picture: a long record would take longer than the web server waits for a first word (30 s), no database connection is held
meanwhile, nothing lies on a disk, and a browser that goes away ends the work. So the answer begins before anybody knows whether it will succeed: its last words say it,
`record-copy:<id>` (then, and only then, the copy is on file) or `record-copy-failed:<why>`. An answer that ends otherwise was cut off. Before real use a lawyer or privacy officer has to confirm what belongs in it.
"""
import base64
import datetime as dt
import hashlib
import io
import json
import re
import zipfile
from html import escape
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from PIL import Image, ImageOps
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, model_validator

from . import audit, auth, coding, config, db, glasses, imaging, join_charts, letters, logsafe, med_list, pressure, said_risks, storage, told_meds, told_meds_routes
from .main import FRONT, _chart, app, conn_for
from .textcheck import required_text

EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}
KINDS = {"fundus_photo": "Photo of the retina", "oct_macula": "OCT scan of the macula", "oct_nerve": "OCT scan of the optic nerve", "visual_field": "Visual field test", "outside_report": "Report from elsewhere"}
FILES = {"dicom": "dcm", "jpeg": "jpg", "png": "png", "pdf": "pdf"}
PAIRS = [("va_sc", "Vision without correction"), ("va_cc", "Vision with correction"), ("iop", "Eye pressure (mmHg)"), ("refraction", "Glasses measurement")]      # and the exam, as in letters
WHOLE = {"eom": "Eye movements", "test_results": "Tests", "dilation_time": "Dilating drops given", "assessment_text": "Assessment", "plan_text": "Plan"}
ANSWERS = {"today": "The doctor asked the patient to come in the same day.", "week": "The doctor asked the patient to come in that week.", "refill": "The doctor ordered a refill.",
           "callback": "The doctor was going to call the patient.", "spoke": "The doctor spoke with the patient.", "booked": "The booked visit was right as it was."}
CLAIMS = {"paid": "decided by the insurer", "denied": "refused by the insurer", "submitted": "sent to the insurer, no decision yet", "accepted": "sent to the insurer, no decision yet",
          "rejected": "sent to the insurer, but it could not be processed yet", "error": "sent to the insurer, but it could not be processed yet"}
PAID = {"payment": "Payment", "refund": "Money given back"}
LENS = {"brand": "", "sph": "sphere", "cyl": "cylinder", "axis": "axis", "add": "add", "bc": "base curve", "dia": "diameter"}
OPEN_STOP, STOP = "Medication list: ", "is it stopped? "      # tasks from signing: the plan may stop a line of the list and nobody has said so yet (main.sign, separate_charts)
TURNS = dict.fromkeys(map(ord, "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"))      # invisible signs that turn the rest of a line round
LONGEST = 1400      # pixels of a picture shown in the page; the original is a file of its own beside it


def _loose(conn, pid) -> dict:
    """What was said at a visit and nobody has settled yet (open tasks of signing, also once "not done" sent them on to the physicians): a list that said nothing about it would read as "no allergy", or
    as "keep taking it". An allergy is said for as long as its task is open: "nausea" on the chart does not answer "hives". A stop is over when no line of that medicine is left, nor one typed when
    the staff took it off: a correction ("PF" to "Pred Forte") is a new line, and the old one is stopped."""
    out = {"allergies": [], "problems": [], "stops": [], "taken": [words for _, words in told_meds_routes.unchecked(conn, pid)]}
    kinds = {said_risks.ALLERGY_TASK: "allergies", said_risks.DISEASE_TASK: "problems", OPEN_STOP: "stops"}
    asked = audit.read(conn, "tasks", conn.execute("SELECT task_id, title, created_at FROM tasks WHERE patient_id = %s AND status = 'open' AND title LIKE ANY(%s) ORDER BY created_at",
                                                   (pid, [f"{x}{t}%" for x in ("", "Not done: ") for t in kinds])).fetchall(), "task_id")
    lines = conn.execute("SELECT name, recorded_at FROM medications WHERE patient_id = %s AND status = 'active'", (pid,)).fetchall()
    staff = conn.execute("SELECT name, eye, sig, stopped_at FROM medications m JOIN users u ON u.user_id = m.stopped_by WHERE patient_id = %s AND u.role <> 'provider'", (pid,)).fetchall()
    for t in asked:
        title = t["title"].removeprefix("Not done: ")
        start = next(k for k in kinds if title.startswith(k))
        words = title.removeprefix(start)
        said = words.removeprefix(STOP).lower()
        off = [x["stopped_at"] for x in staff if x["stopped_at"] > t["created_at"] and med_list.label(x).lower().startswith(said)]      # when somebody of the staff took this very line off
        if kinds[start] == "stops" and not any(not words.startswith(STOP) or any(abs(x["recorded_at"] - at) < dt.timedelta(hours=1) for at in off) or med_list.drugs(x["name"]) & med_list.drugs(said) or any(w in said for w in med_list.drugs(x["name"])) for x in lines):
            continue
        if words not in out[kinds[start]]:
            out[kinds[start]].append(words)
    return out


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
    staff = conn.execute("SELECT user_id, full_name FROM users").fetchall()
    signed = {e["encounter_id"]: e for e in chart["encounters"]() if e["status"] in ("signed", "billed")}      # before the notes: one that is signed at this moment has its note then
    notes, scripts = {}, chart["prescriptions"]()
    for n in sorted(chart["notes"](), key=lambda n: n["version"]):
        notes.setdefault(n["encounter_id"], []).append(n)
    meds, problems, given = chart["medications"](), chart["problems"](), chart["treatments"]()
    wrong = [x for x in problems if x["status"] == "mistake"]
    # "from a day on": what happened or was written down since. A visit signed late, or an old one that was corrected today, or of which something was taken back today, is in it.
    lately = {x["encounter_id"] for x, d in [*((n, n["created_at"]) for v in notes.values() for n in v if n["kind"] == "amendment"), *((x, x["created_at"]) for x in scripts), *((t, t[k]) for t in given for k in ("removed_at", "filled_at") if t[k]),
                                            *((x, x["ended_at"]) for x in wrong)] if new(of_day(d))}
    since_then = {k for k, e in signed.items() if new(e["date_of_service"]) or new(of_day(e["signed_at"])) or k in lately}
    visits = [e for k, e in signed.items() if k in since_then]
    ours = lambda x: x["encounter_id"] in since_then      # noqa: E731
    for x in scripts:      # glasses have their own rules (glasses.standing); of two contact lens prescriptions from different visits the older one says that there is a newer one
        if x["kind"] != "glasses" and any(y["kind"] == x["kind"] and y["encounter_id"] != x["encounter_id"] and y["encounter_id"] in signed and y["created_at"] > x["created_at"] and not y["withdrawn"] for y in scripts):
            x["standing"] = {"state": "newer"}
    keys = {i["instance_id"]: i for i in conn.execute("SELECT i.instance_id, i.object_key, i.preview_key, i.sha256 FROM imaging_instances i JOIN imaging_studies s USING (study_id) WHERE s.patient_id = %s AND i.status = 'stored'", (pid,)).fetchall()}
    # the last time a picture was taken off or replaced: words written before were (also) about a picture that is not here any more, perhaps another person's
    off = {x["study_id"]: x for x in conn.execute("SELECT r.study_id, max(r.revision) AS r, max(r.changed_at) AS at FROM imaging_revisions r JOIN imaging_studies s USING (study_id) WHERE s.patient_id = %s AND r.change IN ('removed', 'replaced') GROUP BY 1", (pid,)).fetchall()}
    studies = [x for x in imaging.studies(conn, "s.patient_id = %s", (pid,)) if any(map(new, (_taken(x), of_day(x["created_at"]), *(of_day(w["reviewed_at"]) for w in x["reads"]), *(of_day(i["created_at"]) for i in x["instances"]), *([of_day(off[x["study_id"]]["at"])] if x["study_id"] in off else ()))))]
    for x in studies:
        x["instances"] = [{**i, **keys[i["instance_id"]]} for i in x["instances"] if i["instance_id"] in keys]
        words = [w for w in x["reads"] if w["kind"] == "read"]
        x["words"] = [w for w in words if w["image_revision"] >= off.get(x["study_id"], {"r": 0})["r"]]
        x["withheld"] = len(words) > len(x["words"])
    # "not hers", pressed while two people shared this chart: of whom it was said, nobody knows. Then it is shown, with the reason
    shared = conn.execute("SELECT joined_at, undone_at FROM chart_joins WHERE %s IN (kept, other) AND undone_at IS NOT NULL", (pid,)).fetchall()
    shared = [(x["joined_at"], x["undone_at"]) for x in shared]
    slips = [m["med_id"] for m in meds if m["status"] != "active" and m["mistake"] and not any(a < m["stopped_at"] < b for a, b in shared)]      # never this patient's: whoever took it off pressed so
    taken_back = {x["call_id"] for x in conn.execute("SELECT call_id FROM tasks WHERE patient_id = %s AND kind = 'rx' AND call_id IS NOT NULL AND refill_off IS NOT NULL", (pid,)).fetchall()}      # nobody wrote down on which day: so it is said whatever the day is
    ended = conn.execute("SELECT encounter_id, title, detail FROM tasks WHERE patient_id = %s AND kind = 'rx' AND refill_off IS NOT NULL AND starts_with(title, 'Refill')", (pid,)).fetchall()      # it never went out, or was cancelled
    return {"patient": p, "clinic": clinic, "today": db.today(conn), "since": since, "refills_ended": ended, "people": {u["user_id"]: u["full_name"] for u in staff}, "visits": visits, "notes": notes, "joins": join_charts_of(conn, pid),
            "former": conn.execute("SELECT DISTINCT f.first_name, f.last_name, f.dob FROM former_identities f JOIN patients p USING (patient_id) WHERE patient_id = %s AND (f.first_name, f.last_name, f.dob) IS DISTINCT FROM (p.first_name, p.last_name, p.dob)", (pid,)).fetchall(),
            "allergies": chart["allergies"](), "asked": chart["asked"](), "said": _loose(conn, pid), "wrong": wrong,
            "medications": [m for m in meds if m["status"] == "active"],
            "earlier": [m for m in meds if m["status"] != "active" and new(of_day(m["stopped_at"])) and m["med_id"] not in slips], "slips": len(slips), "over_all": [{k: x[k] for k in ("code", "eye")} for x in problems if x["status"] in ("resolved", "replaced")],
            "problems": [x for x in problems if x["status"] == "active"], "over": [x for x in problems if x["status"] in ("resolved", "replaced") and new(of_day(x["ended_at"]))],
            "targets": audit.read(conn, "iop_targets", conn.execute("SELECT t.target_id, t.eye, t.mmhg, t.set_at, u.full_name AS by FROM iop_targets t JOIN users u ON u.user_id = t.set_by WHERE t.patient_id = %s ORDER BY t.eye, t.set_at DESC", (pid,)).fetchall(), "target_id"),
            "treatments": [t for t in given if not t["removed_at"] and (ours(t) or any(map(new, (t["done_on"], of_day(t["recorded_at"]), of_day(t["filled_at"] or t["recorded_at"])))))], "taken_off": [t for t in given if t["removed_at"] and t["encounter_id"]],
            "prescriptions": [x for x in scripts if ours(x)],
            "studies": [x for x in studies if x["instances"] or x["words"] or x["withheld"]],      # a read with no picture ever stored (made on the machine itself) is a finding too; and one whose pictures are all gone is not left out in silence
            "letters": audit.read(conn, "letters", conn.execute("SELECT letter_id, to_name, sent_at, how, content, corrects FROM letters WHERE patient_id = %s AND sent_at IS NOT NULL AND (%s::date IS NULL OR sent_at::date >= %s) ORDER BY sent_at DESC",
                                                                (pid, since, since)).fetchall(), "letter_id"),
            "papers": audit.read(conn, "papers", conn.execute("SELECT paper_id, kind, drug, given_at, how, content, corrects FROM papers WHERE patient_id = %s AND given_at IS NOT NULL AND (%s::date IS NULL OR given_at::date >= %s) ORDER BY given_at DESC",
                                                              (pid, since, since)).fetchall(), "paper_id"),
            "calls": [c for c in chart["calls"]() if (any(map(new, (of_day(c["taken_at"]), *(of_day(a["answered_at"]) for a in c["answers"])))) or c["call_id"] in taken_back) and not any(a["answer"] == "mistake" for a in c["answers"])],      # a mistake: another patient's call
            # what came of an order or a referral is often written down in one place only: where the staff or the doctor closed it
            "results": [t for t in audit.read(conn, "tasks", conn.execute("SELECT task_id, title, eye, status, resolution, done_at FROM tasks WHERE patient_id = %s AND status <> 'open' AND resolution IS NOT NULL AND NOT starts_with(resolution, 'out of date: ') AND (kind IN ('order', 'referral') OR kind = 'clinical' AND role = 'provider' "
                                                                          "AND title ~ '^(Read the (result|report)|No report|Not done|Still waiting):') ORDER BY done_at DESC", (pid,)).fetchall(), "task_id") if new(of_day(t["done_at"]))],
            "booked": audit.read(conn, "appointments", conn.execute("SELECT a.appointment_id, a.starts_at, u.full_name AS doctor FROM appointments a JOIN users u ON u.user_id = a.provider_id WHERE a.patient_id = %s AND a.status = 'scheduled' AND a.starts_at >= now() ORDER BY a.starts_at", (pid,)).fetchall(), "appointment_id"),
            # said at a visit that is not signed yet: not in it, like all of that visit
            "next_time": [n for n in chart["next_time"]() if n["visit_status"] not in ("queued", "in-progress") and any(map(new, (n["said_on"], of_day(n["written_at"]), *([n["ended_on"]] if n["ended_on"] else ()))))],
            "recalls": audit.read(conn, "recalls", conn.execute("SELECT recall_id, due_on, reason FROM recalls WHERE patient_id = %s AND status IN ('due', 'scheduled') ORDER BY due_on", (pid,)).fetchall(), "recall_id"),
            **_money(conn, pid, since_then, new)}


def join_charts_of(conn, pid) -> list:
    """Every join of this chart and whether it was undone: if this has changed when the copy is ready, it was made from a chart that is not this one any more."""
    return [(x["join_id"], x["undone_at"]) for x in conn.execute("SELECT join_id, undone_at FROM chart_joins WHERE %s IN (kept, other) ORDER BY join_id", (pid,)).fetchall()]


def _taken(s) -> dt.date | None:
    return of_day(s["study_at"] or s["study_local"] or s["date_of_service"] or s["created_at"])


def _print(d) -> str:
    """What the copy was made from, to compare it with the chart when the copy is ready. How long a call has waited changes by itself, names of the staff are not the patient's record,
    and a payment or a booking of this minute is no reason to begin a long copy again: the page says of which day its numbers are."""
    calls = [{k: c[k] for k in ("call_id", "said", "taken_at", "answers", "ordered")} for c in d["calls"]]
    notes = [n for v in d["visits"] for n in d["notes"][v["encounter_id"]]]
    return json.dumps({**d, "calls": calls, "notes": notes, **dict.fromkeys(("people", "bills", "payments", "statements", "balance", "booked"))}, default=str, sort_keys=True)


def _money(conn, pid, ids, new) -> dict:
    """Per signed visit the bill that counts (else the newest one), what the insurers paid and what is the patient's part; and what the patient paid."""
    bills = conn.execute("SELECT x.claim_id, x.encounter_id, e.date_of_service, x.cpt_codes, x.total_charges, x.clearinghouse_status, x.closed_at, x.self_pay_amount, x.frequency_code, x.paid_amount, s.claim_id AS counts, s.share, s.written_off, s.second_paid, s.waiting, x.created_at, x.posted_at, (SELECT max(posted_at) FROM second_claims WHERE encounter_id = e.encounter_id) AS second_at, "
                         "(SELECT max(y.taken_at) FROM patient_payments y JOIN billing_claims c ON c.claim_id = y.for_claim WHERE c.encounter_id = e.encounter_id) AS written_at, "
                         # a newer version of the bill that nobody has decided or given up yet
                         "b.claim_id <> x.claim_id AND b.closed_at IS NULL AND b.clearinghouse_status NOT IN ('paid', 'denied') AS changing "
                         "FROM encounters e JOIN billing_claims b USING (encounter_id, clinic_id) LEFT JOIN visit_shares s ON s.encounter_id = e.encounter_id JOIN billing_claims x ON x.claim_id = coalesce(s.claim_id, b.claim_id) "
                         "WHERE e.patient_id = %s AND e.status IN ('signed', 'billed') AND b.superseded_at IS NULL ORDER BY e.date_of_service DESC, b.created_at DESC", (pid,)).fetchall()
    bills = [b for b in bills if b["encounter_id"] in ids or b["changing"] or any(b[k] and new(of_day(b[k])) for k in ("created_at", "posted_at", "second_at", "written_at", "closed_at"))]
    # an entry that was taken back, and what took it back, are a slip of the pen; what the clinic does not charge stands beside its bill
    paid = conn.execute("SELECT y.payment_id, y.kind, y.amount, y.method, y.taken_at FROM patient_payments y WHERE y.patient_id = %s AND y.kind NOT IN ('void', 'writeoff') AND NOT EXISTS (SELECT 1 FROM patient_payments v WHERE v.voids = y.payment_id) "
                        "ORDER BY y.taken_at DESC", (pid,)).fetchall()
    return {"bills": audit.read(conn, "billing_claims", bills, "claim_id"), "payments": [y for y in audit.read(conn, "patient_payments", paid, "payment_id") if new(of_day(y["taken_at"]))],
            "statements": [s for s in audit.read(conn, "patient_statements", conn.execute("SELECT statement_id, printed_at, amount FROM patient_statements WHERE patient_id = %s ORDER BY printed_at DESC", (pid,)).fetchall(), "statement_id") if new(of_day(s["printed_at"]))],
            "balance": conn.execute("SELECT balance FROM patient_balances WHERE patient_id = %s", (pid,)).fetchone()["balance"]}


# ---------- the page ----------
# Every value goes through e(): the text is escaped where it is put in, and nothing else writes into the page.

def e(value) -> str:
    return escape("" if value is None else str(value).translate(TURNS).replace("\0", ""), quote=True)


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
    for k, since in (c.get("unchanged") or {}).items():      # taken over from the exam of an earlier day with one press: it was not described on this day
        if f.get(k):
            f[k] = f"{f[k]} (unchanged since {day(dt.date.fromisoformat(since))})"
    rows = [(label, f.pop(f"{k}_od", "–"), f.pop(f"{k}_os", "–")) for k, label in [*PAIRS, *letters.EXAM] if f"{k}_od" in f or f"{k}_os" in f]
    whole = [(label, f.pop(k)) for k, label in WHOLE.items() if k in f] + [(k.replace("_", " ").capitalize(), x) for k, x in f.items()]      # a box this page does not know yet is still in the copy
    billing, meds = c.get("billing") or {}, c.get("medication_list") or {}
    try:
        names = coding.icd10(v["date_of_service"])
    except LookupError:                                   # no official list covers that day: the words that were signed
        names = {}
    part = lambda title, lines: f"<h4>{e(title)}</h4>{_lines(lines)}" if lines else ""      # noqa: E731
    words = lambda title, text: f"<h4>{e(title)}</h4><p class='words'>{e(text)}</p>" if text else ""      # noqa: E731
    def gone(x):      # a diagnosis that was taken back later as a mistake: the note stays as it was signed, and says so
        one = x.get("eye") if x.get("eye") in ("OD", "OS") else None      # a line for both eyes, or for no eye, is about each of them
        same = lambda w: w["code"] == x["code"] and (not one or w["eye"] not in ("OD", "OS") or w["eye"] == one)      # noqa: E731
        exact = lambda w: same(w) and (w["eye"] or "NA") == (x.get("eye") or "NA")      # noqa: E731
        rest = exact if any(map(same, d["over_all"])) else same      # another line of this disease was right: only the very line of this eye was the mistake
        t = next((w for w in d["wrong"] if rest(w) and w["encounter_id"] and w["ended_at"] > v["signed_at"]), None)      # not a second line that somebody had typed by hand
        t = None if any(map(same, d["problems"])) else t
        return f": taken off the list of problems on {day(of_day(t['ended_at']))}, it was a mistake" if t else ""
    return ("<article class='visit'>" + f"<h3>Visit on {e(day(v['date_of_service']))}</h3><p class='by'>Signed by {e(d['people'].get(v['provider_id'], 'the physician'))} on {e(day(of_day(v['signed_at'])))}.</p>"
            + words("Reason for the visit", v["chief_complaint"])
            + "".join(f"<div class='fix'><h4>{'About the bill, written' if 'billing_codes' in n['content'] else 'Correction, added'} on {e(day(of_day(n['created_at'])))} by {e(d['people'].get(n['created_by'], 'the physician'))}</h4><p class='words'>{e(n['content'].get('text'))}</p></div>"
                      for n in d["notes"][v["encounter_id"]] if n["kind"] == "amendment")
            + (_table(("", "Right eye", "Left eye"), rows) if rows else "")
            + "".join(words(label, x) for label, x in whole)
            + part("Diagnoses", [called + ("" if EYES.get(x.get("eye"), "") in called else eye(x["eye"])) + f" ({x['code']})" + gone(x) for x in billing.get("icd10_codes") or [] for called in [x.get("description") or names.get(x["code"]) or "Diagnosis"]])
            + part("Codes of this visit", [" ".join(x for x in ("-".join((p["code"], *(p.get("modifiers") or []))), p.get("description")) if x) for p in [*([billing["visit_code"]] if billing.get("visit_code") else []), *(billing.get("procedures") or []), *(billing.get("diagnostics") or [])]])
            + part("Treatments at this visit", [t["name"] + eye(t["eye"]) + (f": {_drug(t)}" if t["drug"] else "") for t in d["treatments"] if t["encounter_id"] == v["encounter_id"]]
                   + [f"{t['name']}{eye(t['eye'])}: taken off the chart on {day(of_day(t['removed_at']))}, although it is among the codes of this visit" for t in d["taken_off"] if t["encounter_id"] == v["encounter_id"]])
            + part("Prescribed at this visit", [("Refill of " if m.get("refill") else "") + m["name"] + eye(m.get("eye")) + (f": {m['sig']}" if m.get("sig") else "") + (" (this refill was cancelled later)" if m.get("refill") and _cancelled(m, v, d["refills_ended"]) else "") for m in c.get("medications") or []])
            + part("Medicines changed or stopped at this visit", [f"{x['from']} was changed to {x['to']}" for x in meds.get("changed") or []] + [f"Stopped: {x['was']}{eye(x.get('eye'))}" for x in meds.get("stopped") or []]
                   + [f"Not settled when the visit was signed, whether the plan stops it: {x}" for x in meds.get("unanswered") or []] + [f"Not settled when the visit was signed, which medicine is meant: {x}" for x in meds.get("unclear") or []])
            + part("Tests and referrals ordered", [o["title"] + eye(o.get("eye")) for o in c.get("orders") or []])
            + words("Next visit", c.get("follow_up")) + "</article>")


def _cancelled(m, v, ended) -> bool:
    """Did the refill ordered at this visit end before it went out? A second order of the same line stands in the task of the first (med_list.refill)."""
    return any(med_list.refilled(t) == med_list.label(m) and (t["encounter_id"] == v["encounter_id"] or f" at the visit of {v['date_of_service']:%b %-d, %Y}: " in (t["detail"] or "")) for t in ended)


def _drug(t) -> str:
    return (t["drug"] or "") + (f", lot {t['lot']}" if t["lot"] else "")


def _rx(r) -> list:
    def one(x):
        try:
            if r["kind"] == "glasses":
                return glasses.line(x)
        except (KeyError, TypeError, ValueError):
            pass
        return ", ".join(f"{name} {f'{n:+.2f}' if k in ('sph', 'cyl', 'add') else n}".strip() for k, name in LENS.items() if (n := x.get(k)) not in (None, "") and not (k == "cyl" and not n))
    to = f"until {day(r['expires_on'])}"
    st = r.get("standing") or {}
    valid = "withdrawn" if r["withdrawn"] else {
        None: to, "withdrawn": "withdrawn", "newer": "there is a newer one", "expired": f"no longer, it was good {to}",
        "again": f"{to}. Glasses were measured again on {day(st.get('on'))}: ask the doctor which one is right",
        "unsigned": "typed at the visit, not confirmed by the doctor: ask the clinic",
        "held": f"{to}. The doctor corrected the note of that visit later: ask whether this still holds"}[st.get("state")]
    pd = f"pupillary distance {r['pd_mm']:g} mm" if r["pd_mm"] else ""
    return [day(of_day(r["created_at"])), "Glasses" if r["kind"] == "glasses" else "Contact lenses", one(r["od"]), one(r["os"]), ", ".join(x for x in (pd, r["notes"]) if x), valid]


def _shown(data: bytes) -> tuple[str, bool]:
    """A picture small enough to stand in the page, inside the page itself, so that the page is whole wherever it is opened; and whether its brightness was changed for that."""
    im = Image.open(io.BytesIO(data))
    im.draft("RGB", (LONGEST, LONGEST))      # a big photo is read at a fraction of its size at once: ten times quicker
    if deep := im.mode[0] in "IF":           # 16 bits of grey: cut to 8 they would be a white page
        im = im.convert("F")
        low, high = im.getextrema()
        scale = 255 / ((high - low) or 1)
        im = im.point(lambda v: v * scale - low * scale).convert("L")
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((LONGEST, LONGEST))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode(), deep


def _read(i, view, paper) -> tuple[bytes | None, bytes | None]:
    """The original as it was stored (needed for the file, or when it is itself what the page shows) and what the page shows. A file that is not what was stored is as good as gone."""
    original = small = None
    if not paper or view == i["object_key"]:
        original = storage.backend().get(i["object_key"])
        if hashlib.sha256(original).hexdigest() != i["sha256"]:
            raise storage.ObjectMissing("damaged")
    if view:
        try:
            small = original if view == i["object_key"] else storage.backend().get(view)
        except storage.ObjectMissing:
            if original is None:      # in the file only the small picture for the page is gone: the original is there
                raise
    return original, small


def _pictures(d, paper: bool, keep):
    """The scans with what the doctor wrote about them. `keep(name, bytes)` puts an original beside the page. One picture in memory at a time; a step after each."""
    out, n = [], {"pictures": 0, "missing": 0, "reports": 0}
    for s in d["studies"]:
        name, taken = KINDS.get(s["kind"], s["kind"]) + eye(s["eye"]), day(_taken(s))
        out.append(f"<article class='scan'><h3>{e(taken)}: {e(name)}</h3>" + (f"<p>{e(s['description'])}</p>" if s["description"] and (s["instances"] or not s["image_revision"]) else ""))
        out.extend(f"<p class='words'><b>{e(w['reviewed_by_name'] or 'The physician')} wrote on {e(day(of_day(w['reviewed_at'])))}:</b> {e(w['interpretation'])}</p>" for w in s["words"])
        if s["words"] and s["words"][-1]["image_revision"] < s["image_revision"]:
            out.append("<p>A picture was added after that, and the doctor has written nothing about it yet.</p>")
        if s["withheld"]:
            out.append("<p>Earlier words of the doctor are not in this copy: they were also about a picture that was taken off or replaced since. Ask the clinic about them.</p>")
        if not s["instances"] and s["image_revision"]:
            out.append("<p>All its pictures were taken off the chart.</p>")
        elif not s["words"] and not s["withheld"]:
            out.append("<p>No doctor's words are on file for this one yet.</p>")
        for i in s["instances"]:
            n["pictures"] += 1
            file = f"pictures/{n['pictures']:03d}_{_taken(s)}_{s['kind']}{'_' + i['laterality'] if i['laterality'] in EYES else ''}.{FILES[i['format']]}"
            label = f"{taken}, {EYES.get(i['laterality'], 'eye not recorded')}" if s["kind"] != "outside_report" else taken
            try:
                original, small = _read(i, i["preview_key"] or (i["object_key"] if i["format"] in ("jpeg", "png") else None), paper)
            except storage.ObjectMissing:
                n["missing"] += 1
                out.append(f"<p class='fix'><b>This picture is missing here ({e(label)}).</b> Its file could not be read when this copy was made. Ask the clinic for it.</p>")
                if not paper:
                    keep(f"pictures/{n['pictures']:03d}_missing.txt", b"This picture could not be read when this copy was made. Ask the clinic for it.\n")      # also a sign of life: a silent answer is cut off
                yield
                continue
            if not paper:
                keep(file, original)
            try:
                shown, deep = _shown(small) if small else (None, False)
            except Exception:      # Pillow raises a dozen kinds for odd files that it took in: one of them must not keep a person from their record
                shown, deep = None, False
            where = f"The original is the file {file}." if not paper else ""
            more = (f"A series of pictures: this {i['preview_note'].removeprefix('preview ')}. " if i["preview_note"] else "") + ("Its brightness was adapted for this page. " if deep else "")
            if shown:
                out.append(f"<figure><img alt='{e(name)}' src='{shown}'><figcaption>{e(label)}. {e(more)}{e(where)}</figcaption></figure>")
            else:
                n["reports"] += 1
                what = "A PDF document" if i["format"] == "pdf" else "A picture that only a scan viewer can open" if i["format"] == "dicom" else "A picture that this page cannot show"
                out.append(f"<p>{what} ({e(label)}). {e(where or 'It cannot be printed with this page: ask the clinic for the file.')}</p>")
            yield
        out.append("</article>")
    return "".join(out), n


STYLE = """.rec{max-width:820px;margin:0 auto;padding:24px;color:#111;background:#fff;font:15px/1.45 Inter,Arial,sans-serif}.rec h1{font-size:25px;margin:18px 0 4px}.rec h2{font-size:19px;margin:30px 0 8px;padding-bottom:4px;border-bottom:2px solid #111}
.rec h3{color:#111;text-transform:none;letter-spacing:0;font-size:16px;margin:18px 0 2px}.rec h4{font-size:14px;margin:12px 0 2px}.rec p{margin:0 0 6px;overflow-wrap:anywhere}.rec .words{white-space:pre-wrap}.rec ul{margin:0;padding-left:20px}.rec li{overflow-wrap:anywhere}.rec .by,.rec figcaption,.rec footer{color:#444;font-size:13px}
.rec table{width:100%;border-collapse:collapse;margin:6px 0;font-size:14px}.rec th{text-transform:none;letter-spacing:0;background:none;text-align:left;font-size:12px;color:#444;border-bottom:1px solid #111;padding:3px 10px 3px 0}.rec td{border-bottom:1px solid #ccc;padding:4px 10px 4px 0;vertical-align:top;overflow-wrap:anywhere}
.rec .fix{border:2px solid #111;padding:6px 12px;margin:8px 0}.rec .fix h4{margin-top:0}.rec figure{margin:10px 0}.rec img{max-width:100%;max-height:640px;display:block}.rec .visit+.visit{border-top:1px solid #ccc;margin-top:18px}
@page{margin:14mm;@bottom-right{content:"Page " counter(page) " of " counter(pages);font:9pt Arial}}
@media print{.rec{max-width:none;padding:0;font-size:11pt}.rec tr,.rec figure,.rec li,.rec .fix{break-inside:avoid}.rec h2,.rec h3,.rec h4{break-after:avoid}.rec img{max-height:150mm}}"""


def write(d: dict, paper: bool, keep):
    """The copy as one page, and what it holds in numbers. A generator: one step after each picture."""
    p, c = d["patient"], d["clinic"]
    place = " ".join(x for x in (c["city"] and c["city"] + ",", c["state"], c["zip"]) if x)
    home = ", ".join(x for x in (p["address_line"], " ".join(x for x in (p["city"], p["state"], p["zip"]) if x)) if x)
    on_eye = lambda x: EYES.get(x["eye"], "")      # noqa: E731
    pictures, n = yield from _pictures(d, paper, keep)
    none = (d["asked"].get("allergies") or {}).get("known_none")
    kinds = {"cash": "cash", "card": "card", "check": "check"}
    money = lambda x: "" if x is None else f"${x:,.2f}"      # noqa: E731

    def state(b):
        said = ("billed to the patient" if b["self_pay_amount"] is not None and b["clearinghouse_status"] != "paid" else "taken back from the insurer" if b["frequency_code"] == "8" and b["clearinghouse_status"] == "paid"
                else "closed" if b["closed_at"] and b["clearinghouse_status"] != "paid" else CLAIMS.get(b["clearinghouse_status"], "not sent to the insurer yet"))
        return said + (", a second insurer has been asked" if b["waiting"] else "") + (". A change of this bill is being worked on" if b["changing"] else "")

    def plan(k):
        payer, member, holder = (p[f"{k}_{x}"] for x in ("payer_id", "member_id", "holder"))
        return payer and f"{payer}{f', member {member}' if member else ''}" + (f", through {holder['first_name']} {holder['last_name']}" if holder else "")

    details = [(k, v) for k, v in (
        ("Address", home), ("Phone", p["phone"]), ("E-mail", p["email"]), ("Emergency contact", p["emergency_contact"]), ("Language", ", ".join(x for x in (p["language"], "interpreter needed" if p["needs_interpreter"] else "") if x)),
        ("Primary care", ", ".join(x for x in (p["primary_care_name"], p["primary_care_contact"]) if x)), ("Referred by", ", ".join(x for x in (p["referring_name"], p["referring_contact"]) if x)),
        ("Insurance", plan("insurance")), ("Second insurance", plan("second")), ("On file before as", "; ".join(f"{x['first_name']} {x['last_name']}, born {day(x['dob'])}" for x in d["former"]))) if v]

    page = "".join((
        f"<header><b>{e(c['name'])}</b><br>{e(', '.join(x for x in (c['address_line'], place, c['phone']) if x))}</header>",
        "<h1>Copy of the medical record</h1>",
        f"<p><b>{e(p['first_name'])} {e(p['last_name'])}</b>, born {e(day(p['dob']))}{e({'F': ', female', 'M': ', male'}.get(p['sex'], ''))}</p>",
        f"<p>Made on {e(day(d['today']))}. " + (f"It holds what happened or was written down on {e(day(d['since']))} or later, and the lists of allergies, medicines and problems as they are now." if d["since"] else "It holds the whole record.") + "</p>",
        "<p>Not in it: the notes of visits that the doctor has not signed yet or that were cancelled, drafts and dictations, things that were filed here by mistake and taken off, the staff's own tasks, past bookings, and the letters exchanged with insurers (only that a sheet of facts went to one, and when). "
        "If you think that something is missing or wrong, tell the clinic.</p>",
        "<p class='by'>Short forms: OD right eye, OS left eye, OU both eyes; qd, bid, tid, qid once, twice, three times, four times a day; qhs at bedtime; prn as needed.</p>",
        _section("On file about you", "<table><tbody>" + "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in details) + "</tbody></table>" if details else ""),
        _section("Allergies", _lines(" ".join(x for x in (a["substance"], a["reaction"] and f"({a['reaction']})", a["severity"]) if x) for a in d["allergies"]) if d["allergies"]
                 else "" if d["said"]["allergies"] else f"<p>{'The patient said that there are none.' if none else 'None are written down.'}</p>",
                 d["said"]["allergies"] and "<p><b>Spoken about at a visit, and not settled yet whether it belongs on this list. Tell the clinic if you know:</b></p>" + _lines(d["said"]["allergies"])),
        _section("Medicines", _table(("Medicine", "Eye", "How to use it", "On the list since"), [(m["name"], on_eye(m), ". ".join(x for x in ((m["sig"] or "").rstrip("."), told_meds.used(m)) if x), day(of_day(m["recorded_at"]))) for m in d["medications"]]) if d["medications"] else "<p>None are on the list.</p>",
                 d["said"]["stops"] and "<p><b>Not settled yet: a doctor's plan may have stopped or changed one of these. Ask the clinic before you go on with it:</b></p>" + _lines(d["said"]["stops"]),
                 d["said"]["taken"] and "<p><b>Said about the medicines at a visit, and the list was not checked with you since. Tell the clinic what is right:</b></p>" + _lines(f"\u201c{x}\u201d" for x in d["said"]["taken"]),
                 "<h3>Earlier medicines</h3>" + _table(("Medicine", "Eye", "How it was used", "On the list from", "until", "Why it was taken off"), [(m["name"], on_eye(m), m["sig"], day(of_day(m["recorded_at"])), day(of_day(m["stopped_at"])), m["stopped_reason"]) for m in d["earlier"]]) if d["earlier"] else "",
                 d["slips"] and f"<p>{'One medicine' if d['slips'] == 1 else f'{d['slips']} medicines'} that had been put on this list by mistake {'is' if d['slips'] == 1 else 'are'} not shown.</p>"),
        _section("Problems", _table(("Problem", "Eye", "Code", "On the list since"), [(x["description"], on_eye(x), x["code"], day(of_day(x["recorded_at"]))) for x in d["problems"]]) if d["problems"] else "<p>None are on the list.</p>",
                 d["said"]["problems"] and "<p><b>Spoken about at a visit, and not settled yet whether it belongs on this list. Tell the clinic if you know:</b></p>" + _lines(d["said"]["problems"]),
                 "<h3>Earlier problems</h3>" + _table(("Problem", "Eye", "Code", "Ended"), [(x["description"], on_eye(x), x["code"], day(of_day(x["ended_at"])) + (", replaced by a new line" if x["status"] == "replaced" else "")) for x in d["over"]]) if d["over"] else ""),
        _section("Measurements", _table(("Visit", *(f"{label}, {side}" for k, label in PAIRS[:3] for side in ("right", "left"))), rows) if (rows := _numbers(d)) else "",
                 "<h3>Target pressure</h3>" + _lines(f"{day(of_day(t['set_at']))}, {EYES[t['eye']]}: " + (f"{t['mmhg']} mmHg" if t["mmhg"] is not None else "no target any more") + f", set by {t['by']}" for t in d["targets"]) if d["targets"] else ""),
        _section("Visits", "".join(_visit(d, v) for v in d["visits"]) or "<p>No signed visit in this time.</p>"),
        _section("Treatments", _table(("Day", "Treatment", "Eye", "Drug", "Remark"), [(day(t["done_on"]), t["name"], on_eye(t), _drug(t), "" if t["encounter_id"] else ". ".join(x for x in (f"Written on the chart on {day(of_day(t['recorded_at']))}, not with a signed visit", t["note"]) if x)) for t in d["treatments"]]) if d["treatments"] else ""),
        _section("Glasses and contact lens prescriptions", _table(("Written on", "For", "Right eye", "Left eye", "Remark", "Good"), [_rx(r) for r in d["prescriptions"]]) if d["prescriptions"] else ""),
        _section("Scans, photos and reports", pictures),
        _section("Tests and referrals: what came of them", _table(("Written down on", "What", "Eye", "In the words of the clinic"), [(day(of_day(t["done_at"])), t["title"], on_eye(t), ("Not done. " if t["status"] == "cancelled" else "") + t["resolution"]) for t in d["results"]]) if d["results"] else ""),
        _section("Letters to other doctors", "".join(f"<article><h3>{e(day(of_day(x['sent_at'])))}: to {e(x['to_name'])}, {e(x['how'])}{e(', about the visit on ' + day(dt.date.fromisoformat(x['content']['visit'])) if x['content'].get('visit') else '')}{', corrected' if x['corrects'] else ''}</h3>"
                                                     + "".join(f"<h4>{e(s['title'])}</h4>" + "".join(f"<p class='words'>{e(t)}</p>" for t in s["lines"]) for s in x["content"].get("sections") or []) + "</article>" for x in d["letters"])),
        # what an insurer's sheet says stands in this copy already, visit by visit: only that it went
        _section("Notes for work or school, and facts for the insurer", "".join(f"<article><h3>{e(day(of_day(x['given_at'])))}: {e(x['how'])}{', corrected' if x['corrects'] else ''}</h3>"
                                                                                + _lines(x["content"]["lines"] if x["kind"] == "work" else [f"Facts for the insurer about {x['drug']}" + (f", {x['content']['eye']}" if x["content"].get("eye") else "") + f", as of {day(dt.date.fromisoformat(x['content']['as_of']))}"]) + "</article>"
                                                                                for x in d["papers"]) if d["papers"] else ""),
        _section("Phone calls and what was said at a booking", "".join(f"<article><h3>{e(day(of_day(x['taken_at'])))}</h3><p class='words'>{e(x['said'])}</p>" + _lines(_answer(a, {str(o["med_id"]) for o in x["ordered"]}) for a in x["answers"] if a["answer"] != "again") + "</article>" for x in d["calls"])),
        _section("Notes of the doctor for the next visit", _table(("Said on", "By", "Note", "Dealt with on"), [(day(n["said_on"]), n["by"], n["words"], day(n["ended_on"]) if n["ended_on"] else "") for n in d["next_time"]]) if d["next_time"] else ""),
        _section("Coming up", _lines([f"Booked: {day(of_day(x['starts_at']))}, {x['starts_at']:%I:%M %p}, {x['doctor']}" for x in d["booked"]] + [f"To come back around {day(x['due_on'])}: {x['reason']}" for x in d["recalls"]]) if d["booked"] or d["recalls"] else ""),
        _section("Bills and payments",
                 _table(("Visit", "Codes", "Charge", "Paid by insurance", "Your part", "Where it stands"), [(day(b["date_of_service"]), ", ".join("-".join((x["code"], *(x.get("modifiers") or []))) for x in b["cpt_codes"]), money(b["total_charges"]),
                         money((b["paid_amount"] or 0) + (b["second_paid"] or 0)) if b["clearinghouse_status"] == "paid" else "", money(b["share"]) + (f", of which {money(b['written_off'])} is not charged" if b["written_off"] else ""), state(b)) for b in d["bills"]]) if d["bills"] else "",
                 _table(("Day", "", "Amount", "How"), [(day(of_day(y["taken_at"])), PAID.get(y["kind"], y["kind"]), money(abs(y["amount"])), kinds.get(y["method"], "another way")) for y in d["payments"]]) if d["payments"] else "",
                 _table(("Statement printed on", "Asked for"), [(day(of_day(s["printed_at"])), money(s["amount"])) for s in d["statements"]]) if d["statements"] else "",
                 (f"<p><b>{'Still to pay' if d['balance'] > 0 else 'Paid ahead'} on {e(day(d['today']))}: {money(abs(d['balance']))}</b>{' (all visits and payments together, also the earlier ones that are not in this copy)' if d['since'] else ''}</p>" if d["balance"] else "")),
        f"<footer><p>End of the copy of the record of {e(p['first_name'])} {e(p['last_name'])}. {e(c['name'])}, {e(day(d['today']))}.</p></footer>"))
    return f"<div class='rec'><style>{STYLE}</style>{page}</div>", {"visits": len(d["visits"]), "letters": len(d["letters"]), "slips": d["slips"], **n}


def _numbers(d) -> list[tuple]:
    rows = []
    for v in d["visits"]:
        note = d["notes"][v["encounter_id"]]
        f = next(n for n in reversed(note) if n["kind"] == "signed")["content"].get("findings") or {}
        found = [f.get(f"{k}_{side}") for k, _ in PAIRS[:3] for side in ("od", "os")]
        if any(x not in (None, "") for x in found):
            rows.append((day(v["date_of_service"]) + (" (see the correction)" if any(n["kind"] == "amendment" and "billing_codes" not in n["content"] for n in note) else ""), *found))
    return rows


def _answer(a, stands) -> str:
    """One answer to a call. A refill that the doctor took back later, or that ended with its medicine, was not ordered in the end."""
    refills = "; ".join(r["line"] + ("" if str(r["med_id"]) in stands else " (this refill was cancelled later)") for r in a["refills"])
    return " ".join(x for x in (f"{day(of_day(a['answered_at']))}, {a['doctor']}:", ANSWERS.get(a["answer"]), refills, a["words"]) if x)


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
    loose = _loose(conn, patient_id)      # what it is stands in the tasks of those who settle it: not for this screen
    if loose["allergies"]:
        tell.append("An allergy that was mentioned at a visit is not on the chart yet. The copy says so. Better: have a technician settle it first.")
    if loose["stops"]:
        tell.append("Nobody has settled yet whether the doctor's plan stopped one of the medicines. The copy says so. Better: have a technician settle it first.")
    if loose["taken"]:
        tell.append("Something was said about the medicines that is not on the list yet. The copy says so. Better: have a technician check the list with the patient first.")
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


class _Out:
    """Where the copy is written to: what is finished leaves with take(), so that nothing piles up. zipfile goes back to a file's head after writing it, and that is always still here."""

    def __init__(self):
        self.buf, self.gone, self.sha = io.BytesIO(), 0, hashlib.sha256()

    def write(self, data):
        return self.buf.write(data)

    def tell(self):
        return self.gone + self.buf.tell()

    def seek(self, to, whence=0):
        self.buf.seek(to - self.gone if whence == 0 else to, whence)

    def flush(self):
        pass

    def take(self) -> bytes:
        data, self.buf = self.buf.getvalue(), io.BytesIO()
        self.gone += len(data)
        self.sha.update(data)
        return data


@app.post("/patients/{patient_id}/record-copies")
def make_copy(patient_id: UUID, body: CopyIn, request: Request, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Write the copy and hand it back while it is written: a file (the page, and every picture as it was stored) or the page to print. How it ended stands in its last words (above)."""
    if body.since and not dt.date(1900, 1, 1) <= body.since <= db.today(conn):
        raise HTTPException(422, "the first day is in the future" if body.since.year > 1900 else "write the year with four digits")
    d, paper = gather(conn, patient_id, body.since), body.form == "paper"
    d["print"] = _print(d)
    return StreamingResponse(_leave(d, body, user, request), media_type="text/html; charset=utf-8" if paper else "application/zip",
                             headers={"X-Content-Type-Options": "nosniff", **({"Content-Security-Policy": "sandbox"} if paper else {"Content-Disposition": 'attachment; filename="record.zip"'})})


def _leave(d, body, user, request):
    """The bytes of the answer. The reading of the chart is over and logged; the database is asked once more at the end (_on_file)."""
    out, paper, z = _Out(), body.form == "paper", None

    def steps(work):
        while True:
            try:
                next(work)
            except StopIteration as done:
                return done.value
            yield b"\n" if paper else out.take()      # a line break in front of the page: nobody waits in silence
    try:
        if paper:
            page, contents = yield from steps(write(d, True, None))
            out.write(page.encode())
            yield out.take()
            yield f"<!--record-copy:{_on_file(d, body, user, contents, out)}-->".encode()
        else:
            z = zipfile.ZipFile(out, "w", zipfile.ZIP_STORED)
            page, contents = yield from steps(write(d, False, lambda name, data: z.writestr(name, data)))
            z.writestr("record.html", "<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'><title>Copy of the medical record</title></head>"
                       f"<body>{page}</body></html>", zipfile.ZIP_DEFLATED)
            yield out.take()
            z.comment = f"record-copy:{_on_file(d, body, user, contents, out)}".encode()      # a zip file ends with its comment
            z.close()
            yield out.take()
    except Exception as exc:
        if z:
            z.fp = None      # given up: it must not try to finish itself later
        why = exc if isinstance(exc, HTTPException) else HTTPException(503, "The pictures cannot be reached at the moment, so no copy was made. Try again in a few minutes.") if isinstance(exc, storage.StorageError) else None
        if not why:
            print("a copy of a record failed:", logsafe.error(exc))
            why = HTTPException(500, "The copy could not be made. Try again, and tell the administrator if it happens again.")
        audit.failed(user, request, why, None)
        yield f"\nrecord-copy-failed:{why.detail}".encode()


def _on_file(d, body, user, contents, out) -> UUID:
    """The copy is ready: write down that it was made, unless what it was made from has changed in a way that must not go out."""
    pid = d["patient"]["patient_id"]
    with db.scoped(user["clinic"], user["sub"]) as conn:
        if conn.execute("SELECT session_check(%s, %s, %s, %s, false, make_interval(secs => %s)) AS why", (user["sid"], user["sub"], user["clinic"], user["role"], config.SESSION_ACTIVITY_WRITE_SECONDS)).fetchone()["why"]:
            raise HTTPException(401, auth.SESSION_ENDED)      # signed out, or the account was closed, meanwhile
        here = conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR KEY SHARE", (pid,)).fetchone()      # waits for a join or separation under way
        if not here or join_charts_of(conn, pid) != d["joins"]:
            raise HTTPException(409, "This chart was joined with another one, or separated from it, while the copy was being made. So no copy was made. Open the patient's page again and make it from there.")
        with conn.transaction(force_rollback=True):      # the chart once more, only to compare: this reading shows nobody anything new, so its log lines go again
            same = _print(gather(conn, pid, body.since)) == d["print"]
        if not same:
            raise HTTPException(409, "Something on the chart was changed while the copy was being made, so no copy was made. Make it again.")
        return conn.execute("INSERT INTO record_copies (patient_id, form, since, asked_by, asked_name, contents, sha256) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING copy_id",
                            (pid, body.form, body.since, body.asked_by, body.asked_name, Jsonb(contents), out.sha.hexdigest())).fetchone()["copy_id"]


class GivenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to: required_text(2, 200)
    how: Literal["in person", "mailed", "faxed", "sent another way"] = "in person"


@app.post("/record-copies/{copy_id}/given")
def copy_given(copy_id: UUID, body: GivenIn, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Somebody has it now: to whom and how, once."""
    row = conn.execute("UPDATE record_copies SET given_to = %s, given_how = %s, given_by = %s, given_at = clock_timestamp() WHERE copy_id = %s AND given_at IS NULL RETURNING copy_id",
                       (body.to, body.how, user["sub"], copy_id)).fetchone()
    if not row:
        raise HTTPException(*((409, "this copy has already been recorded as given") if conn.execute("SELECT 1 FROM record_copies WHERE copy_id = %s", (copy_id,)).fetchone() else (404, "copy not found")))
    return {"copy_id": copy_id, "given_to": body.to}
