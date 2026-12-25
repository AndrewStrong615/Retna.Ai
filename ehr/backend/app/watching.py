"""The visit assistant and what nobody notices from one visit to the next (plan item 7): a drug or a disease that needs a test every year or so, and no such test on file for a long time.
Part of GET /encounters/{id}/recap, before there is a note. Three things: hydroxychloroquine, chloroquine, pentosan or vigabatrin on the list; glaucoma; diabetes.

The rule of the assistant: a line says what THE RECORD holds, with its day: since when the drug or the disease stands on the list, and the newest test on file here. Never that something is due.
So a line speaks only of what can be counted: scans that were stored, boxes of the retina in signed exams, billed tests. That stays true whatever a note says in words. The words (notes, dictation, reasons,
orders, reports, treatments) only keep needless lines away: a test that is spoken of within LATE brings no line, an older entry is named with its day. New wordings may be added freely; the lists can never make a line untrue.
BEFORE REAL USE an eye doctor must confirm LATE, FIRST and the lists. They are ours, longer than the published intervals (hydroxychloroquine: a first examination, then yearly after 5 years, AAO 2016 and the
joint statement of 2021; diabetes: yearly, AAO; glaucoma: visual field about yearly, AAO), so that a patient who is a few months late raises nothing.
Not covered: ethambutol (its tests are a matter of months), a high dose of hydroxychloroquine.
"""
import datetime as dt
import re

from . import audit

I = re.I
LATE = 548                     # days: a year and a half without the test
FIRST = 365                    # so long the drug or the disease must stand on the list here
FIVE = 5 * 365                 # hydroxychloroquine: after a first examination the yearly ones begin, unless kidney disease or tamoxifen is on file too

CODES = {**dict.fromkeys(("92081", "92082", "92083", "0378T", "0379T"), "visual_field"), **dict.fromkeys(("92134", "92137"), "oct_macula"), "92133": "oct_nerve", **dict.fromkeys(("92250", "92227", "92228", "92229", "2024F", "2026F"), "fundus_photo"),
         **dict.fromkeys(("92201", "92202", "2022F", "S3000"), "retina"), **dict.fromkeys(("67028", "67210", "67220", "67228", "67145", "92235", "92240", "92242"), "treated")}
BEHIND = ("macula", "vessels", "periphery")
# a box that only says that nothing could be seen: every word of it is one of these
_UNSEEN = set("no not view views seen examined visible visualized visualised poor hazy limited unable to see assess evaluate evaluated visualize due cataract dense mature vitreous hemorrhage media opacity opacities by blocked obscured deferred declined refused dilation dilated undilated "
              "n a na the of fundus detail details because patient patients cannot be today small pupil pupils yet through and or is was pt oct photo photos scan see above below note".split())
