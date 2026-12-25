"""Reading the files of an old system (bring_over.py): bytes to rows, columns to meanings, one cell to one value. No database, no decisions about charts.

The danger is not a file that cannot be read but one that is read wrongly: day and month the wrong way round, a comma that moves every cell by one, letters in another
alphabet. So nothing here guesses. A value that is not surely understood raises Unread with the reason in plain words, and the row waits for a person."""
import codecs
import csv
import datetime as dt
import re
import unicodedata

from .patients import MONTHS, plain
from .scribe_review import sides
from .textcheck import trim


class Unread(ValueError):
    """Why this cell, row or file cannot be brought in, as the administrator reads it."""


class Waits(Unread):
    """Nothing is wrong with this row: it hangs on a question that is open on the page."""


# ---------- bytes to rows ----------

MAX_ROWS = 60_000
_MANGLED = re.compile("\ufffd|Ã[\x80-\xbf\u0152-\u2122]|â€|Â[\xa0-\xbf]")      # "MÃ¼ller": the file was saved once too often with the wrong alphabet
_ODD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")
_NOT_WINDOWS = re.compile("[\u0160\u0161\u017d\u017e\u0178\u0152\u0153\xa0]")      # Š, ž, Ÿ ...: in the old Windows alphabet the places where a Mac or DOS file has its é, ü and á


def _byte(c: str) -> bytes:
    try:
        return c.encode("cp1252")
    except UnicodeEncodeError:
        return bytes([ord(c)])      # ValueError: a letter the old Windows alphabet does not have (Đỗ, Wałęsa, 王). It was read rightly


def twice(text: str) -> bool:
    """"NguyÃ¡Â»â€¦n", "WaÅ‚Ä™sa": letters that were saved as UTF-8 and read with another alphabet. Read back the other way they make sense; real accents beside each other never do."""
    for run in re.findall(r"[^\x00-\x7f]{2,}", text):
        try:
            b"".join(map(_byte, run)).decode("utf-8")
            return True
        except ValueError:
            pass
    return False


