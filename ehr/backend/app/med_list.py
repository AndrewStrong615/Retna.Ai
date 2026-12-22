"""The patient's medication list, kept right by a signed visit.

changes() compares the prescriptions of a note with the list: the same drug with new directions, strength or eye REPLACES the
line on the list (the old one stays as history), so "timolol twice a day" never stands beside, or hides behind, "timolol once a
day". What the note does not say (a strength, an eye, directions in "continue latanoprost") is kept from the list.
stops() finds what the plan's words may stop. Words cannot prove an instruction stood ("stop timolol if it stings"), so it only
asks: the physician answers in the signing dialog (POST /encounters/{id}/medication-list), and what nobody answered becomes a task.
Both are pure functions, used by the preview and by /sign alike, so the dialog shows exactly what signing does.
"""
import re

from . import cds
from . import scribe_review as sr

# Words that do not make it another drug: salts, and the plain word for an eye drop. "Ointment", "gel", "XE" do.
_FILLER = {"ophthalmic", "ophth", "solution", "suspension", "soln", "susp", "drop", "drops", "eye", "eyedrops", "gtt", "gtts", "generic", "pf", "p", "preservative",
           "free", "maleate", "acetate", "hydrochloride", "hcl", "tartrate", "sodium", "etabonate", "tromethamine", "and", "the"}
_VAGUE = {"as", "directed", "not", "stated", "continue", "continued", "continuing", "unchanged", "same", "before", "current", "no", "change", "prescribed",
          "directions", "dose", "regimen", "at", "drop", "drops", "in", "to", "the", "each", "both", "eye", "eyes", "right", "left", "od", "os", "ou", "instill", "use", "take", "per", "and", "of", "a", "day"}


def _clean(name: str) -> str:
    return " ".join(w for w in re.findall(r"[a-z0-9']+", sr.CONC.sub(" ", name.lower())) if w not in _FILLER and not re.fullmatch(r"[\d.]+", w))


def drug(name: str) -> frozenset:
    """What the drug is, whatever it is called: "Xalatan", "latanoprost 0.005%" and "Latanoprost drops" are one."""
    n = _clean(name)
    for brand, generic in cds.BRANDS.items():
        n = re.sub(rf"\b{re.escape(brand)}\b", generic, n)
    return frozenset(n.split()) or frozenset([name.lower().strip()])


def _directions(sig: str | None):
    """(the frequency, drops and course it names, every other word that says something)."""
    s = sig or ""
    return sr.sig_tokens(s), frozenset(w for w in re.findall(r"[a-z0-9]+", sr.FREQ.sub(" ", s.lower())) if w not in _VAGUE)


def _same_directions(old: str | None, new: str | None) -> bool:
    (ot, ow), (nt, nw) = _directions(old), _directions(new)
    if not nt and not nw:
        return True                                              # "continue latanoprost" says nothing new
    return ow == nw and ot ^ nt <= {"1drop"}


def _same(row: dict, m) -> bool:
    a, b = sr.concentrations(row["name"]), sr.concentrations(m.name)
    return _same_directions(row["sig"], m.sig) and not (a and b and a != b)


def label(m) -> str:
    g = m.get if isinstance(m, dict) else lambda k: getattr(m, k)
    return " ".join(x for x in (g("name"), g("eye"), g("sig")) if x and x != "NA")


def _line(row: dict, m, eye: str) -> dict:
    """The new line on the list: as signed; a strength or directions the note leaves out are the list's."""
    toks, words = _directions(m.sig)
    return {"name": m.name if sr.concentrations(m.name) or not sr.concentrations(row["name"]) else row["name"], "eye": eye,
            "sig": m.sig if toks or words or not row["sig"] else row["sig"]}


