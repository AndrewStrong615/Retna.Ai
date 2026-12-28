"""What a misspelled drug name in an allergy may mean: one reading for the allergy list (cds.allergy_match) and for what was said (said_risks.allergies: the dictation, words told to the
assistant, calls, notes for the next visit).

"Allergic to brimonadine" warned on the list and not when it was said; "keflx" and "sufla" warned nowhere. Counting may be generous, so every name that may be meant counts until somebody
says which, and the warning always shows the word as it was written. Only where an allergy is spoken of: in a prescription a word nobody knows stays unknown.

A word is never respelled when it is a word: ordinary English, the words of an eye exam, a real name of another medicine (coding_data/other_drugs.txt, look_up_names.THEMSELVES) or a common
thing people are allergic to (THINGS). A new real name goes there, never into a rule."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from . import drug_labels as labels, look_up_names

# what people are allergic to and what stands beside it on a list: no drug, and nothing the drug check has to read
THINGS = set("""latex tape adhesive bandage bandaid bandaids nickel cobalt chrome metal metals gold silver copper zinc cat cats dog dogs horse horses pet pets dander feather feathers wool dust mite mites pollen pollens mold molds mould grass grasses tree trees weed weeds ragweed oak cedar birch juniper
    hay fever seasonal environmental outdoor bee bees wasp wasps hornet hornets ant ants sting stings venom insect insects mosquito mosquitoes food foods shellfish seafood fish shrimp crab lobster iodide peanut peanuts nut nuts almond almonds cashew cashews walnut walnuts pecan pecans hazelnut pistachio pistachios
    egg eggs milk dairy cheese lactose casein whey soy soya gluten wheat corn oat oats rice barley rye sesame mustard cinnamon garlic onion onions pepper peppers tomato tomatoes potato strawberry strawberries berry berries kiwi mango mangoes banana bananas avocado avocados pineapple peach peaches apple apples melon
    citrus orange oranges lemon lemons chocolate cocoa coconut wine beer alcohol beef pork chicken meat msg dye dyes contrast perfume perfumes fragrance fragrances soap detergent bleach shampoo makeup mascara cosmetics lotion sunscreen nail polish henna formaldehyde lanolin balsam peru rubber plastic plastics silicone sun sunlight
    heat cold nkda nka anaphylaxis angioedema urticaria hives rash rashes itching swelling bronchospasm cephalgia cephalic environment medicine medicines antibiotic antibiotics anesthetic anesthetics anesthesia anaesthesia vaccine vaccines flu insulin blood plasma transfusion saline plants plant poison ivy sumac
    green silk steri strip strips steristrips paper dermabond chloraprep hibiclens statin statins opioid opioids opiate opiates narcotic narcotics
    ophthalmics ophthalmic topicals systemic intolerant intolerance intolerances sensitivity sensitivities unknown reaction reactions childhood infancy pruritus erythema dyspnea edema oedema syncope tachycardia hypotension""".split())
# words that are close to a drug and are no misspelling of it; tests/test_spelling.py lists what else a dictionary of 275,000 words brings
WORDS = set("""alkaline alanine allegory allegro amphoteric anvil aspire aspired aspires aspiring augment augmented augmenting augments bacilli banco betaine bereave broadway bromate bromide bromine canapes cataplasm chlorotic clarion cleve cobra cocaine codling collard corey corer cortisol cougars cysteine cytokine deflex
    elderly enteral erythroid eyelet fluoresce fluorescence fluorescent fluorescing florets glyceride glycerol genomic glycemia glycemic gnostic hydroxylase infernal inflamable inflame inflames iodates iodized iodize kalium laisse luminal luminant margarine mavis mayos melodica microlite mitosis morpheme morphing narco nephron neurotic
    outpress overrate overlate paginate palmate palpate parasol paseo pathway penciler penicillium photonic phosphate phosphine phospholipid photopic pinnate polyuria preparative prescriptive preservation preservative preventative profane proline propane propense protonic pronate ptomaine rayon reticent rifampicin rifamycin septa
    spheroid sprig sprit steroidal sterols streptolysin streptomyces sulfide sulfides sulfone sulfones supra tetracyclic tornado tryptic tropical tropine ultra unsaid vising viscaria xylenol""".split())
_WORD = re.compile(r"[a-z]+", re.I)
_FIRST = {"k": "c", "q": "c", "p": "p", "f": "p", "z": "s", "x": "s", "i": "e", "y": "e"}      # heard alike: "ophloxacin" is no first letter, but "kosopt", "zulfa"
# "alergic", "allegic", "allergys", "alergies"
_ALLERGIC = re.compile(r"\b(?!allergi(?:c|es)\b|allergy\b)a(?:l+[eui]?r+[eg]*g?|l+e?g+|r?l+er)(ic|ick|ik|y|ys|ies|ie|ey|c)\b", re.I)      # "alergic", "allegic", "alregy", "allergys"


def _allergic(m: re.Match) -> str:
    w = m[0].lower()
    right = "allergic" if w[-1] in "ck" else "allergies" if w.endswith("s") else "allergy"
    return right.capitalize() if m[0][0].isupper() else right


def allergic(text: str) -> str:
    """"alergic", "allegy": the word itself is often the misspelled one, and then nothing behind it was read."""
    return _ALLERGIC.sub(_allergic, text)


# The diseases that matter most to the drug checks, as they come out of a quick hand. A closed list: "heart blockage" and "asthenia" are other diseases.
_ILL = [(right, re.compile(rf"\b(?:{wrong})\b", re.I)) for right, wrong in (
    ("asthma", "asthema|asthama|astma|athsma|athma|asma|asthmna|ashtma|azthma|asthmah|asmtha|astham|assthma|asthsma|ashma|asthm"), ("asthmatic", "asthamatic|astmatic|athsmatic|asmatic|ashtmatic"),
    ("emphysema", "emphys[ie]?ma|emphesema|emphazema|emphizema|emphisema|emphyzema|emfysema|enphysema|emphsema|emphasema"), ("bronchitis", "bronchitus|bronkitis|bronchitits|bronchities"),
    ("heart block", "(?:heart|hart) (?:blok|blocc|bloc)|hart block|heartblok"), ("bradycardia", "brad[iy]card[iey]a|bradicardia|bradycardea"),
    ("dialysis", "dial[iy]s[iye]s|dyal[iy]s[iye]s|dialasis|dialisys|dialysys|diaylsis|dyalisis|dialysus|dialsis|dialyis"), ("hemodialysis", "hemodial[iy]s[ie]s|hemodyal[iy]s[ie]s"),
    ("myasthenia", "myasth?[eai]?nia|miasthenia|myesthenia|myasthena|mysthenia|myasthinia|myasthemia|myastheina|myasteni[ac]"), ("myasthenia gravis", "myasthenia (?:graves|gravice|gravus|gravies)"),
    ("narrow angle", "narow angle|narrow angel|narow angel|narrow angl"), ("narrow angles", "narow angles|narrow angels|narow angels|narrow angels"), ("angle closure", "angel closure|angle clousure|angle closer glaucoma"),
    *((f"{x} failure", f"{y} (?:falure|failiure|faliure|failer|failur)|(?:{y2}) failure") for x, y, y2 in (("kidney", "kidne?y", "kidny|kideny|kidnee"), ("renal", "renal", "reanal|renel"), ("heart", "heart", "haert|hart"), ("liver", "liver", "livre|livver"))))]
_ANY_ILL = re.compile("|".join(rx.pattern for _, rx in _ILL), re.I)


@lru_cache(512)
def illness(text: str) -> str:
    """"asthema", "dyalisis", "narow angle": the disease itself, for the drug checks. Everything else stays letter for letter."""
    if _ANY_ILL.search(text):
        for right, rx in _ILL:
            text = rx.sub(lambda m: right.capitalize() if m[0][0].isupper() else right, text)      # noqa: B023
    return text


@lru_cache(1)
def _vocabulary() -> dict[str, frozenset]:
    """name -> what it means, so that two names of one drug are one answer."""
    from . import cds, said_risks
    return {n: cds.NAMES.get(n, frozenset([n])) for n in {*cds.NAMES, *said_risks.KNOWN} if n.isalpha() and len(n) > 4}


# misspellings that the drug table knows as names: a word may be near them, but the name that is shown is the right one
_RIGHT = {w: right for right, wrong in (("penicillin", "pencilin penicilin pencillin"), ("vabysmo", "vabismo vabysimo"), ("avastin", "avastan avasten avastine avistan"), ("eylea", "eilea elyea eyela eyelea eylia eylya"), ("gentamicin", "gentamycin"),
                                         ("ibuprofen", "ibuprophen"), ("beovu", "beouvu beovue"), ("betadine", "betadene betadyne"), ("iodine", "iodone")) for w in wrong.split()}


@lru_cache(1)
def _by_length() -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for n in sorted(_vocabulary()):
        out.setdefault(len(n), []).append(n)
    return out


@lru_cache(4096)
def _names_of(first: str) -> list[str]:
    return sorted(n for n in _vocabulary() if n.startswith(first))


@lru_cache(1)
def _real() -> frozenset:
    lines = (Path(__file__).parent / "coding_data" / "other_drugs.txt").read_text(encoding="utf-8").splitlines()
    return frozenset(w.lower() for x in lines if not x.startswith("#") for w in _WORD.findall(x)) | look_up_names.THEMSELVES


def _off(a: str, b: str, most: int) -> int:
    """Letters wrong, missing, extra or swapped between two words; most + 1 when there are more."""
    before, last = None, list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            row.append(min(last[j] + 1, row[-1] + 1, last[j - 1] + (x != y), before[j - 2] + 1 if before and j > 1 and x == b[j - 2] and a[i - 2] == y else 99))
        if min(row) > most:
            return most + 1
        before, last = last, row
    return last[-1]


@lru_cache(8192)
def strange(word: str) -> bool:
    """A word that is no word we know: neither a drug the check reads, nor another medicine, nor English."""
    from . import cds, own_words, said_risks
    w = word.lower()
    if len(w) < 4 or not w.isalpha() or w in THINGS or w in WORDS or w in _real() or w in said_risks.KNOWN or w in said_risks.SAME or w in cds.OTHER or w in cds.NAMES:
        return False
    if any(r.fullmatch(w.replace("sulph", "sulf")) for r in cds._BOTTLE.values()):
        return False
    return not own_words._is_word(w, own_words._common()) and not own_words._is_word(w, own_words._ordinary())


@lru_cache(8192)
def meant(word: str) -> tuple[tuple[str, ...], bool]:
    """(the drugs this misspelled word may stand for, is it surely the one). One letter off a name that nothing else is close to is sure; two letters off, or two drugs that fit, is a question."""
    w = word.lower()
    if len(w) < 5 or not strange(w):
        return (), False
    near: dict[int, dict[frozenset, str]] = {}
    for n in range(len(w) - 3, len(w) + 4):
        for name in _by_length().get(n, ()):
            most = 3 if min(len(w), n) > 10 else 2 if min(len(w), n) > 6 else 1
            if abs(n - len(w)) > most or (_FIRST.get(w[0], w[0]) != _FIRST.get(name[0], name[0]) and most > 1 and w[1:] != name[1:] and w != name[1:]):
                continue
            if (d := _off(w, name, most)) <= most:
                near.setdefault(d, {}).setdefault(_vocabulary()[name], name)
    best = min(near, default=0)
    begun = {_vocabulary()[n]: n for n in reversed(_names_of(w[:3])) if n.startswith(w)}      # "clinda", "levaq"
    if len(begun) == 1 and best != 1:
        return tuple(begun.values()), False
    names = tuple(dict.fromkeys(_RIGHT.get(n, n) for n in near[best].values())) if near else ()
    sure = best == 1 and len(names) == 1 and not any(abs(len(x) - len(w)) < 2 and _off(w, x, 1) < 2 for x in _real() if x not in _vocabulary())      # "penicilamin": a medicine that is not compared may be meant as well
    return (names, sure) if len(names) < 4 else ((), False)


# what a drug did or how sure somebody is, never a name of one: "wheezing", "swelled", "supposedly", "headache"
_NO_NAME = re.compile(r"\w+(?:ing|ed|ly|ness|ache|aches|itis|osis|emia|uria|algia|pnea|ea|eous|iness|ells?|ions?|ients?)|vesicles?|tendons?|dizzy|corr|gi|sob|hx|dx|rxn|unk|abx", re.I)


def unreadable(text: str) -> list[str]:
    """The words of an allergy nobody here can read: none we know, and none that may be a slip of a drug."""
    return [w for w in _WORD.findall(text or "") if strange(w) and not meant(w)[0] and not _NO_NAME.fullmatch(w)]


def variants(text: str) -> list[tuple[str, dict[str, tuple[str, bool]]]]:
    """The text as it may be meant, [(text, {name: (as written, sure)})]: none when nothing in it is misspelled, two when a word may be two drugs."""
    swaps = {w: found for w in dict.fromkeys(_WORD.findall(text or "")) if (found := meant(w))[0]}
    out = []
    for k in range(max((len(names) for names, _ in swaps.values()), default=0)):
        pick = {w: names[min(k, len(names) - 1)] for w, (names, _) in swaps.items()}
        out.append((_WORD.sub(lambda m: pick.get(m[0], m[0]), text), {n: (w, swaps[w][1]) for w, n in pick.items()}))      # noqa: B023
    return out