def text_of(data: bytes) -> tuple[str, bool]:
    """(the words of the file, was its alphabet guessed). Excel on Windows writes UTF-8, UTF-16 or the old Windows alphabet, and does not say which."""
    guessed = False
    if data[:4] == b"PK\x03\x04" or data[:8] == bytes.fromhex("d0cf11e0a1b11ae1"):
        raise Unread("This is an Excel file. Open it, choose \"Save as\" and then \"CSV UTF-8\", and choose that file here.")
    if data[:5] == b"%PDF-":
        raise Unread("This is a PDF. The old system has to write a CSV file.")
    if data[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        text = data.decode("utf-16", errors="replace")
    else:
        if b"\0" in data[:4000]:
            raise Unread("This is not a text file. The old system has to write a CSV file.")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as x:
            # a file that breaks off inside a letter is still UTF-8: its last row says so
            guessed = x.start < len(data) - 3
            text = data.decode("cp1252" if guessed else "utf-8-sig", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n"), guessed


def delimiter_of(lines: list[str]) -> str:
    """The sign between the cells: the one that makes a heading we know out of one of the first lines, else the one that cuts most of them into the same number of cells."""
    known = {sign: max((sum(_squash(c) in HEADINGS for c in cells(line, sign)) for line in lines[:15]), default=0) for sign in (",", ";", "\t", "|")}
    if max(known.values()) > 1 and list(known.values()).count(max(known.values())) == 1:
        return max(known, key=known.get)
    best = (0, 0, ",")
    for sign in (",", ";", "\t", "|"):
        counts = [len(cells(line, sign)) for line in lines[:50] if line.strip()]
        n = max(set(counts), key=lambda c: (counts.count(c), c), default=1)
        best = max(best, (counts.count(n) if n > 1 else 0, n, sign), key=lambda x: x[:2])
    return best[2]


_EXCEL = re.compile(r'^="?([^"]*)"?$')      # ="02139": written so that Excel keeps the zero


def cells(record: str, sign: str) -> list[str]:
    try:
        return [_EXCEL.sub(r"\1", trim(c)) for c in next(csv.reader(record.split("\n") if "\n" not in record else [x + "\n" for x in record.split("\n")], delimiter=sign), [])]
    except csv.Error:
        return [record]


def width_of(rows: list) -> int:
    """How many cells most rows have."""
    n = [len(r) for r in rows if r and len(r) > 1]
    return max(set(n), key=lambda x: (n.count(x), x), default=0)


def records(text: str, sign: str):
    """(number of the row as a spreadsheet counts it, cells, the lines as they stand). A quotation mark that is opened and never closed would swallow everything
    behind it, and nobody would hear of the lost rows. So a row that runs over several lines counts only if it has as many cells as the heading and no line in it looks like
    a row of its own; else its first line is a row that cannot be read, and reading goes on with the next one."""
    lines, i, n = text.split("\n"), 0, 0
    width = width_of([cells(x, sign) for x in lines[:60] if x.count('"') % 2 == 0])
    while i < len(lines):
        line = lines[i]
        n += 1
        if not line.strip():
            i += 1
            continue
        j, quotes = i, line.count('"')
        while quotes % 2 and j + 1 < len(lines) and j - i < 50:
            j += 1
            quotes += lines[j].count('"')
        whole = "\n".join(lines[i:j + 1])
        row = cells(whole, sign)
        if j > i and (quotes % 2 or width and (len(row) != width or any(len(cells(x, sign)) >= max(3, width - 1) for x in lines[i + 1:j + 1]))):
            whole, row, j = line, None, i
        elif quotes % 2:
            row = None
        yield n, row, whole
        i = j + 1


# ---------- columns to meanings ----------

KINDS = {"patients": "Patients", "appointments": "Bookings", "allergies": "Allergies", "medications": "Medicines", "problems": "Diagnoses"}

# field: (what it is called on the page, headings that surely mean it, best first). Compared without spaces, signs and capitals, with or without "patient" in front.
_WHO = {
    "number": ("Patient number", "patientid patientnumber patientno mrn medicalrecordnumber medicalrecordno medrecnbr medrecno medrecnumber chartnumber chartno chartid chart patid ptid patnum patientnbr ptnumber accountnumber accountno acctnumber acctno acct account externalid personid personnumber personnbr clientid"),
    "name": ("Whole name", "patientname fullname patientfullname name patient ptname"),
    "last": ("Last name", "lastname lname last surname familyname patientlastname patientlast legallastname"),
    "first": ("First name", "firstname fname first givenname forename patientfirstname patientfirst legalfirstname"),
    "middle": ("Middle name", "middlename middle mi middleinitial mname middleinit"),
    "suffix": ("Jr., Sr.", "suffix namesuffix generation"),
    "dob": ("Birthday", "dateofbirth dob birthdate birthday bdate birth patientdob"),
}
_PLAN = {
    "payer": ("payer ID", "payerid insurancepayerid insurerid electronicpayerid edipayerid payernumber"),
    "payer_name": ("insurer's name", "insurance insurancename insurancecompany insurancecompanyname insurer insurername carrier carriername payer payername plan planname insuranceplan insuranceplanname insurancecarrier"),
    "member": ("member number", "memberid membernumber memberno policynumber policyno policyid policy insuranceid insurancenumber insurancememberid subscriberid subscribernumber insuredid certificatenumber hicn mbi"),
    "relation": ("who holds the plan (self, spouse, child)", "relationship relationshiptoinsured relationshiptosubscriber patientrelationshiptoinsured patientrelationship patientrelationtoinsured relationtoinsured relationtosubscriber insuredrelationship subscriberrelationship reltoinsured reltosubscriber patientrel patientrelation relationshiptopolicyholder"),
    "holder_name": ("holder's whole name", "subscribername insuredname policyholder policyholdername subscriber insured guarantorinsured"),
    "holder_last": ("holder's last name", "subscriberlastname insuredlastname policyholderlastname subscriberlast insuredlast"),
    "holder_first": ("holder's first name", "subscriberfirstname insuredfirstname policyholderfirstname subscriberfirst insuredfirst"),
    "holder_dob": ("holder's birthday", "subscriberdob insureddob policyholderdob subscriberdateofbirth insureddateofbirth subscriberbirthdate insuredbirthdate policyholderdateofbirth"),
}
_ONE = "primary primaryinsurance ins1 insurance1 firstinsurance prim pri".split()
_TWO = "secondary secondaryinsurance ins2 insurance2 secondinsurance sec".split()

FIELDS: dict[str, dict[str, tuple[str, str]]] = {
    "patients": {
        **_WHO, "number": (_WHO["number"][0], _WHO["number"][1] + " id"),
        "sex": ("Sex", "sex gender patientsex patientgender birthsex sexatbirth legalsex mf"),
        "phone": ("Phone", "phone phonenumber mobile mobilephone cell cellphone cellular mobilenumber cellnumber primaryphone homephone hometelephone phonehome phonemobile phonecell telephone tel phone1 preferredphone home hphone cphone homeph cellph mobilephonenumber cellphonenumber homephonenumber"),
        "email": ("E-mail", "email emailaddress mail"),
        "address": ("Address", "address address1 addressline1 street streetaddress homeaddress addr1 addr mailingaddress addressline"),
        "address2": ("Address, second line", "address2 addressline2 addr2 apt unit apartment suite"),
        "city": ("City", "city town homecity"), "state": ("State", "state st province homestate"), "zip": ("Zip", "zip zipcode postalcode postcode homezip"),
        "emergency": ("Emergency contact", "emergencycontact emergencycontactname emergency"),
        "language": ("Language", "language preferredlanguage primarylanguage lang"),
        "interpreter": ("Interpreter needed", "interpreter needsinterpreter interpreterneeded interpreterrequired"),
        **{f"{k}": (f"First insurer: {label}", words) for k, (label, words) in _PLAN.items()},
        **{f"{k}2": (f"Second insurer: {label}", "") for k, (label, _) in _PLAN.items()},
        "pcp": ("Primary care doctor", "pcp primarycare primarycareprovider primarycarephysician primarycaredoctor pcpname familydoctor"),
        "referring": ("Referring doctor", "referringprovider referringphysician referringdoctor referredby referring referringname refphysician"),
        "died": ("Died", "deceased dateofdeath deathdate died dod isdeceased deceaseddate datedeceased vitalstatus dead"),
        "status": ("Status", "status patientstatus active isactive"),
        "allergies": ("Allergies, as a list", "allergies allergy drugallergies allergylist knownallergies"),
        "medications": ("Medicines, as a list", "medications medicines currentmedications meds medicationlist currentmeds drugs"),
        "problems": ("Diagnoses, as a list", "problems diagnoses problemlist activeproblems conditions diagnosis"),
    },
    "appointments": {
        **_WHO,
        "day": ("Day", "appointmentdate apptdate appointmentday visitdate scheduleddate dateofappointment appointmentdatetime apptdatetime scheduledstart startdatetime starttimestamp startsat startdate servicedate dateofservice datetime start starts date appointment appt"),
        "time": ("Time", "appointmenttime appttime starttime scheduledtime visittime timeofappointment begintime time"),
        "doctor": ("Doctor", "provider providername doctor doctorname physician physicianname resource resourcename renderingprovider appointmentprovider scheduledprovider scheduledwith with md"),
        "reason": ("Reason", "reason reasonforvisit appointmentreason appointmenttype appttype type visittype visitreason chiefcomplaint purpose description apptreason"),
        "note": ("Note", "notes note comments comment appointmentnotes appointmentcomment"),
        "status": ("Status", "appointmentstatus apptstatus visitstatus bookingstatus status"),
        "off": ("Called off", "cancelled canceled iscancelled iscanceled canceldate cancelleddate canceleddate cancellationdate datecancelled datecanceled noshow isnoshow deleted isdeleted void voided"),
    },
    "allergies": {
        **_WHO,
        "substance": ("Allergic to", "allergen allergenname allergy allergyname substance allergies allergydescription agent drug drugname medication drugallergy drugallergies causativeagent description"),
        "reaction": ("Reaction", "reaction reactions allergyreaction reactiondescription symptoms manifestation"),
        "severity": ("Severity", "severity reactionseverity allergyseverity criticality"),
        "status": ("Status", "allergystatus clinicalstatus status verificationstatus"), "active": ("Active, yes or no", "active isactive"),
        "ended": ("Ended", "enddate inactivedate inactivateddate dateinactivated inactive isinactive dateended ended deactivated deactivateddate resolved resolveddate deleted isdeleted deleteddate enteredinerror refuted"),
    },
    "medications": {
        **_WHO,
        "drug": ("Medicine", "medication medicationname medicine drug drugname med medname medications drugdescription medicationdescription rx prescription name"),
        "strength": ("Strength", "strength dose dosage dosestrength drugstrength concentration"), "units": ("Unit of the dose", "units unit doseunit doseunits uom"),
        "eye": ("Eye", "eye eyes laterality side site"),
        "route": ("Route", "route routeofadministration"),
        "sig": ("Directions", "sig directions instructions signatura patientinstructions sigtext directionsforuse"),
        "often": ("How often", "frequency howoften freq"),
        "status": ("Status", "medicationstatus medstatus rxstatus prescriptionstatus status"), "active": ("Active, yes or no", "active isactive current iscurrent"),
        "ended": ("Ended", "enddate stopdate stoppeddate datestopped discontinueddate discontinued discontinuedate isdiscontinued dcdate datediscontinued dateended ended stopped inactive isinactive inactivedate deleted isdeleted deleteddate enteredinerror"),
    },
    "problems": {
        **_WHO,
        "description": ("Diagnosis", "diagnosis diagnosisname diagnosisdescription problem problemname problemdescription description condition dxdescription icddescription dxname icd10description dx diagnosis1 dx1 problem1 name"),
        "code": ("ICD-10 code", "icd10 icd10code icdcode icd diagnosiscode dxcode code icd10cm problemcode"),
        "eye": ("Eye", "eye eyes laterality side site"),
        "status": ("Status", "problemstatus diagnosisstatus clinicalstatus status verificationstatus"), "active": ("Active, yes or no", "active isactive"),
        "ended": ("Ended", "enddate resolveddate dateresolved resolved isresolved inactivedate inactive isinactive resolutiondate dateended ended abatementdate deleted isdeleted deleteddate enteredinerror ruledout"),
    },
}
OURS = ("Row in the old file", "Why it was not brought in")      # the columns our own file of leftovers adds: known again when it comes back corrected
_TELLS = {"dates": {"day first": "dmy", "month first": "mdy"}, "names": {"last name last": "first_last", "last name first": "last_first"}}


def ours(head: str) -> bool:
    return head.startswith(OURS)


def told(heads: list[str]) -> dict:
    """What was known about the whole file when its leftovers were written ("Row in the old file (day first)"): a few rows alone would no longer show it."""
    words = next((h[len(OURS[0]):] for h in heads if h.startswith(OURS[0])), "")
    return {k: v for k, ways in _TELLS.items() for w, v in ways.items() if w in words}


def tell(dates, names) -> str:
    words = [w for k, x in (("dates", dates), ("names", names)) for w, v in _TELLS[k].items() if v == x]
    return OURS[0] + (f" ({', '.join(words)})" if words else "")


_FORM = re.compile(r"\((?:[mdyf/\s.-]+|(?:last|first|family|given)\b[\w\s,]*|optional|required)\)\s*$", re.I)      # "Date of birth (MM/DD/YYYY)", "Name (Last, First)", but not "DOB (Guarantor)"


_PLACE = re.compile(r"\b(phone|telephone|tel|cell|mobile|home|work|apt|apartment|unit|suite)\.?\s*#\s*$", re.I)      # "Home #", "Apt #": the sign adds nothing


def _squash(head: str) -> str:
    head = _PLACE.sub(r"\1", head[:200])
    head = re.sub(r"(?i)(\bid|\bno\.?|number|num|mrn|nbr)?\s*#\s*$", lambda m: m[1] or " number", _FORM.sub("", trim(head)[:200]) or head[:200])      # "Patient #" is a number, no name
    return re.sub(r"[\W_]", "", plain(head))


def _meanings(kind: str) -> dict[str, tuple[int, str]]:
    """Every heading that is known for this kind of file: {heading: (how good a name it is for the field, field)}. "Patient DOB" beats a bare "DOB" (the parent's, the holder's). In a list of
    entries "Patient status" says nothing about the entry."""
    out: dict[str, tuple[int, str]] = {}
    for field, (_, words) in FIELDS[kind].items():
        for rank, w in enumerate(words.split()):
            for x in (w, *(("patient" + w, "pt" + w) if kind == "patients" or field in _WHO else ())):
                out.setdefault(x, (rank - (x != w) * 100, field))
    if kind == "patients":
        for field, (_, words) in _PLAN.items():
            for rank, w in enumerate(words.split()):
                short = {w, w.removeprefix("insurance"), w.removeprefix("insurer") if w != "insurerid" else w} - {""}      # "Primary insurance ID" is the member number, "Primary insurer ID" the payer's
                for x in short:
                    for pre in _ONE:
                        out.setdefault(pre + x, (rank, field)), out.setdefault(x + pre, (rank, field)), out.setdefault(x + "1", (rank, field))
                    for pre in _TWO:
                        out.setdefault(pre + x, (rank, field + "2")), out.setdefault(x + pre, (rank, field + "2")), out.setdefault(x + "2", (rank, field + "2"))
        for pre in _ONE + _TWO:
            if "insurance" in pre or "ins" in pre or pre in ("primary", "secondary"):
                out.setdefault(pre, (50, "payer_name" + "2" * (pre in _TWO)))
        for x, field in (("primaryphone", "phone"), ("secondaryphone", ""), ("phone2", ""), ("primaryprovider", ""), ("firstname", "first"), ("firstinsured", "")):
            out[x] = (5, field)
    else:
        out.pop("patientstatus", None)
    return out


MEANINGS = {k: _meanings(k) for k in FIELDS}
SEVERAL = {"phone", "number", "ended", "off"}            # fields several columns may hold: home and cell phone, two numbers of one patient, two ways to say that something is over
HEADINGS = {h for m in MEANINGS.values() for h in m}

# "Emergency contact, Phone" and "Employer, Phone": a bare heading behind somebody else's name is most likely about them. It is asked about, not used.
_PERSON = re.compile(r"emergency|employer|guarantor|insured|subscriber|policyholder|spouse|parent|mother|father|guardian|nextofkin|contactname|responsibleparty")
_OFFICE = re.compile(r"pharmacy|pcp|primarycare|referring|refphys|physician|doctor|provider|insurance|insurer|carrier|payer|plan$|employer")
_BARE = set("name lastname firstname last first middlename middle dob birthdate dateofbirth birthday sex gender phone phonenumber telephone tel phone1 homephone cellphone mobile cell address address1 address2 addressline1 "
            "addressline2 street city state st zip zipcode postalcode email emailaddress relationship relation".split())
_BARE_WHO = set("name lastname firstname last first middlename middle dob birthdate dateofbirth birthday sex gender".split())


def not_theirs(kind: str, heads: list[str]) -> dict[int, str]:
    """{column: the heading it stands behind} for the bare headings that may be somebody else's."""
    out, behind, plan = {}, None, False      # plan: the last column with a name of its own speaks of the insurance, and a "Relationship" behind it says who holds that
    for i, h in enumerate(heads):
        w = _squash(h)
        if w not in _BARE:
            plan = MEANINGS[kind].get(w, (0, ""))[1].rstrip("2") in _PLAN
        if w in _BARE:
            if behind and not (w in ("relationship", "relation") and plan) and (_PERSON.search(behind[1]) or kind == "patients" and w not in _BARE_WHO):
                out[i] = behind[0]
        elif _PERSON.search(w) or _OFFICE.search(w):
            behind = (h, w)
        elif not (field := MEANINGS[kind].get(w, (0, ""))[1]) or field.rstrip("2") not in _PLAN:      # a member number between the insurer and its phone changes nothing
            behind = None
    return out


def columns(kind: str, heads: list[str]) -> list[str]:
    """The field of each column, "" for one that is not understood. One column per field: the heading that says it best."""
    known, theirs = MEANINGS[kind], not_theirs(kind, heads)
    found = [("", 0) if i in theirs else known.get(_squash(h), (0, ""))[::-1] for i, h in enumerate(heads)]
    words = [_squash(h) for h in heads]
    if kind == "appointments" and any("start" not in w and f == "day" for w, (f, _) in zip(words, found)):      # "Date, Start, End": the start is a time
        found = [("time", r) if w in ("start", "starts") else (f, r) for w, (f, r) in zip(words, found)]
    kin = [i for i, w in enumerate(words) if found[i][0] == "relation" and re.match(r"(?:patient|pt)?rel", w)]
    for i in kin:      # one "Relationship" behind the second insurer: to the holder of which plan? Not used, so the page asks. A second one is about the second plan.
        if next((found[j][0] for j in reversed(range(i)) if words[j] not in _BARE), "").endswith("2"):
            found[i] = ("relation2", found[i][1]) if i != kin[0] else ("", 0)
    out = []
    for i, (field, rank) in enumerate(found):
        better = [j for j, (f, r) in enumerate(found) if f == field and (r, j) < (rank, i)]
        twin = field == "phone" and any(_squash(heads[j]) == _squash(heads[i]) for j in range(i))      # a second column called "Phone" is nobody's we know
        out.append(field if field and not twin and (field in SEVERAL or not better) else "")
    whole, last = (next((r for f, r in found if f == x), 0) for x in ("name", "last"))
    if whole < 0 <= last:            # "Last name, First name, Patient name": the bare ones are the guarantor's
        out = ["" if f in ("last", "first", "middle", "suffix") else f for f in out]
    return out


def head_of(head: str) -> str:
    """Which of the old system's numbers a column holds. "MRN" and "Medical record number" are one, "Patient ID" and "Account" are others: one patient may have all three."""
    w = _squash(head)
    return "mrn" if "mrn" in w or "medicalrecord" in w or "medrec" in w else "chart" if "chart" in w else "account" if "acc" in w else "external" if "external" in w else "person" if "person" in w else "id"


# A column that is not used, though its heading says that a row may be over, or somebody else's: named louder than a fax number.
GRAVE = re.compile(r"cancel|time\W?zone|^tz$|discont|inactiv|^active|deceas|died|death|status|patient|allerg|medic(?!are|aid)|diagnos|problem|alert|warning|ended|enddate|resolv|void|delet|error|stopp|mrn|noshow|reaction|taking|\bstop|expir|archiv|histor|relati|terminat|termed|term\b|comment|^dx|^o[dsu]$|^(?:right|left|both)\b", re.I)
KIN = re.compile(r"^(?:relation|relative|familymember|familyrelation|kin$)")      # beside a diagnosis or an allergy: whose it is


def kind_of(heads: list[str]) -> str | None:
    """What stands in the file, by its headings. A list of patients often has an allergy column, a list of bookings the phone number and the insurer."""
    by = {k: set(columns(k, heads)) - {""} for k in FIELDS}
    who = lambda k: "number" in by[k] or "name" in by[k] or {"last", "first"} <= by[k]      # noqa: E731
    named = "dob" in by["patients"] and ("name" in by["patients"] or {"last", "first"} <= by["patients"])
    booked = any(re.search(r"^(?:patient)?(?:appointment|appt|visit|scheduled|resource)", _squash(h)) for h in heads) or "time" in by["appointments"]      # a bare "Date" and "Provider" stand in every list
    if who("appointments") and "day" in by["appointments"] and booked and by["appointments"] & {"time", "doctor", "reason"}:
        return "appointments"
    if named and by["patients"] & {"sex", "phone", "email", "address", "city", "zip", "payer", "payer_name", "member"}:
        return "patients"
    for k, need in (("allergies", "substance"), ("medications", "drug"), ("problems", "description"), ("problems", "code")):
        rest = {"allergies": {"reaction", "severity"}, "medications": {"sig", "strength", "often", "route"}, "problems": {"code"}}[k]
        if who(k) and need in by[k] and by[k] & rest:
            return k
    heads_ = {_squash(h) for h in heads}
    for k, words in (("allergies", {"allergen", "allergy", "allergies", "substance", "allergyname", "allergenname"}), ("medications", {"medication", "medications", "drug", "medicine", "medicationname", "drugname"}),
                     ("problems", {"diagnosis", "problem", "icd10", "problemname", "diagnosisname", "condition", "diagnosiscode"})):
        if who(k) and heads_ & words:
            return k
    return "patients" if named else None


# ---------- one cell to one value ----------

_ZONE = r"(?:\s*[ECMP][SD]?T\b)?"      # "9:00 AM CST": read here, compared with the clinic's own clock where it is booked (zone_of)
_CLOCK = r"(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*([ap])?\.?(?:m\.?)?"
_TIMES = re.compile(rf"(?:[T,]\s*|\s+)(?:at\s+)?{_CLOCK}\s*(Z|[+-]\d\d:?\d\d)?{_ZONE}$", re.I)
_YMD = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})")
_NUM = re.compile(r"(\d{1,2})\s*([-/.])\s*(\d{1,2})\s*\2\s*(\d{4}|\d{2})")
_MON = "(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_DMY = re.compile(rf"(\d{{1,2}})(?:st|nd|rd|th)?[-\s./]*{_MON}[-\s./,]*(\d{{4}}|\d{{2}})", re.I)
_MDY = re.compile(rf"{_MON}[-\s./]*(\d{{1,2}})(?:st|nd|rd|th)?[-\s./,]+(\d{{4}}|\d{{2}})", re.I)
_WEEKDAY = re.compile(r"^(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+", re.I)


