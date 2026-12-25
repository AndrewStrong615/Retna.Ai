"""What the chart holds since the last pressure, when today's is clearly higher: "Pred Forte (steroid) prescribed Nov 17", "timolol stopped". Dated
facts of that eye only. Never a reason ("because"), never advice, and nothing at all when the chart has nothing to say: the physician draws the conclusion.
The sentence of the last plan ("if above 24, start timolol") was quoted here once and taken out: a part of a plan loses its eye, its exception or its
correction ("Not in the left eye, though."), and the whole plan stands on the page.

BEFORE REAL USE an eye doctor must confirm the limits below and the wording. They are ours. Where they come from:
- steroid drops usually raise the pressure after 3 to 6 weeks, sooner or later in some: https://eyewiki.aao.org/Steroid-Induced_Glaucoma . So one that was
  running before the last pressure counts too, as long as it was still used then.
- RISE: repeated measurements of one eye differ by 2 to 4 mmHg; 6 is above that.
"""
import re

from . import audit, cds, db, drug_labels, pressure

RISE = 6                  # mmHg above that eye's last pressure. Above the target pressure (and not lower than last time) counts as well
STEROID_IN_EYE = 183      # days in which a steroid that was injected or implanted is still named
LONG_IMPLANT = 1096       # Iluvien, Yutiq, Retisert (fluocinolone): made to last for up to three years
TOO_LOW = 6               # a pressure under this was itself too low: coming back from it to no more than 21 is no rise

_KINDS = ("beta blocker drop", "prostaglandin drop", "brimonidine-type drop", "carbonic anhydrase inhibitor drop", "carbonic anhydrase inhibitor tablet", "netarsudil drop")
PRESSURE = frozenset(x for k in _KINDS for x in drug_labels.KINDS[k].split(", ")) | {"omidenepag", "pilocarpine", "echothiophate"}
_NOT_FOR_PRESSURE = re.compile(r"\b(?:lumify|mirvaso|latisse|vuity|qlosi|brimonidine\b.*(?:0?\.025|gel)|salagen|pilocarpine\b.*\d ?mg(?! ?/))\b", re.I)      # redness, lashes, reading, a dry mouth
_SYSTEMIC = {"prednisone", "methylprednisolone"}
_TABLET = re.compile(r"\b(?:tablets?|tabs?|capsules?|caps|pills?|dose ?pa(?:ck|k)|\d+ ?mg(?! ?(?:/|per) ?ml))\b", re.I)
_FOR_THE_EYE = re.compile(r"%|\b(?:drops?|gtts?|ointment|suspension|solution|gel|inserts?|implants?|dextenza)\b", re.I)


def lowers(name) -> frozenset:
    """The ingredients of this line that lower the pressure."""
    return frozenset() if _NOT_FOR_PRESSURE.search(name) else cds.read(name).ingredients & PRESSURE


def steroid(name) -> frozenset:
    """Its steroids, as drops, ointment or tablets. Creams, inhalers and nose sprays are left out."""
    return frozenset(i for i in cds.read(name).ingredients if i in _SYSTEMIC or cds.DRUGS[i].risks & {"steroid drops"})


def is_up(now, was, target) -> bool:
    if was < TOO_LOW and now <= 21 and (target is None or now <= target):
        return False
    return now - was >= RISE or target is not None and now > target and now >= was


_MEDS = ("SELECT m.*, coalesce(v.date_of_service, m.recorded_at::date) AS since, CASE WHEN m.status = 'stopped' AND m.stopped_at < %(cut)s AND m.stopped_encounter IS DISTINCT FROM %(e)s "
         "AND coalesce(w.date_of_service, m.stopped_at::date) <= %(day)s THEN coalesce(w.date_of_service, m.stopped_at::date) END AS until "
         "FROM medications m LEFT JOIN encounters v ON v.encounter_id = m.encounter_id LEFT JOIN encounters w ON w.encounter_id = m.stopped_encounter "
         "WHERE m.patient_id = %(p)s AND NOT m.mistake AND m.recorded_at < %(cut)s AND m.encounter_id IS DISTINCT FROM %(e)s AND coalesce(v.date_of_service, m.recorded_at::date) <= %(day)s ORDER BY since, m.recorded_at")


