"""Two questions a doctor asks before writing a prescription, answered from this patient's own chart (look_up.py calls it):

  "Can she take Diamox?"                 what her allergies, diseases and medicines have against it, and when she had it before
  "Which pressure drops are left?"       the same for every kind of drug that lowers the pressure, one row per kind, and the lasers of the angle

It answers with ENTRIES OF THE CHART and with what a label says about them (drug_check.visit, the very check that runs when the drug is prescribed), never with
"yes", "safe", "try this" or an order of preference: the rows always stand in the same order. "On the list" is not "used", and what no entry names is said of the
entries only, never "never tried". What two reviews forced: earlier use is told for BOTH eyes whichever was asked for (a drug that made one eye react matters for the other), of relatives as
well, with every reason and not only the last one; the signed notes that name it are always counted beside the list, because the reason often stands there only; entries the check cannot read
("Kidney stones", "some glaucoma drop") are named, never passed over as "no warning". Pure: it reads the rows it is given.

A question is understood only as a whole wording with drugs we know in it. "Can she take Diamox with alcohol?" is not: nobody here knows about alcohol, and an
answer that leaves it out would read like a yes.
"""
import datetime as dt
import re

from . import cds, diseases, drug_check, look_up, over_time, said_risks, scribe, treatments, worked_out

# The kinds, in the order in which most labels and textbooks name them: name | the members that are checked
KINDS = [("Prostaglandins", ("latanoprost", "bimatoprost", "travoprost", "tafluprost", "latanoprostene bunod")),
         ("Beta blockers", ("timolol", "betaxolol", "levobunolol", "carteolol")),
         ("Alpha agonists", ("brimonidine", "apraclonidine")),
         ("Carbonic anhydrase inhibitors, drops", ("dorzolamide", "brinzolamide")),
         ("Rho kinase inhibitors", ("netarsudil",)),
         ("Miotics", ("pilocarpine",)),
         ("EP2 agonists", ("omidenepag",)),
         ("Carbonic anhydrase inhibitors, tablets", ("acetazolamide", "methazolamide"))]
_MORE = {"latanoprostene bunod": "latanoprostene"}
_KIND_WORDS = [r"prostaglandins?(?: analogs?| analogues?)?(?: drops?)?|pgas?", r"(?:topical )?beta blockers?", r"alpha(?: 2)? agonists?", r"(?:topical )?(?:carbonic anhydrase inhibitors?|cais?)(?:,? drops?)?", r"rho kinase inhibitors?|rock inhibitors?", r"miotics?",
               r"ep2 agonists?", r"oral (?:carbonic anhydrase inhibitors?|cais?)|(?:carbonic anhydrase inhibitors?|cais?),? tablets?"]
_ANGLE = re.compile(r"\b(?:\w*trabecul\w+|slt|ALT|iridotomy|lpi|iridoplasty|shunts?|i?stents?|hydrus|xen|tubes?|ahmed|baerveldt|goniotomy|canaloplasty|omni|kahook|gatt|migs|filter|bleb|cyclo\w*|cpc|micropulse|mp-?tlt|idose|durysta|glaucoma)\b", re.I)
_GIVEN = {"into the eye", "injected steroid", "not inflamed", "inflamed with care", "anti-vegf"}      # drugs that a physician puts into the eye
_SHOT = re.compile(r"\b(?:injections?|injected|shots?|implants?|intravitreal|intracameral|sub ?tenons?|durysta|idose|dexycu)\b", re.I)

