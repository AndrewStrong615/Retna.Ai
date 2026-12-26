"""Small questions about the patient: "How old is she?", "Who saw her last?", "Does she need an interpreter?", "Who is her primary care doctor?" (the visit assistant; app/look_up.py calls it).

The answer is always the same short card, with the line that was asked for on top. Each line is what registration, the front desk or a signed visit wrote; what nobody wrote is "not on file" or
"nobody asked", never a guess. A question counts only as a whole known wording. Pure: the public demo runs this same code.
"""
import datetime as dt
import re

I = re.I      # noqa: E741
_SHE, _HERS = r"(?:she|he|they|this patient|the patient)", r"(?:her|his|their|this patient'?s|the patient'?s)"
_HERE = r"(?: (?:here|with us|at this clinic|in this clinic|in the clinic|to us|before|(?:over|all) the years|so far))?"
_SHE_IS, _LAST = r"(?:has (?:she|he|this patient|the patient)|have they) been", r"(?: the)?(?: last| last time| at (?:the|her|his) last visit)"
_BORN, _ONE = r"(?:age|date of birth|birth ?day|dob|birth date)", r"(?:she|he|this patient|the patient)"      # "they" may be the drusen, not the patient
_HIM = r"(?:her|him|this patient|the patient)"
_PCP = r"(?:pcp|gp|primary(?: care)?(?: doctor| physician| provider| doc)?|family (?:doctor|physician))"
_COVER = r"(?:insurance|insurer|coverage)"
WORDINGS = [("age", rf"how old is {_SHE}(?: now| today)?|how old {_SHE} is|what age is {_SHE}|what(?: is|'?s) {_HERS} {_BORN}|(?:{_HERS} )?{_BORN}|when was {_SHE} born"),
            ("first", rf"(?:how long has {_ONE} been (?:a patient|coming|seen|a patient of (?:ours|mine)|(?:my|our) patient)|how long have we (?:been seeing|seen) {_HIM}|when was {_ONE} first seen|when was {_HERS} first (?:visit|exam|appointment)|when did we first see {_HIM}|when did {_ONE} first come(?: in)?|"
                      rf"since when (?:is|has) {_ONE} (?:been )?(?:a patient|coming)|is {_ONE} (?:a )?new(?: patient)?|(?:is this (?:a )?)?new patient|(?:(?:is|was) this )?{_HERS} first visit|(?:is this (?:the|a) )?first visit|have we seen {_HIM}(?: before)?|has {_ONE} been (?:here|seen here)(?: before)?){_HERE}"),
            ("last", rf"who saw {_HIM}{_LAST}|who (?:last saw|last examined) {_HIM}|who examined {_HIM}{_LAST}|who did {_ONE} (?:last see|see{_LAST})|(?:which|what) (?:doctor|physician|provider) (?:saw {_HIM}{_LAST}|last saw {_HIM}|did {_ONE} (?:last see|see{_LAST}))|who was {_HERS} last (?:doctor|physician|provider)"),
            ("count", rf"(?:how often (?:does|do) {_SHE} (?:come|get seen)(?: in| back)?|how (?:many times|often) {_SHE_IS}(?: seen| in| here| seen here)?|how many visits(?: (?:has {_ONE}|have they) had)?|how many (?:times|visits) have we seen {_HIM}){_HERE}"),
            ("phone", rf"(?:what(?: is|'?s) )?(?:{_HERS} |the )?(?:(?:phone|telephone)(?: number)?|(?:cell|mobile|contact) ?(?:phone|number|phone number))|how (?:can|do) (?:i|we) (?:reach|call|contact) {_HIM}|what number (?:can|do) (?:i|we) (?:reach|call) {_HIM} (?:at|on)"),
            ("language", rf"(?:what|which) language does {_SHE} speak|(?:does|do) {_SHE} (?:need|have) (?:an? )?(?:interpreter|translator)(?: today)?|(?:does|do) {_SHE} speak english|(?:{_HERS} )?language|what(?: is|'?s) {_HERS} (?:first |native |preferred )?language|is an interpreter needed|(?:do we need an )?(?:interpreter|translator)(?: needed)?"),
            ("care", rf"who(?: is|'?s) (?:{_HERS}|the) {_PCP}|(?:{_HERS} )?{_PCP}|(?:does|do) {_SHE} have a {_PCP}"),
            ("referring", rf"(?:who (?:referred|sent) {_HIM}|who was {_ONE} referred by|where was {_ONE} referred from|(?:which|what) doctor (?:referred|sent) {_HIM})(?: here| to us| in)?|(?:who(?: is|'?s) (?:the|{_HERS}) )?referring (?:doctor|physician|provider)"),
            ("insurance", rf"(?:what|which) (?:kind of )?insurance (?:does {_SHE} have|{_SHE} (?:has|have)|is {_SHE} on)|(?:is|are) {_SHE} insured|(?:does|do) {_SHE} have (?:any )?(?:insurance|coverage)|who(?: is|'?s) {_HERS} (?:insurer|insurance)|what(?: is|'?s) {_HERS} (?:secondary |second )?{_COVER}|(?:{_HERS} )?{_COVER}|is (?:{_HERS}|the) (?:insurance|coverage) (?:still )?active")]
