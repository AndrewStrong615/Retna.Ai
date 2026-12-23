"""SIMULATED extractor: deterministic ophthalmology patterns, one utterance at a time.

Honesty note: this is keyword and pattern matching. It is how the pipeline runs offline and in tests, and every
draft it produces says `simulated: true`. It does not demonstrate AI conversation understanding; claude.py is the
real provider path. It is deliberately conservative: when a sentence does not clearly match, it extracts nothing.

extract(utterance) is a pure function of the utterance's speaker and words, so its result can be cached by the
utterance key (incremental processing). Everything that needs other utterances (which eye "now the left eye"
points to, spoken corrections of an earlier sentence, a "no" answering a question) is done in reconcile.py.
"""
import re
from dataclasses import dataclass, field as dfield

from .. import redness
from . import lexicon as L
from . import safety as S

VERSION = "ambient-rules 1.0"


@dataclass
class RawFact:
    category: str
    a: int                          # evidence span inside the utterance text
    b: int
    text: str
    field: str | None = None        # exam family (e.g. "macula", "eom") or measurement field ("iop_od")
    value: str | None = None
    eye: str | None = None
    certainty: str = "asserted"
    temporality: str = "current"
    med: dict | None = None
    reported: bool = False          # the speaker relays someone else's report ("you said ...")
    notes: list[str] = dfield(default_factory=list)


@dataclass
class Signals:
    question_terms: list[str] = dfield(default_factory=list)    # symptoms a question asked about
    question_span: tuple[int, int] | None = None
    answer: str | None = None                                  # "yes" / "no" (a bare answer)
    focus_eye: str | None = None                               # "now the left eye"
    focus_span: tuple[int, int] | None = None
    eye_correction: str | None = None                          # "actually, that was the left eye"
    corrects_previous: bool = False                            # utterance opens with a correction


@dataclass
class Extraction:
    facts: list[RawFact]
    signals: Signals
    quarantined: list[dict] = dfield(default_factory=list)   # provider facts held back (grounding.py)


SENT = re.compile(r".+?(?:(?:" + S.NOT_ABBREV + r"\.|[!?;])+(?=\s|$)|$)", re.S)   # not after "Dr." (safety.SENT_END)
SEP = re.compile(r",\s*|;\s*|\s+(?:and|but|while|whereas|although)\s+", re.I)
FILLER = re.compile(r"^(?:(?:the|a|an|has|have|had|shows?|showing|is|are|was|looks?|looking|appears?|seems?|there'?s|there is|"
                    r"there are|i see|i can see|we see|it'?s|it is|its|um+|uh+|so|okay|ok|and|of|in|on|at|with|eye|eyes|side|"
                    r"your|his|her|now|also|just|still|pretty|really|me|let)\b[\s,:-]*)+", re.I)
PLURAL = re.compile(r"\b(pupils|corneas|lenses|maculas|maculae|optic nerves|nerves|discs|conjunctivae|irides|irises)\b", re.I)
SAME = re.compile(r"^(?:too|as well|also|same|the same|same thing|likewise)\.?$", re.I)


def sentences(text: str):
    for m in SENT.finditer(text):
        a, b = m.start(), m.end()
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if a < b:
            yield a, b


def pieces(text: str, a: int, b: int):
    """Split a sentence span into comma/and-separated pieces (spans)."""
    out, start = [], a
    for m in SEP.finditer(text, a, b):
        if m.start() > start:
            out.append((start, m.start()))
        start = m.end()
    if start < b:
        out.append((start, b))
    return out


def _strip_span(text, a, b):
    while a < b and text[a] in " ,;:.-—":
        a += 1
    while b > a and text[b - 1] in " ,;:.?!-—":
        b -= 1
    return a, b


def _neg_before(text: str, pos: int, lo: int) -> bool:
    window = text[max(lo, pos - 40):pos]
    return bool(L.NEG_BEFORE.search(window))


def structure_at(text: str) -> tuple[str, re.Match] | None:
    best = None
    for k, r in L.STRUCT_RE.items():
        m = r.search(text)
        if m and (best is None or m.start() < best[1].start() or (m.start() == best[1].start() and m.end() > best[1].end())):
            best = (k, m)
    return best


def lesion_at(text: str) -> tuple[str, None] | None:
    """A finding word that names its structure (lexicon.LESIONS). The word stays in the value."""
    for k, r in L.LESION_RE.items():
        if r.search(text):
            return k, None
    return None


