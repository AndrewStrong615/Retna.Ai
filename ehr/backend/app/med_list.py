"""The patient's medication list, kept right by a signed visit.

Words cannot prove that two lines are one drug, or that an instruction to stop stood. So signing does by itself only what is certain:
changes(): a prescription that says nothing new changes nothing; new directions for the ONE line of the same drug, form and eye replace it
(the old line stays as history); every other prescription is added as signed. It never drops one, and never takes a line off on a guess.
questions(): older lines a new prescription may replace (another brand, form or strength, one eye of two, a combination), and lines the plan
may stop. The physician answers in the signing dialog (POST /encounters/{id}/medication-list); what nobody answered becomes a task.
Pure functions, used by the preview and by /sign alike, so the dialog shows exactly what signing does.
"""
import re

from . import cds
from . import scribe_review as sr

# Words that do not make it another product: salts and plain words for an eye drop.
_FILLER = {"ophthalmic", "ophth", "solution", "suspension", "soln", "susp", "drop", "drops", "eye", "eyedrops", "gtt", "gtts", "generic", "maleate", "acetate",
           "hydrochloride", "hcl", "tartrate", "sodium", "etabonate", "tromethamine", "and", "the", "mg", "mcg", "ml", "percent", "unit", "units"}
# Words for a form: another product, but the same drug.
_FORM = {"ointment", "oint", "gel", "xe", "er", "xr", "sr", "la", "tablet", "tablets", "tab", "tabs", "capsule", "capsules", "cap", "caps", "pill", "pills", "oral", "po", "cream",
         "inhaler", "spray", "injection", "pf", "p", "preservative", "free", "forte", "mild", "emulsion", "liquid", "extended", "release", "sm", "ls", "z", "day"}
# Brand and generic are the same product: one may replace the other in the list without a question. cds.BRANDS is wider (made for allergies:
# Vyzulta contains latanoprost and is not latanoprost), so it only says which drugs are RELATED.
_SAME_PRODUCT = {"diamox", "neptazane", "trusopt", "azopt", "cosopt", "simbrinza", "timoptic", "combigan", "vigamox", "ocuflox", "ciloxan", "besivance", "xalatan",
                 "rhopressa", "pred forte", "durezol", "tobradex", "polytrim", "rocklatan", "maxitrol", "zylet", "xiidra"}
_RELATED = {**cds.BRANDS, "pred mild": "prednisolone", "omnipred": "prednisolone", "iyuzeh": "latanoprost", "xelpros": "latanoprost", "zioptan": "tafluprost", "alrex": "loteprednol",
            "inveltys": "loteprednol", "eysuvis": "loteprednol", "fml": "fluorometholone", "flarex": "fluorometholone", "maxidex": "dexamethasone", "tobrex": "tobramycin",
            "acular": "ketorolac", "acuvail": "ketorolac", "prolensa": "bromfenac", "bromday": "bromfenac", "ilevro": "nepafenac", "nevanac": "nepafenac"}
_VAGUE = {"as", "directed", "not", "stated", "continue", "continued", "continuing", "unchanged", "same", "before", "current", "no", "change", "prescribed",
          "directions", "dose", "regimen", "at", "drop", "drops", "in", "to", "the", "each", "both", "eye", "eyes", "right", "left", "od", "os", "ou", "instill", "use", "take", "per", "and", "of", "a", "day"}


def _words(name: str, brands: dict) -> frozenset:
    n = " ".join(re.findall(r"[a-z0-9.']+", name.lower()))
    for brand in sorted(brands, key=len, reverse=True):
        n = re.sub(rf"\b{re.escape(brand)}\b", brands[brand], n)
    return frozenset(w for w in re.findall(r"[a-z0-9']+", re.sub(r"\b\d+(?:\.\d+)?(?:mg|mcg|ml)?\b|(?<!\w)\.\d+", " ", n)) if w not in _FILLER)


