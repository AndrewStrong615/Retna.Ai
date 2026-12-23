"""What a claim charges (migration 041): the clinic's own prices, and the injected drug as a line of its own.

  GET  /clinic/prices       the price list; what a waiting claim needs stands first
  PUT  /clinic/prices       one price, from one day on (administrator)
  POST /claims/{id}/drug    the biller says how a drug is billed, or why it is not

Three rules. (1) A code without a price holds the claim: nothing goes out at $0 because nobody had a price; 0 is a price only when an administrator enters it.
(2) The drug comes from the treatment the physician signed, never from the words of the note. A line is written without asking only for a single-dose product
whose name on the chart says exactly which one it was, given as its one labelled dose, with the code and unit of the CMS HCPCS file (checked against the October
2026 release). Everything else is asked: no drug on record, a dose that varies, bevacizumab (every payer wants it differently), a child, or a note that speaks of
a sample or a drug somebody else supplied (billing it would be a false claim). (3) A claim changes only while it waits for the biller and was never sent; entering
a price or an answer completes it but never sends it.
"""
import datetime as dt
import json
import re
from decimal import Decimal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, coding, treatments
from .main import app, conn_for
from .textcheck import required_text
from .x12 import ANY_DRUG

ALWAYS = dt.date(2000, 1, 1)                                             # the first price a clinic enters for a code holds for every visit
CODE = re.compile(r"[0-9]{4}[0-9A-Z]|[A-Z][0-9]{4}")
WITH_DRUG = ("67028", "67027", "67515", "68200", "0465T")                # a retrobulbar block is part of the procedure it numbs

# brand, molecule, HCPCS code, units in the one labelled dose, that dose, what one unit is, and whether the molecule's name alone says which product it was
PRODUCTS = [("Eylea HD", "aflibercept", "J0177", 8, "8 mg", "1 mg", False), ("Eylea", "aflibercept", "J0178", 2, "2 mg", "1 mg", False),
            ("Pavblu", "aflibercept", "Q5147", 2, "2 mg", "1 mg", False), ("Enzeevu", "aflibercept", "Q5149", 2, "2 mg", "1 mg", False),
            ("Ahzantive", "aflibercept", "Q5150", 2, "2 mg", "1 mg", False), ("Opuviz", "aflibercept", "Q5153", 2, "2 mg", "1 mg", False),
            ("Yesafili", "aflibercept", "Q5155", 2, "2 mg", "1 mg", False), ("Vabysmo", "faricimab", "J2777", 60, "6 mg", "0.1 mg", True),
            ("Beovu", "brolucizumab", "J0179", 6, "6 mg", "1 mg", True), ("Byooviz", "ranibizumab", "Q5124", 5, "0.5 mg", "0.1 mg", False),
            ("Syfovre", "pegcetacoplan", "J2781", 15, "15 mg", "1 mg", True), ("Izervay", "avacincaptad pegol", "J2782", 20, "2 mg", "0.1 mg", True),
            ("Ozurdex", "dexamethasone", "J7312", 7, "0.7 mg", "0.1 mg", False), ("Iluvien", "fluocinolone", "J7313", 19, "0.19 mg", "0.01 mg", False),
            ("Yutiq", "fluocinolone", "J7314", 18, "0.18 mg", "0.01 mg", False)]
# Codes whose amount or product a person must say: {code: (molecule, one unit)}
ASKED = {"J2778": ("ranibizumab", "0.1 mg"), "Q5128": ("ranibizumab", "0.1 mg"), "J2779": ("ranibizumab", "0.1 mg"), "J9035": ("bevacizumab", "10 mg"),
         "C9257": ("bevacizumab", "0.25 mg"), "Q5107": ("bevacizumab", "10 mg"), "Q5118": ("bevacizumab", "10 mg"), "J3300": ("triamcinolone", "1 mg"),
         "J3301": ("triamcinolone", "10 mg"), "J3299": ("triamcinolone", "1 mg")}
MOLECULE = {p[2]: p[1] for p in PRODUCTS} | {c: m for c, (m, _) in ASKED.items()}
UNIT = {p[2]: p[5] for p in PRODUCTS} | {c: u for c, (_, u) in ASKED.items()}