def clean_value(piece: str, struct_m: re.Match | None, base: int) -> str:
    t = piece
    cuts = [(m.start(), m.end()) for m in L.EYE_RE.finditer(t)]
    if struct_m is not None:
        cuts.append((struct_m.start() - base, struct_m.end() - base))
    for s, e in sorted(cuts, reverse=True):
        if 0 <= s < e <= len(t):
            t = t[:s] + " " + t[e:]
    t = re.sub(r"\s+", " ", t).strip(" ,;:.-—")
    t = re.sub(r"\b(?:in|of|on|for)\s+(?:the|your|his|her)\s*$", "", t, flags=re.I).strip()
    t = re.sub(r"\b(?:in|of|on|for)\s+(?:the|your|his|her)\s+(?=\W|$)", "", t, flags=re.I).strip()
    t = FILLER.sub("", t).strip(" ,;:.-—")
    t = re.sub(r"^(?:eye|eyes)\b\s*", "", t, flags=re.I).strip()
    return t


# --------------------------------------------------------------------------------------------- per category

def _exam(text, sa, sb, out, ctx_struct=None, ctx_eye=None, note=None):
    """Exam findings in a physician sentence: pieces inherit the eye/structure of the piece before them."""
    eye, struct, groups = ctx_eye, ctx_struct, []
    for pa, pb in pieces(text, sa, sb):
        pa, pb = _strip_span(text, pa, pb)
        if pa >= pb:
            continue
        ptxt = text[pa:pb]
        st = structure_at(ptxt)
        inferred = False
        if st is None and struct is None:
            st = lesion_at(ptxt)
            inferred = st is not None
        pe = L.one_eye(ptxt)
        new_struct = st[0] if st else None
        if new_struct and new_struct != struct:
            struct = new_struct
            if pe is None and groups and groups[-1]["struct"] != struct:
                eye = eye if L.eyes_in(text[sa:pa]) or ctx_eye else eye
        if pe:
            eye = pe
        if struct is None:
            continue
        same = groups and groups[-1]["struct"] == struct and groups[-1]["eye"] == eye and not (new_struct or pe)
        val = clean_value(ptxt, st[1] if st else None, 0)
        if SAME.match(val or "") and groups and pe:
            groups.append({"struct": struct, "eye": eye, "a": pa, "b": pb, "vals": list(groups[-1]["vals"]), "copied": True})
            continue
        if same:
            g = groups[-1]; g["b"] = pb
            if val:
                g["vals"].append(val)
        elif groups and groups[-1]["struct"] == struct and groups[-1]["eye"] == eye:
            g = groups[-1]; g["b"] = pb
            if val:
                g["vals"].append(val)
        else:
            groups.append({"struct": struct, "eye": eye, "a": pa, "b": pb, "vals": [val] if val else [], "copied": False,
                           "inferred": inferred})
    for g in groups:
        gtxt = text[g["a"]:g["b"]]
        if g["copied"]:
            value = ", ".join(v for v in g["vals"] if v)
        else:
            st = structure_at(gtxt)
            lead = st[1] if st and st[0] == g["struct"] and st[1].start() <= 25 else None
            value = clean_value(gtxt, lead, 0)
        if not value or not any(v for v in g["vals"]):
            continue
        eye = g["eye"]
        if eye is None and PLURAL.search(gtxt):
            eye = "OU"
            g.setdefault("note", "plural (both eyes)")
        f = RawFact("exam_finding", g["a"], g["b"], gtxt, field=g["struct"], value=value, eye=eye)
        if L.HEDGE.search(gtxt):
            f.certainty = "uncertain"
        elif re.match(r"^\s*(?:no|without|negative|absent|not)\b", value, re.I):
            f.certainty = "negated"
        if g["copied"]:
            f.notes.append("value repeated from the same sentence (\"too\"/\"as well\")")
        if g.get("inferred"):
            f.notes.append(f"structure ({g['struct']}) taken from the finding word; no structure was named")
        if note:
            f.notes.append(note)
        if g["struct"] == "eom":
            f.eye = None
        out.append(f)


LOOSE_EYE = re.compile(r"\b(right|left|od|os|ou|both)\b", re.I)


def loose_eye(piece: str) -> str | None:
    """Inside a short measurement piece ("22 right"), a bare right/left names the eye."""
    e = L.one_eye(piece)
    if e:
        return e
    found = {("OD" if w.lower() in ("right", "od") else "OS" if w.lower() in ("left", "os") else "OU") for w in LOOSE_EYE.findall(piece)}
    return None if not found else ("OU" if "OU" in found or len(found) > 1 else found.pop())