_WHO = r"(?:she|he|they|(?:the|this|my) patient)"
_HER = r"(?:her|him|them|(?:the|this|my) patient)"
_FILL = re.compile(r"^(?:(?:hey|ok|okay|and|so|please|well|now|then|just|quickly|wait|(?:can|could) you (?:please )?(?:tell me|check|look up)|do you know|do we know|tell me|check|i want to know|let me know|remind me|if|whether)\s+)+")
_USE = r"(?:take|have|use|get|tolerate|be on|be given|go on|start|try|receive|handle)"
_GIVE = rf"(?:give|start|restart|resume|re start|prescribe|use|add|try|order|put|inject|offer|write|switch(?= {_HER})(?=.* to )|change(?= {_HER})(?=.* to ))"
_D = r"(?P<d>[a-z0-9][a-z0-9 .%/]{1,90}?)"
_TAIL = r"(?: (?:safely|now|today|again|too|as well|instead|for (?:the|her|his|their) (?:eye )?(?:pressure|pressures|glaucoma|iop|eyes?)|for (?:pressure|glaucoma)))*"
_WITH = r"(?: (?:with|despite|given|because of) (?P<x>[a-z0-9][a-z0-9 ]{2,60}))?"
_FOR = rf"(?: (?:for|in|with|to) {_HER})?"
ONE = [re.compile(p + _TAIL + _WITH + _TAIL) for p in (
    rf"(?:can|could|may|might|is) {_WHO} (?:still |also |even |safely |allowed to |able to |ok to )*{_USE} {_D}",
    rf"{_WHO} (?:can|could|may) (?:still |also |even )?{_USE} {_D}",
    rf"(?:can|could|may) (?:i|we) (?:still |also |even )?{_GIVE}(?: {_HER})?(?: (?:on|to|with|over to))? {_D}{_FOR}",
    rf"(?:is|are|would|will) {_D} (?:be )?(?:ok|okay|safe|fine|alright|all right|allowed|contraindicated|a problem|possible|an option){_FOR}",
    rf"(?:is|would) it (?:be )?(?:ok|okay|safe|fine|alright|possible) to {_GIVE}(?: {_HER})?(?: (?:on|to|with))? {_D}{_FOR}",
    rf"(?:(?:is|are) there )?(?:(?:anything|something|any reasons?|reasons?)(?: on (?:her|his|the|their) (?:chart|list|lists|record))? (?:that speaks )?(?:against|not to {_GIVE}(?: {_HER})?)|(?:any |a )?(?:contraindications?|allerg(?:y|ies)) (?:to|for|against))(?: (?:giving|starting|using|prescribing|adding|trying)(?: {_HER})?)? {_D}{_FOR}",
    rf"(?:what|does anything|anything) (?:speaks|speak|stands|stand|is|s|that speaks) against (?:(?:giving|starting|using|prescribing|adding|trying)(?: {_HER})? )?{_D}{_FOR}",
    rf"(?:is {_WHO}|was {_WHO}|{_HER}) (?:allergic|intolerant|sensitive) to {_D}",
    rf"(?:what|how) about {_D}{_FOR}")]

_LOWERS = r"(?:(?:eye )?(?:pressure|iop|glaucoma)(?: lowering)?)"
_THINGS = r"(?:drops?|eye ?drops?|medications?|medicines?|meds|drugs?|agents?|class(?:es)?|kinds?|options?|choices)"
_EVER = r"(?:already |ever |previously |so far |before |in the past |not |yet |still )*"
_HAD = rf"(?:(?:has|have|had|did) {_WHO} {_EVER}(?:tried|try|had|have|used|use|taken|take|failed|fail|been on|been given|gotten){{0,1}}|(?:have|has|had) (?:i|we) {_EVER}(?:tried|used|given|prescribed))"
_LEFT = rf"(?:(?:has|have|does|do) (?:{_WHO}|we|i) (?:still )?(?:have )?(?:left|remaining)|(?:are|is|do we have|have we got) (?:there )?(?:still )?(?:left|available|possible|open|remaining|not tried|untried)|(?:are|is|were|was|have been|has been) {_EVER}(?:tried|used|failed|given)|(?:can|could|may) (?:i|we) (?:still )?(?:give|add|try|use|prescribe|offer|start)(?: {_HER})?|(?:can|could) {_WHO} (?:still )?(?:take|have|use|try)|left|remaining|remain|tried|not tried|failed)"
_FOR_P = rf"(?: (?:for|to lower|to bring down|to reduce|against) (?:the |her |his |their )?{_LOWERS})"
_END = rf"(?:{_FOR_P}|(?: so far| yet| before| already| now| for {_HER}| in the past| ever))*"
ALL = [re.compile(p) for p in (
    rf"(?:what|which)(?: other| else)? {_LOWERS} {_THINGS}(?: {_HAD}| {_LEFT}){_END}",
    rf"(?:what|which)(?: other| else)?(?: {_THINGS})?{_FOR_P}(?: {_HAD}| {_LEFT}){_END}",
    rf"(?:what|which)(?: other)? {_THINGS}(?: {_HAD}| {_LEFT}){_END}{_FOR_P}{_END}",
    rf"what (?:else |more )?(?:can|could|may) (?:i|we) (?:still )?(?:give|add|try|use|prescribe|offer|start|do)(?: {_HER})?{_FOR_P}{_END}",
    rf"what (?:else|has|have) (?:(?:has|have|did) )?(?:{_WHO}|been|we|i) {_EVER}(?:tried|used|taken|been on|try){_FOR_P}{_END}",
    rf"(?:(?:what are |show |show me |list |give me )?(?:the |all |all the |her |his |their |my |our )?(?:remaining |other |tried |untried )?(?:{_LOWERS} {_THINGS}(?: {_HAD}| {_LEFT})?{_END}|{_THINGS}{_FOR_P}(?: {_LEFT})?))",
    rf"what (?:are|is) (?:the |her |his |my |our )?(?:remaining |other )?{_THINGS}{_FOR_P}{_END}")]
