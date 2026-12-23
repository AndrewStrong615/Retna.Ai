"""Letters to other doctors, written from the signed note (migration 039).

"Letter to primary care" in a plan used to do nothing: no letter, no task, no question. Now signing writes it: when the note asks for a letter (or the
dictation, if the note says nothing about letters), and once for a referring doctor who is new on the patient's file. The signing window names each letter and
the physician can take it off. The front desk gets one task, prints the letter and records how it went. This app sends nothing.

The text holds only what was signed: the note's own words, the technician's numbers in it, and the corrections added since. Nothing is summarised.
"""
import hashlib
import re
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, coverage, db
from .main import FRONT, _task, app, conn_for
from .textcheck import required_text, trim

# ---------- is a letter asked for, and to whom? ----------
# Every letter found is a line in the signing window, so a wrong one costs a press; one that is missed is gone without a trace. So: what is surely history, refused, or the
# patient's own errand is left out; what is unsure ("if the A1c is over 9", "a letter" with nobody understood) is a line too, left off until the physician puts it on.

_LOWER = (r"(?: (?!(?:today|tonight|tomorrow|yesterday|only|now|soon|instead|asap|please|thanks?|stat|letters?|and|or|about|regarding|re|for|with|of|that|od|os|ou|oct|md|do|if|when|also|too|as|again|right|away|here|there|office|"
          r"clinic|team|practice|know|informed|updated|notified|copied|is|was|will|needs?|findings|results|sorry|actually|directly|immediately|first|return|plan|follow|monitor|recheck|continue|observe|start|stop)\b)[a-z][a-z'-]+"
          r"(?=\s*$|[.,;]| (?:about|regarding|re|and|know|that|of)\b))")          # "dr ann lee", typed or transcribed without capitals
_NAMED = (r"(?:dr|doctor) (?!(?:dr|to|about|that|and|for|with|know|who|in|on|today|at|is|the|or|if|will|should|a|an|od|os|ou)\b)(?:(?:de|la|van|von|der|den|del|al|el|st) )*[a-z][\w-]*(?:'(?!s\b)\w+)?"
          rf"(?:(?-i: (?!(?:OD|OS|OU|OCT|MD|DO|Only|A1c|Return|RTC|Follow|Continue|Monitor|Plan|Also|Letter|Send|Start|Stop|Observe|Recheck|Repeat|Order|Refer|Check|Schedule|Increase|Decrease|Add|Use|New|No|If|See|Call|Patient|Discussed|Reviewed|Will|We|I|She|He|They|The|And|To)\b)(?:de |la |van |von |der )*[A-Z][\w'-]*){{1,2}}|{_LOWER})?")
_PRIMARY = (r"(?:pcp|pmd|primary(?: care)?(?: (?:doctor|dr|physician|provider|team|clinic|office))?|family (?:doctor|physician|medicine|practice|practitioner)|general practitioner|"
            r"gp|internist|internal medicine|(?:regular|medical) doctor)")
_REFERRING = (r"(?:referring (?:\w+ )?(?:doctor|dr|physician|provider|optometrist|ophthalmologist|clinic|office|od|md)|referring(?=\W*$|[.,;]| and\b)|(?:doctor|optometrist|physician) who (?:referred|sent) "
              r"(?:her|him|them|the patient))")
_FIELD = r"(?:p[ae]?ediatric|retinal?|glaucoma|corneal?|uveitis|vitreoretinal|oculoplastics?|cataract|neuro|vascular|transplant|diabetes|kidney|dialysis|heart|sleep|headache|pain|wound|infectious disease)"
_OTHER = (rf"(?:(?:{_FIELD} )?(?:endocrinolog|cardiolog|rheumatolog|neurolog|nephrolog|oncolog|dermatolog|pulmonolog|hematolog|gyn[ae]?ecolog|urolog|optometr|ophthalmolog)(?:ist|y)|allergist|p[ae]?ediatrician|psychiatrist|"
          rf"neuro-?ophthalmolog(?:ist|y)|obstetrician|podiatr(?:ist|y)|(?:{_FIELD} )?(?:surgeon|specialist)|(?:{_FIELD}|co-?managing|regular eye|eye|other|outside) (?:doctor|clinic|cent(?:er|re)|team|service|department|group|od|md|optometrist|ophthalmologist)|nursing home|"
          r"infectious disease|ent|endo|ob(?:-?gyn)?|(?:np|nurse practitioner|pa)(?-i:(?: [A-Z][\w-]+){1,2})?|(?<=(?:.her|.his|your) )(?:own )?(?:doctor|physician|provider)|(?<=their )(?:own )?(?:doctor|physician|provider))")
_SERVICE = r"(?:retina|cornea|glaucoma|uveitis|oculoplastics|neuro)(?: (?:at|service|clinic)\b| \w+ (?:clinic|associates)\b|(?=\W*$|[.,;)]| (?:about|re|regarding|and|for|with|today)\b))"      # "Dr. Lee, retina", "letter to retina"
_OF = r"(?:(?:both|the|her|his|their|your|a|an|new|patient'?s|pt'?s) ){0,3}"
_END = r"\b(?!'s\b(?! (?:office|clinic|team|practice)))"
_WHO = rf"{_OF}(?:(?:{_REFERRING}|{_PRIMARY}|{_OTHER}){_END}(?:,? {_NAMED}{_END})?|{_NAMED}{_END}(?:(?:,| in| from|,? with| at| -| (?=\())?[ (]+{_OF}(?:{_REFERRING}|{_PRIMARY}|{_OTHER})\b|(?: in| from| at| -)?[ (]+{_SERVICE}|, (?!glaucoma|uveitis){_SERVICE})?)"
_W = r"(?!(?:from|to|no|not|if|because|was|were|been)\b)[\w'/-]+"                      # a word between "letter" and "to"
_LETTER = r"(?:letters?|ltr|correspondence|reply|messages?|notes?|reports?|cop(?:y|ies)|summary|update|findings|results|fax|e-?mail)"
_PAPER = rf"(?:{_LETTER}|this|it|everything|photos?|pictures?|images?|octs?|scans?|fields?|records|labs?|chart)"
_TELL = r"(?:inform|notify|update|tell|alert|message|write(?: to)?|fax|e-?mail|cc:?|copy)"
_ASKS = [re.compile(p, re.I) for p in (
    rf"\b(?P<noun>{_LETTER}) (?:{_W} ){{0,6}}?(?:(?:is |are |will be |to be |to )?(?:sent |communicated |go(?:es)? )?to|for) (?P<to>{_WHO})",
    rf"\b(?:letters?|ltr|cc)(?:: ?| - | )(?P<to>{_WHO})",
    rf"\b(?:send|give) (?P<to>{_WHO}) (?:an?|the|this|our|my|today's) (?:\w+ )?{_PAPER}\b",
    rf"\b(?:fax|mail|forward) to (?P<to>{_WHO})",
    rf"\b(?:send|fax|mail|forward) (?:{_W} ){{0,5}}?{_PAPER} (?:{_W} ){{0,5}}?to (?P<to>{_WHO})",
    rf"\b(?P<noun>letter|ltr|notes?|copy) to (?P<to>{_SERVICE})",
    rf"\b(?P<tell>communicate) (?:{_W} ){{1,5}}?(?:to|with) (?P<to>{_WHO})",
    rf"\bshare (?:{_W} ){{1,5}}?with (?P<to>{_WHO})",
    rf"\b(?P<tell>{_TELL})(?: to)? (?P<to>{_WHO})",
    rf"\b(?P<tell>let) (?P<to>{_WHO})(?:'s office)? know\b",
    rf"\b(?P<tell>make) (?P<to>{_WHO}) aware\b",
    rf"\b(?P<tell>loop in|(?P<perhaps>call|contact|reach out to|(?:coordinate|communicate) (?:\w+ )?with)) (?P<to>{_WHO})",
    rf"\b(?P<tell>keep) (?P<to>{_WHO}) (?:informed|updated|posted|in the loop)\b",
    rf"\b(?P<to>{_WHO}),? (?:(?:to|should|will|must|needs to) be (?:notified|informed|updated|copied)|(?:should |will |to |must |needs to )?(?:gets?|receives?) (?:an? |the |our )?(?:\w+ )?{_LETTER})\b",
    rf"\b(?P<to>{_WHO}) (?:letter|update)\b(?! (?:from|reviewed|received|dated|says|states|noted))")]