def _measurements(text, sa, sb, out, speaker, note=None):
    sent = text[sa:sb]
    hist = bool(L.HIST.search(sent)) and not L.NOW.search(sent)
    if L.IOP.search(sent):
        nums = []          # (piece_a, piece_b, value, eye)
        for pa, pb in pieces(text, sa, sb):
            ptxt = L.spoken_numbers(text[pa:pb])
            for m in re.finditer(r"(?<![\d/.])(\d{1,2}(?:\.\d)?)(?![\d/])", ptxt):
                if L.UNIT_AFTER.match(ptxt[m.end():]):
                    continue
                v = float(m.group(1))
                if 4 <= v <= 70:
                    nums.append((pa, pb, m.group(1), loose_eye(text[pa:pb])))
        order = re.search(r"\b(right (?:then|and) left|od (?:then|and) os|right,? left)\b", sent, re.I)
        unsided = [n for n in nums if n[3] is None]
        if order and len(unsided) == 2 and len(nums) == 2:
            nums = [(unsided[0][0], unsided[0][1], unsided[0][2], "OD"), (unsided[1][0], unsided[1][1], unsided[1][2], "OS")]
        for pa, pb, v, eye in nums:
            fa, fb = (sa, sb) if eye is None or order else (pa, pb)
            eyes = ["OD", "OS"] if eye == "OU" else [eye]
            for e in eyes:
                f = RawFact("measurement", fa, fb, text[fa:fb], field=f"iop_{e.lower()}" if e else "iop", value=v, eye=e,
                            temporality="historical" if hist else "current")
                if note:
                    f.notes.append(note)
                if L.HEDGE.search(sent):
                    f.certainty = "uncertain"
                out.append(f)
        return bool(nums)
    found = False
    if L.VA.search(sent) or (L.VA_SPECIAL.search(sent) and L.VA_CTX.search(sent)):
        kind = "cc" if L.CC.search(sent) else "sc" if L.SC.search(sent) else None
        for pa, pb in pieces(text, sa, sb):
            ptxt = text[pa:pb]
            m = L.VA.search(ptxt) or L.VA_SPECIAL.search(ptxt)
            if not m:
                continue
            eye = loose_eye(ptxt) or L.one_eye(sent if len(L.eyes_in(sent)) == 1 else "")
            value = f"20/{m.group(1)}" if m.re is L.VA else m.group(1).lower()
            eyes = ["OD", "OS"] if eye == "OU" else [eye]
            for e in eyes:
                fld = "va" + (f"_{kind}" if kind else "") + (f"_{e.lower()}" if e else "")
                f = RawFact("measurement", pa, pb, ptxt, field=fld, value=value, eye=e, temporality="historical" if hist else "current")
                if kind is None:
                    f.notes.append("correction type (with/without glasses) not stated")
                out.append(f)
                found = True
    return found


def _symptoms(text, sa, sb, out, reported=False):
    sent = text[sa:sb]
    if L.QUESTION_START.search(sent) or sent.rstrip().endswith("?"):
        return
    hist = bool(re.search(r"\b(used to|last year|years ago|a while back|in the past)\b", sent, re.I)) and not L.NOW.search(sent)
    hypo = bool(re.search(r"\b(if|what if|in case|should i)\b", sent, re.I))
    if hypo:
        return
    dur = L.DURATION.search(text, sa, sb)
    hits = [(name, m) for name, r in L.SYMPTOM_RE for m in [r.search(text, sa, sb)] if m]
    owner = None
    if dur:   # the duration belongs to the nearest symptom named before it (or the first one)
        before = [h for h in hits if h[1].end() <= dur.start()]
        owner = max(before, key=lambda h: h[1].end())[0] if before else (hits[0][0] if hits else None)
    seen = set()
    for name, r in L.SYMPTOM_RE:
        for m in r.finditer(text, sa, sb):
            if name in seen:
                continue
            if name == "dryness" and re.search(r"dry (?:amd|macular)", sent, re.I):
                continue
            if name == "redness" and re.search(r"\bred (?:reflex|light|glasses|car|shirt)", sent, re.I):
                continue
            seen.add(name)
            neg = _neg_before(text, m.start(), sa)
            own = next((text[pa:pb] for pa, pb in pieces(text, sa, sb) if pa <= m.start() < pb), sent)
            eye = L.one_eye(own) or (L.one_eye(sent) if L.one_eye(sent) != "OU" or re.search(r"\bboth\b|\bou\b|bilateral|each eye", sent, re.I) else None)
            f = RawFact("symptom", sa, sb, sent, field=name, value=name + (f" ({dur.group(0)})" if dur and not neg and name == owner else ""),
                        eye=eye, certainty="negated" if neg else ("uncertain" if L.HEDGE.search(sent) else "asserted"),
                        temporality="historical" if hist else "current", reported=reported)
            out.append(f)


