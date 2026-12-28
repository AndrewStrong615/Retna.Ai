"""The part of a dictated sentence that is about ONE thing, and what a press may file from it.

coverage.py finds what the note lost and quotes the whole sentence. Speech often has commas where a full stop belongs, so that sentence can
be the whole visit. parts() cuts out the item's own words (for the plan, an order's title, the follow-up) with the eye that stands in them.
prescriptions() reads a dictated drug as a line for the medication list: name, eye, directions.

Rules:
- Nothing here files anything. The screen offers the line on a button that shows it in full, beside "Plan text only", and neither is
  highlighted: text cannot prove that an instruction stood (four review rounds, see CLAUDE.md).
- A line is offered only when EVERY word around the drug is known and harmless: the rest of its sentence and all that is said after it (_plain).
  The first version listed the bad wordings instead ("disregard that", "too expensive", "after she sees her cardiologist"); a reviewer walked past
  that list 60 times. To allow a wording add WORDS to _KNOWN, never relax the rule. Unsure means no line, or a line without an eye.
- The words are the physician's own, one unbroken piece; only the eye is moved to its own field. Nothing is interpreted.
"""
from __future__ import annotations

import datetime as dt
import re
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

from . import drug_labels, scribe_review as sr
from .ambient import lexicon as L

I = re.I
# Drugs the ambient lexicon does not know, and combinations that are one drug (they come first: "dorzolamide timolol" is no timolol).
COMBINED = [("dorzolamide-timolol", r"dorzolamide(?: and |[-/ ]+)timolol"), ("brimonidine-timolol", r"brimonidine(?: and |[-/ ]+)timolol"),
            ("brinzolamide-brimonidine", r"brinzolamide(?: and |[-/ ]+)brimonidine|simbrinza"), ("netarsudil-latanoprost", r"netarsudil(?: and |[-/ ]+)latanoprost|rocklatan"),
            ("tobramycin-dexamethasone", r"tobramycin(?: and |[-/ ]+)dexamethasone"), ("polymyxin-trimethoprim", r"polymyxin(?: b)?(?: and |[-/ ]+)trimethoprim|trimethoprim(?: and |[-/ ]+)polymyxin(?: b)?")]
MORE = [("cyclopentolate", r"cyclopentolate|cyclogyl"), ("homatropine", r"homatropine"), ("acetazolamide", r"acetazolamide|diamox"), ("methazolamide", r"methazolamide|neptazane"),
        ("brinzolamide", r"brinzolamide|azopt"), ("tafluprost", r"tafluprost|zioptan"), ("pilocarpine", r"pilocarpine|vuity"), ("gatifloxacin", r"gatifloxacin|zymaxid|zymar"),
        ("besifloxacin", r"besifloxacin|besivance"), ("ciprofloxacin", r"ciprofloxacin|ciloxan"), ("levofloxacin", r"levofloxacin"), ("tobramycin", r"tobramycin|tobrex"),
        ("vancomycin", r"vancomycin"), ("azithromycin", r"azithromycin|azasite"), ("natamycin", r"natamycin"), ("valacyclovir", r"valacyclovir|valtrex"),
        ("acyclovir", r"acyclovir"), ("ganciclovir", r"ganciclovir|zirgan"), ("trifluridine", r"trifluridine|viroptic"), ("dexamethasone", r"dexamethasone|maxidex"),
        ("fluorometholone", r"fluorometholone|flarex|fml"), ("bacitracin", r"bacitracin"), ("neomycin-polymyxin-dexamethasone", r"maxitrol"), ("diclofenac", r"diclofenac"), ("nepafenac", r"nevanac"), ("bromfenac", r"prolensa|bromsite"),
        ("latanoprostene bunod", r"latanoprostene(?: bunod)?|vyzulta"), ("perfluorohexyloctane", r"perfluorohexyloctane|miebo"), ("lotilaner", r"lotilaner|xdemvy"), ("cenegermin", r"cenegermin|oxervate"),
        ("varenicline nasal spray", r"tyrvaya|varenicline"), ("cyclosporine", r"verkazia|vevye"), ("hypertonic saline", r"muro(?:[- ]?128)?|hypertonic saline|sodium chloride (?:5|five|hypertonicity)|nacl 5"), ("trimethoprim-sulfamethoxazole", r"bactrim|septra|sulfamethoxazole[-/ ]+trimethoprim|trimethoprim[-/ ]+sulfamethoxazole|smx[-/ ]+tmp|tmp[-/ ]+smx"),
        ("amoxicillin-clavulanate", r"augmentin|amoxicillin(?: and |[-/ ]+)clavulan\w+"), ("cephalexin", r"cephalexin|keflex"), ("famciclovir", r"famciclovir|famvir"), ("indomethacin", r"indomethacin"), ("tacrolimus", r"tacrolimus|protopic"),
        ("clindamycin", r"clindamycin"), ("PHMB", r"phmb|polyhexamethylene biguanide"), ("chlorhexidine", r"chlorhexidine"), ("voriconazole", r"voriconazole"), ("amphotericin", r"amphotericin(?: b)?"), ("scopolamine", r"scopolamine"),
        ("artificial tears", r"(?:preservative[- ]free|pf) (?:artificial )?tears|pfats?|carboxymethylcellulose|refresh|systane"), ("serum tears", r"(?:autologous )?serum tears|autologous serum"), ("mycophenolate", r"mycophenolate|cellcept"), ("oxymetazoline", r"upneeq")]
_NEO = r"neomycin(?:,? and |[-/, ]+)polymyxin(?: b)?(?:,? and |[-/, ]+)"
COMBINED += [("artificial tears", r"refresh(?: (?:optive|celluvisc|relieva|liquigel|tears|plus|digital|advanced|mega[- ]?3)\b)+|systane(?: (?:ultra|complete|balance|hydration)\b)+"),
             ("neomycin-polymyxin-dexamethasone", _NEO + "dexamethasone"), ("loteprednol-tobramycin", r"loteprednol[-/]tobramycin|zylet"), ("sulfacetamide-prednisolone acetate", r"sulfacetamide[-/]prednisolone|blephamide"), ("gentamicin-prednisolone acetate", r"pred[- ]g"), ("prednisolone acetate-moxifloxacin", r"pred[-/ ]moxi(?:[-/ ]brom\w*)?"),
             ("neomycin-polymyxin-hydrocortisone", r"cortisporin|" + _NEO + "hydrocortisone"), ("neomycin-polymyxin-bacitracin", r"neosporin|triple antibiotic|" + _NEO + "bacitracin"), ("polymyxin-bacitracin", r"polysporin|(?:polymyxin(?: b)?(?: and |[-/ ]+)bacitracin|bacitracin(?: and |[-/ ]+)polymyxin)(?: b)?"), ("latanoprost-timolol", r"xalacom")]
# Used on the patient here, not prescribed: only a schedule of its own ("twice a day") makes one of them a drug to take.
_HERE = frozenset("""tropicamide phenylephrine mydfrin mydriacyl altafrin hydroxyamphetamine paremyd fluorescein fluress indocyanine povidone iodine betadine benoxinate proparacaine alcaine tetracaine lidocaine akten bupivacaine marcaine chloroprocaine iheezo
    verteporfin visudyne mitomycin triamcinolone kenalog triesence xipere aflibercept eylea ranibizumab lucentis bevacizumab avastin faricimab vabysmo brolucizumab beovu pegcetacoplan syfovre avacincaptad izervay ozurdex iluvien yutiq retisert
    susvimo durysta idose dextenza dexycu omidria byooviz cimerli pavblu glycerin""".split())


def _of_the_labels() -> list[tuple[str, str]]:
    """Every other name of the drug check's table (drug_labels.py), so that a drug it knows is never unknown here. Without the drugs of _HERE, and without names that are ordinary words or too short to be sure."""
    # "Lumify" is no glaucoma drop, "bleph" is also a blepharoplasty, "soothe" a verb; an ointment for the night is not the tears of the day
    have, out = re.compile("|".join(p for _, p in [*COMBINED, *MORE]) + "|" + L.ANY_MED.pattern, I), []
    for row in drug_labels.DRUGS.strip().splitlines():
        names = [x.strip() for x in ",".join(row.split("|")[:2]).split(",")]
        new = [x for x in names if len(x) > 3 and x not in ("gent", "mino", "clear eyes", "lumify", "bleph", "opcon", "naphcon") and not _HERE & set(x.split()) and not have.fullmatch(x)]
        if new and not _HERE & set(names[0].split()) and "implant" not in names[0]:
            out.append((names[0], "|".join(x.replace(" ", "[- ]?") for x in new)))
    return out


MORE = [("lubricating ointment", r"lacri[- ]?lube|puralube|refresh p\.?m\.?|(?:refresh|systane|genteal|soothe)(?: \w+)? (?:ointment|night ?time)"), *MORE, ("lumify", r"lumify"), ("naphazoline", r"(?:naphcon|opcon)(?:[- ]a\b)?"), *_of_the_labels(),
        ("artificial tears", r"genteal|soothe (?:xp|drops|tears)|theratears|optive|retaine|ivizia|hylo|lacrisert|celluvisc|blink tears")]
# "Systane Ultra", "Retaine MGD": the rest of a product's name, no drug of its own
_VARIANT = frozenset("ultra relieva mgd iodide comod complete balance hydration nighttime digital plus advanced optive mega repair fortified forte xp gfs xe hd pf max".split())
MORE_RE = [(n, re.compile(rf"\b(?:{p})\b", I)) for n, p in MORE]
# the same names without \b and in small letters: three times as fast over a whole dictation, so directions.py asks these first whether a name can be there at all
MAYBE = {rx.pattern: re.compile(p) for (_, rx), (_, p) in zip([*L.MED_RE, *MORE_RE], [*L.MEDS, *MORE])}
_ALL = [(n, re.compile(rf"\b(?:{p})\b", I)) for n, p in COMBINED] + list(L.MED_RE) + MORE_RE
_ANY = re.compile("|".join(rx.pattern for _, rx in _ALL), I)
_ORAL = re.compile(r"\b(?:(?:mg|milligrams?)(?!\s?(?:/|per\b))|grams?|tablets?|capsules?|pills?|oral(?:ly)?|by mouth|po|vitamins?|areds|preservision|ocuvite|doxycycline|prednisone|metformin|insulin|tamsulosin|flomax|hydroxychloroquine|"
                   r"plaquenil|fish oil|omega[- ]?3|acetazolamide|diamox|methazolamide|neptazane|valacyclovir|valtrex|acyclovir|famciclovir|famvir|bactrim|septra|augmentin|cephalexin|keflex|indomethacin|clindamycin|mycophenolate|cellcept)\b", I)

_STRENGTH = r"(?:(?:one|two|half|a quarter|point five|point two five) percent\b|\d*\.?\d+\s?(?:%|percent\b|(?:mg|milligrams?)(?:\s?/\s?|\s+per\s+)(?:ml|cc|millilit\w+)\b|mg\b|milligrams?\b|mcg\b|grams?\b|units?\b))"
_HEAD = re.compile(rf"(?:(?:{_STRENGTH}(?: of)?|preservative[- ]free|fortified|topical|oral|generic)\s+)+$", I)
_FORM = re.compile(rf"(?:\s+(?:gel[- ]?forming solution|acetate|maleate|hydrochloride|hcl|sulfate|etabonate|besylate|emulsion|ophthalmic|ointment|gel|suspension|solution|tablets?|capsules?|vitamins?|preservative[- ]free|forte|gel[- ]?forming solution|p(?= 0?\.1)|xe\b|sm\b|{_STRENGTH}))+(?:,\s*{_STRENGTH})?|,\s*{_STRENGTH}", I)
_DROPS = re.compile(r"\s+(?:eye ?)?drops?\b", I)
_LINK = re.compile(r"\s*(?:,\s*(?:and|plus)|and|plus|&|\+|/|,)\s*(?:(?:the|her|his|your|also|fortified|oral|topical)\s+)*", I)

# Every word directions are made of. The first word that is none of these ends them, or makes the reading unsure.
_DIR = set("""a an the one two three four five six seven eight nine ten eleven twelve fifteen twenty thirty forty half once twice time times per each every other day days daily week weeks weekly month months
    hour hours hourly minute minutes night nights nightly morning mornings evening evenings noon bedtime bed breakfast dinner lunch meals food am pm a.m p.m bid tid qid qd qod qhs prn q hs gtt in into to at on for of
    around clock while awake then after that before until with by mouth orally od os ou right left both eye eyes eyelid eyelids lid lids lashes lash affected operated operative drop drops tablet tablets
    capsule capsules pill pills mg ml percent milligram milligrams gram as needed necessary total next first last starting today tonight tomorrow now and thin ribbon strip inch apart course long
    maintenance indefinitely straight thrice maximum up additional more another same""".split())
_STEP = {"taper", "decrease", "reduce", "increase", "cut", "go", "drop", "wean", "tapering", "off", "down"}
# From here on the sentence is about something else.
_NEW = re.compile(r"(?:assessment|impression|plan|return\w*|follow\w*|rtc|see (?:me|her|him|them|you|us|back)|come|back in|re-?check\w*|check\w*|repeat|refer\w*|send|order\w*|schedule\w*|obtain|get|call|labs?|blood|hla|"
                  r"a1c|mri|ct|oct|hvf|visual|fields?|fundus|photos?|angiogra\w*|cultures?|biometry|gonioscopy|topography|pachymetry|b-?scan|laser|slt|yag|prp|inject\w*|surgery|patient|pt|she|he|they|we|we'll|i|i'll|you|"
                  r"discuss\w*|counsel\w*|educat\w*|warm|cool|cold|lid (?:scrubs?|hygiene|massage)|scrubs?|compress\w*|amsler|shields?|glasses|sunglasses|contacts?|start\w*|begin|continue|resume|restart|add|stop|discontinue|"
                  r"hold|switch|change|use|take|keep|monitor|observe|avoid|letter|message|next (?:visit|appointment)|appointment|visit|pressure|iop|vision|va|exam|dilat\w*|punctal|plugs?|warning|precautions?|chest|x-?ray|"
                  r"cornea\w*|conj\w*|lens|macula\w*|retina\w*|disc|nerve|iris|vitreous|anterior|chamber|periphery|vessels?|pupils?)\b", I)