LONGEST = 80      # letters of a cell with a day or a time


def split_time(text: str) -> tuple[str, tuple | None]:
    """A day with a time behind it: (the day, the time) or (the day, None)."""
    text = _WEEKDAY.sub("", trim(text))
    if len(text) > LONGEST:      # no day, and 20,000 spaces would keep the server busy for half a minute
        return text, None
    m = _TIMES.search(text)
    return (trim(text[:m.start()]), m.groups()) if m else (text, None)


def _eight(bare: str) -> str:
    """19500304 is written year first; 04031950 is not, and then its first two numbers are as open as in 04/03/1950."""
    if not re.fullmatch(r"\d{8}", bare):
        return bare
    if 1900 <= int(bare[:4]) <= 2100 and "01" <= bare[4:6] <= "12" and "01" <= bare[6:] <= "31":
        return f"{bare[:4]}-{bare[4:6]}-{bare[6:]}"
    return f"{bare[:2]}/{bare[2:4]}/{bare[4:]}"


def begins(text: str) -> str:
    """start_of for looking only: a cell that holds no readable time is refused later, where it is read."""
    try:
        return start_of(text)
    except Unread:
        return text


def two_numbers(text: str) -> tuple[int, int] | None:
    """3/4/1950: the first two numbers, when their order is not said."""
    m = _NUM.fullmatch(_eight(split_time(text)[0]))
    return (int(m[1]), int(m[3])) if m else None


