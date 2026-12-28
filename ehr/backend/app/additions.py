"""Words said after the note was made ADD to it: POST /encounters/{id}/add-words.

Before, one forgotten sentence meant making the whole note again, which threw away every correction and every answer.

- Only the NEW words are structured (the earlier dictation goes along as context), so nothing that stands in the note can be reworded by a second run.
- What they bring goes into free places: an empty finding, a new line, the end of the plan. Whatever already stands there is never overwritten: the
  physician sees both and answers (a blocking review item, code CODE, enforced by /sign like every other).
- A sentence is silent only if every word of it plainly landed: `doubts` looks for what it can account for, not for words that look dangerous. Everything
  else ("sorry, the left eye", "stop the drops", "not the other one", a clause nobody filed) is asked about in its own words.
- What the physician took out does not come back because a model repeats the earlier dictation.
- The new AI draft is the old one plus the additions, stored with the WHOLE dictation, so every review check reads all of it. The physician's working copy
  gets the same additions. An earlier answer stays only while the server computes the same item for it: same value, same chart value, same message.

"Make the note again" (/process) goes the same way once the physician has changed or confirmed anything in the note (`keep`). A second reading of old words never says
them quite as the first did ("Timoptic" for timolol, one line per eye), and every rule that tried to find the correction again in the new draft let an old eye back in.
So nothing old is read twice: only what was said after the end of the old dictation is filed; every change inside it is one question, and the note stays as it is."""
import difflib
import functools
import re
import time
from dataclasses import dataclass, field
from uuid import UUID

from fastapi import Depends
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import agreement, auth, coverage, deid, diagnoses, directions, normal_exam, order_details, physician_drafts as pd, plan_lines, refraction, returns, scribe, scribe_review as sr, signing, spoken_words, test_results, told as told_mod, treatments, unchanged, wrong_chart
from .ambient import lexicon as L
from .main import _not_closed, _own_open_encounter, all_written, app, conn_for, draft_out, run_scribe, scribe_input

CODE = "added_words"
NO_PLACE = "has no place in the note yet"      # only then the screen offers to put the words into the plan: a "stop the drops" there would not stop the prescription
TEXTS = ("assessment_text", "plan_text")
I = re.I
BOTH = re.compile(r"\b(?:both (?=eyes|sides|\w+ (?:od|os|ou)\b)|one (?=(?:drop|day|week|month|year|time|tablet|pill|capsule|gram|hour)\b))", I)      # numbers and eyes, not words that point back
# Words that point back at the note or change something. BACK is fine where the filed value says it itself ("No cells or flare").
REFERS = re.compile(diagnoses.FIX.pattern + r"|\b(?:cancel\w*|instead|in place|rather than|wrong|mistake\w*|incorrect|swap\w*|switch\w*|replac\w*|revers\w+|opposite|undo|forget|ignore|disregard|remov\w*|"
                    r"delet\w*|strike|take (?:out|off|back)|other|same|former|latter|previous\w*|earlier|above|before|as well|too|only|both|another|again|still|but|except|because|since|if|unless|until)\b", I)
BACK = re.compile(r"\b(?:no|not|never|none|without|nothing|it|its|that|this|these|those|them|one|ones|skip|leave|longer|change\w*|make)\b|n['’]t\b", I)
CHANGE = re.compile(r"\b(?:stop\w*|discontinu\w*|quit\w*|hold\w*|taper\w*|wean\w*|paus\w*|postpon\w*|defer\w*|delay\w*|cut|reduc\w*|increas\w*|decreas\w*|lower|raise|finish\w*|resum\w*|restart\w*|skip\w*|"
                    r"sooner|later|wait\w*|off|down|drop(?:ped|ping)?|up to|half|double|continu\w*|keep|chang\w*|adjust\w*|extend\w*|shorten\w*)\b", I)
# "the drops", "her steroid", "laser": what a note's lines are called without their names
GENERIC = re.compile(r"\b(?:drops?|gtts?|meds?|medicines?|medications?|steroids?|antibiotics?|regimen|treatments?|therapy|injections?|shots?|laser|surgery|imaging|scans?|tests?|testing|referrals?|orders?|appointments?|visits?)\b", I)
NAMED = re.compile(r"\b(?:the|all|any|her|his|their|current|present|existing)\s+(?:\w+\s+)?" + GENERIC.pattern[2:], I)
FILLER = re.compile(r"(?:\W*\b(?:ok(?:ay)?|um+|uh+|so|and|also|alright|all right|good|great|thanks?|thank you|that(?:'s| is| will be) (?:all|it|everything)|done)\b)*\W*", I)
OPENS = re.compile(r"^\W*(?:(?:" + diagnoses.FIX.pattern + r")\W*)+", I)
SAID = set("also please add note her him his their have get will want like need again plan assessment impression".split())
# Words that carry nothing a note would miss
SMALL = set("""both a an the and of in on at to for with is are was were has have had be been i we she he her him his their they patient pt also please add note there see seen saw found noticed shows show showing
    plan assessment impression diagnosis diagnoses finding findings exam start starts started order refer referral get obtain schedule send set up prescribe begin perform performed done given gave will would should
    want need needs right left od os ou eye eyes bilateral as well my me us our just forgot mention mentioned okay ok um uh so patient's today's return follow back come recheck visit appointment day days week weeks month months year years""".split())
LABELS = {"lids": "lid lids eyelid eyelids lash lashes", "conjunctiva": "conjunctiva conj conjunctival", "cornea": "cornea corneal", "anterior_chamber": "anterior chamber ac", "iris": "iris", "lens": "lens lenses",
          "vitreous": "vitreous vitreal", "macula": "macula macular maculae", "optic_nerve": "optic nerve nerves disc discs cup ratio", "vessels": "vessel vessels vascular", "periphery": "periphery peripheral retina",
          "pupils": "pupil pupils", "visual_fields": "visual field fields confrontation", "eom": "motility extraocular muscles movements eom", "refraction": "refraction mrx manifest glasses prescription rx sphere cylinder axis add"}
# A structure named by its own name. (Not "retina": the macula and the periphery are both called that.)
PLACES = {k: re.compile(x, I) for k, x in {"lids": r"\b(?:lids?|eyelids?|lash\w*)\b", "conjunctiva": r"\bconjunctiva\b", "cornea": r"\bcornea\b", "anterior_chamber": r"\banterior chamber\b", "iris": r"\biris\b|\brubeosis\b",
          "lens": r"\blens\b|\bcataract\w*", "vitreous": r"\bvitreous\b(?! (?:detach|hem|haem|cell))", "macula": r"\bmacular?\b", "optic_nerve": r"\boptic (?:nerves?|discs?)\b", "vessels": r"\bvessels?\b", "periphery": r"\bperiphery\b"}.items()}
PLACED = re.compile(r"\b(?:lids?|conjunctiva|cornea|iris|lens|vitreous|macula|optic nerve|periphery|vessels)\s+(?:od|os|ou|right|left)\b", I)
SECOND = re.compile(r"(?:\band\b|\bthen\b|,)\s*(?:(?:also|then|please|we'?ll|will)\s+)*(?:(?:start|stop|begin|continue|add|order|refer|get|schedule|increase|decrease|switch|give|prescribe|return|inject)\b|\w+(?: \w+)? \d[\d.]* ?(?:mg|mcg|g|grams?|tablets?)\b|\w+ (?:one|two) (?:grams?|tablets?)\b)", I)
WATCH = re.compile(r"\b(?:observ\w*|watch\w*|monitor\w*|no (?:further )?treatment|nothing)\b", I)
PSEUDO = re.compile(r"\b(?:pc ?iol|iol|pseudophak\w*|aphak\w*|intraocular lens)\b", I)
# Assessments that speak of one thing: a second one beside the first can contradict it
KIN = [re.compile(x, I) for x in (r"glauc|hypertens|suspect|cupping", r"catarac|phaki|intraocular lens|\biol\b|sclero|capsul", r"macul|\bamd\b|drusen|neovasc|edema|\bdme\b", r"retinopath|diabet",
                                  r"iritis|uveitis|inflam", r"kerat|ulcer|abrasion|cornea", r"dry eye|bleph|meibom", r"detach|\btear\b|\bhole\b")]
