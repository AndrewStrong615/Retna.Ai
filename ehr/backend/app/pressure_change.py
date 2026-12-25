"""What the chart holds since the last pressure, when today's is clearly higher: "Pred Forte (steroid) prescribed Nov 17", "timolol stopped", a missed
appointment, the plan of last time word for word. Dated facts of that eye only. Never a reason ("because"), never advice, and nothing at all when the
chart has nothing to say: the physician draws the conclusion.

BEFORE REAL USE an eye doctor must confirm the limits below and the wording. They are ours. Where they come from:
- steroid drops usually raise the pressure after 3 to 6 weeks, sooner or later in some: https://eyewiki.aao.org/Steroid-Induced_Glaucoma . So one that was
  running before the last pressure counts too, as long as it was still used then.
- RISE: repeated measurements of one eye differ by 2 to 4 mmHg; 6 is above that.
- nearly half of the patients used their glaucoma drops less than 75% of the time (Okeke 2009): hence the one question to the technician.
"""
import re

from . import audit, cds, drug_labels, pressure

RISE = 6                  # mmHg above that eye's last pressure. Above the target pressure (and not lower than last time) counts as well
STEROID_IN_EYE = 183      # days in which a steroid that was injected or implanted is still named

_KINDS = ("beta blocker drop", "prostaglandin drop", "brimonidine-type drop", "carbonic anhydrase inhibitor drop", "carbonic anhydrase inhibitor tablet", "netarsudil drop")
PRESSURE = frozenset(x for k in _KINDS for x in drug_labels.KINDS[k].split(", ")) | {"omidenepag", "pilocarpine", "echothiophate"}
_NOT_FOR_PRESSURE = re.compile(r"\b(?:lumify|latisse|vuity|qlosi)\b", re.I)      # redness, lashes, reading
_SYSTEMIC = {"prednisone", "methylprednisolone"}


def lowers(name) -> frozenset:
    """The ingredients of this line that lower the pressure."""
    return frozenset() if _NOT_FOR_PRESSURE.search(name) else cds.read(name).ingredients & PRESSURE


def steroid(name) -> frozenset:
    """Its steroids, as drops, ointment or tablets. Creams, inhalers and nose sprays are left out."""
    return frozenset(i for i in cds.read(name).ingredients if i in _SYSTEMIC or cds.DRUGS[i].risks & {"steroid drops"})


def is_up(now, was, target) -> bool:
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
    return bool(cds.read(row["name"]).ingredients & (_SYSTEMIC | {"acetazolamide", "methazolamide"}) or cds._TABLET.search(f"{row['name']} {row['sig'] or ''}"))


def _steroids(meds, eye, since):
    """Each steroid of this eye that was on the list at some time since then. Lines that follow each other without a gap (another frequency, what is left of a line for both eyes) are one."""
    runs = {}
    for m in (m for m in meds if _here(m, eye) and steroid(m["name"])):
        mine = runs.setdefault((steroid(m["name"]), tablet(m)), [])
        if mine and (mine[-1]["until"] is None or m["since"] <= mine[-1]["until"]):
            last = mine[-1]
            last["until"] = None if None in (last["until"], m["until"]) else max(last["until"], m["until"])
            last["rows"].append(m)
        else:
            mine.append({"since": m["since"], "until": m["until"], "rows": [m]})
    for r in (r for mine in runs.values() for r in mine):
        first, last = r["rows"][0], r["rows"][-1]
        if first["source"] == "old system" or r["until"] and r["until"] < since:      # nobody knows since when
            continue
        how = "on the list since" if r["since"] < since else "prescribed" if first["encounter_id"] else "added to the list"
        yield {"text": f"{last['name']} (steroid{' tablet' if tablet(last) else ''}{_no_eye(last)}) {how}", "on": r["since"], "until": r["until"], "rows": r["rows"]}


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
        instead = list(dict.fromkeys(x["name"] for x in mine if x["since"] == m["until"] and not x["until"]))
        yield {"text": f"{m['name']}{_no_eye(m)} {'stopped' if m['stopped_encounter'] else 'taken off the list'}", "on": m["until"], "until": None,
               "note": f"{' and '.join(instead)} started that day" if instead else None, "rows": [m]}


