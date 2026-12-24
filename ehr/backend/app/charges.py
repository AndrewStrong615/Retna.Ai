"""What a claim charges (migration 041): the clinic's own prices, and the injected drug as a line of its own.

  GET  /clinic/prices       the price list; what a waiting claim needs stands first
  PUT  /clinic/prices       one price, from one day on (administrator)
  POST /claims/{id}/drug    the biller says how a drug is billed, or why it is not

Three rules. (1) A code without a price holds the claim: nothing goes out at $0 because nobody had a price; 0 is a price only when an administrator enters it.
(2) The drug comes from the treatment the physician signed, never from the words of the note. A line is written without asking only for a single-dose product
whose name on the chart says exactly which one it was, given as its one labelled dose, with the code and unit of the CMS HCPCS file (checked against the October
2026 release), and only when a person already said so on a claim of this patient to this insurer and no other visit speaks against it: whether the clinic buys it, a rep left it or a pharmacy
sends it is a fact no note has to mention, so a person says it once (_new_here). Everything else is asked: no drug on record, a dose that varies, bevacizumab (every payer wants it differently), a child, an eye that is on the chart but not
on the claim (or the other way round), or a note with a word about the drug that is not surely harmless (drug_words.py: billing a free sample is a false claim). What a person
answered once at this visit is never overruled by an automatic line. (3) A claim changes only while it waits for the biller and was never sent; entering
a price or an answer completes it but never sends it.
"""
import datetime as dt
import hashlib
import json
import re
from collections import Counter
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, coding, drug_words, treatments
from .main import _task, app, conn_for
from .textcheck import required_text
from .x12 import ANY_DRUG

ALWAYS = dt.date(2000, 1, 1)                                             # the first price a clinic enters for a code holds for every visit
CODE = re.compile(r"[0-9]{4}[0-9A-Z]|[A-Z][0-9]{4}")
WITH_DRUG = ("67028", "67027", "67515", "67516", "68200", "0465T", "66030", "68841", "67221")   # a retrobulbar block is part of the procedure it numbs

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

VOLUME = {"J0177": "0.07 ml", "J2781": "0.1 ml", "J2782": "0.1 ml", "J7312": None, "J7313": None, "J7314": None}   # labelled; the others 0.05 ml, an implant has none
SUFFIX = {"J2777": "svoa", "J0179": "dbll", "Q5124": "nuna", "Q5155": "jbvf", "Q5153": "yszy", "Q5150": "mrbb", "Q5149": "abzv", "Q5147": "ayyh"}    # faricimab-svoa
# The most units one eye can have used up, what was thrown away included: a slip of the finger must not become a bill. Other codes: 100.
MOST = {"J2778": 5, "Q5128": 5, "J2779": 20, "J9035": 10, "Q5107": 10, "Q5118": 10, "C9257": 5, "J3300": 40, "J3301": 4, "J3299": 36, "J3396": 150}     # a vial of Xipere holds 36 mg, one of verteporfin 15 mg
OTHER_NAMES = {"avastin": "bevacizumab", "mvasi": "bevacizumab", "zirabev": "bevacizumab", "alymsys": "bevacizumab", "vegzelma": "bevacizumab", "triesence": "triamcinolone",
               "kenalog": "triamcinolone", "xipere": "triamcinolone", "trivaris": "triamcinolone", "lucentis": "ranibizumab", "cimerli": "ranibizumab", "susvimo": "ranibizumab"}
LOT = re.compile(r"(?:lot ?)?#?(?=[\w-]*\d)(?!\w*[a-z]{5})[\w-]+", re.I)          # one word with a digit in it; "SAMPLE A123" or "pt supplied" is no lot number


def product(drug: str | None):
    """The product this chart entry names beyond doubt, or None: brand, molecule and labelled dose in any order, and nothing else."""
    said = re.sub("[\u2122\u00ae]", "", drug or "")
    if "?" in said or not re.sub(r"\s", "", said).isascii():                 # "Vabysmo?", "Vabysmo \u00bd"
        return None
    words = " ".join(re.sub(r"[^a-z0-9.]+", " ", said.lower()).split())
    for p in PRODUCTS:
        brand, molecule, c, _, dose, _, alone = p
        volume, amount = VOLUME.get(c, "0.05 ml"), dose.split()[0]
        left, named = re.subn(rf"\b{brand.lower()}\b", " ", words, count=1)
        rest, said = re.subn(rf"\b{molecule}(?: {SUFFIX.get(c, molecule)})?\b", " ", left, count=1)
        rest = re.sub(rf"(?<![\d.]){re.escape(amount)}{'' if '.' in amount else '(?:[.]0)?'} ?mg\b", " ", rest, count=1)
        rest = re.sub(rf"(?<![\d.])0?{re.escape(volume.split()[0][1:])} ?(?:ml|cc)\b", " ", rest, count=1) if volume else rest
        rest = re.sub(r"\b(?:implant|injection|intravitreal)\b", " ", rest)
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