# words that look like a test and are none
_MACHINE = re.compile(r"\bmd\b|\bvfi\b|\b(?:24|30|10)-2|\bhvf\b|\bgvf\b|\barcuate|\bnasal step|\bpsd\b|\breliab|\bscotoma|\bhumphrey", I)
_CONFRONT = re.compile(r"\bconfront|\bfinger|\bcvf\b|\bf?t?cf?\b|\bftfc\b|\bquadrant", I)
_NOTHING = re.compile(r"\b(?:(?:visual )?fields?|v\.?f\.?s?|cvf)(?: (?:are|is|were))?(?: (?:full|intact|normal))?(?: (?:ou|od|os|both eyes))? (?:to|by|on) (?:confrontation|finger count\w*)|\bconfrontation (?:(?:visual )?fields?|vf)\b|\bcvf\b"
                      r"|\b(?:c\.?a?\.?t|mri|bone|pet|a|b|biometry|bladder|brain)[- ]?scans?\b|\b\d{1,2}([-/])\d{1,2}\1\d{2,4}\b|\bat \d{1,2}-\d{1,2} ?(?:am|pm)\b|\b\d{1,2}-\d{1,2} ?(?:am|pm)\b"
                      r"|\b(?:oil|corn|magnetic|wheat|sports?|soccer|playing|medical) ?fields?\b|\b(?:the|per|open|sterile|high power) field\b(?= [^.]{0,12}(?:work|hockey|dust))|\bfield (?:hockey|trip|work\w*|of (?:view|interest))|\bslit lamp photos?\b|\bexternal photos?\b|\bretin-?a\b"
                      r"|\b(?:declin|refus|defer)\w* (?:to be )?(?:dilat\w*|dilated exam\w*)|\bnot (?:be |been )?dilated\b|\bundilated\b|\b(?:fixed and dilated|pupils? dilated? poorly|dilated (?:\w+ )?vessels)|\b(?:retinal? (?:detachment|tear)|rd|rt/?rd)(?: and tear)? (?:precautions|warnings?|symptoms|signs)\b"
                      r"|\bsub ?conj\w* h[ae]?emorr?h\w*|\b(?:corneal|iris|limbal|angle) (?:neo\w*|vessels?)|\b(?:scleral|episcleral|conjunctival) vessels?|\b(?:purulent|mucous) exud\w*|\bcotton (?:swab|tip|ball)\w*|\beye exam for glasses", I)
_FIELD = (r"\bfields?\b|\bvisual f\w{3,5}\b|\bfi\w{2,3} tests?\b|\bh?v[./ ]{0,2}f'?s?\b|\b[bg]vfs?\b|\bhvfas?\b|\bhfa ?\d|\bhfa (?:24|30|10|visual|sita)|\b\w*perim[ei]t\w*|\bhumph(?:re|e)y|\bhumphries|\bgoldmann v4e|\bgoldmann (?:field|kinetic)|\boctopus\b|\beasyfield|\bolleyes|\bradiusxr|\bcompass\b|\bmatrix\b|\btangent screen"
          r"|\bcampimet\w*|\b(?:10|24|30)-2c?\b|\besterman\b|\bfdt\b|\bsita\b|\bmds?:? (?:o[dsu],? )?[-+\u2212] ?\d|\bmds? (?:stable|worse|unchanged)|\bmean deviation|\bpsd\b|\bpattern deviation|\bvfi\b|\bgpa\b|\bght\b|\bdb/y|\barcuate\b|\b(?:sup|inf)\w*\.? arc\b|\bnasal (?:step|defect)|\b(?:infer|super)ior step|\baltitudinal|\bparacentral (?:defect|loss|ring|scot)"
          r"|\btunnel vision|\bcentral island|\bsplit fixation|\bscotoma|\bhemifield|\bhemianop\w*|\bthreshold\b|\bfunctional test|\bstructure and function|\btrend analysis")
_OCT = (r"(?-i:\bO\.?C\.?T\.?(?:A|S)?\b(?! \d))|\bsd-?oct\b|\boct\b(?= (?:mac|of|rnfl|nerve|optic|disc|o[dsu]\b|scan|test|done|normal|nl|stable|today|and|both|right|left))|\btomograph\w*(?! no ectasia)|\boptical coherence|\bscans?\b|\bcirrus\b|\bspectralis\b|\boptovue\b|\btriton\b|\bhrt\b|\bcubes?\b|\bswept ?-?source|\bmac map|\braster\b"
        r"|\b(?:retina\w*|macula\w*|plaquenil|elmiron|today'?s|photos and) imaging|\bimaging (?:normal|clean|stable|today|unchanged|of the (?:macula|retina))|\bnir\b|\bauto-? ?fl?u?or\w*|\bautoflu\w*|\bfaf\b|\b(?:mf)?erg\b|\belectroretino\w*")