def _vision_status(text, sa, sb, out, reported=False):
    """'My vision seems about the same': the patient's overall course, for the HPI. Only when no specific symptom was
    found in the sentence (those carry the meaning) and never for questions."""
    sent = text[sa:sb]
    if sent.rstrip().endswith("?") or L.QUESTION_START.search(sent) or any(o.a == sa and o.category == "symptom" for o in out):
        return
    m = L.VISION_STATUS.search(sent)
    if not m:
        return
    word = m.group(1).lower()
    status = "worse" if "worse" in word else "better" if re.match(r"better|improv", word) else "unchanged"
    out.append(RawFact("symptom", sa, sb, sent, field="vision status", value=f"vision {status} ({m.group(1)})",
                       eye=L.one_eye(sent), certainty="uncertain" if L.HEDGE.search(sent) else "asserted",
                       temporality="current", reported=reported, notes=["overall course of vision, in the patient's words"]))


def _history(text, sa, sb, out, speaker):
    sent = text[sa:sb]
    if sent.rstrip().endswith("?"):
        return
    fam = L.FAMILY.search(sent)
    for name, r in L.CONDITION_RE + L.MEDICAL_RE:
        m = r.search(sent)
        if not m:
            continue
        if any(o.field == name and o.a == sa for o in out):
            continue
        neg = _neg_before(text, sa + m.start(), sa)
        if fam:
            out.append(RawFact("family_history", sa, sb, sent, field=name, value=f"{name} ({fam.group(0)})",
                               certainty="negated" if neg else "asserted", temporality="historical"))
            continue
        is_medical = any(name == n for n, _ in L.MEDICAL)
        if speaker == "physician" and not is_medical and not L.HIST.search(sent):
            continue        # current conditions named by the physician are assessments, handled elsewhere
        cat = "medical_history" if is_medical else "ocular_history"
        out.append(RawFact(cat, sa, sb, sent, field=name, value=name, eye=None if is_medical else L.one_eye(sent),
                           certainty="negated" if neg else ("uncertain" if L.HEDGE.search(sent) else "asserted"),
                           temporality="historical"))
        break
    a1c = L.A1C.search(sent)
    if a1c:
        out.append(RawFact("medical_history", sa, sb, sent, field="a1c", value=f"A1c {a1c.group(1)}", temporality="historical"))
    if speaker != "physician" or L.HIST.search(sent):
        m = L.OCULAR_HX.search(sent)
        if m and (L.HIST.search(sent) or re.search(r"\b(i wear|wears|i had|he had|she had|i've had|had)\b", sent, re.I)) \
                and not any(o.category == "ocular_history" and o.a == sa for o in out):
            out.append(RawFact("ocular_history", sa, sb, sent, field=m.group(1).lower(), value=sent.strip(" .,"),
                               eye=L.one_eye(sent), temporality="historical", certainty="negated" if _neg_before(text, sa + m.start(), sa) else "asserted"))


def _allergies(text, sa, sb, out):
    sent = text[sa:sb]
    if sent.rstrip().endswith("?"):
        return
    if L.NO_ALLERGY.search(sent):
        out.append(RawFact("allergy", sa, sb, sent, field="none", value="no known drug allergies", certainty="negated"))
        return
    for m in L.ALLERGY.finditer(sent):
        agent = re.sub(r"\b(drops?|medicine|medication)\b", "", m.group(1)).strip() or m.group(1)
        out.append(RawFact("allergy", sa, sb, sent, field=agent.lower(), value=agent.lower(),
                           certainty="negated" if _neg_before(text, sa + m.start(), sa) else "asserted"))


def _sig(sent: str) -> str | None:
    bits = [m.group(0) for m in L.sr.FREQ.finditer(sent)]
    bits += [m.group(0) for m in L.sr.CONC.finditer(sent)]
    return ", ".join(dict.fromkeys(bits)) or None