_AND = re.compile(rf"\s*(?:, and|,|and|&|/|plus|as well as|also)(?: (?:and|also))? ?(?:(?:one |a copy |another )?to )?(?P<to>{_WHO})(?=\W*(?:$|,|and\b|&|/|plus\b|[.;]|about\b|re\b|regarding\b))", re.I)
_BUT_NOT = re.compile(rf"\s*,? (?:and |but )?(?:not|instead of) (?:to )?(?P<to>{_WHO})", re.I)
_NO = r"(?:no|without|skip|\w+n't|not|never|no longer|cancel\w*|forget|disregard|avoid|stop|withdraw|retract|delete|remove|omit|hold(?: off)?(?: on)?|declin\w+|refus\w+)"
_NOT_BEFORE = re.compile(rf"\b{_NO}(?: (?:us|me|we|i|think|believe|bother|be|was|were|let|wish|like|consent|agree|authori[sz]e|permission|need|needs|necessary|required|have|want|wants|to|for|send|write|a|an|the|any|further|more|new|formal|separate|another|this|that|on|with|sending|writing|time|today|going|plan|planning))*\s*$", re.I)
_NOT_AFTER = re.compile(r"^\W*(?:(?:today|this time|at this time|is|are|actually|sorry|on second thought|wait|no wait|no)\W+)*(?:(?:never ?mind|(?:scratch|strike|cancel) that|forget (?:it|that))(?=\W*(?:$|[.,;]))|"
                        r"(?:not?|never|isn't|won't be|will not be|does not need to be|doesn't need to be|don't|do not|cancel|unnecessary|declined|(?:should|must|can) not (?:be|go)|(?:is|was) (?:a mistake|(?:entered )?in error))(?=\W*(?:$|[.,;]| (?:needed|necessary|required|indicated|sent|send|mailed|written|write|out|it|that|this|the letter)\b)))", re.I)
_NONE = re.compile(rf"\b{_NO} (?:(?:need|want|wants|to|for|send|sending|write|a|an|all|any|other|more|further|the|this|that) )*(?:letters?|messages?)\b(?! (?:(?:is |are )?(?:needed |necessary |required )?(?:to|for)|from|was|were|has|had|received|came|yet|sent|on file)\b)", re.I)
_WAS = r"(?:sent|mailed|faxed|wrote|received|got|reviewed|brought)"
_NOT_YET = re.compile(r"\b(?:until|till|unless|yet|before|for now|for the moment|at the moment|right now|first|(?:mail|fax|hand) it)\b", re.I)      # "do not send it to PCP until the A1c is back" is no refusal
_OVER = re.compile(rf"(?:\b{_WAS} (?:(?:her|him|them|us) )?(?:a|an|the|our|his|her|their|your|that|this)(?: \w+)? |\b(?:last|previous|prior|old|earlier|recent|per|according to)(?: the| a| our)? )$", re.I)    # history, not a request
_OVER_AFTER = re.compile(r"^(?:\s+(?!and\b|but\b|not\b|send\b)[\w']+)?\s+(?:already|went out|was sent|were sent|has been sent|last (?:visit|time|week|month|year)|previously(?! not)|reviewed|(?:19|20)\d\d)\b", re.I)
_PERHAPS_OVER = re.compile(rf"\b(?:{_WAS}|already) (?:(?!and\b|but\b|will\b)\w+ ){{0,2}}$", re.I)
_PERHAPS_AFTER = re.compile(r"^,? (?:(?:was|were|has|had) (?:not|never)|(?:was |were )?(?:sent|mailed|faxed|done)|can wait|on hold|by (?:tele)?phone|later(?! today)|(?:at |by )?(?:the )?next (?:visit|time)|(?:in \w+ )?should have)\b", re.I)
_EYE_CHART = re.compile(r"\b(?:reads?|reading|sees?|chart|lines?|gain\w*|lost|loses|etdrs|vision|acuity|identif\w+)\b", re.I)
_PATIENT = r"(?:patient|pt|she|he|they|mother|father|daughter|son|wife|husband|family|you|her|him|them)"
_BY_PATIENT = re.compile(rf"\b{_PATIENT}(?:'s)?(?: (?:also|then|now|still|always|herself|himself))? (?:will|should|to|can|must|may|(?:wants|agrees|plans|is going) to) (?:(?!us\b)\w+ ){{0,2}}$", re.I)
_SOMEBODY_WILL = re.compile(r"\b(?!(?:i|we|us|and|but|then|also|staff|office|desk|technician|tech|today)\b)[a-z][\w'.-]* (?:will|should|is going to|plans to) (?:\w+ ){0,3}$", re.I)      # "Dr. Lee will send ..."
_SHE_WILL = re.compile(rf"\b{_PATIENT} (?:understand|agree|know|verbali[sz]|voice)\w*\b.* and will (?:\w+ )?$", re.I)
_AND_WE = re.compile(r"^\W*(?:and |also )?(?:\w+ly )?(?:(?:findings|results|exam|plan|everything|this|diagnosis|treatment)(?: \w+){0,3} )?(?:discuss|review|spoke|talked|explain|counsel|reassur|advis|educat|told)\w*\b.* and (?:we |i )?(?:will|plan to|going to) (?:\w+ )?$", re.I)
_TOLD = re.compile(rf"\b(?:{_PATIENT}(?:'ll|'s)?|advis\w+|instruct\w+|counsel\w+|encourag\w+|urg\w+|remind\w+|ask(?:ed)?|told|recommend\w*|have|tell)\b", re.I)
_SURELY_TOLD = re.compile(rf"\b(?:{_PATIENT}|advis\w+|instruct\w+|counsel\w+|encourag\w+|urg\w+|remind\w+)\b", re.I)
_US = re.compile(r"\b(?:i|we|us|staff|front desk|office|team|technician|tech)\b", re.I)
_CLAUSE = re.compile(r"[,;:]| (?:and|then|so|but) (?=(?:i|we|will|i'll|we'll|then|let's|please)\b)", re.I)
_MAYBE = re.compile(r"\b(?:if|consider(?:ing)?|might|(?<!in )(?<!early )(?<!late )may|maybe|possibly|perhaps)\b(?! (?:not )?already)", re.I)
_IF = re.compile(r"^\W*(?:(?:and|but|also|then) )?(?:if|when|once|unless)\b(?!.*\b(?:call|calls|return|rtc|come|contact|go|er|emergency)\b)", re.I)      # "if vision drops call, letter to PCP" is no condition of the letter
_MAYBE_AFTER = re.compile(r"^\W*(?:today )?(?:if|(?:when|once|after)(?! (?:all(?=\W*(?:$|[.,;]))|today|this visit)| (?:this is |the note is |i )?(?:signed|sign|done|finished|complete))|as needed|unless|only)\b", re.I)
_SORRY = r"(?:sorry|oops|excuse me|actually|i mean|i meant|correction|or rather|rather|no(?=,| wait| make| just)|wait|make (?:that|it)|(?:scratch|strike) that|change (?:that|it)(?: to)?|on second thought)"
_INSTEAD = re.compile(rf"^(?:\W*{_SORRY}(?:\W+(?:{_SORRY}|a letter|letter|just|only))*\W+|(?: went to the wrong \w+\W+it)? (?:should|needs to|must|has to) (?:go|be sent|have gone|have been sent|be) )(?:to )?(?P<to>{_WHO})", re.I)
_UNSURE = re.compile(rf"^\W*{_SORRY}\W+(?:[\w']+\W*){{0,2}}(?:$|[.,;])", re.I)                    # "to Dr. Lee, sorry, Li"
_TITLE = re.compile(r"(?:dr|doctor|md|phd|fnp|dnp|aprn|facs|faao|jr|sr|i{2,3}|mrs?|ms|miss|prof)", re.I)
_DEGREE = {"DO", "OD", "NP", "PA", "C", "PA-C", "FNP-C"}                                         # only in capitals: Do is a surname
_NOBODY = re.compile(r"\W*(?:self(?:.?referr(?:ed|al))?|none|no|no ?one|nobody|n/?a|unknown|not known|walk.?in|(?:a )?friend|family(?: member)?|insurance|google|internet|website|online|(?:the )?patient)?\W*", re.I)
# a letter is spoken of (not the letters of the eye chart, not one that came in)
_A_LETTER = re.compile(r"\b(?:letter|ltr|letters (?=to\b)|dr the patient)\b(?! (?:from(?! today)|chart|acuity|line|size|better|worse|gain|loss|grade|received|reviewed|dated|states|says)\b)", re.I)
_CHART = re.compile(r"\b(?:\d+|one|two|three|each|every|single|missed|by|few|first|big|top|e|per) $", re.I)
_NOT_A_DOCTOR = re.compile(r"\b(?:letter|ltr|note)s? (?:[\w'/-]+ ){0,6}?(?:to|for) (?:[\w'/-]+ ){0,3}?(?:school|teacher|college|(?<!blood )(?<!lab )work(?!.?up)|employer|job|dmv|licen[cs]e|driving|jury|court|insur\w+|disability|airline|travel|landlord|attorney|lawyer|"
                           r"social security|prior auth\w*)\b", re.I)


