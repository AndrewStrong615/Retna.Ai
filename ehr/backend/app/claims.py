"""Correcting a claim after signing (migration 017).

  GET  /claims/{id}          one claim with every version of it, for the biller
  POST /claims/{id}/correct  replace a claim that is in review, rejected, failed, denied, paid or long unanswered with a corrected one
  POST /claims/{id}/still-waiting  the payer was asked and has not decided: ask again on a chosen day
  POST /claims/{id}/close    nothing more will be billed (denial accepted, or not needed): off the list, with a reason (migration 022)
  POST /claims/{id}/bill-patient  nobody insures this visit: the patient owes the clinic's fees for it (migration 037)
  POST /claims/{id}/void     the payer paid a claim that should never have been billed: ask it to take the claim back (migration 027)
  POST /claims/{id}/answer   the physician says whether the visit supports codes they never signed

A correction never edits: it creates a new claim row (status 'review', approved like any other) and freezes the old one.
The signed note does not change. The biller may drop codes and change billing modifiers with a reason, but a code, or the
eye of a code, that the physician never signed must be confirmed by them, in an amendment, before the claim can be
approved (unsigned_codes): billers cannot read the note, so they cannot vouch for what it documents. The amendment stores
all codes of the claim they said yes to, as data; its text is never searched ("do not bill 67028-RT" names the code too).
"""
import datetime as dt
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, charges, clearinghouse, coding, db, insured, scribe
from .main import _amendment, _task, app, conn_for
from .textcheck import required_text

CORRECTABLE = ("review", "rejected", "error", "denied", "paid")
SIDES = ("RT", "LT", "50", "E1", "E2", "E3", "E4")   # E1-E4: which eyelid
LATE_ANSWER = [f"Late answer to a replaced claim: {x}" for x in ("paid", "denied", "taken back")] + ["An insurer answered a visit that was billed to the patient"]   # titles of tasks made by /remit
# Tasks about money at the second insurer (second_claims.py): no step on the first insurer's claim settles them, so a person ends them
SECOND_TASKS = ["The second insurer has an outdated claim", "The second insurer may pay twice", "The second insurer paid an outdated claim"]
ASK_PAYER = "Ask the payer about the earlier claim"   # made when a claim is closed, ended by /remit
NO_INSURER = "no insurance on file: add it to the patient's chart, or bill the patient"   # web/app/claims/page.tsx looks for it
NO_INSURER_VOID = "it is not recorded which insurer paid this claim: add that insurer to the patient's chart, then approve taking it back"
ASK = "Confirm codes for a corrected claim"   # title of the provider's task (also in web/app/tasks/page.tsx)


def _keys(claim) -> Counter:
    """What the physician vouches for: each code, with its side when it has one ("67028-LT"), and its units when more than one. Not the drug lines:
    those come from the treatments on the chart, which the physician signed (charges.py)."""
    return Counter(["-".join([c["code"], *[s for s in SIDES if s in c["modifiers"]]]) + (f" x{c['units']}" if c.get("units", 1) > 1 else "") for c in claim["cpt_codes"] if "drug" not in c]
                   + [d["code"] for d in claim["icd10_codes"]])


def _processed(claim) -> bool:
    """The payer decided this claim. paid_amount also marks a denial that the pre-017 resubmit wiped."""
    return claim["clearinghouse_status"] in ("denied", "paid") or claim["paid_amount"] is not None


def _went_out(claim) -> bool:
    """An attempt was made to send it, so an insurer may have it whatever the clearinghouse said."""
    return bool(claim["last_attempt_at"] or claim["submitted_at"])


def _taken_back(claim) -> bool:
    """A void the payer has processed: for the payer the visit was never billed."""
    return claim["frequency_code"] == "8" and claim["clearinghouse_status"] == "paid"


def _versions(conn, encounter_id) -> list:
    """Every version of the visit's claim, oldest first; cancelled = a processed void ended it at the payer."""
    versions = conn.execute("SELECT b.*, claim_cancelled(b) AS cancelled, u.full_name AS corrected_by_name, x.full_name AS closed_by_name FROM billing_claims b "
                            "LEFT JOIN users u ON u.user_id = b.corrected_by LEFT JOIN users x ON x.user_id = b.closed_by WHERE encounter_id = %s "
                            "ORDER BY b.created_at, b.superseded_at NULLS LAST", (encounter_id,)).fetchall()
    for v in reversed(versions):   # sent before migration 028: it went to the insurer that later PAID a claim naming its number
        if not v["payer_id"]:
            w = next((w for w in versions if w["payer_id"] and w["clearinghouse_status"] == "paid" and w["original_ref"] and (
                      w["original_ref"] == v["payer_claim_number"] or (not v["payer_claim_number"] and w["replaces_claim_id"] == v["claim_id"]))), None)
            v.update({k: w[k] for k in ("payer_id", "member_id", "plan_holder")} if w else {})
    return versions


def _standing(versions) -> list:
    """What the payer still counts, or may. A void is no bill, and one it refused says nothing about the bill."""
    return [v for v in versions if not v["cancelled"] and v["frequency_code"] != "8"]


def _same_insurer(version, payer) -> bool:
    """Not known (sent before migration 028, or never sent) counts as the same."""
    return None in (version["payer_id"], payer) or version["payer_id"] == payer


def _voidable(versions) -> list:
    """The paid claims a void could take back, one per insurer (its newest): two insurers may both have paid."""
    live = next((v for v in versions if not v["superseded_at"]), None)
    if not live or live["clearinghouse_status"] not in ("review", "rejected", "denied", "paid"):
        return []   # on its way, or unanswered: first find out what the payer has
    if live["frequency_code"] == "8" and live["clearinghouse_status"] == "review" and not live["closed_at"]:
        return []   # already being taken back
    return list({v["payer_id"]: v for v in _standing(versions) if v["clearinghouse_status"] == "paid"}.values())