_DRUG = r"(?:h[iy]dr\w*[- ]?c\w*q\w*|hcqs?|plaq\w*|quensyl|elm[ie]ron|pentosan|vigabat\w*|sabril)"
_TOXIC = (r"|\bscreening (?:done|neg|normal|exam|today)|\bretinal exam|\bhad (?:her|his|the) screening|\bmaculopa?th?\w*|\bretinopath\w*|\bbull.{0,2}s?.?eye|\bellipsoid|\bez\b|\bis/?os\b|\bphotoreceptor|\bparafove\w*|\bparacentral|\bflying saucer|\brpe\b|\bcmt\b|\bmacular thickness|\bpigment\w* (?:clump|chang)\w*|\bcentral 10|\bretina\w* toxic\w*|\bvep\b"
          rf"|\b{_DRUG}\b[^.;\n]{{0,60}}\b(?:check|exam|normal|nl|clear|clean|ok|neg|no |none|eval|monitor|screen|test|baseline|tox|effect|damage|yearly|annual|photos|imaging)\w*|\b(?:check|exam|eval|monitor|screen|test|baseline|tox|effect|damage|cleared|follow|pigment|no|maculas?|retina)\w*\b[^.;\n]{{0,60}}\b{_DRUG}\b")
_BACK = (r"\bdilat\w*|\bdfe\b|\bfund(?:us|ii?|osc\w*|uscop\w*|al)\b|\bret(?:in|n|e?ni)\w*|\brent?in\w*|\bret\.? |\bmacul\w*|\bfove\w*|(?-i:\bDR\b(?!\. ?[A-Z][a-z]))|\bno dr\b(?!\. ?[a-z])|\bb?kgd dr\b|\bbdr\b|\bnv[deig]\b|(?-i:\bNV\b)|\bnpdr\b|\bpdr\b|\bc?sd?me\b|\bc?i?dme\b|\bcme\b|\bcent(?:er|ral)[- ]involving|\bmydria\w*|\btropicamide"
         r"|\bpost(?:erior|\.)? (?:poles?|seg\w*|exam\w*)|\bopt(?:os|omap)\b|\bphotos?\b|\bphotograph\w*|\bultra-?wide\w*|\buwf\b|\b(?:90|78|20) ?d\b|\bvolk\b|\bsuperfield|\bophthalmoscop\w*|\bdirect scope|\bbio\b|\binternal exam|\bbacks? of the eyes?|\bm/v/p\b|\betdrs level|\bicdr\b|\bidx\b"
         r"|\bdiabetic (?:eye|change|exam|screen|eval|damage|swelling|ret|at|macul)\w*|\b(?:ocular|eye) (?:complication|exam|screen|disease|involve|finding|manifest)\w*|\bvitrect\w*|\bvitreous h\w*|\bvh\b|\bprp\b|\bpan-?retinal|\b(?:focal|grid|diabetic|retinal?) laser|\bphotocoag\w*|\btrd\b|\btractional|\bppv\b|\birma\b|\bcws\b"
         r"|\b(?:the|flat|clear|normal|retinal) periphery|\bvascular arcades?|\bdiscs? and vessels?|\bvenous beading|\bmicroaneurysm\w*|\bmas\b|\bh[ae]?emes?\b|\bh[ae]?emorr?hages?\b|\bexud\w*|\bcotton|\bneovascular\w*|\bfluorescein angio\w*|\biv?fa\b|(?-i:\bFA\b)|\beylea|\bvabysmo|\bavastin|\blucentis|\bfaricimab|\baflibercept"
         r"|\b(?:diab\w*|dm ?2?|iddm|niddm|t2dm)\b[^.;\n]{0,40}\b(?:last seen|seen (?:at|by|in)|exam\w*|check\w*|neg\w*|eyes?|ocular|at dr)\b|\b(?:last seen|seen (?:at|by|in)|sees|exam\w*|check\w*|eyes?|signs of|neg for)\b[^.;\n]{0,40}\bdiab\w*|\beyes? (?:exam|check)\w*|" + _OCT)

