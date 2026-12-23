"""Grounding check for PROVIDER facts: is the structured value supported by the words the model quoted?

A quote that exists is not enough: "Left macula has drusen" quoted with value "normal" would put an invented normal
finding in the chart. Each provider fact is checked against its CLAUSE (the clause holding the quote, plus a leading
"if ..." clause; safety.clause_context) and its sentence:

  value      every content word of the value appears in the clause (light stemming); numbers must match
  eye        the eye must be the one the words name; with no eye in the sentence the label is removed (never guessed)
  structure  an exam finding's structure must be named (or unmistakably implied) in the sentence
  negation   "negated" needs negating words; "asserted" must not sit right after a negation
  medication the drug name and every sig word are in the clause; stop/start/adherence need their cue words
  time       completed procedures need completion words (safety.completion_supported); current imaging needs a stated
             result (safety.interpretation_supported); conditional, historical or refused wording rules out
             current / completed / planned

A fact that fails is QUARANTINED: kept out of the draft, returned in `quarantined_facts`, and turned into a blocking
review issue. Never repaired. The check is deliberately literal: paraphrased values ("RPE changes" for "pigment
changes") are held back too; that costs the physician a look, not a false chart entry.
"""
import re

from .. import redness
from . import lexicon as L
from . import safety as S

STOP = set("""a an the and or of in on at to for with without is are was were be been has have had this that these those
there here it its his her their your my our very mild mildly some few small little trace slight slightly left right od os ou
eye eyes both side looks look appears seems still also just today now noted see seen shows show showing""".split())
NEGATION = re.compile(r"\b(no|not|without|denies|denied|deny|never|none|negative for|free of|absent|ruled out|"
                      r"isn'?t|aren'?t|doesn'?t|don'?t|didn'?t|hasn'?t|haven'?t)\b", re.I)
NEG_VALUE = re.compile(r"^\s*(no|not|without|negative|absent|none|denies)\b", re.I)


def _tokens(v: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9/.+]+", (v or "").lower()) if t not in STOP and (len(t) >= 3 or t[:1].isdigit())]


def _stem(t: str) -> str:
    return t[:5] if t.isalpha() and len(t) > 5 else t


def _in(token: str, words: str) -> bool:
    if token[:1].isdigit():
        return re.search(rf"(?<![\d/]){re.escape(token)}(?![\d])", words) is not None
    return re.search(rf"\b{re.escape(_stem(token))}", words) is not None


DIGIT = {w: str(n) for n, w in enumerate("zero one two three four five six seven eight nine".split())}
_D = r"(?:\d|" + "|".join(DIGIT) + ")"
# "at one point 1 drop", "at some point 2 weeks" are no decimals: a bare "point" needs a word before it that a ratio follows
POINT = re.compile(rf"(?:\b(\d+|zero) |(?<=\bis )|(?<=\bof )|(?<=\bcup )|(?<=\bratio )|(?<=\babout )|(?<=\bright )|(?<=\bleft )|(?<=\bo[dsu] ))"
                   rf"\bpoint ({_D})\b(?! (?:{_D}|times?|drops?|minutes?|hours?|days?|weeks?|months?|years?)\b)", re.I)
# "worse than counting fingers", "cannot see hand motion", "needs an LP": a low vision is taken from a completely plain statement only.
# So is a 20/x that would otherwise read as a past date ("20/40" looks like one; "had been 20/40" is past).
PLAIN_VA = re.compile(r"(?!\W*is\b)[^\w?]*(?:(?:the|his|her|on|in|at|od|os|ou|right|left|both|eyes?|vision|visual|acuity|va|is|has|only|today|now|just|still|sees|and|with|without (?:glasses|correction)|"
                      r"glasses|correction|corrected|uncorrected|sc|cc|best|patient|he|she|"
                      r"no light perception|light perception|nlp|lp|hand[- ]?(?:motions?|movements?)|hm|count(?:ing|s)? (?:the )?fingers?|finger[- ]counting|cf|"
                      r"\d+ (?:ft|feet|foot)|20 ?/ ?\d{2,3}|20 \d{2,3}|(?:2|20/?) ?[1-8] hundred)\b[^\w?]*)+", re.I)
HUNDRED = re.compile(r"\b(?:2|20 ?(?:/|over|slash)? ?)([1-8]) hundred\b(?! ?(?:microns?|um)\b)", re.I)

ONE_VA = re.compile(r"no light perception|light perception|\b(?:nlp|lp|hm|cf)\b|hand[- ]?mo|finger|\b20 ?/? ?\d{2,3}\b|\bhundred\b", re.I)     # "hand motion, now 20/40" holds two


