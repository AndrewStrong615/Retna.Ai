"""What the physician SAID that the draft does not hold: prescriptions, orders, procedures, the return visit, abnormal findings.

Why: every other check starts from a fact in the draft and asks whether the words support it. A fact the extractor dropped
leaves nothing to check, so "Continue Preservision twice a day" could vanish and the screen still said "Ready to sign".
This check starts from the words instead. It does not depend on which extractor made the draft.

Rules:
- Pure and deterministic, no clinical thresholds. It never fills anything in: it shows the words and the physician decides.
- Physician speech only (an unlabelled dictation is the physician's). Questions, "if ..." sentences, history, refusals and
  words taken back later are not instructions and stay silent.
- An omission is BLOCKING (kind "uncertain", code CODE), because a lost prescription or return visit is lost care. Filing the
  missing thing clears it (signing.review_submission); otherwise the physician confirms it was left out on purpose.
- It is pattern matching over known wording, so silence is NOT proof that nothing was dropped.
"""
import re

from . import scribe_review as sr
from .ambient import lexicon as L

CODE = "not_in_draft"
I = re.I

LABEL = re.compile(r"^(physician|patient|technician|nurse|family|interpreter|other|unknown):\s*", I)
CONDITION = re.compile(r"\b(if|unless|might|may|could|would|consider|in case|whether)\b", I)
QUESTION = re.compile(r"\?\s*$")
REFUSED = re.compile(r"\b(no|not|won'?t|don'?t|didn'?t|never|without|instead of|declin\w+|hold off|defer\w*)\b", I)
PAST = re.compile(r"\b(history of|h/o|s/p|status post|previous(?:ly)?|prior|last (?:visit|time|year|week|month)|ago|back in (?:19|20|twenty)|used to|"
                  r"had been|was (?:started|given|prescribed))\b", I)

DIRECTIVE = re.compile(r"\b(start|begin|prescribe|continue|resume|restart|add|increase|decrease|taper|switch(?: \w+)? to|change to|stay on|"
                       r"keep(?: (?:using|taking|on|up))?|use|take|stop|discontinue)\b\s+"
                       r"(?:(?:the|your|his|her|their|with|using|taking|on|oral|topical|some|a|an)\s+)*(?P<what>[a-z][a-z-]{3,})", I)
STOPS = re.compile(r"\b(stop|discontinue|hold|come off)\b", I)
MED_CUE = re.compile(r"\b(start|begin|prescrib\w*|continue|resume|restart|add|increase|decrease|taper|switch|change|stay on|keep|use|take|stop|discontinue)\b", I)

ORDER_CUE = re.compile(L.ORDER_CUE.pattern + r"|^\s*(?:the )?plan\b\s*(?:is|:|,)?|\b(?:please get|get)\b|\brecommend\w*\b", I)
ORDERS = [("oct", r"oct\b|optical coherence"), ("visual field", r"visual fields?|field test"), ("fundus photo", r"fundus photo\w*"),
          ("fluorescein angiogram", r"fluorescein|angiogra\w*"), ("topography", r"topograph\w*"), ("b-scan", r"b-?scan"),
          ("gonioscopy", r"gonioscopy"), ("pachymetry", r"pachymetry"), ("biometry", r"biometry"), ("a1c", r"a1c"), ("mri", r"mri"),
          ("ct scan", r"ct scan"), ("carotid", r"carotid"), ("biopsy", r"biopsy"), ("blood tests", r"blood (?:work|tests?)|labs?\b|esr|crp")]
ORDER_RX = [(n, re.compile(rf"\b(?:{p})", I)) for n, p in ORDERS]
REFERRAL = re.compile(L.REFERRAL.pattern + r"|\breferring (?:you|her|him|them)\b", I)

RETURN = re.compile(r"\b(follow[- ]?up|come back|back (?:in|tomorrow|next)|see (?:you|her|him|them|patient)|return|re-?check|check (?:\w+ ){0,3}again|rtc|"
                    r"(?:next|pre-?op|post-?op) (?:visit|appointment)|appointment)\b", I)