def style_of(values) -> str:
    """How the days of a column are written, apart from their order: 14.03.1950 says nothing about a column of 3/14/1950."""
    return "".join(sorted({(re.search(r"[-/.]", v) or [""])[0] for v in values if two_numbers(v)}))


def by_excel(values) -> bool:
    """Excel opened a file of 25/03/1950 with the other order: it turned 3/4 into a day of its own (written 1950-04-03 when saved) and left 25/3 as it was. Then no day of the first
    kind is over 12 and every day of the second kind is: the file is damaged, and no order repairs it."""
    iso = [int(m[3]) for v in values if (m := _YMD.fullmatch(split_time(v)[0]))]
    rest = [p for v in values if (p := two_numbers(v))]
    return len(iso) > 1 and bool(rest) and max(iso) <= 12 and all(max(p) > 12 for p in rest)


def order_of(values) -> tuple[str | None, bool, tuple | None]:
    """How the dates of a file are written: ("mdy" | "dmy" | None = nobody can know, both ways occur, an example that can be read two ways). It is read off the days over 12.
    They have to be common enough: in a file of 25/3/1950 most days say it, and one 25 among a hundred others is a slip."""
    pairs = [p for v in values if v and (p := two_numbers(v))]
    first, second = sum(a > 12 >= b for a, b in pairs), sum(b > 12 >= a for a, b in pairs)
    either = next(((a, b) for a, b in pairs if a <= 12 and b <= 12 and a != b), None)
    most, least = max(first, second), min(first, second)
    if not pairs:
        return None, False, None              # nothing here says it: a day that needs an order is refused by day()
    if not either and not most:
        return "mdy", False, None
    if most * 10 < len(pairs) or least * 3 > most:
        return None, least > 0, either
    return ("mdy" if second > first else "dmy"), least > 1 or least * 20 > most, either      # one 25/3 among a hundred 3/25 is a slip, two are a second way of writing


