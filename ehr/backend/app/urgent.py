"""Measurements that must not wait in line, and what to say before dilating drops. No AI: today's numbers, compared with the signed visits before.

THE LIMITS ARE OURS AND AN EYE DOCTOR MUST CONFIRM THEM BEFORE REAL USE. They stand here, in one place, to be changed; where they come from:
- IOP_ABOVE: the College of Optometrists (UK), as quoted by LOCSU's Glaucoma Repeat Measures pathway (July 2025), asks for an urgent referral
  above 35 mmHg and an emergency one from 40; the health service of New South Wales lists above 35 under emergency.
- LINES_LOST: 30 letters (6 lines: the letters must be four times as large) is what the macular degeneration trials call severe vision loss
  (e.g. NCT00121407, NCT00239928). A loss of 3 lines is not used: on a Snellen chart in a clinic the same eye can differ by up to 0.33 logMAR
  from one day to the next (PMC1723918).
- Counting fingers and hand motions as numbers: 1.85 and 2.3 logMAR (Schulze-Bonsel et al. 2006). Light perception and none are only put below them.
Vision so low that no letter is read also counts when there is no earlier vision to compare with: nobody knows yet that it is old.
Known limits of the rule: very short-sighted eyes measured without glasses today and with them last time are marked for nothing (the text says "with
glasses"); a very low pressure, and a rise that stays under the limit, are not marked; nor is vision that got worse in
steps (20/20, 20/70, 20/200), because every visit is compared with the one before.
"""
import math
import re

from . import audit

IOP_ABOVE = 35
LINES_LOST = 6
NO_LETTERS = {"CF": 1.85, "HM": 2.3, "LP": 2.7, "NLP": 3.0}

EYES = {"od": "right eye", "os": "left eye"}
KINDS = ("va_cc", "va_sc")
MEASURED = tuple(f"{k}_{e}" for k in ("iop", *KINDS) for e in EYES)


def _logmar(va: str | None) -> float | None:
    """"20/40 -2" -> 0.30; None when nothing was measured (or not in the form _va stores)."""
    word = (va or "").split(" ")[0]
    m = re.fullmatch(r"20/(\d+)", word)
    return math.log10(int(m[1]) / 20) if m and int(m[1]) else NO_LETTERS.get(word)


def _low(logmar):
    return logmar is not None and logmar >= NO_LETTERS["CF"]


def _vision(f: dict, eye: str, earlier: list[dict]):
    """(field, text, the earlier visit it is compared with) when this eye sees far worse than before, else None."""
    now = {k: _logmar(f.get(f"{k}_{eye}")) for k in KINDS}
    seen = [k for k in KINDS if now[k] is not None]
    if not seen:
        return None
    best = min(seen, key=lambda k: now[k])
    text = f"vision {f[f'{best}_{eye}']} {EYES[eye]}"
    # From the newest visit back, until one settles it: far better then (urgent), or as bad then (known).
    # - With glasses today: compared with the better of the two then, for glasses do not make vision worse. Bad vision then WITHOUT them settles nothing,
    #   unless not even fingers were counted, which glasses do not explain.
    # - Only without glasses today: compared with the same then. If only vision with glasses is on file, it counts where today no letter is read
    #   (leaving them off seldom does that), and it settles whatever was as bad with them.
    for p in earlier:
        cc, sc = (_logmar(p.get(f"{k}_{eye}")) for k in KINDS)
        if cc is None and sc is None:
            continue
        if now["va_cc"] is not None:
            k = "va_sc" if cc is None or (sc is not None and sc < cc) else "va_cc"
            settled = cc is not None or sc >= max(now[best], NO_LETTERS["HM"])
        else:
            k = "va_cc" if sc is None else "va_sc"
            settled = sc is not None or _low(now[best]) or cc >= now[best]
            if not settled:
                continue
        lost = now[best] - (sc if k == "va_sc" else cc)
        if lost >= LINES_LOST / 10 - 1e-9 or (now[best] == NO_LETTERS["NLP"] and lost > 0):
            d, how = p["date_of_service"], "" if k == best else " with glasses" if k == "va_cc" else " without glasses"
            return f"{best}_{eye}", f"{text}, was {p[f'{k}_{eye}']}{how} on {d:%b} {d.day}, {d.year}{' (that note was amended later)' if p.get('amended') else ''}", p
        if settled:
            return None
    if not _low(now[best]):
        return None
    some = any(_logmar(p.get(f"{k}_{eye}")) is not None for p in earlier for k in KINDS)
    return f"{best}_{eye}", f"{text}, no earlier signed vision{' with glasses' if some else ''} to compare", None