WELL = re.compile(r"\b(?:healthy|normal|resolv\w*|unremarkable|improv\w*|wors\w*|stable|better|gone|clear\w*|history|post|likely|possib\w*|probab\w*|rule|versus|vs)\b", I)


@dataclass
class Steps:
    findings: dict = field(default_factory=dict)       # exam field -> value, into a free place
    texts: dict = field(default_factory=dict)          # assessment / plan: words to put at the end
    lines: dict = field(default_factory=dict)          # list -> lines
    follow_up: str | None = None
    conflicts: list = field(default_factory=list)      # {field, old, new, list?}: what the physician decides, with the two values


def _flat(t) -> str:
    return " ".join((t or "").split())


def _same(a, b) -> bool:
    return sr.words(str(a or "")) == sr.words(str(b or ""))


def _join(old, new) -> str:
    return f"{old.strip().rstrip('.;')}. {new}" if (old or "").strip() else new


def _parts(text) -> list[str]:
    return [p for x in re.split(r"[.;,\n]+", text or "") if (p := " ".join(sr.words(x)))]


def _holds(old, new) -> bool:
    """Every part of `new` stands in `old` as a part of its own ("start Diamox" is not in "do not start Diamox")."""
    return bool(_parts(new)) and set(_parts(new)) <= set(_parts(old))


def new_words(now: str, was: str) -> str | None:
    """What was said after `was` (with its line breaks), or None when the earlier dictation itself was changed."""
    was, n = (was or "").split(), 0
    for m in re.finditer(r"\S+", now or ""):
        if n == len(was):
            return now[m.start():].strip() if was else None
        if m[0] != was[n]:
            return None
        n += 1
    return None


_LEAD = re.compile(r"((?:assessment|impression|diagnos[ei]s|plan|exam(?:ination)?|slit lamp(?: exam)?|dilated exam|fundus(?: exam)?|a/p)\s*:)\s*", I)
_NO_LINK = {"right", "left", "both", "eye", "eyes", "od", "os", "ou", "the", "a", "an", "and", "in", "of", "on", "for", "with", "to", "is", "at", "patient"}


def _pieces(text: str) -> list[tuple[str, str, int]]:
    """(how it is compared, as written, where its sentence begins) of each sentence, a heading apart from what stands behind it. Only case, spaces and the full stop do not count:
    "2.00" is not "-2.00", and "? POAG" is not "POAG"."""
    out, sign, at = [], "", 0
    for a, b in sr.sentences(text or ""):
        t = _flat(text[a:b]); m = _LEAD.match(t); a = at if sign else a
        for x in (m[1], t[m.end():]) if m else (t,):
            x = _flat(f"{sign} {x}"); k = re.sub(r"[\s.;,]+$", "", x).lower()
            if sign := x if k and not re.search(r"\w", k) else "":      # "? POAG": the sign belongs to what stands behind it
                at = a
                continue
            out += [(k, x, a)] if k else []
    return out + ([(sign, sign, at)] if sign else [])


def changed_words(now: str, was: str) -> tuple[str, list[tuple[str, str]]]:
    """The dictation as it stands now beside the one the note was made from: (what was said after its end, [(what stood there, what stands there now)]). Only the end is new. Whatever
    was changed, moved, taken out or put in above it is never read again: read beside the note it brought the old eye back, or both, or missed the sentence behind it that took it back.
    Nor is the end, when it may belong to such a place, says once more what stands above, or goes on with the last sentence."""
    one, two = _pieces(was), _pieces(now)
    ops = [x for x in difflib.SequenceMatcher(None, [k for k, *_ in one], [k for k, *_ in two], autojunk=False).get_opcodes() if x[0] != "equal"]
    words = lambda ps: {w for k, *_ in ps for w in re.findall(r"\w+", k) if w not in _NO_LINK}      # noqa: E731
    say = lambda ps: " ".join(t for _, t, _ in ps)      # noqa: E731
    new, changed, gone = "", [], set()
    for op, i, j, k, n in ops:
        if op == "insert" and i == len(one):
            if not words(two[k:n]) & gone and not any(x[0] in {y[0] for y in one} and words([x]) and x[0][-1] != ":" for x in two[k:n]):
                new = now[two[k][2]:].strip()
                continue
        changed.append((say(one[i:j]), say(two[k:n])))
        gone |= words(one[i:j]) - words(two[k:n])
    return new, changed


def _meet(a: str, b: str) -> bool:
    """Two lines that can be about one eye (OU and "no eye given" are about both)."""
    return a == b or bool({a, b} & {"OU", "NA"})


def _apart(a: str, b: str) -> bool:
    """Two different tests of one family: "OCT macula" and "OCT optic nerve"."""
    return any(x and y and not x & y for _, ctx, names, _ in order_details.GROUPS for x, y in [(order_details._names(names, a), order_details._names(names, b))] if not ctx or ctx.search(a) and ctx.search(b))


def _tests(title: str) -> set[str]:
    return {n for n, rx in coverage.ORDER_RX if rx.search(title)} | coverage._services(title)


# list -> (the lines of a note, are two lines the same line, do they compete for one place, how a line reads)
LISTS = {
    "medications": (lambda n: n.medications, lambda a, b: a.eye == b.eye and _same(a.name, b.name) and _same(a.sig, b.sig),
                    lambda a, b: _meet(a.eye, b.eye) and directions.same_drug(a.name, b.name), lambda m: f"{m.name} {m.eye} {m.sig}"),
    "orders": (lambda n: n.orders, lambda a, b: (a.kind, a.eye) == (b.kind, b.eye) and _same(a.title, b.title),
               lambda a, b: _meet(a.eye, b.eye) and not _apart(a.title, b.title) and (_same(a.title, b.title) or bool(_tests(a.title) and _tests(a.title) == _tests(b.title))), lambda o: o.title + (f" ({o.eye})" if o.eye != "NA" else "")),
    "procedures": (lambda n: n.billing.procedures, lambda a, b: a.code == b.code and sorted(a.modifiers) == sorted(b.modifiers),
                   lambda a, b: a.code == b.code, lambda c: f"{c.description or c.code} {'-'.join([c.code, *c.modifiers])}"),
    "diagnostics": (lambda n: n.billing.diagnostics, lambda a, b: a.code == b.code, lambda a, b: False, lambda c: f"{c.description or c.code} {c.code}"),
    "icd10_codes": (lambda n: n.billing.icd10_codes, lambda a, b: (a.code, a.eye) == (b.code, b.eye), lambda a, b: a.code[:3] == b.code[:3] and _meet(a.eye, b.eye),
                    lambda d: f"{d.code} {d.description}" + (f" ({d.eye})" if d.eye != "NA" else "")),
}


def _equal(a: list[int], b: list[int]) -> bool:
    """The same return visits, also in other units (8 weeks, 2 months)."""
    return bool(a) and len(a) == len(b) and all(map(returns.same_visit, a, b))


def _name(kind: str, x) -> str:
    return x.name if kind == "medications" else x.title if kind == "orders" else x.description or x.code