# beside a schedule these say that it is no instruction, that it depends on something, or that it was changed while speaking
_DOUBT = re.compile(r"\b(?:if|unless|but|not|no|never|only|except|instead|rather|or|\w+n'?t|cannot|when|whether|stop\w*|quit|hold|held|holding|off|is|are|was|were|has|have|had|does|did|been|works?|working|helps?|helped|help|caus\w+|"
                    r"burn\w*|sting\w*|dr|doctor|refus\w*|declin\w*|allerg\w*|sorry|actually|correction|wait|oops|scratch|mean|meant|versus|vs|could|would|might|may|consider|already|currently|still|"
                    r"forgets?|forgot|miss\w*|ran|tolerat\w*|compliant|adherent|said|says|told|wants?|asked|asks|previously|prior|since|ago|yesterday|until (?:last|yesterday)|last (?:week|month|year|visit))\b", I)
_VERB = re.compile(r"\b(?P<verb>start(?:ing)?|begin(?:ning)?|prescrib(?:e|ing)|continu(?:e|ing)|resum(?:e|ing)|restart(?:ing)?|add(?:ing)?|keep(?:ing)?(?: (?:on|up|using|taking))?|use|using|take|stay(?:ing)? on|refill|renew|"
                   r"(?:give|put) (?:her|him|them|you|the patient)(?: on)?|increase|decrease|reduce|cut(?: (?:down|back)(?: on)?)?|taper(?: down)?|switch(?:ing)?(?: (?:her|him|them|you|over|back))* to|chang(?:e|ing)(?: (?:her|him|them|you|over))* to|"
                   r"go (?:back )?(?:with|on|to)|try|rx)\W+(?:(?:the|a|an|some|her|his|their|your|on|with|using|taking|oral|topical|new|same|also)\W+)*$", I)
_CHANGES = re.compile(r"^(?:increase|decrease|reduce|cut|taper)", I)
_STAYS = re.compile(r"^(?:continu|keep|stay)", I)
_EYE = r"(?:o[dsu]|(?:the |her |his |your )?(?:right|left)(?: eye)?|(?:the )?both(?: eyes)?|each eye)"
_EYE_WORDS = re.compile(rf"\s*,?\s*\b(?:(?:in|into|to|for|on|of) )?{_EYE}\b", I)
_LEAD_EYE = re.compile(rf"^\W*(?:(?:the )?plan\W+)?(?:(?:and|then|also)\W+)?(?:(?:in|for|to) )?(?P<eye>{_EYE})\W+(?=\w)", I)
_EYE_FIRST = re.compile(rf"\W*(?:(?:start|for|in|to|the|and|then|also)\W+)*{_EYE}\b(?!\W+(?:cornea|macula|lens|pressure|vision|iop))", I)
_BARE = re.compile(r"^\W*(?:(?:(?:the )?plan|and|then|also|plus|with|treat(?:ment)?(?: with)?|new|today|now|rx|okay|ok|so)\W+)*$", I)
# ... and before the verb: who does it, now. "In two weeks start", "retina will start" and "tell her daughter to use" are no instruction for today.
_WE = re.compile(r"\W*(?:(?:(?:the )?plan(?: is)?|and|then|also|so|now|today|please|we|i|we'll|i'll|we're|i'm|will|am|are|going|to|let's|go|ahead|let us|recommend|her|him|you|the patient|ok|okay)\W+)*", I)
def physician(text: str) -> str:
    from . import coverage            # here, not at the top: coverage reads this module's drug list
    return coverage.physician_words(text)


@lru_cache(256)
def _drugs(sent: str) -> tuple[tuple[int, int, str], ...]:
    """Every drug named in these words, a combination as one, in order: (start, end, name)."""
    out: list = []
    for n, rx in _ALL if _ANY.search(sent) else ():
        out += [(m.start(), m.end(), n) for m in rx.finditer(sent) if not any(a < m.end() and m.start() < b for a, b, _ in out)]
    return tuple(sorted(out))


# ---------- a name that is on no list ----------
# No list of drugs is ever complete ("Flubbox twice a day right eye", a new brand, a misheard one). A word that means nothing else here and stands where a drug stands is one: with
# directions of its own, with a drug form or strength, or behind "start", "try", "samples of" with an eye. It only ever brings a question, a line in the signing window or the form to
# check, never a line one press files: prescription() reads _drugs(), which knows the listed names alone.
OFTEN = re.compile(sr.FREQ.pattern.replace("(?P<", "(?P<x").replace("(?P=", "(?P=x") + r"|\b\d ?x ?(?:/ ?|a |per )?(?:day|daily|d)\b|\bq ?\d+(?: ?- ?\d+)? ?h(?:rs?|ours?)?\b|\bq[ap]m\b|\bqod\b|\bq\.h\.s\b|\bevery other (?:day|night)\b|\b(?:at|every|each|in the) (?:night|morning|evening)s?\b|\b(?:five|six|eight|5|6|8) times\b|\bon weekends\b|\bevery (?:\w+ )?minutes?\b|\bmax(?:imum)? once\b", I)
_AS = re.compile(rf"(?:\W*\b(?:samples?|bottles?|(?:eye )?(?:drops?|gtts?)|ointment|gel|cream|spray|syrup|solution|suspension|emulsion|tablets?|tabs?|capsules|caps|pills?)\b|\s*{_STRENGTH})", I)
_BY_IT = _DIR | set("samples sample given dispensed provided sent called ordered pharmacy vial vials preservative free directed as today tonight over counter otc prescription generic solution suspension ointment gel cream spray emulsion only alone starting started ophthalmic one's instill apply use syrup sig ung gtt gtts 1gtt 2gtt ophth soln if".split()) - {"if"}
# typed or said without a stop: here the next instruction begins, not the rest of a name
_NEXT_LINE = frozenset("discontinue stop start restart continue add use switch change return refer consider hold decrease increase taper then plan assessment see call and or with".split())
_BEGIN = re.compile(r"\b(?:(?:re)?start(?:ed|ing)?|begin|resume|prescrib(?:e|ed|ing)|prescription for|script for|rx(?: for)?|treat(?:ed)? with|try|cover with|replace \w+ with|trial of|samples? of|(?:put|get|have|keep) (?:her|him|them|the patient|patient) (?:back )?on|give (?:her|him|them|the patient)|start(?:ed|ing)? (?:her|him|them|the patient) on|(?:switch|chang)(?:e|ed|ing)?(?: (?:\w+ ){0,3}?)?to|refill|renew|add|use|apply)\W+"
                    r"(?:(?:a|an|the|some|her|his|their|on|with|using|trial|samples?|bottle|course|of|new|topical|oral|generic|one|drops?)\W+)*$", I)
NO_BOTTLE = re.compile(r"\b(?:iv|intravenous\w*|intramuscular\w*|infus\w+|paperwork|authori[sz]ation|injected)\b", I)      # given by somebody else or not yet: plan_lines.py asks who is told
_AT_HOME = re.compile(rf"\W*(?:(?:over the counter|or \w+|by mouth)\W+)*(?:as needed|prn|if needed|for (?:the |any )?(?:pain|discomfort|headaches?|fever))\b(?!.*(?:{_STRENGTH}))", I)      # "Tylenol as needed for pain" is advice
# neither drug nor eye word, but said with a schedule all the same
_NO_NAME = set("""rinse rinses irrigate flush lather gargle walk walks walking meditate meditation relaxation nap naps mask masks goggles steam humidify vaporizer foam mitt washcloth cloth detergent soap hypoallergenic moisturizer lotion sunblock hats visor cap ointments
    routine log logs diary app alarm reminder reminders pencil push-ups pushups convergence exercises vergence patched occlusion filter bangerter penalization monovision readers prescribed tolerating compliant compliance adherence dosing dose frequency schedule regimen tape sequels mcg micrograms kilogram percent nkda qam qhs cvs env ung ophth soln vials multidose nostril nostrils
    infiltrate dendrite follicles papillae opacification toxicity instillation compressives compressors gas bubble crusty gritty cloudy haloes halos starbursts prophylaxis necrosis hives reflux acuity papillary amsler
    blocker blockers antiviral antifungal antibiotic antihistamine mydriatic toxin sulfa hyclate monohydrate maleate tartrate fumarate phosphate mesylate mofetil acetate sodium chloride hypertonic hypotonic latter former thereafter
    discontinue discontinued decline declines declined cease ceased refuse refuses refused quit discard fortified steroids antibiotics antivirals
    device soothe probiotic yogurt chia walnuts nuts tea gauze cane thermostat humphrey peroxide saline diary feeding yoga tai chi cctv magnifier refrigerator tegaderm telfa salmon pilates sauna
    hydrochloride hcl sulfate etabonate besylate emulsion syrup caplet caplets dropperettes ocudose purite sandoz gel-forming forming sig
    reintroduce lifelong suspend skip omit withdraw consider reserve cancel defer renew increase inc reduce generic
    icare foreseehome nulids bruder tranquileyes lensx brock string sock rice baths sponge pickleball starbucks prunes iphone laptop sudoku zumba
    slit lamp dryer used tried denied said things trouble difficulty trips asthma maximal preoperative crusted shut cpap tonometry tonometer neti pot multivitamin multivitamins meibography lidscrub coupons sac nephritis hemangioma haemangioma neoplasia inhaler""".split())


@lru_cache(1)
def _ordinary() -> frozenset:
    from . import plan_lines                           # here, not at the top: it reads coverage, which reads this module
    return frozenset(plan_lines.KNOWN | plan_lines._diseases() | _vocabulary() | _DIR | _STEP | _NO_NAME)


@lru_cache(1)
def _common() -> frozenset:
    """Ordinary English. Speech recognition makes such words of a name too ("cycle penalty twice a day left eye"), so they count where nothing but a drug can stand."""
    lines = (Path(__file__).parent / "coding_data" / "common_words.txt").read_text(encoding="utf-8").splitlines()
    return frozenset(w for x in lines if not x.startswith("#") for w in x.split())


@lru_cache(4096)
def _is_word(w: str, words) -> bool:
    """This word or the one it is a form of ("goes", "crusted")."""
    if w.endswith("ly"):                               # "simply", "happily", but "polly" is no form of "pole"
        return w in words or w[:-2] in words or w[:-1] + "e" in words or w[:-3] + "y" in words
    stem = re.sub(r"(?:es|ing|ed|s)$", "", w)
    return w in words or w.rstrip("s") in words or stem != w and len(stem) > 2 and (stem in words or stem + "e" in words or stem[:-1] in words and stem[-1] == stem[-2])


@lru_cache(256)
def drugs_said(sent: str) -> tuple[tuple[int, int, str], ...]:
    """_drugs() and the names no list holds, as they were said."""
    known = tuple(d for d in _drugs(sent) if d[2] not in ("acetaminophen", "ibuprofen", "naproxen") or not _AT_HOME.match(sent, d[1]))
    if not (_AS.search(sent) or OFTEN.search(sent) or re.search(_BEGIN.pattern[:-1], sent, I)):
        return known
    from . import plan_lines
    odd: list[tuple[int, int, bool]] = []              # start, end, an ordinary English word
    for m in re.finditer(r"[A-Za-z][\w'’-]*", sent):
        w = m.group().lower().rstrip("'’-")
        next_ = bool(odd) and bool(re.fullmatch(r"\s+", sent[odd[-1][1]:m.start()]))
        if next_ and not odd[-1][2] and m.group().istitle() and m.group().isalpha() and w not in _DIR and w not in _NEXT_LINE and not any(a <= m.start() < b for a, b, _ in known):
            odd[-1] = (odd[-1][0], m.end(), False)     # "Bausch Soothing": the rest of a name
            continue
        if w in _VARIANT and any(re.fullmatch(r"[\s-]*", sent[b:m.start()]) for a, b, _ in known if b <= m.start()):
            continue
        if len(w) < 3 and m.group() != "PF" or re.search(r"\d|['’]", w) or _is_word(w, _ordinary()) or all(_is_word(x, _ordinary()) or x in _common() for x in w.split("-")) and "-" in w or any(a < m.end() and m.start() < b for a, b, _ in known) or plan_lines._work(w) or re.search(r"\b(?:dr|mr|mrs|ms)\.? $", sent[:m.start()], I):
            continue
        plain = _is_word(w, _common())
        if next_:
            odd[-1] = (odd[-1][0], m.end(), odd[-1][2] and plain)
        else:
            odd.append((m.start(), m.end(), plain))
    out = list(known)
    for a, b, plain in reversed(odd):                  # from the end: "Flubbox and Zerbit twice a day" is one schedule for both
        name, start, rest = sent[a:b], sent[max(0, a - 60):a], sent[b:_clause_end(sent, b)]
        if len(name.split()) > 3:
            continue
        follows = [x for x, _, _ in out if x >= b]
        linked = bool(follows) and bool(_LINK.fullmatch(sent, b, min(follows)) or name.istitle() and not re.search(r"\S", sent[b:min(follows)]) and re.search(r"\w", re.split(r"[,;:.]\s", start)[-1]))      # "Start Dorslamide Timolol twice a day"
        far = re.split(r"[;!?]|\.(?!\d)", sent[b:b + 120])[0]
        often = next((m for m in OFTEN.finditer(far) if not m["xdur"] and not m["xdose"]), None)
        near = lambda t: all(w in _BY_IT or w.isdigit() for w in re.findall(r"[a-z0-9]+(?:['.][a-z]+)*", re.sub(_STRENGTH, " ", t.lower())))  # noqa: E731
        lead = re.split(r"[,;:.]\s", start)[-1]
        # "Transfer to Johns Hopkins in the morning": a time of day alone, behind other words, makes no drug
        day = often and re.match(r"(?:in|at|every|each) (?:the )?(?:night|morning|evening)", often[0], I) and re.search(r"\b(?:to|at|with|from|by|call|see|fax|page|e-?mail|admit|transfer|send|drive|fly|visit|contact)\W+(?:\w+\W+)?$", lead, I) and not _BEGIN.search(start) and not sr.sides(rest)
        timed = bool(often and not day and near(far[:often.start()])) or bool((o := OFTEN.search(lead)) and not o["xdur"] and _only_when(lead))
        formed = bool(_AS.match(rest)) or bool(re.search(_AS.pattern + r"\s+of\s+$", start, I))
        verb = _BEGIN.search(start)
        begun = bool(verb) and near(rest) and (bool(sr.sides(rest)) or bool(OFTEN.search(rest)) or bool(re.search(r"\b(?:start\w*|begin|restart\w*|treat\w* with|script|rx|prescri\w*|samples?|trial|refill|renew|on)\b", start[verb.start():], I)))
        if plain and not (timed and sr.sides(rest) and (verb or not re.search(r"\w", lead))):
            continue
        if linked or timed or (formed or begun) and not _HERE & set(name.lower().split()):
            out.append((a, b, name.lower()))
    return tuple(sorted(out))