def _sentences(text: str) -> list[str]:
    text = (text or "").replace("\u2019", "'")
    text = re.sub(r"\b(dr|doctor)(\.?) \[PATIENT\]", r"\1 the patient", text, flags=re.I)                    # the doctor has the patient's surname
    text = re.sub(r"(?:\b(?:mrs?|ms|miss)\.? )?\[PATIENT\](?:\s+\[PATIENT\])*", "the patient", text, flags=re.I)
    text = re.sub(r"\b(?:drs\.?|doctors) (\w[\w'-]*)(,? and |, )(?:dr\.? )?(\w[\w'-]*)", r"dr \1\2dr \3", text, flags=re.I)
    text = re.sub(r"\b(?:do not|don't|never|not to) forget(?: about)?(?: to)?\b", "please", text, flags=re.I)
    text = re.sub(r"\bp\.c\.p\b", "pcp", text, flags=re.I)
    text = re.sub(r"\b([Dd][Rr]|re|Re|RE)\.(?=\s*\w)|\b([Pp]t)\.(?=\s*[a-z])", lambda m: m[1] or m[2], text)
    text = re.sub(r"(?<=[Dd]r )St\.", "St", text)
    text = re.sub(r"(?<=[Dd]r )([A-Z])\.(?=\s*[A-Z])", r"\1", text)
    text = re.sub(r"[, ]*\b(?:uh|um|uhm|erm)\b,?", "", text, flags=re.I)
    text = re.sub(rf"\.\s+(?={_SORRY}|never ?mind\b|cancel that\b|forget (?:it|that)\b|(?:and |also )+(?:one |a copy )?to\b)", ", ", text, flags=re.I)      # "Letter to Dr. Lee. Sorry, Dr. Kim."
    return [re.sub(r"\s+", " ", s).strip() for s in re.split(r"(?<=[.;!?])\s+|\n+", text) if s.strip()]


def _parts(name: str | None) -> list[str]:
    """First name and surname, without titles, degrees or the practice behind them."""
    words = re.findall(r"[^\W\d_][\w'-]*", re.split(r",|\(| - |/", re.sub(r"\b([A-Z])\.(?=[A-Z]\b)", r"\1", name or ""))[0])
    while len(words) > 1 and _TITLE.fullmatch(words[0]):
        words = words[1:]
    while len(words) > 1 and (_TITLE.fullmatch(words[-1]) or words[-1] in _DEGREE):
        words = words[:-1]
    return [] if len(words) == 1 and _TITLE.fullmatch(words[0]) else [w.lower() for w in words]


def same_doctor(a: str | None, b: str | None) -> bool:
    """The same surname, and no two different first names. "Dr. Ann Lee" is "Dr. Lee" and "A. Lee MD", never "Dr. Ann Gomez" or "Dr. Bob Lee"."""
    x, y = _parts(a), _parts(b)
    return bool(x and y) and x[-1] == y[-1] and (len(x) < 2 or len(y) < 2 or x[0] == y[0] or 1 in (len(x[0]), len(y[0])) and x[0][0] == y[0][0])


