"""Build an X12 837P (professional claim, 005010X222A1) for one signed encounter.

Covers the loops a single eye-clinic visit needs: submitter/receiver, billing provider,
subscriber (the patient, or whoever holds the plan), payer, claim (CLM + HI diagnoses), rendering provider,
the patient's other insurer (loop 2320) and one
service line per CPT code (SV1 with modifiers and diagnosis pointers). Real submission
also needs the clearinghouse's enrolment IDs, payer IDs from its list, and its 999/277CA
acknowledgements; those come with the clearinghouse contract.
"""
import datetime as dt
import re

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
    return re.sub(r"[\x00-\x1f^]", " ", str(v or "")).replace(SEG, " ").replace(ELEM, " ").replace(COMP, " ").upper().strip()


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


RELATION = {"spouse": "01", "child": "19", "other": "G8"}      # what the patient is to the person who holds the plan
MEDICARE = re.compile(r"[1-9][AC-HJKMNP-RT-Y][0-9AC-HJKMNP-RT-Y][0-9][AC-HJKMNP-RT-Y][0-9AC-HJKMNP-RT-Y][0-9][AC-HJKMNP-RT-Y]{2}[0-9]{2}")   # a Medicare number has this form and no other


def medicare(member) -> bool:
    return bool(MEDICARE.fullmatch(_clean(member).replace("-", "").replace(" ", "")))


def _sbr(rank: str, member, relation: str) -> list:
    # shortcut: everything but Medicare is called commercial, and Medicare paying second does not say why (SBR05); ask both before real claims go out
    return ["SBR", rank, relation, "", "", "", "", "", "", "MB" if medicare(member) else "CI"]


def _name(kind: str, last, first, member=None) -> list:
    return ["NM1", kind, "1", _clean(last), _clean(first), *(["", "", "", "MI", _clean(member)] if member is not None else [])]


def _other_insurer(rank: str, plan: dict, c: dict) -> list:
    """Loop 2320 / 2330: the patient's other plan; once it has paid (`paid` in it), also what it paid and what it left."""
    h = plan["holder"]
    segs = [_sbr(rank, plan["member"], RELATION[h["relation"]] if h else "18")]
    if "paid" in plan:
        # shortcut: the test clearinghouse gives one sum each; a real 835's CAS segments must be repeated unchanged
        segs += [["CAS", group, code, f"{float(x):.2f}"] for group, code, x in (("CO", "45", plan["adjustment"]), ("PR", "2", plan["share"])) if x]
        segs += [["AMT", "D", f"{float(plan['paid']):.2f}"], ["AMT", "EAF", f"{float(plan['share']):.2f}"]]
    segs += [["OI", "", "", "Y", "", "", "Y"], _name("IL", h["last_name"], h["first_name"], plan["member"] or "") if h else _name("IL", c["last_name"], c["first_name"], plan["member"] or ""),
             ["NM1", "PR", "2", _clean(plan["payer"]), "", "", "", "", "PI", _clean(plan["payer"])]]
    if "paid" in plan:
        segs += [["DTP", "573", "D8", plan["day"].strftime("%Y%m%d")]] + ([["REF", "F8", _clean(plan["number"])]] if plan["number"] else [])
    return segs


def build_837p(c: dict, control: int, sender_id: str = "AETHERISEHR", receiver_id: str = "CLEARINGHOUSE",
               now: dt.datetime | None = None) -> str:
    """c: claim + encounter + patient + clinic + provider fields (see worker.CLAIM_SQL). insurance_holder: whose plan it is, None = the patient's own.
    second: the plan that comes after this one; first: the plan that has paid already, so that this claim goes to the second insurer."""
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

    first, second, holder = c.get("first"), c.get("second"), c.get("insurance_holder")
    payer = ["NM1", "PR", "2", _clean(c["insurance_payer_id"]), "", "", "", "", "PI", _clean(c["insurance_payer_id"])]
    born = ["DMG", "D8", c["dob"].strftime("%Y%m%d"), c["sex"] or "U"]
    sbr = _sbr("S" if first else "P", c["insurance_member_id"], "" if holder else "18")
    if holder:      # 2000B whoever holds the plan, 2000C the patient
        insured = [["HL", "2", "1", "22", "1"], sbr, _name("IL", holder["last_name"], holder["first_name"], c["insurance_member_id"] or ""), payer,
                   ["HL", "3", "2", "23", "0"], ["PAT", RELATION[holder["relation"]]], _name("QC", c["last_name"], c["first_name"]), born]
    else:
        insured = [["HL", "2", "1", "22", "0"], sbr, _name("IL", c["last_name"], c["first_name"], c["insurance_member_id"] or ""), born, payer]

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
        *insured,
        ["CLM", str(c["claim_id"])[:20], total, "", "", f"11{COMP}B{COMP}{c['frequency_code']}", "Y", "A", "Y", "Y"],
        ["REF", "G1", c["prior_auth_number"]] if c["prior_auth_number"] else None,
        ["REF", "F8", c["original_ref"]] if c["original_ref"] else None,       # the payer's number of the claim this replaces
        ["HI", *[f"{'ABK' if i == 0 else 'ABF'}{COMP}{code}" for i, code in enumerate(dx)]] if dx else None,
        ["NM1", "82", "1", c["provider_last"], c["provider_first"], "", "", "", "XX", c["provider_npi"]],
        *(_other_insurer("P", first, c) if first else _other_insurer("S", second, c) if second else []),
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
    """X12 270 eligibility inquiry (005010X279A1) for one patient, on their own plan or somebody else's (insurance_holder),
    asking about service type 30 (health benefit plan coverage). p: patient + clinic fields."""
    now = now or dt.datetime.now(dt.timezone.utc)
    p = {k: _clean(v) if isinstance(v, str) else v for k, v in p.items()}
    d8, t4, ctl = now.strftime("%Y%m%d"), now.strftime("%H%M"), f"{control:09d}"
    holder = p.get("insurance_holder")
    body = [["ST", "270", "0001", "005010X279A1"], ["BHT", "0022", "13", str(control), d8, t4],
            ["HL", "1", "", "20", "1"], ["NM1", "PR", "2", p.get("insurance_payer_id") or "UNKNOWN", "", "", "", "",
                                         "PI", p.get("insurance_payer_id") or "UNKNOWN"],
            ["HL", "2", "1", "21", "1"], ["NM1", "1P", "2", p["clinic_name"], "", "", "", "", "XX", p["clinic_npi"]],
            ["HL", "3", "2", "22", "1" if holder else "0"], _name("IL", *((holder or p)[k] for k in ("last_name", "first_name")), p.get("insurance_member_id") or ""),
            ["DMG", "D8", str((holder or p)["dob"]).replace("-", "")],
            *([["HL", "4", "3", "23", "0"], _name("03", p["last_name"], p["first_name"]), ["DMG", "D8", str(p["dob"]).replace("-", "")]] if holder else []),
            ["DTP", "291", "D8", d8], ["EQ", "30"]]
    body.append(["SE", str(len(body) + 1), "0001"])
    env = [["ISA", "00", " " * 10, "00", " " * 10, "ZZ", sender_id.ljust(15), "ZZ", receiver_id.ljust(15),
            d8[2:], t4, "^", "00501", ctl, "0", "T", COMP],
           ["GS", "HS", sender_id, receiver_id, d8, t4, str(control), "X", "005010X279A1"]]
    segs = env + body + [["GE", "1", str(control)], ["IEA", "1", ctl]]
    return SEG.join(ELEM.join("" if v is None else str(v) for v in s) for s in segs) + SEG
