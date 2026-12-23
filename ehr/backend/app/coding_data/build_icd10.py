"""Makes icd10cm-2026-eye.tsv: the official ICD-10-CM codes an eye clinic uses (CDC/NCHS, a US government work, free to use), each with its official
name and the CDC's own other words for it (its "inclusion terms" and the names of the groups it belongs to: H40.0 "Glaucoma suspect"). A new release comes out every October (and April): install the newer package, run this again.

    python -m venv /tmp/icd && /tmp/icd/bin/pip install simple-icd-10-cm==1.5.0     # carries the CDC's April 2026 files unchanged
    /tmp/icd/bin/python app/coding_data/build_icd10.py
"""
import pathlib
import re

import simple_icd_10_cm as cm

KEEP = re.compile("|".join((
    r"H[0-5]", r"E(?:08|09|10|11|13)\.(?:3|65|8|9)", r"E05\.[09]", r"E50", r"S00\.[12]", r"S01\.1", r"S02\.(?:3|8)", r"S04\.0", r"S05", r"T15", r"T26", r"T85\.[23]", r"T86\.84",
    r"T37\.2X5", r"T38\.0X5", r"C69", r"C44\.1", r"C43\.1", r"C4A\.1", r"D03\.1", r"D04\.1", r"D09\.2", r"D18\.0", r"D22\.1", r"D23\.1", r"D31", r"D49\.[28]", r"D86\.[89]", r"A18\.5",
    r"A71", r"A74\.0", r"B00\.5", r"B02\.3", r"B30", r"B58\.0", r"B60\.1", r"G24\.5", r"G35", r"G43\.[1B]", r"G45\.3", r"G51\.[034]", r"G70\.0", r"G90\.2", r"G93\.2", r"I10", r"L71", r"L12\.1",
    r"M05\.9", r"M06\.9", r"M31\.[56]", r"M32\.9", r"M35\.[02]", r"L03\.213", r"L57\.0", r"L82\.1", r"L72\.0", r"B07\.8", r"B08\.1", r"B88\.0", r"P39\.1", r"M45\.9", r"Q1[0-5]", r"Q85\.0", r"Q87\.4", r"R42", r"R44\.1", r"R48\.3", r"R51", r"R73\.03", r"Z01\.0", r"Z09", r"Z13\.5",
    r"Z46\.0", r"Z48\.81", r"Z79\.(?:4|5|8)", r"Z82\.1", r"Z83\.51", r"Z85\.84", r"Z90\.01", r"Z94\.7", r"Z96\.1", r"Z97\.[03]", r"Z98\.(?:4|83)")))


def other_terms(code: str) -> list[str]:
    out, c = [], code
    while True:                                 # its own and those of the groups above it, up to the three-character category
        out += [t for t in cm.get_inclusion_term(c) if t not in out]
        if len(c) == 3:
            break
        c = cm.get_parent(c)
        if len(c) > 3 and not re.search(r"\b(?:other|unspecified)\b", name := cm.get_description(c), re.I) and name not in cm.get_description(code):
            out.append(name)
    return [re.sub(r"\s*\([^)]*\)", "", t).strip() for t in out]


rows = [(c, " ".join(cm.get_description(c).split()), "|".join(other_terms(c))) for c in cm.get_all_codes(True) if KEEP.match(c) and cm.is_leaf(c)]
path = pathlib.Path(__file__).with_name("icd10cm-2026-eye.tsv")
path.write_text("".join("\t".join(r) + "\n" for r in rows), encoding="utf-8")
print(len(rows), "codes,", path.stat().st_size // 1024, "KB")