def _here(row, eye) -> bool:
    return row["eye"] in (eye, "OU", "NA")      # one without an eye may be for this one


def _no_eye(row) -> str:
    return ", no eye named" if row["eye"] == "NA" and not tablet(row) else ""


def tablet(row) -> bool:
    return bool(cds.read(row["name"]).ingredients & (_SYSTEMIC | {"acetazolamide", "methazolamide"}) or row["eye"] == "NA" and _TABLET.search(row["name"]) and not _FOR_THE_EYE.search(f"{row['name']} {row['sig'] or ''}"))


def _steroids(meds, eye, since):
    """Each steroid of this eye that was on the list at some time since then. Lines of the same name that follow each other without a gap (another frequency, what is left
    of a line for both eyes) are one; another name is another line, or the day of one would be said of the other."""
    runs = {}
    for m in (m for m in meds if _here(m, eye) and steroid(m["name"])):
        mine = runs.setdefault((" ".join(m["name"].lower().split()), tablet(m)), [])
        if mine and (mine[-1]["until"] is None or m["since"] <= mine[-1]["until"]):
            last = mine[-1]
            last["until"] = None if None in (last["until"], m["until"]) else max(last["until"], m["until"])
            last["rows"].append(m)
        else:
            mine.append({"since": m["since"], "until": m["until"], "rows": [m]})
    for r in (r for mine in runs.values() for r in mine):
        known = [m for m in r["rows"] if m["source"] != "old system"]                  # nobody knows since when those were used
        if not known or r["until"] and r["until"] < since:
            continue
        first, last, r["since"] = known[0], r["rows"][-1], known[0]["since"]
        how = "on the list since" if r["since"] < since else "prescribed" if first["encounter_id"] else "added to the list"
        yield {"text": f"{last['name']} (steroid{' tablet' if tablet(last) else ''}{_no_eye(last) if all(m['eye'] == 'NA' for m in r['rows']) else ''}) {how}", "on": r["since"], "until": r["until"], "rows": r["rows"]}


def _stopped(meds, eye, since):
    """Drugs that lower the pressure, taken off this eye since then and not on the list for it under any name."""
    mine = [m for m in meds if _here(m, eye) and lowers(m["name"])]
    left = frozenset().union(*(lowers(m["name"]) for m in mine if not m["until"]))
    seen = set()
    for m in sorted((m for m in mine if m["until"] and m["until"] >= since), key=lambda m: m["until"], reverse=True):
        gone = lowers(m["name"]) - left - seen
        if not gone:
            continue
        seen |= gone
        then = [x for x in mine if x["since"] == m["until"] and not x["until"]]
        instead = list(dict.fromkeys(x["name"] for x in then))
        yield {"text": f"{m['name']}{_no_eye(m)} {'stopped' if m['stopped_encounter'] else 'taken off the list'}", "on": m["until"], "until": None,
               "note": f"{' and '.join(instead)} started that day" if instead else None, "rows": [m, *then]}


def _treated(conn, e, eye, since):
    rows = conn.execute("SELECT * FROM treatments WHERE patient_id = %s AND removed_at IS NULL AND eye IN (%s, 'NA') AND done_on BETWEEN least(%s, %s::date - %s) AND %s "
                        "AND encounter_id IS DISTINCT FROM %s AND recorded_at < coalesce(%s, 'infinity'::timestamptz) ORDER BY done_on",
                        (e["patient_id"], eye, since, e["day"], LONG_IMPLANT, e["day"], e["encounter_id"], e["signed_at"])).fetchall()
    for t in rows:
        drug = t["drug"] or t["name"]
        how = "given into the eye" if re.search(r"intravitreal|implant", f"{t['name']} {drug}", re.I) else t["name"][:1].lower() + t["name"][1:]
        what = cds.read(drug).ingredients
        days = LONG_IMPLANT if any("fluocinolone" in i for i in what) else STEROID_IN_EYE
        if (t["done_on"] >= since or (e["day"] - t["done_on"]).days <= days) and any("corticosteroid" in cds.DRUGS[i].families for i in what):
            yield {"text": f"{drug} (steroid, {how}{', no eye named' if t['eye'] == 'NA' else ''})", "on": t["done_on"], "until": None, "treatment": t}