# Other everyday eye services, in our own words, so that a clinic can price them before the first claim waits. Any other code can be added on the page.
COMMON = {"92083": "Visual field test", "92136": "Eye length measured for a lens implant (biometry)", "92020": "Gonioscopy", "92025": "Corneal topography", "92132": "OCT front of the eye",
          "92235": "Fluorescein angiography", "92015": "Refraction", "76514": "Corneal thickness (pachymetry)", "76512": "Ultrasound of the eye (B-scan)", "67145": "Laser around a retinal tear",
          "65222": "Corneal foreign body removed at the slit lamp", "67800": "Chalazion removed", "67820": "Eyelashes removed", "68761": "Tear duct plug"}

# Somebody else may have paid for the drug, or less than the whole dose was used.
NOT_OURS = re.compile(r"\bsamples?\b|\bspecialty pharmac|\b(?:white|brown|clear)[ -]?bag|\bpatient(?:['\u2019]s)?[ -](?:own|supplied|assistance)|\b(?:brought|supplied|provided|shipped|sent)"
                      r" (?:in )?(?:by|from)\b|\bfree (?:drug|goods|vial|dose|of charge)|\bdonated|\b(?:clinical|study|research) (?:trial|drug|protocol)|\breplacement (?:drug|vial|dose|syringe)", re.I)
NOT_WHOLE = re.compile(r"\bwast(?:ed|age)|\bdiscard|\b(?:half|partial|reduced|lower|incomplete|split)(?:[ -]\w+)? (?:dose|vial|syringe)|\baborted", re.I)


def product(drug: str | None):
    """The product this chart entry names beyond doubt, or None: brand, molecule and labelled dose in any order, and nothing else."""
    words = " ".join(re.sub(r"[^a-z0-9.]+", " ", (drug or "").lower()).split())
    for p in PRODUCTS:
        brand, molecule, _, _, dose, _, alone = p
        left, named = re.subn(rf"\b{brand.lower()}\b", " ", words, count=1)
        rest, said = re.subn(rf"\b{molecule}\b", " ", left, count=1)
        rest = re.sub(rf"(?<![\d.]){re.escape(dose.split()[0])} ?mg\b", " ", rest, count=1)
        rest = re.sub(r"\b0?\.\d+ ?ml\b|\b(?:implant|injection|intravitreal)\b", " ", rest)
        if (named or (alone and said)) and not rest.strip():
            return p
    return None


def prices(conn, dos) -> dict[str, Decimal]:
    """Price per unit in force on that day: the clinic's own, else the sample price of the loaded code set (never in production, where that set is refused)."""
    try:
        out = {c: Decimal(str(f)) for c, f in coding.resource(dos)["fees"].items()}
    except LookupError:
        out = {}
    for r in conn.execute("SELECT DISTINCT ON (code) code, price FROM clinic_prices WHERE effective_from <= %s ORDER BY code, effective_from DESC, price_id DESC", (dos,)):
        out[r["code"]] = r["price"]
    return {**out, "99024": Decimal(0)}                                  # a visit inside the surgery's fee


# ---------- the drug ----------

def _doubts(conn, encounter_id) -> str | None:
    """Why no drug of this visit may be billed without asking."""
    e = conn.execute("SELECT p.dob > e.date_of_service - interval '18 years' AS child FROM encounters e JOIN patients p USING (patient_id, clinic_id) WHERE encounter_id = %s", (encounter_id,)).fetchone()
    if e["child"]:
        return "the patient is under 18: the dose may be smaller"
    for n in conn.execute("SELECT transcript, content->'findings' AS findings, content->>'text' AS text FROM notes WHERE encounter_id = %s AND kind IN ('signed', 'amendment')", (encounter_id,)):
        words = " ".join([n["transcript"] or "", n["text"] or "", json.dumps(n["findings"] or {}, ensure_ascii=False)])
        if m := NOT_OURS.search(words):
            return f"the note says \u201c{m.group(0)}\u201d: did the clinic pay for this drug?"
        if m := NOT_WHOLE.search(words):
            return f"the note says \u201c{m.group(0)}\u201d: how much was given, and how much thrown away?"
    return None