# the same without the word "pressure": only for a patient with glaucoma or with such a drug on the list, now or before. Only drops, and only what is LEFT: "what medications has she had?" asks about all of them
_OPEN = rf"(?:(?:are|is) (?:there )?(?:still )?(?:left|available|possible|open|remaining|not tried|untried)|(?:do|have) (?:we|i) (?:still )?(?:have |got )?(?:left|remaining)|(?:can|could|may) (?:i|we) (?:still )?(?:add|try)(?: {_HER})?|(?:has|have|does) {_WHO} (?:still )?(?:have )?(?:left|remaining|not tried)|left|remaining)"
ANY = [re.compile(rf"(?:what|which|any)(?: other| else| more)? (?:eye ?)?drops? {_OPEN}{_END}")]
_LEFT_OVER = re.compile(r"\b(drops|medications|medicines|meds|drugs|options?|choices|kinds|classes|are|is|there|still|have|got|what|anything|something|she|he|they|we) left(?=\s*(?:[?.!,]|$|(?:for|in|on) (?:the |her |his |their )?(?:(?:eye )?(?:pressures?|iop|glaucoma)|(?:right|left|both|other) eyes?)|to (?:try|give|use|add|lower)|that))", re.I)
_LIST_ONLY = re.compile(rf"(?:show |show me |list |give me )?(?:the |all |all the |her |his |their )?{_LOWERS} (?:drops?|eye ?drops?|medications?|medicines?|meds|drugs?)")      # "her pressure drops": what she takes, the entries answer that; "drops" may be a verb, too

_DOSE = re.compile(r"\b(?:\d+(?:\.\d+)?|percent|%|mg|ml|mcg|drops?|eye ?drops?|gtts?|tablets?|tabs?|pills?|capsules?|ointment|gel|suspension|solution|po|orally|by mouth|injections?|shots?|implants?|intravitreal|"
                   r"(?:once|twice|two times|three times|four times)(?: a day| daily)?|daily|(?:at |every )?(?:bedtime|night)|nightly|bid|tid|qid|qhs|qd|a|an|the|some|her|his|their|generic|preservative free|pf|xr|er|eye)\b|[/%]", re.I)


def plain(d: str) -> str:
    """The drug without its strength and its form."""
    return " ".join(_DOSE.sub(" ", d).replace(".", " ").split())


_AROUND = re.compile(r"^(?:(?:a|an|the|some|any|her|his|their|more|another|generic) )+|(?: (?:(?:at |every )?(?:bedtime|night)|nightly|(?:once|twice|two times|three times|four times)(?: a day| daily)?|daily|bid|tid|qid|qhs|qd|po|orally|by mouth))+$")


def _several(bare: str) -> bool:
    """Two different drugs one behind the other ("timolol latanoprost", said with a comma or a plus)? "timolol Timoptic" is one."""
    w, i, sets = bare.split(), 0, []
    while i < len(w):
        n = next((n for n in range(min(5, len(w) - i), 0, -1) if cds.NAMES.get(" ".join(w[i:i + n]))), 1)
        sets.append(cds.NAMES.get(" ".join(w[i:i + n])) or frozenset())
        i += n
    return any(not (a <= b or b <= a) for a in sets for b in sets)


def _names(d: str) -> list[str] | None:
    """The drugs of these words, each as it was said ("timolol 0.5%", "Diamox"), or None when one of the words is no drug we know."""
    out = []
    if re.search(r"\b(?:and|plus)\b", d):
        return None                                    # two drugs together: each of them alone is not what was asked
    for part in re.split(r"\s*,?\s*\bor\s+|\s*,\s*", d.strip()):
        bare = plain(part)
        if not bare or re.match(r"\d", part.strip()) or not worked_out._a_drug(bare) or _several(bare):      # "2 Diamox", "500 Diamox"
            return None
        out.append(_AROUND.sub("", " ".join(part.split())))
    return out if len(out) <= 4 else None


def _kind(d: str) -> tuple | None:
    if re.fullmatch(r"(?:an? |the |any )?(?:cais?|carbonic anhydrase inhibitors?)", d.strip()):
        return 3, 7                                    # drops or tablets, nobody said which
    return next(((i,) for i, rx in enumerate(_KIND_WORDS) if re.fullmatch(rf"(?:a |an |the |any |other |another )?(?:{rx})", d.strip())), None)