def _treated(conn, e, eye, since):
    rows = conn.execute("SELECT * FROM treatments WHERE patient_id = %s AND removed_at IS NULL AND eye IN (%s, 'NA') AND done_on BETWEEN least(%s, %s::date - %s) AND %s "
                        "AND encounter_id IS DISTINCT FROM %s AND recorded_at < coalesce(%s, 'infinity'::timestamptz) ORDER BY done_on",
                        (e["patient_id"], eye, since, e["date_of_service"], STEROID_IN_EYE, e["date_of_service"], e["encounter_id"], e["signed_at"])).fetchall()
    for t in rows:
        drug = t["drug"] or t["name"]
        if any("corticosteroid" in cds.DRUGS[i].families for i in cds.read(drug).ingredients):
            yield {"text": f"{drug} (steroid, given into the eye{', no eye named' if t['eye'] == 'NA' else ''})", "on": t["done_on"], "until": None, "treatment": t}


def _missed(conn, e, since):
    """Appointments the patient did not come to since then; else a follow-up that came late (the same margin as main.LATE_AFTER)."""
    a = {"p": e["patient_id"], "e": e["encounter_id"], "since": since, "day": e["date_of_service"], "cut": e["signed_at"]}
    rows = conn.execute("SELECT appointment_id, starts_at::date AS day FROM appointments WHERE patient_id = %(p)s AND status = 'no-show' AND starts_at::date > %(since)s AND starts_at::date < %(day)s "
                        "ORDER BY starts_at", a).fetchall()
    if rows:
        audit.read(conn, "appointments", rows, "appointment_id")
        return {"text": "Appointment missed" if len(rows) == 1 else f"{len(rows)} appointments missed, the last", "on": rows[-1]["day"], "until": None}
    late = conn.execute(
        "SELECT r.recall_id, r.due_on FROM recalls r LEFT JOIN encounters o ON o.encounter_id = r.encounter_id WHERE r.patient_id = %(p)s AND r.due_on > %(since)s AND r.encounter_id IS DISTINCT FROM %(e)s "
        "AND r.created_at < coalesce(%(cut)s, 'infinity'::timestamptz) AND r.due_on + least(30, greatest(0, r.due_on - coalesce(o.date_of_service, r.created_at::date)) / 4) < %(day)s "
        "AND (r.status IN ('due', 'scheduled') OR r.done_at >= %(cut)s OR r.fulfilled_by_encounter = %(e)s) "
        # somebody has seen them about that time
        "AND NOT EXISTS (SELECT 1 FROM encounters x WHERE x.patient_id = r.patient_id AND x.encounter_id <> %(e)s AND x.status IN ('signed', 'billed') AND x.date_of_service >= r.due_on - 14 "
        "AND x.date_of_service > %(since)s AND x.date_of_service <= %(day)s) ORDER BY r.due_on LIMIT 1", a).fetchall()
    audit.read(conn, "recalls", late, "recall_id")
    return {"text": "Follow-up was due", "on": late[0]["due_on"], "until": None} if late else None


_IF = re.compile(r"\b(?:if|should|when|once|unless|in case)\b")
_HIGHER = re.compile(r"\b(?:above|over|higher|greater|more than|exceeds?|reach\w*|rises?|rising|goes up|up|increas\w*|elevat\w*|high|spikes?|climbs?|not (?:at|controlled|below|under|better|lower|improved)|uncontrolled|still|remains?|stays?|persist\w*|(?:back )?in the (?:\d0s|twenties|thirties))\b|[>≥]|\b\d{2}\b")


def plan(text):
    """The sentence of a signed plan that says what to do if the pressure is up, word for word, with a correction said right behind it; or None."""
    raw = [s.strip() for s in pressure._SENTENCES.split((text or "").replace("\0", " ")) if s.strip()]
    plain = [pressure._plain(s) for s in raw]
    show = []
    for i, s in enumerate(plain):
        if (m := _IF.search(s)) and pressure._IOP.search(s) and _HIGHER.search(s, m.start()) and "blood pressure" not in s:
            show.append(i)
    if not show:
        return None
    show += [i for i in range(show[0] + 1, len(raw)) if i not in show and (pressure._CORRECTION.search(plain[i]) or i - 1 in show and (pressure._EYE_VALUE.match(plain[i]) or pressure._BEHIND.search(plain[i])))]
    return pressure._cut(" ".join(raw[i] for i in sorted(show)))