def _year(y: str, day_of: str, today: dt.date) -> int:
    if len(y) == 4:
        return int(y)
    if day_of == "end":                   # stopped 6/30/99 is over, and not until 2099
        return 2000 + int(y) if 2000 + int(y) <= today.year + 5 else 1900 + int(y)
    if day_of == "birth":
        if int(y) <= today.year % 100:
            raise Unread(f"has only two digits for the year: 19{y} or 20{y}?")
        return 1900 + int(y)
    return 2000 + int(y)


def day(text: str, order: str | None, mixed: bool, today: dt.date, what: str = "birth") -> dt.date:
    """One day; Unread with the end of a sentence that begins with the cell ("birthday "13/45/1950" ...")."""
    bare, clock = split_time(text)
    if clock and what == "birth" and (int(clock[0]) % 12 or int(clock[1])):
        raise Unread("has a time in it, so the day may be off by one")
    bare = _eight(bare)
    if m := _YMD.fullmatch(bare):
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
    elif m := _DMY.fullmatch(bare):
        y, mo, d = _year(m[3], what, today), MONTHS.index(m[2].lower()) + 1, int(m[1])
    elif m := _MDY.fullmatch(bare):
        y, mo, d = _year(m[3], what, today), MONTHS.index(m[1].lower()) + 1, int(m[2])
    elif m := _NUM.fullmatch(bare) or re.fullmatch(r"(\d{2})(/)(\d{2})/(\d{4})", bare):
        a, b, y = int(m[1]), int(m[3]), _year(m[4], what, today)
        if a <= 12 and b <= 12 and a != b and (order is None or mixed):
            raise Unread("can be read two ways: day or month first?")
        mo, d = (b, a) if order == "dmy" or order is None and a > 12 >= b else (a, b)
        if mo > 12 >= d:
            raise Unread(f"has no month {mo}, and the other dates of this file are written {'day' if order == 'dmy' else 'month'} first")
    else:
        raise Unread("is not a date that can be read")
    try:
        return dt.date(y, mo, d)
    except ValueError:
        raise Unread("is no day of the calendar") from None