def understand(text: str) -> tuple[str, object, str | None] | None:
    """("all", None, None) | ("any", None, None) = all, if she has glaucoma | ("kind", indexes, x) | ("drugs", [names], x). `text`: the question without its eye. x = what she is asked to take it with ("her asthma")."""
    t = re.sub(r"[^a-z0-9.%/, ]+", " ", re.sub(r"['’]s\b", " is", text.lower()).replace("-", " "))
    t = re.sub(r"\s+", " ", re.sub(r"(?<!\d)\.|\.(?!\d)", " ", re.sub(r",", " , ", t))).strip(" ,")
    t = _FILL.sub("", re.sub(r" ,(?= )", "", t) if not re.search(r" , .* (?:or|and) ", t) else t).strip()
    t = re.sub(r" (?:please|thanks|thank you)$", "", t)
    if not t or len(t) > 160:
        return None
    if any(rx.fullmatch(t) for rx in ALL) and not _LIST_ONLY.fullmatch(t):
        return "all", None, None
    if any(rx.fullmatch(t) for rx in ANY):
        return "any", None, None
    for rx in ONE:
        if m := rx.fullmatch(t):
            x = m.groupdict().get("x")
            if (k := _kind(m["d"])) is not None:
                return "kind", k, x
            if names := _names(m["d"]):
                return "drugs", names, x
    return None


# ---------- what the chart holds ----------

# What belongs together beyond the families of the label table: name | its members
_RELATED = [*(frozenset(_MORE.get(m, m) for m in ms) for t, ms in KINDS if not t.startswith("Carbonic")), frozenset(("dorzolamide", "brinzolamide", "acetazolamide", "methazolamide")), frozenset(("pilocarpine", "echothiophate")),
            frozenset(i for i, d in cds.DRUGS.items() if "anti-vegf" in d.risks), frozenset(i for i, d in cds.DRUGS.items() if d.families & {"penicillin", "cephalosporin"}), frozenset(i for i, d in cds.DRUGS.items() if d.families & {"acyclovir", "penciclovir", "ganciclovir"}),
            frozenset(i for i, d in cds.DRUGS.items() if "clonidine" in d.families) | {"brimonidine", "apraclonidine"}, frozenset(("atropine", "cyclopentolate", "tropicamide", "homatropine", "scopolamine")),
            frozenset(i for i, d in cds.DRUGS.items() if d.families & {"ester anesthetic", "amide anesthetic"})]
_CLASS = [("latanoprost", r"prostaglandins?|pgas?"), ("timolol", r"beta[- ]?blockers?"), ("brimonidine", r"alpha[- ]?(?:2[- ]?)?agonists?"), ("acetazolamide", r"carbonic anhydrase(?: inhibitors?)?|cais?"), ("netarsudil", r"rho[- ]?kinase(?: inhibitors?)?|rock inhibitors?"), ("pilocarpine", r"miotics?"),
          ("omidenepag", r"ep2(?: agonists?)?"), ("prednisolone", r"(?:cortico)?steroids?"), ("aflibercept", r"anti[- ]?vegf"), ("ketorolac", r"nsaids?"), ("moxifloxacin", r"fluoroquinolones?|quinolones?")]


def _on(d) -> str:
    return look_up._on(dt.date.fromisoformat(d) if isinstance(d, str) else d)


def _eye(e) -> str:
    return look_up.EYES.get(e, "")


def _kin(held: frozenset, sulfa: bool = True) -> frozenset:
    """These drugs and all of their kind or family. sulfa: the sulfa antibiotics beside the carbonic anhydrase inhibitors, too."""
    families = {f for i in held if i in cds.DRUGS for f in cds.DRUGS[i].families if sulfa or f != "sulfa"}
    return held | {i for i, d in cds.DRUGS.items() if d.families & families} | {i for group in _RELATED if group & held for i in group}


def _words_for(held: frozenset) -> re.Pattern:
    """Every name of these drugs and of their classes: the words that a note or a call may name them by."""
    return re.compile("|".join([look_up._any_name(held).pattern, *(rf"\b(?:{rx})\b" for one, rx in _CLASS if one in held)]), re.I)


def _worst(w: dict) -> tuple:
    return w["level"] != "stop", w["text"].startswith("Only for the "), "allerg" not in w["text"], w["text"]


def _found(name: str, eye: str, lists: dict, born, today) -> list[dict]:
    """What the check of a prescription would say about this drug: [{level, text}]. A drug that is put into the eye is checked as one, with the antiseptic before it."""
    held = cds.read(name).ingredients
    risks = {r for i in held if i in cds.DRUGS for r in cds.DRUGS[i].risks}
    if bool(_SHOT.search(name)) or risks & _GIVEN and "steroid drops" not in risks:
        eyes = ["OD", "OS"] if eye == "OU" else [eye]
        codes = [scribe.Code(code="67028", description="Intravitreal injection", modifiers=["RT" if e == "OD" else "LT"]) for e in eyes]
        found = drug_check.visit(lists, lists.get("said", ""), [], codes, [treatments.Detail(code="67028", eye=e, drug=name) for e in eyes], [], None, born, today)
    else:
        found = drug_check.visit(lists, lists.get("said", ""), [scribe.MedDraft(name=name, eye=eye, sig="")], [], None, [], None, born, today)
    out = []
    for a in found:
        if a["id"].startswith("cds:unread:"):          # `unread` names them once, whatever was asked
            continue
        text = re.sub(rf"^{re.escape(name)} given today(?:, (?:right|left|both) eyes?)?", name, a["message"])
        side = _eye(((a.get("bound") or {}).get("record") or {}).get("eye"))
        if side and side not in text:
            text = re.sub(r"^([^:]*)", lambda m: f"{m[1]} ({side})", text, count=1)
        row = {"level": "info" if a["severity"] == "info" else "stop", "text": text}
        if row not in out:
            out.append(row)
    return out