def product(name: str) -> frozenset:
    """Drug and form, whatever it is called: "Xalatan", "latanoprost 0.005%" and "Latanoprost drops" are one; an ointment is another."""
    return _words(name, {b: g for b, g in cds.BRANDS.items() if b in _SAME_PRODUCT}) or frozenset([name.lower().strip()])


def drugs(name: str) -> frozenset:
    """What it contains, forms left out: enough to ask about, never enough to act on."""
    return _words(name, _RELATED) - _FORM or frozenset([name.lower().strip()])


def _numbers(text: str | None) -> set[float]:
    return {float(x) for x in re.findall(r"(?<![\w.])(?:\d+(?:\.\d+)?|\.\d+)(?=\s*%|\s*[a-z]|\W|$)", (text or "").lower())}


def _directions(sig: str | None):
    """(the frequency, drops and course it names, every other word that says something)."""
    s = sig or ""
    return sr.sig_tokens(s), frozenset(w for w in re.findall(r"[a-z0-9]+", sr.FREQ.sub(" ", s.lower())) if w not in _VAGUE)


def _get(m, k):
    return m.get(k) if isinstance(m, dict) else getattr(m, k)


def _kind(m) -> str | None:
    """"eye" or "body" (a tablet, an inhaler): cyclosporine 100 mg is not Restasis."""
    text = f"{_get(m, 'name')} {_get(m, 'sig') or ''}".lower()
    if _get(m, "eye") != "NA":
        return "eye"
    if re.search(r"(?:\b|\d)(?:mg(?!\s*/\s*ml)|mcg)\b|\b(?:oral\w*|po|by mouth|tab(?:let)?s?|cap(?:sule)?s?|pills?|inhaler|puffs?|injection)\b", text):
        return "body"
    return "eye" if re.search(r"%|\b(?:drops?|gtts?|ophth\w*|eye\w*)\b", text) else None


def _elsewhere(a, b) -> bool:
    return None not in (_kind(a), _kind(b)) and _kind(a) != _kind(b)


def _nothing_new(row, m) -> bool:
    """The prescription says nothing the line does not say (its eye is compared by the caller)."""
    (ot, ow), (nt, nw) = _directions(_get(row, "sig")), _directions(_get(m, "sig"))
    if product(_get(row, "name")) != product(_get(m, "name")) or _elsewhere(row, m) or not _numbers(_get(m, "name")) <= _numbers(_get(row, "name")):
        return False
    if not nt and not nw:
        return True                                              # "continue latanoprost"
    if _kind(row) == "body" and _kind(m) is None:
        return False                                             # a tablet on the list, a drop without its eye in the note?
    return ow == nw and ot ^ nt <= {"1drop"}


def label(m) -> str:
    return " ".join(x for x in (_get(m, "name"), _get(m, "eye"), _get(m, "sig")) if x and x != "NA")


def _line(m, row=None) -> dict:
    """The line as signed. Only a strength the note leaves out altogether is taken from the line it replaces."""
    keep = row and not _numbers(m.name) and not any(re.search(r"\d", w) for w in _directions(m.sig)[1])
    return {"name": row["name"] if keep else m.name, "eye": m.eye, "sig": m.sig}


def _same_eye(a: str, b: str) -> bool:
    return {a, b} != {"OD", "OS"}


def changes(active: list[dict], meds: list) -> list[dict]:
    """What signing does with these prescriptions, in order: [{"line": the new line, "old": the line it replaces or None}].
    A prescription that continues a line as it is, is not in it. See continued()."""
    kept, out = continued(active, meds), []
    for i, m in enumerate(meds):
        if i in kept or any(c["line"]["eye"] == m.eye and product(c["line"]["name"]) == product(m.name) and _numbers(c["line"]["name"]) == _numbers(m.name)
                            and _directions(c["line"]["sig"]) == _directions(m.sig) for c in out):
            continue                                             # as before, or the same prescription twice in one note
        rows = [r for r in active if drugs(r["name"]) & drugs(m.name)]
        alone = len(rows) == 1 and sum(bool(drugs(x.name) & drugs(m.name)) for x in meds) == 1   # a taper, two strengths, a combination: asked
        sure = alone and rows[0]["eye"] == m.eye and product(rows[0]["name"]) == product(m.name) and _kind(rows[0]) == _kind(m)
        out.append({"line": _line(m, rows[0] if sure else None), "old": rows[0] if sure else None})
    return out