SOON = re.compile(r"\b(tomorrow|next (?:week|month|year))\b", I)

# Findings that change care. The first word group is also what must appear in the note for the finding to count as filed.
LESIONS = [("edema", r"o?edema"), ("hemorrhage", r"ha?emorrhages?"), ("fluid", r"(?:sub|intra)retinal fluid|fluid (?:under|in|beneath) the (?:retina|macula)"),
           ("retinal tear", r"(?:retinal|flap|horseshoe) tears?|tear in the retina"), ("detachment", r"(?<!vitreous )detachments?|detached retina"),
           ("hypopyon", r"hypopyon"), ("hyphema", r"hyphema"), ("infiltrate", r"infiltrates?"), ("dendrite", r"dendrit\w+"),
           ("ulcer", r"ulcers?|ulceration"), ("epithelial defect", r"epithelial defect"),
           ("neovascularization", r"neovascular\w*|new vessels"), ("macular hole", r"macular hole")]
LESION_RX = [(n, re.compile(rf"\b(?:{p})\b", I)) for n, p in LESIONS]


def physician_words(transcript: str) -> str:
    """The transcript without lines labelled as someone else's speech, labels removed. Unlabelled text is kept whole."""
    keep = []
    for line in transcript.split("\n"):
        m = LABEL.match(line)
        if not m:
            keep.append(line)
        elif m.group(1).lower() in ("physician", "unknown"):
            keep.append(line[m.end():])
    return "\n".join(keep)


def _med_rx(word: str):
    """(name, pattern that recognises the drug under any of its known names)"""
    for name, rx in L.MED_RE:
        if rx.search(word):
            return name, rx
    return word.lower(), re.compile(rf"\b{re.escape(word)}\b", I)


def _filed(result, medications, orders, billing, follow_up, findings) -> dict[str, str]:
    """Where each kind of thing counts as filed. The draft's own plan text is not enough for a prescription or an order: one
    fact's quote ("start A and B") can carry the words of another fact that was lost. Words the PHYSICIAN added to the plan are."""
    lines = [*billing.procedures, *billing.diagnostics]
    f = {k: v for k, v in findings.model_dump().items() if v}
    done = " ; ".join(c.description for c in lines)
    typed = f.get("plan_text", "")
    for part in filter(None, (p.strip() for p in (result.findings.plan_text or "").split(";"))):
        typed = typed.replace(part, " ")
    return {"meds": " ; ".join([*(m.name for m in medications), typed]), "plan": f"{f.get('plan_text', '')} ; {follow_up or ''}",
            "orders": " ; ".join([*(o.title for o in orders), done, typed]), "follow_up": follow_up or "",
            "note": " ; ".join(str(v) for v in f.values())}