def _clause_end(sent: str, at: int) -> int:
    m = re.compile(r"[,;]|[.!?](?=\s|$)").search(sent, at)
    return m.start() if m else len(sent)


_OTHER_EYE = re.compile(rf"\W*(?:(?:for|in|to|on) )?(?:the )?{_EYE}\W+(?=\w)", I)


def _run(sent: str, at: int, end: int, others: list) -> tuple[int, str]:
    """How far the directions reach inside one clause: (end of them, "end" | "new" | "unsure"), the last when a word may change their meaning."""
    stop, first = at, True
    for m in re.compile(r"[A-Za-z0-9.][\w.'%/-]*").finditer(sent, at, end):
        w, rest = m.group().lower().strip(".'"), sent[m.end():end]
        before = re.findall(r"[\w']+", sent[at:m.start()].lower())[-1:] or [""]
        if m.start() in others or w == "plus":
            return stop, "new"
        if w == "once" and not re.match(r"\W*(?:a|per|daily|weekly|each|every|at|in|nightly|then|for)\b|\W*$", rest, I):
            return stop, "unsure"
        if w == "until":                               # "every hour until the culture is back": the rest of the clause says until when
            tail = sent[m.end():end]
            return (end, "end") if 0 < len(tail.split()) <= 9 and not any(m.end() < a < end for a in others) and not re.search(r"\b(?:if|unless|but|or|not|last|yesterday|and|today)\b", tail, I) else (stop, "unsure")
        if w == "and" and (e := _OTHER_EYE.match(sent, m.end())) and (e.end() in others or _NEW.match(sent, e.end())):
            return stop, "new"                         # "... and left eye latanoprost at bedtime", "... and right eye laser today"
        if w in ("after", "before", "with", "into", "by", "on") and not re.match(r"\W*(?:that|each|every|the|meals?|food|breakfast|lunch|dinner|bed\w*|mouth|one|two|half|a drop)\b", rest, I) or w == "long":
            return stop, "unsure"                      # "... after she sees her cardiologist", "... as long as"
        if w == "in" and re.match(r"\W*(?:about )?(?:\d+|an?|one|two|three|four|five|six|eight|ten|twelve|next) (?:days?|weeks?|months?)\b", rest, I):
            return stop, "unsure"                      # "start timolol in two months"
        if w == "or" and re.search(r"(?:\d|\b(?:one|two|three|four|five|six|seven|eight|ten)) or$", sent[at:m.end()], I) and re.match(r"\W*(?:\d|two|three|four|five|six|seven|eight|ten|twelve|fourteen)", rest, I):
            continue
        if w == "stop" and before[0] == "then" and any(re.fullmatch(r"\W*(?:(?:the|her|his)\W+)?", sent[m.end():a]) for a in others if a > m.end()):
            return stop, "unsure"                      # "..., then stop ofloxacin"
        if w == "stop" and before[0] in ("then", "and") and re.match(rf"\W*(?:it\b\W*)?(?:\W*(?:to |in |for )?(?:the )?{_EYE})?\W*(?:$|(?:and|plus|start|add|prescribe|continue|use|keep|begin)\b(?!\W+(?:the )?(?:day|week)))", rest, I) or w in _STEP and before[0] in ("then", "and", "") and not first and re.match(r"\W*(?:to|by|over|off|down|it|a|one|\d)\b|\W*$", rest, I):
            stop = m.end()
            continue
        if (w in _DIR or re.fullmatch(r"\d+(?:[.:/-]\d+)*%?", w) or w == "stop" and before[0] in ("then", "and") or sr.FREQ.fullmatch(w)) and not _NEW.match(sent, m.start()) and not re.match(r"eye (?:shield|patch|wash|exam)", sent[m.start():], I):
            if w == "stop":
                return stop, "unsure"
            stop, first = m.end(), False
            continue
        if _NEW.match(sent, m.start()):
            return stop, "new"
        why = sent[m.start():end]
        if before[0] in ("for", "the") and re.search(r"\bfor(?: the)?$", sent[at:m.start()].strip(), I) and _KNOWN_ONLY(why) and len(why.split()) <= 4 and not sr.SIDE.search(why):
            return end, "end"                          # "every hour for the ulcer"
        return stop, "unsure"
    return stop, "end"


def _directions(sent: str, at: int, drugs) -> tuple[int, bool]:
    """(where this drug's directions end, are they sure). Clauses behind the first belong to them only when nothing else is in them."""
    others = [a for a, *_ in drugs if a >= at]
    end = _clause_end(sent, at)
    stop, how = _run(sent, at, end, others)
    while how == "end" and end < len(sent) and sent[end] == ",":
        nxt = _clause_end(sent, end + 1)
        more, how2 = _run(sent, end + 1, nxt, others)
        clause = sent[end + 1:nxt]
        opens = (re.match(r"\W*([\w.]+)", clause) or [""] * 2)[1].lower().strip(".")
        if how2 == "end" and more > end + 1 and (sr.FREQ.search(clause) or sr.SIDE.search(clause) or re.search(r"\b(?:then|for|while|until|around|with|days?|weeks?|months?|each|every|daily|night|morning)\b", clause, I)) \
                and (opens in _DIR | _STEP | {"until"} or opens.isdigit()):
            stop, end = more, nxt
            continue
        if sr.FREQ.search(clause) and not (_SUBJECT.search(clause) or any(end < a < nxt for a in others)):
            return stop, False                   # more of the schedule, in words this does not know
        if re.match(r"\W*(?:if|unless|but|not|no|only|except|instead|rather|or|sorry|actually|wait|correction|oops|scratch|make that|i mean|once she|once he|when|is|was|which|although|though)\b", clause, I) and not re.match(r"\W*no (?:refills?|\w+ (?:today|found|seen))\b", clause, I) and not _NOTHING.match(clause.strip()):
            return stop, False
        break
    # "twice a day and" / "twice a day in the": a dangling connection belongs to what comes next
    while m := re.search(r"[\s,]+(?:and|then|in|to|for|the|on|at|of|a|with|into|by|after)$", sent[at:stop], I):
        stop = at + m.start()
    return stop, how != "unsure"


def _eye(own: str, lead: str) -> tuple[str, bool] | None:
    """(eye, may its words be taken out of the directions); None when two eyes compete."""
    names = [m.group(1).lower() for m in sr.SIDE.finditer(own)]
    eyes = sr.sides(own)
    m = _LEAD_EYE.search(lead + "x")
    first = sr.sides(m["eye"]) if m else set()
    if first and eyes and first != eyes:
        return None
    if not names:
        return ("NA" if not first else "OU" if len(first) == 2 else first.pop()), True
    if len(eyes) == 1:                           # "left die" (a misheard "left eye"): the directions stay as they were heard
        return eyes.pop(), len(names) == 1 and not re.search(r"\b(?:left|right)\b(?!\W*$| eye\b|\W+(?:for|then|every|once|twice|\d|three|four|six|at|around|while|until|as|and|daily|q\w+|b\.?i\.?d|t\.?i\.?d|with|over|x)\b)", own, I)
    both = [n for n in names if re.match(r"ou|both|bilat|each", n)]
    if both and len(both) == len(names):
        return "OU", len(names) == 1
    apart = [p for p in re.split(r",|\band\b", own) if sr.sides(p)]
    if not both and len(names) == 2 and (re.search(r"\b(?:right|od)(?: eye)? and (?:the )?(?:left|os)\b|\b(?:left|os)(?: eye)? and (?:the )?(?:right|od)\b", own, I)
                                         or len(apart) == 2 and all(sr.FREQ.search(p) for p in apart)):
        return "OU", False                       # each eye with its own schedule: the directions keep both
    return None


_NOTHING = re.compile(r"\b(?:no|stop|stay out of|avoid|without) (?:(?:known|drug|more|all|wearing|the|any|history of|use of|current) )*(?:contacts?,?(?: lens(?:es)?)?(?: wear)?|lens(?:es)?(?: wear)?|asthma|copd|allerg(?:y|ies)|"
                      r"heart (?:block|disease)|smoking|make-?up|mascara|eye rubbing|rubbing|swimming|refills?|complications?|side effects?|retinopathy|lifting|visine|heavy lifting|follow[- ]?up needed)\b|\bnot (?:yet )?(?:visually significant|bothersome|bothering (?:her|him|the patient))\b", I)


# "Sooner if worse", "refer to cornea if not better in two days": known conditions, about something else than starting the drug
_SAFE = re.compile(rf"\b(?:sooner|call|return|come back|come in|see (?:me|us)|refer(?: (?:her|him))? to (?:the )?\w+|or|earlier)\W+(?:(?:right away|immediately|urgently|sooner|at once|us|me)\W+)*(?:if|for|with)\W+(?:(?:it|she|he|there|is|are|has|have|gets?|getting|still|the|"
                   rf"any|new|worse|worsening|worsens|no|not|better|improving|improved|vision|pain|redness|discharge|drops|changes?|decreas\w*|loss|of|or|and|flashes|floaters?|curtain|light|sensitivity|symptoms?|problems?|more|severe|{_EYE}|"
                   rf"in|by|two|three|two to three|a|one|\d+|days?|weeks?|week)(?:\W+|$))+|\b(?:sooner if|as|if) needed\b|\b(?:s?he|patient|pt|they) (?:knows?|will|should) (?:to )?(?=call|return|come)|\brule out\b|\bif (?:not|no) better\b(?: in \w+ (?:days?|weeks?))?|\bif (?:the )?pressure (?:stays|remains|is still|is|goes) (?:up|high|elevated)\b|\bto (?:go over|review|discuss) (?:the )?results\b", I)
_STOP_OTHER = re.compile(r"\b(?i:stop|discontinue|hold)\W+(?:(?:the|her|his|all)\W+)?(?=DRUG\b)")
_NOTHING_LEFT = re.compile(r"\W*(?:(?:and|or|she|he|patient|pt|has|have|had|there|is|the|with|known|history|of|please)\b\W*)*", I)
# What today's plan is made of. A sentence that names none of these ("Start next month.", "Just once a day.", "Seven days.") may be about the drug.
_TOPIC = re.compile(rf"\bDRUG\b|\b(?:return|follow[- ]?up|follow|recheck|rtc|back|call|appointment|see (?:me|her|him|you|us|the patient)|refer\w*|consult\w*|letter|message|labs?|hla|rpr|ace|cbc|esr|crp|a1c|quantiferon|lysozyme|x-?ray|mri|ct|oct|fields?|hvf|photos?|"
                    r"angiogra\w*|cultures?|biometry|gonioscopy|topography|pachymetry|b-?scan|ultrasound|laser|trabeculoplasty|slt|lpi|yag|prp|inject\w*|injection|surgery|biopsy|plugs?|gonio|compress\w*|scrubs?|massage|hygiene|shield|patch|humidifier|amsler|"
                    r"glasses|sunglasses|refraction|vitamins?|areds|omega|precautions?|warnings?|risks?|benefits?|discuss\w*|counsel\w*|educat\w*|explained|reviewed|consent|questions|foreign body|lash(?:es)?|epilat\w*|vision|pressures?|iop|exam|"
                    r"cornea\w*|conjunctiva\w*|lens\w*|cataracts?|macula\w*|retina\w*|disc|nerve|iris|vitreous|chamber|vessels?|periphery|pupils?|lids?|glaucoma|uveitis|iritis|ulcer|keratitis|conjunctivitis|blepharitis|dry eye|edema|degeneration|"
                    r"retinopathy|occlusion|detachment|hypertension|chalazion|stye|zoster|simplex|abrasion|scleritis|episcleritis|endophthalmitis|cellulitis|oculoplastics?|neurology|rheumatology|primary care|pcp|diabet\w*|poag|ntg|erm|membranes?|holes?|drusen|hypopyon|observe|observation|number (?:one|two|three|four|\d)|problem (?:one|two|three|four|\d)|"
                    r"trabeculoplasty|status)\b", I)
_WORDS = set("""drug return follow followup up back rtc appointment see me her him you us the a an to in on for of and with at by is are was then also we we'll i i'll will today tomorrow next week weeks month months year years day days visit
    one two three four five six seven eight nine ten twelve od os ou right left both eye eyes refer referral consult consultation letter message primary care doctor pcp cornea corneal retina retinal glaucoma uveitis neurology rheumatology oculoplastics
    specialist service clinic urgent urgently stat asap soon routine same evaluation eval management
    labs lab hla hla-b27 b27 b rpr fta abs ace lysozyme cbc esr crp cmp a1c ana anca quantiferon gold chest x-ray xray ray x mri ct brain orbits contrast blood work test tests testing order repeat check recheck get obtain send schedule
    oct macula macular nerve disc optic visual field fields hvf 24-2 10-2 30-2 fundus photo photos photography fluorescein angiography angiogram autofluorescence cultures culture taken sent done biometry gonioscopy gonio topography pachymetry
    b-scan bscan scan scans ultrasound laser slt lpi yag prp capsulotomy iridotomy trabeculoplasty panretinal photocoagulation spots power injection injected intravitreal surgery cataract biopsy punctal plug plugs placed inserted lower upper
    warm cold cool compress compresses lid lids scrub scrubs massage hygiene shield patch humidifier amsler grid home use nightly daily twice once times every hour hours morning night bedtime at am pm glasses sunglasses refraction new
    vitamins vitamin c areds omega fish oil precautions warning warnings signs risks benefits alternatives discussed discuss counseled counselled educated education explained reviewed consent signed questions answered understands understanding agrees agree
    patient pt foreign body removed lash lashes epilation epilated vision pressure pressures iop goal target exam dilate dilated dilation dilating tolerated well procedure complication complications without tears tear drop-free
    assessment impression plan diagnosis diabetic diabetes background proliferative nonproliferative severe moderate mild early advanced age-related age related degeneration wet dry primary open angle suspect ocular hypertension
    acute anterior posterior intermediate chronic recurrent bacterial viral fungal herpes simplex zoster ophthalmicus allergic conjunctivitis blepharitis keratitis iritis ulcer abrasion chalazion stye scleritis episcleritis syndrome dysfunction meibomian gland
    edema occlusion branch central vein artery detachment hole pucker membrane epiretinal vitreous retinopathy status post op postop postoperative day examination bilateral bilaterally non-proliferative cellulitis preseptal follow-up in-office office
    start continue begin add resume take apply instill keep give prescribe letter sent team soon hand washing wash hands contact lens lenses trace plus
    number problem second third observe observation stable significant visually hypopyon present video end available bothersome moderate
    diabetes poag ntg erm dme amd csme pdr npdr pvd brvo crvo
    performed completed including call improving resolved controlled uncontrolled
    good bad looks look healing resolving resolved""".split())