_RANGE = re.compile(rf"^(.*?{_CLOCK})\s*(?:-|–|—|to|until)\s*({_CLOCK})$", re.I)


def start_of(text: str) -> str:
    """"10:30 - 11:00 AM": the start. AM or PM stands often only behind the end; the start then has the one with which it comes before the end."""
    text = trim(text)
    m = _RANGE.match(text) if len(text) <= LONGEST else None
    if not m or re.search(r"(?:T\d\d:\d\d|:\d\d:\d\d(?:\.\d+)?)[+-]\d\d:?\d\d$", text):      # 12:00:00-05:00 names a time zone
        return text
    if (int(m[7]) * 60 + int(m[8]) - int(m[2]) * 60 - int(m[3])) % 720 > 240:
        raise Unread(f'"{text}" is not a time that can be read')      # 10:30-05:00: no visit takes so long
    half, end = m[5], m[10]
    if half or not end:
        return m[1]
    starts, ends = int(m[2]) % 12 * 60 + int(m[3]), int(m[7]) % 12 * 60 + int(m[8])
    return m[1] + (end if starts < ends else {"a": "p", "p": "a"}[end.lower()]) + "m"


def clock(text: str) -> tuple:
    """(hour, minute, second, "a" | "p" | None, zone) as written."""
    text = trim(text)
    if len(text) > LONGEST:
        raise Unread("is not a time that can be read")
    text = re.sub(rf"^at\s+|{_ZONE}$", "", text, flags=re.I)
    m = re.fullmatch(rf"{_CLOCK}\s*(Z|[+-]\d\d:?\d\d)?", text, re.I)
    parts = m.groups() if m else ("12", "00", None, "p", None) if text.lower() in ("noon", "12 noon") else None
    if not parts and (m := re.fullmatch(r"(\d{1,2})\s*([ap])\.?(?:m\.?)?", text, re.I)):
        parts = m[1], "00", None, m[2], None
    if not parts and (m := re.fullmatch(r"(\d{1,2})(\d{2})\s*(?:([ap])\.?(?:m\.?)?)?", text, re.I)):
        parts = m[1], m[2], None, m[3], None
    if not parts:
        raise Unread("is not a time that can be read")
    return parts


def time_of(parts) -> dt.time:
    h, m, half = int(parts[0]), int(parts[1]), (parts[3] or "").lower()
    if h > 23 or m > 59 or half and not 1 <= h <= 23:
        raise Unread("is not a time that can be read")
    if half and h <= 12:
        h = h % 12 + 12 * (half == "p")
    return dt.time(h, m)


_DAMAGED = re.compile(r"\d(?:[.,]\d+)?E\+?\d+", re.I)      # 4.71E+09: Excel has thrown the last digits away


def number(text: str) -> str:
    """The old system's number of a patient, so that 000123, 123 and 123.0 (out of Excel) are one."""
    t = trim(text).lstrip("'#").strip().upper()
    if _DAMAGED.fullmatch(t):
        raise Unread("was shortened by Excel: export the file again and do not open it before")
    t = re.sub(r"^(\d+)\.0+$", r"\1", t)
    return t.lstrip("0") or "0" if t.isdecimal() else t