def unfiled(result, transcript: str, *, medications=None, orders=None, billing=None, follow_up=..., findings=None, flagged=()) -> list[sr.Item]:
    """(kind, field, message) for every instruction or abnormal finding the physician spoke that the note does not hold.
    The keyword arguments replace the draft's own lists with the ones being signed. flagged: messages already asking the
    physician about something (a blocking item that names it is enough; it is not asked twice)."""
    filed = _filed(result, result.medications if medications is None else medications, result.orders if orders is None else orders,
                   billing or result.billing, result.follow_up if follow_up is ... else follow_up, findings or result.findings)
    text = physician_words(transcript)
    spoken = {v for _, v in sr.intervals(text)}
    gone = sr.superseded_regions(text)
    asked = " ; ".join(flagged)
    out: dict[str, tuple[bool, str, str]] = {}      # field -> (is it missing?, what, words); a later sentence replaces an earlier one

    def heard(field, missing, what, words):
        out[field] = (missing, what, " ".join(words.split()))

    for s, e in sr.sentences(text):
        sent = text[s:e]
        if QUESTION.search(sent) or sr._inside((s, e), gone):
            continue
        cond = CONDITION.search(sent)
        main = sent[:cond.start()] if cond else sent       # "Come back in a month, sooner if it hurts": the part before "if" stands
        live = [main[a:b] for a, b in sr.clauses(main)]
        if not live:
            continue
        # --- medications: a known drug under an instruction, or an instruction with a dosing frequency ("... twice a day")
        if not PAST.search(main):
            stopped = bool(STOPS.search(main))
            names = {}
            if MED_CUE.search(main):
                names = {n: rx for n, rx in L.MED_RE if rx.search(main)}
                m = DIRECTIVE.search(main)
                if m and not names and sr.FREQ.search(main) and not re.match(r"(patch|warm|lid|wear|that|this|them|these|those|drops?$|using|taking)", m["what"], I):
                    names = dict([_med_rx(m["what"])])
            for n, rx in names.items():
                clause = next((c for c in live if rx.search(c)), sent)
                if REFUSED.search(clause):
                    out.pop(f"medications[{n}]", None)
                    continue
                stop_here = bool(STOPS.search(clause)) or stopped and not L.START_MED.search(main)
                where = filed["meds"] + (" ; " + filed["plan"] if stop_here else "")
                have = rx.search(where) or n in where.lower()          # a brand name may be filed under its generic name
                heard(f"medications[{n}]", not have and not rx.search(asked), "a stopped medication" if stop_here else "a medication", sent)
        # --- orders and referrals
        for n, rx in ORDER_RX:
            hit = next((c for c in live if rx.search(c)), None)
            if hit and ORDER_CUE.search(main) and not PAST.search(hit) and not REFUSED.search(hit) and not re.search(r"\b(done|did|showed|shows)\b", hit, I):
                heard(f"orders[{n}]", not rx.search(filed["orders"]) and not rx.search(asked), "an order", sent)
        if REFERRAL.search(main) and not PAST.search(main) and not REFUSED.search(main):
            heard("orders[referral]", not re.search(r"refer|send|biopsy|see (?:a|the)", filed["orders"], I) and "referral" not in asked, "a referral", sent)
        # --- procedures, done today or planned
        for clause in live:
            c = sr.RED_EYE.sub(" ", clause)
            if REFUSED.search(clause):                    # "that's fine, we won't inject today" takes the earlier plan back
                for n, rx in L.PROC_RE:
                    if rx.search(c):
                        out.pop(f"procedures[{n}]", None)
            if PAST.search(clause) or REFUSED.search(clause) or L.RED_EYE.search(clause) or not (L.COMPLETED.search(main) or L.PLANNED.search(main)
                                                                                              or re.search(r"\b(now|today)\b", main, I)):
                continue
            for n, rx in L.PROC_RE:
                if rx.search(c) and not (n == "punctal plugs" and "punctal" not in c.lower()):
                    heard(f"procedures[{n}]", not rx.search(filed["orders"]) and not rx.search(asked), "a procedure", sent)
                    break
        # --- the return visit
        when = sr.intervals(main) or SOON.search(main)
        if RETURN.search(main) and when and not PAST.search(main) and not REFUSED.search(main):
            said = {v for _, v in sr.intervals(main)}
            where = filed["plan"] + " ; " + filed["orders"]
            mine = {v for _, v in sr.intervals(filed["follow_up"])}
            # an interval nobody dictated is already a blocking item of its own (scribe_review.check_follow_up): not asked twice
            have = bool(filed["follow_up"].strip()) and (not said or bool(said & {v for _, v in sr.intervals(where)}) or not mine & spoken)
            heard("follow_up", not have and "follow_up" not in asked, "a return visit", sent)
        # --- abnormal findings
        for clause in live:
            if PAST.search(clause) or REFUSED.search(clause) or sr.PLANNED.search(clause) and not sr.NOW.search(clause):
                continue
            for n, rx in LESION_RX:
                if rx.search(clause) and not rx.search(filed["note"]) and not rx.search(asked):
                    heard(f"findings[{n}]", True, "a finding", sent)
    title = lambda f: "Follow-up" if f == "follow_up" else (n := f[f.index("[") + 1:-1])[0].upper() + n[1:]  # noqa: E731
    return [("uncertain", f, f"{title(f)}: {what} was dictated (\"{words}\") but is not in the draft")
            for f, (missing, what, words) in out.items() if missing]