def _vouched(conn, claim) -> Counter:
    """The one set of codes the physician stands behind: the last claim they confirmed, else the claim they signed. Never
    the two together: "it was the right eye" replaces the left eye, it does not add to it."""
    r = conn.execute("SELECT content->'billing_codes' AS codes FROM notes WHERE encounter_id = %s AND kind = 'amendment' "
                     "AND content ? 'billing_codes' ORDER BY version DESC LIMIT 1", (claim["encounter_id"],)).fetchone()
    return Counter(r["codes"]) if r else _keys(conn.execute(
        "SELECT cpt_codes, icd10_codes FROM billing_claims WHERE encounter_id = %s AND replaces_claim_id IS NULL",
        (claim["encounter_id"],)).fetchone())


def unsigned_codes(conn, claim) -> list[str]:
    """Codes on this corrected claim beyond what the physician stands behind. A line billed more often counts too."""
    # a void bills nothing: it repeats the codes only so that the payer finds the claim
    return sorted((_keys(claim) - _vouched(conn, claim)).elements()) if claim["replaces_claim_id"] and claim["frequency_code"] != "8" else []


def _insurers(conn, versions, patient_id) -> dict:
    """Every insurer this visit's claims went to, and the one on the patient's chart now: {payer_id: {member_id, holder, on_chart}}."""
    out = {v["payer_id"]: {"member_id": v["member_id"], "holder": v["plan_holder"], "on_chart": False} for v in versions if v["payer_id"]}
    now = conn.execute("SELECT payer_key(insurance_payer_id) AS payer_id, insurance_member_id AS member_id, insurance_holder AS holder FROM patients "
                       "WHERE patient_id = %s", (patient_id,)).fetchone()
    if now["payer_id"]:
        out[now["payer_id"]] = {"member_id": now["member_id"], "holder": now["holder"], "on_chart": True}
    return out


def insurer_changed(claim, insurers) -> str | None:
    """The chart's insurer, when it is another one than this claim went to. Which one the visit belongs to (a new plan
    since January, or the wrong plan on file that day) is not something the system can know."""
    now = next((p for p, x in insurers.items() if x["on_chart"]), None)
    return now if claim["payer_id"] and now and now != claim["payer_id"] else None


def insurer_unasked(conn, claim) -> str | None:
    """The chart's insurer, when it changed after this claim was sent or corrected, so that nobody chose between the two.
    A take-back always goes to the insurer that paid."""
    e = conn.execute("SELECT patient_id FROM encounters WHERE encounter_id = %s", (claim["encounter_id"],)).fetchone()
    now = insurer_changed(claim, _insurers(conn, [claim], e["patient_id"]))
    return now if claim["frequency_code"] != "8" and now != claim["chart_payer_id"] else None


def anothers_authorization(conn, claim) -> str | None:
    """The claim carries the prior authorization number of another patient (two charts were joined by mistake, join_charts.py), and none like it is on this patient's chart."""
    r = conn.execute("SELECT b.prior_auth_number AS n FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) WHERE b.claim_id = %s "
                     "AND EXISTS (SELECT 1 FROM prior_auths a WHERE a.auth_number = b.prior_auth_number AND a.patient_id <> e.patient_id) "
                     "AND NOT EXISTS (SELECT 1 FROM prior_auths a WHERE a.auth_number = b.prior_auth_number AND a.patient_id = e.patient_id)", (claim["claim_id"],)).fetchone()
    return r and f"prior authorization {r['n']} on this claim is another patient's: correct the claim"


def no_insurer(conn, claim) -> bool:
    """Neither this claim nor the patient's chart names an insurer: there is nobody to send it to."""
    return not claim["payer_id"] and chart_empty(conn, claim)


def chart_empty(conn, claim) -> bool:
    return not conn.execute("SELECT payer_key(insurance_payer_id) AS x FROM patients JOIN encounters USING (patient_id, clinic_id) "
                                                      "WHERE encounter_id = %s", (claim["encounter_id"],)).fetchone()["x"]


def _plan(chart, old, versions, payer) -> tuple[dict, str | None] | None:
    """Both of the patient's plans are with this insurer: the one that a correction of `old` goes to, and the member ID of the other one, whose claims and numbers are not this one's.
    It stays with the plan that it went to when the clinic has changed the order since, unless that plan refused it (often BECAUSE of the order) or it was taken back."""
    both = insured.plans(chart)
    if [p["payer"] for p in both] != [payer, payer]:
        return None
    paid = any(v["clearinghouse_status"] == "paid" and not v["cancelled"] and v["frequency_code"] != "8" and _same_insurer(v, payer) for v in versions)
    stays = old["payer_id"] == payer and insured.key(old["member_id"]) == insured.key(both[1]["member"]) and not next(v for v in versions if v["claim_id"] == old["claim_id"])["cancelled"] \
        and (paid or _went_out(old) and old["clearinghouse_status"] not in ("denied", "rejected"))
    to, other = both[::-1] if stays else both
    return to, insured.key(other["member"])


def _same_plan(version, payer, aside) -> bool:
    """aside: from _plan()."""
    return _same_insurer(version, payer) and not (aside and insured.key(version["member_id"]) == aside)


def _open_elsewhere(versions, payer, aside=None) -> str | None:
    """Other insurers (or plans) that got a claim for this visit and have not decided it: they may still pay."""
    return " and ".join(dict.fromkeys(v["payer_id"] if v["payer_id"] != payer else f"{payer} (member ID {v['member_id']})" for v in _standing(versions) if not _same_plan(v, payer, aside) and not v["posted_at"]
                 and (v["last_attempt_at"] or v["submitted_at"]) and v["clearinghouse_status"] in ("submitted", "accepted", "error"))) or None