_NOT_KNOWN = {"no", "nor", "or", "any", "without", "wait", "sorry", "actually", "correction", "let's", "again", "well", "too", "regressing", "clearing", "defect", "hold", "per", "by"}


@lru_cache(1)
def _vocabulary() -> frozenset:
    from .said_findings import KNOWN                   # here, not at the top: it reads coverage, which reads this module
    return frozenset((KNOWN | sr.PLAIN) - _NOT_KNOWN | _WORDS)


def _named(t: str) -> str:
    """These words with every drug (and its strength) as DRUG."""
    for a, b, _ in reversed(_drugs(t)):
        f = _FORM.match(t, b)
        h = _HEAD.search(t[:a])
        t = t[:h.start() if h else a] + "DRUG" + t[f.end() if f else b:]
    return t


def _harmless(t: str) -> str:
    """t without the known phrases about something else ("sooner if worse", "she has no asthma"); the verb of such a phrase stays."""
    return _SAFE.sub(lambda m: " " if re.match(r"if|as|or|to|rule|sooner|earlier|she|he|patient|pt|they", m.group(), I) else f" {m.group().split()[0]} ", _NOTHING.sub(" ", _named(t)))


def _unknown(t: str) -> list[str]:
    """The words of t that are not known to be harmless beside a prescription."""
    t = _STOP_OTHER.sub(" ", _harmless(t))
    t = re.sub(r"\b(?:start|begin|add|resume|take|use|continue|give|prescribe|try)\b(?!(?:\W+(?:the|her|his|on|with|a|oral|topical|same)\b)*\W+(?:DRUG|warm|cold|cool|lid|artificial|vitamins?|areds|omega|fish)\b)", " ??? ", t, flags=I)      # "start next month"
    if "DRUG" in t:
        t = re.sub(r"\b(?:and |then )+stop\b", " ", t, flags=I)
    more = (_DIR | _STEP) - {"until", "after", "before"} if "DRUG" in t else ()          # another drug's own directions
    return [w for w in re.findall(r"[A-Za-z?][\w'?-]*", t.lower()) if w not in _vocabulary() and w not in more]


def _KNOWN_ONLY(t: str) -> bool:
    return not _unknown(t)


def _plain(t: str, name_rx, opens: bool = True) -> bool:
    """Does this sentence leave the instruction alone? Only when it says something known about something else."""
    if name_rx.search(t):
        return False
    if _NOTHING.search(t) and _NOTHING_LEFT.fullmatch(_harmless(t)):
        return True                              # "She has no asthma.", "No contact lens wear."
    if _FINE.fullmatch(t):
        return True                              # "Doing great on day one."
    said, t = t, _harmless(t)
    if re.search(r"(?<!vision )\bdrops?\b|\bsame\b(?! day)|\b(?:order|send|give|schedule)(?:\W*$|\W+(?:with|at|next|in|for|by|on|when|after)\b)", said, I):
        return False                             # "Return for the drops in one month.", "Order next week with labs."
    return bool(_OPENS.match(t) if opens else _TOPIC.search(t) and not re.match(r"\W*(?:in|on|at|for|after|before|by|from|her|his|when|once|same)\b", t, I)) and not _unknown(t)


# ... and only when it begins with that something else: "Same in the left eye for the glaucoma.", "Once a day is good for the pressure.", "Order next week with labs." change the drug's line
_OPENS = re.compile(rf"\W*(?:(?:(?:stop|discontinue|hold)(?: the| her| his)?|(?:(?:for|in) )?(?:the )?{_EYE}):? (?=DRUG)|(?:\?\?\?|and|then|also|plus|we|we'll|we will|i|i'll|i will|will|the|a|an|new|please|today|start|continue|begin|add|resume|take|use|give|apply|keep|get|obtain|order|send|schedule|repeat|check|recheck|see|with|home|daily|well|"
                    rf"patient|pt|she|he|understands?|lower|upper|good|dilated|automated|humphrey|fluorescein|chest|corneal|macular|optic|foreign|status|number|letter|wash|hand|contact|visual|retinal|epiretinal|vitreous|wet|dry|warm|cold|cool|punctal|laser|"
                    rf"second|assessment|impression|plan|(?:one|two|three|four|five|\d)[,.:]|{_STRENGTH})(?!\w)\W*)*(?:{_TOPIC.pattern})", I)
_FINE = re.compile(r"\W*(?:(?:post-?\s?op(?:erative)?(?: day)? \w+|doing (?:very )?(?:well|great|fine)|healing well|looks (?:good|great))(?: on (?:post-?\s?op )?day \w+)?(?: today)?\W*)+", I)


# the sentence right before the drug's own: a heading or a condition that makes it a list, a possibility or a later step
_LEADS_IN = re.compile(r"\b(?:options?|consider\w*|if|unless|once (?:the|she|he|her|his|we)|until|next visit|refus\w*|declin\w*|prefers?|instead|already|currently)\b", I)
_LIST = re.compile(r"\b(?:current\w*|medications?|meds|drops|regimen|taking|using|uses|home|list|history)\b", I)


_POINTS = re.compile(r"\b(?:these|those|this|following|both of them|them|it|she|he|her|his|we|they|drops?|medications?|meds|prescriptions?)\b", I)


def _pieces(t: str) -> list[str]:
    return [p.strip(" .") for p in re.split(r"[,;:]\s+|\s+and\s+(?=(?:\w+\s+){0,2}?" + _CARE.pattern + ")", t, flags=I) if p and re.search(r"\w", p) and not re.fullmatch(r"\W*(?:and|also|plus)\W*", p, I)]


_CARE_ITEM = re.compile(r"\b(?:compress\w*|scrubs?|massage|hygiene|shields?|patch\w*|humidifier|amsler|vitamins?|areds|omega|fish oil|tears|wash\w*)\b", I)
_ALL_OF = re.compile(rf"\b(?:all|both|each)(?: (?:of )?(?:them|these|those|two|three|four|drops|medications|meds))?\W+(?:to (?:continue|use|be used) )?(?:for|until|till|through|x|{sr.FREQ.pattern})(?!\w)(?! (?:the )?(?:right|left)\b)", I)
_STEPS = re.compile(r"\b(?:taper\w*|decreas\w+|reduc\w+|increas\w+|wean\w*|down to|up to|cut (?:back|down)|go to)\b", I)
_SPAN = re.compile(r"^\W*(?:(?:and|then|also) )?(?:for|x|until|times)\W+(?:\d|an?\b|one|two|three|four|five|six|seven|eight|ten|another|the|until)", I)


def _loose(t: str, tied: bool = False) -> bool:
    """Does this text hold a schedule, a step, a length or an eye that belongs to nothing named beside it? Then it may be the drug's: "Return in one week, then
    twice a day.", "..., ketorolac twice a day, all for one week", "Pressure 24, both eyes." tied: the words before t are another item's own."""
    if _ALL_OF.search(t):
        return True
    named, its_eye = _named(t), tied             # its_eye: an eye alone here is the eye of what stands before it
    for p in re.split(r"[,;]\s+|\s+(?:and|also|plus)\s+(?!(?:o[dsu]|(?:the )?(?:left|right))\b)", named):
        if not re.search(r"\w", p):
            continue
        own = "DRUG" in p or bool(_CARE_ITEM.search(p))
        eye = _EYE_ONLY.fullmatch(p)
        if not own and (eye and not its_eye or not tied and (sr.FREQ.search(p) or _STEPS.search(p) or _SPAN.search(p))):
            return True
        tied = own or tied and (bool(eye) or not _TOPIC.search(p))
        its_eye = tied or bool(_EYED.search(p))
    return False


# an eye alone behind one of these is that test's, laser's or disease's
_EYED = re.compile(r"\b(?:oct|fields?|hvf|photos?|angiogra\w*|cultures?|laser|slt|lpi|yag|prp|inject\w*|surgery|biopsy|plugs?|biometry|gonioscopy|topography|pachymetry|b-?scan|dilat\w*|exam|refer\w*|consult\w*|glaucoma|ulcer|uveitis|iritis|"
                   r"keratitis|conjunctivitis|blepharitis|dry eyes?|cataracts?|edema|degeneration|retinopathy|abrasion|lash(?:es)?)\b", I)


def _stands(name_rx, before: str, after: str, prior: list[str], later: list[str]) -> bool:
    """Is every word around the line known? before / after: the rest of its own sentence (from a spoken "plan" on), prior: the sentences
    before it, from the assessment on, later: every sentence behind it."""
    if any(not _plain(p, name_rx) and not _EYE_ONLY.fullmatch(p) or re.match(r"\W*(?:at|on|in|by|during|until|from|next|tomorrow)\b(?! (?:target|goal))", p, I) for p in _pieces(before)):
        return False
    if _loose(after, tied=True) or any(_loose(t) for t in later) or re.search(r"\bthen\W+(?:(?:start|begin|use|add)\W+)?DRUG", _named(before)):
        return False
    if re.search(r"\b(?:return|follow[- ]?up|re-?check|rtc|come back|see (?:me|her|him))\b[^,;]*\b(?:day|week|month|year|visit)s?\W+(?:and|then)\W*$", before, I):
        return False                                   # "recheck in 3 months and start latanoprost": then, not today
    mine = True                                        # a piece right behind the line that names nothing of its own is about this drug
    for p in _pieces(after):
        topic = _TOPIC.search(_named(p))
        if name_rx.search(p) or _unknown(p) or mine and not topic:
            return False
        mine = mine and not topic
    return all(_plain(t, name_rx) for t in later) and all(_before(t, name_rx) for t in prior)


def _before(t: str, name_rx) -> bool:
    """A sentence said before the drug, from the assessment on: known and about something else, too ("She cannot use these.", "After the surgery.", "Last visit
    we started her on drops." are not). The assessment itself is free text; there only a condition, a list or a pronoun for the drugs speaks against it."""
    if m := list(_HEADING.finditer(t)):
        said, t = t, t[m[-1].end():]
        return not re.search(r"\w", t) or (m[-1].group().lower() != "plan" or re.search(r"(?:/|&|\band)\W*$", said[:m[-1].start()])) and not _LEADS_IN.search(t) and not _POINTS.search(t) or all(_plain(p, name_rx) or _EYE_ONLY.fullmatch(p) for p in _pieces(t))
    return not re.search(r"[^\W\d]", t) or _plain(t, name_rx, opens=False) and not _LEADS_IN.search(t) and not (_LIST.search(t) and len(t.split()) <= 6)


def _product(n: str, sent: str, a: int, b: int) -> tuple[int, int, str]:
    """The drug at sent[a:b] with its strength and form ("fortified vancomycin", "timolol 0.5%"): (start, end, name)."""
    head, form = _HEAD.search(sent[:a]), _FORM.match(sent, b)
    start, end = head.start() if head else a, form.end() if form else b
    name = " ".join(sent[start:end].split())
    if (w := name.split()[0].lower()) in re.findall(r"\w+", n.lower()):
        name = w + name[len(w):]                 # a brand keeps its capital
    return start, end, name


def _written(name: str) -> str:
    return re.sub(r"\s?percent\b", "%", re.sub(r"\bone (?=percent)", "1", name, flags=I), flags=I).replace(",", "")


def _oral(words: str) -> bool:
    return bool(_ORAL.search(words)) and not re.search(r"ointment|\bgel\b|drops?\b|ophthalmic|%|percent|solution|suspension", words, I)