_NORM = r"(?:entirely |completely |all )?(?:normal|unremarkable|within normal limits|wnl)(?: (?:in |for )?(?:both eyes|ou|bilaterally))?"
THE_REST = re.compile(rf"(?:and )?(?:(?:the )?(?:rest|remainder) of (?:the|his|her) (?:eye )?exam(?:ination)?(?: is| was)?(?: otherwise)? {_NORM}|(?:the )?(?:(?:eye |dilated |fundus |slit lamp )?exam(?:ination)?|(?:anterior|posterior) segment|fundus|slit lamp)(?: is| was)? otherwise(?: is)? {_NORM}|"
                      rf"otherwise,? (?:the )?(?:eye )?exam(?:ination)?(?: is| was)? {_NORM}|(?:(?:everything|all) else|all other findings)(?: is| are| was| were| looks)? {_NORM})(?:,? except(?: for)? .*)?", I)


def _only_the_rest(quote: str, said: str) -> bool:
    """Does "normal" mean the rest only? Not beside another "normal" ("macula OD normal and the rest is normal" may correct what stands there)."""
    around = next((said[a:z] for a, z in sr.sentences(said) if quote in said[a:z]), None)
    return bool(THE_REST.fullmatch(quote.strip(" .;,"))) and around is not None and not re.search(rf"{normal_exam.NORMAL.pattern}|{normal_exam.VAGUE.pattern}", around.replace(quote, " ", 1), I)


def _plainly_normal(finding: str, structure: str) -> bool:
    """"clear" beside "normal" is no contradiction; a flat chamber or a cup of 0.9 may be one."""
    return agreement.is_normal(finding, structure) and not re.search(r"\d", finding) and not (structure == "anterior_chamber" and re.search(r"\bflat\b", finding, I))


def compare(mine, more: scribe.ScribeResult, added: str, earlier: str, ai: scribe.ScribeResult, above: str = "") -> Steps:
    """What of `more` (the new words, structured) fits into the note as the physician has it, and what meets something that stands there. A model may
    report the earlier dictation once more: what the old draft held already counts only if the new words name it. above: the earlier dictation as it reads now, when it was changed."""
    st, said, stems = Steps(), scribe._norm(added), _stems(added)
    quotes: dict[str, list[str]] = {}
    for e in more.evidence:
        quotes.setdefault(e.field, []).append(scribe._norm(e.quote))
    swept = normal_exam.covered(more)                                    # "normal" from one sentence about many structures
    # and what it fills when the earlier dictation is read with it, then also the assessment as the physician has it (typed by hand)
    def normal(k: str, last: str = "") -> bool:
        return all(getattr(filled(t, last).findings, k) == "normal" for t in {earlier, above or earlier})      # a finding just written into the text above is not "the rest" either

    @functools.cache
    def filled(before: str, last: str):
        r = ai.model_copy(deep=True, update={"findings": mine.findings.model_copy()})
        normal_exam.fill(r, f"{before.rstrip()}\n{last}{added}", scribe.Evidence)
        return r
    for k, new in more.findings.model_dump().items():
        old, qs, first = getattr(mine.findings, k), quotes.get(k, []), getattr(ai.findings, k)
        if not new or k not in TEXTS and qs and not any(q in said for q in qs) and any(q in scribe._norm(earlier) for q in qs):
            continue                                                     # nothing, or the earlier dictation read out again
        if k in TEXTS:
            kept = [t for a, z in sr.sentences(new) if (t := new[a:z].strip()) and _stems(t) and len(_stems(t) & stems) * 2 >= len(_stems(t)) and not _holds(old, t)]
            if kept:
                st.texts[k] = " ".join(kept)
            continue
        if not qs and _same(first, new) and not _label(k) & set(sr.words(added)):
            continue
        if old and k in swept and (_plainly_normal(old, sr.family(k)) or any(_only_the_rest(q, said) for q in qs)):
            continue                                                     # "Exam normal" beside "clear"; "the rest of the exam is normal": what stands there is not the rest
        if not old and k in swept and not normal(k, f"Assessment: {mine.findings.assessment_text or ''}\n"):
            if first or normal(k):          # taken out by hand, or against the assessment typed by hand: both are asked about
                st.conflicts.append({"field": k, "old": "", "new": new, "was": "nothing", "say": new})
            continue                                                     # "Trace cell right eye." was said before: it stays empty and normal_exam asks
        new = OPENS.sub("", new) or new                                  # "Sorry, 3+ NS" is filed without the "sorry": the sentence is asked about
        if _same(old, new) and first and not _same(first, new):
            continue                                                     # the physician's own value already (typed, or taken from an earlier question): the draft's differs, and that is answered
        if not old and first and not any(q in said for q in qs) and not _label(k) & set(sr.words(added)):
            st.conflicts.append({"field": k, "old": "", "new": new, "was": "nothing (you took it out)", "say": new})      # the earlier dictation once more, in other words
        elif not old or _same(old, new):
            st.findings[k] = new
        else:
            st.conflicts.append({"field": k, "old": old, "new": new, "was": old, "say": new})
    for name, (of, same, rival, say) in LISTS.items():
        for new in of(more):
            again, title = [x for x in of(ai) if same(x, new)], _name(name, new)
            named = _stems(title) & stems or _things(title) & _things(added)
            if not named and (again or name in ("medications", "orders") and any(rival(x, new) or _heavy(_name(name, x)) & _heavy(title) for x in of(ai))):
                continue                                                 # the earlier dictation, repeated (also in other words)
            if any(same(x, new) for x in of(mine)):
                st.lines.setdefault(name, []).append(new)                # already there: the draft gets it too, the note does not change
                continue
            old = [x for x in of(mine) if rival(x, new)]
            again = again or not named and [x for x in of(ai) if rival(x, new)]      # a code of the draft in another shape (67028-RT, now 67028-RT-59)
            out = name == "icd10_codes" and not named and any(not any(same(x, y) for y in of(mine)) for x in of(ai))      # a code nobody named, where the physician took one out
            if old or again or out or not named and name in ("medications", "orders"):      # again: the physician took it out; not named: the new words say nothing of it
                st.conflicts.append({"list": name, "old": old[0].model_dump() if len(old) == 1 else None, "new": new.model_dump(),
                                     "was": "; ".join(say(x) for x in old) or ("nothing (you took it out)" if again else "nothing (you took a diagnosis out)" if out else "nothing"), "say": say(new)})
            else:
                st.lines.setdefault(name, []).append(new)
    if new := (more.follow_up and AS_A_CHANGE.sub("Return in ", more.follow_up, count=1)):
        days = lambda t: returns.named_visits(t, field=True)      # noqa: E731
        had, of_old = (mine.follow_up or "").strip(), _same(ai.follow_up, new) or _equal(days(ai.follow_up), days(new))
        if not _heavy(new) & _heavy(added) and not {round(x) for x in days(new)} & {round(x) for x in days(added)} or _same(had, new) or _holds(had, new) or _equal(days(had), days(new)):
            pass                                                         # not in the new words, or it stands there (other words around it: doubts)
        elif not had and not of_old:
            st.follow_up = new
        else:
            st.conflicts.append({"field": "follow_up", "old": mine.follow_up, "new": new, "was": had or "nothing (you took it out)", "say": new})
    # What a question shows is not written into the plan at the same time: "Keep" would leave the refused words there.
    if plan := st.texts.get("plan_text"):
        asked = [c["say"] for c in st.conflicts if c.get("list") in ("medications", "orders") or c.get("field") == "follow_up"]
        plan = " ".join(plan[a:z].strip() for a, z in sr.sentences(plan) if not any(_stems(plan[a:z]) & _stems(x) and (_things(plan[a:z]) & _things(x) or returns.named_visits(x, field=True) and returns.named_visits(plan[a:z], field=True)) for x in asked))
        st.texts["plan_text"] = plan
        if not plan:
            del st.texts["plan_text"]
    return st


