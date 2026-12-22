"""The problem list after a signed visit: a diagnosis for the other eye is its own line; a new stage of the same disease in the same eye
replaces the old stage, which stays as history. Whenever that is not certain, both lines stay: two lines are clutter, a lost one is a missed disease.
Pure functions, used by /sign."""
import re

_EYE = {"1": "OD", "2": "OS", "3": "OU"}


def _stage(code: str | None, eye: str | None) -> tuple[str, str, str] | None:
    """(the disease, the eye, the stage) for codes that name one stage of one disease: glaucoma, macular degeneration, diabetic retinopathy.
    The eye the code names counts before the one picked beside it."""
    c = (code or "").replace(".", "").upper()
    if re.fullmatch(r"H40[3-6]\wX\w", c):                      # H40.31X2: glaucoma from an injury, right eye, moderate
        return c[:4], _EYE.get(c[4]) or eye or "NA", c[6]
    if re.fullmatch(r"H40[12]\w\w\w|H353[12]\w\w", c):       # H40.1132: open-angle, both eyes, moderate
        return c[:5], _EYE.get(c[5]) or eye or "NA", c[6]
    if re.fullmatch(r"E(08|09|10|11|13)3[2-5]\w\w", c):         # E11.3212: 32 mild, 33 moderate, 34 severe, 35 proliferative; then macular edema; then the eye
        return c[:4], _EYE.get(c[6]) or eye or "NA", c[4:6]
    return None


def _outdates(disease: str, new: str, old: str) -> bool:
    """The new stage says all the old one did, or what the old one said is over. Damage that does not heal is never lowered by a code:
    only the physician ends that line."""
    if disease[0] == "E":                                      # retinopathy can get better, but not once it was proliferative
        return old[0] != "5"
    known = lambda s: s != "0" and not (disease[:3] == "H40" and s == "4")   # 0 stage unspecified, glaucoma 4 stage cannot be determined
    if disease == "H3532":                                     # wet: 1 active, 2 inactive, 3 scar; a treated eye can become active again, a scar stays
        return known(new) and (old != "3" or new == "3")
    return known(new) and (not known(old) or new >= old)


def _covers(a: str | None, b: str | None) -> bool:
    """A line for eye a already says it for eye b."""
    return a == b or a == "OU" or "NA" in (a or "NA", b or "NA")


def confirms(active: list[dict], code: str, eye: str) -> dict | None:
    """The line that already says this diagnosis: the same code, or for a "stage unspecified" the line that has the stage."""
    new = _stage(code, eye)
    for p in active:
        was = _stage(p["code"], p["eye"])
        if p["code"] == code and _covers(*((was[1], new[1]) if new else (p["eye"], eye))):
            return p
        if new and was and was[0] == new[0] and new[0][0] == "H" and new[2] == "0" != was[2] and "NA" not in (new[1], was[1]) and _covers(was[1], new[1]):
            return p
    return None


def step(active: list[dict], code: str, eye: str) -> tuple[bool, list[dict]]:
    """(does this signed diagnosis need a line of its own, the lines it replaces). A line for both eyes is replaced only by a code for both eyes,
    and a code without an eye replaces nothing."""
    if confirms(active, code, eye):
        return False, []
    new, old = _stage(code, eye), [p for p in active if p["code"] == code and eye == "OU"]
    for p in active:
        was = _stage(p["code"], p["eye"])
        if new and was and p not in old and was[0] == new[0] and "NA" not in (new[1], was[1]) and new[1] in ("OU", was[1]) and _outdates(new[0], new[2], was[2]):
            old.append(p)
    return True, old