def _line(n: str, rx, sent: str) -> dict | None:
    """The drug as this sentence prescribes it: {"name", "eye", "sig", "words", "keeps"}; None when it does not, or not surely."""
    drugs = _drugs(sent)
    mine = [k for k, (a, b, name) in enumerate(drugs) if name == n] or [k for k, (a, b, _) in enumerate(drugs) if rx.search(sent[a:b])]
    if len(mine) != 1 or "?" in sent:
        return None
    a, b, _ = drugs[mine[0]]
    b = a + len(sent[a:b].rstrip())
    ends = [f.end() if (f := _FORM.match(sent, e)) else e for _, e, _ in drugs]
    if any(re.fullmatch(rf"\s*[-/ ]\s*(?:{_STRENGTH}\s+)?", sent[ends[j]:drugs[j + 1][0]], I) for j in (mine[0] - 1, mine[0]) if 0 <= j < len(drugs) - 1):
        return None                              # "timolol dorzolamide twice a day", "timolol/brimonidine": one combined drop, or two?
    start, end, name = _product(n, sent, a, b)
    if len(re.findall(_STRENGTH, name, I)) > 1:
        return None                              # "timolol 0.25%, 0.5%"
    if d := _DROPS.match(sent, end):
        end = d.end()
    # "prednisolone, moxifloxacin and ketorolac four times a day": the last one's directions are everybody's
    at, k = end, mine[0]
    chain = at
    while k + 1 < len(drugs) and (m := _LINK.match(sent, chain)) and (h := re.compile(rf"(?:{_STRENGTH}(?: of)?\s+)*").match(sent, m.end())) and h.end() == drugs[k + 1][0]:
        k += 1
        f = _FORM.match(sent, drugs[k][1])
        chain = f.end() if f else drugs[k][1]
        if d := _DROPS.match(sent, chain):
            chain = d.end()
        if re.search(r"and|plus|&", m.group(), I) and not re.match(r"\W*(?:and|plus|&)", sent[chain:], I):
            at = chain
    first = mine[0]
    while first and re.fullmatch(rf"{_LINK.pattern}(?:{_STRENGTH}(?: of)?\s+)*", sent[(f.end() if (f := _FORM.match(sent, drugs[first - 1][1])) else drugs[first - 1][1]):drugs[first][0]], I) and at >= drugs[first][1]:
        prev_end = f.end() if (f := _FORM.match(sent, drugs[first - 1][1])) else drugs[first - 1][1]
        if not re.search(r"and|plus|&", sent[prev_end:drugs[first][0]], I) and at == end and mine[0] == first:
            break                                # "latanoprost at bedtime, timolol twice a day": two instructions
        first -= 1
    h = _HEAD.search(sent[:drugs[first][0]])
    lead_end = h.start() if h else drugs[first][0]
    if first == mine[0]:
        lead_end = start
    cut = max(max(sent.rfind(c, 0, lead_end) for c in ",;:") + 1, sent.lower().rfind(" and ", 0, lead_end) + 1, drugs[first - 1][1] if first else 0)
    if cut and re.fullmatch(rf"\W*(?:(?:the )?plan\W+)?(?:(?:and|then|also) )?(?:(?:in|for) )?{_EYE}\W*", sent[max(sent.rfind(c, 0, cut - 1) for c in ",;") + 1:cut], I):
        cut = max(sent.rfind(c, 0, cut - 1) for c in ",;") + 1          # "Right eye, moxifloxacin every hour"
    lead = sent[cut:lead_end]
    # "ketorolac four times a day, right eye, continue latanoprost": that eye belongs to ketorolac. An eye in front counts only when the plan is said that way, eye first.
    if (m := _LEAD_EYE.search(lead + "x")) and not (_EYE_FIRST.match(sent[max((h.end() for h in _HEADING.finditer(sent[:cut + m.start("eye")])), default=0):])
                                                    and (not first or re.search(rf"\b{_EYE}\W+(?:\w+\W+){{0,2}}$", sent[:drugs[first - 1][0]], I))):
        lead = lead[m.end() - 1:] if m.end() <= len(lead) else ""
    verb = _VERB.search(lead)
    if verb:
        if not _WE.fullmatch(_LEAD_EYE.sub("", lead[:verb.start()] + "x", count=1).removesuffix("x")):
            return None
    elif not _BARE.search(_LEAD_EYE.sub("", lead + "x", count=1).removesuffix("x")):
        return None
    from . import coverage as cov
    if cov.CONDITION.search(sent[:lead_end]) or cov.ALLERGIC_TO.search(sent[:a]):
        return None
    stop, sure = _directions(sent, at, drugs)
    if not sure:
        return None
    own = sent[at:stop].strip(" ,")
    # "timolol twice a day, left eye, latanoprost at bedtime": whose eye is it? Only sure when no other eye is named from the plan on.
    unsure = ""
    if (m := re.search(rf",\s*(?:(?:and|then|also) )?(?:(?:in|for|to) )?{_EYE}\W*$", own, I)) and (x := re.compile(r"\W*(?:and\W+)?(?=\w)").match(sent, stop)) and (x.end() in [d[0] for d in drugs] or _NEW.match(sent, x.end()) and not re.match(r"return|call|see|come|back|follow|rtc", sent[x.end():], I) or _VERB.match(sent[x.end():])):
        head_at = [h.end() for h in _PLAN.finditer(sent[:a])]
        if len(sr.sides(sent[head_at[-1] if head_at else 0:])) > 1 or _LEAD_EYE.search(lead + "x"):
            stop, unsure, own = at + m.start(), m.group(), own[:m.start()].strip(" ,")
    elif (m := re.search(rf"\W+(?:(?:in|for|to) )?{_EYE}$", own, I)) and re.match(r"\s+(?=\w)", sent[stop:]) and ((x := stop + 1) in [d[0] for d in drugs] or re.match(r"(?:pressure|iop|vision|va|cornea\w*|macula\w*|lens|laser|slt|yag|prp|lpi|inject\w*|oct|surgery|plugs?|exam|field|ulcer|lids?)\b", sent[x:], I)):
        stop, own = at + m.start(), own[:m.start()].strip(" ,")          # "timolol twice a day left eye pressure 26"
    if re.search(r"(?<!then )\b(?:next (?:week|month|visit)|tomorrow)$", own, I) and not re.search(r"\b(?:until|today)\b", own, I):
        return None                              # "four times a day next week"
    if re.search(r"\bnext$", own, I):
        return None                              # "Restasis twice a day both eyes next"
    if not verb and not sr.FREQ.search(own) and not _schedule(own) or _DOUBT.search(re.sub(r"\b(?:and |then )+stop\b|\btaper off\b|\b\w+ or (?=\w)|\buntil\b.*", " ", own, flags=I)):
        return None
    freqs = {" ".join(f.group().lower().split()) for f in sr.FREQ.finditer(own) if f.lastgroup in ("f1", "f2", "f3", "f4", "q", "qn", "qn2")}
    if len(freqs) > 1 and len(sr.SIDE.findall(own)) < 2 and not re.search(r"\b(?:then|after|week|weeks|day (?:one|two|three|four|five|six|seven|\d+)|today|tomorrow|first|next|taper|decrease|reduce)\b", own, I):
        return None                              # "twice a day both eyes, three times a day": which?
    if not (got := _eye(own, lead)):
        return None
    eye, bare = got
    if verb and _CHANGES.match(verb["verb"]) and sr.SIDE.search(own):
        bare = False                             # "increase latanoprost to both eyes": the eyes are the change
    sig = own
    if bare and eye != "NA":
        sig = " ".join(_EYE_WORDS.sub(" ", own, count=1).split()).strip(" ,")
        sig = re.sub(r"\s+,", ",", sig)
    sig = re.sub(r"(?:[\s,]+(?:and|then|in|to|for|the|on|at|of|a|with|into|by|after))+$", "", sig, flags=I)
    if re.fullmatch(r"\W*(?:(?:for|now|today|tonight|again|\d+)\W*)*", sig, I):
        sig = ""                                 # "for now" is no direction, and a bare number may belong to the next item of a list
    word = verb["verb"].split()[0] if verb else ""
    if sig and not (sr.FREQ.search(own) or _schedule(own) or _CHANGES.match(word)) or re.search(r"\bbefore\W*$", sig, I):
        return None                              # "keep prednisolone at home for flares"
    if verb and _CHANGES.match(word):
        sig = f"{word.lower()} {sig}".strip()
    if not sig:
        if not re.match(r"start|begin|continu|resum|restart|refill|renew|keep|stay", word, I):
            return None                          # "Switch to Xiidra.": no directions to show
        if len(drugs) > 1 and (sr.FREQ.search(sent[at:]) or _schedule(sent[at:])):
            return None                          # "start moxifloxacin, right eye, and prednisolone, left eye, four times a day": whose schedule?
        if at < len(sent) and any(re.fullmatch(r"\W*(?:and\W+)?", sent[at:d[0]]) for d in drugs if d[0] >= at):
            return None                          # "start dorzolamide, timolol twice a day"
        sig = word.lower()
    w0 = cut + verb.start("verb") if verb else (cut + (len(lead) - len(lead.lstrip(" ,"))) if _LEAD_EYE.search(lead + "x") else start)
    return {"name": _written(name), "eye": eye, "sig": sig, "oral": _oral(f"{name} {own}"),
            "keeps": bool(_STAYS.match(word)), "words": " ".join(sent[w0:max(stop, end)].split()).strip(" ,"), "at": (w0, max(stop, end) + len(unsure))}


_HEADING = re.compile(r"\b(?:assessment|impression|diagnosis|plan)\b", I)


_MONTH = r"(?:january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\.?"


def _not_ours(before: str) -> bool:
    """Does a heading in these words belong to another doctor, another day or a relative ("The ER doctor wrote, impression, corneal ulcer, plan, ...")?"""
    from .spoken_headings import NOT_TODAY
    if any(re.search(rf"\b(?:{_MONTH} \d|\d+/\d+)[^.]*\bvisit\b[^.]*$|\bvisit (?:on|of|from|in)\b[^.]*$", before[max(0, m.start() - 60):m.start()], I) for m in _HEADING.finditer(before)):
        return True                              # "June 4th visit, assessment, ..."
    return any(NOT_TODAY.search(before[max(0, m.start() - 120):m.start()]) for m in _HEADING.finditer(before)) or bool(re.search(r"\b(?:last|previous|prior|retina|er|\w+'s) plan\b", before, I))


def _schedule(text: str) -> bool:
    from .directions import TOKEN, _plain
    return bool(TOKEN.search(_plain(text)))


@lru_cache(256)
def _known(n: str):
    both = [rx for name, rx in _ALL if name == n]          # "dorzolamide-timolol" is known by its two names and by its brand
    return re.compile("|".join(rx.pattern for rx in both), I) if both else None


@lru_cache(256)
def by_name(n: str):
    """The pattern of a drug by its name, on a list or not."""
    return _known(n) or re.compile(rf"\b{re.escape(n)}\b", I)


_ELSEWHERE = re.compile(rf"\W*(?:the )?(?:\w+ ){{1,3}}(?:is |are )?(?:up |high )?(?:in |of )?(?:the )?(?P<eye>{_EYE})\W*", I)


_SPEAKS_OF_DRUGS = re.compile(r"\b(?:because|since|as (?:he|she|they|the)|due to|fail\w*|switch\w*|chang\w+|continu\w+|instead|can(?:no|')t|can not|allerg\w+|react\w+|denied|until (?:approved|it)|once (?:approved|it)|if|unless|when|drops?|stop\w*|start\w*|hold|off (?:of )?(?!work|school|sports|gym)[a-z]+|(?:once|twice|\w+ times?) (?:a|per|each) day|daily|nightly|hourly|every \w+|bedtime|bid|tid|qid|qhs|q ?\d+ ?h?)\b|\d(?:\.\d+)? ?(?:%|mg|percent)", I)


def _without_papers(said: list[str], rx, eye: str) -> list[str]:
    """The same sentences without a work note or an insurer's paper that is asked for: "Work note for two days." says nothing about the drug beside it (as with a letter). Only what paper_words
    understood goes, and only from the sentence that asks: "School note. Five days." may be the drug's. A paper that names a reason, a schedule, a strength or this very drug for another eye stays whole."""
    from . import paper_words
    text = "\n".join(said)
    if not text:
        return []
    for p in paper_words.read(text, dt.date(2026, 1, 5)):        # which day it is matters only for the length of the note
        a, b = p["spans"][0]
        if not (p["drug"] and rx.search(p["said"]) and p["eye"] not in (None, eye)) and not (rx.search(text[a:b]) and not rx.search(p["drug"] or "")) and not _SPEAKS_OF_DRUGS.search(text[a:b]):
            text = text[:a] + " " * (b - a) + text[b:]
    return [new for old, new in zip(said, text.split("\n"), strict=True) if new == old or re.search(r"\w", new)]


def prescription(n: str, sent: str, text: str, *, ask: bool = False) -> dict | None:
    """The line one press may put on the medication list for this lost drug, or None. sent: a sentence of text (the physician's words).
    ask: only enough to ask about it; what is said later may then hold words this does not know, but no correction and not the drug itself."""
    rx = _known(n)
    if not rx:
        return None
    spans = [" ".join(text[s:e].split()) for s, e in sr.sentences(text)]
    sent = " ".join(sent.split())
    if sent not in spans:
        return None
    k = len(spans) - 1 - spans[::-1].index(sent)
    line = _line(n, rx, sent)
    # "Prednisolone four times a day for a week. Then twice a day for a week.": the steps of a taper are one instruction
    if line and k + 1 < len(spans) and (m := re.match(r"\W*(?:and )?then stop\b(?: it)?(?=\W*$|,)", spans[k + 1], I)):
        line = {**line, "sig": f"{line['sig']}, then stop", "words": f"{line['words']}, then stop"}
        spans[k + 1] = spans[k + 1][m.end():]
    while line and k + 1 < len(spans) and re.match(r"\W*(?:and )?(?:then|after that)\b", spans[k + 1], I) and (_schedule(spans[k + 1]) or re.search(r"\bstop\W*$", spans[k + 1], I)) and not _drugs(spans[k + 1]):
        step = spans[k + 1].rstrip(" .;")
        stop, how = _run(step, 0, len(step), [])
        if how != "end" or "," in step or sr.SIDE.search(step):
            return None
        line = {**line, "sig": f"{line['sig']}, {step[0].lower()}{step[1:stop]}", "words": f"{line['words']}, {step[0].lower()}{step[1:stop]}"}
        k += 1
    if not line:
        return None
    if k + 1 < len(spans) and (m := _ELSEWHERE.fullmatch(spans[k + 1])) and line["eye"] != "OU" and sr.sides(m["eye"]) != {line["eye"]}:
        return None                              # "moxifloxacin four times a day right eye. Left eye ulcer.": which eye?
    if line["eye"] != "NA" and re.search(rf"\b(?:until|till|before|after) (?:(?:the )?\w+ (?:in|on|of|to) )?{_EYE}\b", line["words"], I):
        return None                              # "until the left eye surgery" says when, not where
    a, b = line.pop("at")
    if line["eye"] != "NA" and _ORAL.search(line["name"]) and not re.search(r"\b(?:drops?|ointment|gel|gtts?)\b", line["words"], I) and len(_drugs(sent)) > 1:
        return None                              # "valacyclovir and Zylet three times a day left eye": no eye belongs to a tablet, so whose is it?
    start = [s for s, e in sr.sentences(text) if " ".join(text[s:e].split()) == sent][-1]
    if _not_ours(" ".join(text[max(0, start - 250):start].split()) + " " + sent[:a]):
        return None
    heads = [h.end() for h in _HEADING.finditer(sent[:a])]
    after = sent[b:]
    k0 = len(spans) - 1 - spans[::-1].index(sent)
    first = next((j for j in range(k0 - 1, -1, -1) if _HEADING.search(spans[j])), max(0, k0 - 2))
    prior = [] if heads else spans[first:k0]
    later = spans[k + 1:]
    prior, later = (_without_papers(xs, rx, line["eye"]) for xs in (prior, later))
    if ask:
        from . import coverage as cov
        if any(rx.search(t) for t in later) or any(sr.CORRECTION.search(t) or cov.TAKEN_BACK.search(t) for t in later[:2]):
            return None
        later = []
    return line if _stands(rx, sent[heads[-1] if heads else 0:a].lstrip(" :,"), after, prior, later) else None