def continued(active: list[dict], meds: list) -> dict[int, list[dict]]:
    """Prescriptions (by position) that say nothing new, with the lines they continue."""
    out = {}
    for i, m in enumerate(meds):
        same = [r for r in active if _nothing_new(r, m)]
        by_eye = {r["eye"]: r for r in same}
        related = [r for r in active if drugs(r["name"]) & drugs(m.name)]
        if m.eye in by_eye:
            out[i] = [by_eye[m.eye]]
        elif m.eye == "NA" and len(same) == 1 == len(related):
            out[i] = same                                        # the note names no eye, the list does
        elif m.eye == "OU" and {"OD", "OS"} <= set(by_eye):
            out[i] = [by_eye["OD"], by_eye["OS"]]
        elif m.eye in ("OD", "OS") and "OU" in by_eye and any({x.eye, m.eye} == {"OD", "OS"} and _nothing_new(by_eye["OU"], x) for x in meds):
            out[i] = [by_eye["OU"]]                              # both eyes, written as two lines
    return out


_STOP = r"(?:stop(?:s|ped|ping)?|discontinu\w*|d/?c(?:'?d)?|hold(?:ing)?|held|quit|cease\w*|paus\w+|suspend\w*|with(?:hold|held|draw|drawn)\w*|remov\w+|avoid|taper\w* off|wean\w* off|" \
        r"off|no longer|no more|finish(?:ed)?|instead of|in place of|in lieu of|rather than|drop(?= (?:the|her|his)\b))"
_KEEP = r"(?:continu\w*|keep\w*|start\w*|begin\w*|add(?:ed|ing)?|resum\w*|restart\w*|maintain\w*|refill\w*|renew\w*|stay\w*|remain\w*|increas\w*|decreas\w*|reduc\w*)"
_SWAP = r"(?:switch\w*|chang\w*|replac\w*|swap\w*|substitut\w*|transition\w*|convert\w*|cut)"
_VERB = re.compile(rf"\b(?:(?P<stop>{_STOP})|(?P<keep>{_KEEP})|(?P<swap>{_SWAP}))(?!\w)", re.I)
_NEVER = re.compile(rf"\b(?:don'?t|do not|never|not to|not|cannot|can'?t|no need to|should not|without)\s+(?:(?:to|yet|just|abruptly|suddenly|ever)\s+)*{_STOP}(?!\w)", re.I)
_ALONE = re.compile(r"\s*(?:$|[,:.)(-]|(?:it|this|that|them|these|both|now|today|after|on|in|until|if|for|because|by|at|when|as|due|and|or|since|last|yesterday|tomorrow|altogether|completely)\b)", re.I)
_IT = re.compile(rf"\b{_STOP}\s*(?:$|[,:]|(?:it|this|that|them|these|both(?! eyes?))\b)", re.I)
_ALL = re.compile(rf"\b{_STOP}\b[^\n]*?\b(?:all|everything|every (?:drop|med\w*|drug))\b|\b{_STOP}\s+(?:(?:the|her|his|their|both|these|those|\w+ing)\s+)*(?:drops|medications?|meds|drugs)\b", re.I)
_EXCEPT = re.compile(r"\b(?:except|but|other than|apart from|besides|aside from)\b", re.I)
_TO = re.compile(r"\b(?:to|with|for|by|over)\b", re.I)
_SENTENCE = re.compile(r"[;\n]|\.(?!\d)")


