"""A fact about the patient told to the visit assistant: "He is allergic to brimonidine.", "She has asthma."

Before, such a sentence was looked up in the record like a question, and an allergy told to the assistant ended in a search: it stood in no text, on no list and in no drug
check. Now the page places it (web/lib/assistant/useFacts.ts), and this module answers what it says about one sentence. It stores nothing.

- `counts`: does the drug check read an allergy or a disease of this patient in it? said_risks.py decides, the very code that reads the dictation, so the page never says
  "it counts" of words the check would pass over.
- `rows`: the entries one press puts on the allergy list or the problem list, in the words that were said. The grammar is closed: the WHOLE sentence is one of the forms below and
  every word of it is known, else there is no row and the sentence only goes into the text. So a relative, a doubt, a denial, a question, "no longer" and a correction never
  become an entry. To understand more add words or a form, never let an unknown word pass.
- `there`: what the chart says already, as strongly.
"""
import re

from pydantic import BaseModel

from . import said_risks as risks, told

I = re.I
_WHO = r"(?:(?:the |this |my |our )?(?:patient|pt)|he|she|they)"
_IS, _HAS = rf"(?:{_WHO}(?:'s| is| are) )", rf"(?:{_WHO}(?:'s| has| have)(?: got)? )"
_MORE = r"(?:(?:also|now|still|very|really|severely|badly|highly) )*"
_LIST = r"(?P<what>.+?)"
_ON = r" (?:to|on|onto|in) (?:the |her |his |their )?"
# the allergy forms: `what` = the substances, `how` = what it did
_ALLERGY = [re.compile(p, I) for p in (
    rf"(?:{_IS}{_MORE}|{_MORE})allergic to (?P<rest>.+)",
    rf"(?:please )?(?:note|record|write down|put down|add|enter|document) (?:an? |the |her |his |their )?(?:new )?(?:drug )?allergy(?: to|,|:| for) (?P<rest>.+)",
    rf"(?:please )?(?:put|add|enter) {_LIST}{_ON}(?:allergy list|allergies|list of allergies)",
    rf"(?:{_HAS}{_MORE})?(?:an? )?(?:new |known |severe |bad )*(?:drug )?allergy(?: to|,|:)? (?P<rest>.+)",
    rf"(?:{_HAS}{_MORE}(?:an? )?)?(?:new |known |severe |bad )*{_LIST} allergy",
    rf"{_WHO} (?:had|has|have|gets|got) (?:an? )?(?:bad |severe |allergic |skin )*reactions? to (?P<rest>.+)",
    rf"{_WHO} (?:reacts|reacted) (?:badly )?to (?P<rest>.+)",
    rf"{_WHO} (?:cannot|can'?t|can not|does not|doesn'?t|do not|don'?t) tolerate (?P<rest>.+)",
)]
# What a reaction may be told with. Every word must be here; those of _LEAD are left off its beginning and _TAIL off its end.
_SIGNS = frozenset("""hives rash rashes itching itchy itch itched red redness swelling swollen swelled swell anaphylaxis anaphylactic shock nausea nauseous vomiting vomited blisters blistering burning burned
    burn stinging stung irritation irritated dermatitis conjunctivitis wheezing dizziness dizzy diarrhea hypotension headache headaches tachycardia fainted collapse
    stevens-johnson sjs peeling trouble breathing breath""".split())
_REST = frozenset("""bad severe mild moderate terrible awful skin follicular eye eyes lid lids eyelid eyelids face facial lip lips tongue throat mouth upset stomach shortness difficulty of and the with in all over
    his her their very puffy syndrome both contact allergic a an""".split())
_LEAD = frozenset("it that this which they gave gives give caused causes cause made makes make him her his them their he she had has have got gets get broke breaks out in with and a an the from who developed develops develop was is were as led to of".split())
_WHEN = re.compile(r"[, ]+(?:as a (?:child|kid)|in (?:childhood|the past)|years ago|(?:last|this) (?:week|month|year|time|visit|winter|spring|summer|fall)|(?:a |two |three |four |five |six |ten |\d+ )?(?:few )?(?:days?|weeks?|months?|years?) ago|today|yesterday|recently|"
                   r"in (?:january|february|march|april|may|june|july|august|september|october|november|december)|before|now|too|as well)$", I)
_JOIN = re.compile(r"\s*(?:,\s*and\b|,|/|&|\band\b|\bor\b)\s*", I)

# Diseases that make a reminder when they are said (said_risks.SPOKEN with a reason), as doctors say them. The entry keeps the doctor's word.
_DISEASE = {w: w for w in """asthma; emphysema; chronic bronchitis; reactive airway disease; heart block; second degree heart block; third degree heart block; complete heart block; bradycardia; sinus bradycardia; sick sinus syndrome;
    heart failure; congestive heart failure; kidney failure; renal failure; chronic kidney disease; kidney disease; end stage kidney disease; end stage renal disease; severe kidney disease; liver failure; cirrhosis;
    liver cirrhosis; cirrhosis of the liver; severe liver disease; adrenal insufficiency; myasthenia gravis; myasthenia""".replace("\n", " ").split(";") for w in [" ".join(w.split())]}