def _who(words: str) -> dict:
    """One doctor: `key` is the same for every way the same one is named; the two the patient's file has a place for are 'primary care' and 'referring'. `role` = the specialty said beside a name."""
    name = re.search(_NAMED, words, re.I)
    rest = words[:name.start()] + words[name.end():] if name else words
    name = name and "Dr. " + " ".join(w[:1].upper() + w[1:] for w in name[0].split()[1:])
    if re.search(_REFERRING, rest, re.I):
        return {"key": "referring", "label": "the referring doctor", "named": name, "role": None}
    if re.search(rf"\b{_PRIMARY}\b", rest, re.I):
        return {"key": "primary care", "label": "primary care", "named": name, "role": None}
    other = re.search(rf"\b(?:{_OTHER}|{_SERVICE})(?!\w)", rest, re.I)
    if name:
        return {"key": "dr. " + (_parts(name) or [name.lower()])[-1][:110], "label": name[:120], "named": name, "role": other and other[0].lower()}
    label = re.sub(r"^(?:both|your|an?|patient's|pt's) ", "the ", words.strip(), flags=re.I)
    return {"key": re.sub(rf"^{_OF}", "", words.strip(), flags=re.I).lower()[:120], "label": label[:120], "named": None, "role": None}


def _named(words: str) -> tuple[str, str]:
    d = _who(words)
    return d["key"], d["named"].lower() if d["named"] and d["key"].startswith("dr. ") else d["key"]


def _sure(s: str, m, at: int) -> bool | None:
    """Is this a request to us? True, None = perhaps (offered), False = no."""
    before, tell = s[:m.start()], m.groupdict().get("tell")
    clauses = _CLAUSE.split(before)
    own = clauses[-1]                                                    # "discussed with the patient, will notify PCP": that is us
    if _OVER.search(before) or _OVER_AFTER.match(s[m.end():]) or _BY_PATIENT.search(before) or tell and re.match(r"your\b", m["to"], re.I) and not _US.search(own) or re.match(r"(?:did|does|has|have|was)\b.*\?$", s, re.I):
        return False
    if (m.groupdict().get("noun") or "").lower() == "report" and not own.strip() and re.search(r"\b(?:if|immediately|right away|asap|for)\b", s, re.I):
        return False                                                     # "report to Dr. Lee if ..." is said to the patient
    if tell and not _AND_WE.match(own) and (told := [t.end() for t in _TOLD.finditer(own)]) and not _US.search(own[told[-1]:]):
        return False if _SURELY_TOLD.search(own) and " and " not in own[told[-1]:] and re.search(r"\b(?:to|have|will|can|should|'ll|advis\w+|tell|told)\b", own, re.I) else None
    if m.groupdict().get("perhaps") or _UNSURE.match(s[at:]) and not _INSTEAD.match(s[at:]) or _SOMEBODY_WILL.search(own) or _SHE_WILL.search(before):
        return None
    if re.search(r"\bwrong (?:doctor|address|office|number|person|clinic)\b", s[at:], re.I):
        return None
    near = " ".join(own.split()[-10:])                                   # speech without punctuation is one endless clause
    if _MAYBE.search(near) or not own.strip() and len(clauses) > 1 and _IF.match(clauses[-2]) or _MAYBE_AFTER.match(s[at:]) or _PERHAPS_OVER.search(before) or _PERHAPS_AFTER.match(s[at:]):
        return None
    return True


def read(text: str | None) -> tuple[list[dict], set[str]]:
    """What these words say about letters: the ones they want ({"key", "label", "named", "role", "said", "off"}; `off` = perhaps), and the doctors who are to get none ('*' = nobody).
    Of two sentences about the same doctor the later one counts."""
    want, no = {}, set()
    for s in _sentences(text):
        asks, refused, seen = {}, {}, False                              # refused: key -> the name as said, "no letter to Dr. Bob Lee" is not about Dr. Ann Lee
        nobody = None if _EYE_CHART.search(s) else _NONE.search(s)
        if nobody and re.search(r"\b(?:other|more|further)\b", nobody[0], re.I) and (want or any(rx.search(s[:nobody.start()]) for rx in _ASKS) or "other" in nobody[0].lower()):
            nobody, seen = None, True                                    # "Letter to PCP, no other letters": the one asked for stays
        yet = _NOT_YET.search(s)
        if nobody:
            want, seen = {}, True
            no.add("*")
        for rx in _ASKS:
            for m in rx.finditer(s):
                seen, found, at = True, [m["to"]], m.end()
                while more := _AND.match(s, at):
                    found.append(more["to"])
                    at = more.end()
                other = _INSTEAD.match(s[at:])
                if not_to := bool(_NOT_BEFORE.search(s[:m.start()]) or not other and _NOT_AFTER.match(s[at:]) or nobody and nobody.start() > m.start()):
                    if not yet:
                        refused.update(map(_named, found))
                        continue
                elif (sure := _sure(s, m, at + (other.end() if other else 0))) is False:
                    continue
                if but := _BUT_NOT.match(s, at):
                    refused.update([_named(but["to"])])
                if other:
                    refused.update(x for x in map(_named, found) if x[0] != _who(other["to"])["key"])
                    found, at = [other["to"]], at + other.end()
                for d in map(_who, found):
                    if d["named"] and d["key"] in asks and asks[d["key"]]["named"] and not same_doctor(d["named"], asks[d["key"]]["named"]):
                        d["key"] = d["named"].lower()                    # Dr. Ann Lee and Dr. Bob Lee
                    if d["key"] not in asks or asks[d["key"]]["off"]:
                        asks[d["key"]] = {**d, "said": s[:400], "off": not_to or not sure}
        if _NOT_A_DOCTOR.search(s) and not _NOT_BEFORE.search(s[:_NOT_A_DOCTOR.search(s).start()]):
            asks["other letter"] = {"key": "other letter", "label": "somebody who is not a doctor", "named": None, "role": None, "said": s[:400], "off": True}
        elif not seen and any(not _CHART.search(s[:m.start()]) and not _NOT_BEFORE.search(s[:m.start()]) and not _OVER.search(s[:m.start()]) for m in _A_LETTER.finditer(s)):
            asks["letter"] = {"key": "letter", "label": "another doctor", "named": None, "role": None, "said": s[:400], "off": True}      # to whom was not understood
        for k in refused:
            want.pop(k, None)
        no |= set(refused.values())
        for k, d in asks.items():
            if k not in refused:
                no -= {x for x in no if x == k or x.startswith("dr. ") and same_doctor(x, d["named"])}
                if k not in want or want[k]["off"]:
                    want[k] = d
    return list(want.values()), no


def asked(text: str | None) -> list[dict]:
    return read(text)[0]


def _refused(no: set[str], key: str, name: str | None) -> bool:
    return "*" in no or key in no or any(k.startswith("dr. ") and same_doctor(k, name) for k in no)


_ONLY = set("please send write dictate a an the this today's todays today now asap letter letters ltr note report summary message update correspondence copy of with to for her his their our my visit exam examination eye "
            "findings results about regarding re on in and cc notify inform tell let know fax mail email forward diabetes diabetic retinopathy a1c hypertension blood pressure sugar glucose control cataract glaucoma "
            "both right left eyes severe moderate mild poor".split())


