"""A fact about the patient told to the visit assistant: "He is allergic to brimonidine.", "She has asthma."

Before, such a sentence was looked up in the record like a question, and an allergy told to the assistant ended in a search: it stood in no text, on no list and in no drug
check. Now the page places it (web/lib/assistant/useFacts.ts), and this module answers what it says about one sentence. It stores nothing.

- `counts` and `reads`: does the drug check read an allergy or a disease of this patient in it, and which? said_risks.py decides, the very code that reads the dictation, so the
  page never says "it counts" of words the check would pass over: "allergic to sulfa and Flubbox" counts for sulfa, and the page names only that.
- `rows`: the entries one press puts on the allergy list or the problem list, in the words that were said. The grammar is closed: EVERY sentence is one of the forms below and every
  word of it is known, else there is no row at all and the words only go into the text. So a relative, a doubt, a denial, a question, "no longer", "in the past" and a correction in
  the next sentence never become an entry. To understand more add words or a form, never let an unknown word pass. Two reviewers' lessons: "or" is no list, "he has red eyes" behind an
  allergy is today's complaint, and "new allergy, Pataday" is the treatment.
- `there`: what the chart says already in the same words. Another reaction, or a disease that is only related (asthma, COPD), is a new row.
"""
import re

from pydantic import BaseModel

from . import said_risks as risks, spelling, told

I = re.I
_WHO = r"(?:(?:the |this |my |our )?(?:patient|pt)|he|she)"      # not "they": it may be the family
_IS, _HAS = rf"(?:{_WHO}(?:'s| is| are) |is )", rf"(?:(?:{_WHO}(?:'s| has| have)|has)(?: got)? )"
_MORE = r"(?:(?:also|now|still|very|really|severely|badly|highly) )*"
_LIST = r"(?P<what>.+?)"
_ON = r" (?:to|on|onto|in) (?:the |her |his |their )?"
# the allergy forms: `what` = the substances, `how` = what it did
_ALLERGY = [re.compile(p, I) for p in (          # `sep` = how the substance is joined; `bad` = the forms that tell what a drug did, where the eye itself may be the reaction
    rf"(?:{_IS}|(?:patient|pt) )?{_MORE}allergic to:? (?P<rest>.+)",
    rf"(?:drug )?allergies: (?P<rest>.+)",
    rf"(?:please )?(?:note|record|write down|put down|add|enter|document) (?:an? |the |her |his |their )?(?:new )?(?:drug )?allergy(?P<sep> to|,|:| for) (?P<rest>.+)",
    rf"(?:please )?(?:note|record|write down|put down|add|enter|document) (?:an? |the |her |his )?(?:new )?(?:drug )?{_LIST} allergy",
    rf"(?:please )?(?:note|record|mark|list|enter|add) {_LIST} as an? (?:new |drug )?allergy",
    rf"(?:please )?(?:mark|list|record) (?:him|her|the patient) as allergic to (?P<rest>.+)",
    rf"(?:please )?(?:put|add|enter) {_LIST}{_ON}(?:allergy list|allergies|list of allergies)",
    rf"(?:{_HAS}{_MORE})?(?:an? )?(?:new |known |severe |bad )*(?:drug )?allergy(?P<sep> to|,|:)? (?P<rest>.+)",
    rf"(?:{_HAS}{_MORE}(?:an? )?)?(?:new |known |severe |bad )*{_LIST} allergy",
    rf"{_WHO} (?:had|has|have|gets|got) (?:an? )?(?:bad |severe |allergic |skin )*reactions? to (?P<bad>.+)",
    rf"{_WHO} (?:reacts|reacted) (?:badly )?to (?P<bad>.+)",
    rf"(?:{_WHO} )?(?:(?:can|could|does|did|do)(?: not|n'?t)|cannot|can'?t) tolerate (?P<bad>.+)",
)]
# What a reaction may be told with. Every word must be here; those of _LEAD are left off its beginning.
_BODY = frozenset("""hives rash rashes anaphylaxis anaphylactic shock swelling swollen swelled nausea nauseous vomiting vomited blisters blistering stevens-johnson sjs peeling wheezing trouble breathing breath diarrhea""".split())
_SIGNS = _BODY | frozenset("itching itchy itch itched red redness burning burned burn stinging stung irritation irritated dermatitis conjunctivitis dizziness dizzy headache headaches".split())
_REST = frozenset("""bad severe mild moderate terrible awful skin follicular eye eyes lid lids eyelid eyelids face facial lip lips tongue throat mouth upset stomach shortness difficulty of and the with in all over
    his her their very puffy syndrome both contact allergic a an""".split())