def _earlier(conn, e):
    """The signed visits before this one, newest first."""
    return conn.execute(
        "SELECT e.encounter_id, e.date_of_service, f.iop_od, f.iop_os, EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind = 'amendment' AND NOT n.content ? 'glasses' "
        "AND n.created_at < coalesce(%(at)s, 'infinity'::timestamptz)) AS amended FROM encounters e LEFT JOIN clinical_findings f USING (encounter_id) WHERE e.patient_id = %(p)s AND e.encounter_id <> %(e)s "
        "AND e.status IN ('signed', 'billed') AND (e.date_of_service < %(day)s OR e.date_of_service = %(day)s AND e.signed_at < coalesce(%(at)s, now())) ORDER BY e.date_of_service DESC, e.signed_at DESC LIMIT 30",
        {"p": e["patient_id"], "e": e["encounter_id"], "day": e["date_of_service"], "at": e["signed_at"]}).fetchall()


def _up(conn, e, now):
    """{eye: (the visit with its last pressure, the target it is above or None)} for the eyes whose pressure is clearly up."""
    if e["status"] == "cancelled" or all(now.get(k) is None for k in ("iop_od", "iop_os")):
        return {}
    before = _earlier(conn, e)
    last = {eye: next((v for v in before if v["iop_" + eye.lower()] is not None), None) for eye in ("OD", "OS")}
    targets, up = None, {}
    for eye, was in last.items():
        k = "iop_" + eye.lower()
        if was is None or now.get(k) is None:
            continue
        if now[k] >= was[k] and targets is None:
            targets = {x: r["mmhg"] for x, r in pressure.current(conn, e["patient_id"], e["signed_at"]).items()}
        if is_up(now[k], was[k], (targets or {}).get(eye)):
            target = (targets or {}).get(eye)
            up[eye] = was, target if target is not None and now[k] > target else None
    return up


def _list(conn, e):
    return conn.execute(_MEDS, {"p": e["patient_id"], "e": e["encounter_id"], "day": e["day"], "cut": e["signed_at"] or "infinity"}).fetchall()


def since(conn, e, now):
    """[{"eye", "now", "was", "target", "on", "amended", "facts": [{"text", "on", "until", "note"}], "meds": ids of the lines named}] for the eyes whose pressure is clearly up and
    for which the chart holds something since then."""
    up = _up(conn, e, now)
    if not up:
        return []
    # an open visit of yesterday is read today: what was started or stopped since then counts too
    e = {**e, "day": e["date_of_service"] if e["signed_at"] else max(e["date_of_service"], db.today(conn))}
    meds, eyes, used, given, read = _list(conn, e), [], [], [], []
    for eye, (was, target) in up.items():
        day = was["date_of_service"]
        facts = [*_steroids(meds, eye, day), *_stopped(meds, eye, day), *_treated(conn, e, eye, day)]
        if not facts:
            continue
        named = [m for f in facts for m in f.pop("rows", [])]
        given += [f.pop("treatment") for f in facts if "treatment" in f]
        used += named
        read.append(was)
        k = "iop_" + eye.lower()
        eyes.append({"eye": eye, "now": now[k], "was": was[k], "target": target, "on": day, "amended": was["amended"], "facts": sorted(facts, key=lambda f: (f["on"], f["text"])), "meds": {m["med_id"] for m in named}})
    audit.read(conn, "medications", list({m["med_id"]: m for m in used}.values()), "med_id")
    audit.read(conn, "treatments", list({t["treatment_id"]: t for t in given}.values()), "treatment_id")
    audit.read(conn, "encounters", list({v["encounter_id"]: v for v in read}.values()), "encounter_id")
    return eyes