def _doubts(conn, encounter_id, rows) -> str | None:
    """Why no drug of this visit may be billed without asking. Everything is said, not only the first reason, and nothing is cut: spoken without full stops, the free sample stands at the end. Whoever answers cannot read the note."""
    e = conn.execute("SELECT p.dob > e.date_of_service - interval '18 years' AS child FROM encounters e JOIN patients p USING (patient_id, clinic_id) WHERE encounter_id = %s", (encounter_id,)).fetchone()
    out = ["the patient is under 18: the dose may be smaller"] if e["child"] else []
    if said := [t["note"] for t in rows if t["note"]]:
        out.append(f"next to the treatment it says {_quoted(said)}: did the clinic pay for the drug, and was the whole dose given?")
    if lots := [t["lot"] for t in rows if not _plain_lot(t["lot"])]:
        out.append(f"the lot number reads {_quoted(lots)}: did the clinic pay for this drug?")
    off = _taken_off(conn, encounter_id)
    if said := [t["removed_reason"] for t in off if drug_words.doubt([t["removed_reason"] or ""])]:
        out.append(f"a treatment of this visit was taken off the chart: {_quoted(said)}. Did the clinic pay for this drug?")
    labels = {x for t in rows if t["product"] for x in (t["product"][4], VOLUME.get(t["product"][2], "0.05 ml")) if x}
    names = [t["drug"] for t in rows if t["drug"]]
    if later := _amendments(conn, encounter_id):                         # of a long one, the sentence that speaks of the drug
        out.append(f"the physician added to the note: {_quoted(y for x in later for y in drug_words.doubts([x], labels, names) or [x])}. Does that change what is billed?")
    n = conn.execute("SELECT transcript, content->'findings' AS findings FROM notes WHERE encounter_id = %s AND kind = 'signed'", (encounter_id,)).fetchone() or {}
    if said := drug_words.doubts([n.get("transcript") or "", n.get("findings") or {}], labels, names):
        out.append(f"the note says {_quoted(said)}: did the clinic pay for the drug, and was the whole dose given?")
    return " Also: ".join(out) or None


def _taken_off(conn, encounter_id) -> list[dict]:
    return conn.execute("SELECT t.drug, t.removed_at, t.removed_reason FROM treatments t JOIN encounters e USING (patient_id, clinic_id) WHERE e.encounter_id = %s AND t.removed_at IS NOT NULL "
                        "AND (t.encounter_id = e.encounter_id OR t.encounter_id IS NULL AND t.done_on = e.date_of_service)", (encounter_id,)).fetchall()


def _quoted(texts) -> str:
    return ", ".join(f"\u201c{x}\u201d" for x in dict.fromkeys(texts))


def _plain_lot(lot) -> bool:
    return not lot or bool(LOT.fullmatch(lot.strip()))


def _amendments(conn, encounter_id) -> list[str]:
    return [r["text"] or "" for r in conn.execute("SELECT content->>'text' AS text FROM notes WHERE encounter_id = %s AND kind = 'amendment' AND NOT content ? 'glasses' ORDER BY version", (encounter_id,))]      # written by glasses_routes.py, about glasses alone


def _off(rows) -> list:
    """The treatments of a visit that were taken off the chart, and why."""
    return sorted([t["drug"] or "", t["removed_reason"] or ""] for t in rows if t["removed_at"])


def _basis(later, ts, off) -> str:
    """What a drug line or an answer rests on: how often the physician added to the note, and what the chart says about these injections and about those taken off it."""
    return hashlib.md5(json.dumps([later, sorted([t["drug"] or "", "" if _plain_lot(t["lot"]) else t["lot"], t["note"] or ""] for t in ts), *([off] if off else [])]).encode()).hexdigest()[:12]


def _about(x, molecule) -> bool:
    """An answer or an open question about this drug. A name nobody can read may be it, unless it went with another kind of injection. So may a reason that names it ("wrong drug on the chart")."""
    named = _molecules(x["given"])
    return molecule in named | _molecules(x.get("reason")) if named else (x.get("name") or treatments.NAMES["67028"]).lower() == treatments.NAMES["67028"].lower()


def _drugs(claim, about=lambda x: True) -> list[dict]:
    """Every drug this claim speaks of: billed, said not to be billed, or asked about."""
    return [x for x in [*(x for x in claim["cpt_codes"] if "drug" in x), *claim["drugs_unbilled"], *(x for x in claim.get("to_do") or [] if x["kind"] == "drug")] if about(x)]


def _ended(claim, older, about=lambda x: True) -> tuple[str, str] | None:
    """(what happened, the reason given) when this claim ended the billing of a drug: closed, taken back, or corrected without the injection. `older`: the claim it replaced."""
    if claim["closed_at"] and _drugs(claim, about):
        return "was closed", claim["closed_reason"]
    if claim["frequency_code"] == "8" and _drugs(claim, about):
        return "was taken back", claim["correction_reason"]
    return ("changed since, this injection is not on it any more", claim["correction_reason"]) if older and _drugs(older, about) and not _drugs(claim, about) else None