def _label(k: str) -> set[str]:
    return set(LABELS.get(re.sub(r"_(?:od|os)$", "", k), "").split())


def apply(note, st: Steps, more=None):
    """A copy of a note (the AI draft or the physician's) with the additions. more: also take over the words behind them (the AI draft)."""
    out = note.model_copy(deep=True)
    for k, v in st.findings.items():
        setattr(out.findings, k, v)
    for k, v in st.texts.items():
        if not _holds(getattr(out.findings, k), v):
            setattr(out.findings, k, _join(getattr(out.findings, k), v))
    for name, new in st.lines.items():
        lines = LISTS[name][0](out)
        lines += [x.model_copy(deep=True) for x in new if not any(LISTS[name][1](y, x) for y in lines)]
    if st.follow_up:
        out.follow_up = st.follow_up
    if more:
        out.evidence = [e for e in out.evidence if e.field not in st.findings] + [e for e in more.evidence if e.field in st.findings or e.field in st.texts]
    return out


def _heavy(text: str) -> set[str]:
    """The words of a text that carry something, cut to five letters like _tokens."""
    return _tokens(" ".join(w for w in sr.words(_spaced(text)) if w not in SMALL))


def _spaced(text: str) -> str:
    return re.sub(r"(?<=[a-z])/", " ", text or "", flags=I)


def _stems(text: str) -> set[str]:
    return {w[:5] for w in sr.content(text) if w not in SAID and len(w) > 1}


def _things(text: str) -> set[str]:
    """The drugs, tests and referrals a text names."""
    return {n for n, rx in L.MED_RE if rx.search(text)} | {n for n, rx in coverage.ORDER_RX if rx.search(text)} | ({"referral"} if re.search(r"\breferr?(?:al|ed|ing)?\b", text, I) else set())


def _eyes(text: str) -> set[str]:
    out = set()
    for rx, eyes in ((r"\b(?:od|right)\b", {"OD"}), (r"\b(?:os|left)\b", {"OS"}), (r"\b(?:ou|both (?:eyes|sides)|bilateral\w*|each eye|either eye)\b", {"OD", "OS"})):
        if re.search(rx, text, I):
            out |= eyes
    return out


def _tokens(text: str) -> set[str]:
    return {w.rstrip("+")[:5] for w in sr.words(_spaced(text)) if len(w) > 1 or w.isdigit()}


def doubts(added: str, more: scribe.ScribeResult, mine, st: Steps, earlier: str, on_file: dict | None = None) -> list[tuple[str, bool]]:
    """The sentences of the new words that need the physician's eye: every one that is not wholly accounted for by what was filed (or is shown in a question).
    True: it may change what stands in the note; False: it only has no place there."""
    out = []
    shown = st.conflicts
    exam = [(k, v) for k, v in [*st.findings.items(), *((c["field"], c["new"]) for c in shown if c.get("field") not in (None, "follow_up")),
                                    *((k, v) for k, v in more.findings.model_dump().items() if v and k not in TEXTS and _same(getattr(mine.findings, k), v))]]
    quotes = [(e.field, e.quote) for e in more.evidence]
    # (words, eyes, what kind) of everything the new words brought, where it now stands or is asked about
    pool = [(_tokens(v) | {w[:5] for w in _label(k)}, {k[-2:].upper()} if k[-3:] in ("_od", "_os") else _eyes(v), "exam", v) for k, v in exam]
    new = {n: st.lines.get(n, []) for n in LISTS}
    for n, xs in new.items():
        for x in xs:
            eye = getattr(x, "eye", None) or {"RT": "OD", "LT": "OS", "50": "OU"}.get(next(iter(x.modifiers), ""), "NA") if hasattr(x, "modifiers") else x.eye
            pool.append((_tokens(LISTS[n][3](x)), {"OD", "OS"} if eye == "OU" else {eye} - {"NA"} or _eyes(LISTS[n][3](x)), n, LISTS[n][3](x)))
    pool += [(_tokens(c["say"]), _eyes(c["say"]) | ({"OD", "OS"} if (c["new"] if c.get("list") else {}).get("eye") == "OU" else {(c["new"] if c.get("list") else {}).get("eye")}) - {None, "NA"}, "asked", c["say"])
             for c in shown if c.get("list") or c.get("field") == "follow_up"]
    for k in TEXTS:
        t = getattr(more.findings, k)
        pool += [(_tokens(p), _eyes(p), k, p) for a, z in sr.sentences(t or "") for p in [t[a:z]] if _holds(st.texts.get(k), p) or _holds(getattr(mine.findings, k), p)]
    if more.follow_up and (st.follow_up or _same(mine.follow_up, more.follow_up)):
        pool.append((_tokens(more.follow_up), _eyes(more.follow_up), "follow_up", more.follow_up))
    elif more.follow_up and _equal(returns.named_visits(mine.follow_up, field=True), returns.named_visits(more.follow_up, field=True)):
        pool.append((_tokens(mine.follow_up or "") & _tokens(more.follow_up) | {w for w in sr.words(more.follow_up) if w.isdigit()}, set(), "follow_up", mine.follow_up or ""))
    lines = [(n, x) for n in ("medications", "orders", "procedures", "diagnostics") for x in LISTS[n][0](mine)]
    note = " ; ".join([mine.findings.assessment_text or "", mine.findings.plan_text or "", mine.follow_up or "", *(LISTS[n][3](x) for n, x in lines)])
    # names that may be said although the note holds them: the line is there as said, stands for the other eye, or a question shows both
    may = set().union(*(_things(_name(n, x)) for n in ("medications", "orders", "diagnostics") for x in new[n] if any(m == n and set() < _things(_name(n, x)) <= _things(_name(m, y)) for m, y in lines)),
                      *(_things(c["say"].split(" in place")[0]) for c in shown if c.get("list")))
    swept = normal_exam.covered(more)
    whole_exam = {scribe._norm(q).strip(" .;") for f, q in quotes if f in swept}
    sigs = " ; ".join(m.sig.replace(m.name, " ") for m in more.medications)
    before = set(treatments.heard(earlier))
    dx = " ; ".join([mine.findings.assessment_text or "", *(d.description for d in mine.billing.icd10_codes)])
    for a, z in sr.sentences(added):
        s = added[a:z].strip()
        if not s or FILLER.fullmatch(s) or unchanged.claims(earlier.rstrip() + "\n" + added) and unchanged.whole(added, s) or any(_holds(getattr(mine.findings, k), re.sub(r"^\W*(?:assessment|plan|impression)\W+", "", s, flags=I)) for k in TEXTS) or refraction.is_shown(s, mine.findings, on_file) \
                or test_results.is_shown(s, earlier.rstrip() + "\n" + added, {**mine.findings.model_dump(), **st.findings}):
            continue                                                     # small talk, "exam unchanged" (asked about with the last exam's lines), it stands there word for word, or the question about the glasses numbers shows it
        rest = OPENS.sub("", s) if any(_heavy(c["say"]) & _heavy(s) for c in shown) else s      # "Actually, lens OS 3+": the question about the lens shows it already
        points = BOTH.sub(" ", rest)
        if scribe._norm(s).strip(" .;") in whole_exam and not (REFERS.search(points) or CHANGE.search(points) or _things(points)):
            continue                                                     # "Exam normal except ...": filled in, and what it leaves open normal_exam asks about itself
        toks = _heavy(rest)
        mine_ = [x for x in pool if x[0] & toks]
        have = set().union(*(x[0] for x in mine_))
        # a finding may be worded otherwise than it was said ("two plus nuclear sclerosis"): the part of the sentence that names it, as cited
        for part in re.split(r"[,;]|\b(?:and|but)\b", rest):
            if any(x[2] == "exam" and x[0] & _tokens(part) for x in mine_) and any(_tokens(part) <= _tokens(q) for _, q in quotes) and not _things(part) and not GENERIC.search(part):
                have |= _tokens(part)
        have |= {w[:5] for w in sr.words(rest) if treatments.heard(w)} if any(x[2] in ("procedures", "asked") for x in mine_) else set()
        if any(x[2] == "procedures" for x in mine_):
            have |= {"today", "injec"}
        exact = _tokens(" ".join(x[3] for x in mine_ if x[2] == "exam"))
        fresh = [x for x in mine_ if x[2] == "medications"]
        sig = _tokens(" ".join(x[3] for x in fresh))
        filed = {re.sub(r"_(?:od|os)$", "", k) for k, v in exam if (_tokens(v) | {w[:5] for w in _label(k)}) & toks}
        dx_here, own = any(x[2] == "assessment_text" for x in mine_), [LISTS[n][3](x) for n in ("medications", "orders") for x in new[n] if _tokens(LISTS[n][3](x)) & toks]
        eyes = [e for e in (r"\b(?:od|right)\b", r"\b(?:os|left)\b", r"\b(?:ou|both eyes|bilateral\w*|each eye)\b") if re.search(e, rest, I)]
        changes = bool(
            _eyes(rest) - set().union(*(x[1] for x in mine_)) and mine_                           # an eye nothing was filed for
            or REFERS.search(points)
            or any(not (_tokens(m[0]) <= exact) for m in BACK.finditer(points))
            or any(not (fresh and _tokens(m[0]) <= sig) for m in CHANGE.finditer(rest))
            or (NAMED if fresh else GENERIC).search(rest) and lines and not any(x[2] in ("procedures", "asked") for x in mine_) and not any(GENERIC.search(_name("orders", o)) for o in new["orders"])
            or _things(rest) & _things(note) - may or _things(sigs) & _things(rest) & _things(note)
            or set(treatments.heard(rest)) - before and any(n == "procedures" for n, _ in lines) and new["procedures"]
            or filed and ({k for k, rx in PLACES.items() if rx.search(rest)} - filed or len(eyes) > 1 and "(?:ou" in eyes[-1])      # one structure's words in another's field, or one eye's in both
            or dx_here and PLACED.search(re.sub(r"^\W*assessment\W+", "", rest, flags=I))
            or any(SECOND.search(x) for x in own)                                                 # two instructions in one line
            or WATCH.search(rest) and (lines or mine.findings.plan_text) and any(x[2] == "plan_text" for x in mine_)
            or re.search(r"\bcataract|\bphaco", rest, I) and any(PSEUDO.search(getattr(mine.findings, f"lens_{e.lower()}") or "") for e in _eyes(rest) or {"OD", "OS"})
            or dx_here and dx.strip(" ;") and (WELL.search(rest) or _heavy(rest) & _tokens(dx) or any(k.search(rest) and k.search(dx) for k in KIN))
            and not (_eyes(rest) and _eyes(dx) and not _eyes(rest) & _eyes(dx)))
        if changes or toks - have or _eyes(rest) - set().union(*(x[1] for x in mine_)):           # the last two: a word or an eye that is nowhere
            out.append((s, changes))
    return out