_QUINE = re.compile(r"\bh[iy]dr\w*[- ]?c\w*q\w*|\bchlor?o?quin(?:e|in)?\b|\bplaq\w*n[aei]l+\b|\bsovuna\b|\bhcqs?\b|\baralen\b|\bquensyl\b|\bquineprox\b", I)
_W = lambda *x: re.compile("|".join(x), I)      # noqa: E731
# drug: (its name on the list, how the tests are called, their kinds, words that may speak of one)
DRUGS = [(_QUINE, "OCT of the macula or visual field", {"oct_macula", "visual_field"}, _W(_FIELD, _OCT + _TOXIC)),
         (re.compile(r"\bpentosan\b|\belm[ie]ron\b", I), "OCT of the macula or photo of the retina", {"oct_macula", "fundus_photo"}, _W(_BACK + _TOXIC)),
         (re.compile(r"\bvigabat\w*|\bsabril\b|\bvigadrone\b|\bvigafyde\b|\bvigpoder\b", I), "visual field", {"visual_field"}, _W(_FIELD, _OCT + _TOXIC))]
_GLAUCOMA = re.compile(r"H40\.[1-689]|H42\.")
_DIABETES = re.compile(r"E(?:08|09|10|11|13)\.")
_PAST = re.compile(r"\bnever\b|\bstopped\b|\bdiscontinued\b|\ballerg|\bformer|\bpast\b|\bh/?o\b|\bno longer\b", I)      # "Plaquenil (stopped 2021)" typed as a line of the list
_SOONER = re.compile(r"\btamoxifen\b|\bsoltamox\b", I)
_KIDNEY = re.compile(r"\b(?:chronic kidney disease|ckd|esrd|end[- ]stage (?:renal|kidney) disease|dialysis|kidney failure|renal failure)\b", I)
# a problem typed without a code counts only when every word of it is known here ("glaucoma suspect", "? diabetes", "mother had glaucoma" are none)
_EVERY = "x yr yrs year years since on w o drops insulin oral meds diet complications no ckd neuropathy due to neuropathic last right left both eye eyes od os ou bilateral mild moderate severe early advanced end stage indeterminate unspecified controlled uncontrolled stable chronic with without and in of".split()
_NAMES = {"glaucoma": (re.compile(r"\bglaucoma\b|\b(?:[pcsj]?oag|[pc]*acg|nvg|pdg|[nl]tg|pxf?g)\b", I), {*_EVERY, *"glaucoma poag coag oag soag joag cacg acg nvg pdg ntg ltg pacg pxg pxfg steroid induced tunnel vision latanoprost trab s p primary secondary open angle closure low normal tension pressure pigmentary pseudoexfoliation pseudoexfoliative exfoliation neovascular uveitic juvenile".split()}),
          "diabetes": (re.compile(r"\bdiabet(?:es|ic)\b|\bdm ?(?:1|2|i|ii)?\b|\bt[12] ?dm\b|\bbdr\b|\bn?iddm\b|\baodm\b|\blada\b|\bn?pdr\b", I), {*_EVERY, *"t1 t2 bdr dr dme background controlled adult onset aodm lada a1c hba1c since diabetes diabetic mellitus type 1 2 i ii dm dm1 dm2 t1dm t2dm niddm iddm npdr pdr insulin dependent nonproliferative proliferative retinopathy macular edema complication complications ocular ophthalmic".split()})}
ON_FILE = "Stored scans, exams and billed tests here"
_HARDLY = re.compile(r"\W*(?:cf|counting|hm|hand|lp|light|nlp|no light)", I)


def is_a(disease: str, p: dict) -> bool:
    if p["code"]:
        code = p["code"].upper().replace(".", "")
        return bool((_GLAUCOMA if disease == "glaucoma" else _DIABETES).match(f"{code[:3]}.{code[3:]}"))
    text = re.sub(r"\bnon[- ](?=prolif)", "non", re.sub(r"\bnon[- ]?(?=insulin)", "", (p["description"] or "").lower()))
    name, known = _NAMES[disease]
    return bool(name.search(text)) and "?" not in text and not re.search(r"\bdm (?:edema|folds?|tear)", text) and all(w in known or w.isdigit() for w in re.findall(r"[a-z0-9]+", text)) and not re.search(r"\b(?:without|no|w/?o)\W+(?:\w+\W+){0,2}(?:glaucoma|diabet\w*|dm)\b|\bno\b(?! (?:dr|dme|(?:diabetic )?retinopathy|complications?)\b)", text)