def _new_here(conn, encounter_id, p, payer) -> tuple[str, bool, list[str], bool] | None:
    """Why the clinic may not have paid for this drug, as far as the patient's other visits tell: (reason, nothing is known yet, marks, somebody said something), or None.
    None needs both: a person said yes for this drug and insurer at a visit whose claim went out, and NO other visit speaks against it, whichever was first and whatever became of its claim. A drug
    line written by itself proves nothing. What speaks against it is over only once a person who was shown it said yes again: that answer keeps its mark (`past`)."""
    ask = "Did the clinic pay for the drug?"
    if not payer:
        return f"no insurer on the patient's chart. {ask}", True, [], False
    visits, about = {}, lambda x: MOLECULE.get(x["code"]) == p[1] if "code" in x else _about(x, p[1])
    for v in conn.execute("SELECT b.*, e.encounter_id AS visit, e.date_of_service AS dos, (SELECT count(*) FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind = 'amendment' AND NOT n.content ? 'glasses')::int AS later, "
                          # what the notes say about who supplies it, visits without an injection too
                          "(SELECT jsonb_agg(jsonb_build_array(coalesce(n.transcript, n.content->>'text'), n.content->'findings') ORDER BY n.version) FROM notes n WHERE n.encounter_id = e.encounter_id AND (n.kind = 'signed' OR n.kind = 'amendment' AND NOT n.content ? 'glasses') "
                          "AND concat_ws(' ', n.transcript, n.content->'findings', n.content->>'text') ~* %s) AS notes FROM encounters now JOIN encounters e USING (patient_id, clinic_id) "
                          "LEFT JOIN billing_claims b ON b.encounter_id = e.encounter_id WHERE now.encounter_id = %s AND e.encounter_id <> now.encounter_id ORDER BY e.date_of_service DESC, e.created_at DESC, b.created_at DESC", (drug_words.SUPPLY_SQL, encounter_id)):
        visits.setdefault(v["visit"], []).append(v)
    chart = conn.execute("SELECT t.treatment_id::text AS id, t.encounter_id, t.done_on, t.drug, t.lot, t.note, t.name, t.drug AS given, t.removed_at, t.removed_reason FROM treatments t JOIN encounters now USING (patient_id, clinic_id) WHERE now.encounter_id = %s",
                         (encounter_id,)).fetchall() if visits else []
    against, seen, yes, spoken = [], set(), False, False                                # `seen`: marks a yes at a LATER visit was given in spite of
    for eid, versions in visits.items():                                 # the newest claim row of a visit first
        live, day = versions[0], f"{versions[0]['dos']:%m/%d/%Y}"
        versions = [v for v in versions if v["claim_id"]]
        why, billed = [], []
        if any(_drugs(v, about) for v in versions):                      # else another drug, no injection, or from before drugs were billed
            told = next((v for v in versions if any("reason" in x or "code" in x for x in _drugs(v, about))), None)
            billed = [x for x in _drugs(told, about) if "code" in x] if told else []
            rows = [t for t in chart if t["encounter_id"] == eid or t["encounter_id"] is None and t["done_on"] == live["dos"]]
            here, off = {t["id"]: t for t in rows if not t["removed_at"]}, _off(rows)
            gone, fresh = [i for x in billed for i in x["drug"] if i not in here], bool(billed)
            fresh = fresh and not gone and all(x.get("basis") == _basis(live["later"], [here[i] for i in x["drug"]], off) for x in billed)
            sent = [v for v in versions if v["clearinghouse_status"] in ("submitted", "accepted", "paid")]
            # what was said since a person last put the drug on this visit's claim
            asked = next((i for i, v in enumerate(versions) if any(x.get("by") and "code" in x for x in _drugs(v, about))), len(versions) - 1)
            why += [f"on {day} it was not billed{_because(x)}" for v in versions[:asked + 1] for d in _drugs(v, about) for x in ([d["reason"]] if "reason" in d else _said(d))]
            for i, v in enumerate(versions[:asked + 1]):
                if over := _ended(v, versions[i + 1] if i < asked else None, about):
                    why.append(f"the claim of {day} {over[0]}{_because(over[1])}")
            if live not in sent and any(v["clearinghouse_status"] in ("rejected", "denied", "error") and any("code" in x for x in _drugs(v, about)) for v in versions):
                why.append(f"the claim of {day} was refused")
            if not fresh:
                why += [f"the injection of {day} was taken off the chart{_because(t['removed_reason'])}" for t in rows if t["removed_at"] and (t["id"] in gone or _about(t, p[1]))]
            if billed and not fresh and not gone:
                why.append(f"the chart or the note of {day} changed since")
            whole = Counter()
            for x in billed:
                whole[x["code"], tuple(sorted(x["drug"]))] += x["units"]
            if any(c == p[2] and n != p[3] * len(ids) for (c, ids), n in whole.items()):
                why.append(f"on {day} another amount than the whole dose was billed")
            if any("why" in x and not x.get("first") for x in _drugs(live, about)):
                why.append(f"how this drug is billed on {day} is still open")
            yes |= not why and live["payer_id"] in (None, payer) and any(x["code"] == p[2] and x.get("by") and x.get("payer") == payer for x in billed) \
                and any(v["payer_id"] == payer and any(x.get("code") == p[2] for x in _drugs(v, about)) for v in sent)
            answered = fresh and any(x.get("by") for x in billed)
        else:
            rows, answered = [], False
        # whoever said yes to that day's drug read that day's note; what it says about the days to come still counts
        why += [f"the note of {day} says{_because(x)}" for x in drug_words.supply(live["notes"] or [], lambda x: p[1] in _molecules(x) or not _molecules(x)) if not answered or drug_words.AHEAD.search(x)]
        if why := list({x.lower().rstrip(".\u201d "): x for x in reversed(why)}.values())[::-1]:
            mark = hashlib.md5(json.dumps([str(eid), why, live["later"], sorted([t["drug"] or "", "" if _plain_lot(t["lot"]) else t["lot"], t["note"] or "", t["removed_reason"] or ""] for t in rows)]).encode()).hexdigest()[:12]
            if mark not in seen:
                against.append(("; ".join(why), mark))
                spoken |= any(not x.endswith(" was refused") for x in why)
        seen |= {m for v in versions for x in _drugs(v, about) for m in x.get("past") or []}
    if against := against[:3]:
        return f"{'; '.join(x[0] for x in against)}. {ask}", False, [x[1] for x in against], spoken
    return None if yes else (f"the first {p[0]} of this patient billed to this insurer. {ask} If yes, the next ones go by themselves", True, [], False)