def reasons(f: dict | None, earlier: list[dict]) -> list[dict]:
    """[{field, value, text, was}] for one visit's measurements; `earlier`: signed visits before it, newest first."""
    out = []
    for eye in EYES if f else ():
        iop = f.get(f"iop_{eye}")
        if iop is not None and iop > IOP_ABOVE:
            out.append({"field": f"iop_{eye}", "value": str(iop), "text": f"pressure {iop} {EYES[eye]}", "was": None})
        v = _vision(f, eye, earlier)
        if v:
            out.append({"field": v[0], "value": f[v[0]], "text": v[1], "was": v[2]})
    return out


# What a physician has noted is kept as "iop_od=58" / "va_od=HM": per eye, however the vision was measured.
def _what(field):
    return field if field.startswith("iop") else "va" + field[-3:]


def _keys(found):
    return sorted(f"{_what(r['field'])}={r['value']}" for r in found)


def _known(noted, found) -> bool:
    """Everything here was noted already, or is better than what was noted."""
    size = lambda field, value: float(value) if field.startswith("iop") else _logmar(value)   # noqa: E731
    old = dict(x.split("=", 1) for x in noted or ())
    return all((w := _what(r["field"])) in old and size(w, r["value"]) <= size(w, old[w]) for r in found)


def _earlier(conn, visits):
    """Per visit the measurements of the signed visits before it, newest first (as main.context compares them)."""
    rows = conn.execute(
        "SELECT v.encounter_id AS visit, p.* FROM encounters v CROSS JOIN LATERAL ("
        f"SELECT e.encounter_id, e.date_of_service, e.signed_at, EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind = 'amendment' AND NOT n.content ? 'glasses') AS amended, {', '.join('f.' + k for k in MEASURED)} FROM encounters e "
        "JOIN clinical_findings f USING (encounter_id, clinic_id) WHERE e.patient_id = v.patient_id AND e.encounter_id <> v.encounter_id "
        "AND e.status IN ('signed', 'billed') AND (e.date_of_service < v.date_of_service OR (e.date_of_service = v.date_of_service AND e.signed_at < now())) "
        "AND num_nonnulls(f.va_sc_od, f.va_sc_os, f.va_cc_od, f.va_cc_os) > 0 ORDER BY e.date_of_service DESC, e.signed_at DESC LIMIT 8) p "
        "WHERE v.encounter_id = ANY(%s) ORDER BY p.date_of_service DESC, p.signed_at DESC", (visits,)).fetchall()
    out = {}
    for r in rows:
        out.setdefault(r["visit"], []).append(r)
    return out


def _judge(conn, encounter_id, f, earlier, own=True):
    found = reasons(f, earlier)
    # the values stand in the text: whoever reads it has seen this visit's measurements, and those of the visit it is compared with
    shown = [{"encounter_id": encounter_id, **{k: f.get(k) for k in MEASURED}}] if found and own else []
    audit.read(conn, "clinical_findings", shown + [{k: p[k] for k in ("encounter_id", *MEASURED)} for p in (r.pop("was") for r in found) if p], "encounter_id")
    return found


def mark(conn, rows: list[dict], own=True) -> list[dict]:
    """Each open visit gets `urgent`: None, or {reasons, first, noted_by, noted_at}. first: it goes before everybody else, which ends when a
    physician has noted these values or worse ones (POST /encounters/{id}/urgent-noted). Shown on lists and on the visit itself.
    own=False: the caller shows (and logs) this visit's measurements itself."""
    ids = [e["encounter_id"] for e in rows if e["status"] in ("queued", "in-progress")]
    found = {f["encounter_id"]: f for f in conn.execute(
        f"SELECT f.encounter_id, {', '.join('f.' + k for k in MEASURED)}, u.full_name AS noted_by FROM clinical_findings f JOIN encounters e USING (encounter_id, clinic_id) "
        "LEFT JOIN users u ON u.user_id = e.urgent_noted_by WHERE f.encounter_id = ANY(%s)", (ids,)).fetchall()} if ids else {}
    earlier = _earlier(conn, list(found)) if found else {}
    out = []
    for e in rows:
        f, why = found.get(e["encounter_id"]), []
        if f:
            why = _judge(conn, e["encounter_id"], f, earlier.get(e["encounter_id"], []), own)
        noted = _known(e["urgent_noted"], why)
        out.append({**e, "urgent": {"reasons": why, "first": not noted, "noted_by": f["noted_by"] if noted else None,
                                    "noted_at": e["urgent_noted_at"] if noted else None} if why else None})
    return out


def typed(conn, encounter_id, values: dict) -> list[dict]:
    """The same judgement for values that are typed and not saved yet, together with what is on file."""
    f = conn.execute("SELECT * FROM clinical_findings WHERE encounter_id = %s", (encounter_id,)).fetchone() or {}
    return _judge(conn, encounter_id, {k: values.get(k, f.get(k)) for k in MEASURED}, _earlier(conn, [encounter_id]).get(encounter_id, []))