_FORMS = [(k, re.compile(w, I)) for k, w in WORDINGS]
_POLITE = re.compile(r"^(?:(?:hey|ok|okay|and|so|please|can you|could you|just|tell me|show me|do you know|remind me|i need to know)\b[ ,]*)+|[ ,]*(?:please|again|thanks|thank you)$", I)
PATIENT = ("dob", "phone", "language", "needs_interpreter", "primary_care_name", "referring_name", "insurance_payer_id", "insurance_member_id", "second_payer_id")


def understand(question: str) -> str | None:
    t = " ".join(re.sub(r"[?.!]+\s*$", "", re.sub(r"[’‘]", "'", question)).split())
    while (s := _POLITE.sub("", t).strip(" ,")) != t:
        t = s
    return next((k for k, rx in _FORMS if rx.fullmatch(t)), None)


def _day(x) -> dt.date | None:
    return x.date() if isinstance(x, dt.datetime) else dt.date.fromisoformat(x[:10]) if isinstance(x, str) else x


def _on(d: dt.date) -> str:
    return f"{d:%b} {d.day}, {d.year}"


def _ago(d: dt.date, today: dt.date) -> str:
    n = (today - d).days
    months = (today.year - d.year) * 12 + today.month - d.month - (today.day < d.day)
    return "today" if n == 0 else "yesterday" if n == 1 else f"{n} days ago" if months < 2 else f"{months} months ago" if months < 24 else f"{months // 12} years ago"


def _age(born: dt.date, today: dt.date) -> str:
    years = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    months = (today.year - born.year) * 12 + today.month - born.month - (today.day < born.day)
    weeks = (today - born).days // 7
    return f"{years} years" if years >= 3 else f"{months} months" if months >= 4 else f"{weeks} week{'' if weeks == 1 else 's'}"


def answer(question: str, chart: dict, today: dt.date) -> dict | None:
    """None = another question. {"asked": key, "rows": [{"key", "title", "text"}]}, the asked one first."""
    asked = understand(question)
    p = chart.get("patient")
    if not asked or not p:
        return None
    signed = sorted((v for v in chart["encounters"] if v["status"] in ("signed", "billed")), key=lambda v: (v["date_of_service"], str(v.get("signed_at") or ""), str(v["encounter_id"])))
    by = lambda v: f", {who}" if (who := chart.get("doctors", {}).get(str(v.get("provider_id")))) else ""      # noqa: E731
    visit = lambda v: f"{_on(v['date_of_service'])} ({_ago(v['date_of_service'], today)}){by(v)}"      # noqa: E731
    waits = sorted((v for v in chart["encounters"] if v["status"] in ("queued", "in-progress") and v["date_of_service"] < today), key=lambda v: (v["date_of_service"], str(v["encounter_id"])))
    unsigned = ". Not signed yet: " + "; ".join(map(visit, waits)) if waits else ""
    name = lambda x: " ".join(str(x or "").split())      # noqa: E731
    second, checks = name(p.get("second_payer_id")), sorted(chart.get("eligibility") or [], key=lambda c: str(c["checked_at"]))
    check = checks[-1] if checks else None
    # a check of the plan that was on file then says nothing about the one that is on file now
    other = check and any(a in check and name(check[a]).upper() != name(p.get(b)).upper() for a, b in (("payer_id", "insurance_payer_id"), ("member_id", "insurance_member_id")))
    covered = "" if not name(p.get("insurance_payer_id")) else ". Never checked" if not check else ". The plan now on file was never checked" if other else f". Checked on {_on(_day(check.get('checked_day') or check['checked_at']))}: {'active' if check['active'] else 'NOT active' if check['active'] is False else 'no answer'}"
    needs = p.get("needs_interpreter")
    rows = {"age": ("Age", f"{_age(_day(p['dob']), today)}, born {_on(_day(p['dob']))}"),
            "first": ("First signed visit in this record", (visit(signed[0]) if signed else "none yet") + (f". Chart brought from the old system on {_on(_day(chart['brought']))}: visits before that are not in this record" if chart.get("brought") else "")),
            "last": ("Last signed visit", (visit(signed[-1]) if signed else "none yet") + unsigned),
            "count": ("Signed visits in this record", str(len(signed)) + unsigned),
            "phone": ("Phone", name(p.get("phone")) or "not on file"),
            "language": ("Language", (name(p.get("language")) or ("nobody asked" if needs is None else "not on file")) + (", needs an interpreter" if needs else ", no interpreter needed" if needs is False else ", nobody asked about an interpreter" if name(p.get("language")) else "")),
            "care": ("Primary care", name(p.get("primary_care_name")) or "not on file"),
            "referring": ("Referred by", name(p.get("referring_name")) or "not on file"),
            "insurance": ("Insurance", (name(p.get("insurance_payer_id")) or "none on file") + covered + (f". Second: {second}, which is not checked here" if second else ""))}
    return {"asked": asked, "rows": [{"key": k, "title": rows[k][0], "text": rows[k][1]} for k in (asked, *(k for k in rows if k != asked))]}