_TESTS = set("visit exam examination a1c blood pressure sugar glucose".split())


def only_a_letter(title: str) -> bool:
    """An order that is nothing but the letter ("Letter to primary care", "Notify PCP of findings"): the letter's own task stands for it. Every other word must be a known harmless one;
    anything else stays an order, because two tasks are better than none."""
    titles = _sentences(title)
    if len(titles) != 1 or not any(a["key"] not in ("letter", "other letter") for a in asked(title)):
        return False
    for part in re.split(r"[,;+&]|\b(?:and|plus|with)\b", re.sub(rf"\b{_WHO}", " ", titles[0], flags=re.I).lower()):
        subject = re.search(r"\b(?:about|regarding|re|of|on|for)\b", part)                         # "letter to PCP re A1c" is one thing, "A1c, letter to PCP" is two
        words = re.findall(r"[a-z][\w'-]*", part)
        if any(w not in _ONLY for w in words) or any(w in _TESTS for w in re.findall(r"[a-z][\w'-]*", part[:subject.start()] if subject else part)):
            return False
    return True


def _words(t, surname: str = "") -> str:
    """As signed. The patient's name was masked before the note was structured (also in "Dr. Lee", when the patient is a Lee)."""
    t = re.sub(r"\b(Dr|Doctor)(\.?) \[PATIENT\]", lambda m: f"{m[1]}{m[2]} {surname}".strip(), str(t or ""), flags=re.I)
    return re.sub(r"\[PATIENT\](?:\s+\[PATIENT\])*", "the patient", trim(t))


def _apart(a: dict, b: dict) -> bool:
    """The primary care doctor and a specialist who has the same surname."""
    return "primary care" in (a["key"], b["key"]) and a["key"] != b["key"] and bool(a["role"] or b["role"])


def _addressed(conn, patient_id, some: list[dict]) -> list[dict]:
    """Each doctor once, with the `name` the letter gets: the one on file, or the one that was said if that is somebody else."""
    p = conn.execute("SELECT primary_care_name, referring_name FROM patients WHERE patient_id = %s", (patient_id,)).fetchone()
    file, out = {"primary care": p["primary_care_name"], "referring": p["referring_name"]}, {}
    roles = {a["role"] for a in some} - {None}                                                      # "Dr. Shah, her endocrinologist" and "the endocrinologist" are one
    for a in some:
        on = [k for k, name in file.items() if a["named"] and same_doctor(name, a["named"]) and not (k == "primary care" and a["role"])]         # "letter to Dr. Lee", who is on file; two different Lees on file = nobody's address
        key = a["key"] if a["key"] in file or not on or len(on) == 2 and not same_doctor(*file.values()) else on[0]
        name = file.get(key) if file.get(key) and (not a["named"] or same_doctor(file[key], a["named"])) else a["named"]
        if key not in out and key not in roles and not any(name and same_doctor(name, b["name"]) and not _apart(a, {**b, "key": k}) for k, b in out.items()):
            out[key] = {**a, "key": key, "name": name}
    return list(out.values())


def wanted(conn, encounter, plan: str | None, follow_up: str | None, orders, draft) -> list[dict]:
    """The letters signing writes unless the physician takes them off (`off`: only if the physician puts them on). `why`: 'note' (it asks for the letter, `said`), 'dictation' (only
    the dictation does; no quote, those words were not signed) or 'new' (a referring doctor on file who has had none). `draft` = the newest AI draft: its transcript (masked) and content."""
    pid = encounter["patient_id"]
    out, no = read("\n".join([plan or "", follow_up or "", *(o.title for o in orders)]))
    if "*" in no:
        return _public(_addressed(conn, pid, out))
    speaks = bool(out or no)
    out = [{**a, "why": "note"} for a in out]
    c = draft["content"]
    drafted = {a["key"] for a in asked("\n".join([str((c.get("findings") or {}).get("plan_text") or ""), str(c.get("follow_up") or ""), *(str(o.get("title") or "") for o in c.get("orders") or [])]))}
    for a in asked(coverage.physician_words(draft["transcript"] or "")):      # the note names other doctors, or the physician took the words out of it: only offered
        if not _refused(no, a["key"], a["named"]) and a["key"] not in {x["key"] for x in out} and not (a["key"] == "letter" and out):
            out.append({**a, "said": None, "off": a["off"] or speaks or a["key"] in drafted, "why": "dictation"})
    out = _addressed(conn, pid, out)
    ref = conn.execute("SELECT referring_name AS name FROM patients WHERE patient_id = %s", (pid,)).fetchone()["name"]
    if ref and not _NOBODY.fullmatch(ref) and not _refused(no, "referring", ref) and not any(a["key"] == "referring" or same_doctor(a["name"], ref) or (a["name"] or "").lower() == ref.lower() for a in out):
        had = conn.execute("SELECT to_name AS name FROM letters WHERE patient_id = %(p)s AND recipient = 'referring' UNION ALL SELECT jsonb_array_elements_text(n.content->'letters_off') FROM notes n "
                           "JOIN encounters e USING (encounter_id, clinic_id) WHERE e.patient_id = %(p)s AND n.kind = 'signed'", {"p": pid}).fetchall()
        if not any(h["name"] is None or h["name"].lower() == ref.lower() or same_doctor(h["name"], ref) for h in had):
            out.append({"key": "referring", "label": "the referring doctor", "named": None, "said": None, "off": False, "why": "new", "name": ref})
    return _public(out)


def _public(some: list[dict]) -> list[dict]:
    return [{"key": a["key"], "label": a["label"], "said": _words(a["said"]) or None, "name": a["name"], "named": a["named"], "off": a["off"], "why": a.get("why", "note")} for a in some]


# ---------- the letter ----------

WHY = {"new": "This referring doctor is new on the patient's file.", "dictation": "The physician asked for it when dictating the visit."}