_DISEASE |= {"copd": "COPD", "chf": "CHF", "ckd": "CKD", "esrd": "ESRD", "addison's disease": "Addison's disease", "addisons disease": "Addison's disease", "av block": "AV block", "slow heart rate": "slow heart rate", "slow heartbeat": "slow heartbeat",
             **{f"{a} {n}": f"CKD stage {n}" for a in ("ckd", "ckd stage") for n in range(3, 6)}, **{f"stage {n} {x}": f"stage {n} {y}" for n in range(3, 6) for x, y in (("ckd", "CKD"), ("kidney disease", "kidney disease"), ("chronic kidney disease", "chronic kidney disease"))}}
_PROBLEM = [re.compile(p, I) for p in (
    rf"{_HAS}{_MORE}(?:an? )?(?:known |bad |new )*{_LIST}",
    rf"(?:please )?(?:put|add|enter|note|record) {_LIST}{_ON}(?:problem list|problems|list of problems)",
)]
_DIALYSIS = re.compile(rf"{_IS}{_MORE}on (?:hemo|peritoneal )?dialysis", I)


_ASKS = re.compile(r"\W*(?:is|are|was|were|does|do|did|has|have|had|can|could|should|would|will|any|what|which|when|where|who|whose|why|how|if|whether)\b|.*\?\s*$", I | re.S)


class Said(BaseModel):
    words: told.Sentence


def _flat(s: str) -> str:
    return " ".join(s.replace("\u2019", "'").split()).strip(" .!")


def _substances(what: str) -> list[str] | None:
    """Every item of the list is a substance the drug check knows, or None."""
    out = []
    for x in _JOIN.split(re.sub(r"^(?:the |any |all )?(?=\w)", "", what.strip(" ,"))):
        words = re.sub(r"\s+(?:(?:eye ?)?drops?|pills?|tablets?|antibiotics?|drugs|tape)$", "", x.strip().lower()).split()
        if not words:
            return None
        name, n = risks._names(words, 0)
        if not name or n != len(words):
            return None
        out.append(name)
    return list(dict.fromkeys(out)) or None


def _reaction(words: str) -> str | None:
    """What it did, in the words said: "it gave him red eyes" = "red eyes". None: a word nobody knows, or no reaction in it."""
    w = [x for x in re.sub(r"[,;:()\-\u2013](?!johnson)", " ", words.lower()).split()]
    if not w or any(x not in _SIGNS and x not in _REST and x not in _LEAD for x in w) or not any(x in _SIGNS for x in w) and not {"upset", "stomach"} <= set(w):
        return None
    while w and w[0] in _LEAD:
        w.pop(0)
    return " ".join(w)


def _allergy(s: str) -> tuple[list[str], str | None] | None:
    for form in _ALLERGY:
        if not (m := form.fullmatch(s)):
            continue
        g = m.groupdict()
        if g.get("what"):
            if found := _substances(g["what"]):
                return found, None
            continue
        rest = _WHEN.sub("", g["rest"])
        if found := _substances(rest):
            return found, None
        for cut in re.finditer(r"\s*[,;:(]\s*|\s+-\s+|\s+(?=(?:with|which|that|it|he|she|they|causes?|caused|gave|gives|gets)\b)", rest):      # the list ends where the reaction begins
            if (found := _substances(rest[:cut.start()])) and (did := _reaction(_WHEN.sub("", rest[cut.end():].rstrip(")")))):
                return found, did
    return None


def _problems(s: str) -> list[str] | None:
    s = re.sub(r",? (?:now|too|as well)$", "", s, flags=I)
    if _DIALYSIS.fullmatch(s):
        return ["on dialysis"]
    for form in _PROBLEM:
        if m := form.fullmatch(s):
            what = [_DISEASE.get(x.strip().lower()) for x in _JOIN.split(m["what"])]
            if what and all(what):
                return list(dict.fromkeys(what))
    return None


def look(words: str, lists: dict) -> dict:
    """{counts, rows, there} of one sentence. `lists` = the chart (chart_lists); notes for the next visit have nothing to do with it."""
    s, chart = _flat(words), {**lists, "next_time": []}
    nothing = {"allergies": [], "problems": [], "next_time": []}
    if _ASKS.match(words):
        return {"counts": False, "rows": [], "there": []}
    own = lambda c: [[x for x in found if not x.get("kin")] for found in risks.not_on_chart(c, f"{s}.")]      # noqa: E731
    (al, pr), (new_al, new_pr) = own(nothing), own(chart)
    rows, there = [], []
    if found := _allergy(s):
        names, did = found
        if set(names) <= {a["substance"] for a in al}:      # the check reads the same in it
            for n in names:
                label = f"{n[0].upper()}{n[1:]}" + (f" ({did})" if did else "")
                (rows if any(a["substance"] == n for a in new_al) else there).append({"list": "allergies", "substance": n, "reaction": did, "label": label})
    elif found := _problems(s):
        groups = {n: {p["group"] for p in risks.not_on_chart(nothing, f"He has {n}.")[1] if p["why"]} for n in found}
        if pr and all(groups.values()):
            for n in found:
                (rows if groups[n] & {p["group"] for p in new_pr} else there).append({"list": "problems", "description": n[0].upper() + n[1:], "label": n[0].upper() + n[1:]})
    return {"counts": bool(new_al or new_pr), "rows": rows, "there": [f"{x['label']} is on the {'allergy' if x['list'] == 'allergies' else 'problem'} list already" for x in there]}