def changes(active: list[dict], meds: list) -> list[dict]:
    """What signing these prescriptions does to the list, in order. Each: {"do": "add" | "replace" | "eye" | "ask", "line": the new line,
    "old": the lines it replaces, "other": a line that goes on for the other eye, or None}. A drug that simply continues is not listed.
    "eye": the list did not say which eye, now it does (nothing new for the pharmacy)."""
    rows, out, fresh, covered = [dict(r) for r in active], [], [], {}
    for m in meds:
        if any(drug(f["name"]) == drug(m.name) and f["eye"] == m.eye and _same(f, m) for f in fresh):
            continue                                             # the same prescription twice in one note
        mine = [r for r in rows if drug(r["name"]) == drug(m.name) and not (sr.routes(r["name"]) and sr.routes(m.name) and not sr.routes(r["name"]) & sr.routes(m.name))]
        eye = m.eye
        if eye == "NA" and len({r["eye"] for r in mine}) == 1:
            eye = mine[0]["eye"]                                 # the note names no eye: the list does
        exact = [r for r in mine if r["eye"] == eye]
        if any(_same(r, m) for r in exact):
            continue
        both = [r for r in mine if r["eye"] == "OU"] if eye in ("OD", "OS") and not exact else []
        if both and any(_same(r, m) for r in both):              # the list says both eyes, the note only this one
            covered.setdefault(both[0]["med_id"], (both[0], m, set()))[2].add(eye)
            continue
        single = [r for r in mine if r["eye"] in ("OD", "OS")] if eye == "OU" else []
        none = [r for r in mine if r["eye"] == "NA"] if eye != "NA" and not exact else []
        old = [r for r in exact + both + single + none]
        if eye == "NA" and not exact:
            old = []                                             # several eyes on the list, none in the note: not ours to guess
        if not old:
            line = {"name": m.name, "eye": eye, "sig": m.sig}
            out.append({"do": "add", "line": line, "old": [], "other": None})
            fresh.append(line)
            continue
        line = _line(old[0], m, eye)
        other = {**both[0], "eye": "OS" if eye == "OD" else "OD", "split_from": both[0]["med_id"]} if both else None
        filled = not exact and not both and not single and all(_same(r, m) and not r.get("encounter_id") for r in none)   # typed at intake: no prescription of ours
        for c in out:
            if any(c["other"] is r for r in old):
                c["other"] = None                                # the other eye got its own new line right after
        out.append({"do": "eye" if filled else "replace", "line": line, "old": old, "other": other})
        rows = [r for r in rows if r not in old] + ([other] if other else [])
        fresh.append(line)
    out += [{"do": "ask", "line": {"name": m.name, "eye": next(iter(eyes)), "sig": m.sig}, "old": [r], "other": None}
            for r, m, eyes in covered.values() if len(eyes) == 1 and r in rows]
    return out


_STOP = r"(?:stop(?:s|ped|ping)?|discontinu\w*|d/?c(?:'?d)?|hold(?:ing)?|held|quit|taper(?:ed|ing)? off|wean(?:ed)? off|(?:come|came|coming|go|get|take \w+|taken) off|off(?: of)?|" \
        r"no longer(?: \w+)?|finish(?:ed)?|instead of|in place of|rather than|cease|avoid|drop(?= the))"
_AFTER = r"(?:(?:is|was|has been|should be|to be|can be|will be|be|now|both)\s+)*(?:stopped|discontinued|on hold|held|d/?c'?d|finished|no longer)"
_SWAP = re.compile(r"\b(?:switch\w*|chang\w*|replac\w*|swap\w*|substitut\w*|transition\w*|convert\w*)\b", re.I)
_KEEP = re.compile(rf"\b(?:don'?t|do not|never|not|without|cannot|can'?t|no need to)\s+(?:\w+\s+){{0,2}}{_STOP}\b", re.I)
_ALL = re.compile(rf"\b{_STOP}\b[^.;\n]*\b(?:drops|medications?|meds|drugs|both|all|everything)\b", re.I)
_SENTENCE = re.compile(r"[;\n]|\.(?!\d)")