def _as_second(conn, encounter_id, versions, payer, aside) -> dict | None:
    return insured.got_as_second(conn, encounter_id, payer, max((v["created_at"] for v in versions if v["payer_id"] == payer and _went_out(v)), default=None), aside)


def _unknown_insurer(claims, insurers) -> list[str]:
    """Warning for a claim that names a number from before migration 028, which nobody recorded an insurer for."""
    return [f"sent before insurers were recorded: check that {' or '.join(insurers) or 'the insurer on the chart'} is the one that has it"] \
        if any(not c["payer_id"] and (c["submitted_at"] or c["last_attempt_at"]) for c in claims) else []


def _payer_number(conn, claim, aside=None) -> str | None:
    """The number by which the payer knows what a correction of this claim replaces: its own; else that of an earlier claim
    decided after this one was made; else the one this claim named; else that of any decided claim of the visit."""
    versions = _versions(conn, claim["encounter_id"])
    me = next(v for v in versions if v["claim_id"] == claim["claim_id"])
    mine = _same_plan(me, claim["payer_id"], aside)   # not when this claim is about to be sent to another insurer
    named = None if me["cancelled"] or not mine else claim["original_ref"]   # never the number of a claim that was taken back
    # the number a void got in a refusal is not the number of a bill
    if mine and claim["payer_claim_number"] and claim["frequency_code"] != "8" and not me["cancelled"]:
        return claim["payer_claim_number"]
    last = max((v for v in _standing(versions) if v["payer_claim_number"] and _same_plan(v, claim["payer_id"], aside)), default=None,
               key=lambda v: (v["posted_at"] is not None, v["posted_at"] or v["created_at"]))
    later = last and last["posted_at"] and last["posted_at"] > claim["created_at"]
    return last["payer_claim_number"] if last and (later or not named) else named


def auth_on_file(conn, patient_id, dos, lines) -> str | None:
    """The newest approved prior authorization covering one of these lines (same code, not another eye) on that date."""
    for a in conn.execute("SELECT cpt_code, eye, auth_number FROM prior_auths WHERE patient_id = %s AND status = 'approved' "
                          "AND auth_number IS NOT NULL AND valid_until >= %s ORDER BY created_at DESC", (patient_id, dos)):
        other = {"OD": "LT", "OS": "RT"}.get(a["eye"])
        if any(c["code"] == a["cpt_code"] and not (other and {other, "50"} & set(c["modifiers"])) for c in lines):
            return a["auth_number"]
    return None


def close_tasks(conn, user, encounter_id, resolution, keep=()):
    """The one about a patient who was billed (LATE_ANSWER[-1]) always stays: no step on a claim gives their money back. So do SECOND_TASKS."""
    conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE encounter_id = %s "
                 "AND status = 'open' AND title <> ALL(%s) AND (kind IN ('claim-review', 'claim-rejected') OR (kind = 'clinical' AND title = %s))",
                 (user["sub"], resolution, encounter_id, [*keep, LATE_ANSWER[-1], *SECOND_TASKS], ASK))


@app.get("/claims/{claim_id}", dependencies=[Depends(auth.require_role("biller", "admin", "provider"))])
def get_claim(claim_id: UUID, conn=conn_for):
    """The claim, every version of it (oldest first), and the prior authorization on file for its codes."""
    c = conn.execute("SELECT b.*, claim_late(b) AS late, claim_cancelled(b) AS cancelled, e.patient_id, e.date_of_service FROM billing_claims b JOIN encounters e "
                     "USING (encounter_id, clinic_id) WHERE claim_id = %s", (claim_id,)).fetchone()
    if not c:
        raise HTTPException(404, "claim not found")
    versions = _versions(conn, c["encounter_id"])
    audit.read(conn, "billing_claims", versions, "claim_id")
    chart, standing = insured.chart(conn, c["patient_id"]), _standing(versions)
    aside = lambda p: (_plan(chart, c, versions, p) or (None, None))[1] if p else None      # noqa: E731
    return {**c, "state": charges.state(c), "versions": versions, "payer_number": _payer_number(conn, c, aside(c["payer_id"])),
            "payer_processed": any(_processed(v) for v in standing if _same_plan(v, c["payer_id"], aside(c["payer_id"]))),
            "insurer_changed": bool(insurer_changed(c, insurers := _insurers(conn, versions, c["patient_id"]))),
            "insurers": [{"payer_id": p, **x, "number": _payer_number(conn, {**c, "payer_id": p}, aside(p)),
                          "other_plan": p == c["payer_id"] and aside(p) is not None and aside(p) == insured.key(c["member_id"]), "billed": any(v["payer_id"] == p and _same_plan(v, p, aside(p)) for v in standing), "open_elsewhere": _open_elsewhere(versions, p, aside(p)), "as_second": _as_second(conn, c["encounter_id"], standing, p, aside(p)),
                          "processed": any(_processed(v) for v in standing if _same_plan(v, p, aside(p)))} for p, x in insurers.items()],
            "voidable": [{"payer_id": v["payer_id"], "payer_number": v["payer_claim_number"], "paid_amount": v["paid_amount"]} for v in _voidable(versions)],
            "self_pay": _self_pay(conn, c, versions), "drugs": charges.drug_box(conn, c),
            "waiting_for_confirmation": unsigned_codes(conn, c), "confirmed_codes": sorted(_vouched(conn, c).elements()),
            "claim_codes": sorted(_keys(c).elements()),
            "auth_on_file": auth_on_file(conn, c["patient_id"], c["date_of_service"], c["cpt_codes"])}