_EYES = {"OD": "od r right re rt righteye", "OS": "os l left le lt lefteye", "OU": "ou b both be bilateral botheyes bilat ouboth righteyelefteye odos oduos rtlt rl"}
EYES = {w: e for e, ws in _EYES.items() for w in ws.split()}
_NO_EYE = set("na none no n unspecified unknown notapplicable po oral orally mouth bymouth iv im sc subcutaneous topical ophthalmic ophth systemic tablet notspecified eye eyes inhalation nasal skin rectal".split())

NO_ROUTE = _NO_EYE - {"subcutaneous", "sc", "im", "iv", "inhalation", "nasal", "skin", "rectal"}      # says nothing the name of a drop or tablet does not say


def eye(text: str) -> str:
    t = _squash(text)
    if t in EYES:
        return EYES[t]
    words = {EYES.get(w) for w in re.findall(r"[a-z]+", text.lower()) if w not in ("eye", "eyes", "and")}      # "Left eye (OS)", "R eye", "right & left"
    if len(words) == 1 and None not in words:
        return words.pop()
    if words == {"OD", "OS"}:
        return "OU"
    if not t or t in _NO_EYE:
        return "NA"
    raise Unread(f'eye "{text}" is not understood')


_DROPS = re.compile(r"\b(?:gtts?|drops?|eyes?|ung|oint(?:ment)?|ribbon|ophth\w*|susp\w*|soln|solution)\b", re.I)


_SWALLOWED = re.compile(r"\b(?:tab(?:let)?s?|cap(?:sule)?s?|pills?|p\.?o|oral(?:ly)?|mouth)\b", re.I)      # "1 cap OD for eye pressure": once daily


def eye_in(text: str) -> str:
    """The eye that directions name beyond doubt. "1 tab OD" is once daily, not the right eye: the short words count only beside drops, and two that do not agree say nothing."""
    plainly = {("OD" if w.lower() == "right" else "OS") for w in re.findall(r"\b(right|left) eye\b", text, re.I)}
    if re.search(r"\b(?:both|each) eyes?\b|\bOU\b", text, re.I):
        return "OU" if not plainly and not re.search(r"\b(?:OD|OS)\b", text) else "NA"
    short = sides(" ".join(re.findall(r"\bO\.?[DS]\.?(?!\w)", text))) if _DROPS.search(text) and not _SWALLOWED.search(text) and not plainly else set()
    found = plainly | short
    return next(iter(found)) if len(found) == 1 else "NA"


def eye_of_disease(text: str) -> str:
    """The eye that the words of a diagnosis name: "Cataract OS". Here OD is never "once daily", but it may be a colleague's title or an overdose."""
    if re.search(r"\bO\.?U\b|\b(?:both|each) eyes?\b", text, re.I):
        return "OU"
    if re.search(r"overdos|opioid|heroin|\bdrug\b|\b(?:per|by|dr|seen)\b.*\bOD\b", text, re.I):
        text = re.sub(r"\bOD\b", " ", text, flags=re.I)
    found = {EYES[re.sub(r"\W", "", w).lower()] for w in re.findall(r"\bO\.?[DS]\b|\b(?:right|left)(?= eye)", text, re.I)}
    return found.pop() if len(found) == 1 else "NA"


def hint_of_eye(text: str) -> str:
    """ "CRVO right", "Chalazion LUL", "Cataract LE": only good enough to doubt a code or an eye that says the other side. Never stored, the words stay in the diagnosis."""
    if re.search(r"hemianop|quadrantan|\b(?:sided?|gaze|over|after)\b", text, re.I):
        return "NA"
    found = {"OD" if w[0] in "Rr" else "OS" for w in re.findall(r"\b(?:[Rr]ight|[Ll]eft|RIGHT|LEFT|[RL]E|[RL] eye|[RL][UL]L)\b", text)}
    return found.pop() if len(found) == 1 else "NA"


def zone_of(text: str) -> str:
    """The time zone behind a time, by its first letter: "9:45 AM EST" is E."""
    m = re.search(rf"\d\s*(?:[ap]\.?(?:m\.?)?)?\s*([ECMP])[SD]?T$", trim(text), re.I)
    return m[1].upper() if m else ""


NOTHING = set("na n/a none null nil unknown unk - -- . ? x xx xxx no notprovided notgiven declined refused".split()) | {"not provided", "not given", "not asked", "\\n"}


def said(text: str) -> str:
    """The cell, or "" when it says only that nothing is known."""
    t = trim(text).replace("\xa0", " ")
    if re.match(r"'[=+\-@]", t):      # our own guard against formulas (leftovers), and Excel's
        t = t[1:]
    return "" if t.lower() in NOTHING else t


def filled(text: str) -> str:
    """The same for a part of a name: "No" is a last name and "X" an initial, NULL is neither."""
    t = trim(text).replace("\xa0", " ")
    return "" if t.lower() in {"null", "nil", "none", "n/a", "na", "-", "--", ".", "?", "unknown", "\\n", "(null)", "<null>", "not provided", "not given"} else t


def broken(row: list[str], guessed: bool = False) -> bool:
    return any(not c.isascii() and (_MANGLED.search(c) or twice(c) or guessed and _NOT_WINDOWS.search(c)) or _ODD.search(c) for c in row)


_IN_NAMES = re.compile(r"[^\W\d_]|[\s'’‘`´.,()\"“”/-]")


def _sure_letters(label: str, v: str) -> str:
    for c in v:
        if not (_IN_NAMES.match(c) or unicodedata.category(c)[0] == "M"):
            raise Unread(f'{label} "{v}" has {"a number" if c.isdecimal() else f"the sign {c}"} in it')
    return v