def _names(row: dict) -> re.Pattern:
    key, own = drug(row["name"]), _clean(row["name"])
    names = {own, *(b for b in cds.BRANDS if drug(b) == key), *(g for g in cds.BRANDS.values() if frozenset(_clean(g).split()) == key)}
    if len(key) == 1:
        names |= key
    return re.compile(r"(?<![\w/-])(?:" + "|".join(r"[\s/-]+(?:and\s+)?".join(map(re.escape, n.split())) for n in sorted(names, key=len, reverse=True) if n) + r")(?!\w|[/-][a-z])", re.I)


def stops(active: list[dict], text: str | None, meds: list = ()) -> list[dict]:
    """Lines of the list the plan may stop: [{"row", "quote", "eye"}]. eye: the one eye the sentence names when the line is for both, else None
    (the whole line). Asks too often rather than too seldom; a drug the note prescribes is not asked about (changes() has it)."""
    out, given = [], {drug(m.name) for m in meds}
    rows = [(r, _names(r)) for r in active]
    for sentence in _SENTENCE.split(text or ""):
        s = _KEEP.sub(" ", sentence)                             # "don't stop the latanoprost"
        if not re.search(rf"\b{_STOP}\b|{_AFTER}", s, re.I) and not _SWAP.search(s):
            continue
        named = [(r, rx) for r, rx in rows if rx.search(s)]
        hit = []
        for r, rx in named:
            n = f"(?:{rx.pattern})"
            swap = _SWAP.search(s) and re.search(rf"{_SWAP.pattern}.*?{n}.*?\b(?:to|with|for|by)\b", s, re.I)
            if swap:                                             # "change timolol to twice a day" stops nothing; "... to Cosopt" does
                after = re.split(r"\b(?:to|with|for|by)\b", s[swap.start():], maxsplit=1, flags=re.I)[-1]
                swap = not (_directions(after)[0] or sr.concentrations(after)) or any(x.search(after) for q, x in rows if q is not r) \
                    or any(re.search(rf"\b{re.escape(w)}\b", after, re.I) for b, g in cds.BRANDS.items() if drug(b) != drug(r["name"]) for w in (b, *g.split()))
            if swap or re.search(rf"\b{_STOP}\b.*?{n}|{n}.*?\b{_AFTER}\b", s, re.I):
                hit.append(r)
        if not named and _ALL.search(s):                         # "stop all drops"
            hit = [r for r, _ in rows]
        eyes = sr.sides(s)
        for r in hit:
            if drug(r["name"]) in given or any(x["row"]["med_id"] == r["med_id"] for x in out) or len(eyes) == 1 and r["eye"] in ("OD", "OS") and r["eye"] not in eyes:
                continue
            out.append({"row": r, "quote": " ".join(sentence.split())[:300], "eye": next(iter(eyes)) if len(eyes) == 1 and r["eye"] == "OU" else None})
    return out


def questions(active: list[dict], changed: list[dict], text: str | None, meds: list) -> list[dict]:
    """What the physician is asked about the list before signing: {"row", "quote", "eye"} (yes = that eye, or the whole line, is stopped)."""
    gone = {o["med_id"] for c in changed if c["do"] != "ask" for o in c["old"]}
    return [q for q in stops(active, text, meds) if q["row"]["med_id"] not in gone] + \
        [{"row": c["old"][0], "quote": f"The note has it for the {'right' if c['line']['eye'] == 'OD' else 'left'} eye only, the list for both.",
          "eye": "OS" if c["line"]["eye"] == "OD" else "OD"} for c in changed if c["do"] == "ask"]


def _insert(conn, pid, eid, line, erx_status, source):
    return conn.execute("INSERT INTO medications (clinic_id, patient_id, encounter_id, name, eye, sig, erx_status, source) "
                        "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s) RETURNING *",
                        (pid, eid, line["name"], line["eye"], line["sig"], erx_status, source)).fetchone()