def _medications(text, sa, sb, out, speaker):
    sent = text[sa:sb]
    if sent.rstrip().endswith("?") or L.QUESTION_START.search(sent):
        return
    for name, r in L.MED_RE:
        m = r.search(sent)
        if not m:
            continue
        if L.ANTI_VEGF.search(m.group(0)):
            continue                     # anti-VEGF drugs are procedures (injections), not prescriptions
        eye = L.one_eye(sent)
        sig = _sig(sent)
        hypo = bool(L.HYPOTHETICAL.search(sent)) and not L.CONTINUE_MED.search(sent)
        if speaker == "physician" and not L.RELAY.search(sent):
            if L.STOP_MED.search(sent):
                action = "stop"
            elif L.CHANGE_MED.search(sent):
                action = "change"
            elif L.CONTINUE_MED.search(sent):
                action = "continue"
            elif L.START_MED.search(sent):
                action = "start"
            else:
                action = "reported_use"
            cat = "prescription" if action in ("start", "continue", "change") else "medication"
            f = RawFact(cat, sa, sb, sent, field=name, value=name, eye=eye, med={"name": name, "action": action, "sig": sig},
                        temporality="hypothetical" if hypo else ("current" if action == "reported_use" else "planned"))
            if L.HEDGE.search(sent) and not hypo:
                f.certainty = "uncertain"
            out.append(f)
        else:
            action = "adherence_issue" if L.ADHERENCE.search(sent) and re.search(
                r"forget|forgot|missed|miss|ran out|run out|haven'?t been|not using|not taking|skip|stopped|can'?t afford", sent, re.I) \
                else ("stop" if L.STOP_MED.search(sent) else "reported_use")
            neg = _neg_before(text, sa + m.start(), sa) and action == "reported_use"
            f = RawFact("medication", sa, sb, sent, field=name, value=name, eye=eye, med={"name": name, "action": action, "sig": sig},
                        temporality="historical" if action == "stop" else "current", certainty="negated" if neg else "asserted",
                        reported=speaker == "physician")
            if L.ADHERENCE.search(sent):
                f.notes.append("adherence: " + L.ADHERENCE.search(sent).group(0))
            out.append(f)


def _imaging(text, sa, sb, out):
    """A study's RESULT read today. Conditional ("if the OCT shows fluid"), speculative, planned, negated ("we did not get
    an OCT") or question clauses are not interpretations (safety.interpretation_supported). The evidence is the clause."""
    sent = text[sa:sb]
    if not L.IMAGING.search(sent) or sent.rstrip().endswith("?"):
        return False
    if S.conditional(sent) and not any(L.IMAGING.search(text[a:b]) and not S.conditional(S.clause_context(text, a, b))
                                       for a, b in S.clauses(text, sa, sb)):
        return True                     # a conditional sentence about a study: nothing to extract, and not an exam either
    found = False
    for ca, cb in S.clauses(text, sa, sb):
        clause = text[ca:cb]
        m = L.IMAGING.search(clause)
        if not m:
            continue
        ctx = S.clause_context(text, ca, cb)
        # the clause holding the study may be short ("The OCT"); a result in the next clause belongs to it
        ev = S.imaging_event(ctx)               # today / stated / earlier / outside / reported, or None (no result)
        if ev is None:
            continue
        f = RawFact("imaging_interpretation", ca, cb, clause, field=m.group(1).lower(), value=clause.strip(" ."),
                    eye=L.one_eye(clause) or L.one_eye(sent), temporality=ev["temporality"],
                    certainty="uncertain" if ev["certainty"] == "uncertain" or L.HEDGE.search(ctx) else "asserted")
        if ev["note"]:
            f.notes.append(f"imaging {ev['note']}")
        if L.COMPARE.search(ctx) or S.CMP_TAIL.search(ctx):
            f.notes.append("comparison with an earlier study")
        out.append(f)
        found = True
    return found


ASSESSMENT_HEAD = re.compile(r"\s*(?:assessment|impression)\s*:\s*(?=[^\W\d]|\d+\S*\s+\w)", re.I)     # not "1." of a numbered list