def saved(conn, encounter_id) -> list[dict]:
    """After a save (the visit is locked): what is urgent now. What is no longer urgent is no longer noted either, so that it is news if it returns."""
    found = typed(conn, encounter_id, {})
    now = [_what(r["field"]) for r in found]
    conn.execute("WITH k AS (SELECT array_agg(x) AS left_over FROM encounters e, unnest(e.urgent_noted) x WHERE e.encounter_id = %(e)s AND split_part(x, '=', 1) = ANY(%(now)s)) "
                 "UPDATE encounters e SET urgent_noted = k.left_over, urgent_noted_by = CASE WHEN k.left_over IS NOT NULL THEN urgent_noted_by END, "
                 "urgent_noted_at = CASE WHEN k.left_over IS NOT NULL THEN urgent_noted_at END FROM k "
                 "WHERE e.encounter_id = %(e)s AND e.urgent_noted IS NOT NULL AND e.urgent_noted IS DISTINCT FROM k.left_over", {"e": encounter_id, "now": now})
    return found


def note(conn, user, encounter_id, seen: list[str]) -> bool:
    """A physician has seen these reasons (their texts, as shown). False: they are not the ones on file any more."""
    e = conn.execute("SELECT * FROM encounters WHERE encounter_id = %s FOR UPDATE", (encounter_id,)).fetchone()   # put_findings locks the same row
    u = mark(conn, [e])[0]["urgent"]
    if not u or sorted(r["text"] for r in u["reasons"]) != sorted(seen):
        return False
    if not u["first"]:   # pressed twice, or on an old page: the first name and time stay
        return True
    conn.execute("UPDATE encounters SET urgent_noted = %s, urgent_noted_by = %s, urgent_noted_at = now() WHERE encounter_id = %s",
                 (_keys(u["reasons"]), user["sub"], encounter_id))
    return True


# ---------- before dilating drops ----------

# Said, never refused: the technician asks the physician. One line too many costs a question, so words count beside the codes.
_NARROW_CODES = ("H40.03", "H40.06", "H40.2")
_NARROW = re.compile(r"\bnarr?r?ow\w*\W+(?:\w+\W+){0,3}ang(?:le|el)|\bangles?\W+(?:\w+\W+){0,3}(?:narrow|clos(?:ure|ed|ing)\b|occlud)|\bang(?:le|el)[\s-]*clos|\bclosed\W+angle|"
                     r"\bacute[\s-]+angle|\b(?:shallow|slit|crowded)[\s-]+(?:like\s+)?angles?\b|\bangles?[\s-]+at risk|closure of the angle|\boccludable|plateau iris|pupil\w* block|"
                     r"\b(?:narrow|shallow)\W+(?:\w+\W+)?(?:(?:anterior )?chamber|AC\b|A/C)|\b(?:AC|A/C|anterior chamber)\W+(?:is )?shallow|iris bomb|\b(?:do not|don.?t|never) dilate|\b(?:van herick|shaffer)\W+(?:grade\W+)?[012]\b|acute glaucoma\b|acute attack of glaucoma|glaucoma attack|"
                     r"\b[ACPS]{0,2}ACG\b|(?-i:\bPACS\b(?! image)|\bPACD\b|\bAPAC\b|\bC?NAGS?\b|\bPAC\b(?!\W*(?:\w+\W+)?prem))", re.I)
_OPEN = re.compile(r"\b(?:not|no|non|without)\b(?:[ \t]+|-)(?:narrow\w*|occlud\w+|angle[\s-]?closure)(?:\W+angles?)?|\bangle of (?:the )?(?:mandible|jaw)|\bmandibular angle|\bpremature complexes, PAC", re.I)
_DROPS = re.compile(r"trop[aeio]c+[aio]m[ai]de?|tropic-?amide|tropicacyl|m[iy]d(?:r[iy]|fr|com)|altafrin|phenylephed|neofrin|ocu-?phrin|omidria|(?:ph|f)en[yi]l[\s-]?\w*(?:ph?e?|f)rin|neo-?\s?syneph|cyclopent|cyclopleg|"
                    r"pentolat|pentolair|c[iy]clog[iye]l|cyclomydril|homatrop|homotrop|atropin|belladon|hyoscine|paremyd|hydroxyam[ph]*f?et|scop[oa]lam|d[iy]a?l[ai]t(?:ing|ion|ation|ed?\b)|"
                    r"pupil\w* drops?|(?:eye|ophthalmic)[ -]?(?:drops?|gtts?)|benzalkonium|\bBAK\b|preservative", re.I)


def before_drops(allergies: list[dict], problems: list[dict]) -> list[str]:
    said = lambda x: x.rstrip(". ")   # noqa: E731
    return ([f"Problem list: {said(p['description'])}" for p in problems if (p.get("code") or "").startswith(_NARROW_CODES) or _NARROW.search(_OPEN.sub(" ", p.get("description") or ""))]
            + [f"Allergy to {said(a['substance'])}" for a in allergies if _DROPS.search(a["substance"])])