def drugs_given(conn, encounter_id, services) -> list[dict]:
    """The drugs of this visit's injections, one entry per drug (both eyes together: a claim may name a code once), with the line it makes or why it is asked."""
    rows = conn.execute("SELECT treatment_id::text AS id, code, name, eye, drug FROM treatments WHERE encounter_id = %s AND removed_at IS NULL AND code = ANY(%s) ORDER BY recorded_at, eye, treatment_id",
                        (encounter_id, [c for c in WITH_DRUG if c in {s["code"] for s in services}])).fetchall()
    groups, doubt = {}, _doubts(conn, encounter_id) if rows else None
    for t in rows:
        p = product(t["drug"]) if t["code"] == "67028" else None
        groups.setdefault(p[2] if p else (t["code"], " ".join((t["drug"] or "").lower().split())), []).append({**t, "product": p})
    out = []
    for ts in groups.values():
        p, eyes, drug = ts[0]["product"], [t["eye"] for t in ts], ts[0]["drug"]
        g = {"drug": [t["id"] for t in ts], "given": drug, "name": ts[0]["name"], "eye": eyes[0] if len(set(eyes)) == 1 else "OU", "count": len(ts),
             "code": p and p[2], "units": p and p[3] * len(ts), "dose": p and p[4], "line": None, "why": None}
        if not drug:
            g["why"] = "the chart does not say which drug was given (a technician was asked to add it)"
        elif not p:
            g["why"] = "every payer wants bevacizumab billed in its own way" if "bevacizumab" in _molecules(drug) else "the chart does not settle which product and dose it was"
        elif len(set(eyes)) < len(eyes):
            g["why"] = "the same eye was injected twice"
        else:
            g["why"] = doubt
        if not g["why"]:
            g["line"] = _line(g, p[2], p[3] * len(ts), ["JZ"], f"{p[1]} ({p[0]}), {p[4]}")
        out.append(g)
    return out


def _line(g, code, units, modifiers, words, by=None):
    return {"code": code, "description": words[:200], "modifiers": modifiers, "units": units, "drug": g["drug"], "given": g["given"], "eye": g["eye"], **({"by": by} if by else {})}


def _molecules(drug) -> set[str]:
    text = (drug or "").lower()
    return {m for m in MOLECULE.values() if m in text} | {m for label in treatments.heard(drug or "") for m in MOLECULE.values() if label.startswith(m)}


# ---------- the claim ----------

def steady(conn, change=False):
    """Prices stand still while a claim is priced, and claims wait while a price changes. Taken before any claim row, or the two could deadlock."""
    conn.execute(f"SELECT pg_advisory_xact_lock{'' if change else '_shared'}(hashtext('prices ' || current_clinic()))")


def settle(conn, c, dos) -> dict:
    """The lines, total and open questions this claim should have now. `c`: encounter_id, frequency_code, cpt_codes, drugs_unbilled."""
    if c["frequency_code"] == "8":                                       # repeats what the payer paid
        return {k: c[k] for k in ("cpt_codes", "modifiers", "total_charges", "drugs_unbilled", "to_do")}
    services = [x for x in c["cpt_codes"] if "drug" not in x]
    lines, unbilled, to_do = [dict(x) for x in services], [], []
    for g in drugs_given(conn, c["encounter_id"], services):
        same = lambda x: sorted(x["drug"]) == sorted(g["drug"])          # noqa: E731   # an answer holds for exactly the injections it was given for
        answered, not_ours = [x for x in c["cpt_codes"] if "drug" in x and x.get("by") and same(x)], [x for x in c["drugs_unbilled"] if same(x)]
        if not_ours:
            unbilled += not_ours
        elif answered or g["line"]:
            lines += [dict(x) for x in answered or [g["line"]]]
        else:
            to_do.append({"kind": "drug", **{k: g[k] for k in ("drug", "given", "name", "eye", "why")}})
    fees = prices(conn, dos)
    for x in lines:
        x["charge"] = None if (fee := fees.get(x["code"])) is None else float(fee * x.get("units", 1))
    missing = {x["code"]: x for x in lines if x["charge"] is None}
    to_do = [{"kind": "price", "code": k, "words": words(k) or x["description"]} for k, x in missing.items()] + to_do
    return {"cpt_codes": lines, "modifiers": sorted({m for x in lines for m in x["modifiers"]}), "drugs_unbilled": unbilled, "to_do": to_do,
            "total_charges": sum((Decimal(str(x["charge"])) for x in lines if x["charge"] is not None), Decimal(0))}