STATES = {plain(n).replace(" ", ""): c for c, n in (x.split(":") for x in (
    "AL:Alabama,AK:Alaska,AZ:Arizona,AR:Arkansas,CA:California,CO:Colorado,CT:Connecticut,DE:Delaware,DC:District of Columbia,FL:Florida,GA:Georgia,HI:Hawaii,ID:Idaho,IL:Illinois,IN:Indiana,IA:Iowa,KS:Kansas,"
    "KY:Kentucky,LA:Louisiana,ME:Maine,MD:Maryland,MA:Massachusetts,MI:Michigan,MN:Minnesota,MS:Mississippi,MO:Missouri,MT:Montana,NE:Nebraska,NV:Nevada,NH:New Hampshire,NJ:New Jersey,NM:New Mexico,NY:New York,"
    "NC:North Carolina,ND:North Dakota,OH:Ohio,OK:Oklahoma,OR:Oregon,PA:Pennsylvania,PR:Puerto Rico,RI:Rhode Island,SC:South Carolina,SD:South Dakota,TN:Tennessee,TX:Texas,UT:Utah,VT:Vermont,VA:Virginia,"
    "WA:Washington,WV:West Virginia,WI:Wisconsin,WY:Wyoming").split(","))}


def state(text: str) -> str:
    t = plain(text).replace(" ", "")
    if len(t) == 2 and t.isalpha():
        return t.upper()
    if t in STATES:
        return STATES[t]
    raise Unread(f'state "{text}"')


def within(part: str, whole: str) -> bool:
    """Word by word: "1 drop" stands in "Instill 1 drop daily", not in "11 drops", and "PO" not in "opposite"."""
    a, b = ([w.strip(".") for w in re.findall(r"[^\s,;()]+", t.lower())] for t in (part, whole))
    return any(b[i:i + len(a)] == a for i in range(len(b) - len(a) + 1))


def plain_words(text: str) -> str:
    return " ".join(plain(w) for w in re.split(r"[\s-]+", text))


_JR = {"jr", "sr", "ii", "iii", "iv"}
_TITLE = {"md", "od", "do", "phd", "rn", "dds", "esq", "mr", "mrs", "ms", "miss", "dr"}
_VON = {"de", "del", "la", "las", "los", "di", "da", "dos", "du", "der", "den", "von", "van", "el", "al", "bin", "ibn", "ben", "st", "san", "santa", "mac", "le", "ter", "ten", "y"}


def _cut_name(whole: str, how: str) -> tuple[str, str]:
    """A name without a comma, by what the administrator said about the file. Where the last name may have several words, nobody can know from the order alone."""
    words = whole.split()
    end = [w for w in words if plain(w) in _JR]
    words = [w for w in words if plain(w) not in _JR]
    if len(words) < 2 or any(plain(w) in _TITLE for w in words) or len(end) > 1:
        raise Unread(f'name "{whole}" cannot be read: write it as "last name, first name"')
    if len(words) > 2 and any(plain(w) in _VON for w in words):
        raise Unread(f'name "{whole}": where does the last name begin? Write it as "last name, first name"')
    first, last = (" ".join(words[:-1]), words[-1]) if how == "first_last" else (" ".join(words[1:]), words[0])
    return first, " ".join([last, *end])


_NOBODY = re.compile(r"\b(?:deceased|dec'd|expired|do not use|donotuse|duplicate|inactive|merged|test|testpatient|zz+test\w*)\b", re.I)


def names(row: dict, how: str | None) -> tuple[str, str]:
    """(first, last) out of one or several cells. "Meyer, Anna" says which is which; "Anna Meyer" does not (Nguyen Van An, Maria de la Cruz) until somebody says how the file is written."""
    row = {k: filled(v) for k, v in row.items()}
    last, first = row.get("last", ""), row.get("first", "")
    if not (last or first) and (whole := row.get("name", "")):
        parts = [trim(p) for p in whole.split(",")]
        if len(parts) == 2 and all(parts) and plain(parts[1]) not in _JR | _TITLE:
            last, first = parts
        elif len(parts) == 3 and all(parts) and plain(parts[1]) in _JR:
            last, first = f"{parts[0]} {parts[1]}", parts[2]
        elif len(parts) == 3 and all(parts) and plain(parts[2]) in _JR:
            last, first = f"{parts[0]} {parts[2]}", parts[1]
        elif len(parts) == 1 and how:
            first, last = _cut_name(whole, how)
        else:
            raise Unread(f'name "{whole}": which is the last name?' if len(parts) == 1 else f'name "{whole}" cannot be read')
    if row.get("middle") and first and not within(plain_words(row["middle"]), plain_words(first)):
        first = f"{first} {row['middle']}"
    if row.get("suffix") and last and not within(plain_words(row["suffix"]), plain_words(last)):
        last = f"{last} {row['suffix']}"
    for label, v in (("last name", last), ("first name", first)):
        if not v or not re.search(r"[^\W\d_]", v):
            raise Unread(f"there is no {label}")
        _sure_letters(label, v)
        if m := _NOBODY.search(v):
            raise Unread(f'{label} "{v}" says "{m[0]}": is this a patient of yours?')
        if len(v) > 100:
            raise Unread(f"{label} is longer than 100 letters")
    return first, last


def leftovers(sign_out: list[tuple[int, str, list[str]]], heads: list[str], dates=None, names=None) -> str:
    """The rows that stay behind, as a file for a spreadsheet: the row as it was, its number and the reason. A cell that begins like a formula gets a ' in front, so that opening the file runs nothing."""
    import io
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    safe = lambda c: "'" + c if c[:1] in ("=", "+", "-", "@", "\t") else c      # noqa: E731
    keep = [i for i, h in enumerate(heads) if not ours(h)]            # a file that comes back a second time does not grow
    more = lambda row: row[len(heads):]      # noqa: E731
    w.writerow([safe(heads[i]) for i in keep] + [tell(dates, names), OURS[1]])
    for n, why, row in sign_out:
        row = row + [""] * (len(heads) - len(row))
        w.writerow([safe(row[i]) for i in keep] + [n, safe(why + (f" [{' | '.join(more(row))}]" if any(more(row)) else ""))])
    return "\ufeff" + out.getvalue()