_OF_THE_EYE = frozenset("eye eyes lid lids eyelid eyelids follicular".split())
_LEAD = frozenset("it that this which they gave gives give caused causes cause made makes make him her his them their he she gets got broke breaks out in with and a an the from who developed develops as".split())
_DID = re.compile(r"(?:(?:it|that|this|which|they) )?(?:gave|gives|caused|causes|causing|made|makes)\b", I)      # surely what the drug did, not what is wrong today
_WHEN = re.compile(r"[, ]+(?:(?:last|this) (?:year|time|visit|winter|spring|summer|fall)|(?:a |two |three |four |five |six |ten |\d+ )?(?:few )?(?:days?|weeks?|months?|years?) ago|in (?:january|february|march|april|may|june|july|august|september|october|november|december)|before)$", I)
_NOW = re.compile(r",? (?:now|too|as well)$", I)
_STEROID = re.compile(r"steroids?|predniso|loteprednol|fluorometholone|dexamethasone|difluprednate", I)      # "cannot tolerate steroids", "reacts to steroids": the pressure
_JOIN = re.compile(r"\s*(?:,\s*and\b|,|/|&|\band\b)\s*", I)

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


# Without a question mark: "Is Nora allergic to sulfa", "Has asthma been ruled out" are asked; "Has asthma for years", "Is asthmatic", "Was ruled out last year" are told. Closed forms of what is ASKED:
# all else is told, because a finding or a correction taken for a question would be lost. The same rule: facts.ts, OPENS.
_NO_SUBJECT = r"(?!\w+ly |(?:on|in|at|off|an?|not|no|never|now|also|still|always|long|just|otherwise|already|since|very|really|quite|so|known|allergic|only|barely|hardly|both|and|but) )"
_OPENS = [re.compile(p, I) for p in (
    r"(?:is|are|was|were|does|do|did|has|have|had|can|could)(?:n'?t| not)? (?:he|she|they|it|there|we|you|i|any\w*|this|that|(?:the )?(?:patient|pt)|(?:mrs?|ms|miss|dr)\.? (?!(?:and|in|with|both|or|on|for|since)\b)[a-z]+)\b(?<!had it(?= (?:as|when|for|in|before|once|until|years?)\b))",
    r"(?:is|are|was|were|does|do|did|can|could) (?:the|his|her|their|my) (?:[\w'-]+ )+\w", r"(?:has|have|had) (?:the|his|her|their) (?:[\w'-]+ ){1,3}(?:been|gone|improved|changed|ever|had|got|come|risen|dropped|progressed|worsened)\b",
    r"(?:does|do|did) (?!(?:not|well|fine|poorly|ok|okay|better|great|have|has|use|take|smoke|drive|drink|report|wear|get|feel|deny|react|break|wheeze|develop|swell|itch|burn|sting|tolerate|complain|say|want|need|come|go|see|notice|stop|start|miss|try)\b)\w",
    rf"(?:is|are|was|were) {_NO_SUBJECT}(?:(?!(?:and|but|that|which|who|or)\b)[\w'-]+ ){{1,3}}(?:been|on (?:the|her|his|file)|safe|ok|okay|listed|charted|documented|recorded|contraindicated|allowed|a (?:problem|concern|risk|side effect)|bad for|ever)\b",
    rf"(?:has|have|had) {_NO_SUBJECT}(?:(?!(?:and|but|that|which|who|or)\b)[\w'-]+ ){{1,3}}(?:been|ever|on (?:(?:the|her|his) (?:\w+ )?(?:list|chart)))\b",
    rf"(?:is|was) {_NO_SUBJECT}[\w'-]+ (?:allergic|intolerant|asthmatic|diabetic|pregnant|taking|using)\b", rf"(?:can|could) {_NO_SUBJECT}[\w'-]+ (?:cause|be|trigger|make|hurt|worsen|give|have|take|use|get)\b",
    r"(?-i:[Ii]s|[Aa]re|[Cc]an|[Cc]ould) (?!(?:allergic|asthmatic|diabetic|on|not|now|also|known)\b)(?-i:[A-Z][a-z]+) \w", r"(?-i:[Hh]as|[Hh]ad|[Ww]as) (?-i:[A-Z][a-z]+) (?:been|had|ever|got|any|taken|used|tried|asthma|copd|glaucoma|diabetes|allergic|seen|diagnosed)\b")]