def refresh(conn, claim_id) -> dict | None:
    """Bring a claim that waits for the biller up to date with the price list and the chart. None: it is not (or no longer) such a claim, and stays as it is."""
    steady(conn)
    c = conn.execute("SELECT b.*, e.date_of_service AS dos FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) WHERE claim_id = %s FOR UPDATE OF b", (claim_id,)).fetchone()
    if not c or c["clearinghouse_status"] != "review" or c["superseded_at"] or c["closed_at"] or c["last_attempt_at"] or c["submitted_at"] or c["paid_amount"] is not None:
        return None
    new = settle(conn, c, c["dos"])
    if any(new[k] != c[k] for k in new):
        conn.execute("UPDATE billing_claims SET cpt_codes = %s, modifiers = %s, total_charges = %s, drugs_unbilled = %s, to_do = %s WHERE claim_id = %s",
                     (Jsonb(new["cpt_codes"]), Jsonb(new["modifiers"]), new["total_charges"], Jsonb(new["drugs_unbilled"]), Jsonb(new["to_do"]), claim_id))
    ask_admin(conn, new["to_do"])
    return {**c, **new}


def chart_changed(conn, encounter_id) -> list[dict]:
    """A drug was added to, or a treatment taken off, this visit's chart. Returns the drug lines of a claim that can no longer follow (it was sent, or approved)."""
    live = conn.execute("SELECT claim_id, cpt_codes, frequency_code FROM billing_claims WHERE encounter_id = %s AND superseded_at IS NULL", (encounter_id,)).fetchone() if encounter_id else None
    if not live or refresh(conn, live["claim_id"]):
        return []
    live = conn.execute("SELECT cpt_codes, frequency_code FROM billing_claims WHERE claim_id = %s", (live["claim_id"],)).fetchone()
    return [x for x in live["cpt_codes"] if "drug" in x and live["frequency_code"] != "8"]


def open_questions(c) -> str | None:
    """Why this claim cannot go yet, in a sentence, or None."""
    said = [f"there is no price for {x['code']} ({x['words']}): an administrator enters it under Claims, Prices" if x["kind"] == "price" else
            f"say how {x['given'] or 'the injected drug'} is billed: {x['why']}" for x in c["to_do"]]
    return "; ".join(said) or None


def words(code) -> str | None:
    from . import diagnosis_search as ds                                 # it hangs its routes on the same app
    p = next((p for p in PRODUCTS if p[2] == code), None)
    return f"{p[1]} ({p[0]})" if p else ASKED[code][0] if code in ASKED else ds.VISIT.get(code) or ds.TESTS.get(code) or treatments.NAMES.get(code) or COMMON.get(code) or \
        ("Drug without a code of its own" if code in ANY_DRUG else None)


# ---------- the price list ----------

def _title(code) -> str:
    return f"Enter a price for {code}"


def ask_admin(conn, to_do):
    """One open task per code without a price, whoever finds it first."""
    for x in to_do:
        if x["kind"] == "price":
            conn.execute("INSERT INTO tasks (clinic_id, kind, title, role, detail) SELECT current_clinic(), 'system', %s, 'admin', %s WHERE NOT EXISTS "
                         "(SELECT 1 FROM tasks WHERE kind = 'system' AND status = 'open' AND title = %s)",
                         (_title(x["code"]), f"{x['words']}: a claim waits because the price list has no price for it. Claims page, Prices.", _title(x["code"])))


@app.get("/clinic/prices", dependencies=[Depends(auth.require_role("biller", "admin"))])
def price_list(conn=conn_for):
    from . import diagnosis_search as ds
    today = conn.execute("SELECT current_date AS d").fetchone()["d"]
    try:
        fees = coding.resource(today)["fees"]
    except LookupError:
        fees = {}
    rows = {c: {"code": c, "words": words(c) or c, "price": f, "from": None, "source": "sample", "next": None, "waiting": 0} for c, f in fees.items() if c != "99024"}
    for c in [*ds.VISIT, *ds.TESTS, *treatments.NAMES, *COMMON, *(p[2] for p in PRODUCTS), *ASKED]:
        if c != "99024":
            rows.setdefault(c, {"code": c, "words": words(c) or c, "price": None, "from": None, "source": None, "next": None, "waiting": 0})
    for r in conn.execute("SELECT code, words, price, effective_from FROM clinic_prices ORDER BY effective_from, price_id"):
        row = rows.setdefault(r["code"], {"code": r["code"], "words": r["words"], "price": None, "from": None, "source": None, "next": None, "waiting": 0})
        row["words"] = r["words"]
        if r["effective_from"] <= today:
            row.update(price=r["price"], source="clinic", **{"from": None if r["effective_from"] == ALWAYS else r["effective_from"]})
        elif not row["next"] or row["next"]["from"] >= r["effective_from"]:
            row["next"] = {"price": r["price"], "from": r["effective_from"]}
    for r in conn.execute("SELECT x->>'code' AS code, x->>'words' AS words, count(*) AS n FROM billing_claims b, jsonb_array_elements(to_do) x WHERE x->>'kind' = 'price' "
                          "AND superseded_at IS NULL AND closed_at IS NULL AND clearinghouse_status = 'review' GROUP BY 1, 2"):
        row = rows.setdefault(r["code"], {"code": r["code"], "words": r["words"], "price": None, "from": None, "source": None, "next": None, "waiting": 0})
        row["waiting"] += r["n"]
    for c, row in rows.items():
        row["unit"] = UNIT.get(c)
        row["dose"] = next(({"units": p[3], "words": p[4]} for p in PRODUCTS if p[2] == c), None)
    return sorted(rows.values(), key=lambda r: (not r["waiting"], r["code"][0].isalpha(), r["code"]))


class PriceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(pattern=f"^(?:{CODE.pattern})$")
    words: required_text(2, 200)
    price: Decimal = Field(ge=0, le=100_000, max_digits=8, decimal_places=2)   # per unit
    effective_from: dt.date | None = None                                     # None: today, or every visit when it is the code's first price
    free: bool = False                                                        # "0 is meant": never charged for


@app.put("/clinic/prices")
def set_price(body: PriceIn, user=Depends(auth.require_role("admin")), conn=conn_for):
    """A new price replaces the old one from its day on. Claims that wait for the biller take it at once; what was approved or sent keeps its charge."""
    if body.code == "99024":
        raise HTTPException(422, "99024 is a visit inside the surgery's fee: it is never charged for")
    if not body.price and not body.free:
        raise HTTPException(422, "a price of 0 means this is never charged for: confirm it")
    today = conn.execute("SELECT current_date AS d").fetchone()["d"]
    if body.effective_from and not ALWAYS <= body.effective_from <= today + dt.timedelta(days=366):
        raise HTTPException(422, "the day must be between 2000 and one year ahead")
    steady(conn, change=True)
    had = conn.execute("SELECT 1 FROM clinic_prices WHERE code = %s LIMIT 1", (body.code,)).fetchone()
    start = body.effective_from or (today if had else ALWAYS)
    conn.execute("INSERT INTO clinic_prices (clinic_id, code, words, price, effective_from, created_by) VALUES (current_clinic(), %s, %s, %s, %s, %s)",
                 (body.code, body.words, body.price, start, user["sub"]))
    done = [refresh(conn, r["claim_id"]) for r in conn.execute(
        "SELECT claim_id FROM billing_claims WHERE clearinghouse_status = 'review' AND superseded_at IS NULL AND closed_at IS NULL AND cpt_codes @> %s ORDER BY claim_id",
        (Jsonb([{"code": body.code}]),)).fetchall()]
    if not conn.execute("SELECT 1 FROM billing_claims WHERE clearinghouse_status = 'review' AND superseded_at IS NULL AND closed_at IS NULL AND to_do @> %s LIMIT 1",
                        (Jsonb([{"kind": "price", "code": body.code}]),)).fetchone():
        conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE kind = 'system' AND status = 'open' AND title = %s",
                     (user["sub"], f"price entered: {body.price}", _title(body.code)))
    return {"code": body.code, "price": body.price, "from": None if start == ALWAYS else start, "claims": sum(c is not None for c in done),
            "ready": sum(c is not None and not c["to_do"] for c in done)}


# ---------- the biller's answer about a drug ----------

class DrugIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    drug: list[UUID] = Field(min_length=1, max_length=20)                      # the injections it is about, as shown
    code: str | None = Field(None, pattern="^[A-Z][0-9]{4}$")
    units: int | None = Field(None, ge=1, le=9999)
    wasted: int = Field(0, ge=0, le=9999)
    single_dose: bool | None = None                                         # False: from a container for several doses, so neither JZ nor JW
    not_billed: required_text(3, 300) | None = None