def _self_pay(conn, claim, versions) -> dict | None:
    """What the patient would owe if this visit were billed to them, or None when it may not be. Only a visit no insurer has
    decided: what a patient owes after a denial is a matter of the clinic's contract with that insurer, not of its fees."""
    if claim["superseded_at"] or claim["closed_at"] or claim["clearinghouse_status"] not in ("review", "rejected", "error") \
            or any(_processed(v) or v["payer_claim_number"] or (v["original_ref"] and (_went_out(v) or not v["superseded_at"])) for v in versions):   # a number on a replaced claim that never went out was a slip
        return None
    off = conn.execute("SELECT self_pay_discount AS x FROM clinics WHERE clinic_id = current_clinic()").fetchone()["x"]
    # may have arrived, and nobody decided it: a person must ask first, or the insurer pays as well. Rejected too: "duplicate" means an earlier try arrived
    unsure = any(_went_out(v) for v in versions)
    return {"unsure": unsure, "charges": claim["total_charges"], "discount": off, "open": charges.open_questions(claim),
            "no_fee": [c["code"] for c in claim["cpt_codes"] if c.get("charge", 0) is None] or charges.unpriced(claim, claim["date_of_service"]),
            "amount": ((claim["total_charges"] or Decimal(0)) * (100 - off) / 100).quantize(Decimal("0.01"), ROUND_HALF_UP),
            "insurer": conn.execute("SELECT coalesce(payer_key(insurance_payer_id), 'member ' || nullif(btrim(insurance_member_id), '')) AS x FROM patients WHERE patient_id = %s", (claim["patient_id"],)).fetchone()["x"]}


class Line(scribe.Code):
    units: int = Field(1, ge=1, le=9999)


class CorrectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 500)
    cpt_codes: list[Line] = Field(min_length=1, max_length=40)       # an 837P claim holds 50 lines; the drug lines are added to these
    icd10_codes: list[scribe.Diagnosis] = Field(min_length=1, max_length=12)
    prior_auth_number: str | None = Field(None, max_length=50, pattern=r"^[A-Za-z0-9][A-Za-z0-9 .\-]*$")
    payer_claim_number: str | None = Field(None, max_length=50, pattern=r"^[A-Za-z0-9][A-Za-z0-9 .\-]*$")
    send_to: str | None = Field(None, max_length=80)   # which insurer; needed when the chart's changed since the claim was sent
    member_id: str | None = Field(None, max_length=80)   # only for an insurer that is no longer on the chart
    not_on_file: bool = False   # "I checked: neither the clearinghouse nor the payer has the claim this one replaces"


@app.post("/claims/{claim_id}/exam-separate")
def exam_separate(claim_id: UUID, user=Depends(auth.require_role("biller", "admin")), conn=conn_for):
    """Modifier 25 (57 beside a surgery with 90 days of follow-up) on the visit code: a person says that the exam was separate work. Never set by itself."""
    c = charges.refresh(conn, claim_id)
    if not c or c["frequency_code"] == "8":
        raise HTTPException(409, "only a claim that waits for review can be changed here; correct it instead")
    visits = coding.resource(c["dos"])["visit_codes"]
    m = scribe.exam_modifier(x["code"] for x in c["cpt_codes"])
    exam = next((x for x in c["cpt_codes"] if x["code"] in visits and x["code"] != "99024"), None)
    if not m or not exam:
        raise HTTPException(409, "this claim has no exam beside a procedure")
    if scribe.exam_said(exam["modifiers"], [x["code"] for x in c["cpt_codes"] if scribe.exam_modifier([x["code"]])]):
        return c                                                         # the physician or this button said it already
    kept = [x for x in exam["modifiers"] if x not in ("25", "57")]
    if len(kept) > 3:
        raise HTTPException(409, f"{exam['code']} has four modifiers already: correct the claim")
    lines = [{**x, "modifiers": [m, *kept]} if x is exam else x for x in c["cpt_codes"]]
    audit.event(conn, "AMEND", "billing_claims", claim_id, {"modifier": m})
    return conn.execute("UPDATE billing_claims SET cpt_codes = %s, modifiers = %s WHERE claim_id = %s RETURNING *",
                        (Jsonb(lines), Jsonb(sorted({m for x in lines for m in x["modifiers"]})), claim_id)).fetchone()