def _on(day: dt.date) -> str:
    return f"{day:%b} {day.day}, {day.year}"


def _values(x) -> list[str]:
    """Every word of a signed note, without the billing texts (the name of a diagnosis is no examination)."""
    if isinstance(x, dict):
        return [v for k, y in x.items() if k not in ("transcript", "billing", "billing_codes", "changed_from_draft", "coding_version") for v in _values(y)]
    return [v for y in x for v in _values(y)] if isinstance(x, list) else [x] if isinstance(x, str) else []


def entry(on: dt.date, words: str = "", kinds=(), anything: bool = False, dated: bool = True) -> dict:
    """Something on file: its day (of a scan without one: the day it was filed), the tests that it surely is, its words, and whether it may be any test (another doctor's report)."""
    return {"on": on, "words": _NOTHING.sub(" ", words), "kinds": set(kinds), "anything": anything, "dated": dated}


def _line(what: str, test: str, last: dict | None, said: dt.date | None) -> dict:
    held = f"{ON_FILE}: {test}, the last {'of' if last['dated'] else 'without a date, filed'} {_on(last['on'])}" if last else f"{ON_FILE}: no {test}"
    return {"kind": "watch", "eye": None, "quote": None, "text": f"{what}. {held}" + (f"; an entry of {_on(said)} may speak of one" if said and (not last or said > last["on"]) else "")}


def lines(today: dt.date, meds, problems, entries, blind: bool = False) -> list[dict]:
    """meds: {"name", "since"}, active; problems: {"code", "description", "since"}, active; entries: see entry(), what is open or being done counts as today's."""
    def on_file(kinds, near, words):
        return max((x for x in entries if x["kinds"] & kinds), key=lambda x: x["on"], default=None), max((x["on"] for x in entries if x["anything"] or x["kinds"] & near or words.search(x["words"])), default=None)

    def late(last, said):
        newest = max(filter(None, (last and last["on"], said)), default=None)
        return not newest or (today - newest).days > LATE

    out = []
    for rx, test, kinds, words in DRUGS:
        m = min((m for m in meds if rx.search(m["name"]) and not _PAST.search(m["name"])), key=lambda m: m["since"], default=None)
        if not m:
            continue
        last, said = on_file(kinds, {"treated"} if "fundus_photo" in kinds else set(), words)
        report = any(x["anything"] for x in entries)      # a first examination that is only planned or spoken of is none
        too = next((n for n, yes in (("kidney disease", any((p["code"] or "").startswith(("N18", "Z99.2")) or not p["code"] and _KIDNEY.fullmatch((p["description"] or "").strip()) for p in problems)),
                                     ("tamoxifen", any(_SOONER.search(x["name"]) for x in meds))) if yes), None) if rx is _QUINE else None
        days = (today - m["since"]).days
        if days >= (FIVE if rx is _QUINE and (last or report) and not too else FIRST) and late(last, said):
            out.append(_line(f"{m['name']} on the medication list at least since {_on(m['since'])}" + (f", {too} on file too" if too else ""), test, last, said))
    for name, test, kinds, near, words in (("Glaucoma", "visual field", {"visual_field"}, set(), _W(_FIELD)), ("Diabetes", "exam or photo of the retina", {"fundus_photo", "retina"}, {"oct_macula", "treated"}, _W(_BACK))):
        since = min((p["since"] for p in problems if is_a(name.lower(), p)), default=None)
        if not since or name == "Glaucoma" and blind:
            continue
        last, said = on_file(kinds, near, words)
        if (today - since).days >= FIRST and late(last, said):
            out.append(_line(f"{name} on the problem list at least since {_on(since)}", test, last, said))
    return out