def _because(reason) -> str:
    return f": \u201c{reason}\u201d" if reason else ""


def _said(x) -> list[str]:
    return x.get("said") if isinstance(x.get("said"), list) else [x["said"]] if x.get("said") else []


def _given(conn, encounter_id, services) -> list[dict]:
    """The treatments this claim's injections stand for: {id, code, name, eye, drug, lot, amiss}. `amiss`: chart and claim do not agree about this one."""
    billed = Counter((x["code"], eye) for x in services if x["code"] in WITH_DRUG for eye in (sorted({e for m in x["modifiers"] for e in treatments.EYES.get(m, [])}) or [None]))
    if not billed:
        return []
    codes, out, seen = {code for code, _ in billed}, [], set()
    # how the signed note named each of them: one taken off and entered again by hand has the name only
    called = {n.lower(): c for c, n in treatments.NAMES.items()} | {r["name"].lower(): r["code"] for r in conn.execute("SELECT name, code FROM treatments WHERE encounter_id = %s", (encounter_id,))}
    rows = conn.execute("SELECT t.treatment_id::text AS id, t.encounter_id, t.code, t.name, t.eye, t.drug, t.lot, t.note FROM treatments t JOIN encounters e USING (patient_id, clinic_id) WHERE e.encounter_id = %s "
                        "AND t.removed_at IS NULL AND (t.encounter_id = e.encounter_id OR t.encounter_id IS NULL AND t.done_on = e.date_of_service) ORDER BY t.encounter_id IS NULL, t.recorded_at, t.eye, t.treatment_id",
                        (encounter_id,)).fetchall()
    for t in rows:
        by_hand = t["encounter_id"] is None                               # one entered for that day stands in for a signed one that was taken off (a wrong drug corrected on the chart)
        code = called.get(t["name"].lower()) if by_hand else t["code"]
        if code not in codes:
            continue
        key = next((k for k in ((code, t["eye"]), *((k for k in billed if k[0] == code) if t["eye"] == "NA" else ())) if billed[k] > 0), None)
        if (code, None) in billed:                                        # a line without a side stands for every eye of the visit
            if not by_hand or code not in seen:
                out.append({**t, "code": code, "amiss": None})
                seen |= set() if by_hand else {code}
                billed[code, None] = 0
        elif key:
            billed[key] -= 1
            out.append({**t, "code": code, "amiss": None})
        elif not by_hand:
            out.append({**t, "amiss": f"the chart has it for the {treatments.EYE.get(t['eye'], 'eye')}, which this claim does not bill: one of the two is wrong"})
    for (code, eye), n in billed.items():
        out += [{"id": f"{code}-{eye or 'NA'}-{i}", "code": code, "name": treatments.NAMES.get(code) or f"Procedure {code}", "eye": eye or "NA", "drug": None, "lot": None, "note": None,
                 "amiss": "the claim bills this treatment" + (f" for the {treatments.EYE[eye]}" if eye else "") + ", but it is not on the patient's chart"} for i in range(n)]
    return out


def drugs_given(conn, encounter_id, services, payer=None) -> list[dict]:
    """The drugs of this visit's injections, one entry per drug (both eyes together: a claim may name a code once), with the line it makes or why it is asked."""
    rows = [{**t, "product": product(t["drug"]) if t["code"] == "67028" else None} for t in _given(conn, encounter_id, services)]
    if not rows:
        return []
    payer = payer or conn.execute("SELECT payer_key(insurance_payer_id) AS x FROM patients JOIN encounters USING (patient_id, clinic_id) WHERE encounter_id = %s", (encounter_id,)).fetchone()["x"]
    groups, doubt = {}, _doubts(conn, encounter_id, rows)
    by_hand = sorted({x["code"] for x in services if x["code"][0] in "CJQ"})
    for t in rows:
        p = t["product"]
        groups.setdefault((t["amiss"], p[2] if p else (t["code"], _spelled(t["drug"]))), []).append(t)
    out, later, off = [], len(_amendments(conn, encounter_id)), _off(_taken_off(conn, encounter_id))
    for ts in groups.values():
        p, eyes = ts[0]["product"], [t["eye"] for t in ts]
        drug = ts[0]["drug"] if p else " / ".join(dict.fromkeys(t["drug"] for t in ts if t["drug"])) or None      # "Avastin / Avastin, sample": both are read before one press bills both
        g = {"drug": [t["id"] for t in ts], "given": drug, "name": ts[0]["name"], "eye": eyes[0] if len(set(eyes)) == 1 else "OU", "count": len(ts), "amiss": ts[0]["amiss"],
             "code": p and p[2], "units": p and p[3] * len(ts), "dose": p and p[4], "line": None, "why": ts[0]["amiss"],
             # what an answer rests on: when any of it changes, the question is asked again
             "payer": payer, "basis": _basis(later, ts, off), "past": []}
        if g["why"]:
            pass
        elif not drug:
            g["why"] = "the chart does not say which drug was given" + (" (a technician was asked to add it)" if ts[0]["code"] in treatments.NEEDS_DRUG else ": ask the physician, and add it under Treatments")
        elif by_hand:
            g["why"] = f"the claim already names {', '.join(by_hand)} as a service: is that this drug?"
        elif not p:
            g["why"] = "every payer wants bevacizumab billed in its own way" if "bevacizumab" in _molecules(drug) else "the chart does not settle which product and dose it was"
        elif len(set(eyes)) < len(eyes):
            g["why"] = "the same eye was injected twice"
        else:
            before, unknown, g["past"], spoken = _new_here(conn, encounter_id, p, payer) or (None, False, [], False)
            g["why"] = before if not (doubt and unknown) else None
            g["new"] = bool(before) and not doubt                          # only earlier visits speak against it, and those are looked at again next time
            g["told"] = None if unknown else before
            g["quiet"] = g["new"] and not unknown and not spoken           # nobody said anything against it: another claim was refused
        if doubt:
            g["why"] = g["why"] + (" " if g["why"][-1] == "?" else ". ") + f"Also: {doubt}" if g["why"] else doubt
        if not g["why"]:
            g["line"] = _line(g, p[2], p[3] * len(ts), ["JZ"], f"{p[1]} ({p[0]}), {p[4]}")
        out.append(g)
    return out


