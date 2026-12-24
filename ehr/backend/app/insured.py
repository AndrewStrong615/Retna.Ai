"""Whose insurance, and which one next (migration 053): the plans on a patient's chart, for the API and the billing worker."""
import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .textcheck import required_text, trim

FIELDS = ("insurance_payer_id", "insurance_member_id", "insurance_holder", "second_payer_id", "second_member_id", "second_holder")

# The first insurer's claim of the visit is being replaced or taken back: its figures may change, so nothing goes to the second one. `b`: the claim the second one hangs on.
CORRECTING = ("EXISTS (SELECT 1 FROM billing_claims n WHERE n.encounter_id = b.encounter_id AND n.claim_id <> b.claim_id AND n.superseded_at IS NULL AND n.closed_at IS NULL "
              "AND n.clearinghouse_status NOT IN ('paid', 'denied'))")


class Holder(BaseModel):
    """The person whose plan it is, when it is not the patient's own. relation: what the patient is to them."""
    model_config = ConfigDict(extra="forbid")
    relation: Literal["spouse", "child", "other"]
    first_name: required_text(1, 100)
    last_name: required_text(1, 100)
    dob: dt.date


def key(v) -> str | None:
    """As payer_key() in SQL."""
    return trim(v or "").upper() or None


def plans(chart) -> list[dict]:
    return [{"payer": key(chart[f"{k}_payer_id"]), "member": chart[f"{k}_member_id"], "holder": chart[f"{k}_holder"]} for k in ("insurance", "second") if key(chart[f"{k}_payer_id"])]


def chart(conn, patient_id) -> dict:
    return conn.execute(f"SELECT {', '.join(FIELDS)} FROM patients WHERE patient_id = %s", (patient_id,)).fetchone()


def problem(chart, today: dt.date) -> str | None:
    """What cannot be right about the insurance on a chart, in words."""
    if not key(chart["second_payer_id"]) and (key(chart["second_member_id"]) or chart["second_holder"]):
        return "the second insurer has no payer ID"
    if chart["insurance_holder"] and not key(chart["insurance_payer_id"]):
        return "the plan of the person who holds it has no payer ID"
    if key(chart["second_payer_id"]) and not key(chart["insurance_payer_id"]):
        return "there is a second insurer but no first one: make it the first, or remove it"
    if key(chart["second_payer_id"]) and not key(chart["second_member_id"]):
        return "the second insurer has no member ID"
    if key(chart["second_payer_id"]) and all(key(chart[f"insurance_{k}"]) == key(chart[f"second_{k}"]) for k in ("payer_id", "member_id")):
        return "both insurers are the same plan"
    if any(chart[f"{k}_holder"] and not "1900-01-01" <= chart[f"{k}_holder"]["dob"] <= today.isoformat() for k in ("insurance", "second")):
        return "the birthday of the person who holds the plan cannot be right"
    return None


def got_as_second(conn, encounter_id, payer, since) -> dict | None:
    """What an insurer got for this visit as the SECOND one, as far as its latest claim as the first one (made at `since`) cannot know of it: {number, open}. The clinic has changed the order.
    Not with both plans at one insurer: there each plan has claims of its own, until the first one's is taken back."""
    rows = conn.execute("SELECT payer_claim_number AS n, posted_at IS NULL AS open FROM second_claims s WHERE encounter_id = %s AND payer_id = %s AND (sent_at IS NOT NULL OR status = 'submitting') "
                        "AND coalesce(greatest(sent_at, posted_at), now()) > coalesce(%s, '-infinity'::timestamptz) AND NOT EXISTS (SELECT 1 FROM billing_claims b WHERE b.claim_id = s.claim_id "
                        "AND b.payer_id = s.payer_id AND NOT claim_cancelled(b)) ORDER BY posted_at DESC NULLS LAST", (encounter_id, payer, since)).fetchall()
    return {"number": next((r["n"] for r in rows if r["n"]), None), "open": any(r["open"] for r in rows)} if rows else None


def from_another(conn, encounter_id, payer, number) -> bool:
    """This claim number is known for the visit, from other insurers only."""
    got = {r["payer_id"] for r in conn.execute("SELECT payer_id FROM billing_claims WHERE encounter_id = %(e)s AND payer_claim_number = %(n)s UNION SELECT payer_id FROM second_claims "
                                               "WHERE encounter_id = %(e)s AND payer_claim_number = %(n)s", {"e": encounter_id, "n": number}).fetchall()}
    return bool(got) and payer not in got and None not in got


def is_second(chart, payer, member) -> bool:
    """Both plans are with one insurer, and this is the one the chart names second."""
    return bool(key(payer)) and key(payer) == key(chart["insurance_payer_id"]) == key(chart["second_payer_id"]) and key(member) == key(chart["second_member_id"])


def other(chart, payer, member) -> tuple[dict | None, bool]:
    """The plan on the chart besides the one that got this claim, and whether that is certain: a claim that went to an insurer the chart no longer names may belong to other times."""
    both = plans(chart)
    mine = [p for p in both if p["payer"] == key(payer)]
    if len(mine) == 2:                                # both parents with the same insurer: told apart by the member ID
        mine = [p for p in mine if key(p["member"]) == key(member)] or mine
    if mine:
        return next((p for p in both if p is not mine[0]), None), True
    return (both[-1] if both else None), False