_ELSE_ASKS = re.compile(r"\W*(?:(?:all|any|my|our|the|of|other|every) )*(?:everyone|everybody|anyone|anybody|patients (?:allergic|with|without|on|who|that|taking|in|over|under|above|below|not|still|due|having|seen|whose))\b|\W*(?:should|would|will|any|what(?! am i)|which|when|where|who(?! knows)|whose|why|how|if|whether)\b|.*\?\s*$"
                        r"|.*\b(?:or not|yes or no|(?:is|does|has|do|have|are)n'?t (?:he|she|they|it)|correct|huh)\W*$|.*(?:,\s*|allerg.*\b)right\W*$", I | re.S)      # "..., isn't he"


_SENTENCES = re.compile(r"(?<=[.!?;])(?<!\bmr\.)(?<!\bms\.)(?<!\bdr\.)(?<!\bpt\.)(?<!\bmrs\.)\s+|\n+", re.I)


def _asks(words: str) -> bool:
    if len(parts := [x for x in _SENTENCES.split(words.strip()) if x.strip()]) > 1:      # a statement of several sentences is asked only when every one of them is
        return all(map(_asks, parts))
    w = re.sub(r"^\W+", "", words.replace("\u2019", "'"))
    return bool(_ELSE_ASKS.match(w)) or not re.match(r"did i say\b", w, I) and any(p.match(w) for p in _OPENS)




class Said(BaseModel):
    words: told.Sentence


# "By the way, ...", "Turns out ...": says nothing about the fact itself
_LEAD_IN = re.compile(r"^(?:(?:oh|ok(?:ay)?|by the way|also|and|fyi|so|well|(?:it )?turns out(?: that)?|(?:i )?(?:just )?found out(?: that)?|(?:patient |pt )?(?:reports|states)(?: that)?|careful|remember|heads up|just so you know|keep in mind(?: that)?|note that|please note that|(?:make a )?note(?: down)? that)[,:]? )+(?=\S)", I)


def _flat(s: str) -> str:
    s = re.sub(r"\b(he|she)s\b", r"\1's", " ".join(s.replace("\u2019", "'").split()), flags=I)
    return _LEAD_IN.sub("", s.strip(" .!")).removesuffix(" please").rstrip(" ,")


def _substances(what: str) -> list[str] | None:
    """Every item of the list is a substance the drug check knows, or None."""
    out = []
    for x in _JOIN.split(re.sub(r"^(?:the |any |all )?(?=\w)", "", what.strip(" ,"))):
        words = re.sub(r"(?:\s+\d+(?:\.\d+)? ?%)?(?:\s+(?:(?:eye ?)?drops?|pills?|tablets?|antibiotics?|drugs|tape))?$", "", x.strip().lower()).split()
        if not words:
            return None
        name, n = risks._names(words, 0)
        if not name or n != len(words):
            return None
        out.append(name)
    return list(dict.fromkeys(out)) or None


def _reaction(words: str, bad: bool) -> str | None:
    """What it did, in the words said: "it gave him red eyes" = "red eyes". None: a word nobody knows, or it may be what is wrong today ("allergic to sulfa, he has red eyes")."""
    if re.search(r"^\W*(?:both|all|each)\b(?! (?:eyes|lids|eyelids))|\b(?:with|from|to) both$|,\s*both\W*$", words, I):      # "penicillin, sulfa (both rash)"
        return None
    did = bad or _DID.match(words)
    w = re.sub(r"[,;:()\-\u2013](?!johnson)", " ", words.lower()).split()
    if not w or any(x not in _SIGNS and x not in _REST and x not in _LEAD for x in w) or not any(x in (_SIGNS if did else _BODY) for x in w) and not (did and {"upset", "stomach"} <= set(w)) or not did and any(x in _OF_THE_EYE for x in w):
        return None
    while w and w[0] in _LEAD:
        w.pop(0)
    return " ".join(w)