# ---------------------------------------------------------------- the item's own part, for plan text, order titles, follow-up and treatments
# one test after another belongs to one order ("labs, HLA B27, RPR, chest x-ray")
_TESTS = re.compile(r"\W*(?:and )?(?:an? )?(?:hla\S*(?: b ?27)?|rpr|fta\S*(?: abs)?|ace(?: level)?|lysozyme|esr|sed rate|crp|c-?reactive protein|cbc|cmp|bmp|a1c|hemoglobin a1c|quantiferon(?: gold)?|ana|anca|lyme(?: titers?)?|syphilis|platelets?|"
                    r"chest x-?ray|urinalysis|creatinine|lipids?|tsh)\W*(?:and\W*(?:rpr|crp|esr|ace|cbc|ana|chest x-?ray)\W*)?", I)
_URGENT = re.compile(r"\b(?:urgent\w*|stat|asap|emergen\w*|immediately|right away|tonight)\b", I)
_HANGS = re.compile(r"\b(?:if|unless|when|once|until|before|after|only|not|don'?t|won'?t|instead|but|sorry|actually|correction|wait|rather|except|because|so|then|or)\b", I)
_SUBJECT = re.compile(rf"^\W*(?:(?:and|also|then|the|a|an|get|with|for|repeat|new|see|her|his|right|left|both|eyes?|o[dsu]|in|today|please|we'll|we|will|i)\W+)*(?:{_NEW.pattern}|{'|'.join(rf'(?:{p.pattern})' for _, p in L.PROC_RE)}|"
                      rf"{L.ANY_MED.pattern}|{'|'.join(rf'(?:{p.pattern})' for _, p in MORE_RE)}|\d+(?:\.\d+)? (?:right|left|od|os|ou|and|over)\b|20/)", I)
_EYE_ONLY = re.compile(rf"\W*(?:(?:and|also|then|in|for|on|today|now|the|at|next|time|again)\W+)*{_EYE}(?:\W+(?:today|now|too|as well|again|next \w+))*\W*", I)
LONG = 14          # words: a sentence up to here is filed as it was said
# Advice nobody asks about anywhere else: a cut must not lose it.
_CARE = re.compile(r"\b(?:compress\w*|scrubs?|massage|hygiene|humidifier|amsler|shield\w*|patch\w*|avoid|makeup|make-up|contacts?|(?:sun)?glasses|uv|wash\w*|omega|fish oil|vitamins?|rest|elevat\w*|sugar|smok\w*|precautions?|warn\w*|"
                   r"call\w*|sooner|worse|educat\w*|counsel\w*|explain\w*|discuss\w*|consent|driv\w*|rubbing|swim\w*|lift\w*|position\w*|face down|no (?:need|further|more|heavy|contact|eye))\b", I)


def _target(field: str):
    from . import coverage as cov
    kind, _, name = field.partition("[")
    name = name.rstrip("]")
    if kind == "follow_up":
        return cov.RETURN
    if name == "referral":
        return cov.REFERRAL
    return by_name(name) if kind == "medications" else dict(cov.ORDER_RX).get(name) if kind == "orders" else dict(L.PROC_RE).get(name)


def _takes(field: str, piece: str) -> bool:
    rx = _target(field)
    return bool(rx and rx.search(piece))


@lru_cache(512)
def own_part(field: str, sent: str) -> str:
    """The words of this sentence that are about the item; the whole sentence when it is short or cannot be cut without losing something."""
    from . import coverage as cov
    sent, rx = " ".join(sent.split()), _target(field)
    if not rx:
        return sent
    cuts = [0, *(m.end() for m in re.finditer(r"[,;]\s+", sent)), len(sent)]
    pieces = [sent[a:b] for a, b in zip(cuts, cuts[1:])]
    hit = [k for k, p in enumerate(pieces) if rx.search(p) and not cov.PAST.search(p) and not re.search(r"\bhere for\b", p, I)]
    if field.startswith("procedures"):           # "Here for laser, ..., SLT performed left eye today": the one that was done
        hit = [k for k in hit if sr.WAS_DONE.search(pieces[k])] or [k for k, p in enumerate(pieces) if sr.WAS_DONE.search(p) and any(x.search(p) for _, x in L.PROC_RE)] or hit
    if field == "follow_up":
        hit = [k for k in hit if sr.intervals(pieces[k]) or cov.SOON.search(pieces[k])] or hit
    if len(pieces) < 2 or not hit or sr.CORRECTION.search(sent) or re.search(r"\b(?:if|otherwise|unless|depend\w*)\b", _SAFE.sub(" ", sent), I):
        return sent
    a, b = hit[0], hit[-1]
    if len(hit) > 1 and field != "follow_up" and b - a > 1:
        return sent
    # "moxifloxacin, prednisolone, and ketorolac four times a day": one instruction for all three
    bare = lambda k: re.fullmatch(r"\W*(?:(?:(?:the )?plan|and|then|also|start|continue|use|add|keep|resume|the|her|his)\W+)*DRUG\W*", _named(pieces[k]), I)  # noqa: E731
    named = lambda k: re.match(r"\W*(?:and\W+)?(?:the\W+)?DRUG", _named(pieces[k]), I)  # noqa: E731
    if field.startswith("medications"):
        while b + 1 < len(pieces) and bare(b) and named(b + 1):
            b += 1
        while a and bare(a - 1) and named(a):
            a -= 1
    while b + 1 < len(pieces) and (not _SUBJECT.search(pieces[b + 1]) or _EYE_ONLY.fullmatch(pieces[b + 1]) or field == "orders[blood tests]" and _TESTS.fullmatch(pieces[b + 1])):
        b += 1
    while a and not _SUBJECT.search(pieces[a]) and not re.match(r"\W*(?:the )?(?:plan|assessment)\b", pieces[a - 1], I):
        a -= 1
    dropped = [*pieces[:a], *pieces[b + 1:]]
    beside = [p for p in (pieces[a - 1:a] if a else []) + pieces[b + 1:b + 2]]
    if any(_URGENT.search(p) for p in dropped) or any(_HANGS.search(_SAFE.sub(" ", p)) and not cov.RETURN.search(p) and not L.ANY_MED.search(p) and not re.search(r"\bno\b|clear|flat|quiet", p, I) for p in beside):
        return sent
    if b + 1 < len(pieces) and not (_plain(pieces[b + 1], rx) or L.ANY_MED.search(pieces[b + 1]) or _drugs(pieces[b + 1]) or cov.RETURN.search(pieces[b + 1]) or _CARE.match(pieces[b + 1].strip())):
        return sent                              # "order OCT macula right eye, she declined, artificial tears as needed"
    if a and cov.CONDITION.search(" ".join(pieces[:a])) and not re.search(r"\bplan\b", " ".join(pieces[:a]), I):
        return sent
    own = "".join(pieces[a:b + 1]).strip(" ,;")
    own = re.sub(r"^\W*(?:(?:the )?plan\s*[,:]?\s+)?(?:(?:and|then|also)\s+)?", "", own, flags=I)
    return own if field != "follow_up" or cov._visits(own) == cov._visits(sent) else sent


_EXAM = re.compile(r"\b(?:clear|flat|quiet|normal|deep|round|intact|pressure|vision|cornea\w*|conjunctiva\w*|lens|macula\w*|disc|nerve|iris|vitreous|chamber|periphery|vessels?|pupils?|lids?|20/\d+|cataracts?|assessment|spots|degrees|tolerated|complications?|"
                   r"iritis|uveitis|glaucoma|ulcer|keratitis|conjunctivitis|blepharitis|dry eyes?|edema|degeneration|retinopathy|both eyes|right eye|left eye)\b", I)
_AND = re.compile(rf"\s+(?:and|also|plus)\s+(?=(?:(?:the|a|an|to|also|then|start|keep|use|continue|we will|we'll)\s+)*(?:{_NEW.pattern}|{_CARE.pattern}|{L.ANY_MED.pattern}|eye (?:shield|patch)|no\b))", I)


def _cards(others, field: str, sent: str) -> list[str]:
    """The other open questions about this very sentence. others: their fields, or {field: the sentences it quotes}."""
    here = " ".join(sent.split())
    return [f for f in others or () if f != field and re.match(r"follow_up|medications|orders|procedures", f) and (not isinstance(others, dict) or here in others[f])]


def beside(field: str, sent: str, own: str, others=None, filed: str = "") -> str:
    """What else this sentence holds that no other question brings up ("..., warm compresses twice a day"): it goes into the plan with the item, or a
    press on the item's own words would lose it. All of it behind the item or a spoken "plan"; in front of them only advice (the rest is history).
    others: the other open questions, see _cards (None: everything has one). filed: what the note holds already."""
    sent = " ".join(sent.split())
    whole = sent.lower().find(own.lower())
    at = whole if whole >= 0 else sent.lower().find(own.lower().split(", then ")[0])
    if at < 0 or own.strip(" .") == sent.strip(" ."):
        return ""
    from . import coverage as cov
    every = [*(x for _, x in cov.ORDER_RX), *(x for _, x in L.PROC_RE), *(x for _, x in _ALL)]
    flat = lambda t: " ".join(re.findall(r"[\w%]+", t.lower()))  # noqa: E731
    # The words those cards file themselves, not only what they are about. A drug these words name already has no card any more once they stand in the plan.
    cards = [f" {flat(own_part(f, sent))} " for f in _cards(others, field, sent) if not (f.startswith("medications") and _takes(f, own))]
    limit = re.compile(r"\b(?:stop\w*|discontinue\w*|hold|only|until|except|skip\w*|before|for (?:one|two|three|four|five|six|\d+))\b", I)

    def asks(p: str) -> bool:
        if any(f" {flat(p)} " in c for c in cards) or others is None and any(x.search(p) for x in (cov.RETURN, cov.REFERRAL, *every)):
            return True
        if any(x.search(p) and x.search(filed) for x in every) and not (limit.search(p) and any(x.search(p) and x.search(own) for x in every)):
            return True                            # the note has that drug or test: its details are compared elsewhere
        return any(x.search(p) for x in (cov.RETURN, cov.REFERRAL)) and set(re.findall(r"\w{3,}", flat(p))) <= set(flat(filed).split())      # "follow up with her cardiologist" is no return visit

    head = list(re.finditer(r"\bplan\b\W", sent[:at], I))
    about = head or list(re.finditer(r"\b(?:assessment|impression)\b\W", sent[:at], I))
    out: list[str] = []
    for behind, part in ((False, sent[about[-1].end() if about else 0:at]), (True, sent[at + (len(own) if whole >= 0 else len(own.split(", then ")[0])):])):
        mine = behind                              # a piece that names nothing of its own goes with the one before it
        for p in (x.strip(" .:") for c in re.split(r"[,;:]\s+", part) for x in _AND.split(c) if x):
            if not re.search(r"\w", p) or re.fullmatch(r"(?:(?:and|then|also|please|continue|start|today|now|okay|ok|so|with|the|a|to|in|for|we|will)\W*)+", p, I) or _EYE_ONLY.fullmatch(p) and not re.search(r"\bnext \w", p, I):
                continue
            if head or _SUBJECT.search(p) or _TOPIC.search(_named(p)) or _CARE.search(p):
                mine = not asks(p)
            work = any(x.search(p) for x in (cov.RETURN, cov.REFERRAL, *every)) and not cov.PAST.search(p) and not re.match(r"\W*(?:on|using|uses|takes|taking|status post|s/p|history)\b", p, I)
            if mine and (behind or head or _CARE.search(p) or work) and f" {flat(p)} " not in f" {flat(filed)} " and flat(p) not in flat(own):
                shared = f"{p} {own}" if not behind and re.fullmatch(r"\W*(?:DRUG\W+)+and", _named(p)) else p      # "moxifloxacin and" [prednisolone four times a day]: its directions stand here
                out.append(re.sub(r"^\W*(?:(?:and|also|then)\s+)+|\s+and$", "", shared, flags=I))
    return ", ".join(out)


def _own_eye(field: str, own: str, sent: str) -> str:
    """The eye that stands in the item's own words when the sentence names more than one; "NA" when they are not enough."""
    if sr.CORRECTION.search(sent):
        return "NA"
    rx = _target(field)
    cl = [sent[a:b] for a, b in sr.clauses(sent) if rx and rx.search(sent[a:b]) and sr.sides(sent[a:b])]
    if len({frozenset(sr.sides(c)) for c in cl}) > 1:
        return "NA"                              # "refer to cornea for the left eye, refer to glaucoma for the right eye"
    cl = [own[a:b] for a, b in sr.clauses(own)]
    k = next((i for i, c in enumerate(cl) if rx and rx.search(c)), next((i for i, c in enumerate(cl) if field.startswith("procedures") and sr.WAS_DONE.search(c)), None))
    if k is None:
        return "NA"
    eyes = sr.sides(cl[k])
    if len(sr.SIDE.findall(cl[k])) != 1 or not eyes:
        return "NA"
    shot = lambda c: re.search(r"\b(?:inject\w*|avastin|eylea|vabysmo|lucentis|syfovre|izervay|bevacizumab|aflibercept|faricimab|ranibizumab|ozurdex|triesence)\b", c, I)  # noqa: E731
    laser = lambda c: re.search(r"\b(?:laser|slt|lpi|prp|yag|photocoagulation|iridotomy|trabeculoplasty|capsulotomy)\b", c, I)  # noqa: E731
    if field.startswith("procedures") and any(sr.sides(c) - eyes and (shot(c) and shot(cl[k]) or laser(c) and laser(cl[k]) or re.search(r"\btoday\b", c, I) and not shot(c) and not laser(c))
                                              for c in cl if c != cl[k]):
        return "NA"                              # "Eylea right eye today, Vabysmo left eye today"
    rest = sent[sent.find(cl[k]) + len(cl[k]):]
    if _EYE_ONLY.match(rest) and not re.match(r"\W*both (?:were )?(?:tolerated|went)\b", rest, I) and not re.match(rf"\W*{_EYE}\W+(?:\w+\W+){{0,2}}(?:{_NEW.pattern})", rest, I):       # "Eylea right eye, left eye today"
        return "NA"
    return "OU" if len(eyes) == 2 else eyes.pop()


