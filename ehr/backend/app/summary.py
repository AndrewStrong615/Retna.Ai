"""The page a patient takes home, written from the signed note (migration 044).

The medicines come first: which eye, how to use it, and whether it was prescribed today, changed, goes on or is stopped. Then what was done, the diagnosis in the code's official
words, the plan as the doctor wrote it, the next visit, tests still to come and whom to call. Nobody writes it and nothing is summarised: every line is something a physician
signed or something that stands on the chart. Where the clinic has not written down what a patient needs to know ("which eye?"), the page says "ask us" and the person who prints it is told.

A page that was printed and is not true any more (the note was corrected, a medicine was stopped later) becomes one task for the front desk: the patient has the old one at home.
"""
import hashlib
import re
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import audit, auth, cds, coding, db, letters, med_list, own_words, treatments
from .main import FRONT, _task, app, conn_for
from .textcheck import required_text, trim

EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}
ASK = "ask us before you leave"

# ---------- words a patient can read ----------
# Only abbreviations with one meaning are written out; anything else stays as signed (and the front desk is told, see _odd).
_TIMES = {"bid": "twice a day", "tid": "three times a day", "qid": "four times a day", "qd": "once a day", "qod": "every other day", "qhs": "at bedtime", "qam": "every morning",
          "qpm": "every evening", "prn": "as needed", "qh": "every hour"}
_DOTTED = re.compile(r"\b(?:[bqt]\.\s?[iho]\.\s?[ds]|p\.\s?r\.\s?n|p\.\s?o)\b(?:\.(?!\s+(?-i:[A-Z])))?", re.I)
_TIME = re.compile(rf"\b({'|'.join(_TIMES)})\b", re.I)
_EVERY = re.compile(r"\bq\s?(\d{1,2})(?:\s?-\s?(\d{1,2}))?\s?(?:hours?|hrs?|h)\b", re.I)
_FOR = re.compile(r"\bx\s?(\d{1,2})\s?(days?|weeks?|months?|d|w|wks?)\b", re.I)
_UNITS = {"d": "day", "w": "week", "wk": "week", "wks": "week"}
# every word that directions may hold without anybody having to explain it
_KNOWN = (own_words._DIR - {*_TIMES, "q", "gtt", "hs", "od", "os", "ou"}) | set("""or if use apply instill place put insert take keep shake well stop taper reduce decrease increase only not no than less thin small amount
    continue gone finished empty bottle tube refrigerate water glass least weaker stronger strength dose doses eyedrop eyedrops ointment gel tab tabs cap caps mcg hrs hr mins min remove contact contacts lens lenses wait surgery
    procedure sunday monday tuesday wednesday thursday friday saturday""".split())


def plain(text: str | None, directions=False) -> str:
    """The same words with the doctors' shorthand for "how often" written out."""
    def lasting(m):
        unit = _UNITS.get(m[2].lower(), m[2].lower().rstrip("s"))
        return f"for {m[1]} {unit}{'' if m[1] == '1' else 's'}"
    t = _DOTTED.sub(lambda m: re.sub(r"[.\s]", "", m[0]), trim(text or ""))
    t = _EVERY.sub(lambda m: "every hour" if m[1] == "1" and not m[2] else f"every {m[1]}{f' to {m[2]}' if m[2] else ''} hours", t)
    if directions:      # in a plan "x 3 months", "po" and "hs" can be something else
        t = re.sub(r"\b(\d+)(gtts?)\b", r"\1 \2", _FOR.sub(lasting, t), flags=re.I)
        for short, words in ((r"\bgtts\b", "drops"), (r"\bgtt\b", "drop"), (r"\bpo\b", "by mouth"), (r"\bhs\b(?!\W+(?:kerat|epith|strom|irit|uveit|zoster|simplex|disease))", "at bedtime")):
            t = re.sub(short, words, t, flags=re.I)
    return _TIME.sub(lambda m: _TIMES[m[1].lower()], t)


def _odd(how: str, eye: bool) -> list[str]:
    """What is left in directions that a patient may not know. OD, OS and OU are explained at the foot of the page, but "1 tablet OD" is not an eye."""
    words = [w.strip(".:'\"").lower() for w in re.split(r"[\s,;()/+-]+", how)]
    return list(dict.fromkeys(w for w in words if w and w not in _KNOWN and not (eye and w in ("od", "os", "ou")) and not re.fullmatch(r"[\d.]+%?", w)))


# ---------- the medicines ----------

# What stands on the list goes home as "No change" only when the plan does not speak of it, or plainly goes on with it. A doctor who writes "increase timolol to three times a day" or "no timolol until she
# has seen her cardiologist" and changes no line of the list would otherwise send the patient home with the old directions, printed. Whatever is not plain is shown in the doctor's own words instead.
_ON = re.compile(r"^\W*(?:(?:plan|we|i|will|shall|please|and|also|then|she|he|patient|pt|should|may|can|to|ok|okay)\W+)*(?:continue|continuing|continues|keep(?: (?:on|using|taking))?|stay on|remain on|refill|carry on)\b", re.I)
_SMALL = set("""and plus also the her his your all current same using taking with on drop drops gtt gtts eyedrops eye eyes for now as before is directed prescribed unchanged regimen treatment in to of ophthalmic solution
    ointment gel each dose therapy medication medications meds well today""".split())