def ask(items: list[scribe.ReviewItem], kind: str, fld: str, message: str) -> None:
    """Add one question. One id is one question, so a message for an id that is there already joins it (never twice, never dropped)."""
    at = next((n for n, i in enumerate(items) if (i.kind, i.field) == (kind, fld)), None)
    if at is None:
        items.append(scribe.ReviewItem(kind=kind, field=fld, message=message, code=CODE))
        return
    parts = items[at].message.split(" | ")
    parts += [p for p in message.split(" | ") if p not in parts]
    codes = [*(items[at].code or "").split(","), CODE]
    items[at] = items[at].model_copy(update={"message": " | ".join(parts), "code": ",".join(dict.fromkeys(codes))})


# "Change the follow-up to 3 months": what the box holds afterwards is "Return in 3 months"
AS_A_CHANGE = re.compile(r"^\W*(?:(?:actually|please|sorry|and|let's)\W+)*(?:change|make|move|set|switch)\s+(?:the |her |his |their )?(?:follow[- ]?up|return|next)(?: visit| appointment)?\s+(?:to |at |in )?(?:in )?(?=(?:about )?(?:\d|one|two|three|four|five|six|seven|eight|nine|ten|twelve|a )\s?)", re.I)
VERB = re.compile(r"^\W*(?:(?:plan|please|we will|i will|will|to)\W+)*(?:(?:start|begin|continue|use|order|obtain|get|refer(?:\s+to)?|schedule|repeat|return|follow[- ]up|recheck)\b\W*(?:in\s+)?)?", I)


PLAIN_VISIT = re.compile(r"\d+(?: to \d+)? (?:days?|weeks?|months?|years?)")      # "return 6 months": nothing else would be lost with the sentence


def _in_plan(c: dict, plan: str) -> dict:
    """The sentence of the plan that says the old value too: taking the new one must not leave it there unseen. plan_new: that sentence with the new
    value, only when it says the old one and nothing else; any other sentence is the physician's to edit (rewriting only the interval inside one hit
    the wrong sentence and "1.5 years")."""
    fld, lst = c.get("field"), c.get("list")
    if fld not in (None, "follow_up") or lst not in (None, "medications", "orders"):
        return {}
    title = lambda v, x: v.get("title") if lst == "orders" and v else x      # noqa: E731
    was, say = title(c["old"], c["was"]), title(c.get("new"), c["say"])
    bare = lambda t: sr.words(VERB.sub("", t, count=1))      # noqa: E731
    found = []
    for a, z in sr.sentences(plan):
        t = plan[a:z].strip().rstrip(".;")
        if not (returns.named_visits(t, field=True) if fld else _things(t) & _things(c["say"])) or set(bare(t)) <= set(sr.words(say)):
            continue                                                     # about something else, or as true of the new value
        only = PLAIN_VISIT.fullmatch(" ".join(bare(t))) and returns.named_visits(t, field=True) == returns.named_visits(was, field=True) if fld else bare(t) == bare(was)
        found.append((t, VERB.match(t)[0] + VERB.sub("", say, count=1) if c["old"] and only else None))
    if not found:
        return {}
    back = [x for x in found if re.search(r"\b(?:return|follow|back|see|rtc|recheck|visit)\b", x[0], I)]
    t, new = next((x for x in found if x[1]), (back or found)[-1])
    return {"plan": t, "plan_new": new if sum(returns.named_visits(x[0], field=True) == returns.named_visits(was, field=True) for x in back) < 2 else None}          # said twice: one press would leave the other sentence


def _kind(finding: str) -> set[str]:
    """What a finding is, without its grade: 3+ NS and 4+ NS are the same thing."""
    return {w for w in sr.words(finding) if not w[0].isdigit()}