def _check(name: str, eye: str | None, lists: dict, born, today) -> list[dict]:
    """Both eyes, always: "right?" may have been no eye at all, and what stands against the other one is said as such."""
    rows = _found(name, eye or "OU", lists, born, today)
    if eye in ("OD", "OS"):
        other = "OS" if eye == "OD" else "OD"
        rows += [{**r, "text": f"Only for the {_eye(other)}: {r['text']}"} for r in _found(name, other, lists, born, today) if r not in rows]
    return sorted(rows, key=_worst)


def _runs(chart: dict, today) -> list[dict]:
    """Every line of the medication list, lines of one name without a gap as one (over_time._runs), the same days in both eyes said once."""
    out: list[dict] = []
    for side in ("OD", "OS"):
        for r in over_time._runs(chart, side, today, any_drug=True):
            key = (r["name"].lower(), r["since"], r["until"], r["tablet"], r["no_eye"], str([(x["until"], x["why"]) for x in r["lines"]]))
            same = next((x for x in out if x["key"] == key), None)
            if same:
                same["eyes"].add(side)
            else:
                out.append({**r, "key": key, "eyes": {side}})
    return out


def _tell(r: dict) -> str:
    where = "" if r["tablet"] or r["no_eye"] and not r["kind"] else ", eye not recorded" if r["no_eye"] else ", both eyes" if len(r["eyes"]) == 2 else ", " + _eye(next(iter(r["eyes"])))
    holds = sorted(cds.read(r["name"]).ingredients)
    inside = f" ({' + '.join(holds)})" if len(holds) > 1 and not all(h in r["name"].lower() for h in holds) else ""
    since = f"since {_on(r['since'])}" if r["known"] else f"brought from another system {_on(r['since'])}"
    # the reason of every line that ended, not only of the last one: "wheezing", started again, "cost"
    earlier = [f"{x['why']} ({_on(x['until'])})" for x in r["lines"] if x["until"] and x["why"] and not (r["until"] and x["until"] == str(r["until"]) and x["why"] == r["why"])]
    more = f". Before that a line was taken off: {'; '.join(dict.fromkeys(earlier))}" if earlier else ""
    if r["until"] is None:
        return f"On the list now: {r['name']}{inside}{where}, {since}{more}" + "".join(f". {x}" for x in dict.fromkeys(line.get("use") for line in r["lines"] if line.get("use")))
    return f"On the list before: {r['name']}{inside}{where}, {since} until {_on(r['until'])}" + (f". Taken off: {r['why']}" if r["why"] else ". No reason written down") + more


def _had(chart: dict, held: frozenset, runs: list[dict]) -> list[str]:
    """Lines of the list that hold one of these drugs, newest first, and what was put into an eye."""
    out = [_tell(r) for r in sorted((r for r in runs if cds.read(r["name"]).ingredients & held), key=_newest)]
    names, given = look_up._any_name(held), {}
    for t in chart["treatments"]:
        text = " ".join(x for x in (t["name"], t["drug"], t["note"]) if x)
        if not t.get("removed_at") and (t["drug"] and cds.read(t["drug"]).ingredients & held or names.search(text)):
            given.setdefault((t["drug"] or t["name"], t["eye"], t["note"]), []).append(t["done_on"])
    return out + _given(given)


def _newest(r: dict) -> tuple:
    return r["until"] is not None, -r["since"].toordinal(), r["name"], sorted(r["eyes"])


def _given(given: dict) -> list[str]:
    out = []
    for (what, e, note), days in sorted(given.items(), key=lambda g: (-dt.date.fromisoformat(str(max(g[1]))[:10]).toordinal(), str(g[0]))):
        out.append(f"Given here or typed in: {what}, {_eye(e) or 'eye not recorded'}, " + (f"{len(days)} times from {_on(min(days))} to {_on(max(days))}" if len(days) > 1 else _on(days[0])) + (f". Note: {note}" if note else ""))
    return out