def write(conn, pid, encounter_id, a, corrects=None) -> UUID:
    """One letter, and the front desk's task to print it. `named` = the name the physician said; without one, the doctor on file is looked up again when the letter is opened."""
    who = a["label"] + (f": {a['name']}" if a["name"] and a["name"] != a["label"] else "")
    why = "The note or the chart was corrected after the first letter had gone. Print the corrected one and send it the same way." if corrects else \
        f"The note says: \u201c{a['said']}\u201d" if a["said"] else WHY[a["why"]]
    task = _task(conn, pid, encounter_id, "letter", ("Corrected letter to " if corrects else "Letter to ") + who, None, "frontdesk",
                 detail=why + ("" if a["name"] else " No name on file: ask the patient or the physician, and write it on the letter."))
    conn.execute("INSERT INTO letters (clinic_id, patient_id, encounter_id, task_id, recipient, label, named, said, corrects, to_name, to_contact) "
                 "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                 (pid, encounter_id, task, a["key"], a["label"], a["named"], a["said"], corrects and corrects["letter_id"], a["name"], corrects and corrects["to_contact"]))
    return task


_ASK = "Ask the physician first: "
_SHARE = re.compile(r"\b(?:send|sent|shar(?:e|ed|ing)|inform|informed(?! consent)|notif\w+|tell|disclos\w+|contact\w*|communicat\w+|(?<!informed )consent\w*|permission|releas\w+|authori[sz]\w+|cop(?:y|ied))\b", re.I)
_A_DOCTOR = re.compile(rf"\b{_WHO}", re.I)
_THEIR_DOCTOR = rf"(?:{_PRIMARY}|{_REFERRING}|{_NAMED})"
_CARE = re.compile(rf"\b(?:by|from|per|with) {_WHO}|\brefer(?:ral|red)?\b(?! (?:letter|note))|\b{_WHO} (?:told|said|says|stopped|started|prescribed|increased|decreased|changed|wants|recommend\w*|advised|found|saw|noted)\b|"
                   r"\b(?:told|advised|asked|instructed|counsel\w+|will|should|patient|pt) (?:to )?(?:see|follow|visit|call|return)\b", re.I)      # what a doctor did, or whom the patient is to see: nothing about telling that doctor
_CHANGED = re.compile(rf"\b(?:new|changed|switched|different|former|now|no longer) (?:[\w']+ ){{0,3}}?(?:{_PRIMARY}|{_REFERRING}|doctor)\b", re.I)
_SEND_NOT = re.compile(r"\b(?:do not|don't|never) (?:\w+ )?(?:send|share|mail|fax)(?: (?:it|this|that|anything|the (?:visit )?note|(?:the |her |his )?records|out))?(?=\W*$|[.,;]| (?:until|till|yet|to|by|before|for now)\b)", re.I)
_LEFT = re.compile(r"\b(?:discuss|keep|private|transfer\w*|no longer|now (?:with|follow\w*|see\w*|under|goes))\b", re.I)      # "keep this from her PCP", "she now follows with Dr. Kim": not cleared by _CARE
_TURNED = re.compile(rf"\b(?:{_NO}|nothing|with(?:dr|h)\w+|revok\w+|delay\w*|until|till|only|unless|if|when|once|pending|wrong|mistake|error|instead|object\w*|against|private|confidential\w*)\b", re.I)
_DONE = re.compile(rf"\W*{_WHO} (?:was |were |has been |already )?(?:informed|notified|called|updated|contacted|aware)(?: (?:today|yesterday|by (?:tele)?phone|already))?\W*", re.I)
_PLAIN = _ONLY | set("also too as well after all instead will we we'll i i'll let's should must needs need be sent mailed faxed written go goes another second addendum correction no other further more letters".split())


_NEGATION = set("no not never cancel cancelled stop withdraw retract delete remove omit skip declined refused declines refuses mistake error disregard unnecessary".split())
_REFUSAL = _NEGATION | _PLAIN - {"addendum"} | set("don't doesn't won't isn't do does is was are any it that mind needed necessary required in entered patient pt wants want wrong doctor sorry actually out write written".split())


def _unclear(s: str) -> bool:
    """A sentence of a correction that says something about a letter, or about a doctor who may get one, and is not plainly a request, a refusal, or what that doctor did. Known wordings pass, all
    others are unclear ("Letter to PCP pending labs", "Dr. Lee has retired"): a question to the physician is cheap, a letter to a doctor who was not to get it is not."""
    want, no = read(s)
    if no:                                                               # a plain refusal: known words, one negation ("do not cancel the letter" is none)
        words = re.findall(r"[a-z][\w'-]*", re.sub(r",? (?:as |because )?(?:the )?(?:patient|pt|she|he) (?:declined|refused)\W*$", "", re.sub(rf"\b{_WHO}", " ", s, flags=re.I).lower()))
        moved = any(not a["off"] for a in want)                          # "it should have gone to Dr. Kim"
        return any(w not in _REFUSAL and not (moved and w in ("gone", "went", "has", "have")) for w in words) or not moved and sum(w in _NEGATION or w.endswith("n't") for w in words) != 1
    letter = not _EYE_CHART.search(s) and any(not _CHART.search(s[:m.start()]) for m in _A_LETTER.finditer(s))
    if any(not a["off"] for a in want):
        at = _A_LETTER.search(s) or _SHARE.search(s)                                                  # "Stop timolol, letter to PCP": what comes before the letter is not about it
        about = re.split(r"[,;:]| and ", s[:at.start()])[-1] + s[at.start():] if at else s
        ask, _, subject = re.sub(rf"\b{_WHO}", " ", about, flags=re.I).lower().partition(" about ") if " about " in about.lower() else (*re.split(r"\b(?:regarding|re)\b", re.sub(rf"\b{_WHO}", " ", about, flags=re.I).lower() + " re ", maxsplit=1), "")
        return "?" in s or any(w not in _PLAIN for w in re.findall(r"[a-z][\w'-]*", ask)) or bool(_TURNED.search(subject))
    if letter or want or _SEND_NOT.search(s):
        return True
    if _DONE.fullmatch(s):
        return False
    return bool(_CHANGED.search(s) or _A_DOCTOR.search(s) and _SHARE.search(s) or re.search(rf"\b(?:{_THEIR_DOCTOR}|(?:her|his|their) (?:doctor|physician)s?\b)", s, re.I) and (not _CARE.search(s) or bool(_LEFT.search(s))))


def _plainly(text: str) -> str:
    return "\n".join(s for s in _sentences(text) if not _unclear(s))


def _ask_first(conn, task_id, said: str) -> None:
    conn.execute("UPDATE tasks SET title = left(%(a)s || replace(title, %(a)s, ''), 300), detail = %(d)s WHERE task_id = %(t)s AND status = 'open'",
                 {"a": _ASK, "t": task_id, "d": f"The correction of the note says: \u201c{_words(said)}\u201d Ask the physician whether this letter should go."})


def note_corrected(conn, encounter_id, text: str = "") -> None:
    """The signed note was amended (`text`), or a treatment of it was taken off the chart as wrong. A letter that has not gone shows it by itself; for one that has gone, a
    corrected letter goes out. The letters are locked first: one being recorded as gone at this moment is either refused (it is out of date) or corrected here.
    An amendment can also ask for a letter to somebody who has none, or take back one that has not gone."""
    conn.execute("SELECT 1 FROM letters WHERE encounter_id = %s ORDER BY letter_id FOR UPDATE", (encounter_id,))
    rows = [_to_whom(r) for r in conn.execute(ROWS + "WHERE l.encounter_id = %s ORDER BY l.created_at, l.letter_id", (encounter_id,)).fetchall()]      # after the lock: with what a correction at the same moment wrote
    want, now = read(text)[0], read(_plainly(text))[1]                                               # only a plain refusal cancels
    said = conn.execute("SELECT content->>'text' AS t FROM notes WHERE encounter_id = %s AND kind = 'amendment' AND NOT content ? 'billing_codes' ORDER BY version", (encounter_id,)).fetchall()
    ever, no = read("\n".join(_plainly(x) for x in [*(x["t"] or "" for x in said), text]))                                # a letter refused in an earlier correction stays refused, until one is asked for again
    pid = conn.execute("SELECT patient_id FROM encounters WHERE encounter_id = %s", (encounter_id,)).fetchone()["patient_id"]
    every = _addressed(conn, pid, want)
    new = [a for a in every if not a["off"]]
    ever = _addressed(conn, pid, [a for a in ever if not a["off"]])
    same = lambda r, a: r["recipient"] == a["key"] and (not a["named"] or same_doctor(r["to_name"], a["named"])) or \
        same_doctor(r["to_name"], a["name"]) and not _apart(a, {"key": r["recipient"], "role": None})
    waiting = [r for r in rows if r["task_status"] == "open"]
    back = [r for r in rows if _refused(no if r["sent_at"] else now, r["recipient"], r["to_name"]) and not any(same(r, a) for a in ever)      # taken back
            or any(r["recipient"] == a["key"] and not same(r, a) for a in (ever if r["sent_at"] else new))                                     # it is for another doctor ("her new PCP, Dr. Shah")
            or len(waiting) == 1 and new and r is waiting[0] and any(re.search(r"\binstead\b(?! of)", a["said"], re.I) for a in new) and not any(same(r, a) for a in new)]
    perhaps = lambda r: next((s for a, s in vague if same(r, a)), None)                               # "Letter to PCP can wait"
    vague, doubt = [], None                                                                          # what is unclear about one doctor's letter, and what may be about any of them
    for s in filter(_unclear, _sentences(text)):
        some = _addressed(conn, pid, read(s)[0])
        if some and not any(a["key"] in ("letter", "other letter") for a in some):
            vague += [(a, s[:400]) for a in some]
        else:
            doubt = doubt or s[:400]
    doubt = doubt or next((a["said"] for a in every if rows and a["key"] not in ("letter", "other letter") and not back and not any(same(r, a) for r in rows) and not re.search(r"\b(?:also|too|as well|copy)\b", a["said"], re.I) and re.search(r"\b(?:the letter|only|just)\b|\bshould (?:go|be (?:sent|addressed))\b|\baddress(?:ed)?\b|\bcorrection\b|\binstead\b(?! of)", a["said"], re.I)), None)
    for r in back:
        conn.execute("UPDATE tasks SET status = 'cancelled', done_at = now(), done_by = current_app_user(), resolution = 'The physician took this letter back in a correction of the note.' "
                     "WHERE task_id = %s AND status = 'open'", (r["task_id"],))
    for r in waiting:
        if r in back:
            continue
        if doubt or perhaps(r):
            _ask_first(conn, r["task_id"], doubt or perhaps(r))
        elif any(same(r, a) for a in new):
            conn.execute("UPDATE tasks SET title = replace(title, %s, '') WHERE task_id = %s", (_ASK, r["task_id"]))      # asked for in plain words now
    for gone in rows:
        after = [r for r in rows if r["corrects"] == gone["letter_id"]]
        if gone["sent_at"] and gone not in back and not any(r["task_status"] != "cancelled" for r in after):
            task = write(conn, pid, encounter_id, {"key": gone["recipient"], "label": gone["label"], "named": gone["named"], "said": gone["said"], "name": gone["to_name"]}, corrects=gone)
            if doubt or perhaps(gone) or after and not any(same(gone, a) for a in new):                               # the last corrected one was closed as not sent: perhaps because it was not to go
                _ask_first(conn, task, doubt or perhaps(gone) or text or "A treatment was taken off the chart.")
    there = [r for r in rows if r["task_status"] != "cancelled" and r not in back]
    for a in every:
        if a["key"] == "other letter" or any(same(r, a) for r in there) or a["key"] == "letter" and (there or _TURNED.search(a["said"])):
            continue
        task = write(conn, pid, encounter_id, a)
        about = next((s for v, s in vague if v["key"] == a["key"]), None)
        if about or doubt or a["off"]:                                                # "Letter to PCP if the A1c is high": written, and the front desk asks
            _ask_first(conn, task, about or doubt or a["said"])


EXAM = [("lids", "Lids"), ("conjunctiva", "Conjunctiva"), ("cornea", "Cornea"), ("anterior_chamber", "Anterior chamber"), ("iris", "Iris"), ("lens", "Lens"), ("pupils", "Pupils"), ("visual_fields", "Visual fields"),
        ("vitreous", "Vitreous"), ("optic_nerve", "Optic nerve"), ("macula", "Macula"), ("vessels", "Vessels"), ("periphery", "Periphery")]
EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}