def _spelled(drug) -> str:
    """"Avastin" and "bevacizumab (Avastin)" are one drug, and one line."""
    named = {x.replace(" (Avastin)", "") for x in treatments.heard(drug or "")}
    return "; ".join(sorted(x for x in named if not any(y.startswith(x + " ") for y in named))) or " ".join((drug or "").lower().split())


def _line(g, code, units, modifiers, words, by=None):
    return {"code": code, "description": words[:200], "modifiers": modifiers, "units": units, "drug": g["drug"], "given": g["given"], "eye": g["eye"], "basis": g["basis"], "payer": g["payer"],
            **({"by": by, "past": g["past"]} if by else {})}


def _holds(x, g) -> bool:
    """A person's answer still stands: it was given for exactly these injections, drug and note; how a drug is billed also for this insurer."""
    return sorted(x["drug"]) == sorted(g["drug"]) and x.get("basis") == g["basis"] and ("code" not in x or x.get("payer") == g["payer"])


def _molecules(drug) -> set[str]:
    text = (drug or "").lower()
    return {m for m in MOLECULE.values() if m in text} | {m for name, m in OTHER_NAMES.items() if name in text} | {m for label in treatments.heard(drug or "") for m in MOLECULE.values() if label.startswith(m)}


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
    groups = drugs_given(conn, c["encounter_id"], services, c.get("payer_id"))
    now = [sorted(g["drug"]) for g in groups]
    # What a person ever answered at this visit, on this claim or an earlier version, and every drug on a version that was closed, taken back or corrected without it. If it was about other
    # injections than now, or is not on this claim any more (a treatment was taken off, another insurer), nothing is billed by itself: "free sample" must not turn into a bill because the chart changed.
    before = conn.execute("SELECT * FROM billing_claims WHERE encounter_id = %s ORDER BY created_at DESC", (c["encounter_id"],)).fetchall() if groups else []
    told, said = [sorted(x["drug"]) for x in _answers(c)], [(x["given"], y) for x in _drugs(c) for y in ([x["reason"]] if "reason" in x else _said(x))]
    for i, v in enumerate(before):
        told += [sorted(x["drug"]) for x in _answers(v)]
        said += [(x["given"], y) for x in _drugs(v) for y in ([x["reason"]] if "reason" in x else _said(x))]
        if over := _ended(v, before[i + 1] if i + 1 < len(before) else None):
            told += [sorted(x["drug"]) for x in _drugs(v) or _drugs(before[i + 1])]
            said.append((None, over[1]))
    stale = any(x not in now for x in told)
    for g in groups:
        answered, not_ours = [x for x in c["cpt_codes"] if "drug" in x and x.get("by") and _holds(x, g)], [x for x in c["drugs_unbilled"] if _holds(x, g)]
        if not_ours:
            unbilled += not_ours
        elif answered and not g["amiss"]:
            lines += [dict(x) for x in answered]
        elif g["line"] and not stale and sorted(g["drug"]) not in told:
            lines.append(g["line"])
        else:
            again = stale or sorted(g["drug"]) in told                   # remembered until a person answers, whatever else happens to the claim
            mine = [y for x, y in said if y and not ((a := _molecules(x)) and (b := _molecules(g["given"])) and not a & b)] if again else []      # not what was said of the other eye's drug
            mine = list(dict.fromkeys(mine))[:3]
            then = f". Then it was: {_quoted(mine)}" if mine else ""
            why = {"why": "it was answered before, but the claim, the treatments or the insurer changed since: say it again" + then + (f". Also: {g['told']}" if g.get("told") else "")
                   if again and (g["line"] or g.get("new")) else f"{g['why']}{then and '. It was answered before, but that has changed since'}{then}"}
            to_do.append({"kind": "drug", **{k: g[k] for k in ("drug", "given", "name", "eye", "why")}, **why, **({"again": True, **({"said": mine} if mine else {})} if again else {"first": True} if g.get("new") else {})})
    fees = prices(conn, dos)
    for x in lines:
        x["charge"] = None if (fee := fees.get(x["code"])) is None else float(fee * x.get("units", 1) * (2 if "50" in x["modifiers"] else 1))   # -50: one line for both eyes
    missing = {x["code"]: x for x in lines if x["charge"] is None}
    to_do = [{"kind": "price", "code": k, "words": words(k) or x["description"]} for k, x in missing.items()] + to_do
    return {"cpt_codes": lines, "modifiers": sorted({m for x in lines for m in x["modifiers"]}), "drugs_unbilled": unbilled, "to_do": to_do,
            "total_charges": sum((Decimal(str(x["charge"])) for x in lines if x["charge"] is not None), Decimal(0))}


