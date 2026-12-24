"""Build an X12 837P (professional claim, 005010X222A1) for one signed encounter.

Covers the loops a single eye-clinic visit needs: submitter/receiver, billing provider,
subscriber = patient (self), payer, claim (CLM + HI diagnoses), rendering provider and one
service line per CPT code (SV1 with modifiers and diagnosis pointers). Real submission
also needs the clearinghouse's enrolment IDs, payer IDs from its list, and its 999/277CA
acknowledgements; those come with the clearinghouse contract.
"""
import datetime as dt

from . import coding

SEG, ELEM, COMP = "~", "*", ":"
ANY_DRUG = ("J3490", "J3590", "J7999")   # "not otherwise classified": the line must name the drug


def line_charge(line: dict, fees: dict, back=False) -> float:
    """Raises when nobody priced it. Lines from before migration 041 carry no charge: they keep the fee they always had, if there was one.
    `back`: a claim that takes a paid one back repeats what was sent, at $0 too."""
    if "charge" in line:
        if line["charge"] is None:
            raise ValueError(f"no price for {line['code']}")
        return float(line["charge"])
    if line["code"] not in fees and line["code"] != "99024" and not back:
        raise ValueError(f"no price for {line['code']}")
    return float(fees.get(line["code"], 0))


def _clean(v) -> str:
    """X12 separators may not appear inside values."""
    return str(v or "").replace(SEG, " ").replace(ELEM, " ").replace(COMP, " ").upper().strip()


OTHER_EYE = {"RT": "OS", "E3": "OS", "E4": "OS", "LT": "OD", "E1": "OD", "E2": "OD"}   # E1-E4: eyelids, 1-2 left, 3-4 right


def _pointers(line: dict, eyes: list[str]) -> str:
    """Which of the claim's diagnoses explain this line (SV107, up to 4, the most relevant first). A line on one eye never
    points at the other eye's diagnosis: payers deny an injection of the right eye for a disease of the left."""
    other = {OTHER_EYE[m] for m in line["modifiers"] if m in OTHER_EYE} or {"OD": {"OS"}, "OS": {"OD"}}.get(line.get("eye"), set())   # a drug line has no -RT / -LT
    fits = [i for i, e in enumerate(eyes, 1) if len(other) != 1 or e not in other]
    if len(other) == 1:   # that eye's own diagnoses before those of no eye (diabetes); stable, so the claim's order holds
        fits.sort(key=lambda i: eyes[i - 1] == "NA")
    # none fits: the biller was warned (scribe.claim_warnings) and approved it, and SV107 may not be empty
    return COMP.join(map(str, (fits or range(1, len(eyes) + 1))[:4])) or "1"