@app.post("/claims/{claim_id}/correct", status_code=201)
def correct_claim(claim_id: UUID, body: CorrectIn, user=Depends(auth.require_role("biller", "admin")), conn=conn_for):
    charges.steady(conn)
    old = conn.execute("SELECT b.*, claim_late(b) AS late, e.patient_id, e.date_of_service AS dos, coalesce(u.full_name, 'the physician') AS provider_name FROM "
                       "billing_claims b JOIN encounters e USING (encounter_id, clinic_id) LEFT JOIN users u ON u.user_id = e.provider_id WHERE claim_id = %s FOR UPDATE OF b", (claim_id,)).fetchone()
    if not old:
        raise HTTPException(404, "claim not found")
    if old["superseded_at"]:
        raise HTTPException(409, "this claim was already replaced by a corrected one; reload the list")
    status = old["clearinghouse_status"]
    if status not in CORRECTABLE and not old["late"]:
        raise HTTPException(409, f"a claim that is {status} cannot be corrected yet: wait for the clearinghouse or payer to answer")

    # Did the payer take the earlier claim? Then this one must replace it by the payer's number, or it is a duplicate.
    versions = _versions(conn, old["encounter_id"])
    chart, every = insured.chart(conn, old["patient_id"]), versions
    cancelled = next(v for v in versions if v["claim_id"] == claim_id)["cancelled"]
    insurers = _insurers(conn, versions, old["patient_id"])
    versions = _standing(versions)
    now = insurer_changed(old, insurers)
    if (now and not body.send_to) or (body.send_to and body.send_to not in insurers):
        raise HTTPException(422, f"choose which insurer this visit belongs to: {' or '.join(insurers) or 'none is known'}" +
                            (f" (this claim went to {old['payer_id']}, but the patient's insurer is now {now})" if now else ""))
    payer = body.send_to or old["payer_id"]   # None: never sent, or before migration 028; the claim then follows the chart
    moved = bool(old["payer_id"]) and payer != old["payer_id"]
    if body.member_id and (not payer or insurers[payer]["on_chart"]):
        raise HTTPException(422, "the member ID of the insurer on the chart is changed on the patient's page")
    member, holder = (body.member_id or insurers[payer]["member_id"], insurers[payer]["holder"]) if payer else (None, None)
    plan, aside = _plan(chart, old, every, payer) or (None, None)
    member, holder = (plan["member"], plan["holder"]) if plan else (member, holder)
    other_plan = bool(aside) and not moved and insured.key(old["member_id"]) == aside
    paid_by = next((v["payer_id"] for v in versions if v["clearinghouse_status"] == "paid" and not _same_insurer(v, payer)), None)
    if paid_by:
        raise HTTPException(409, f"{paid_by} paid this visit: take that claim back before billing {payer}")
    # another insurer's number means nothing to this one
    of = lambda same: {n for v in versions if _same_plan(v, payer, aside) == same for n in (v["payer_claim_number"], v["original_ref"]) if n}
    as_second = payer and _as_second(conn, old["encounter_id"], versions, payer, aside)
    if body.payer_claim_number and not as_second and (body.payer_claim_number in of(False) - of(True) or (moved and body.payer_claim_number not in of(True) and not any(v["payer_id"] == payer for v in versions))):
        raise HTTPException(422, f"claim number {body.payer_claim_number} is not from {payer}{f', member ID {member}' if aside else ''}: leave it out")
    if as_second and body.payer_claim_number and insured.from_another(conn, old["encounter_id"], payer, body.payer_claim_number):
        raise HTTPException(422, f"claim number {body.payer_claim_number} is not from {payer}")
    # what it got as the second insurer came later than anything it got as the first one
    earlier = as_second and body.payer_claim_number and body.payer_claim_number != as_second["number"] and body.payer_claim_number in of(True)
    elsewhere = (moved or other_plan) and _open_elsewhere(versions, payer, aside)
    if elsewhere and not body.not_on_file:
        raise HTTPException(422, f"{elsewhere} got a claim for this visit and has not decided it: ask them first, then confirm it is not on file there")
    versions = [v for v in versions if _same_plan(v, payer, aside)]
    numbers = {v["payer_claim_number"] for v in versions}
    decided = [v for v in versions if v["posted_at"] and v["payer_claim_number"]]
    latest = max(decided, key=lambda v: v["posted_at"])["payer_claim_number"] if decided else None
    unsure = status == "error" or old["late"]
    # the number of an EARLIER version says nothing about whether this one arrived
    if unsure and not body.not_on_file and (moved or body.payer_claim_number in {None, old["original_ref"], *numbers}):
        raise HTTPException(422, ("the payer has not answered this claim: ask them first" if old["late"] else
                                  "the failed claim may have been received: check the clearinghouse first") +
                            ", then give the payer's claim number for it or confirm it is not on file")
    processed = any(map(_processed, versions))
    # A replacement that was rejected on the way still replaces the claim the payer processed before it.
    # So does one that never arrived: "not on file" is about the claim that failed or was not answered, not about the one before.
    ref = body.payer_claim_number or (_payer_number(conn, {**old, "payer_id": payer}, aside) if processed or (unsure and not moved) else None)
    # This insurer got the visit as the SECOND one since (the clinic has changed the order): a person says what it has on file, or it is billed twice
    if as_second and not body.not_on_file and (earlier or not body.payer_claim_number):
        raise HTTPException(422, f"{payer} got a claim for this visit as the second insurer (member ID {as_second['member'] or 'not known'}, {'number ' + as_second['number'] if as_second['number'] else 'not decided yet'}): ask them what they have, then give its number or "
                                 "confirm that it is not on file there")
    ref = None if as_second and not body.payer_claim_number else ref
    if processed and not ref:
        raise HTTPException(422, "the payer's claim number (on the remittance) is needed to replace a claim it has processed")
    if old["original_ref"] and not ref and not body.not_on_file and not cancelled and not moved and not other_plan:
        raise HTTPException(422, "this claim named a payer claim number: keep it, or confirm the payer has no such claim")

    try:
        rules = coding.resource(old["dos"])
    except LookupError as exc:
        raise HTTPException(422, {"problems": [str(exc)]})
    visits = [c for c in body.cpt_codes if c.code in rules["visit_codes"]]
    for d in body.icd10_codes:
        d.description = coding.icd10(old["dos"]).get(d.code, d.description)
    # A procedure-only claim is valid (visit bundled into it), so the visit code may be dropped here, not at signing.
    # Then every line is checked as a procedure, and the first also fills the slot the checks expect.
    b = scribe.Billing(visit_code=(visits or body.cpt_codes)[0], ncci_flags=[], diagnostics=[], icd10_codes=body.icd10_codes,
                       procedures=[c for c in body.cpt_codes if not visits or c is not visits[0]])
    problems = scribe.check(b, old["dos"], visit_required=bool(visits))
    if len(visits) > 1:
        problems.append("only one visit code fits on a claim")
    if problems:
        raise HTTPException(422, {"problems": list(dict.fromkeys(problems))})
    lines = [{k: v for k, v in c.model_dump().items() if k != "units" or v > 1} for c in body.cpt_codes]
    # the drugs stay as they were decided, except when another insurer gets the claim: each wants them its own way, so what a person chose is asked again.
    # A claim that was closed or taken back may have been so because of the drug: asked again too
    drugs = [x for x in old["cpt_codes"] if "drug" in x and not ((moved or old["closed_at"] or old["frequency_code"] == "8") and x.get("by"))]
    both = {x["code"] for x in drugs} & {x["code"] for x in lines}
    if both:
        raise HTTPException(422, {"problems": [f"{', '.join(sorted(both))} is already on the claim as the drug given at this visit: change it there"]})
    new_bill = charges.settle(conn, {"encounter_id": old["encounter_id"], "frequency_code": "1", "cpt_codes": lines + drugs, "drugs_unbilled": old["drugs_unbilled"], "payer_id": payer}, old["dos"])
    reasons = ["corrected claim: approve before it is sent"] + b.ncci_flags + \
        list(dict.fromkeys(scribe.claim_warnings(b, old["dos"]) + (scribe.postop_warning(b, None) if visits else [])))
    if no_insurer(conn, {**old, "payer_id": payer}):
        reasons.append(NO_INSURER)
    if moved:
        reasons.append(f"goes to {payer}; the claim before it went to {old['payer_id']}")
    if other_plan:
        reasons.append(f"goes to the plan with member ID {member}; the claim before it went to {old['member_id']}")
    if as_second and ref and ref == as_second["number"]:
        reasons.append(f"replaces claim {ref}, which {payer} got as the second insurer")
    reasons += _unknown_insurer([old, *versions] if ref else [], insurers)
    if len(insurers) > 1 and body.prior_auth_number:
        reasons.append(f"check that prior authorization {body.prior_auth_number} is from {payer or 'the right insurer'}: this patient has had {' and '.join(insurers)}")
    if ref and latest and ref != latest:
        reasons.append(f"replaces payer claim {ref}, but the payer's last answer has the number {latest}")
    if body.prior_auth_number and body.prior_auth_number != auth_on_file(conn, old["patient_id"], old["dos"], lines):
        reasons.append(f"prior authorization {body.prior_auth_number} is not the one on file for these codes and eye")

    conn.execute("UPDATE billing_claims SET superseded_at = now() WHERE claim_id = %s", (claim_id,))
    new = conn.execute(
        "INSERT INTO billing_claims (clinic_id, encounter_id, cpt_codes, icd10_codes, modifiers, total_charges, to_do, drugs_unbilled, "
        "clearinghouse_status, review_reasons, environment, coding_version, replaces_claim_id, correction_reason, corrected_by, "
        "frequency_code, original_ref, prior_auth_number, payer_id, member_id, plan_holder, chart_payer_id) VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, 'review', %s, %s, "
        "%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (old["encounter_id"], Jsonb(new_bill["cpt_codes"]), Jsonb([d.model_dump() for d in body.icd10_codes]),
         Jsonb(new_bill["modifiers"]), new_bill["total_charges"], Jsonb(new_bill["to_do"]), Jsonb(new_bill["drugs_unbilled"]),
         Jsonb(reasons), clearinghouse.environment(), coding.label(rules), claim_id, body.reason, user["sub"],
         "7" if ref else "1", ref, body.prior_auth_number, payer, member, holder and Jsonb(holder),
         next((p for p, x in insurers.items() if x["on_chart"]), None))).fetchone()
    charges.ask_admin(conn, new_bill["to_do"])
    charges.ended(conn, new, old)
    close_tasks(conn, user, old["encounter_id"], "claim corrected")
    _task(conn, old["patient_id"], old["encounter_id"], "claim-review", "Approve corrected claim", None, "biller",
          detail="A corrected claim is ready. It is sent only after it is approved on the Claims page.")
    waiting = unsigned_codes(conn, new)
    if waiting:
        _task(conn, old["patient_id"], old["encounter_id"], "clinical", ASK, None, "provider",
              detail=f"Visit of {old['dos']}, signed by {old['provider_name']}. The corrected claim bills "
                     f"{', '.join(sorted(_keys(new).elements()))}. Signed or confirmed so far: "
                     f"{', '.join(sorted(_vouched(conn, new).elements()))}. Only {old['provider_name']} can answer. "
                     f"Biller's reason: {body.reason}")
    audit.event(conn, "AMEND", "billing_claims", new["claim_id"],
                {"replaces": str(claim_id), "from": status, "frequency": new["frequency_code"], "unsigned_codes": len(waiting)})
    return {**new, "waiting_for_confirmation": waiting}


class VoidIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 500)
    insurer: str | None = Field(None, max_length=80)   # whose payment, needed when more than one insurer paid
    payer_claim_number: str | None = Field(None, max_length=50, pattern=r"^[A-Za-z0-9][A-Za-z0-9 .\-]*$")


@app.post("/claims/{claim_id}/void", status_code=201)
def void_claim(claim_id: UUID, body: VoidIn, user=Depends(auth.require_role("biller", "admin")), conn=conn_for):
    """The visit should never have been billed: a new claim row asks the payer to cancel the one it paid. It repeats that
    claim's codes and number, waits for approval like a correction, and changes no money until the payer answers."""
    old = conn.execute("SELECT b.*, e.patient_id FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) "
                       "WHERE claim_id = %s FOR UPDATE OF b", (claim_id,)).fetchone()
    if not old:
        raise HTTPException(404, "claim not found")
    versions = _versions(conn, old["encounter_id"])
    choices = _voidable(versions)
    if old["superseded_at"] or not choices:
        raise HTTPException(409, "only a claim the payer paid can be taken back, once, and not while another version is with the payer; reload the list")
    paid = next((v for v in choices if body.insurer == v["payer_id"]), None) if body.insurer or len(choices) > 1 else choices[0]
    if not paid:
        raise HTTPException(422, f"choose whose payment is taken back: {' or '.join(v['payer_id'] or 'not recorded' for v in choices)} paid")
    ref = paid["payer_claim_number"] or body.payer_claim_number
    if not ref:
        raise HTTPException(422, "the payer's claim number (on the remittance) is needed to take a claim back")
    conn.execute("UPDATE billing_claims SET superseded_at = now() WHERE claim_id = %s", (claim_id,))
    new = conn.execute(
        "INSERT INTO billing_claims (clinic_id, encounter_id, cpt_codes, icd10_codes, modifiers, total_charges, drugs_unbilled, clearinghouse_status, "
        "review_reasons, environment, coding_version, prior_auth_number, replaces_claim_id, correction_reason, corrected_by, frequency_code, "
        "original_ref, payer_id, member_id, plan_holder) SELECT clinic_id, encounter_id, cpt_codes, icd10_codes, modifiers, total_charges, drugs_unbilled, 'review', %s, %s, coding_version, "
        "prior_auth_number, %s, %s, %s, '8', %s, %s, %s, %s FROM billing_claims WHERE claim_id = %s RETURNING *",
        (Jsonb([f"takes back payer claim {ref}: {paid['payer_id'] or 'the payer'} will want its {paid['paid_amount']} back"]
               + _unknown_insurer([paid], _insurers(conn, versions, old["patient_id"]))), clearinghouse.environment(),
         claim_id, body.reason, user["sub"], ref, paid["payer_id"], paid["member_id"], paid["plan_holder"] and Jsonb(paid["plan_holder"]), paid["claim_id"])).fetchone()
    close_tasks(conn, user, old["encounter_id"], "claim is being taken back", keep=LATE_ANSWER)   # a second payment, if any, is still to be sorted out
    _task(conn, old["patient_id"], old["encounter_id"], "claim-review", "Approve taking back a paid claim", None, "biller",
          detail="It is sent only after it is approved on the Claims page.")
    charges.ended(conn, new)
    audit.event(conn, "AMEND", "billing_claims", new["claim_id"], {"replaces": str(claim_id), "from": old["clearinghouse_status"], "frequency": "8"})
    return new


class BillPatientIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 500)
    amount: Decimal                       # the amount the biller was shown: a changed discount or claim is never billed unseen
    not_on_file: bool = False             # "I asked: neither the clearinghouse nor an insurer has a claim for this visit"
    not_insured: bool = False             # "the insurer on the chart does not cover this visit, or the patient asked not to use it"


@app.post("/claims/{claim_id}/bill-patient")
def bill_patient(claim_id: UUID, body: BillPatientIn, user=Depends(auth.require_role("biller", "admin")), conn=conn_for):
    """The claim is closed unsent and the patient owes the clinic's fees, less its self-pay discount. If insurance turns up,
    /correct bills the insurer instead, and the patient's charge ends there."""
    c = conn.execute("SELECT b.*, e.patient_id, e.date_of_service FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) "
                     "WHERE claim_id = %s FOR UPDATE OF b", (claim_id,)).fetchone()
    if not c:
        raise HTTPException(404, "claim not found")
    bill = _self_pay(conn, c, _versions(conn, c["encounter_id"]))
    if not bill:
        raise HTTPException(409, "only a visit that no insurer has decided, or is deciding, can be billed to the patient; reload the list")
    waiting = unsigned_codes(conn, c)
    if waiting:
        raise HTTPException(409, f"waiting for the physician: {', '.join(waiting)} goes beyond what they signed or confirmed")
    if bill["open"]:
        raise HTTPException(409, bill["open"])
    if not bill["amount"]:   # e.g. only 99024, a visit inside a surgery's fee
        raise HTTPException(409, "there is nothing to charge for this visit: close the claim instead")
    if bill["insurer"] and not body.not_insured:
        raise HTTPException(409, f"the patient's chart names an insurer ({bill['insurer']}): confirm that it does not cover this visit, or that the patient asked not to use it")
    if bill["unsure"] and not body.not_on_file:
        raise HTTPException(409, "a claim for this visit may have been received: ask the clearinghouse or insurer first, then confirm it is not on file")
    if body.amount != bill["amount"]:
        raise HTTPException(409, f"the patient would owe {bill['amount']}, not {body.amount}: reload the claim")
    new = conn.execute("UPDATE billing_claims SET closed_at = now(), closed_by = %s, closed_reason = %s, self_pay_amount = %s WHERE claim_id = %s RETURNING *",
                       (user["sub"], body.reason, bill["amount"], claim_id)).fetchone()
    close_tasks(conn, user, c["encounter_id"], "visit billed to the patient")
    audit.event(conn, "AMEND", "billing_claims", claim_id, {"self_pay": str(bill["amount"]), "discount": bill["discount"], "insurer_on_chart": bool(bill["insurer"]), "not_on_file": body.not_on_file})
    charges.ended(conn, new)
    return new


class StillWaitingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: required_text(3, 500)
    check_on: dt.date


@app.post("/claims/{claim_id}/still-waiting")
def still_waiting(claim_id: UUID, body: StillWaitingIn, user=Depends(auth.require_role("biller", "admin")), conn=conn_for):
    """The biller asked the payer about a late claim and it is still being decided: off the list until check_on."""
    # filing and appeal deadlines are often 90 days, so an unanswered claim cannot be put off for longer than 60
    if not 0 < (body.check_on - db.today(conn)).days <= 60:
        raise HTTPException(422, "check_on must be from tomorrow to 60 days ahead")
    c = conn.execute("UPDATE billing_claims b SET check_on = %s, status_detail = concat_ws(E'\n', status_detail, concat(current_date, "
                     "' ', (SELECT full_name FROM users WHERE user_id = %s), ': ', %s::text)) WHERE claim_id = %s AND "
                     "claim_late(b) AND closed_at IS NULL RETURNING *", (body.check_on, user["sub"], " ".join(body.note.split()), claim_id)).fetchone()
    if not c:
        raise HTTPException(409, "only a claim the payer is late to answer can be put off; reload the list")
    audit.event(conn, "AMEND", "billing_claims", claim_id, {"check_on": str(body.check_on)})
    return c


class CloseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 500)


def unanswered(conn, encounter_id):
    """Replaced versions that reached the payer, or may have, and were never decided: when the last went out, or None.
    submitted_at too: claims sent before migration 008 have no last_attempt_at."""
    return conn.execute("SELECT max(submitted_at)::date AS sent, patient_id FROM billing_claims JOIN encounters USING "
                        "(encounter_id, clinic_id) WHERE encounter_id = %s AND superseded_at IS NOT NULL AND posted_at IS NULL "
                        "AND coalesce(last_attempt_at, submitted_at) IS NOT NULL AND clearinghouse_status IN ('submitted', "
                        "'accepted', 'error') GROUP BY patient_id", (encounter_id,)).fetchone()


@app.post("/claims/{claim_id}/close")
def close_claim(claim_id: UUID, body: CloseIn, user=Depends(auth.require_role("biller", "admin")), conn=conn_for):
    """No more billing for this visit. The claim keeps its status, and /correct brings it back as a new claim."""
    c = conn.execute("UPDATE billing_claims b SET closed_at = now(), closed_by = %s, closed_reason = %s WHERE claim_id = %s AND "
                     "closed_at IS NULL AND superseded_at IS NULL AND (clearinghouse_status IN ('review', 'rejected', 'error', "
                     "'denied') OR claim_late(b)) RETURNING *", (user["sub"], body.reason, claim_id)).fetchone()
    if not c:
        raise HTTPException(409, "this claim is already closed or replaced, is paid, or is still on its way; reload the list")
    # sent, and maybe with the payer as well as the earlier one it answered late: that warning still stands
    close_tasks(conn, user, c["encounter_id"], f"claim closed: {body.reason}", keep=LATE_ANSWER if c["last_attempt_at"] or c["submitted_at"] else ())
    # an earlier version the payer never answered was only visible through this one
    # (even when the payer decided this one: a replacement denied as a duplicate means it has the first)
    old = unanswered(conn, c["encounter_id"])
    if old:
        _task(conn, old["patient_id"], c["encounter_id"], "claim-rejected", ASK_PAYER, None, "biller",
              due=db.today(conn) + dt.timedelta(days=14), detail=f"The visit's last claim was closed ({body.reason}), but an earlier one"
              f"{f', sent {old["sent"]},' if old['sent'] else ''} was never answered. If the payer has it, post the answer from the claim's "
              "History (Claims page, Closed). If not, and it should still be billed, correct the closed claim.")
    audit.event(conn, "AMEND", "billing_claims", claim_id, {"closed": True, "from": c["clearinghouse_status"]})
    charges.ended(conn, c)
    return c


class AnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    supported: bool
    codes: list[str] = Field(min_length=1, max_length=62)   # the codes the physician was shown; must still be the open ones
    text: required_text(3, 2000)


@app.post("/claims/{claim_id}/answer", status_code=201)
def answer_codes(claim_id: UUID, body: AnswerIn, user=Depends(auth.require_role("provider")), conn=conn_for):
    """Yes: the text becomes an amendment that carries the codes, and the biller can approve the claim. No: nothing is
    added to the note, and the biller gets a task with the answer. Neither sends the claim."""
    # the visit first, then the prices, then the claim: the order of a correction of the note, or the two could deadlock
    conn.execute("SELECT 1 FROM encounters WHERE encounter_id = (SELECT encounter_id FROM billing_claims WHERE claim_id = %s) FOR NO KEY UPDATE", (claim_id,))
    charges.steady(conn)
    c = conn.execute("SELECT b.*, e.patient_id, e.provider_id FROM billing_claims b JOIN encounters e USING (encounter_id, "
                     "clinic_id) WHERE claim_id = %s FOR UPDATE OF b", (claim_id,)).fetchone()
    if not c:
        raise HTTPException(404, "claim not found")
    if str(c["provider_id"]) != user["sub"]:
        raise HTTPException(409, "only the provider who signed the visit can answer for its codes")
    if c["superseded_at"] or c["closed_at"] or c["clearinghouse_status"] != "review" or sorted(body.codes) != unsigned_codes(conn, c):
        raise HTTPException(409, "this claim changed or no longer waits for these codes; reload it")
    if body.supported:
        _amendment(conn, user, c["encounter_id"], {"text": body.text, "billing_codes": sorted(_keys(c).elements())})
        conn.execute("UPDATE billing_claims SET status_detail = NULL WHERE claim_id = %s", (claim_id,))
        charges.refresh(conn, claim_id)                                  # what the physician added may speak of the drug
    else:   # shown on the Claims page, where the claim would otherwise only look like it is still waiting
        conn.execute("UPDATE billing_claims SET status_detail = %s WHERE claim_id = %s",
                     (f"Physician did not support {', '.join(body.codes)}: {body.text}", claim_id))
    close_tasks(conn, user, c["encounter_id"], "physician answered: " + ("supported" if body.supported else "not supported"))
    said = "confirmed" if body.supported else "did NOT support"
    _task(conn, c["patient_id"], c["encounter_id"], "claim-review", f"Physician {said} {', '.join(body.codes)}", None, "biller",
          detail=body.text if body.supported else f"{body.text} Correct the claim again without the code(s).")
    audit.event(conn, "AMEND", "billing_claims", claim_id, {"unsigned_codes": len(body.codes), "supported": body.supported})
    return {"supported": body.supported, "waiting_for_confirmation": unsigned_codes(conn, c)}