def question(st: Steps, unclear: list[tuple[str, bool]], review: list[scribe.ReviewItem], stands, asked: set, ai, taken: dict, plan: str, answered: set) -> list[dict]:
    """Put the open points into the review; returns the choices behind them for the screen's buttons ({kind, field} names the item).
    asked: the messages that were there before. stands(kind, field) -> the item as the physician will see it for the note as it is now, if there is one:
    where one of the other checks asks about the same thing already, the choice is attached to that question instead of asking twice."""
    picks = []
    for c in st.conflicts:
        fld, lst, item = c.get("field"), c.get("list"), None
        there = _in_plan(c, plan)
        clear = not there or there["plan_new"] is not None             # otherwise the question must outlive the new value, and other checks' questions do not
        if fld and fld != "follow_up":
            msg = said = f"{fld}: the note says \"{c['old'] or 'nothing'}\", the words added later say \"{c['new']}\""
            for n in range(2, 99):                       # the same words once more, after an answer: a question of its own
                if msg not in asked:
                    break
                msg = f"{said} (said {n} times)"
            # an earlier question of ours about this finding is over once it was answered or the note holds its value, never because the note changed otherwise
            over = lambda i, m: ours(m) and (f"{i.kind}:{i.field}|{m}" in answered or _holds(c["old"], ours(m)))      # noqa: E731,B023
            ours = lambda m: (x := re.match(rf'{fld}: the note says ".*", the words added later say "(.*)"', m)) and x[1]      # noqa: E731,B023
            # what this question says better: the same words, asked about by another check; and an earlier question of ours about the same thing (3+ NS, now
            # 4+ NS). Another finding there (2+ SPK, now a pterygium) stays a question of its own.
            also = lambda m: m.startswith(f"{fld}: also dictated \"") and m not in asked or bool(ours(m)) and _kind(ours(m)) == _kind(c["new"])      # noqa: E731,B023
            at = next((n for n, i in enumerate(review) if i.field == fld and i.kind in scribe.BLOCKING and any(also(m) or over(i, m) for m in i.message.split(" | "))), None)
            rest = [m for m in review[at].message.split(" | ") if not also(m) and not over(review[at], m)] if at is not None else []
            if at is not None and any(map(ours, rest)):
                review[at] = review[at].model_copy(update={"message": " | ".join(rest)})
                at = None
            own = at is None and any((i.kind, i.field) == ("contradiction", fld) and any(map(ours, i.message.split(" | "))) for i in review)      # still open there: this one is a question of its own
            if at is not None and (stands(review[at].kind, fld) or CODE in (review[at].code or "")):
                item = (review[at].kind, fld)
                review[at] = review[at].model_copy(update={"message": " | ".join([msg, *rest]), "code": CODE})
            else:
                item = ("contradiction", f"added_words[{sr.item_key(c['new'], taken)}]" if own else fld)
                ask(review, *item, msg)
        elif fld:
            if clear and (i := stands("uncertain", "follow_up")) and i.code == coverage.CODE and i.message not in asked and c["old"]:
                item = ("uncertain", "follow_up")
            if clear and c["old"] and (i := stands("contradiction", "follow_up")) and i.message not in asked:      # "corrected later to 3 months": says less than the choice
                item = ("contradiction", "follow_up")
        elif lst == "medications" and c["old"] and clear:
            old, keys = scribe.MedDraft(**c["old"]), {}
            key = next((k for k, m in [(sr.item_key(m.name, keys), m) for m in ai.medications] if m == old), None)      # the draft's own line: its questions are about what stands there
            if key and (i := stands("contradiction", f"medications[{key}]")) and i.message not in asked:
                item = ("contradiction", f"medications[{key}]")
        if item is None:
            label = "Follow-up" if fld else _name(lst, scribe.MedDraft(**c["new"]) if lst == "medications" else type("X", (), {"title": c["new"].get("title"), "description": c["new"].get("description"), "code": c["new"].get("code")}))
            item = ("contradiction", f"added_words[{sr.item_key(label, taken)}]")
            ask(review, *item, f"{label[:50]}: the note says \"{c['was']}\", the words added later say \"{c['say']}\"")
        picks.append({"item": list(item), "was": c["was"], "say": c["say"], **there, **{k: c[k] for k in ("field", "list", "old", "new") if k in c}})
    for s, changes in unclear:
        if not re.search(r"[,;]|\band\b", s, I) and any("stopped_in_dictation" in (i.code or "") and s in i.message and i.message not in asked and stands(i.kind, i.field) for i in review):
            continue                                 # "Stop latanoprost.": the line it stops asks already, in these words
        if not changes and any(i.code == plan_lines.CODE and all(any(scribe._norm(s[a:b]) in scribe._norm(t["words"]) for t in plan_lines.tasks(i.message)) for a, b, _ in plan_lines._parts(s)) for i in review):
            continue                                 # "CT orbits now.": the question about the plan shows it, with a button
        ask(review, "uncertain", f"added_words[{sr.item_key(s, taken)}]", f"Check the note: “{s}” " + ("may change what stands in the note" if changes else NO_PLACE))
    return picks


def _same_directions(a: dict, b: dict) -> bool:
    """The same strength and schedule, only written another way; a length or strength only one of them has is a difference."""
    one, two = f"{a['name']} {a['sig']}", f"{b['name']} {b['sig']}"
    return directions.only_other_words(one, two) and directions.only_other_words(two, one)


def _answered(state: dict) -> set[str]:
    """Which questions were answered: by their own words (one line can have several), or by id where the line is gone and with it the question."""
    done, there = {d["item_id"] for d in state["decisions"] if d["status"] == "resolved"}, {i["item_id"] for i in state["items"]}
    return {f"{i['kind']}:{i['field']}|{m}" for i in state["items"] if i["item_id"] in done for m in i["message"].split(" | ")} | {d["item_id"] for d in state["decisions"] if d["item_id"] not in there}