def _earlier(conn, e):
    """The signed visits before this one, newest first."""
    return conn.execute(
        "SELECT e.encounter_id, e.date_of_service, f.iop_od, f.iop_os, f.plan_text, EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind = 'amendment' AND NOT n.content ? 'glasses' "
        "AND n.created_at < coalesce(%(at)s, 'infinity'::timestamptz)) AS amended FROM encounters e LEFT JOIN clinical_findings f USING (encounter_id) WHERE e.patient_id = %(p)s AND e.encounter_id <> %(e)s "
        "AND e.status IN ('signed', 'billed') AND (e.date_of_service < %(day)s OR e.date_of_service = %(day)s AND e.signed_at < coalesce(%(at)s, now())) ORDER BY e.date_of_service DESC, e.signed_at DESC LIMIT 30",
        {"p": e["patient_id"], "e": e["encounter_id"], "day": e["date_of_service"], "at": e["signed_at"]}).fetchall()


def _up(conn, e, now):
    """({eye: the visit with its last pressure} for the eyes whose pressure is clearly up, all earlier visits)."""
    if e["status"] == "cancelled" or all(now.get(k) is None for k in ("iop_od", "iop_os")):
        return {}, []
    before = _earlier(conn, e)
    last = {eye: next((v for v in before if v["iop_" + eye.lower()] is not None), None) for eye in ("OD", "OS")}
    targets, up = None, {}
    for eye, was in last.items():
        k = "iop_" + eye.lower()
        if was is None or now.get(k) is None:
            continue
        if now[k] - was[k] < RISE and now[k] >= was[k] and targets is None:
            targets = {x: r["mmhg"] for x, r in pressure.current(conn, e["patient_id"], e["signed_at"]).items()}
        if is_up(now[k], was[k], (targets or {}).get(eye)):
            up[eye] = was
    return up, before


def _list(conn, e):
    return conn.execute(_MEDS, {"p": e["patient_id"], "e": e["encounter_id"], "day": e["date_of_service"], "cut": e["signed_at"] or "infinity"}).fetchall()


def _asked(meds, up) -> list[dict]:
    """The drops against the pressure on the list for an eye that is up: when did the patient last use them?"""
    return [m for m in meds if not m["until"] and lowers(m["name"]) and any(_here(m, eye) for eye in up)]


def ask(conn, e, now) -> list[str]:
    """For the technician, with the numbers as typed: the names of the drops to ask about, or nothing to ask."""
    up, _ = _up(conn, e, now)
    rows = audit.read(conn, "medications", _asked(_list(conn, e), up) if up else [], "med_id")
    return list(dict.fromkeys(m["name"] for m in rows))


def since(conn, e, now, shown=()):
    """For the visit: {"eyes": [{"eyes": ["OD"], "on": day, "amended", "facts": [{"text", "on", "until", "note"}]}], "plan": {"said", "on", "amended"} | None, "ask": names}, as it
    stood when the visit was signed, or None when no pressure is clearly up. `shown`: visits whose reading is in the audit log already."""
    up, before = _up(conn, e, now)
    if not up:
        return None
    meds, eyes, used, given, read = _list(conn, e), [], [], [], list(up.values())
    for eye, was in up.items():
        day = was["date_of_service"]
        facts = [*_steroids(meds, eye, day), *_stopped(meds, eye, day), *_treated(conn, e, eye, day)]
        for f in facts:
            used += f.pop("rows", [])
            given += [f.pop("treatment")] if "treatment" in f else []
        if missed := _missed(conn, e, day):
            facts.append(missed)
        entry = {"on": day, "amended": was["amended"], "facts": sorted(facts, key=lambda f: f["on"])}
        if facts and (twin := next((x for x in eyes if x["on"] == day and x["facts"] == entry["facts"]), None)):
            twin["eyes"].append(eye)
        elif facts:
            eyes.append({"eyes": [eye], **entry})
    said = None
    oldest = min(v["date_of_service"] for v in up.values())
    for v in before:
        if v["date_of_service"] >= oldest and (words := plan(v["plan_text"])):
            said = {"said": words, "on": v["date_of_service"], "amended": v["amended"]}
            read.append(v)
            break
    asked = _asked(meds, up)
    audit.read(conn, "medications", list({m["med_id"]: m for m in used + asked}.values()), "med_id")
    audit.read(conn, "treatments", list({t["treatment_id"]: t for t in given}.values()), "treatment_id")
    audit.read(conn, "encounters", list({v["encounter_id"]: v for v in read if v["encounter_id"] not in shown}.values()), "encounter_id")
    return {"eyes": eyes, "plan": said, "ask": list(dict.fromkeys(m["name"] for m in asked))}