def _related(chart: dict, kin: frozenset, runs: list[dict], lists: dict, own: list[str], warnings: list[dict]) -> list[str]:
    """What else the chart holds of this kind and nothing above told: relatives, lines that name only the class ("beta blocker eye drops"), the reason of another line ("it was the timolol"), and
    allergies to a relative or whose reaction names one, when no warning speaks of them."""
    words, out = _words_for(kin), [h for h in _had(chart, kin, runs) if h not in own]
    told = {*own, *out}
    out += [h for r in sorted(runs, key=_newest) if words.search(" ".join([r["name"], *(x["why"] or "" for x in r["lines"])])) and (h := _tell(r)) not in told]
    given: dict = {}
    for t in chart["treatments"]:
        if not t.get("removed_at") and words.search(" ".join(x for x in (t["name"], t["drug"], t["note"]) if x)):
            given.setdefault((t["drug"] or t["name"], t["eye"], t["note"]), []).append(t["done_on"])
    out += [h for h in _given(given) if h not in told]
    said = " ".join(w["text"] for w in warnings)
    for a in sorted(lists["allergies"], key=lambda a: str(a["substance"])):
        text = _allergy(a)
        if (words.search(text) or cds.read(a["substance"] or "").ingredients & kin) and f"allergy to {a['substance']}" not in said:
            out.append(f"On the allergy list: {text}")
    return out


def _allergy(a: dict) -> str:
    return f"{a['substance']} ({a['reaction']})" if a.get("reaction") else str(a["substance"])


def _group(title: str, held: frozenset) -> look_up.Group:
    return look_up.Group(title, _words_for(held), drug=True)


def _named(found: dict) -> str | None:
    """How many signed notes and other entries (calls, reasons of bookings, orders, scans) name it: the reason why it was stopped often stands there only. What stands on the lists is told by itself."""
    n, rest = len(found["visits"]) + found["more"]["visits"], [t.lower() for t in found["all"] if not t.startswith(("Medication list", "Treatment", "Allergy"))]
    said = [(f"{n} signed notes (the newest: {_on(found['visits'][0]['on'])})" if n > 1 else f"1 signed note ({_on(found['visits'][0]['on'])})")] if n else []
    return " and ".join([*said, *([", ".join(dict.fromkeys(rest))] if rest else [])]) or None


def _of_kind(i: int, eye, chart, lists, runs, born, today) -> tuple[dict, frozenset]:
    title, members = KINDS[i]
    held = _kin(frozenset(_MORE.get(m, m) for m in members), sulfa=False)
    found: dict[tuple, list[str]] = {}
    for m in members:
        for w in _check(m, eye, lists, born, today):
            found.setdefault((w["level"], re.sub(rf"(^|: ){re.escape(m)}\b:? ?", r"\1", w["text"], count=1)), []).append(m)
    rows = [{"level": lv, "text": why[0].upper() + why[1:] if len(ms) == len(members) else ", ".join(ms) + (" " if why.startswith("with ") else ": ") + why} for (lv, why), ms in found.items()]
    own = _had(chart, held, runs)
    return {"title": title, "members": ", ".join(members), "ask": f"What about {title.lower().replace('inhibitors, ', 'inhibitor ')}?", "warnings": sorted(rows, key=_worst), "had": own, "kin": _related(chart, held, runs, lists, own, rows), "named": _named(look_up._entries("", chart, today, _group(title, held)))}, held


def _angle(chart: dict, today) -> dict:
    had = []
    for t in sorted(chart["treatments"], key=lambda t: (str(t["done_on"]), t["name"], str(t["eye"])), reverse=True):
        text = " ".join(x for x in (t["name"], t["drug"], t["note"]) if x)
        if not t.get("removed_at") and _ANGLE.search(text):
            had.append(f"{t['name']}{': ' + t['drug'] if t['drug'] else ''}, {_eye(t['eye']) or 'eye not recorded'}, {_on(t['done_on'])}{'. Note: ' + t['note'] if t['note'] else ''}")
    rx = re.compile(r"\b(?:trabecul\w+|slt|iridotomy|lpi|i?stents?|hydrus|tube shunt|goniotomy|cyclophoto\w+)\b", re.I)
    return {"title": "Laser and surgery for the pressure", "members": "SLT, iridotomy, trabeculectomy, tube, stent and the like", "ask": None, "warnings": [], "had": had, "kin": [], "named": _named(look_up._entries("", chart, today, look_up.Group("laser", rx)))}


def _glaucoma(lists: dict, runs: list[dict]) -> bool:
    return any(r["kind"] == "pressure" for r in runs) or any(re.match(r"H40|H42|Q15\.0", str(p.get("code") or "")) or re.search(r"glaucoma|ocular hypertension", p.get("description") or "", re.I) for p in lists["problems"])


