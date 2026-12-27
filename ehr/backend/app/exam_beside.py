"""What an earlier signed visit says about the eye exam, for the page to show beside today's note (the visit assistant; app/look_up.py calls it).

"Compare the exam with last time", "did the nerve change?", "is the macula worse than last time?" get both descriptions, each in its own words and with its day. The words are only laid side by
side (web/lib/encounter/examBeside.ts): nothing here says better, worse or changed, and nothing says "the same". Today's side is never read here: it is on the page, unsigned.
A question counts only as a whole known wording; everything else is what it was before. Pure: the public demo runs this same code.
"""
import re

from . import look_up
from .normal_exam import BACK, FRONT
from .unchanged import FIELDS, SHOWN

I = re.I      # noqa: E741
_THE = r"(?:(?:the|her|his|their|this|today'?s) )*"
_TOPICS = [(re.compile(p, I), parts) for p, parts in (
    (r"(?:(?:whole|full|entire|complete) )?(?:eye )?(?:exam(?:ination)?s?|(?:exam )?findings)", None),
    (r"(?:upper |lower )?(?:eye)?lids?", ("lids",)), (r"conjunctivas?|conjunctivae", ("conjunctiva",)), (r"corneas?|corneae", ("cornea",)), (r"(?:anterior )?chambers?|a\.?c\.?", ("anterior_chamber",)), (r"iris(?:es)?|irides", ("iris",)),
    (r"lens(?:es)?|cataracts?|(?:lens )?implants?|iols?", ("lens",)), (r"vitreous", ("vitreous",)), (r"maculas?|maculae|foveas?", ("macula",)),
    (r"(?:optic )?(?:nerves?|dis[ck]s?)(?: heads?)?|(?:optic )?cups?|cupping|cup(?: to |[- /]+)dis[ck](?: ratios?)?|c ?/ ?d(?: ratios?)?", ("optic_nerve",)),
    (r"(?:retinal )?(?:vessels|vasculature)", ("vessels",)), (r"peripher(?:y|ies)|peripheral retinas?", ("periphery",)),
    (r"retinas?|retinal exam|fundus(?: exam)?|fundi|dilated(?: fundus)? exam|d\.?f\.?e\.?|posterior (?:segment|exam|pole)|back of (?:the|her|his) eyes?", BACK),
    (r"anterior (?:segment|exam)(?: exam)?|slit lamp(?: exam)?|front of (?:the|her|his) eyes?", FRONT),
    (r"pupils?", ("pupils",)), (r"(?:eye |extraocular )?movements|(?:ocular )?motility|e\.?o\.?m\.?s?", ("eom",)))]
_T = r"(?P<t>[a-z./' -]+?)"
_VISIT = r"(?:visit|(?:eye )?exam(?:ination)?|appointment|time|note|one)"
_LAST = rf"(?:(?:(?:the|her|his|their|my|our) )?(?:last|previous|prior|most recent) {_VISIT}(?: here)?|last time (?:she|he) was (?:here|seen|in)|(?:when )?(?:i|we) (?:last saw|saw) (?:her|him|them)(?: last)?)"
_TO = r"(?:with|to|and|against|versus|vs\.?|compared (?:to|with)|next to|beside|alongside)"
_SINCE = rf"(?:,? (?:since|from|compared (?:to|with)|versus|vs\.?) {_LAST})"
_FORMS = [re.compile(p, I) for p in (
    rf"compare {_T}(?: (?:today|now))? {_TO} (?:the one (?:from|of|at) )?{_LAST}",
    rf"compare (?:today|now) {_TO} {_LAST},? (?:for|on|in) {_T}",
    rf"how (?:do|does|did) {_T} (?:look )?compare(?:d)?(?: today| now)? (?:with|to|against) {_LAST}",
    rf"(?:did|has|have) {_T} (?:change|changed)(?: at all| any)?{_SINCE}?",
    rf"(?:did|has|have) {_T} (?:(?:get|gets|got|gotten|become) (?:any )?(?:worse|better)|worsen(?:ed)?|improved?|progress(?:ed)?){_SINCE}",
    rf"(?:is|are|was|were|does|do) {_T} (?:look )?(?:still )?(?:the same|unchanged|stable|(?:any )?(?:different|changed|worse|better))(?: today| now)?(?: (?:as|from|than|since|to|compared (?:to|with)))+ (?:{_LAST}|before)",
    rf"(?:what|what's|whats|what is|what has|is there anything|anything|has anything|something|any) (?:is |has )?(?:changed|changes?|different|new) (?:in|on|with|about|at) {_T}{_SINCE}?",
    rf"(?:any )?changes (?:in|on|to|of) {_T}{_SINCE}?",
    rf"(?:show(?: me)? )?{_T}(?:,? (?:today|now))? (?:versus|vs\.?|compared (?:to|with)|next to|beside|side by side with|alongside) {_LAST}",
    rf"(?:show(?: me)? )?{_T} (?:today|now) and {_LAST}")]