def build_837p(c: dict, control: int, sender_id: str = "AETHERISEHR", receiver_id: str = "CLEARINGHOUSE",
               now: dt.datetime | None = None) -> str:
    """c: claim + encounter + patient + clinic + provider fields (see worker.CLAIM_SQL)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    c = {k: _clean(v) if isinstance(v, str) else v for k, v in c.items()}   # free text can't break segments
    d8, t4 = now.strftime("%Y%m%d"), now.strftime("%H%M")
    ctl = f"{control:09d}"
    dx = [_clean(x["code"]).replace(".", "") for x in c["icd10_codes"]][:12]
    names = coding.icd10(c["date_of_service"])
    eyes = [coding.eye({"icd10": names}, x) for x in c["icd10_codes"][:12]]
    lines = c["cpt_codes"]
    total = f"{float(c['total_charges']):.2f}"
    charge = [line_charge(x, c["fees"], c["frequency_code"] == "8") for x in lines]
    if f"{sum(charge):.2f}" != total and c["frequency_code"] != "8":
        raise ValueError(f"the lines come to {sum(charge):.2f}, the claim says {total}")

    body = [
        ["ST", "837", "0001", "005010X222A1"],
        ["BHT", "0019", "00", str(c["claim_id"])[:30], d8, t4, "CH"],
        ["NM1", "41", "2", c["clinic_name"], "", "", "", "", "46", sender_id],        # 1000A submitter
        ["PER", "IC", "BILLING OFFICE", "TE", "0000000000"],
        ["NM1", "40", "2", receiver_id, "", "", "", "", "46", receiver_id],          # 1000B receiver
        ["HL", "1", "", "20", "1"],                                                  # 2000A billing provider
        ["NM1", "85", "2", c["clinic_name"], "", "", "", "", "XX", c["clinic_npi"]],
        ["N3", c["address_line"]], ["N4", c["city"], c["state"], (c["zip"] or "").replace("-", "")],
        ["REF", "EI", (c["tax_id"] or "").replace("-", "")],
        ["HL", "2", "1", "22", "0"],                                                 # 2000B subscriber
        ["SBR", "P", "18", "", "", "", "", "", "", "CI"],
        ["NM1", "IL", "1", c["last_name"], c["first_name"], "", "", "", "MI", c["insurance_member_id"]],
        ["DMG", "D8", c["dob"].strftime("%Y%m%d"), c["sex"] or "U"],
        ["NM1", "PR", "2", c["insurance_payer_id"], "", "", "", "", "PI", c["insurance_payer_id"]],
        ["CLM", str(c["claim_id"])[:20], total, "", "", f"11{COMP}B{COMP}{c['frequency_code']}", "Y", "A", "Y", "Y"],
        ["REF", "G1", c["prior_auth_number"]] if c["prior_auth_number"] else None,
        ["REF", "F8", c["original_ref"]] if c["original_ref"] else None,       # the payer's number of the claim this replaces
        ["HI", *[f"{'ABK' if i == 0 else 'ABF'}{COMP}{code}" for i, code in enumerate(dx)]] if dx else None,
        ["NM1", "82", "1", c["provider_last"], c["provider_first"], "", "", "", "XX", c["provider_npi"]],
    ]
    for n, line in enumerate(lines, 1):
        mods = [_clean(m) for m in line["modifiers"][:4]]
        # a code for "any other drug" says nothing by itself: the line names the drug (SV101-7)
        proc = COMP.join(["HC", _clean(line["code"]), *mods, *([*[""] * (4 - len(mods)), _clean(line["description"])[:80]] if line["code"] in ANY_DRUG else [])])
        body += [["LX", str(n)],
                 ["SV1", proc, f"{charge[n - 1]:.2f}", "UN", str(line.get("units", 1)), "", "", _pointers(line, eyes)],
                 ["DTP", "472", "D8", c["date_of_service"].strftime("%Y%m%d")]]
    body = [s for s in body if s]
    body.append(["SE", str(len(body) + 1), "0001"])

    env = [["ISA", "00", " " * 10, "00", " " * 10, "ZZ", sender_id.ljust(15), "ZZ", receiver_id.ljust(15),
            d8[2:], t4, "^", "00501", ctl, "0", "T", COMP],      # T = test indicator, never P here
           ["GS", "HC", sender_id, receiver_id, d8, t4, str(control), "X", "005010X222A1"]]
    tail = [["GE", "1", str(control)], ["IEA", "1", ctl]]
    segs = env + body + tail
    return SEG.join(ELEM.join("" if v is None else str(v) for v in s) for s in segs) + SEG


def build_270(p: dict, control: int, sender_id: str = "AETHERISEHR", receiver_id: str = "CLEARINGHOUSE",
              now: dt.datetime | None = None) -> str:
    """X12 270 eligibility inquiry (005010X279A1) for one patient who is their own subscriber,
    asking about service type 30 (health benefit plan coverage). p: patient + clinic fields."""
    now = now or dt.datetime.now(dt.timezone.utc)
    p = {k: _clean(v) if isinstance(v, str) else v for k, v in p.items()}
    d8, t4, ctl = now.strftime("%Y%m%d"), now.strftime("%H%M"), f"{control:09d}"
    body = [["ST", "270", "0001", "005010X279A1"], ["BHT", "0022", "13", str(control), d8, t4],
            ["HL", "1", "", "20", "1"], ["NM1", "PR", "2", p.get("insurance_payer_id") or "UNKNOWN", "", "", "", "",
                                         "PI", p.get("insurance_payer_id") or "UNKNOWN"],
            ["HL", "2", "1", "21", "1"], ["NM1", "1P", "2", p["clinic_name"], "", "", "", "", "XX", p["clinic_npi"]],
            ["HL", "3", "2", "22", "0"], ["NM1", "IL", "1", p["last_name"], p["first_name"], "", "", "", "MI",
                                          p.get("insurance_member_id") or ""],
            ["DMG", "D8", str(p["dob"]).replace("-", "")], ["DTP", "291", "D8", d8], ["EQ", "30"]]
    body.append(["SE", str(len(body) + 1), "0001"])
    env = [["ISA", "00", " " * 10, "00", " " * 10, "ZZ", sender_id.ljust(15), "ZZ", receiver_id.ljust(15),
            d8[2:], t4, "^", "00501", ctl, "0", "T", COMP],
           ["GS", "HS", sender_id, receiver_id, d8, t4, str(control), "X", "005010X279A1"]]
    segs = env + body + [["GE", "1", str(control)], ["IEA", "1", ctl]]
    return SEG.join(ELEM.join("" if v is None else str(v) for v in s) for s in segs) + SEG