def compose(conn, letter) -> dict:
    """The letter as it reads now. `version` changes with its words, so a letter printed before a correction cannot be recorded as sent."""
    e = conn.execute("SELECT e.date_of_service, e.signed_at, p.first_name, p.last_name, p.dob, u.full_name AS physician, c.name AS clinic, c.address_line, c.city, c.state, c.zip "
                     "FROM encounters e JOIN patients p USING (patient_id, clinic_id) JOIN users u ON u.user_id = e.provider_id JOIN clinics c ON c.clinic_id = e.clinic_id WHERE e.encounter_id = %s",
                     (letter["encounter_id"],)).fetchone()
    # an answer about billing codes is an amendment too, and nobody else's business
    notes = conn.execute("SELECT note_id, version, kind, content, created_at::date AS day FROM notes WHERE encounter_id = %s AND (kind = 'signed' OR kind = 'amendment' AND NOT content ? 'billing_codes') "
                         "ORDER BY version", (letter["encounter_id"],)).fetchall()
    audit.read(conn, "notes", notes, "note_id")
    given = audit.read(conn, "treatments", conn.execute("SELECT treatment_id, name, eye, drug FROM treatments WHERE encounter_id = %s AND removed_at IS NULL ORDER BY recorded_at, name, eye",
                                                        (letter["encounter_id"],)).fetchall(), "treatment_id")      # as on the chart: a drug the staff filled in since, not one taken off as wrong
    say = lambda t: _words(t, e["last_name"])
    c = next(n for n in notes if n["kind"] == "signed")["content"]
    f = c["findings"]
    of_eye = lambda eye: f", {EYES[eye]}" if eye in EYES else ""
    pair = lambda k, unit="": ", ".join(f"{EYES[x]} {f[f'{k}_{x.lower()}']}{unit}" for x in ("OD", "OS") if f.get(f"{k}_{x.lower()}") not in (None, ""))
    exam = {}
    for k, name in EXAM:
        od, os = say(f.get(f"{k}_od")), say(f.get(f"{k}_os"))
        for eye, v in ([("Both eyes", od)] if od == os else [("Right eye", od), ("Left eye", os)]):
            if v:
                exam.setdefault(eye, []).append(f"{name}: {v}")
    listed = c.get("medication_list") or {}
    sections = [("Correction, added after the note was signed", [f"{n['day']}: {say(n['content'].get('text'))}" for n in notes if n["kind"] == "amendment"]),      # first: it changes how the rest reads
                ("Assessment", [say(f.get("assessment_text"))]),
                ("Plan", [say(f.get("plan_text"))]),
                ("Treatment at this visit", [t["name"] + of_eye(t["eye"]) + (f": {t['drug']}" if t["drug"] else "") for t in given]),
                ("Prescribed at this visit", [m["name"] + of_eye(m["eye"]) + (f": {say(m['sig'])}" if m["sig"] else "") for m in c.get("medications") or []]),
                ("Stopped at this visit", [m["was"] + of_eye(m["eye"]) for m in listed.get("stopped") or []]),
                ("Next visit", [x for x in [say(c.get("follow_up"))] if x not in say(f.get("plan_text"))]),
                ("Vision and eye pressure", [f"{label}: {v}" for label, v in (("Vision without correction", pair("va_sc")), ("Vision with correction", pair("va_cc")), ("Eye pressure", pair("iop", " mmHg"))) if v]),
                ("Examination", [f"{eye}: {'; '.join(exam[eye])}" for eye in ("Both eyes", "Right eye", "Left eye") if eye in exam] + ([f"Eye movements: {say(f['eom'])}"] if f.get("eom") else []))]
    place = " ".join(x for x in (e["city"] and e["city"] + ",", e["state"], e["zip"]) if x)
    out = {"clinic": e["clinic"], "clinic_address": ", ".join(x for x in (e["address_line"], place) if x), "date": str(db.today(conn)),
            "patient": f"{e['first_name']} {e['last_name']}", "dob": str(e["dob"]), "visit": str(e["date_of_service"]), "physician": e["physician"],
            "signed_on": str(conn.execute("SELECT %s::timestamptz::date AS d", (e["signed_at"],)).fetchone()["d"]),
            "sections": [{"title": t, "lines": [x for x in lines if x]} for t, lines in sections if any(lines)]}
    corrected = [str(n["day"]) for n in notes if n["kind"] == "amendment"]
    return {**out, "corrected": corrected[-1] if corrected else None, "version": hashlib.sha256(repr({**out, "date": None}).encode()).hexdigest()[:16]}