_HANGS = {"if", "until", "only", "not", "no", "stop", "taper", "reduce", "decrease", "increase", "then", "more", "less", "than", "or", "gone", "finished", "empty", "wait"}
_START = re.compile(r"\b(?:start|starting|begin|add)\b(?! (?:to )?taper)", re.I)
_MORE = re.compile(r"\b(?:(?:eye ?)?drops?|ointments?|gel|steroids?|antibiotics?|antivirals?|medicines?|medications?|meds|tears|pills?|tablets?|capsules?|vitamins?|supplements?|nsaids?|beta[- ]?blockers?|cream|muro|refresh|systane)\b", re.I)
_TEARS = re.compile(r"\b(?:(?:artificial|lubricating|preservative[- ]free) (?:eye ?)?(?:tears?|drops?|gel|ointment)|tears|refresh|systane|muro|vitamins?|supplements?)\b", re.I)      # beside the list, not a line of it
_NO_EYE_NEEDED = re.compile(r"\b(?:areds|vitamins?|omega|fish oil|supplements?|lutein|compress\w*|scrubs?|wipes?)\b", re.I)
_EYE_DRUGS = set("""timolol levobunolol carteolol metipranolol betaxolol dorzolamide brinzolamide brimonidine apraclonidine latanoprost latanoprostene bimatoprost travoprost tafluprost netarsudil pilocarpine omidenepag
    moxifloxacin gatifloxacin besifloxacin ofloxacin levofloxacin ciprofloxacin tobramycin gentamicin polymyxin trimethoprim bacitracin neomycin natamycin prednisolone difluprednate loteprednol fluorometholone dexamethasone
    ketorolac bromfenac nepafenac diclofenac flurbiprofen olopatadine ketotifen alcaftadine azelastine bepotastine epinastine cyclosporine lifitegrast perfluorohexyloctane atropine cyclopentolate homatropine tropicamide
    trifluridine ganciclovir cenegermin""".split())
_SIDES = {"od": "OD", "right": "OD", "os": "OS", "left": "OS", "ou": "OU", "both": "OU"}
_COUNT = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen".split())} | {"a": 1, "an": 1}
_NUMBER = rf"\d{{1,2}}|{'|'.join(sorted(_COUNT, key=len, reverse=True))}"
_LASTS = re.compile(rf"\b(?:for|x)\s*(?:the next )?({_NUMBER})\b\s*(?:(?:to|or|-)\s*({_NUMBER})\b)?\s*(day|week|month)s?\b", re.I)


def _named(text: str | None) -> frozenset:
    return cds.read(text or "").ingredients


def _drugs(name: str) -> frozenset:
    """What a line of the list contains; its own words when no table knows it."""
    return _named(name) or med_list.drugs(name)


def _about(text: str, name: str) -> bool:
    """Does this sentence speak of the medicine? By what it contains, or by the very word on the list ("PF") when no table knows that."""
    return bool(_named(text) & _named(name)) if _named(name) else _drugs(name) <= set(re.findall(r"[a-z0-9]+", text.lower()))


def _eye_medicine(r) -> bool:
    kind = med_list._kind(r)
    return kind == "eye" or kind is None and bool(_EYE_DRUGS & {w for x in _named(r["name"]) for w in x.split()})


def _goes_on(sentence: str, r) -> bool:
    """"Continue latanoprost at bedtime both eyes": said with this line's own directions, and nothing else said. Every word has to be known: "continue timolol unless she wheezes" is not it."""
    if (new := _START.search(sentence)) and not _about(sentence[new.start():], r["name"]):
        sentence = sentence[:new.start()]                                    # "continue latanoprost, start timolol"
    if not (m := _ON.match(sentence)):
        return False
    mine, parts = _drugs(r["name"]), []                                      # [is it this drug, the words behind it]
    for w in re.findall(r"\d*\.?\d+\s?%|[a-z0-9.']*[a-z0-9]", sentence[m.end():].lower()):
        if named := _named(w) or {w} & mine:
            parts.append((bool(named & mine), []))
        elif not (w in _SMALL or w in _KNOWN or w in _TIMES or w in ("hs", "od", "os", "ou") or re.fullmatch(r"[\d.]+ ?%?|q\d+h?", w)) or w in _HANGS:
            return False
        elif parts:
            parts[-1][1].append(w)
        elif w not in _SMALL:
            return False
    for i, (ours, some) in enumerate(parts):
        if not ours:
            continue
        if not {w.replace(" ", "") for w in some if "%" in w} <= set(re.findall(r"[\d.]+%", r["name"].replace(" ", ""))):
            return False
        rest = next((x for _, x in parts[i:] if set(x) - {"and", "plus", "also"}), [])      # "continue A and B twice a day": of both
        said = med_list._directions(" ".join(w for w in rest if "%" not in w and w not in _SMALL and w not in r["name"].lower().split()), r["eye"])
        if said and said != med_list._directions(r["sig"], r["eye"]):
            return False
    return True