_A_VISIT = re.compile(rf"\b{_LAST}|\bbefore\b", I)
# about the whole visit: what changed on the chart stands below it (since.py)
_VISITS = [re.compile(p, I) for p in (
    rf"(?:show(?: me)? |compare )?(?:today|this visit|today'?s visit)(?: side by side)? (?:with|to|and|versus|vs\.?|compared (?:to|with)|next to|beside|alongside) {_LAST}(?: side by side)?",
    rf"how (?:do|does) (?:today|this visit|today'?s visit) compare (?:with|to) {_LAST}")]
_POLITE = re.compile(r"^(?:(?:hey|ok|okay|and|so|please|can you|could you|tell me|do you know|quickly)\b[ ,]*)+|[ ,]*(?:please|again|thanks|thank you|quickly|side by side|today|now)$", I)
SINCE = "what changed since the last visit"


def _plain(question: str) -> str:
    t = " ".join(re.sub(r"[?.!]+\s*$", "", re.sub(r"[’‘]", "'", question)).split())
    while (s := _POLITE.sub("", t).strip(" ,")) != t:
        t = s
    return t


def whole_visit(question: str) -> bool:
    """"Show today next to last visit": the exam, and below it what changed on the chart."""
    t = _plain(question)
    return any(rx.fullmatch(t) for rx in _VISITS)


def understand(question: str) -> tuple[tuple[str, ...] | None, set[str]] | None:
    """(the structures it asks about, None = the whole exam; the eyes it names), or None: another question."""
    t, eyes, eye_itself = _plain(question), set(), _plain(question)
    for eye, rx in look_up._EYE:
        if rx.search(t):
            eyes |= {"OD", "OS"} if eye == "OU" else {eye}
            t, eye_itself = rx.sub(" ", t), rx.sub(" the exam ", eye_itself)
    for text in (t, eye_itself) if eyes else (t,):      # "compare the right eye with last time" = the exam of that eye
        text = " ".join(text.split()).replace(" ,", ",").strip(" ,")
        for m in filter(None, (rx.fullmatch(text) for rx in _FORMS)):
            said = re.sub(rf"^{_THE}", "", m["t"].strip(), flags=I)
            for topic, parts in _TOPICS:
                if topic.fullmatch(said):    # "did the cup change?" names no visit and may mean all the years: short_answer.py shows that
                    return (parts, eyes) if parts is None or _A_VISIT.search(text) else None
    return None


def then(chart: dict, parts: tuple[str, ...] | None = None, eyes: set[str] = frozenset()) -> dict:
    """What was described. The whole exam: the newest signed visit with an exam. Structures: for each box the newest signed visit that described it, with its day.
    {"parts", "eyes", "on": day of the last signed exam, "fields": {box: {"text", "on", "since"}}, "amended": [{"on", "text"}]}"""
    signed = sorted((v for v in chart["encounters"] if v["status"] in ("signed", "billed")), key=lambda v: (str(v["date_of_service"]), str(v.get("signed_at") or "")), reverse=True)
    notes: dict = {}
    for n in sorted(chart["notes"], key=lambda n: n["version"]):
        notes.setdefault(n["encounter_id"], []).append(n)
    pages = []
    for v in signed:
        c = next((n["content"] for n in reversed(notes.get(v["encounter_id"], [])) if n["kind"] == "signed"), {})
        pages.append((v, {k: str(x).strip() for k, x in (c.get("findings") or {}).items() if k in SHOWN and str(x if x is not None else "").strip()}, c.get("unchanged") or {}))
    last = next((p for p in pages if any(k in p[1] for k in FIELDS)), None)
    want = [k for k in SHOWN if (parts is None or re.sub(r"_o[ds]$", "", k) in parts) and (not eyes or not re.search(r"_o[ds]$", k) or k[-2:].upper() in eyes)]
    fields, used = {}, set()
    for k in want:
        if not (page := next((p for p in (pages if parts else [last] if last else []) if k in p[1]), None)):
            continue
        v, found, since = page
        fields[k] = {"text": found[k], "on": str(v["date_of_service"]), "since": since.get(k)}
        used.add(v["encounter_id"])
        used |= {x["encounter_id"] for x, _, _ in pages if str(x["date_of_service"]) == since.get(k)}      # the words come from there, so a correction of that visit counts as well
    amended = [{"on": str(v["date_of_service"]), "text": " ".join(str(n["content"]["text"]).split())} for v, _, _ in pages if v["encounter_id"] in used
               for n in notes.get(v["encounter_id"], []) if n["kind"] == "amendment" and n["content"].get("text") and not {"glasses", "billing_codes"} & n["content"].keys()]
    return {"parts": list(parts) if parts else None, "eyes": sorted(eyes) if len(eyes) == 1 else [], "on": str(last[0]["date_of_service"]) if last else None, "fields": fields, "amended": amended}


def answer(question: str, chart: dict) -> dict | None:
    asked = understand(question)
    return then(chart, *asked) if asked else None