def _answers(c) -> list[dict]:
    """What a person decided on this claim about a drug, or has to decide again."""
    return [x for x in _drugs(c) if x.get("by") or "reason" in x or x.get("again")]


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


def chart_changed(conn, t) -> list[dict]:
    """A treatment was added, taken off, or got its drug. The waiting claim of that visit follows. Returns the drug lines of claims that can no longer follow (sent, or approved)."""
    out = []
    for v in conn.execute("SELECT claim_id FROM billing_claims JOIN encounters e USING (encounter_id, clinic_id) WHERE superseded_at IS NULL AND (encounter_id = %s OR %s::uuid IS NULL AND e.patient_id = %s "
                          "AND e.date_of_service = %s) ORDER BY claim_id", (t["encounter_id"], t["encounter_id"], t["patient_id"], t["done_on"])).fetchall():
        if not refresh(conn, v["claim_id"]):
            v = conn.execute("SELECT cpt_codes, frequency_code FROM billing_claims WHERE claim_id = %s", (v["claim_id"],)).fetchone()
            out += [x for x in v["cpt_codes"] if "drug" in x and v["frequency_code"] != "8"]
    return out


def amended(conn, encounter_id, text) -> bool:
    """The physician added to the signed note. A claim that waits is asked again; True: a drug is on the claim although these words may speak against it."""
    v = conn.execute("SELECT claim_id FROM billing_claims WHERE encounter_id = %s AND superseded_at IS NULL", (encounter_id,)).fetchone()
    if not v:
        return False
    refresh(conn, v["claim_id"])
    v = conn.execute("SELECT cpt_codes, frequency_code FROM billing_claims WHERE claim_id = %s", (v["claim_id"],)).fetchone()
    return v["frequency_code"] != "8" and any("drug" in x or x["code"][0] == "J" for x in v["cpt_codes"])


def unpriced(claim, dos) -> list[str]:
    """Codes of a claim written before migration 041 that never had a price: it would go out at $0."""
    try:
        fees = coding.resource(dos)["fees"]
    except LookupError:
        fees = {}
    return sorted({x["code"] for x in claim["cpt_codes"] if "charge" not in x and x["code"] != "99024" and x["code"] not in fees})


NOT_OURS = "Was this claim's drug the clinic's own?"
CHANGED = "this claim changed while you were looking at it: look at it again"


def state(c) -> str | None:
    """What a person sees of a claim, as one short word: an answer or an approval names it, so that nobody approves what they have not seen."""
    return c and hashlib.md5(json.dumps([c[k] for k in ("cpt_codes", "icd10_codes", "to_do", "drugs_unbilled", "total_charges", "clearinghouse_status")], sort_keys=True, default=str).encode()).hexdigest()


def changed_since_sent(conn, c) -> str | None:
    """Why this claim may not go out again as it is: a treatment was taken off, or a drug on it would not be billed this way (or by itself) any more. That another claim was refused, often for
    the same wrong member ID, is no reason."""
    moved = "the chart changed after this claim was sent (a treatment was taken off, or the physician added to the note)"
    if c["frequency_code"] == "8":                                       # taking a claim back repeats what was paid, whatever the chart says now
        return None
    told = [x for x in [*c["cpt_codes"], *c["drugs_unbilled"]] if "drug" in x]
    if told:
        groups = {tuple(sorted(g["drug"])): g for g in drugs_given(conn, c["encounter_id"], [x for x in c["cpt_codes"] if "drug" not in x], c["payer_id"])}
        if {tuple(sorted(x["drug"])) for x in told} != set(groups):
            return moved
        for x in told:
            g = groups[tuple(sorted(x["drug"]))]
            if "code" in x and x.get("payer") not in (None, g["payer"]):
                return "the patient's insurer changed, and the drug on this claim was meant for the one before"
            if not _holds(x, g) or "code" in x and g["amiss"] if x.get("by") else not g["line"] and not g.get("quiet"):
                return moved if x.get("by") or not g.get("told") else f"about the drug on this claim something else was said since: {g['told']}"
    return moved if conn.execute("SELECT EXISTS (SELECT 1 FROM treatments WHERE encounter_id = %(e)s AND removed_at > %(at)s) AS x",
                                 {"e": c["encounter_id"], "at": c["last_attempt_at"]}).fetchone()["x"] else None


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
    """One open task per code without a price, whoever finds it first. Another request asking for the same code at this moment writes it (try, never wait: claims are locked here)."""
    for x in to_do:
        if x["kind"] == "price" and conn.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s || current_clinic())) AS x", (_title(x["code"]),)).fetchone()["x"]:
            conn.execute("INSERT INTO tasks (clinic_id, kind, title, role, detail) SELECT current_clinic(), 'system', %s, 'admin', %s WHERE NOT EXISTS "
                         "(SELECT 1 FROM tasks WHERE kind = 'system' AND status = 'open' AND title = %s)",
                         (_title(x["code"]), f"{x['words']}: a claim waits because the price list has no price for it. Claims page, Prices.", _title(x["code"])))