def stop(conn, user, med_id, reason, encounter=None, replaced_by=None):
    """Take one line off the list; it stays as history. Its prescription still waiting to be called in must not go out.
    Returns the line, with "unsent": True if nobody had sent that prescription yet; None if it is not on the list any more."""
    m = conn.execute("UPDATE medications SET status = 'stopped', stopped_at = now(), stopped_by = %s, stopped_reason = %s, stopped_encounter = %s, "
                     "replaced_by = %s WHERE med_id = %s AND status = 'active' RETURNING *", (user["sub"], reason, encounter, replaced_by, med_id)).fetchone()
    if not m or not m["encounter_id"]:
        return m and {**m, "unsent": False}
    where = "WHERE patient_id = %s AND encounter_id = %s AND kind = 'rx' AND status = 'open' AND title LIKE 'Prescription not sent%%' AND right(title, length(%s)) = %s "
    mine = (m["patient_id"], m["encounter_id"], label(m), label(m))
    # never put on hold = nobody has called it in; on hold (it has a date) = it may be at the pharmacy already
    unsent = conn.execute("UPDATE tasks SET status = 'cancelled', done_at = now(), done_by = %s, resolution = %s " + where + "AND due_on IS NULL RETURNING 1",
                          (user["sub"], f"not needed any more: {reason}"[:500], *mine)).fetchall()
    conn.execute("UPDATE tasks SET detail = concat_ws(E'\n', detail, concat(current_date, ' NO LONGER WANTED (', %s::text, '): do not send it; if the pharmacy has it, cancel it there.')) "
                 + where, (reason, *mine))
    return {**m, "unsent": bool(unsent)}


def apply(conn, user, pid, eid, plan: list[dict], answers: list[tuple], send, task):
    """Write what /sign decided. plan: changes(). answers: [(row, eye)] the physician said is stopped. send(line) -> erx_status.
    task(kind, title, eye, role, detail) makes a task of this visit."""
    def add(line, status, was=()):
        new = _insert(conn, pid, eid, line, status, "signed visit")
        if status in ("not-sent", "failed"):
            task("rx", "Prescription not sent electronically: " + ("(sending failed) " if status == "failed" else "") + label(line), line["eye"], "technician",
                 (f"CHANGED, it replaces: {'; '.join(label(o) for o in was)}. Ask the pharmacy to cancel the old one.\n" if was else "") +
                 "Electronic prescribing is not live. Print it for the physician's signature or call it in "
                 "under the physician's authority; close with the pharmacy and how it was sent.")
        return new["med_id"]

    for c in plan:
        if c["do"] == "ask":
            continue
        new = add(c["line"], "n/a" if c["do"] == "eye" else send(c["line"]), c["old"])
        why = "directions changed at a signed visit" if c["do"] == "replace" else "eye recorded at a signed visit"
        # a line this same signing split off is known on the screen by the id of the line it came from: "now" is its own
        gone = [stop(conn, user, o.get("now") or o["med_id"], why, eid, new) for o in c["old"]]
        if c["other"]:   # goes on as before; its prescription still has to go out if the one for both eyes never did
            c["other"]["now"] = add(c["other"], "not-sent" if any(g and g["unsent"] for g in gone) else "n/a")
    for row, eye in answers:
        m = stop(conn, user, row["med_id"], "stopped at a signed visit", eid)
        if not m:
            continue
        if eye:
            add({**m, "eye": "OS" if eye == "OD" else "OD"}, "not-sent" if m["unsent"] else "n/a")
        if m["source"] == "signed visit" and not m["unsent"]:    # one that never went out needs no call
            task("rx", f"Tell the pharmacy it is stopped: {m['name']}" + (f" {eye}" if eye else ""), eye or m["eye"], "technician",
                 f"The physician stopped it at a signed visit ({label(m)}{', now only the other eye' if eye else ''}). Refills left at the pharmacy would still be handed out: "
                 "cancel them; close with the pharmacy, or say that none were left.")