def _pattern(names) -> re.Pattern:
    return re.compile(r"(?<![\w/-])(?:" + "|".join(r"[\s/-]+(?:and\s+)?".join(map(re.escape, n.split())) for n in sorted(names, key=len, reverse=True) if n) + r")(?!\w|[/-][a-z])", re.I)


def _spoken(row: dict) -> tuple[re.Pattern, re.Pattern]:
    """(the ways this line is called, any single word of it)."""
    has, plain = drugs(row["name"]), " ".join(w for w in re.findall(r"[a-z']+", row["name"].lower()) if w not in _FILLER | _FORM)
    names = {plain or row["name"].lower(), *(b for b in _RELATED if drugs(b) == has), *(g for g in _RELATED.values() if frozenset(g.split()) == has), *(has if len(has) == 1 else ())}
    return _pattern(names), _pattern({w for w in has | set(plain.split()) if len(w) > 3} or names)


def _new_drug(after: str) -> bool:
    """"to Cosopt" names something; "to twice a day", "to 0.5%" are directions."""
    return any(re.search("[a-z]{3}", w) for w in _directions(sr.CONC.sub(" ", after))[1])


def _stopped(s: str, start: int, end: int) -> bool:
    """Does this sentence stop, or swap away, the drug named at start:end? The verb nearest before it decides, else the one after it."""
    verb = ([*_VERB.finditer(s, 0, start)] or [None])[-1]
    nxt = _VERB.search(s, end)
    rest = s[end:]
    if verb and verb["stop"]:
        return True
    if verb and verb["swap"]:
        between, to = s[verb.end():start], _TO.search(rest)
        if re.search(r"\bfor\b", between) or not _TO.search(between) and (not to or _new_drug(rest[to.end():])):
            return True
    if nxt and nxt["stop"]:
        return bool(_ALONE.match(s[nxt.end():]))
    return bool(nxt and nxt["swap"] and (to := _TO.search(s, nxt.end())) and _new_drug(s[to.end():]))


def stops(active: list[dict], text: str | None) -> list[dict]:
    """Lines of the list the plan may stop: [{"row", "quote"}]. Asks too often rather than too seldom; which eye is for the physician to say."""
    out, before = [], ("", set())
    rows = [(r, *_spoken(r)) for r in active]
    for sentence in _SENTENCE.split(text or ""):
        s = _NEVER.sub(" continue ", sentence)
        spans = {r["med_id"]: [m.span() for m in rx.finditer(s)] for r, rx, _ in rows}
        taken = [x for v in spans.values() for x in v]
        for r, _, word in rows:                                  # "stop tears", "stop timolol" when only the combination is on the list
            spans[r["med_id"]] = spans[r["med_id"]] or [m.span() for m in word.finditer(s) if not any(a <= m.start() and m.end() <= b for a, b in taken)]
        hit, quote = {k for k, v in spans.items() if any(_stopped(s, *x) for x in v)}, sentence
        if every := _ALL.search(s):
            but = _EXCEPT.search(s, every.start())
            hit = {k for k, v in spans.items() if not (but and any(x[0] > but.start() for x in v))}
        elif not hit and _IT.search(s):                          # "Not controlled on timolol. Stop it."
            hit, quote = before[1], f"{before[0].strip()}. {sentence.strip()}"
        before = (sentence, {k for k, v in spans.items() if v}) if sentence.strip() else before
        eyes = sr.sides(s)
        for r, *_ in rows:
            if r["med_id"] not in hit or any(q["row"] is r for q in out):
                continue
            if len(eyes) == 1 and r["eye"] in ("OD", "OS") and r["eye"] not in eyes and (
                    every or any(x["med_id"] in hit and x is not r and drugs(x["name"]) == drugs(r["name"]) for x in active)):
                continue                                         # the other eye's line of the same drug is the one meant
            out.append({"row": r, "quote": " ".join(quote.split())[:300]})
    return out