def _of_a_visit(on: dt.date, findings: dict, reason: str | None, origin: dict | None = None) -> dict:
    """The boxes of one visit. A box of the retina that says something was seen is an exam; one that only says it was not seen, the vitreous, and drops only may be. The technician's box of the fields is the
    confrontation test, unless its words are those of a machine."""
    boxes = [v for b in BEHIND for v in (findings.get(f"{b}_od"), findings.get(f"{b}_os")) if v]
    fields = [f"visual field: {v}" for f in ("visual_fields_od", "visual_fields_os") if (v := findings.get(f)) and (_MACHINE.search(v) or (origin or {}).get(f, {}).get("source") in ("dictation", "physician") and not _CONFRONT.search(v))]
    behind = boxes or findings.get("vitreous_od") or findings.get("vitreous_os") or findings.get("dilation_time")
    return entry(on, "\n".join([reason or "", *fields, *(["dilated"] if behind else [])]), ["retina"] if any(set(re.findall(r"[a-z0-9]+", v.lower())) - _UNSEEN for v in boxes) else [])


def of(conn, e, today: dt.date) -> list[dict]:
    p = {"p": e["patient_id"], "e": e["encounter_id"]}
    # since when: a line that replaced another one (new frequency, new stage) goes on from it; one that was stopped and begun again does not
    chain = ("WITH RECURSIVE c AS (SELECT x.{key} AS id, x.{key} AS head, x.recorded_at FROM {t} x WHERE x.patient_id = %(p)s AND x.status = 'active' UNION SELECT y.{key}, c.head, y.recorded_at FROM {t} y JOIN c ON y.replaced_by = c.id WHERE y.patient_id = %(p)s) "
             "SELECT x.*, (SELECT min(recorded_at)::date FROM c WHERE c.head = x.{key}) AS since FROM {t} x WHERE x.patient_id = %(p)s AND x.status = 'active'")
    meds, problems = (audit.read(conn, t, conn.execute(chain.format(key=k, t=t), p).fetchall(), k) for t, k in (("medications", "med_id"), ("problems", "problem_id")))
    if not any(d[0].search(m["name"]) for d in DRUGS for m in meds) and not any(is_a(d, x) for d in _NAMES for x in problems):
        return []
    entries = []
    for s in audit.read(conn, "imaging_studies", conn.execute(
            "SELECT s.study_id, s.kind, s.description, s.interpretation, coalesce(s.study_local::date, s.study_at::date) AS on, coalesce(v.date_of_service, s.created_at::date) AS filed, "
            "EXISTS (SELECT 1 FROM imaging_instances i WHERE i.study_id = s.study_id AND i.status = 'stored') AS stored FROM imaging_studies s LEFT JOIN encounters v ON v.encounter_id = s.encounter_id WHERE s.patient_id = %(p)s", p).fetchall(), "study_id"):
        sure = s["stored"] and s["kind"] != "outside_report"
        entries.append(entry(s["on"] or s["filed"], f"{s['description'] or ''}\n{s['interpretation'] or ''}" + ("" if sure else f"\n{s['kind'].replace('_', ' ')}"), [s["kind"]] if sure else [], s["kind"] == "outside_report", bool(s["on"])))
    notes = audit.read(conn, "notes", conn.execute("SELECT n.note_id, n.encounter_id, n.kind, n.content, n.transcript, n.created_at::date AS written, v.date_of_service AS on FROM notes n JOIN encounters v ON v.encounter_id = n.encounter_id WHERE v.patient_id = %(p)s "
                                                   "AND v.encounter_id <> %(e)s AND v.status IN ('signed', 'billed') AND n.kind IN ('signed', 'amendment') ORDER BY n.version", p).fetchall(), "note_id")
    billed = {}      # an amendment that names codes names all of them
    for n in notes:
        c = n["content"]
        bill = c.get("billing") or {}
        codes = c.get("billing_codes") or [x.get("code") or "" for x in (bill.get("procedures") or []) + (bill.get("diagnostics") or [])]
        if n["kind"] == "signed" or c.get("billing_codes"):
            billed[n["encounter_id"]] = (n["on"], [str(x)[:5] for x in codes])
        found = c.get("findings") or {}
        rest = [v for k, v in found.items() if not k.startswith("visual_fields") and k.rsplit("_", 1)[0] not in (*BEHIND, "vitreous")]
        entries.append(entry(n["written"] if n["kind"] == "amendment" else n["on"], "\n".join([n["transcript"] or "", *_values({k: v for k, v in c.items() if k not in ("findings", "provenance")}), *_values(rest)])))
        if n["kind"] == "signed":
            entries.append(_of_a_visit(n["on"], found, None, c.get("provenance")))
    # a code that was taken off the bill later is no billed test any more
    live = {c["encounter_id"]: {x["code"][:5] for x in c["cpt_codes"]} for c in audit.read(conn, "billing_claims", conn.execute(
        "SELECT c.claim_id, c.encounter_id, c.cpt_codes FROM billing_claims c JOIN encounters v ON v.encounter_id = c.encounter_id WHERE v.patient_id = %(p)s AND c.superseded_at IS NULL", p).fetchall(), "claim_id")}
    for eid, (on, codes) in billed.items():
        for x in filter(CODES.get, codes):
            entries.append(entry(on, kinds=[CODES[x]]) if x in live.get(eid, codes) else entry(on, CODES[x].replace("_", " ")))
    for t in audit.read(conn, "treatments", conn.execute("SELECT treatment_id, name, note, coalesce(done_on, recorded_at::date) AS on FROM treatments WHERE patient_id = %(p)s AND removed_at IS NULL", p).fetchall(), "treatment_id"):
        entries.append(entry(t["on"], f"{t['name']}\n{t['note'] or ''}"))
    for t in audit.read(conn, "appointments", conn.execute("SELECT appointment_id, reason, starts_at::date AS on FROM appointments WHERE patient_id = %(p)s AND reason IS NOT NULL AND status IN ('scheduled', 'checked-in')", p).fetchall(), "appointment_id"):
        entries.append(entry(t["on"], t["reason"]))
    seen = None
    for v in audit.read(conn, "encounters", conn.execute("SELECT f.*, v.encounter_id, v.date_of_service AS on, v.chief_complaint, v.status, n.words FROM encounters v LEFT JOIN clinical_findings f ON f.encounter_id = v.encounter_id "
                                                         "LEFT JOIN LATERAL (SELECT string_agg(transcript, E'\\n') AS words FROM notes n WHERE n.encounter_id = v.encounter_id AND n.kind = 'ai_draft' AND v.status NOT IN ('signed', 'billed')) n ON true "
                                                         "WHERE v.patient_id = %(p)s AND v.status <> 'cancelled' ORDER BY v.date_of_service DESC", p).fetchall(), "encounter_id"):
        entries.append(_of_a_visit(v["on"], {k: x for k, x in v.items() if k == "dilation_time" or v["status"] not in ("signed", "billed")}, f"{v['chief_complaint'] or ''}\n{v['words'] or ''}"))
        eyes = [[x for x in (v[f"va_sc_{s}"], v[f"va_cc_{s}"]) if x] for s in ("od", "os")]
        seen = seen or (eyes if any(eyes) else None)
    for t in audit.read(conn, "tasks", conn.execute("SELECT task_id, title, detail, resolution, status, done_at::date AS done, created_at::date AS made FROM tasks WHERE patient_id = %(p)s", p).fetchall(), "task_id"):
        entries.append(entry(today if t["status"] == "open" else t["done"] or t["made"], "\n".join(filter(None, (t["title"], t["detail"], t["resolution"])))))
    return lines(today, meds, problems, entries, blind=bool(seen) and all(x and all(_HARDLY.match(v) for v in x) for x in seen))