def parts(field: str, quotes: list[str], others=None, filed: str = "") -> list[dict]:
    """For each quoted sentence of an item: {"words": its own part, "eye": the eye in it, "also": what else goes with it}."""
    out = []
    for q in quotes:
        own = own_part(field, q)
        eye = _own_eye(field, own, q)
        if len(q.split()) <= LONG and not any(_takes(f, q) for f in _cards(others, field, q)):
            own = " ".join(q.split())            # another card's words are never filed with this one: a press here would answer that card
        out.append({"words": own, "eye": eye, "also": beside(field, q, own, others, filed)})
    return out


_PLAN = re.compile(r"(?:^|[,.;:]\s*)(?:the )?plan\s*[,:]|^\s*(?:the )?plan\b", I | re.M)


def names(n: str, where: str) -> bool:
    """Is this drug, or a combination that holds it, named in these words?"""
    low, parts = where.lower(), [re.escape(p) for p in n.split("-")]
    # "dorzolamide/timolol", "timolol-dorzolamide", "neomycin/polymyxin B/dexamethasone": one combined drug, however the note maker writes it
    both = len(parts) > 1 and any(re.search(r"(?:\s?b)?\s?[-/]\s?".join(x), low) for x in (parts, parts[::-1]))
    return any(k == n or n in k.split("-") for *_, k in _drugs(where)) or n in low or both


def in_the_plan(text: str) -> list[tuple[str, str]]:
    """(field, sentence) for every drug behind a spoken "plan" or, when none was said, behind the assessment (also in the middle of a sentence: "both eyes, plan, artificial tears four times a
    day") that reads as a prescription with a schedule of its own."""
    m = _PLAN.search(text)
    more = None if m else {n for n, _ in [*COMBINED, *MORE]} - {n for n, _ in L.MED_RE}       # without a "plan": what follows the assessment, for the drugs coverage.py does not know
    m = m or next(iter(re.finditer(r"(?:^|[,.;:\n]\s*)(?:the )?(?:assessment|impression|diagnosis)\b", text, I)), None)
    if not m or len(_PLAN.findall(text)) > 1 or re.search(r"\bdisagree\b", text, I):
        return []
    out = []
    for s, e in sr.sentences(text):
        sent = " ".join(text[s:e].split())
        if e <= m.end():
            continue
        at = _PLAN.search(sent).end() if s <= m.start() < e and _PLAN.search(sent) else 0
        for a, _, n in _drugs(sent):
            line = a >= at and (more is None or n in more and not re.search(r"\b(?:for years|stable|unchanged|no change|regimen|current(?:ly)?)\b", sent, I)) and prescription(n, sent, text, ask=True)
            if line and _schedule(line["sig"]):
                out.append((f"medications[{n}]", sent))
    return out


def _quiet(lines: list[dict], text: str) -> bool:
    """The review of the filed line itself must have nothing to say against it: a press that only brings the next question helps nobody, and
    a schedule read short is found here. An eye that is still to be chosen is on the card."""
    meds = [SimpleNamespace(name=x["name"], eye=x["eye"], sig=x["sig"]) for x in lines]
    here = [sr.sides(" ".join(text[s:e].split())) for s, e in sr.sentences(text) if any(x["words"].split(",")[0] in " ".join(text[s:e].split()) for x in lines)]
    # that check reads the eyes of the whole sentence ("latanoprost OU, brimonidine OD"): it may ask once more, it does not say the eye is wrong
    named = all(any(({"OD", "OS"} if x["eye"] == "OU" else {x["eye"]}) <= h for h in here) for x in lines)
    return not any(i["code"] not in ("eye_missing", "reported_use") and not (i["code"] == "eye_mismatch" and named) for i in sr.medication_issues(meds, text))


_QUOTES = re.compile(r' was dictated \("(.*)"\) but is not in the draft', re.S)


def quoted(message: str) -> list[str]:
    m = _QUOTES.search(message)
    return m[1].split('" and "') if m else []


def _around(sent: str, text: str) -> str:
    """The sentence with the one before it and everything said after it: "she said it gave her a rash" and "that should be the left eye" come late."""
    spans = [" ".join(text[s:e].split()) for s, e in sr.sentences(text)]
    k = len(spans) - 1 - spans[::-1].index(sent) if sent in spans else None
    return sent if k is None else " ".join(spans[max(0, k - 1):])


# Why a drug that is named is nothing to prescribe: what stands in front of it (in its own part of the sentence) or right behind it
_NOT_IT = re.compile(r"\b(?:suspend\w*|cancel\w*|skip\w*|omit\w*|withdr[ae]w\w*|reserv\w+|advised against|no longer \w+|ceas\w+|discard\w*|throw|before|no|not|never|avoid\w*|without|refus\w+|declin\w+|denied|defer\w*|offered|discuss\w*|reviewed|side effects?|options?|history of|used to|previously|prior|stop(?:ped|ping)?|discontinu\w+|d/c|hold(?:ing)?|held|quit|"
                     r"come off|off|allerg\w+|reaction|intoleran\w+|failed|consider\w*|might|may|could|cannot|dilated|whether|(?:instead|in place|in lieu|because|out) of|rather than|from|inject\w*|"
                     r"(?:mother|father|sister|brother|husband|wife|son|daughter)(?:'s|\W+(?:uses|takes|is on|was on)))\b|n't\b", I)
_NOT_ABOUT_IT = re.compile(r"\bno (?:asthma|copd|allergies|known \w+ ?\w*|heart \w+)\b|\bfrom (?:today|now on|tonight|tomorrow)\b|\bafter (?:a |the )?(?:long )?discussion\b", I)
_ADVICE = re.compile(r"\b(?:return|call|come back|come in|sooner|let me know|let us know|back)\b[^,;:]*\bif\b[^,;:]*[,;:]", I)      # "call me if vision drops, continue ...": the "if" is not about the drug
_STATE = re.compile(r"\b(?:on|to|tolerat\w+|despite|after|of|under|by|since|taking|using)\W*(?:(?:the|her|his|their)\W+)?$", I)      # "not improving on moxifloxacin", "reacted to timolol"
_ENDED = re.compile(r"^\W*(?:stop|out)\b|^[^,;:]*?\b(?:(?:can|should|will|may|must|to|now) stop|stopped|stops|discontinued|contraindicated|refused|declined|failed|completed|finished|avoided|allergy|too expensive|"
                    r"not (?:an option|needed|tolerated|covered|working)|did(?: not|n't) (?:work|help))\b", I)
_WHY = re.compile(r"\b(?:because|given|due to|after|since|then|until|and|even|as|where|now that)\b", I)      # behind these words "stop", "allergy", "failed" belong to a later step or to another drug
_SWAPPED = re.compile(r"\b(?:upgrad|chang|replac|swap|exchang|convert|switch|substitut|trad(?:e|ing)\b)\w*\b[^,;:]*$", I)
_NEEDLED = re.compile(r"\b(?:eylea|aflibercept|avastin|bevacizumab|lucentis|ranibizumab|vabysmo|faricimab|beovu|brolucizumab|syfovre|pegcetacoplan|izervay|ozurdex|iluvien|yutiq|triesence)\b", I)
_UNSAID = re.compile(r"\b(?:oops|wrong|backwards|misspoke|my mistake|strike that|hang on|other way|rather|in fact|instead)\b", I)      # corrections that sr.CORRECTION does not know
_ELSE = re.compile(r"\b(?:other|opposite|fellow|contralateral|sides?|swap\w*|flip\w*|revers\w+|switch\w*|backward|mixed up|both|not the)\b", I)      # said later: "That is for the other one.", "Flip that."
# the eye right behind the drug: known words in between, and nothing hanging on the eye ("right eye surgery", "until the left eye ...")
_BESIDE = re.compile(rf"(?P<gap>(?:(?!\b(?:until|before|after|then)\b).)*?)\b{_EYE}\b(?:\W*$|\s*[,;:.].*|\s+(?:and|then|for|until|x\d*|\d|#|taper\w*|because|since|given|even|if|not to|please|{'|'.join(sorted(w for w in _DIR if w.isalpha() and w not in ('eye', 'eyes', 'next', 'last')))})\b.*)", I)
_GAP = re.compile(r"\b(?:(?:back )?(?:up|down) to|alternating|again|generic|round|wk|please)\b", I)
_TIMED = re.compile(r"\b(?:taper\w*|wean\w*|step\w*|course|stop\w*|ends?|ending|quit|finish\w*|empty|done|cancel\w*|hours?|hourly|days?|daily|nightly|weeks?|weekly|months?|monthly)\b", I)
_VISIT = re.compile(r"\b(?:return\w*|follow|see|seen|back|recheck\w*|visit|appointment|rtc|f/u|oct|field|photos?|call|surgery|repeat|letter|refer\w*)\b", I)
_GROUP = re.compile(r"\b(?:steroid|antibiotic|antiviral|antifungal|dilating|pressure|first|second|other|former|latter|both|all|each|these|those|them|one)\b(?! (?:days?|weeks?|months?|hours?|drops?|time)\b)", I)      # "the steroid goes to four times a day": which drug?
_GOES_ON = re.compile(rf"^\W*(?:then|and then|after that|taper|stop after|(?:decrease|reduce|cut|increase)\b(?! \w+ {_EYE})|for \w+ (?:days?|weeks?|months?)|until|no more than|up to|only|after (?:a|an|one|two|three|four|five|\d+) (?:day|week|month)s?|(?:once|twice|\w+ times) (?:a|per) day|every|{_EYE}\W+(?=.*\w))", I)


# another doctor's drug: "Rheumatology continues Rinvoq daily"; the list behind "allergic to"
_ELSEWHOSE = re.compile(r"\b(?:rheumatology|dermatology|endocrinology|neurology|cardiology|oncology|nephrology|psychiatry|pcp|primary care|her (?:rheumatologist|dermatologist|neurologist|cardiologist|allergist|pcp))\W+(?:will |to |is |can )?"
                        r"(?:manag|continu|handl)\w*\b[^,;]*$"
                        r"|\bno longer (?:us\w+|tak\w+|needs?|on)\b[^,;]*$|\b(?:allergic|allerg(?:y|ies)|intoleran(?:t|ce)) to\b(?:(?!\b(?:start|use|take|give|try|begin)\b)[^,;])*$", I)


def _used(k: int, own: str, drugs) -> bool:
    """Is this mention of a drug one the patient is to use? Yes, unless a known wording says why not: stopped, refused, replaced, talked about, for a case that has not come."""
    a, b, _ = drugs[k]
    lead, behind = _ADVICE.sub(" ", own[:a]), own[b:drugs[k + 1][0] if k + 1 < len(drugs) else len(own)]
    if _ELSEWHOSE.search(own[:a]) or re.match(r"[^,;.]*\b(?:is|are) (?:no longer needed|not needed|contraindicated)\b", behind, I):
        return False
    lead = re.sub(r"\b(?:get|put|place|have) (?:her|him|them) on\W*$", "start ", lead, flags=I)
    lead = re.sub(r"\b(?:do not|don't|never|must not|should not|shouldn't) (?:stop|miss|skip|discontinue)\b", "continue", _NOT_ABOUT_IT.sub(" ", lead), flags=I)
    verb = _VERB.search(lead)
    if re.search(r"\b(?:if|unless|in case|should (?:she|he|they|it|the))\b", re.split(r"\b(?:so|therefore)\b", lead, flags=I)[-1], I) \
            or _ENDED.search(_WHY.split(behind)[0]) and not re.search(r"\b(?:restart|resume)\b", lead, I):
        return False
    if re.search(r"\bsubstitut\w*\b[^,;:]*$", lead, I) and re.search(r"\bfor\b", lead + behind, I):
        return not re.search(r"\bfor\W*$", lead, I)      # "substitute Lumigan for latanoprost": the first one is the new one, unlike "exchange ... for"
    if k + 1 < len(drugs) and _SWAPPED.search(lead) and re.search(r"\b(?:to|with|for|by)\W+(?:[\w%./-]+\W+){0,3}$", behind, I):
        return False                             # "change ofloxacin to moxifloxacin": the new one is prescribed, this one ends
    if k and _SWAPPED.search(lead) and re.search(r"\b(?:to|with|for|by)\W*$", lead, I):
        return True                              # ... and this is the new one, with or without directions
    near = re.split(r"[,;:]|\b(?:and|then|but|so|because|with)\b", lead, flags=I)[-1]
    if verb:
        return not re.search(r"\b(?:hold(?:ing)?|stop(?:ping)?|instead of|in place of|avoid\w*|off)\b", near[near.rfind(verb[0]) + 1:], I) \
            and not re.search(r"(?:\b(?:not|never|cannot|declin\w+|refus\w+|discuss\w*|offered|versus|vs|or|defer\w*|consider\w*)|n't)\W+(?:(?:to|want|need|yet|be|going|ready|able|willing|her|him|them)\W+){0,3}$", lead[:verb.start()], I)
    if _schedule(behind):                        # with directions of its own only the words right in front speak against it: "to stop the itching Pataday daily", "given the timolol allergy dorzolamide three times a day"
        near = " ".join(re.sub(r"\b(?:allergy|reaction|intolerance)\W*$", " ", _EYE_WORDS.sub(" ", near), flags=I).split()[-2:])
    return not _NOT_IT.search(near) and (not _STATE.search(near) or _schedule(behind))


def _among(n: str, own: str) -> tuple[tuple[int, int, str], ...]:
    """The drugs of these words. A name no list holds is still found when the words that gave it away were cut off."""
    drugs = drugs_said(own)
    if _known(n) or any(names(n, d[2]) for d in drugs):
        return drugs
    return tuple(sorted([*drugs, *((m.start(), m.end(), n) for m in by_name(n).finditer(own) if not any(a < m.end() and m.start() < b for a, b, _ in drugs))]))


def _which(n: str, own: str) -> int | None:
    """Which drug of these words is meant: of several mentions the one the patient is to use."""
    drugs = _among(n, own)
    ks = [k for k, d in enumerate(drugs) if d[2] == n] or [k for k, d in enumerate(drugs) if names(n, own[d[0]:d[1]])]
    return next((k for k in ks if _used(k, own, drugs)), ks[0] if ks else None)