ROWS = ("SELECT l.*, t.status AS task_status, t.resolution, t.status = 'open' AND t.title LIKE 'Ask the physician first: %%' AS ask, t.detail AS task_detail, u.full_name AS sent_by_name, p.primary_care_name, p.primary_care_contact, p.referring_name, p.referring_contact, "
        "(SELECT g.sent_at::date FROM letters g WHERE g.letter_id = l.corrects) AS corrects_sent_on FROM letters l JOIN tasks t USING (task_id) JOIN patients p ON p.patient_id = l.patient_id "
        "LEFT JOIN users u ON u.user_id = l.sent_by ")


def _to_whom(r: dict) -> dict:
    """An open letter goes to the doctor on the patient's file as it reads now (name and address together, never one doctor's name with another's address), unless the note named
    somebody else. A corrected one goes where the first one went."""
    file = {"primary care": (r.pop("primary_care_name"), r.pop("primary_care_contact")), "referring": (r.pop("referring_name"), r.pop("referring_contact"))}
    name, contact = file.get(r["recipient"], (None, None))
    if not r["sent_at"] and not r["corrects"] and name and (r["named"] is None or same_doctor(name, r["named"])):
        r["to_name"], r["to_contact"] = name, contact
    return r


def of_visit(conn, encounter_id) -> list[dict]:
    """For the signed visit: which letters there are and what became of them."""
    rows = [_to_whom(r) for r in conn.execute(ROWS + "WHERE l.encounter_id = %s ORDER BY l.created_at, l.letter_id", (encounter_id,)).fetchall()]
    audit.read(conn, "letters", rows, "letter_id")
    return [{**{k: r[k] for k in ("letter_id", "label", "to_name", "how", "corrects", "task_status", "resolution", "ask", "task_detail")}, "sent_on": r["sent_at"] and str(r["sent_at"].date())} for r in rows]


@app.get("/letters/{letter_id}", dependencies=[Depends(auth.require_role(*FRONT))])
def get_letter(letter_id: UUID, conn=conn_for):
    """The letter to print. One that has gone reads as it went, whatever changed since."""
    r = conn.execute(ROWS + "WHERE l.letter_id = %s", (letter_id,)).fetchone()
    if not r:
        raise HTTPException(404, "letter not found")
    audit.read(conn, "letters", [r], "letter_id")
    audit.read(conn, "patients", [r], "patient_id")
    return {**_to_whom(r), "content": r["content"] or compose(conn, r)}


class Gone(BaseModel):
    model_config = ConfigDict(extra="forbid")
    how: Literal["mailed", "faxed", "given to the patient", "sent another way"]
    to_name: required_text(2, 200)
    to_contact: str | None = Field(None, max_length=300)
    version: str = Field(max_length=16)   # content.version of the letter that was printed


@app.post("/letters/{letter_id}/sent")
def letter_sent(letter_id: UUID, body: Gone, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """The printed letter has gone: how, to whom and what it said stay on file, and the front desk's task is closed."""
    r = conn.execute("SELECT * FROM letters WHERE letter_id = %s FOR UPDATE", (letter_id,)).fetchone()
    if not r:
        raise HTTPException(404, "letter not found")
    if r["sent_at"]:
        raise HTTPException(409, "this letter has already been recorded as gone")
    contact = trim(body.to_contact or "") or None
    if "\0" in (contact or ""):
        raise HTTPException(422, "the address contains a character that cannot be stored")
    if body.how in ("mailed", "faxed") and not contact:
        raise HTTPException(422, "write the address or fax number it went to")
    content = compose(conn, r)
    if content["version"] != body.version:
        raise HTTPException(409, "this letter has changed since it was opened (the note was corrected, or something was filled in on the chart): print it again")
    if not conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE task_id = %s AND status = 'open' RETURNING 1",
                        (user["sub"], f"{body.how[0].upper()}{body.how[1:]}: {body.to_name}" + (f", {contact}" if contact else ""), r["task_id"])).fetchone():
        raise HTTPException(409, "this letter was closed as not sent")
    conn.execute("UPDATE letters SET sent_at = now(), sent_by = %s, how = %s, to_name = %s, to_contact = %s, content = %s WHERE letter_id = %s",
                 (user["sub"], body.how, body.to_name, contact, Jsonb(content), letter_id))
    if r["recipient"] in ("primary care", "referring"):      # typed on the letter: next time it is on file. What is on file is changed on the patient's page only.
        col = r["recipient"].replace(" ", "_")
        conn.execute(f"UPDATE patients SET {col}_name = %s, {col}_contact = coalesce(%s, {col}_contact) WHERE patient_id = %s AND {col}_name IS NULL", (body.to_name, contact, r["patient_id"]))
        conn.execute(f"UPDATE patients SET {col}_contact = %s WHERE patient_id = %s AND lower({col}_name) = lower(%s) AND {col}_contact IS NULL AND %s::text IS NOT NULL",
                     (contact, r["patient_id"], body.to_name, contact))
    return {"status": "sent"}