def asked_enough(conn, user, how):
    """Close the administrator's tasks about codes no waiting claim needs a price for any more."""
    conn.execute("UPDATE tasks t SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE kind = 'system' AND status = 'open' AND title LIKE %s AND NOT EXISTS "
                 "(SELECT 1 FROM billing_claims b, jsonb_array_elements(b.to_do) x WHERE x->>'kind' = 'price' AND t.title = %s || (x->>'code') AND b.superseded_at IS NULL AND b.closed_at IS NULL "
                 "AND b.clearinghouse_status = 'review')", (user["sub"], how, _title("%"), _title("")))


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
    waiting = conn.execute("SELECT b.claim_id, b.cpt_codes, e.date_of_service AS dos FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) WHERE b.clearinghouse_status = 'review' "
                           "AND b.superseded_at IS NULL AND b.closed_at IS NULL AND b.frequency_code <> '8' AND b.cpt_codes @> %s ORDER BY b.claim_id", (Jsonb([{"code": body.code}]),)).fetchall()
    after = [(w, refresh(conn, w["claim_id"])) for w in waiting]
    changed = [c for w, c in after if c and c["cpt_codes"] != w["cpt_codes"]]
    asked_enough(conn, user, f"price entered: {body.price}")
    # visits before the first day of the new price keep the old one, or none: said out loud, because a corrected typing error is meant for them too (a price planned ahead is not).
    # `later`: a dated price entered before still holds for these
    other = [w["dos"] for w, c in after if c and start <= today and any(x["code"] == body.code and x["charge"] != float(body.price * x.get("units", 1) * (2 if "50" in x["modifiers"] else 1)) for x in c["cpt_codes"])]
    return {"code": body.code, "price": body.price, "from": None if start == ALWAYS else start, "claims": len(changed),
            **{k: {"n": len(days), "from": min(days)} if days else None for k, days in (("kept", [d for d in other if d < start]), ("later", [d for d in other if d >= start]))}}


# ---------- the biller's answer about a drug ----------

class DrugIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    drug: list[Annotated[str, Field(pattern=r"^[0-9A-Za-z-]{1,40}$")]] = Field(min_length=1, max_length=20)   # the injections it is about, as shown
    given: str | None = Field(None, max_length=1000)                           # the drug that was shown for them
    code: str | None = Field(None, pattern="^[A-Z][0-9]{4}$")
    units: int | None = Field(None, ge=1, le=9999)
    wasted: int = Field(0, ge=0, le=9999)
    single_dose: bool | None = None                                         # False: from a container for several doses, so neither JZ nor JW
    not_billed: required_text(3, 300) | None = None
    state: str | None = Field(None, max_length=40)                            # the claim as it was shown (state())
    asked: str | None = Field(None, max_length=40)                            # the question as it was shown (drug_box): what other visits say may have changed since