def questions(active: list[dict], changed: list[dict], text: str | None, meds: list) -> list[dict]:
    """What the physician is asked about the list before signing: {"row", "why"}. The answer: it stays, or it (or one of its eyes) is stopped."""
    gone = {c["old"]["med_id"] for c in changed if c["old"]}
    out = {q["row"]["med_id"]: {"row": q["row"], "why": f"The plan: \u201c{q['quote']}\u201d"} for q in stops(active, text) if q["row"]["med_id"] not in gone}
    kept = {r["med_id"] for rows in continued(active, meds).values() for r in rows}
    for r in active:
        by = [label(c["line"]) for c in changed if not c["old"] and drugs(r["name"]) & drugs(c["line"]["name"]) and _same_eye(r["eye"], c["line"]["eye"]) and not _elsewhere(r, c["line"])]
        if by and r["med_id"] not in gone | kept | out.keys():
            out[r["med_id"]] = {"row": r, "why": f"Newly prescribed: {'; '.join(by)}. Does it replace this one?"}
    return list(out.values())


def rx_title(line, failed=False) -> str:
    return "Prescription not sent electronically: " + ("(sending failed) " if failed else "") + label(line)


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
    where = "WHERE patient_id = %s AND encounter_id = %s AND kind = 'rx' AND status = 'open' AND title = ANY(%s) "
    mine = (m["patient_id"], m["encounter_id"], [rx_title(m), rx_title(m, failed=True)])
    # never put on hold = nobody has called it in; on hold (it has a date) = it may be at the pharmacy already
    unsent = conn.execute("UPDATE tasks SET status = 'cancelled', done_at = now(), done_by = %s, resolution = %s " + where + "AND due_on IS NULL RETURNING 1",
                          (user["sub"], f"not needed any more: {reason}"[:500], *mine)).fetchall()
    conn.execute("UPDATE tasks SET detail = concat_ws(E'\n', detail, concat(current_date, ' NO LONGER WANTED (', %s::text, '): do not send it; if the pharmacy has it, cancel it there.')) "
                 + where, (reason, *mine))
    return {**m, "unsent": bool(unsent)}


def apply(conn, user, pid, eid, plan: list[dict], answers: list[tuple], send, task):
    """Write what /sign decided. plan: changes(). answers: [(row, eye)] the physician said is stopped. send(line) -> erx_status.
    task(kind, title, eye, role, detail) makes a task of this visit."""
    def add(line, status, was=None):
        new = _insert(conn, pid, eid, line, status, "signed visit")
        if status in ("not-sent", "failed"):
            task("rx", rx_title(line, status == "failed"), line["eye"], "technician",
                 (f"CHANGED, it replaces: {label(was)}. Ask the pharmacy to cancel the old one.\n" if was else "") +
                 "Electronic prescribing is not live. Print it for the physician's signature or call it in "
                 "under the physician's authority; close with the pharmacy and how it was sent.")
        return new["med_id"]

    for c in plan:
        new = add(c["line"], send(c["line"]), c["old"])
        if c["old"]:
            stop(conn, user, c["old"]["med_id"], "directions changed at a signed visit", eid, new)
    for row, eye in answers:
        side, rest = ("right", "OS") if eye == "OD" else ("left", "OD")
        m = stop(conn, user, row["med_id"], f"stopped for the {side} eye at a signed visit, the other eye goes on" if eye else "stopped at a signed visit", eid)
        if not m:
            continue
        if eye:
            add({**m, "eye": rest}, "not-sent" if m["unsent"] else "n/a")
        if m["source"] == "signed visit" and not m["unsent"]:    # one that never went out needs no call
            task("rx", f"Tell the pharmacy it is stopped: {m['name']}" + (f" {eye}" if eye else ""), eye or m["eye"], "technician",
                 f"The physician stopped it at a signed visit ({label(m)}). " +
                 (f"Only the {side} eye is stopped: the {rest} prescription goes on, so do not cancel its refills; tell the pharmacy it is for {rest} only now. Close with the pharmacy."
                  if eye else "Refills left at the pharmacy would still be handed out: cancel them; close with the pharmacy, or say that none were left."))