def _said_numbers(text: str) -> str:
    """The words with their numbers in digits: 'point seven' -> '0.7', 'sixteen point five' -> '16.5'. Two digits after the point
    ('point five two times a day') could be read two ways, so they stay as they are."""
    return POINT.sub(lambda m: f"{DIGIT.get((m[1] or '0').lower(), m[1] or '0')}.{DIGIT.get(m[2].lower(), m[2])}", L.spoken_numbers(text))


def value_supported(value: str | None, ctx: str) -> tuple[bool, list[str]]:
    words = _said_numbers(ctx.lower()).replace(" over ", "/")
    missing = [t for t in _tokens(value or "") if not _in(t, words)]
    return not missing, missing


def structure_named(structure: str, sentence: str) -> bool:
    own = L.sr.OWN_RE.get(structure)
    return bool((own and own.search(sentence)) or (structure in L.STRUCT_RE and L.STRUCT_RE[structure].search(sentence))
                or (structure in L.LESION_RE and L.LESION_RE[structure].search(sentence)))


def check(u_text: str, a: int, b: int, p) -> tuple[dict, list[str]]:
    """p: a provider fact (claude.PFact). Returns (adjustments, reasons); reasons empty = supported.
    adjustments may hold 'eye' (None = label removed), 'span' (evidence widened to the clause), 'note'."""
    reasons, adj = [], {}
    ctx_a, ctx_b = S.clause_span(u_text, a, b)
    ctx = u_text[ctx_a:ctx_b]
    sa, sb = S.sentence_span(u_text, a, b)
    sentence = u_text[sa:sb]
    cat = p.category

    # --- value
    plain_va = False
    if cat == "measurement":
        nums = re.findall(r"\d+(?:\.\d+)?", p.value or "")
        words = _said_numbers(ctx).replace(" over ", "/").replace(" slash ", "/")
        plain_va = (p.measure or "").startswith("va") and PLAIN_VA.fullmatch(words) is not None and "?" not in sentence \
            and len(ONE_VA.findall(words)) == 1
        if plain_va:
            words = HUNDRED.sub(r"20/\g<1>00", words)              # 'twenty two hundred'
        low = next((c for c, rx in L.sr.LOW_VA if rx.fullmatch((p.value or "").strip())), None) if (p.measure or "").startswith("va") else None
        if low:                                                    # 'HM' for 'hand motion': the words must name it, and only it
            if L.sr.low_va(ctx) != low or not plain_va or L.sr.FIELD_TEST.search(sentence):
                reasons.append("measurement value not in the words")
        elif (p.measure or "").startswith("va") and any(w not in ctx.lower() for w in re.findall(r"[a-z]{2,}", (p.value or "").lower())):
            reasons.append("measurement value not in the words")       # "CF 3 feet" for "20/40 at 3 feet"
        elif not nums or any(not re.search(rf"(?<![\d.]){re.escape(n)}(?![\d])", words) for n in nums):
            reasons.append("measurement value not in the words")
        elif (p.measure or "").startswith("va") and len(nums) > 1 and not re.search(rf"(?<!\d){nums[0]}\W{{1,3}}{nums[1]}(?!\d)", words):
            reasons.append("measurement value not in the words")       # '20/20' is not in '20/200' plus a stray 20
        if p.measure == "iop" and nums and not 4 <= float(nums[0]) <= 70:
            reasons.append("pressure outside 4-70")
    elif cat == "procedure":
        # the value is a canonical name ("intravitreal injection (Eylea)"): the words must name that kind of procedure
        # and any drug in the value
        kinds = [n for n, r in L.PROC_RE if r.search(redness.without(ctx))]      # redness of the eye names no injection
        named = [n for n in kinds if n.lower() in (p.value or "").lower() or n.split()[-1].lower() in (p.value or "").lower()]
        if not named:
            reasons.append("procedure not named in the words")
        else:
            adj["procedure"] = named[0]          # canonical name, the billing table's key
        drug = L.ANTI_VEGF.search(p.value or "")
        if drug and not re.search(re.escape(drug.group(0)), ctx, re.I):
            reasons.append(f"{drug.group(0)} not in the words")
    elif cat not in ("medication", "prescription"):
        ok, missing = value_supported(p.value, ctx)
        if not ok:
            strict = cat in ("exam_finding", "assessment", "imaging_interpretation", "symptom", "allergy",
                             "medical_history", "ocular_history", "family_history")
            if strict or len(missing) * 2 > len(_tokens(p.value or "")):
                reasons.append("value words not in the quote: " + ", ".join(missing[:4]))

    if cat == "exam_finding" and L.PLAN_HEAD.match(sentence):
        reasons.append("the words are a plan, not an exam finding")

    # --- structure
    if cat == "exam_finding" and p.structure and not structure_named(p.structure, sentence):
        reasons.append(f"{p.structure} is not named in the sentence")

    # --- eye
    eye_words = L.one_eye(ctx)
    sent_eyes = {e for *_, e in L.eyes_in(sentence)}
    if p.eye:
        if eye_words and eye_words != p.eye and not (p.eye == "OU" and eye_words == "OU"):
            reasons.append(f"eye {p.eye} but the words say {eye_words}")
        elif not eye_words and sent_eyes and p.eye not in sent_eyes and not (sent_eyes == {"OD", "OS"} and p.eye == "OU"):
            reasons.append(f"eye {p.eye} but the sentence names {'/'.join(sorted(sent_eyes))}")
        elif not eye_words and not sent_eyes:
            adj["eye"] = None
            adj["note"] = f"eye {p.eye} from the AI was removed: the words do not say which eye"

    # --- negation
    ev_neg = cat == "procedure" and (S.procedure_event(ctx) or {}).get("certainty") == "negated"   # canceled, declined, almost...
    if p.certainty == "negated" and not NEGATION.search(ctx) and not NEG_VALUE.search(p.value or "") and not ev_neg:
        reasons.append("marked negated but the words are not negated")
    if p.certainty == "asserted" and cat in ("exam_finding", "symptom", "assessment", "allergy", "imaging_interpretation") \
            and not NEG_VALUE.search(p.value or ""):
        toks = _tokens(p.value or "")
        low = ctx.lower()
        first = min((m.start() for t in toks for m in [re.search(rf"\b{re.escape(_stem(t))}", low)] if m), default=None)
        if first is not None and NEGATION.search(low[max(0, first - 30):first]):
            reasons.append("the words negate it")

    # --- medication
    if cat in ("medication", "prescription"):
        if not p.med_name or not _in(p.med_name.lower().split()[0], ctx.lower()):
            reasons.append("drug name not in the words")
        if p.med_sig:
            ok, missing = value_supported(p.med_sig, ctx)
            if not ok:
                reasons.append("dose/frequency not in the words: " + ", ".join(missing[:4]))
        if p.med_action == "stop" and not L.STOP_MED.search(ctx):
            reasons.append("stop not stated")
        if p.med_action in ("start", "continue", "change") and L.STOP_MED.search(ctx) and not L.CHANGE_MED.search(ctx):
            reasons.append(f"{p.med_action} but the words say stop")
        if p.med_action == "adherence_issue" and not L.ADHERENCE.search(ctx):
            reasons.append("adherence problem not stated")

    # --- time and completion
    t = p.temporality
    if t != "hypothetical" and S.conditional(ctx):
        reasons.append(f"{t} but the words are conditional")
    if t in ("current", "completed") and (S.past_time(ctx) or S.HISTORY.search(ctx)) and not S.CURRENT_TIME.search(ctx) \
            and not plain_va and cat not in ("medical_history", "ocular_history", "family_history", "imaging_interpretation"):
        reasons.append(f"{t} but the words refer to the past or another provider")
    if cat == "procedure":
        ev = S.procedure_event(ctx)
        if t == "completed" and not S.completion_supported_at(u_text, a, b):
            why = ev["note"] if ev and ev["note"] else "no completion at this visit"
            reasons.append(f"completion at this visit is not stated ({why})")
        if p.certainty == "asserted" and t in ("completed", "planned") and ev and ev["certainty"] == "negated":
            reasons.append(f"the words say it was not done ({ev['note']})")
        if t in ("current", "planned") and ev and ev["temporality"] == "historical":
            reasons.append(f"{t} but the words say it was done before ({ev['note']})")
        adj["span"] = (ctx_a, ctx_b)
    if cat == "imaging_interpretation":
        ev = S.imaging_event(ctx)               # the same classification the rule extractor and billing use
        if t == "current" and not (ev and ev["temporality"] == "current"):
            reasons.append("current but the words refer to a past, outside or reported study: " + ev["note"] if ev
                           else "current but no stated result of a study done at this visit")
        elif t == "current" and p.certainty == "asserted" and ev and ev["certainty"] == "uncertain":
            reasons.append("asserted but " + ev["note"])
        elif t == "historical" and ev and ev["temporality"] == "current":
            reasons.append("marked historical but the words give a result of this visit")
        adj["span"] = (ctx_a, ctx_b)
    return adj, reasons


def signal_eye_ok(u_text: str, eye: str | None) -> bool:
    """A provider focus/eye-correction signal is used only when the utterance itself names that eye."""
    return eye is not None and eye in {e for *_, e in L.eyes_in(u_text)} | ({"OU"} if L.one_eye(u_text) == "OU" else set())