def _assessment(text, sa, sb, out):
    sent = text[sa:sb]
    if sent.rstrip().endswith("?") or L.ORDER_CUE.search(sent) and not L.ASSESS.search(sent):
        return False
    hits = []
    taken = []
    for name, r in L.CONDITION_RE:
        for m in r.finditer(sent):
            if any(a <= m.start() < b for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            hits.append(name)
    if not hits:
        return False
    rest = sent
    for a, b in sorted(taken, reverse=True):
        rest = rest[:a] + " " + rest[b:]
    if structure_at(rest) and not L.STRONG_ASSESS.search(sent):
        return False            # "the left vitreous has a PVD" is an exam finding
    if L.HIST.search(sent) and not L.NOW.search(sent) and not re.search(r"\b(stable|still|now)\b", sent, re.I):
        return False
    hypo = re.search(r"\b(if|could turn into|might develop|risk of|to rule out|watch for)\b", sent, re.I)
    for name in dict.fromkeys(hits):
        f = RawFact("assessment", sa, sb, sent, field=name, value=sent.strip(" ."), eye=L.one_eye(sent),
                    certainty="uncertain" if L.HEDGE.search(sent) else ("negated" if re.search(r"\b(no|not|without|ruled out)\b[^.]{0,20}" + re.escape(name.split()[0]), sent, re.I) else "asserted"),
                    temporality="hypothetical" if hypo else "current")
        out.append(f)
    return True


def _orders_procedures(text, sa, sb, out):
    sent = text[sa:sb]
    if sent.rstrip().endswith("?") and not re.search(r"\b(sound good|okay|ok|alright)\?$", sent, re.I):
        return False
    hit = False
    hypo = bool(L.HYPOTHETICAL.search(sent))
    planned = bool(L.PLANNED.search(sent))
    eye = L.one_eye(sent)
    if L.REFERRAL.search(sent):
        out.append(RawFact("order", sa, sb, sent, field="referral", value=sent.strip(" ."), eye=eye,
                           temporality="hypothetical" if hypo else "planned"))
        hit = True
    m = L.ORDER_OBJ.search(sent)
    if m and (L.ORDER_CUE.search(sent) or L.PLAN_HEAD.match(sent) or re.search(r"\b(next (?:time|visit)|before (?:the|your) next)\b", sent, re.I)):
        out.append(RawFact("order", sa, sb, sent, field=m.group(1).lower(), value=sent.strip(" ."), eye=eye,
                           temporality="hypothetical" if hypo else "planned"))
        hit = True
    hit = _procedures(text, sa, sb, out) or hit
    return hit


def _proc_name(ctx: str):
    for name, r in L.PROC_RE:
        if r.search(ctx):
            if name == "punctal plugs" and not re.search(r"punctal|plugs? in", ctx, re.I):
                continue
            return name
    return None


def _procedures(text, sa, sb, out):
    """Procedures clause by clause (safety.py decides completed / not done / conditional / planned / historical).
    A clause without a procedure word but with an eye and a refusal ("but not the left eye", "deferred the left")
    is the same procedure, not done, for that eye."""
    if re.search(r"\b(scars?|marks?|spots?)\b", text[sa:sb], re.I) and not S.TODAY.search(text[sa:sb]):
        return False
    sent_eye = L.one_eye(text[sa:sb])
    last = None
    hit = False
    plain = redness.without(text[sa:sb])             # "conjunctiva 3 plus injection", "red and injected": a red eye, not a procedure
    for ca, cb in S.clauses(text, sa, sb):
        ctx = S.clause_context(text, ca, cb)
        clause = text[ca:cb]
        name = _proc_name(redness.without(plain[ca - sa:cb - sa]))
        eye = L.one_eye(clause) or (loose_eye(clause) if name is None else None)
        if name is None:
            # "..., but not the left eye" / "... and the left eye last month": the same procedure for another eye,
            # with this clause's own refusal or date
            if last is None or eye is None or L.one_eye(clause) == last[1] \
                    or not (S.not_done(clause) or S.past_time(clause) or S.OTHER_PROVIDER.search(clause)):
                continue
            name = last[0]
        ev = S.procedure_event(ctx)
        if ev is None:
            continue
        if ev["temporality"] == "planned" and L.FOLLOW.search(text[sa:sb]) and L.WHEN.search(text[sa:sb]):
            continue                            # "Return in 1 week for the laser": a visit reference, not a new plan
        temporality, certainty, reason = ev["temporality"], ev["certainty"], ev["note"]
        if ev["status"] == "performed_undated" and S.completion_supported_at(text, ca, cb):
            reason = None                       # "today" carried over from the sentence's other procedure clause
        if eye is None and len({e for *_, e in L.eyes_in(text[sa:sb])} - {"OU"}) <= 1:
            eye = sent_eye                     # one eye named in the sentence: it applies to every clause
        if name == "intravitreal injection" and redness.beside(text[sa:sb]) and len({e for *_, e in L.eyes_in(clause)}) > 1:
            eye = None                         # "Eylea OD given today with 1 plus injection OS": one eye is treated, the other is red. A person says which
        cat = "ocular_history" if temporality == "historical" else "procedure"
        drug = L.ANTI_VEGF.search(clause) or (L.ANTI_VEGF.search(text[sa:sb]) if name == "intravitreal injection" else None)
        value = name + (f" ({drug.group(0)})" if drug and name == "intravitreal injection" else "")
        a, b = S.clause_span(text, ca, cb)      # includes a leading condition clause in the evidence
        f = RawFact(cat, a, b, text[a:b], field=name, value=value, eye=eye, temporality=temporality,
                    certainty="uncertain" if certainty == "asserted" and L.HEDGE.search(ctx) and temporality == "completed" else certainty)
        if reason:
            f.notes.append(f"procedure {reason}")
        out.append(f)
        last = (name, eye)
        hit = True
    return hit


def _corrected_procedure(text, sa, sb, after, out, note):
    """Procedure facts of the words before a spoken correction, with the corrected eye (if the correction names one).
    Any procedure whose eye or details were corrected in speech is marked uncertain: a person confirms it."""
    n = len(out)
    _procedures(text, sa, sb, out)
    new_eye = L.one_eye(after)
    for f in out[n:]:
        f.b = text.find(after, sb) + len(after) if after and text.find(after, sb) >= 0 else f.b
        f.text = text[f.a:f.b]                  # the evidence includes the correction
        if new_eye and f.eye != new_eye:
            f.eye = new_eye
        if f.certainty == "asserted":
            f.certainty = "uncertain"
        f.notes.append(f"{note}; corrected to \"{after.strip(' .,')}\" - confirm before billing")
    return len(out) > n


def _follow_up(text, sa, sb, out):
    sent = text[sa:sb]
    if not L.FOLLOW.search(sent) or not L.WHEN.search(sent) or L.HIST.search(sent) and not L.PLANNED.search(sent):
        return False
    out.append(RawFact("follow_up", sa, sb, sent, field="follow_up", value=sent.strip(" ."),
                       temporality="hypothetical" if re.search(r"\b(if|unless)\b", sent, re.I) else "planned",
                       certainty="uncertain" if L.HEDGE.search(sent) else "asserted"))
    return True


def _instruction(text, sa, sb, out):
    sent = text[sa:sb]
    if sent.rstrip().endswith("?") or L.QUESTION_START.search(sent) or not L.INSTRUCT.search(sent):
        return False
    out.append(RawFact("patient_instruction", sa, sb, sent, value=sent.strip(), eye=L.one_eye(sent),
                       temporality="planned"))
    return True


# --------------------------------------------------------------------------------------------- one utterance

def extract(speaker: str, text: str) -> Extraction:
    out: list[RawFact] = []
    sig = Signals()
    stripped = text.strip()
    head = stripped[:40]
    if speaker in ("patient", "family", "interpreter", "unknown", "other"):
        if L.ANSWER_NO.match(stripped) and len(stripped.split()) <= 7:
            sig.answer = "no"
        elif L.ANSWER_YES.match(stripped) and len(stripped.split()) <= 7 and not any(r.search(stripped) for _, r in L.SYMPTOM_RE):
            sig.answer = "yes"
    if L.CORR.match(head) or re.match(r"^\s*(?:sorry|no,? wait|wait)\b", head, re.I):
        sig.corrects_previous = True
    for sa, sb in sentences(text):
        sent = text[sa:sb]
        # a correction inside the sentence: only the words after the marker count
        cm = L.CORR.search(sent)
        ctx_struct = ctx_eye = None
        note = None
        if cm and len(sent[:cm.start()].split()) >= 2:
            before = sent[:cm.start()]
            st = structure_at(before)
            ctx_struct = st[0] if st else None
            ctx_eye = L.one_eye(before)
            note = f"spoken correction; replaced \"{before.strip(' ,')}\""
            if L.IOP.search(before) and not L.IOP.search(sent[cm.end():]):
                ctx_struct = "__iop__"
            after = sent[cm.end():]
            if speaker == "physician" and _proc_name(redness.without(before)) and not _proc_name(redness.without(after)):
                # "I injected the left eye today, sorry, the right eye": the procedure stays (from the words before the
                # marker) with what the correction changed; it is kept for review, never billed on a corrected eye
                _corrected_procedure(text, sa, sa + cm.start(), after, out, note)
                sa, sent = sa + cm.end(), after
                continue
            sa = sa + cm.end()
            sent = text[sa:sb]
        elif cm and cm.start() <= 2:
            sig.corrects_previous = True
            sa2 = sa + cm.end()
            sa, sent = sa2, text[sa2:sb]
        sa, sb = _strip_span(text, sa, sb)
        if sa >= sb:
            continue
        sent = text[sa:sb]
        is_q = sent.rstrip().endswith("?") or bool(L.QUESTION_START.search(sent))
        if is_q:
            terms = [n for n, r in L.SYMPTOM_RE if r.search(sent)]
            if terms:
                sig.question_terms += terms
                sig.question_span = (sa, sb)
            if speaker != "physician" or not re.search(r"\b(sound good|okay|ok|alright)\?$", sent, re.I):
                continue
        if speaker in ("physician", "technician", "nurse"):
            if ctx_struct == "__iop__":
                old = len(out)
                _measurements(text, sa, sb, out, speaker, note)
                if len(out) == old:          # "pressure 18, sorry, 16" -> value without the word pressure
                    m = re.search(r"\b(\d{1,2})\b", L.spoken_numbers(sent))
                    if m:
                        e = L.one_eye(sent) or ctx_eye
                        for ee in (["OD", "OS"] if e == "OU" else [e]):
                            out.append(RawFact("measurement", sa, sb, sent, field=f"iop_{ee.lower()}" if ee else "iop",
                                               value=m.group(1), eye=ee, notes=[note]))
                continue
            if _measurements(text, sa, sb, out, speaker, note):
                continue
        if speaker == "physician":
            relay = bool(L.RELAY.search(sent))
            if relay:
                _symptoms(text, sa, sb, out, reported=True)
                _medications(text, sa, sb, out, speaker)
                _allergies(text, sa, sb, out)
                # a procedure or study in the same sentence ("Eylea was injected OD today, patient reports no pain") is
                # classified like any other; hearsay about it ("you said you had a shot") comes out uncertain
                if not _procedures(text, sa, sb, out):
                    _imaging(text, sa, sb, out)
                continue
            m = L.HERE_FOR.search(sent)
            if m:
                out.append(RawFact("chief_complaint", sa, sb, sent, value=sent[m.end():].strip(" .,"), eye=L.one_eye(sent)))
                continue
            before = len(out)
            _medications(text, sa, sb, out, speaker)
            plan = _orders_procedures(text, sa, sb, out)
            fu = _follow_up(text, sa, sb, out)
            _allergies(text, sa, sb, out)
            meds = len(out) > before and not (plan or fu)
            instr = _instruction(text, sa, sb, out)
            if plan or fu or instr or meds:
                continue
            if _imaging(text, sa, sb, out):
                continue
            if _assessment(text, sa, sb, out):
                continue
            n_hist = len(out)
            _history(text, sa, sb, out, speaker)
            if len(out) > n_hist:
                continue
            m = ASSESSMENT_HEAD.match(sent)
            if m:                                   # said to be the assessment, whatever condition it names ("Assessment: floaters OD")
                out.append(RawFact("assessment", sa, sb, sent, value=sent[m.end():].strip(" ."), eye=L.one_eye(sent),
                                   certainty="uncertain" if L.HEDGE.search(sent) or "?" in sent else "negated" if L.NEG_BEFORE.search(sent) else "asserted", temporality="current"))
                continue
            if L.PLAN_HEAD.match(sent):
                continue
            n = len(out)
            _exam(text, sa, sb, out, ctx_struct, ctx_eye, note)
            if len(out) == n:
                pos_eyes, _neg_eyes = L.split_eyes(sent)       # "not the left eye" names no eye to use
                e = L.one_eye(sent) if len(pos_eyes) == 1 and not _neg_eyes else None
                if e and len(sent.split()) <= 10 and not structure_at(sent):
                    if cm or sig.corrects_previous or re.search(r"\b(that was|it'?s|i mean|not the)\b", sent, re.I):
                        sig.eye_correction = e
                    else:
                        sig.focus_eye, sig.focus_span = e, (sa, sb)
        elif speaker == "nurse":
            # what the nurse reports is kept as REPORTED: reconcile never puts it in the exam, assessment, plan, orders
            # or billing; the physician confirms it (or says it themselves)
            _medications(text, sa, sb, out, "nurse")
            _allergies(text, sa, sb, out)
            _symptoms(text, sa, sb, out, reported=bool(L.RELAY.search(sent)))
            _history(text, sa, sb, out, speaker)
            if not _orders_procedures(text, sa, sb, out) and not _imaging(text, sa, sb, out) \
                    and not _assessment(text, sa, sb, out):
                _exam(text, sa, sb, out)
        elif speaker == "technician":
            _medications(text, sa, sb, out, "technician")
            _allergies(text, sa, sb, out)
            _symptoms(text, sa, sb, out, reported=bool(L.RELAY.search(sent)))
            _history(text, sa, sb, out, speaker)
        else:   # patient, family, interpreter, other, unknown
            _symptoms(text, sa, sb, out)
            _vision_status(text, sa, sb, out)
            _history(text, sa, sb, out, speaker)
            _allergies(text, sa, sb, out)
            _medications(text, sa, sb, out, speaker)
            if speaker in ("unknown", "other"):
                # unknown speakers may be the physician: extract clinical statements, reconcile keeps them out of the note
                if not _measurements(text, sa, sb, out, speaker) and not _orders_procedures(text, sa, sb, out) \
                        and not _assessment(text, sa, sb, out):
                    _exam(text, sa, sb, out)
            m = L.HERE_FOR.search(sent)
            if m and speaker in ("patient", "family", "interpreter"):
                out.append(RawFact("chief_complaint", sa, sb, sent, value=sent[m.end():].strip(" .,"), eye=L.one_eye(sent)))
    return Extraction(out, sig)