@app.post("/claims/{claim_id}/drug")
def answer_drug(claim_id: UUID, body: DrugIn, user=Depends(auth.require_role("biller", "admin")), conn=conn_for):
    steady(conn)
    if body.state and body.state != state(conn.execute("SELECT * FROM billing_claims WHERE claim_id = %s FOR UPDATE", (claim_id,)).fetchone()):
        raise HTTPException(409, CHANGED)
    c = refresh(conn, claim_id)
    if not c or c["frequency_code"] == "8":
        raise HTTPException(409, "only a claim that waits for review can be changed here; correct it instead")
    ids = sorted(body.drug)
    g = next((g for g in drugs_given(conn, c["encounter_id"], [x for x in c["cpt_codes"] if "drug" not in x], c["payer_id"]) if sorted(g["drug"]) == ids), None)
    if not g or (body.given or None) != g["given"]:
        raise HTTPException(409, "the treatments of this visit changed: reload the claim and look at the drug again")
    if body.asked and body.asked != _asked(g):
        raise HTTPException(409, CHANGED)
    lines = [x for x in c["cpt_codes"] if "drug" not in x or sorted(x["drug"]) != ids]
    unbilled = [x for x in c["drugs_unbilled"] if sorted(x["drug"]) != ids]
    if body.not_billed:
        unbilled.append({"drug": g["drug"], "given": g["given"], "eye": g["eye"], "name": g["name"], "reason": body.not_billed, "by": user["sub"], "basis": g["basis"]})
    else:
        if not (body.code and body.units) or body.single_dose is None:
            raise HTTPException(422, "the code, the units and the kind of container are needed, or the reason why the drug is not billed")
        if g["amiss"]:
            raise HTTPException(409, f"{g['amiss']}: correct the claim or the chart first, or say why the drug is not billed")
        if body.code in {x["code"] for x in c["cpt_codes"] if "drug" not in x}:
            raise HTTPException(409, f"{body.code} is already on the claim as a service: correct the claim first, or say why the drug is not billed again")
        if not g["given"]:
            raise HTTPException(409, "the chart does not say which drug was given: it is added there first (Treatments), or say why it is not billed")
        if g["code"] and body.code != g["code"]:
            raise HTTPException(422, f"the chart says {g['given']}: its code is {g['code']}, not {body.code}")
        if g["code"] and body.units + body.wasted not in {g["units"] // g["count"] * n for n in range(1, g["count"] + 1)}:    # one of two eyes may have had a sample
            raise HTTPException(422, f"the chart records {g['count']} x {g['dose']}: that is {g['units']} units of {UNIT[g['code']]}, thrown away included")
        if not g["code"] and body.units + body.wasted > (most := MOST.get(body.code, 100) * g["count"]):
            raise HTTPException(422, f"{body.units + body.wasted} units of {body.code} is more than {g['count']} injection{'s' if g['count'] > 1 else ''} can use up ({most} at most, thrown away included): check the units")
        if body.code in MOLECULE and (named := _molecules(g["given"])) and MOLECULE[body.code] not in named:     # a misspelt name is the biller's to read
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
    asked_enough(conn, user, "no waiting claim needs it any more")
    if body.not_billed:
        doubtful_since(conn, c["encounter_id"], [g], body.not_billed)
    audit.event(conn, "AMEND", "billing_claims", claim_id, {"drug": body.code or "not billed", "units": body.units, "wasted": body.wasted})
    return {**c, **new}


def doubtful_since(conn, encounter_id, drugs, reason):
    """A person says that this visit's drug was not the clinic's, or ends its billing. Later claims that already left with that drug by themselves rest on the opposite: the biller looks at each."""
    for v in conn.execute("SELECT b.encounter_id, b.cpt_codes, e.patient_id, e.date_of_service AS dos, now.date_of_service AS then FROM encounters now JOIN encounters e USING (patient_id, clinic_id) JOIN billing_claims b ON b.encounter_id = e.encounter_id "
                          "WHERE now.encounter_id = %s AND e.encounter_id <> now.encounter_id AND e.date_of_service >= now.date_of_service AND b.superseded_at IS NULL AND b.closed_at IS NULL AND b.frequency_code <> '8' "
                          "AND b.clearinghouse_status NOT IN ('review', 'rejected', 'error') AND NOT EXISTS (SELECT 1 FROM tasks t WHERE t.encounter_id = e.encounter_id AND t.status = 'open' AND t.title = %s)",
                          (encounter_id, NOT_OURS)).fetchall():
        if line := next((x for x in v["cpt_codes"] if "drug" in x and not x.get("by") and any(_about({**d, "reason": reason}, MOLECULE.get(x["code"])) for d in drugs)), None):
            _task(conn, v["patient_id"], v["encounter_id"], "claim-review", NOT_OURS, None, "biller",
                  detail=f"The claim of {v['dos']} billed {line['given']} by itself, because the clinic had paid for it before. Of {v['then']} it is now said: \u201c{reason[:500]}\u201d. If that holds for {v['dos']} too, correct that claim or take it back.")


def ended(conn, claim, older=None):
    """The billing of a visit was closed, taken back or corrected without its injection: what was said then may hold for later claims too."""
    if (over := _ended(claim, older)) and not drug_words.paperwork(over[1] or ""):                 # "filed too late" says nothing about the drug
        doubtful_since(conn, claim["encounter_id"], _drugs(claim) or _drugs(older), over[1])


def _asked(g) -> str:
    return hashlib.md5(json.dumps([g["why"], g["payer"], g["basis"], g["past"]]).encode()).hexdigest()[:12]


def drug_box(conn, c) -> list[dict]:
    """For the open claim: each drug given, how it is billed now, and what was answered last time for the same drug and insurer (a suggestion, never filed by itself)."""
    if c["clearinghouse_status"] != "review" or c["superseded_at"] or c["closed_at"] or c["frequency_code"] == "8":
        return []
    out = []
    for g in drugs_given(conn, c["encounter_id"], [x for x in c["cpt_codes"] if "drug" not in x], c["payer_id"]):
        ids = sorted(g["drug"])
        now = [x for x in c["cpt_codes"] if "drug" in x and sorted(x["drug"]) == ids and (not x.get("by") or _holds(x, g))]
        last = conn.execute("SELECT x, jsonb_array_length(x->'drug') AS n, (SELECT coalesce(sum((w->>'units')::int), 0) FROM jsonb_array_elements(b.cpt_codes) w WHERE w->'modifiers' ? 'JW' AND w->'drug' = x->'drug')::int AS wasted FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p USING (patient_id, clinic_id), "
                            "jsonb_array_elements(b.cpt_codes) x WHERE x ? 'by' AND lower(x->>'given') = lower(%s) AND NOT x->'modifiers' ? 'JW' AND b.claim_id <> %s AND "
                            "coalesce(b.payer_id, payer_key(p.insurance_payer_id)) = (SELECT coalesce(%s, payer_key(insurance_payer_id)) FROM patients JOIN encounters USING (patient_id, clinic_id) WHERE encounter_id = %s) "
                            "ORDER BY b.created_at DESC LIMIT 1", (g["given"], c["claim_id"], c["payer_id"], c["encounter_id"])).fetchone() if g["given"] and not g["code"] and not now else None
        last = last if last and last["x"]["units"] % last["n"] == last["wasted"] % last["n"] == 0 else None    # 3 units for two eyes says nothing about one
        out.append({**{k: g[k] for k in ("drug", "given", "name", "eye", "why", "amiss", "code", "units", "dose")}, "asked": _asked(g), "unit": UNIT.get(g["code"]), "lines": now,
                    "not_billed": next((x["reason"] for x in c["drugs_unbilled"] if _holds(x, g)), None),
                    "last_time": last and {"code": last["x"]["code"], "units": last["x"]["units"] // last["n"] * len(ids), "wasted": last["wasted"] // last["n"] * len(ids), "single_dose": "JZ" in last["x"]["modifiers"] or last["wasted"] > 0}})
    return out