def merge(ai: scribe.ScribeResult, mine, more: scribe.ScribeResult, *, earlier: str, added: str, whole: str, baseline: dict, before: dict, on_file: dict | None = None, answered: set = frozenset(), before_told=(), changed=()):
    """The two notes with the additions: (AI draft, physician's copy, what came in). Texts are de-identified. before: content["added"] of the old draft.
    answered: "kind:field|message" of the questions that have been answered, and the ids of answered ones about a line that is gone."""
    above = whole.rstrip().removesuffix(added) if changed else earlier      # the earlier dictation as it reads now
    if changed:      # words that were changed or taken out are not offered any more: the question about the text quotes them
        before = {**before, "choices": [p for p in before.get("choices", []) if _flat(p["say"]).lower() not in _flat(earlier).lower() or _flat(p["say"]).lower() in _flat(above).lower()]}
    st = compare(mine, more, added, earlier, ai, above)
    new_ai, new_mine = apply(ai, st, more), apply(mine, st)
    # Items the provider reported itself are kept; what the checks computed is computed again, on the whole dictation. Questions of an earlier
    # addition come back last: scribe.review must not take them for its own.
    pressed = told_mod.of(before_told, mine)
    old_checks = scribe.review(told_mod.less(ai, pressed).model_copy(update={"review": []}), earlier, baseline)
    computed = {(i.kind, i.field, i.message) for i in old_checks}
    earlier_mine = [i for i in ai.review if CODE in (i.code or "").split(",")]
    new_ai.review = [i for i in ai.review if (i.kind, i.field, i.message) not in computed and i not in earlier_mine]
    review = scribe.review(told_mod.less(new_ai, pressed), whole, baseline)
    asked = {m for i in (*ai.review, *old_checks) for m in i.message.split(" | ")}
    came_in = [p["item"] for p in before.get("choices", []) if p.get("list") and p["item"][1].startswith(CODE) and any(x.model_dump() == p["new"] for x in LISTS[p["list"]][0](new_mine))]
    earlier_mine = [i for i in earlier_mine if [i.kind, i.field] not in came_in]      # said once more, and filed this time
    for i in earlier_mine:                                   # in the words the physician saw and may have answered; only what is new joins them
        at = next((n for n, x in enumerate(review) if (x.kind, x.field) == (i.kind, i.field)), None)
        if at is None:
            review.append(i)
        else:
            review[at] = i.model_copy(update={"message": " | ".join([i.message, *(m for m in review[at].message.split(" | ") if m not in asked)])})
    for k, fld, msg in sr.check_truncated(ai, earlier):      # a dictation that broke off in the middle of a word is still broken there when words follow
        ask(review, k, fld, msg)
    taken: dict = {}
    for i in review:
        if m := re.fullmatch(r"added_words\[(.+)#(\d+)\]", i.field or ""):
            taken[m[1]] = max(taken.get(m[1], 0), int(m[2]))
    # What the model itself reports about the new words. One id is one question, so a report whose id is taken (or that names no field) gets its own.
    for i in more.review:
        if i.kind in scribe.BLOCKING and not any(i.message in x.message.split(" | ") for x in review if x.message not in asked):
            own = i.field in scribe.Exam.model_fields and i.field not in TEXTS and not any((x.kind, x.field) == (i.kind, i.field) for x in review)
            ask(review, i.kind, i.field if own else f"added_words[{sr.item_key(i.message, taken)}]", i.message)
    new_ai.review = review
    state = {(i["kind"], i["field"]): i for i in signing.review_submission(new_ai, new_mine.findings, whole, on_file or {}, [], medications=new_mine.medications, orders=new_mine.orders,
                                                                           billing=new_mine.billing, follow_up=new_mine.follow_up, told=pressed)["items"]}
    seen = {(i.kind, i.field, i.message) for i in ai.review}
    # "Sorry, the left eye." right behind a drug is asked about with that drug (scribe_review.medication_issues), once is enough
    odd = [d for d in doubts(added, more, mine, st, earlier, on_file) if not any(i.kind == "laterality" and (i.field or "").startswith("medications[") and f'. {d[0]}", filed as' in i.message for i in review)]
    picks = question(st, odd, review, lambda k, f: next((i for i in review if (i.kind, i.field) == (k, f)), None) if (k, f) in state else None,
                     asked, ai, taken, new_mine.findings.plan_text or "", answered)
    if changed:      # the dictated text itself was changed. Nothing of that is filed or taken out: the physician says what it means for the note
        said = "; ".join(f"“{a}” now reads “{b}”" if a and b else f"“{a}” was taken out" if a else f"“{b}” was put in" for a, b in changed)
        ask(review, "uncertain", f"added_words[{sr.item_key(said, taken)}]", f"Check the note: the dictated text was changed, the note was not. {said}")
    # An open question of an earlier addition that hung on another check's item: when that check now says something else, it is asked in its own name.
    def over(p: dict) -> bool:
        """Answered, the note holds the new value (also in other words), or later words say another value for the same thing. Nothing else ends a question."""
        new, lst = p["new"], p.get("list")
        if ":".join(p["item"]) + "|" + p["message"] in answered or ":".join(p["item"]) in answered:
            return True
        if not lst:
            visit = p["field"] == "follow_up"
            return _holds(new_mine.follow_up if visit else getattr(new_mine.findings, p["field"]), new) or any(q.get("field") == p["field"] and (visit or _kind(q["new"]) == _kind(new)) for q in picks)
        drug = lambda x: x["eye"] == new["eye"] and directions.same_drug(x["name"], new["name"])      # noqa: E731
        if lst == "medications":
            return any(x == new or drug(x) and _same_directions(x, new) for x in (y.model_dump() for y in new_mine.medications)) or any(q.get("list") == lst and drug(q["new"]) for q in picks)
        return any(x.model_dump() == new for x in LISTS[lst][0](new_mine)) or any(q.get("list") == lst and q["old"] == p["old"] and q["new"].get("eye") == new.get("eye") for q in picks)
    for p in before.get("choices", []):
        if not p.get("message") or over(p) or any((i.kind, i.field) == tuple(p["item"]) and p["message"] in i.message.split(" | ") for i in review):
            continue
        if (lst := p.get("list")) and p["old"] and not any(x.model_dump() == p["old"] for x in LISTS[lst][0](new_mine)):      # that line was changed or removed by hand: what stands there now
            of, _, rival, say = LISTS[lst]
            line = {"medications": scribe.MedDraft, "orders": scribe.Order, "icd10_codes": scribe.Diagnosis}.get(lst, scribe.Code)(**p["new"])
            now = [x for x in of(mine) if rival(x, line)]
            p = {k: v for k, v in p.items() if k not in ("plan", "plan_new")} | {"old": now[0].model_dump() if len(now) == 1 else None, "was": "; ".join(map(say, now)) or "nothing"}
        item = ("contradiction", f"added_words[{sr.item_key(p['say'], taken)}]")
        ask(review, *item, f"{(p.get('field') or p['say'])[:50]}: the note says \"{p['was']}\", the words added later say \"{p['say']}\"")
        picks.append({**p, "item": list(item)})
    # "Stop timolol." and then "Start timolol OS": the later words take the place of the open question about the stop, while the old line is still listed
    lines = {(m.name, m.eye) for m in mine.medications}
    for i in old_checks:
        stop = [m for m in i.message.split(" | ") if "stops or holds it" in m]
        if stop and f"{i.kind}:{i.field}|{stop[0]}" not in answered and not any(stop[0] in x.message for x in review):
            keys: dict = {}
            if any(f"medications[{sr.item_key(m.name, keys)}]" == i.field and (m.name, m.eye) in lines for m in ai.medications):
                ask(review, "contradiction", f"added_words[{sr.item_key(stop[0].split(':')[0], taken)}]", stop[0])
    stand = {(i.kind, i.field): i.message.split(" | ") for i in review}
    for p in picks:
        p["message"] = stand[tuple(p["item"])][0]
    came = [{"list": n, "say": LISTS[n][3](x)} for n, xs in st.lines.items() for x in xs if not any(LISTS[n][1](x, y) for y in LISTS[n][0](mine))]
    fields = [k for k in (*st.findings, *st.texts) if getattr(new_mine.findings, k) != getattr(mine.findings, k)] + (["follow_up"] if new_mine.follow_up != mine.follow_up else [])
    nothing = not (fields or came or picks or any(i.kind in scribe.BLOCKING and (i.kind, i.field, i.message) not in seen for i in review))      # the note says it already
    return new_ai, new_mine, {"words": added, "nothing": nothing, "fields": fields, "lines": came,
                              "choices": [p for p in before.get("choices", []) if p.get("message") in stand.get(tuple(p["item"]), []) and p["item"] not in [q["item"] for q in picks]] + picks}