def _loose(sentence: str) -> bool:
    """"Cut the steroid drop to twice a day": something about a medicine, and the page cannot say which. "Continue current drops" is not it."""
    if _named(sentence) or not _MORE.search(sentence):
        return False
    m = _ON.match(sentence)
    return not (m and set(re.findall(r"[a-z0-9']+", sentence[m.end():].lower())) <= _SMALL)


def _days(sig: str | None) -> int | None:
    """How long directions last in all ("four times a day for 1 week, then twice a day for 1 week"). None when their last step has no end."""
    steps = [x for x in re.split(r"\bthen\b|[,;]", plain(sig, True)) if x.strip()]
    if steps and re.fullmatch(r"\W*(?:and )?(?:stop|off)\W*", steps[-1], re.I):
        steps.pop()
    found = [_LASTS.search(x) for x in steps]
    if not found or not found[-1]:
        return None
    number = lambda w: int(w) if w.isdigit() else _COUNT[w.lower()]
    return sum(number(m[2] or m[1]) * {"day": 1, "week": 7, "month": 31}[m[3].lower()] for m in found if m)


def _medicines(conn, e, note, plan: list[str], questions: list[tuple]) -> tuple[list[dict], list[str], list[str]]:
    """(the table, other medicines on the list, what the front desk has to know). From the chart's list, which signing changed, so the page and the chart cannot say two things."""
    rows = audit.read(conn, "medications", conn.execute(
        "SELECT *, recorded_at < %(s)s AS before, recorded_at::date AS recorded_on, stopped_at::date AS stopped_on FROM medications WHERE patient_id = %(p)s AND (stopped_at IS NULL OR stopped_at >= %(s)s) "
        "ORDER BY recorded_at, name, eye", {"p": e["patient_id"], "s": e["signed_at"]}).fetchall(), "med_id")
    known = [_drugs(r["name"]) for r in conn.execute("SELECT name FROM medications WHERE patient_id = %s AND recorded_at < %s", (e["patient_id"], e["signed_at"])).fetchall()]
    lines = {(m["name"], m.get("eye"), m.get("sig") or "") for m in note.get("medications") or []}
    here = {r["med_id"] for r in rows if r["encounter_id"] == e["encounter_id"]}
    signed = {r["med_id"] for r in rows if r["med_id"] in here and (r["name"], r["eye"], r["sig"] or "") in lines}
    old_of = {r["replaced_by"]: r for r in rows if r["replaced_by"]}
    active = [r for r in rows if not r["stopped_at"]]
    eyes = lambda r: {"OD", "OS"} if r["eye"] == "OU" else {r["eye"]}
    alike = lambda a, b: _drugs(a["name"]) == _drugs(b["name"]) and not med_list._elsewhere(a, b)
    meet = lambda a, b: bool(eyes(a) & eyes(b)) or "NA" in (a["eye"], b["eye"])
    says = lambda r: (med_list.product(r["name"]), med_list._numbers(r["name"]), med_list._directions(r["sig"], r["eye"]))
    table, other, tell, seen = [], [], [], []
    ask = ASK[0].upper() + ASK[1:]

    def line(r, status, was=None, how=None, eye=None):
        drop = _eye_medicine(r)
        said = {_SIDES[w] for w in re.findall(rf"\b(?:{'|'.join(_SIDES)})\b", (r["sig"] or "").lower())} if drop else set()
        if r["eye"] == "NA" and len(said) == 1:
            r = {**r, "eye": next(iter(said))}                               # "one drop in the right eye"
        elif said - {r["eye"]} and r["eye"] in EYES and status != "Stop" and how is None:
            eye = f"which eye? {ASK}"
            tell.append(f"{r['name']}: the list says {EYES[r['eye']]}, but its directions say \u201c{r['sig']}\u201d. Ask the physician which eye.")
        if how is None and status != "Stop":
            how = plain(r["sig"], True) if med_list._directions(r["sig"], r["eye"]) else "as before" if r["before"] and re.search(r"continu|same|unchanged|before", r["sig"] or "", re.I) else ""
            if not how:
                tell.append(f"{r['name']}: no directions are written down. Ask the physician before the patient leaves.")
            if r["eye"] not in EYES and (drop or r["med_id"] in here and med_list._kind(r) != "body" and not _NO_EYE_NEEDED.search(r["name"])):
                tell.append(f"{r['name']}: the eye is not written down. If it goes into an eye, ask the physician which one.")
            if odd := _odd(how, drop):
                tell.append(f"{r['name']}: \u201c{'\u201d, \u201c'.join(odd)}\u201d in the directions may not be clear to the patient. Explain it.")
        table.append({"name": r["name"], "eye": eye if eye is not None else EYES.get(r["eye"]) or (f"which eye? {ASK}" if drop and status != "Stop" else ""), "status": status, "was": was,
                      "how": "" if status == "Stop" else how or f"how to use it: {ASK}"})

    for r in rows:
        if r["stopped_at"] and r["replaced_by"] not in here:                 # a replaced one: its new line says what it was
            # the same drug can go on: in the other eye, in a new line, or because it had been on the list twice
            still = [a for a in active + [x for x in rows[rows.index(r) + 1:] if x["stopped_at"] and x["med_id"] in here] if alike(a, r)]
            left = set() if still and "NA" in (r["eye"], *(a["eye"] for a in still)) else eyes(r).difference(*map(eyes, still))
            for a in still:
                if meet(a, r) and a["med_id"] in here:
                    old_of.setdefault(a["med_id"], r)
            if left:
                line({**r, "eye": "OU" if len(left) == 2 else left.pop()}, "Stop", was=None if r["stopped_encounter"] == e["encounter_id"] else f"stopped on {_day(r['stopped_on'])}, after this visit")
    for r in active:
        name, label, mine = r["name"], med_list.label(r), _drugs(r["name"])
        twins = [a for a in active if a is not r and alike(a, r) and meet(a, r)]
        if any(a["med_id"] in seen and a["eye"] == r["eye"] and says(a) == says(r) for a in twins):
            continue                                                         # on the list twice, word for word
        seen.append(r["med_id"])
        about = [x for x in plan if _about(x, name)]
        listed = ", ".join(x for x in (EYES.get(r["eye"]), plain(r["sig"], True)) if x)
        question = next((q for q in questions if label == q[0] or len(q[0]) > 240 and label.startswith(q[0])), None)
        if question and not question[1]:
            line(r, "Ask us", how=f"Is it stopped? {ask}.")
            tell.append(f"Nobody has said yet whether this is stopped: {label}. Ask the physician before the patient leaves.")
        elif question:
            line(r, "Ask us", how="Is it stopped? The answer is known now: ask us.")
            tell.append(f"{label}: the question whether it is stopped was closed with \u201c{question[1]}\u201d, and it is still on the list. Tell the patient, and write it on the paper.")
        elif r["med_id"] not in signed and any(says(a) != says(r) or a["eye"] != r["eye"] for a in twins):
            line(r, "Ask us", was=f"on your list: {listed}" if listed else None, how=f"This medicine is on your list more than once. {ask} which one counts.")
            tell.append(f"{name} is on the list more than once for the same eye. Ask the physician which one counts, and take the other one off the list.")
        elif old := old_of.get(r["med_id"]):
            line(r, "Changed", was="before: " + ", ".join(([old["name"]] if old["name"].lower() != name.lower() else []) + ([EYES[old["eye"]]] if old["eye"] != r["eye"] and old["eye"] in EYES else [])
                                                         + [plain(old["sig"], True) or "no directions on file"]))
        elif r["med_id"] in signed:
            line(r, "New" if not any(k & mine for k in known) and any(_START.search(x) and not _ON.match(x) for x in about) else "Prescribed today")
        elif not r["before"] and not about and med_list._kind(r) == "body":
            other.append(name)                                               # a tablet that somebody else prescribes, written down since
        elif not r["before"]:
            line(r, "Added later", was=f"added on {_day(r['recorded_on'])}, after this visit")
        elif not all(_goes_on(x, r) for x in about):
            said = " ".join(x.rstrip(".") + "." for x in about)
            line(r, "Read this", was=f"until now: {listed}" if listed else None, eye="", how=f"Your doctor wrote: \u201c{plain(said)}\u201d")
            tell.append(f"{name}: the plan says \u201c{said}\u201d, but the medicine list was not changed ({label}). Ask the physician what the patient should do, and correct the list.")
        elif (n := _days(r["sig"])) is not None and (e["date_of_service"] - r["recorded_on"]).days > n:
            line(r, "Ask us", was=f"on your list: {listed}", how=f"This was for a limited time. {ask} whether you still need it.")
            tell.append(f"{name}: its directions ended before this visit ({label}), but it is still on the list. Ask the physician whether it goes on.")
        elif about or r["med_id"] in here or _eye_medicine(r) or med_list._kind(r) != "body" and r["source"] == "signed visit":
            line(r, "No change")
        else:
            other.append(name)
    order = ["New", "Prescribed today", "Changed", "Read this", "Ask us", "Added later", "No change", "Stop"]
    return sorted(table, key=lambda x: order.index(x["status"])), other, tell