def _items(what: str) -> list[tuple[str, str | None]] | None:
    """The substances of a list, each with the reaction that stands in brackets behind it: "sulfa (rash) and penicillin"."""
    out: dict[str, str | None] = {}
    parts = re.split(r"\(([^()]*)\)", what)
    for i in range(0, len(parts), 2):
        words = re.sub(r"^\s*(?:,\s*and\b|,|/|&|and\b)|(?:,\s*and|,|/|&|\band)\s*$", "", parts[i], flags=I)
        if not words.strip():
            if i == 0 or i < len(parts) - 1:
                return None
            continue
        if not (found := _substances(words)):
            return None
        for n in found:
            out.setdefault(n, None)
        if i + 1 < len(parts):
            if not (did := _reaction(parts[i + 1], False)):
                return None
            out[found[-1]] = did
    return list(out.items()) or None


def _allergy(s: str) -> list[tuple[str, str | None]] | None:
    """[(substance, what it did)]. A reaction behind a list of several belongs to nobody can say which: no entry then."""
    late = re.search(r"\bnow$", s, I)               # "allergic to sulfa, wheezing now" is today's trouble
    s = _NOW.sub("", s)
    for form in _ALLERGY:
        if not (m := form.fullmatch(s)):
            continue
        g = m.groupdict()
        if g.get("what"):
            if found := _substances(g["what"]):
                return [(n, None) for n in found]
            continue
        bad, sep = bool(g.get("bad")), g.get("sep", " to")
        rest = _WHEN.sub("", g["bad"]) if bad else g["rest"]
        fits = lambda found: found and not (bad and any(map(_STEROID.search, found)) or sep != " to" and set(found) - risks.CULPRITS)      # noqa: E731
        if (found := _items(rest)) and fits([n for n, _ in found]):
            return None if late and any(did for _, did in found) else found
        for cut in re.finditer(r"\s*[,;:(]\s*|\s+-\s+|\s+(?=(?:with|which|that|it|he|she|they|causes?|caused|causing|gave|gives|gets)\b)", rest):      # the list ends where the reaction begins
            if fits(found := _substances(rest[:cut.start()])) and (did := _reaction(rest[cut.end():].rstrip(")"), bad)):
                return [(found[0], did)] if len(found) == 1 and not late else None
    return None


def _problems(s: str) -> list[str] | None:
    s = _NOW.sub("", s)
    if _DIALYSIS.fullmatch(s):
        return ["on dialysis"]
    for form in _PROBLEM:
        if m := form.fullmatch(s):
            what = [_DISEASE.get(x.strip().lower()) for x in _JOIN.split(m["what"])]
            if what and all(what):
                return list(dict.fromkeys(what))
    return None


def _entries(text: str) -> list[dict]:
    """The entries of these words, or none at all when one sentence of them is anything else."""
    out, who = [], set()
    for s in filter(None, map(_flat, _SENTENCES.split(text.strip()))):
        who |= {w.lower() for w in re.findall(r"\b(?:he|she)\b", s, I)}
        if out and out[-1]["list"] == "allergies" and not out[-1]["reaction"] and sum(r["list"] == "allergies" for r in out) == 1 and not set(re.findall(r"[\w-]+", s.lower())) - _BODY - {"severe", "bad", "a"} and (did := _reaction(s, False)):      # "He is allergic to sulfa. Hives."
            out[-1]["reaction"] = did
        elif found := _allergy(s):
            out += [{"list": "allergies", "substance": n, "reaction": did} for n, did in found]
        elif ill := _problems(s):
            out += [{"list": "problems", "description": n[0].upper() + n[1:]} for n in ill]
        else:
            return []
    if len(who) > 1:                      # two people
        return []
    for r in out:
        r["label"] = r["description"] if r["list"] == "problems" else r["substance"][0].upper() + r["substance"][1:] + (f" ({r['reaction']})" if r["reaction"] else "")
    return list({r["label"]: r for r in out}.values())