class AddWords(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transcript: str = Field(min_length=1, max_length=20000)      # the whole dictation: what the draft was made from, then the new words
    draft_version: int = Field(ge=1)                             # the AI draft and the saved working copy the words are added to
    working_revision: int = Field(ge=1)
    chart_ok: list[str] | None = Field(None, max_length=100)     # as in /process
    known: int | None = Field(None, ge=0)     # spoken_words.Words.known: how old the text on that screen is


def _answer(conn, e, ai_row, row) -> dict:
    return {"draft": {**ai_row["content"], "draft_version": ai_row["version"], "transcript": ai_row["transcript"]}, **pd._body(conn, e, ai_row, row)}


@app.post("/encounters/{encounter_id}/add-words")
def add_words(encounter_id: UUID, body: AddWords, user=Depends(auth.require_role("provider")), conn=conn_for):
    all_written(body.transcript)
    e = _own_open_encounter(conn, encounter_id, user, lock=False)       # no lock across the (slow) AI call, as in /process
    wrong_chart.before_a_note(conn, e, user, body.transcript, body.chart_ok, body.known)
    masked = lambda t: deid.mask(t, e["first_name"], e["last_name"], e["dob"])      # noqa: E731
    baseline = scribe_input(conn, e)
    now = pd._latest_ai(conn, encounter_id)
    if not now:
        raise pd._err(404, "no_ai_draft", "there is no AI draft for this visit: structure the dictation first")
    from_ = (now["content"].get("added") or {}).get("from")
    if from_ == body.draft_version and _flat(now["transcript"]) == _flat(body.transcript):      # sent again because the first answer was lost
        row = pd._latest_rev(conn, encounter_id)
        if row and row["source_draft_version"] == now["version"]:
            return _answer(conn, e, now, row)

    def latest():
        ai_row, row = pd._latest_ai(conn, encounter_id), pd._latest_rev(conn, encounter_id)
        if ai_row["version"] != body.draft_version:
            raise pd._err(409, "source_draft_changed", "a newer AI draft exists: load it before adding words", latest_source_draft_version=ai_row["version"], working=pd._public(row) if row else None)
        if not row or row["source_draft_version"] != ai_row["version"] or row["revision"] != body.working_revision:
            raise pd._err(409, "revision_conflict", "the working draft changed since you opened it: nothing was added", current_revision=row["revision"] if row else 0, working=pd._public(row) if row else None)
        return ai_row, row
    ai_row, _ = latest()
    if (ai_row["content"].get("ambient") or {}).get("session_id"):
        raise pd._err(409, "from_recording", "this note was made from a recorded conversation: write the words into the note")
    added = new_words(body.transcript, ai_row["transcript"])
    if not added:
        raise pd._err(422, "dictation_changed", "the earlier dictation itself was changed: make the note again")
    return _file(conn, e, user, baseline, latest, added, [], ai_row["transcript"].rstrip() + "\n" + added, body.chart_ok, body.known)


def _file(conn, e, user, baseline: dict, latest, added: str, changed: list[tuple[str, str]], whole: str, chart_ok: list[str] | None, known: int | None) -> dict:
    """The new words go into the note as the physician has it: a new draft version and a new working copy. latest() -> the two rows they are added to, or the refusal."""
    encounter_id = e["encounter_id"]
    masked = lambda t: deid.mask(t, e["first_name"], e["last_name"], e["dob"])      # noqa: E731
    ai_row, _ = latest()
    earlier, said = masked(ai_row["transcript"]), masked(added)
    on_file = conn.execute("SELECT * FROM clinical_findings WHERE encounter_id = %s", (encounter_id,)).fetchone() or {}
    t0 = time.perf_counter()
    more = run_scribe(said, {**baseline, "earlier dictation, already in the note (context for the new words only)": earlier}) if said else scribe.structure("", {})
    ms = round((time.perf_counter() - t0) * 1000)
    _not_closed(conn.execute("SELECT status FROM encounters WHERE encounter_id = %s FOR UPDATE", (encounter_id,)).fetchone())
    ai_row, row = latest()                                               # again under the lock
    wrong_chart.before_a_note(conn, e, user, whole, chart_ok, known, again=True)
    old = ai_row["content"]
    ai = scribe.ScribeResult(**{k: old[k] for k in scribe.ScribeResult.model_fields if k in old}).mask_again(masked)
    new_ai, mine, came = merge(ai, pd.DraftContent(**row["content"]), more, earlier=earlier, added=said, whole=masked(whole), baseline=baseline, before=old.get("added") or {}, on_file=on_file, before_told=old.get("told") or (), changed=[(masked(a), masked(b)) for a, b in changed],
                              answered=_answered(pd.review_state(conn, e, ai_row, row["content"], row["review_decisions"], row["revision"])))
    new_ai._served_by = more._served_by
    try:
        pd.DraftContent(**mine.model_dump())
    except ValidationError:
        raise pd._err(422, "too_long", "one of the sentences is too long for its field: say it in shorter ones, or write it into the note")
    scribe.check(mine.billing, e["date_of_service"])                     # fills in the NCCI notes of the new lines
    content = {**draft_out(conn, e, new_ai, masked(whole), ms, old.get("told") or ()), "added": {**came, "from": ai_row["version"]}, **({"told": old["told"]} if old.get("told") else {})}
    version = conn.execute("SELECT coalesce(max(version), 0) + 1 AS v FROM notes WHERE encounter_id = %s", (encounter_id,)).fetchone()["v"]
    new_row = conn.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, transcript, content, model, created_by) VALUES (current_clinic(), %s, %s, 'ai_draft', %s, %s, %s, %s) "
                           "RETURNING version, transcript, content, created_at", (encounter_id, version, whole, Jsonb(content), scribe.label(), user["sub"])).fetchone()
    spoken_words.in_a_note(conn, encounter_id, whole)
    saved = mine.model_dump(mode="json")
    # Which earlier answers still stand: the new note judged as if it were the old draft, so only a changed value, chart value or message makes a difference.
    then = pd.review_state(conn, e, {**new_row, "version": ai_row["version"]}, saved, row["review_decisions"], row["revision"])
    number = pd._next_rev(conn, encounter_id)
    prints = {i["item_id"]: i["fingerprint"] for i in pd.review_state(conn, e, new_row, saved, [], number)["items"]}
    decisions = [{"item_id": d["item_id"], "decision": d["decision"], "fingerprint": prints.get(d["item_id"], d["fingerprint"]), "source_draft_version": version} for d in then["decisions"]
                 if d["status"] == "resolved" and (d["decision"] != "remove" or not saved["findings"].get(d["item_id"].split(":")[1]))]
    new_rev = conn.execute(
        "INSERT INTO physician_drafts (clinic_id, encounter_id, patient_id, provider_id, revision, source_draft_version, content, review_decisions, request_id, created_by) "
        "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, gen_random_uuid(), %s) RETURNING *",
        (encounter_id, e["patient_id"], e["provider_id"], number, version, Jsonb(saved), Jsonb(decisions), user["sub"])).fetchone()
    return _answer(conn, e, new_row, new_rev)


def keep(conn, e, user, transcript: str, working_revision: int, baseline: dict, chart_ok: list[str] | None = None, known: int | None = None) -> dict | None:
    """The note is made again: with everything the physician changed, pressed, answered or confirmed in it. None = nothing of that kind stands there, so it can be made anew."""
    seen = pd._latest_ai(conn, e["encounter_id"])

    def latest():
        ai_row, row = pd._latest_ai(conn, e["encounter_id"]), pd._latest_rev(conn, e["encounter_id"])
        if ai_row["version"] != seen["version"] or not row or row["source_draft_version"] != ai_row["version"] or row["revision"] != working_revision:
            raise pd._err(409, "revision_conflict", "the note changed since you opened it: no new one was made", current_revision=row["revision"] if row else 0, working=pd._public(row) if row else None)
        return ai_row, row
    ai_row, row = latest()
    if ai_row["content"].get("redacted"):      # made from a recording that was taken back: its words may still stand in the physician's copy, and must not come into a new note
        return None
    of = lambda c: pd.DraftContent(**{k: c.get(k) for k in ("findings", "billing", "orders", "medications", "follow_up")}).model_dump()      # noqa: E731
    if not (of(ai_row["content"]) != of(row["content"]) or row["content"].get("treatments") or set(row["content"].get("told") or ()) - set(ai_row["content"].get("told") or ()) or row["review_decisions"]):
        return None
    if (ai_row["content"].get("ambient") or {}).get("session_id"):
        raise pd._err(409, "from_recording", "this note was made from a recorded conversation: write the words into the note")
    added, changed = changed_words(transcript, ai_row["transcript"])
    return _file(conn, e, user, baseline, latest, added, changed, transcript, chart_ok, known) if added or changed else _answer(conn, e, ai_row, row)