_SPLIT = re.compile(r"\s*(?:[,;/&+]|\band\b)\s*", re.I)
_ONLY_HOW = re.compile(r"(?:\b(?:eyes?|right|left|both|bilateral|o[dsu]|mild|moderate|severe|stage|grade|type|class|unspecified|primary|chronic|acute|un?complicated|uncomplicated|controlled|uncontrolled|stable|well|poorly|history|of|the|an?|with|without|complications?|since|in|"
                       r"reactions?|rash\w*|hives|swelling|itch\w*|nausea|vomiting|upset|stomach|gi|anaphyla\w*|causes?|makes?|her|him|sick|burn\w*|redness|allerg\w*|to|drops?|eye ?drops?)\b|\d+|\W)*", re.I)


def _knows_allergy(s: str) -> bool:
    r = cds.read(s)
    return bool(r.ingredients or r.families or any(cds.allergy_match(d, s)[0] for d in cds.DRUGS))


def _knows_problem(p: dict) -> bool:
    d = p.get("description") or ""
    return bool(diseases.groups(p)) or bool(re.search(cds._ALLERGY, d, re.I)) and _knows_allergy(re.sub(rf"{cds._ALLERGY}(?: status)?(?: to)?\b", "", d, flags=re.I).strip())      # cds.alerts reads it as an allergy


def _half(text: str, knows) -> bool:
    """Read, but not all of it: "sulfa and a glaucoma drop", "Asthma, kidney stones"."""
    parts = [x for x in _SPLIT.split(re.sub(r"\([^)]*\)?", " ", text)) if x.strip()]
    return len(parts) > 1 and any(not knows(x) and (not _ONLY_HOW.fullmatch(x) or re.search(r"\bdrops?\b", x)) for x in parts)


# Common medicines of the whole body that are in no table here and surely no eye drug: a line of the list that begins with one is not called unknown. Whole names only.
_GENERAL = set("""lisinopril enalapril ramipril benazepril losartan valsartan olmesartan telmisartan irbesartan amlodipine nifedipine diltiazem verapamil hydrochlorothiazide chlorthalidone furosemide lasix spironolactone hydralazine
    atorvastatin rosuvastatin simvastatin pravastatin lovastatin lipitor crestor zocor ezetimibe zetia fenofibrate metformin glucophage glipizide glimepiride pioglitazone sitagliptin januvia jardiance empagliflozin farxiga dapagliflozin ozempic semaglutide
    trulicity dulaglutide mounjaro tirzepatide insulin lantus humalog novolog tresiba basaglar levothyroxine synthroid omeprazole prilosec pantoprazole protonix esomeprazole nexium famotidine pepcid eliquis apixaban xarelto rivaroxaban warfarin coumadin
    pradaxa dabigatran clopidogrel plavix sertraline zoloft escitalopram lexapro citalopram fluoxetine prozac bupropion wellbutrin trazodone venlafaxine duloxetine cymbalta albuterol montelukast singulair fluticasone flonase tiotropium spiriva
    tamsulosin flomax finasteride alendronate allopurinol levetiracetam lamotrigine donepezil aricept""".split())


def _unread(lists: dict, runs: list[dict] = ()) -> dict:
    """Entries that the check cannot compare with any drug, or only a part of them: they are named, because "no warning" says nothing about them. Lines of the medication list as well, now or before: such a line may be the very drug."""
    out: dict = {"allergies": [], "problems": [], "medications": []}
    for a in lists["allergies"]:
        if not _knows_allergy(a["substance"] or ""):
            out["allergies"].append(_allergy(a))
        elif _half(a["substance"], _knows_allergy):
            out["allergies"].append(f"{_allergy(a)}, only partly read")
    for p in lists["problems"]:
        if not _knows_problem(p):
            out["problems"].append(p["description"] or p["code"])
        elif not p.get("code") and _half(p["description"] or "", lambda x: _knows_problem({"description": x, "status": "active"})):
            out["problems"].append(f"{p['description']}, only partly read")
    for r in runs:
        if not cds.known(r["name"]) and not (r["name"].lower().split() or [""])[0].strip(",") in _GENERAL:
            why = "; ".join(dict.fromkeys(x["why"] for x in r["lines"] if x["why"]))
            out["medications"].append(r["name"] + (f" (taken off: {why})" if why else "" if r["until"] is None else " (taken off)"))
    return {k: sorted(set(v)) for k, v in out.items()}


_TAG = re.compile(r"^\s*(?:(?:all )?right|quick question)\s*[,.:]\s*|(?:\s*,\s*(?:all )?right|\s*,?\s*(?:or not|yes or no))\s*(?=\??\s*$)", re.I)      # "Right, can she have ...", "..., right?": no eye