# ---------- the page ----------

def _day(d) -> str:
    return f"{d:%B} {d.day}, {d.year}"


def _asks(conn, e) -> list[tuple]:
    """Questions about the medication list: (the medicine, how it was answered). Open ones of any visit, also after a "not done" sent them to the physicians; those of this visit that were closed too: the line may
    still be on the list although somebody wrote "yes, it is stopped"."""
    start = "Medication list: is it stopped? "
    rows = conn.execute("SELECT title, status, resolution FROM tasks WHERE patient_id = %s AND kind = 'clinical' AND title LIKE ANY(%s) AND (status = 'open' OR encounter_id = %s) "
                        "ORDER BY status = 'open' DESC, created_at DESC", (e["patient_id"], [start + "%", f"Not done: {start}%"], e["encounter_id"])).fetchall()
    return [(r["title"].split(start, 1)[1], (r["resolution"] or "closed") if r["status"] == "done" else None) for r in rows]


def _visit(conn, encounter_id):
    e = conn.execute("SELECT e.encounter_id, e.patient_id, e.date_of_service, e.status, e.signed_at, p.first_name, p.last_name, p.dob, p.language, p.needs_interpreter, u.full_name AS physician, c.name AS clinic, "
                     "c.address_line, c.city, c.state, c.zip, c.phone FROM encounters e JOIN patients p USING (patient_id, clinic_id) JOIN users u ON u.user_id = e.provider_id "
                     "JOIN clinics c ON c.clinic_id = e.clinic_id WHERE e.encounter_id = %s", (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "visit not found")
    if e["status"] not in ("signed", "billed"):
        raise HTTPException(409, "the take-home page is written when the visit is signed")
    return e


def compose(conn, e) -> tuple[dict, list[str]]:
    """The page as it reads now, and what the person who prints it has to know (not on the paper)."""
    eid, pid = e["encounter_id"], e["patient_id"]
    get = lambda table, key, q, **p: audit.read(conn, table, conn.execute(q, {"e": eid, "p": pid, **p}).fetchall(), key)
    notes = get("notes", "note_id", "SELECT note_id, kind, content, created_at::date AS day FROM notes WHERE encounter_id = %(e)s AND (kind = 'signed' OR kind = 'amendment' AND NOT content ? 'billing_codes') ORDER BY version")
    note = next(n for n in notes if n["kind"] == "signed")["content"]
    surname = letters._doctor_named_like(conn, e)
    say = lambda t: letters._words(t, surname)
    tell = []
    findings = note.get("findings") or {}
    newer = conn.execute("SELECT date_of_service FROM encounters WHERE patient_id = %s AND status IN ('signed', 'billed') AND signed_at > %s ORDER BY signed_at DESC LIMIT 1", (pid, e["signed_at"])).fetchone()
    # the newest page also carries what was corrected since in the notes of earlier visits: it is the only one the patient follows
    late = [] if newer else get("notes", "note_id", "SELECT n.note_id, n.kind, n.content, n.created_at::date AS day, v.date_of_service AS visit FROM notes n JOIN encounters v USING (encounter_id, clinic_id) "
                                "WHERE v.patient_id = %(p)s AND v.encounter_id <> %(e)s AND n.kind = 'amendment' AND NOT n.content ? 'billing_codes' AND n.created_at > %(s)s ORDER BY n.created_at", s=e["signed_at"])
    # a correction that only sends or stops a letter is no news for the patient
    fixes = [{"day": _day(n["day"]) + (f", about your visit on {_day(n['visit'])}" if "visit" in n else ""), "text": say(n["content"].get("text"))} for n in [*notes, *late] if n["kind"] == "amendment"
             and not all(letters._correction(x) in ("ask", "refuse") for x in letters._sentences(n["content"].get("text")) or [""])]

    planned = [x for t in (findings.get("plan_text"), note.get("follow_up")) for x in letters._sentences(t)]
    meds, other, about = ([], [], []) if newer else _medicines(conn, e, note, planned, _asks(conn, e))
    # a drug the plan or a correction names and no line has ("add to plan text only"): the page must not pass over it, whatever was meant
    said = [*planned, *(f["text"] for f in fixes)]
    given = frozenset().union(*map(_named, treatments.heard(" ".join(said)))) - _ALSO_DROPS       # injected here, not used at home
    also = [] if newer else sorted(frozenset().union(*map(_named, said)).difference(given, *(_named(x) for x in [m["name"] for m in meds] + other)))
    # "cut the steroid drop to twice a day", "preservative free tears": which medicine is meant, the page cannot say
    names = " ".join([m["name"] for m in meds] + other).lower()
    more = [] if newer else [x for x in planned if _loose(x) and not any(o in names for o in cds.read(x).others) and not any(_about(x, m["name"]) for m in meds)]
    for m in meds:
        m["corrected"] = any(_about(f["text"], m["name"]) or _loose(f["text"]) for f in fixes)
        if m["status"] == "No change" and any(_MORE.search(_TEARS.sub("", x)) for x in more):
            m["status"] = "On your list"
    which = bool(conn.execute("SELECT 1 FROM tasks WHERE patient_id = %s AND status = 'open' AND title LIKE '%%Medication list: which medication does the plan stop?'", (pid,)).fetchone())

    # by code and eye, for a diagnosis signed again keeps the line of its first visit; one ended before this visit was signed again since
    wrong = {(r["code"], r["eye"]) for r in get("problems", "problem_id", "SELECT problem_id, code, eye FROM problems WHERE patient_id = %(p)s AND status = 'mistake' AND ended_at > %(s)s", s=e["signed_at"])}
    official = coding.icd10(e["date_of_service"])
    codes = [d for d in (note.get("billing") or {}).get("icd10_codes") or [] if (d["code"], d.get("eye")) not in wrong]
    done = get("treatments", "treatment_id", "SELECT treatment_id, name, eye, drug FROM treatments WHERE patient_id = %(p)s AND (encounter_id = %(e)s OR encounter_id IS NULL AND done_on = %(d)s) "
               "AND removed_at IS NULL ORDER BY recorded_at, name, eye", d=e["date_of_service"])      # taken off as wrong and entered again: that row has no visit
    visits = get("appointments", "appointment_id", "SELECT a.appointment_id, to_char(a.starts_at, 'FMDay, FMMonth FMDD, YYYY, FMHH12:MI AM') AS at, u.full_name AS physician FROM appointments a "
                 "JOIN users u ON u.user_id = a.provider_id WHERE a.patient_id = %(p)s AND a.status = 'scheduled' AND a.starts_at > now() ORDER BY a.starts_at LIMIT 6")
    due = get("recalls", "recall_id", "SELECT recall_id, due_on FROM recalls WHERE patient_id = %(p)s AND status = 'due' ORDER BY due_on LIMIT 6")
    orders = get("tasks", "task_id", "SELECT task_id, title, eye, urgent FROM tasks WHERE patient_id = %(p)s AND status = 'open' AND kind IN ('order', 'referral') ORDER BY urgent DESC, created_at, title")
    calls = get("tasks", "task_id", "SELECT task_id, title FROM tasks WHERE encounter_id = %(e)s AND status = 'open' AND kind = 'rx' ORDER BY title")
    today = db.today(conn)
    plan, back = say(findings.get("plan_text")), say(note.get("follow_up"))
    place = " ".join(x for x in (e["city"] and e["city"] + ",", e["state"], e["zip"]) if x)
    named = lambda t: t["title"] + (f", {EYES[t['eye']]}" if t["eye"] in EYES and not re.search(r"\b(?:right|left|both|O[DSU])\b", t["title"], re.I) else "")
    page = {"clinic": e["clinic"], "address": ", ".join(x for x in (e["address_line"], place) if x), "phone": e["phone"],
            "patient": f"{e['first_name']} {e['last_name']}", "dob": _day(e["dob"]), "visit": _day(e["date_of_service"]), "physician": e["physician"],
            "interpreter": (e["language"] or "language not on file") if e["needs_interpreter"] else None,
            "corrections": fixes, "medicines": meds, "other_medicines": other, "also_named": also, "more_in_plan": [say(x) for x in more], "which_stops": which and not newer, "newer_visit": _day(newer["date_of_service"]) if newer else None,
            "done": [{"name": t["name"] + (f", {EYES[t['eye']]}" if t["eye"] in EYES else ""), "drug": t["drug"]} for t in done],
            "diagnoses": list(dict.fromkeys(official.get(d["code"]) or d.get("description") or d["code"] for d in codes)),
            "plan": plain(plan) or None, "follow_up": plain(back) if back and back.lower() not in plan.lower() else None,
            "visits": [f"{v['at']}, with {v['physician']}" for v in visits],
            "to_book": [f"Not booked yet: please book a visit for about {_day(r['due_on'])}." if r["due_on"] >= today else f"Not booked yet: this visit was due on {_day(r['due_on'])}. Please book it now." for r in due],
            "orders": [("Soon: " if t["urgent"] else "") + named(t) for t in orders]}
    if newer:
        tell.append(f"There is a newer signed visit ({_day(newer['date_of_service'])}). Its page has the medicines as they are now: give the patient that one.")
    if page["interpreter"]:
        tell.append(f"This patient needs an interpreter ({page['interpreter']}). The page is in English: go through it together with the interpreter.")
    if fixes:
        tell.append("The doctor's correction is printed word for word. Read it before you hand this over: if it is not meant for the patient, ask the physician first.")
    if which:
        tell.append("The plan stops a medicine that was not found on the list. Ask the physician which one before the patient leaves.")
    if also:
        tell.append(f"The doctor's plan speaks of {', '.join(also)}, but no such medicine was prescribed or is on the list. Ask the physician whether the patient should use it, and how.")
    if more:
        tell.append(f"The plan also says: \u201c{' '.join(x.rstrip('.') + '.' for x in more)}\u201d. Make sure the patient knows which medicine is meant.")
    tell += about
    if calls:
        tell.append("Not at the pharmacy yet: " + "; ".join(re.sub(r"^Prescription not sent electronically: (?:\(sending failed\) )?", "", t["title"]) for t in calls) + ". See the technician's tasks.")
    if due:
        tell.append("A return visit is not booked yet. Book it first, then print: the page will show the day and time.")
    if re.search(r"\[[A-Z]{3,}\]", f"{plan} {back} {fixes}"):
        tell.append("A date, name or number is hidden in the doctor's words (in square brackets). Write it on the paper by hand.")
    if not e["phone"]:
        tell.append("The clinic's phone number is not on file, so the page does not say where to call. An administrator can add it under Balances.")
    return {**page, "version": hashlib.sha256(repr(page).encode()).hexdigest()[:16]}, tell


def _medical(page: dict, with_medicines: bool) -> tuple:
    """What a patient would do something wrong with if it were old. A visit that was booked since, the clinic's address, or the drug that was filled in are not worth a call."""
    return (page["corrections"], page["diagnoses"], [d["name"] for d in page["done"]], *([page["medicines"], page["which_stops"]] if with_medicines else []))


_ALSO_DROPS = {"triamcinolone", "dexamethasone", "vancomycin", "ceftazidime", "ganciclovir", "methotrexate"}      # injected into eyes, and prescribed for home as well

OUT_OF_DATE = "Take-home page is out of date: tell the patient"


def _alone(conn, encounter_id) -> None:
    """One at a time for this visit's page: printing it, and looking whether the printed one is still true. A lock of its own: the visit's row would close a circle with the letters and the claim."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('summary ' || %s, 0))", (str(encounter_id),))


def changed(conn, patient_id, encounters=(), drug=None) -> None:
    """Something on the chart was corrected, added or stopped. Looks at the pages of these visits and of the newest one, which the patient follows. If the paper the patient has says otherwise, the front desk calls
    them. Call it after the change itself is written: a page printed at this moment is either refused (it is out of date) or found here. `drug`: the medicine that was stopped."""
    last = conn.execute("SELECT encounter_id FROM encounters WHERE patient_id = %s AND status IN ('signed', 'billed') ORDER BY signed_at DESC LIMIT 1", (patient_id,)).fetchone()
    if not last:
        return
    for eid in sorted({str(x) for x in (*encounters, last["encounter_id"])}):
        _alone(conn, eid)
        was = conn.execute("SELECT content FROM visit_summaries WHERE encounter_id = %s ORDER BY made_at DESC LIMIT 1", (eid,)).fetchone()      # what was printed, or what the desk was told since
        if was:
            now, _ = compose(conn, _visit(conn, eid))
            both = not now["newer_visit"] and not was["content"]["newer_visit"]
            if _medical(now, both) != _medical(was["content"], both):
                _tell(conn, patient_id, eid, now)
        elif drug and eid == str(last["encounter_id"]):         # nobody printed the newest page: the patient still follows an earlier one
            had = conn.execute("SELECT content FROM visit_summaries WHERE patient_id = %s ORDER BY made_at DESC LIMIT 1", (patient_id,)).fetchone()
            if had and any(_drugs(m["name"]) == _drugs(drug) and m["status"] != "Stop" for m in had["content"]["medicines"]):
                _tell(conn, patient_id, eid, compose(conn, _visit(conn, eid))[0])


def signed(conn, patient_id, encounter_id, date_of_service) -> None:
    """An earlier visit is signed only now: the page of a later one, already printed, does not know what it says."""
    if conn.execute("SELECT 1 FROM visit_summaries s JOIN encounters e USING (encounter_id, clinic_id) WHERE s.patient_id = %s AND e.date_of_service > %s LIMIT 1", (patient_id, date_of_service)).fetchone():
        _alone(conn, encounter_id)
        _tell(conn, patient_id, encounter_id, compose(conn, _visit(conn, encounter_id))[0])


def _tell(conn, patient_id, encounter_id, now) -> None:
    """One task for the front desk, and the page as they are told about it: the next change is compared with that, so nobody is called twice about the same thing."""
    conn.execute("INSERT INTO visit_summaries (clinic_id, patient_id, encounter_id, kind, content, made_by) VALUES (current_clinic(), %s, %s, 'told', %s, current_app_user())", (patient_id, encounter_id, Jsonb(now)))
    if not conn.execute("UPDATE tasks SET detail = concat_ws(E'\\n', detail, 'Changed again on ' || current_date || '.') WHERE encounter_id = %s AND title = %s AND status = 'open' RETURNING 1",
                        (encounter_id, OUT_OF_DATE)).fetchone():
        _task(conn, patient_id, encounter_id, "clinical", OUT_OF_DATE, None, "frontdesk",
              detail=f"The patient has a printed page at home. Since then a note was corrected or a medicine was changed. Open the page of the visit on {now['visit']}, tell the patient what is "
                     "different and give or mail it to them. Close with how they were told.")


@app.get("/encounters/{encounter_id}/summary", dependencies=[Depends(auth.require_role(*FRONT))])
def get_summary(encounter_id: UUID, conn=conn_for):
    e = _visit(conn, encounter_id)
    audit.read(conn, "patients", [e], "patient_id")
    audit.read(conn, "encounters", [e], "encounter_id")
    page, tell = compose(conn, e)
    last = conn.execute("SELECT s.summary_id, s.content, s.made_at::date AS day, u.full_name AS by FROM visit_summaries s JOIN users u ON u.user_id = s.made_by WHERE s.encounter_id = %s AND s.kind = 'printed' "
                        "ORDER BY s.made_at DESC LIMIT 1", (encounter_id,)).fetchone()
    audit.read(conn, "visit_summaries", [last] if last else [], "summary_id")
    both = last and not page["newer_visit"] and not last["content"]["newer_visit"]
    return {"encounter_id": encounter_id, "patient_id": e["patient_id"], "content": page, "tell": tell,
            "printed": last and {"on": _day(last["day"]), "by": last["by"], "out_of_date": _medical(page, both) != _medical(last["content"], both)}}


class Printed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(max_length=16)   # content.version of the page on the screen


@app.post("/encounters/{encounter_id}/summary/printed", status_code=201)
def summary_printed(encounter_id: UUID, body: Printed, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Just before the printer: keeps what the patient gets. Refused when the page on the screen is not the page any more."""
    _alone(conn, encounter_id)
    e = _visit(conn, encounter_id)
    page, _ = compose(conn, e)
    if page["version"] != body.version:
        raise HTTPException(409, "This page has changed since it was opened. Look at it again, then print.")
    conn.execute("INSERT INTO visit_summaries (clinic_id, patient_id, encounter_id, kind, content, made_by) VALUES (current_clinic(), %s, %s, 'printed', %s, %s)", (e["patient_id"], encounter_id, Jsonb(page), user["sub"]))
    return {"status": "printed"}


# ---------- the clinic's own name, address and phone ----------

DETAILS = "name, address_line, city, state, zip, phone"


class Details(BaseModel):
    """As it goes on the take-home page, on letters and (name and address) on insurance claims. Only what was changed is sent: two administrators do not undo each other."""
    model_config = ConfigDict(extra="forbid")
    name: required_text(2, 60) = None
    address_line: required_text(3, 55) = None      # the longest an 837 claim takes
    city: required_text(2, 30) = None
    state: required_text(1, 2) = None
    zip: required_text(1, 10) = None
    phone: required_text(1, 40) = None

    @field_validator("name", "address_line", "city")
    @classmethod
    def _plain(cls, v):
        v = v.replace("\u2019", "'").replace("\u2018", "'").replace("\u2013", "-")      # a tablet types these by itself
        if not re.fullmatch(r"[ -~]+", v) or re.search(r"[*~:^]", v) or not re.search(r"[A-Za-z]", v):
            raise ValueError("insurance claims take plain letters, digits and signs like . , ' - & # only")
        return v

    @field_validator("state")
    @classmethod
    def _state(cls, v):
        if not re.fullmatch(r"[A-Za-z]{2}", v):
            raise ValueError("write the state as two letters, like TX")
        return v.upper()

    @field_validator("zip")
    @classmethod
    def _zip(cls, v):
        if not re.fullmatch(r"[0-9]{5}(?:-[0-9]{4})?", v):
            raise ValueError("write the ZIP code as 75201 or 75201-1234")
        return v

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        m = re.fullmatch(r"(?:\+?1[ .-]?)?\(?([2-9][0-9]{2})\)?[ .-]*([0-9]{3})[ .-]*([0-9]{4})(?:,? *(?:ext\.?|x) *([0-9]{1,6}))?", v, re.I)
        if not m:
            raise ValueError("write the phone number with its area code, like (214) 555-0100")
        return f"({m[1]}) {m[2]}-{m[3]}" + (f" ext. {m[4]}" if m[4] else "")


@app.get("/clinic/details", dependencies=[Depends(auth.current_user)])
def clinic_details(conn=conn_for):
    return conn.execute(f"SELECT {DETAILS} FROM clinics WHERE clinic_id = current_clinic()").fetchone()


@app.patch("/clinic/details", dependencies=[Depends(auth.require_role("admin"))])
def set_clinic_details(body: Details, conn=conn_for):
    new = body.model_dump(exclude_unset=True)
    if not new:
        raise HTTPException(422, "nothing was changed")
    old = conn.execute(f"SELECT clinic_id, {DETAILS} FROM clinics WHERE clinic_id = current_clinic() FOR NO KEY UPDATE").fetchone()
    now = conn.execute(f"UPDATE clinics SET {', '.join(f'{k} = %({k})s' for k in new)} WHERE clinic_id = current_clinic() RETURNING {DETAILS}", new).fetchone()      # the names are the model's own
    audit.event(conn, "ADMIN", "clinics", old["clinic_id"], {k: [old[k], now[k]] for k in new if old[k] != now[k]})
    return now