_KIN = r"(?:(?:in |with )?(?:her |his |the )?(?:family|mother|father|mom|dad|parents?|brother|sister|siblings?|son|daughter|wife|husband|spouse|aunt|uncle|cousin|grand\w+|relatives?|maternal|paternal)\b(?! (?:doctor|physician|practi\w+|confirms|reports|says)))"
_NO = r"(?:no|not|never|without|den(?:y|ies|ied|ying)|negative(?: for)?|rule[sd]?[- ]?out|r/o|possible|suspected|questionable|risk(?: of| for)?|childhood|resolved|former)"
_NOT_HIS = re.compile(rf"^\W*(?:{_NO}\b|{_KIN})|\b{_NO}(?: \w+)?\W*$|{_KIN}\W*$|\b{_KIN}(?: history\b|:)", I)
_TAKEN_BACK = re.compile(rf"^\s*\?|^[\s:,(-]*(?:(?:the )?(?:patient|pt) )?(?:no|none|not|never|denie[sd])\s*(?:[),.;]|$)|^[\s:,(-]*(?:history )?{_KIN}|\bfamily history\b|\b(?:no longer|never (?:confirmed|had|diagnosed|proven)|not (?:confirmed|present|found|proven)|denie[sd]|ruled? out|r/o|possible|suspected|questionable|unclear|unconfirmed|unlikely|resolved|outgr\w+|childhood)\b", I)


def _of_today(disease: str, entry: str) -> bool:
    """The entry says it of this patient and as true: not "Family history: diabetes, asthma", "Asthma, denies", "Asthma?"; but "Asthma, no inhaler" does."""
    before, _, after = entry.lower().partition(disease.lower())
    return not _NOT_HIS.search(before) and not _TAKEN_BACK.search(after)


def _is_there(r: dict, chart: dict) -> bool:
    """The chart holds it in the same words, and that entry says it of this patient today: "Family history of asthma", "Asthma ruled out" and the reaction "no hives" do not."""
    same = lambda a, b: re.search(rf"(?<![\w-]){re.escape((a or '').lower())}(?![\w-])", (b or "").lower())      # noqa: E731
    if r["list"] == "problems":
        said = "He is on dialysis." if r["description"] == "On dialysis" else f"He has {r['description']}."
        return any(p.get("status", "active") == "active" and same(r["description"], p["description"]) and _of_today(r["description"], p["description"])
                   and not risks.not_on_chart({"allergies": [], "problems": [p], "next_time": []}, said)[1] for p in chart["problems"])
    return any((r["substance"].lower() == a["substance"].strip().lower() or [r["substance"]] == _substances(a["substance"]))
               and (not r["reaction"] or same(r["reaction"], a.get("reaction")) and not re.search(r"\b(?:no|not|never|without|den\w+)\b", a["reaction"], I)) for a in chart["allergies"])


def _respelled(words: str) -> list[dict]:
    """The entries when a name is misspelled: each with the word as it was `written`, and `ask` when it is not sure what was meant ("sufla", two drugs that fit). Such a row has a button of its own."""
    out: dict[str, dict] = {}
    for text, swaps in spelling.variants(words):
        for r in _entries(text):
            was = [swaps[w] for w in r.get("substance", "").split() if w in swaps]
            row = r | ({"written": " ".join(w for w, _ in was)} if was else {}) | ({"ask": True} if any(not sure for _, sure in was) else {})
            out.setdefault(r["label"], row)
    return list(out.values())


def look(words: str, lists: dict) -> dict:
    """{counts, reads, rows, there, unread} of what was told in one go. `lists` = the chart (chart_lists); notes for the next visit have nothing to do with it. `unread`: an allergy in it that the drug checks cannot read."""
    chart, nothing = {**lists, "next_time": []}, {"allergies": [], "problems": [], "next_time": []}
    if _asks(words):
        return {"counts": False, "reads": [], "rows": [], "there": [], "unread": []}
    words = spelling.illness(spelling.allergic(words))
    al, ill = ([x for x in found if not x.get("kin")] for found in risks.not_on_chart(nothing, words if re.search(r"[.!?]\s*$", words) else f"{words}."))
    rows = _entries(words) or _respelled(words)
    if not all(r["substance"] in {a["substance"] for a in al} if r["list"] == "allergies" else any(p["why"] for p in ill) for r in rows):      # the check reads the same in it
        rows = []
    rows += [r | {"substance": x, "label": x[0].upper() + x[1:] + (f" ({r['reaction']})" if r["reaction"] else "")} for r in rows if r.get("ask") for w in [r["written"]] for x in spelling.others(w)]
    there = [r for r in rows if _is_there(r, chart)]
    return {"counts": bool(al or ill), "reads": [*(a["substance"] + (f" (written {a['written']})" if a.get("written") else "") for a in al), *(p["description"] for p in ill)], "rows": [r for r in rows if r not in there],
            "there": [f"{x['label']} is on the {'allergy' if x['list'] == 'allergies' else 'problem'} list already" for x in there], "unread": risks.unread(words)}