@app.post("/claims/{claim_id}/drug")
def answer_drug(claim_id: UUID, body: DrugIn, user=Depends(auth.require_role("biller", "admin")), conn=conn_for):
    c = refresh(conn, claim_id)
    if not c or c["frequency_code"] == "8":
        raise HTTPException(409, "only a claim that waits for review can be changed here; correct it instead")
    ids = sorted(map(str, body.drug))
    g = next((g for g in drugs_given(conn, c["encounter_id"], [x for x in c["cpt_codes"] if "drug" not in x]) if sorted(g["drug"]) == ids), None)
    if not g:
        raise HTTPException(409, "the treatments of this visit changed: reload the claim")
    lines = [x for x in c["cpt_codes"] if "drug" not in x or sorted(x["drug"]) != ids]
    unbilled = [x for x in c["drugs_unbilled"] if sorted(x["drug"]) != ids]
    if body.not_billed:
        unbilled.append({"drug": g["drug"], "given": g["given"], "eye": g["eye"], "reason": body.not_billed, "by": user["sub"]})
    else:
        if not (body.code and body.units) or body.single_dose is None:
            raise HTTPException(422, "the code, the units and the kind of container are needed, or the reason why the drug is not billed")
        if not g["given"]:
            raise HTTPException(409, "the chart does not say which drug was given: it is added there first (Treatments), or say why it is not billed")
        if g["code"] and body.code != g["code"]:
            raise HTTPException(422, f"the chart says {g['given']}: its code is {g['code']}, not {body.code}")
        if g["code"] and body.units + body.wasted > g["units"]:
            raise HTTPException(422, f"the chart records {g['count']} x {g['dose']}: that is {g['units']} units of {UNIT[g['code']]} at most, thrown away included")
        if body.code in MOLECULE and MOLECULE[body.code] not in _molecules(g["given"]):
            raise HTTPException(422, f"{body.code} is {MOLECULE[body.code]}, but the chart says {g['given']}")
        if body.wasted and not body.single_dose:
            raise HTTPException(422, "what is left in a container for several doses is not billed as thrown away")
        lines.append(_line(g, body.code, body.units, ["JZ"] if body.single_dose and not body.wasted else [], g["given"], user["sub"]))
        if body.wasted:
            lines.append(_line(g, body.code, body.wasted, ["JW"], f"{g['given']}, thrown away", user["sub"]))
    new = settle(conn, {**c, "cpt_codes": lines, "drugs_unbilled": unbilled}, c["dos"])
    conn.execute("UPDATE billing_claims SET cpt_codes = %s, modifiers = %s, total_charges = %s, drugs_unbilled = %s, to_do = %s WHERE claim_id = %s",
                 (Jsonb(new["cpt_codes"]), Jsonb(new["modifiers"]), new["total_charges"], Jsonb(new["drugs_unbilled"]), Jsonb(new["to_do"]), claim_id))
    ask_admin(conn, new["to_do"])
    audit.event(conn, "AMEND", "billing_claims", claim_id, {"drug": body.code or "not billed", "units": body.units, "wasted": body.wasted})
    return {**c, **new}


def drug_box(conn, c) -> list[dict]:
    """For the open claim: each drug given, how it is billed now, and what was answered last time for the same drug and insurer (a suggestion, never filed by itself)."""
    if c["clearinghouse_status"] != "review" or c["superseded_at"] or c["closed_at"] or c["frequency_code"] == "8":
        return []
    out = []
    for g in drugs_given(conn, c["encounter_id"], [x for x in c["cpt_codes"] if "drug" not in x]):
        ids = sorted(g["drug"])
        now = [x for x in c["cpt_codes"] if "drug" in x and sorted(x["drug"]) == ids]
        last = conn.execute("SELECT x, jsonb_array_length(x->'drug') AS n FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p USING (patient_id, clinic_id), "
                            "jsonb_array_elements(b.cpt_codes) x WHERE x ? 'by' AND lower(x->>'given') = lower(%s) AND NOT x->'modifiers' ? 'JW' AND b.claim_id <> %s AND "
                            "coalesce(b.payer_id, payer_key(p.insurance_payer_id)) = (SELECT coalesce(%s, payer_key(insurance_payer_id)) FROM patients JOIN encounters USING (patient_id, clinic_id) WHERE encounter_id = %s) "
                            "ORDER BY b.created_at DESC LIMIT 1", (g["given"], c["claim_id"], c["payer_id"], c["encounter_id"])).fetchone() if g["given"] and not now else None
        out.append({**{k: g[k] for k in ("drug", "given", "name", "eye", "why", "code", "units", "dose")}, "unit": UNIT.get(g["code"]), "lines": now,
                    "not_billed": next((x["reason"] for x in c["drugs_unbilled"] if sorted(x["drug"]) == ids), None),
                    "last_time": last and {"code": last["x"]["code"], "units": last["x"]["units"] // last["n"] * len(ids), "single_dose": "JZ" in last["x"]["modifiers"]}})
    return out