def answer(text: str, chart: dict, today: dt.date) -> dict | None:
    """{"kinds": bool, "eye", "rows": [{"title", "members", "ask", "warnings": [{"level", "text"}], "had": [...], "kin": [...], "named"}], "empty": [...], "compared": what the check read, "unread": what it could not, "said": what it read in the words of today and no list holds}, and
    the group of words for the entries below; or None: not such a question."""
    text, eye = _LEFT_OVER.sub(r"\1 remaining", _TAG.sub("", text)), None
    for side, rx in look_up._EYE:
        if rx.search(text):
            eye, text = side if eye is None else "OU", rx.sub(" ", text)
    if not (a := understand(text)):
        return None
    form, what, x = a
    lists = {"allergies": [r for r in chart["allergies"] if not r.get("removed_at")], "medications": [r for r in chart["medications"] if r["status"] == "active"], "problems": [r for r in chart["problems"] if r["status"] == "active"],
             "next_time": [n["words"] for n in chart.get("next_time") or [] if not n["ended_on"] or str(n["ended_on"])[:10] >= str(today)]}      # an allergy that is only said there; ticked off today still counts, as in next_time.spoken
    lists["said"] = chart.get("said") or ""            # in a visit: every word of today that the check of a prescription reads
    said = said_risks.names(lists, lists["said"])
    if x and not _stands(x, lists, [*said["allergies"], *said["problems"]]):
        return None
    born = chart.get("born")
    born = dt.date.fromisoformat(born[:10]) if isinstance(born, str) else born
    runs, group = _runs(chart, today), None
    if form == "any" and not _glaucoma(lists, runs):
        return None
    if form == "drugs":
        rows = []
        for name in what:
            held = cds.read(name).ingredients
            kin, title = _kin(held), name[0].upper() + name[1:]
            group = _group(title, kin)
            own, warnings = _had(chart, held, runs), _check(title, eye, lists, born, today)
            rows.append({"title": title, "members": " + ".join(sorted(held)) if sorted(held) != [name.lower()] else "", "ask": f"What about {plain(title)}?", "had": own, "kin": _related(chart, kin, runs, lists, own, warnings), "named": _named(look_up._entries("", chart, today, group)),
                         "warnings": warnings, "allergies_only": bool(held & cds.NOT_COMPARED) or not held & set(cds.DRUGS)})
    else:
        both = [_of_kind(i, eye, chart, lists, runs, born, today) for i in (what if form == "kind" else range(len(KINDS)))]
        rows = [r for r, _ in both] + ([_angle(chart, today)] if form != "kind" else [])
        group = _group(rows[0]["title"], both[0][1]) if form == "kind" else None
    if form != "kind" and len(rows) > 1:
        group = None                                   # each row has its own button for the entries
    empty = [] if lists["allergies"] or ((chart.get("asked") or {}).get("allergies") or {}).get("known_none") else ["No allergies recorded. That is not the same as no known allergies."]
    empty += [] if lists["problems"] else ["The problem list is empty."]
    unread = _unread(lists, runs)
    unread["allergies"] += [f"{w} (said today)" for w in said["unread"] if not any(w.lower() in a.lower() for a in unread["allergies"])]
    return {"kinds": form != "drugs", "eye": eye, "rows": rows, "empty": empty, "unread": unread, "group": group, "said": [*(f"allergy to {a}" for a in said["allergies"]), *said["problems"]],
            "compared": {"allergies": sorted(a["substance"] for a in lists["allergies"] if _knows_allergy(a["substance"] or "")), "problems": sorted(p["description"] or p["code"] for p in lists["problems"] if _knows_problem(p))}}


_ADDS_NOTHING = {"her", "his", "their", "the", "a", "an", "severe", "mild", "bad", "known", "history", "of", "allergy", "to"}


def _stands(x: str, lists: dict, said: list[str] = ()) -> bool:
    """Is what she is asked about ("with her asthma") one entry of her lists, or `said` today, that the check can read? Then it has. Every word of it, in one entry that speaks of herself, and the check must be able to read these words by themselves ("with stage 4" says nothing).
    Another medicine is not, unless her allergy to it is meant: the check compares only few pairs."""
    words = {w for w in re.findall(r"[a-z0-9]+", x.lower())} - _ADDS_NOTHING
    if cds.read(x).ingredients and "allerg" not in x.lower() or not (_knows_allergy(x) or diseases.groups({"description": x, "status": "active"})):
        return False
    read = [str(a["substance"]) for a in lists["allergies"]] + [str(p["description"] or "") for p in lists["problems"] if _knows_problem(p)] + [*said]
    return bool(words) and any(words <= set(re.findall(r"[a-z0-9]+", e.lower())) and not re.search(r"\b(?:family|mother|father|brother|sister|no|not|denies|denied|possible|suspected|rule|ruled)\b", e, re.I) for e in read)