def to_use(n: str, own: str) -> bool:
    k = _which(n, own)
    return k is not None and (not _NEEDLED.search(own) or _schedule(own)) and _used(k, own, _among(n, own))


def _one_eye(words: str) -> str:
    """The only eye these words name, "NA" for none or for several."""
    said = [frozenset(sr.sides(m[0] if m[0].lower() != "right" else "the right")) for m in sr.SIDE.finditer(words)]
    return "NA" if len(set(said)) != 1 else "OU" if len(said[0]) == 2 else next(iter(said[0]), "NA")


def _only_when(lead: str, timed: bool = True) -> bool:
    """Do these words in front of a drug say when to take it and nothing else ("every hour", "at bedtime in the left eye")? Else they belong to something before it ("Lodine twice a day, prednisolone")."""
    rest = re.sub(r"^\W*(?:(?:the )?plan\W+)?(?:(?:and|then|also|start)\W+)?", "", _EYE_WORDS.sub(" ", lead), flags=I)
    return (_schedule(rest) or not timed) and all(w in _DIR or w.isdigit() for w in re.findall(r"[a-z0-9./]*[a-z0-9]", rest.lower()))


def as_said(n: str, own: str, said: str = "") -> dict:
    """The words about this drug laid out as a prescription (name, eye, directions) for the physician to correct and confirm. Never a line one press files: that is prescription().
    What is not plain stays blank (an eye to choose, directions to write) instead of guessed. said: the words around them, shown with the form."""
    own = " ".join(own.split()).strip(" .;")
    drugs, k = _among(n, own), _which(n, own)
    out = {"name": n, "eye": "NA", "sig": "", "oral": False, "words": own, "said": said or own}
    if k is None:
        return out
    start, end, name = _product(n, own, *drugs[k][:2])
    if d := _DROPS.match(own, end):
        end = d.end()
    lead, behind, more = own[drugs[k - 1][1] if k else 0:start], own[end:], k + 1 < len(drugs)
    if k:                                        # what stands before belongs to the drug before
        lead = "" if re.search(r"\bthen\b.*\d|\bthen\b.*\b(?:a|per) day\b|\btaper", lead, I) and not _VERB.search(lead) else parts[-1] if len(parts := re.split(r"[,;:]|\b(?:and|then|plus|with|to|for)\b", lead, flags=I)) > 1 or _VERB.search(lead) else ""
    if more:                                     # up to the next drug, back to where its own part begins; "until acetazolamide is approved" stays whole
        cut = behind[:drugs[k + 1][0] - end]
        stops = list(re.finditer(r"[,;:]|\b(?:and|then|plus|with)\b", cut, I))
        whole = [m for m in stops if _schedule(cut[:m.start()])]
        if whole:
            behind = cut[:whole[-1].start()]
        elif not _schedule(cut):                 # "moxifloxacin and prednisolone four times a day": the last one's directions are everybody's, when only drugs stand between
            rest = own[drugs[-1][1]:]
            between = "".join(own[a:b] for a, b in zip([d[1] for d in drugs[k:-1]], [d[0] for d in drugs[k + 1:]]))
            first = re.match(r"\W*(\w+)", _EYE_WORDS.sub(" ", rest))
            behind = rest if not re.match(rf"\W*(?:{_STRENGTH})", rest, I) and (not first or first[1].lower() in _DIR or first[1].isdigit()) and re.fullmatch(rf"(?:\W|\b(?:and|plus|{_STRENGTH}|{_EYE})\b)*", between, I) else ""
            if sr.sides(cut) and sr.sides(rest) and sr.sides(cut) != sr.sides(rest):
                behind = cut                     # "moxifloxacin left eye, Tavnelo both eyes twice a day"
    # the sentence it was said in, and what was said after it
    spans = [" ".join(said[a:b].split()) for a, b in sr.sentences(said)]
    at = next((i for i, x in enumerate(spans) if own.lower() in x.lower()), None)
    sent, later = (own, []) if at is None else (spans[at], spans[at + 1:])
    # what is said about time afterwards belongs to the directions, word for word ("Then four times a day after three days.", "Seven day course."); when it may be another drug's, nothing is laid out
    timed, open_ = [i for i, x in enumerate(later) if (_schedule(x) or _TIMED.search(x) and not _VISIT.search(x)) and (not drugs_said(x) or n in {d[2] for d in drugs_said(x)} and _one_eye(x) in ("NA", _one_eye(own)))], False
    for i in timed:
        if i or more or drugs_said(later[i]) or _GROUP.search(later[i]) or not _GOES_ON.match(later[i]) and {d[2] for d in drugs_said(said)} != {n}:
            open_ = True
        else:
            behind = f"{behind}. {later[i].strip(' .')}"
    verb = _VERB.search(lead)
    ahead, eyes = _only_when(lead), {*filter(sr.sides, re.findall(_EYE, lead, I))} and (_only_when(lead) or bool(verb) or bool(_EYE_FIRST.fullmatch(lead.rstrip(" ,:"))))
    eye = _one_eye(f"{lead if eyes else ''} ; {behind}")
    if _one_eye(sent) == "NA" or not (eyes or _BESIDE.fullmatch(behind) and _only_when(_GAP.sub(" ", _BESIDE.fullmatch(behind)["gap"]), timed=False)) \
            or any(sr.sides(x) and _one_eye(x) != eye and (not drugs_said(x) or n in {d[2] for d in drugs_said(x)}) or _UNSAID.search(x) or _ELSE.search(x) for x in later) \
            or _UNSAID.search(own) or sr.CORRECTION.search(" ".join([sent, *later])):
        eye = "NA"                               # two eyes in the sentence, words in between that this does not know ("spare the right eye"), or another eye named afterwards ("Oops, the left."): the physician says which
    if open_ or more and re.search(r"\b(?:both|all|each|these)\b(?! eyes?\b| other\b)", f"{own[drugs[-1][1]:]} {sent[sent.lower().find(own.lower()) + len(own):] if own.lower() in sent.lower() else sent}", I) or more and (ahead or not verb and re.search(r"\btaper", lead, I) and _schedule(lead)) or sum(d[2] == drugs[k][2] and _used(i, own, drugs) for i, d in enumerate(drugs)) > 1 or not ahead and _schedule(re.sub(_STRENGTH, " ", lead, flags=I)) and not verb and not _schedule(behind):
        behind = lead = ""                       # whose directions are these?
    elif ahead and not verb:
        behind = f"{lead} {behind}"              # "every hour moxifloxacin"
    elif verb and _CHANGES.match(verb["verb"]):
        behind = f"{verb['verb'].lower()} {behind.lstrip(' ,:;')}"
    if eye != "NA" and len(drugs) > 1 and _ORAL.search(name) and not re.search(r"\b(?:drops?|ointment|gel|gtts?)\b", own, I):
        eye = "NA"                               # "valacyclovir and Zylet three times a day left eye"
    if eye != "NA":
        behind = _EYE_WORDS.sub(" ", behind, count=1)
    elif more:
        behind = re.sub(rf"(?:[,;]|\band\b)\W*(?:and )?(?:(?:in|for) )?{_EYE}\W*$", "", behind, flags=I)      # "... twice a day and left eye, latanoprost": the next drug's eye
    edge = r"(?:(?:the )?plan|and|then|also|in|for|of|the|with|start|begin|use|we|will|to)\b"
    sig = re.sub(rf"^(?:\W*{edge})*[\s,.;:]*|(?:[\s,.;:]+(?:and|then|also)\b)*[\s,.;:]*$", "", " ".join(behind.split()), flags=I)
    return {**out, "name": _written(name), "eye": eye, "sig": re.sub(r"\s+(?=[,.;])", "", sig), "oral": eye == "NA" and _oral(f"{name} {re.split('[,;]', behind.lstrip(' ,;'))[0]}")}


def not_prescribed(plan: str | None, meds, active) -> list[dict]:
    """The drugs the plan wants the patient to use that this note does not prescribe and the medication list does not hold: one line each in the signing window. It holds nothing up
    (a sample, a drug from elsewhere), so when unsure the line is shown."""
    from . import coverage as cov, med_list
    out: list[dict] = []
    one = lambda eye: {"OU": {"OD", "OS"}, "NA": set()}.get(eye, {eye})  # noqa: E731
    for s, e in sr.sentences(plan or ""):
        sent = " ".join(plan[s:e].split())
        for n in () if cov.QUESTION.search(sent) else dict.fromkeys(d[2] for d in drugs_said(sent)):
            own = own_part(f"medications[{n}]", sent)
            if not to_use(n, own):
                continue
            line = {**as_said(n, own, _around(sent, plan)), "also": ""}
            eyes = sr.sides(own)
            # latanoprost on the list is not Rocklatan; a name the table does not know is compared by its substance
            same = lambda x: any(d[2] == n for d in _drugs(x)) if _drugs(x) else (med_list.drugs(x) - _LOOKS) & (med_list.drugs(line["name"]) - _LOOKS)  # noqa: B023, E731
            # filed, or listed above already, for every eye these words name (none named: for any)
            holds = lambda rows: bool(rows) and (not eyes or any(r == "NA" for r in rows) or eyes <= set().union(*map(one, rows)))  # noqa: B023, E731
            if holds([m.eye for m in meds if same(m.name)]) or any(same(x["name"]) and x["words"] == line["words"] for x in out):
                continue
            listed = [r for r in active if same(r["name"])]
            verb = _VERB.search(own)
            brand = lambda r: SimpleNamespace(**{**line, "name": r["name"] if not re.search(r"\d", line["name"]) and any(d[2] == n for d in _drugs(r["name"])) else line["name"]})  # noqa: B023, E731    "Alphagan three times a day" with brimonidine listed
            if holds([r["eye"] for r in listed]) and (verb and _STAYS.match(verb["verb"]) and not re.search(r"\b(?:now|only|just|but|from now)\b", own, I)
                                                      or not _schedule(own) and not re.search(r"\b(?:increas|decreas|reduc|cut|taper|move|switch|chang|only|just|now)\w*\b", own, I)
                                                      or any(med_list._nothing_new(r, brand(r)) for r in listed)):
                continue
            out.append(line)
    return out


_LOOKS = {"fortified", "preservative", "free", "topical", "oral", "generic", "mg", "ml", "per", "percent", "milligram", "milligrams"}      # says how it is made, not what it is


def extras(field: str | None, message: str, text: str, others=None, filed: str = "") -> dict:
    """What the screen needs beside a "not in the draft" item: {"own": [...], "rx": [...]}. rx only when every quoted sentence is a sure line,
    else "write": the same words laid out for the physician to correct before anything is prescribed.
    others: every "not in the draft" item, {field: the sentences it quotes}. filed: the words of the note's plan, orders, prescriptions and follow-up."""
    quotes = quoted(message)
    if not quotes or not re.match(r"follow_up|medications\[|orders\[|procedures\[", field or ""):
        return {}
    out: dict = {"own": parts(field, quotes, others, filed)}
    if field.startswith("medications") and ": a stopped " not in message and "to be replaced was" not in message:
        lines = [prescription(field[field.index("[") + 1:-1], q, text) for q in quotes]
        if all(lines) and _quiet(lines, text):
            out["rx"] = lines
            for x, q in zip(lines, quotes):
                x["also"] = beside(field, q, x["words"], others, filed)
        elif all(to_use(field[field.index("[") + 1:-1], p["words"]) for p in out["own"]):
            out["write"] = [{**as_said(field[field.index("[") + 1:-1], p["words"], _around(" ".join(q.split()), text)), "words": p["words"], "also": p["also"]} for p, q in zip(out["own"], quotes)]
    return out


def eyes_of_the_visit(text: str) -> set[str]:
    """The eyes the assessment is surely about (the exam nearly always names both, and the plan may hold an OCT of both): the one eye it names, or both when it says so.
    An assessment without an eye speaks against none. "Right eye, sorry, left eye", "ulcer left eye, right eye normal", without an assessment more than one eye: nothing is sure."""
    heads = list(re.finditer(r"\b(?:assessment|impression|diagnosis)\b", text, I))
    if not heads:
        return e if len(e := sr.sides(text)) == 1 else set()
    said = text[heads[0].end():]
    said = said[:m.start()] if (m := _PLAN.search(said)) else " ".join(re.split(r"(?<=[.;])\s+", said)[:2])
    if not (named := [m.group(1).lower() for m in sr.SIDE.finditer(said)]):
        return {"OD", "OS"}
    if sr.CORRECTION.search(said) or len(sr.sides(said)) > 1 and not any(re.match(r"ou|both|bilat|each", n) for n in named):
        return set()
    return sr.sides(said)


def as_dictated(bound: dict, transcript: str) -> bool:
    """Is this medication line, eye and directions, exactly what the one sentence about the drug says of it?"""
    text = physician(transcript)
    named = _drugs(bound.get("drug") or "")
    if len(named) != 1 or bound.get("eye") not in ("OD", "OS", "OU"):
        return False
    rx = _known(named[0][2])
    about = [" ".join(text[s:e].split()) for s, e in sr.sentences(text) if rx.search(text[s:e])]
    line = prescription(named[0][2], about[0], text) if len(about) == 1 else None
    return bool(line and line["eye"] == bound["eye"] and line["sig"] == " ".join((bound.get("directions") or "").split()))


def on_the_list(more: dict, active, plan: str | None) -> bool:
    """"Continue latanoprost at bedtime both eyes." when the patient's list says exactly that already and the plan holds the words: the note
    loses nothing without a new prescription. Which line says the same is med_list's to judge."""
    from . import med_list
    lines = more.get("rx") or []
    flat = lambda t: " ".join(re.findall(r"[a-z0-9.%]*[a-z0-9%]", (t or "").lower()))  # noqa: E731
    if not lines or not active or not all(x["keeps"] and f" {flat(x['words'])} " in f" {flat(plan)} " for x in lines):
        return False
    meds = [SimpleNamespace(name=x["name"], eye=x["eye"], sig="" if x["sig"] in ("continue", "keep", "stay") else x["sig"]) for x in lines]
    return len(med_list.continued(list(active), meds)) == len(meds)
