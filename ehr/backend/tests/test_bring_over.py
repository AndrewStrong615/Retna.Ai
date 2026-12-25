"""Bringing patients along from an old system (app/bring_over.py, migration 056): what a file says arrives on the right chart, what cannot be read comes back with its reason,
nothing is left out in silence, the same file twice changes nothing, and an import can be taken back. Invented files, real PostgreSQL."""
import base64
import csv
import datetime as dt
import io
import random
import time
import uuid

import pytest

from app import main  # noqa: F401   # first: the modules below take their routes from it
from app import bring_files as bf, bring_over, db, patients
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

LETTERS = "abcdefghijklmnopqrstuvwxyz"


@pytest.fixture
def c(env, h):
    return Clinic(env, h)


class Clinic:
    def __init__(self, env, h):
        self.env, self.h, self.c = env, h, env["client"]

    def look(self, *files, code=200, **kw):
        r = self.c.post("/bring-over/look", headers=self.h["admin"], json={"files": files, **kw})
        assert r.status_code == code, r.text
        return r.json()

    def bring(self, *files, code=201, state=None, **kw):
        state = state or self.look(*files, **kw)["state"]
        r = self.c.post("/bring-over", headers=self.h["admin"], json={"files": files, "state": state, **kw})
        assert r.status_code == code, r.text
        return r.json()

    def back(self, bring_id, code=200, **kw):
        r = self.c.post(f"/bring-over/{bring_id}/take-back", headers=self.h["admin"], json={"reason": "the wrong file", **kw})
        assert r.status_code == code, r.text
        return r.json()

    def rows(self, q, *a):
        return owner_rows(self.env, q, *a)

    def chart(self, last, role="provider"):
        p = self.rows("SELECT patient_id FROM patients WHERE last_name = %s", last)
        assert len(p) == 1, (last, p)
        return self.c.get(f"/patients/{p[0]['patient_id']}", headers=self.h[role]).json()

    def register(self, **p):
        r = self.c.post("/patients?confirm_new=true", headers=self.h["frontdesk"], json=p)
        assert r.status_code == 201, r.text
        return r.json()["patient_id"]


def file(name, text, encoding="utf-8", **kw):
    return {"name": name, "data": base64.b64encode(text.encode(encoding) if isinstance(text, str) else text).decode(), **kw}


def name():
    return "Q" + "".join(random.choice(LETTERS) for _ in range(14))


def num():
    return str(random.randrange(10**7, 10**9))


def us(d):
    return f"{d.month}/{d.day}/{d.year}"


def soon(days=20):
    return dt.datetime.now(dt.timezone.utc).date() + dt.timedelta(days=days)


def left(f):
    """The file of leftovers as a spreadsheet reads it: {row in the old file: why}."""
    return {int(r[-2]): r[-1] for r in list(csv.reader(io.StringIO(f["leftovers"].removeprefix("\ufeff"))))[1:]} if f["leftovers"] else {}


def whole(view):
    """Every row of every file is in exactly one place, and whatever did not arrive is in the file that goes back."""
    for f in view["files"]:
        if f["stop"]:
            continue
        assert sum(f["count"].values()) == f["rows"], f
        behind = f["count"]["bad"] + f["count"]["ask"] + f["count"]["skip"]
        assert behind <= f["left"] == len(left(f)) and all(left(f).values()), f


# ---------- from the file to the chart ----------

def test_everything_arrives_on_its_chart_and_twice_changes_nothing(c):
    a, b, n, m = name(), name(), num(), num()
    files = [
        file("people.csv", "MRN,Last Name,First Name,DOB,Sex,Cell Phone,Email,Address,City,State,Zip,Primary Insurance Payer ID,Primary Member ID,PCP,Preferred Language\r\n"
             f'000{n},{a},Zoë,3/14/1950,F,(214) 555-0101,zoe@example.org,"12 Main St, Apt 4",Boston,Massachusetts,2139,60054,W-1,Dr. Ann Lee,Spanish\r\n{m},{b},Ed,12/25/1961,M,,,,,,,,,,\r\n'),
        file("allergies.csv", f"Patient ID,Allergen,Reaction,Severity\n{n},Penicillin,hives,Severe\n{m},NKDA,,\n"),
        file("meds.csv", f"Patient ID,Medication,Strength,Sig,Status\n{n},Latanoprost,0.005%,1 gtt OU qhs,Active\n{n},Timolol 0.5%,,1 drop left eye twice a day,Active\n{n},Prednisone,5 mg,1 tab daily,Discontinued\n"),
        file("problems.csv", f"Patient ID,Diagnosis,ICD10,Eye\n{n},Primary open-angle glaucoma bilateral moderate,H401132,\n{n},Dry eye,,right\n"),
        file("bookings.csv", f"Patient ID,Appointment Date,Appointment Time,Provider,Reason\n{n},{soon():%Y-%m-%d},2:30 PM,\"PROVIDER, DEMO MD\",Pressure check\n"),
    ]
    v = c.look(*files)
    whole(v)
    assert v["made"] == {"patients": 2, "appointments": 1, "allergies": 1, "medications": 2, "problems": 2} and not c.rows("SELECT 1 FROM patients WHERE last_name = %s", a)      # looking stores nothing
    assert [f["kind"] for f in v["files"]] == ["patients", "allergies", "medications", "problems", "appointments"]
    assert ["Birthday", "Mar 14, 1950"] in v["files"][0]["first"][0]["as"]
    assert {"why": '"discontinued" in the old system', "n": 1} in v["files"][2]["skipped"] and v["files"][1]["said_none"] == 1
    c.bring(*files, state=v["state"])

    p = c.chart(a)
    x = c.rows("SELECT * FROM patients WHERE last_name = %s", a)[0]
    assert (x["first_name"], str(x["dob"]), x["sex"], x["phone"], x["address_line"], x["state"], x["zip"], x["insurance_payer_id"], x["insurance_member_id"], x["primary_care_name"], x["language"], x["needs_interpreter"]) == \
        ("Zoë", "1950-03-14", "F", "(214) 555-0101", "12 Main St, Apt 4", "MA", "02139", "60054", "W-1", "Dr. Ann Lee", "Spanish", None)
    assert [(r["substance"], r["reaction"], r["severity"], r["source"]) for r in p["allergies"]] == [("Penicillin", "hives", "severe", "old system")]
    assert sorted((r["name"], r["eye"], r["sig"], r["source"]) for r in p["medications"] if r["status"] == "active") == [
        ("Latanoprost 0.005%", "OU", "1 gtt OU qhs", "old system"), ("Timolol 0.5%", "OS", "1 drop left eye twice a day", "old system")]
    assert sorted((r["code"] or "", r["eye"]) for r in p["problems"]) == [("", "OD"), ("H40.1132", "OU")]
    booked = c.rows("SELECT starts_at, reason, status FROM appointments WHERE patient_id = %s", x["patient_id"])
    assert [(r["starts_at"].astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), r["reason"], r["status"]) for r in booked] == [(f"{soon():%Y-%m-%d} 14:30", "Pressure check", "scheduled")]      # the demo clinic lives in UTC

    # nobody has asked these patients anything yet, and "NKDA" of the old system is no answer of ours
    e = c.rows("SELECT patient_id FROM patients WHERE last_name = %s", b)[0]["patient_id"]
    assert not c.rows("SELECT 1 FROM chart_reviews WHERE patient_id = ANY(%s)", [x["patient_id"], e]) and c.chart(b)["allergies"] == []

    again = c.look(*files)
    whole(again)
    assert not any(again["made"].values()) and again["files"][0]["count"]["here"] == 2
    c.bring(*files, code=409)
    assert len(c.rows("SELECT 1 FROM allergies WHERE patient_id = %s", x["patient_id"])) == 1


def test_an_allergy_from_the_old_system_stops_a_prescription_at_once(c):
    a, n = name(), num()
    c.bring(file("p.csv", f"Chart Number,Patient Name,DOB,Phone,Allergies\n{n},\"{a}, Pam\",1950-03-14,,Penicillin; Sulfa\n"))
    pid = c.rows("SELECT patient_id FROM patients WHERE last_name = %s", a)[0]["patient_id"]
    v = c.c.post("/encounters", headers=c.h["provider"], json={"patient_id": str(pid)}).json()
    r = c.c.post(f"/encounters/{v['encounter_id']}/check-meds", headers=c.h["provider"], json={"medications": [{"name": "Amoxicillin 500 mg", "eye": "NA", "sig": "three times a day"}]})
    assert r.status_code == 200 and [x for x in r.json() if x["severity"] == "stop" and "old system" in str(x)], r.text


def test_columns_are_recognised_and_can_be_set_right(c):
    a, n = name(), num()
    text = f"Nr,Familienname,Rufname,geb.,Telefon\n{n},{a},Uwe,14.3.1950,\n"
    v = c.look(file("x.csv", text))["files"][0]
    assert v["stop"] and [x["field"] for x in v["columns"]] == [""] * 5
    v = c.look(file("x.csv", text, kind="patients"))["files"][0]
    assert "last name" in v["stop"] and "birthday" in v["stop"]
    f = file("x.csv", text, kind="patients", columns={"0": "number", "1": "last", "2": "first", "3": "dob"})
    v = c.look(f)["files"][0]
    assert v["count"]["new"] == 1 and v["columns"][4] == {"head": "Telefon", "field": "", "filled": 0, "ours": False, "example": "", "behind": None, "grave": False}
    c.bring(f)
    assert str(c.rows("SELECT dob FROM patients WHERE last_name = %s", a)[0]["dob"]) == "1950-03-14"


@pytest.mark.parametrize("heads,kind,want", [
    ("PatientID;Nachname;Last Name;First Name;Date of Birth;Mobile;Home Phone;Fax", "patients", "number,,last,first,dob,phone,phone,"),
    ("Acct No,Patient,Birth Date,Appt Date,Appt Time,Resource,Appt Type,Appt Status", "appointments", "number,name,dob,day,time,doctor,reason,status"),
    ("MRN,Allergy Name,Reaction,Severity,Onset Date", "allergies", "number,substance,reaction,severity,"),
    ("patient_id,drug_name,strength,directions,start_date,end_date,is_active", "medications", "number,drug,strength,sig,,ended,active"),
    ("Chart #,ICD-10 Code,Description,Laterality,Date Resolved", "problems", "number,code,description,eye,ended"),
    ("MRN,Last,First,DOB,Ins 1 Name,Ins 1 Policy Number,Secondary Insurance,Secondary Policy Number,Subscriber Name,Relationship to Insured", "patients", "number,last,first,dob,payer_name,member,payer_name2,member2,holder_name,relation"),
])
def test_headings_of_other_systems(heads, kind, want):
    row = heads.split(";" if ";" in heads else ",")
    assert bf.kind_of(row) == kind and ",".join(bf.columns(kind, row)) == want


# ---------- what cannot be read ----------

def test_bad_rows_are_named_and_come_back_as_a_file_that_can_be_corrected(c):
    a, b, d, n = name(), name(), name(), int(num())
    head = "MRN,Last Name,First Name,DOB,Sex\n"
    f = file("p.csv", head + f"{n},{a},Al,2/13/1950,M\n{n + 1},{b},Bo,13/45/1950,M\n{n + 2},{d}, Jr.,Cy,5/20/1950,M\n{n + 3},,Di,5/20/1950,F\n{n + 4},{name()},Em,5/20/2050,F\n{n + 5},{name()},Fo,5/20/20,F\n")
    v = c.look(f)
    whole(v)
    bad = {x["row"]: x["why"] for x in v["files"][0]["bad"]}
    assert set(bad) == {3, 4, 5, 6, 7} and '"13/45/1950"' in bad[3] and "comma" in bad[4] and "last name" in bad[5] and "future" in bad[6] and "1920 or 2020" in bad[7]
    c.bring(f)
    fixed = v["files"][0]["leftovers"].replace("13/45/1950", "3/15/1950").encode()      # corrected in Excel and chosen again: our own two columns do no harm
    v = c.look(file("left.csv", fixed))
    assert v["made"]["patients"] == 1 and [x["ours"] for x in v["files"][0]["columns"]][-2:] == [True, True]
    c.bring(file("left.csv", fixed))
    assert len(c.rows("SELECT 1 FROM patients WHERE last_name = ANY(%s)", [a, b, d])) == 2


@pytest.mark.parametrize("make,says", [
    (lambda t: b"PK\x03\x04" + b"x" * 50, "Excel"), (lambda t: b"%PDF-1.7 ...", "PDF"), (lambda t: b"", "empty"), (lambda t: b"\x89PNG\r\n\0\0", "not a text file"),
    (lambda t: t.split("\n")[0].encode(), "only a heading"), (lambda t: b"just some words\nand more of them\n", "no columns"),
])
def test_files_that_are_no_lists(c, make, says):
    v = c.look(file("p.csv", make("MRN,Last Name,First Name,DOB,Phone\n1,A,B,1/13/1950,\n")))
    assert says in v["files"][0]["stop"] and not any(v["made"].values())


def test_other_alphabets_and_a_file_saved_once_too_often(c):
    a, n = name(), int(num())
    text = f"MRN;Last Name;First Name;DOB;Phone\n{n};Müller{a};Søren;1950-03-14;\n"
    for enc in ("utf-8", "utf-8-sig", "utf-16", "cp1252"):
        v = c.look(file("p.csv", text, enc))["files"][0]
        assert v["count"]["new"] == 1 and v["first"][0]["as"][0] == ["Patient", f"Müller{a}, Søren"], enc
    v = c.look(file("p.csv", text.encode().decode("cp1252")))["files"][0]
    assert v["count"] == {"new": 0, "here": 0, "skip": 0, "bad": 1, "ask": 0} and "letters that cannot be read" in v["bad"][0]["why"]


def test_a_file_that_breaks_off_and_a_quote_that_is_never_closed(c):
    n = int(num())
    rows = [f'{n + i},{name()},Al,2/{13 + i}/1950,"{i} Main St"' for i in range(8)]
    text = "MRN,Last Name,First Name,DOB,Address\n" + "\n".join(rows)
    v = c.look(file("p.csv", text[:-16]))["files"][0]
    assert v["count"]["new"] == 7 and v["count"]["bad"] == 1 and "breaks off in row 9" in v["says"][0]
    v = c.look(file("p.csv", text.replace('"2 Main St"', '"2 Main St')))
    whole(v)
    v = v["files"][0]
    assert v["count"]["new"] == 7 and v["bad"] == [{"row": 4, "why": "a quotation mark is opened and not closed"}]      # not: everything behind it swallowed
    v = c.look(file("p.csv", text.replace('"2 Main St"', '"2 Main St\nApt 4"')))["files"][0]
    assert v["count"]["new"] == 8      # a real line break inside a cell


@pytest.mark.parametrize("days,want", [
    (["3/4/1950", "2/13/1950", "1/30/1950"], "Mar 4, 1950"), (["3/4/1950", "13/2/1950", "30/1/1950"], "Apr 3, 1950"), (["1950-03-04", "13/2/1950", "30/1/1950"], "Mar 4, 1950"),
    (["3/4/1950", "2/1/1950", "1/6/1950"], None), (["3/4/1950", "13/2/1950", "1/30/1950"], None), (["4-Mar-50", "13/2/1950", "1/30/1950"], "Mar 4, 1950"),
])
def test_day_and_month_are_never_guessed(c, days, want):
    n = int(num())
    text = "MRN,Last Name,First Name,DOB,Phone\n" + "\n".join(f"{n + i},{name()},Al,{d}," for i, d in enumerate(days))
    v = c.look(file("p.csv", text))["files"][0]
    if want:
        assert v["first"][0]["as"][1] == ["Birthday", want]
    else:
        assert v["bad"][0]["row"] == 2 and "two ways" in v["bad"][0]["why"]
        assert c.look(file("p.csv", text, dates="dmy"))["files"][0]["count"]["bad"] <= 1 and c.look(file("p.csv", text, dates="dmy"))["files"][0]["first"][0]["as"][1] in (["Birthday", "Apr 3, 1950"], ["Birthday", "Feb 13, 1950"])


def test_whole_names_say_which_is_which_or_ask(c):
    n, a = int(num()), name()
    f = file("p.csv", f'MRN,Patient Name,DOB,Phone\n{n},"{a}, Anna Maria",2/13/1950,\n{n + 1},An Binh {a}x,2/14/1950,\n')
    v = c.look(f)["files"][0]
    assert v["first"][0]["as"][0] == ["Patient", f"{a}, Anna Maria"] and "which is the last name" in v["bad"][0]["why"] and v["names_unclear"]
    v = c.look({**f, "names": "first_last"})["files"][0]
    assert v["first"][1]["as"][0] == ["Patient", f"{a}x, An Binh"]


def test_numbers_that_excel_has_damaged(c):
    v = c.look(file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n4.71E+09,{name()},Al,2/13/1950,\n{num()},{name()},Al,2/13/1950,2.14555E+09\n"))["files"][0]
    assert "Excel" in v["bad"][0]["why"] and v["count"]["new"] == 1 and "2.14555E+09" in v["notes"][0]["why"]


# ---------- who is who ----------

def test_twins_a_family_number_and_one_person_with_two_rows(c):
    a, n = name(), int(num())
    p = file("p.csv", f"MRN,Last Name,First Name,DOB,Sex,Allergies\n{n},{a},Paul,2/13/1950,M,\n{n + 1},{a},Paula,2/13/1950,F,\n"      # twins: two patients
             f"{n + 2},{a}x,Old,2/14/1950,M,\n{n + 2},{a}x,Young,2/14/1980,M,\n"                                                         # one number for father and son
             f"{n + 3},{a}y,Ida,2/15/1950,F,Latex\n{n + 3},{a}y,Ida,2/15/1950,F,Codeine\n")                                               # one row for each allergy
    m = file("a.csv", f"MRN,Allergen,Reaction\n{n + 1},Penicillin,hives\n{n + 2},Sulfa,rash\n")
    v = c.look(p, m)
    whole(v)
    assert v["made"]["patients"] == 3 and v["made"]["allergies"] == 3
    assert [x["row"] for x in v["files"][0]["bad"]] == [4, 5] and "family" in v["files"][0]["bad"][0]["why"]
    assert "stands for two people" in v["files"][1]["bad"][0]["why"]      # nobody can say whose rash it is
    c.bring(p, m)
    paula = c.rows("SELECT patient_id FROM patients WHERE last_name = %s AND first_name = 'Paula'", a)[0]["patient_id"]
    assert [r["substance"] for r in c.rows("SELECT substance FROM allergies WHERE patient_id = %s", paula)] == ["Penicillin"]
    assert len(c.chart(a + "y")["allergies"]) == 2


def test_who_has_a_chart_already_is_not_made_twice(c):
    a, b, n = name(), name(), int(num())
    one = c.register(first_name="Rosa", last_name=a, dob="1950-02-13", sex="F", phone="214-555-0100")
    two = c.register(first_name="Katherine", last_name=b, dob="1960-02-13", sex="F")
    p = file("p.csv", f"MRN,Last Name,First Name,DOB,Sex,Phone,Allergies\n{n},{a},Rosa,2/13/1950,F,214-555-0199,Latex\n{n + 1},{b},Kathy,2/13/1960,F,,Codeine\n")
    m = file("m.csv", f"MRN,Medication,Sig\n{n + 1},Timolol 0.5%,twice a day\n")
    v = c.look(p, m)
    whole(v)
    assert v["files"][0]["count"]["ask"] == 2 and v["asking"] == 2      # another phone number speaks against the first: a person decides
    assert v["ask"][0]["charts"][0]["patient_id"] == one and v["files"][1]["count"]["ask"] == 1 and "waits for an answer" in v["files"][1]["waiting"][0]["why"]
    yes = {"0:2": one, "0:3": two}
    v = c.look(p, m, answers=yes)
    assert v["made"] == {"patients": 0, "appointments": 0, "allergies": 2, "medications": 1, "problems": 0, "matched": 2} and v["onto"] == 2
    assert "214-555-0199" in v["files"][0]["notes"][0]["why"]            # the file says another number: named, not written over
    i = c.bring(p, m, answers=yes)["bring_id"]
    assert c.rows("SELECT phone FROM patients WHERE last_name = %s", a)[0]["phone"] == "214-555-0100"
    v = c.look(p, m)                                                       # and later files know who number n is
    assert not any(v["made"].values()) and v["asking"] == 0 and v["files"][0]["count"]["here"] == 2 and v["files"][1]["count"]["here"] == 1      # Kathy is Katherine: said once
    assert c.look(file("x.csv", f'Patient Name,DOB,Allergen,Reaction\n"{b}, Kathy",2/13/1960,Iodine,rash\n'))["made"]["allergies"] == 1
    c.back(i)
    assert len(c.rows("SELECT 1 FROM patients WHERE last_name = ANY(%s)", [a, b])) == 2 and not c.rows("SELECT 1 FROM allergies WHERE patient_id = %s", one)      # their charts were here before
    assert c.look(p, m, answers={"0:2": "new", "0:3": "new"})["made"]["patients"] == 2


def test_the_same_person_beyond_doubt_needs_no_question(c):
    a, n = name(), num()
    one = c.register(first_name="Rosa", last_name=a, dob="1950-02-13", phone="(214) 555-0100")
    v = c.look(file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a},ROSA,2/13/1950,2145550100\n"))
    assert v["files"][0]["count"]["here"] == 1 and v["asking"] == 0
    c.bring(file("p.csv", f"MRN,Last Name,First Name,DOB,Phone,Allergies\n{n},{a},ROSA,2/13/1950,2145550100,Latex\n"))
    assert [str(r["patient_id"]) for r in c.rows("SELECT patient_id FROM allergies WHERE patient_id = %s", one)] == [one]


def test_entries_find_their_patient_by_number_and_the_name_must_agree(c):
    a, n = name(), int(num())
    c.bring(file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a},Al,2/13/1950,\n{n + 1},{a}x,Bo,2/14/1950,\n"))
    v = c.look(file("a.csv", f'MRN,Patient Name,DOB,Allergen,Reaction\n{n},"{a}, Al",2/13/1950,Latex,rash\n{n + 1},"{a}, Al",2/13/1950,Sulfa,rash\n,"{a}x, Bo",2/14/1950,Codeine,rash\n,,,Iodine,rash\n{n + 7},,,Iodine,rash\n'))
    whole(v)
    f = v["files"][0]
    assert f["count"]["new"] == 2 and [x["row"] for x in f["bad"]] == [3, 5, 6] and "but this row says" in f["bad"][0]["why"]      # a shifted number column would file every allergy on the wrong chart


def test_a_joined_chart_and_a_corrected_name_are_still_found(c):
    a, n = name(), int(num())
    c.bring(file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a},Al,2/13/1950,\n"))
    pid = str(c.rows("SELECT patient_id FROM patients WHERE last_name = %s", a)[0]["patient_id"])
    kept = c.register(first_name="Al", last_name=a, dob="1950-02-13")
    x = c.c.get(f"/patients/{kept}/join/{pid}", headers=c.h["frontdesk"]).json()
    r = c.c.post(f"/patients/{kept}/join", headers=c.h["frontdesk"], json={"other": pid, "reason": "registered twice", "shown": x["shown"], "confirmed": [q["code"] for q in x["questions"]]})
    assert r.status_code == 200, r.text
    r = c.c.post(f"/patients/{kept}/correct", headers=c.h["frontdesk"], json={"first_name": "Al", "last_name": a + "new", "dob": "1950-02-13", "sex": "U", "reason": "married", "was": {"first_name": "Al", "last_name": a, "dob": "1950-02-13", "sex": "U"}})
    assert r.status_code == 200, r.text
    f = file("a.csv", f"MRN,Last Name,First Name,DOB,Allergen,Reaction\n{n},{a},Al,2/13/1950,Latex,rash\n")
    c.bring(f)
    assert [str(r["patient_id"]) for r in c.rows("SELECT patient_id FROM allergies WHERE patient_id = %s", kept)] == [kept]


def test_near_finds_the_same_charts_as_the_registration(env, c):  # noqa: F811
    """The quick search for thousands of rows against the front desk's own check."""
    r, some = random.Random(5), ["Ann", "Anna", "Mary Beth", "José", "Bill", "William", "O'Brien", "Obrien", "Van An", "An", "Lee", "Li", "Smith", "Smyth", "de la Cruz", "Cruz", "Marta", "Martha"]
    for _ in range(60):
        c.rows("INSERT INTO patients (clinic_id, first_name, last_name, dob, phone) SELECT clinic_id, %s, %s, %s, %s FROM clinics LIMIT 1 RETURNING 1", r.choice(some), r.choice(some), dt.date(1950, r.randint(1, 3), r.randint(1, 4)), r.choice([None, "214-555-0101", "555-0101", "214-555-0102"]))
    with scope(c) as conn:
        P, hits = bring_over.People(conn), 0
        for _ in range(150):
            p = {"first_name": r.choice(some), "last_name": r.choice(some), "dob": dt.date(1950, r.randint(1, 3), r.randint(1, 4)), "phone": r.choice([None, "214-555-0101", "5550101"]), "sex": "U"}
            slow = {i for i, x in P.charts.items() if max(patients.alike(p, f)[0] for f in P.faces(x))}
            assert {x["patient_id"] for _, x, _ in P.near(p)} == slow, p
            hits += len(slow)
        assert hits > 200


def scope(c):
    who = c.rows("SELECT clinic_id, user_id FROM users WHERE email = 'admin@demo.example'")[0]
    return db.scoped(str(who["clinic_id"]), str(who["user_id"]))


# ---------- insurers, doctors, bookings ----------

def test_an_insurer_s_name_is_no_payer_id(c):
    a, n = name(), int(num())
    f = file("p.csv", "MRN,Last Name,First Name,DOB,Insurance Name,Policy Number,Relationship to Insured,Subscriber Name,Subscriber DOB,Secondary Insurance,Secondary Policy Number\n"
             f'{n},{a},Al,2/13/1950,Aetna,W1,Self,,,Medicare,1EG4\n{n + 1},{a}x,Bo,2/14/1980,AETNA,W2,Spouse,"{a}x, Cy",3/20/1979,,\n{n + 2},{a}y,Di,2/15/1990,Aetna,W3,Child,,,,\n{n + 3},{a}z,Ed,2/16/1990,Self-Pay,,,,,,\n')
    v = c.look(f)
    assert {(q["name"], q["n"], q["payer_id"]) for q in v["payers"]} == {("Aetna", 2, ""), ("Medicare", 1, "")} and v["files"][0]["with_notes"] == 3      # the child's holder is missing: asked for no payer ID
    pay = {"aetna": "60054", "Medicare": "MB"}
    v = c.look(f, payers=pay)
    assert "held by somebody else (child)" in left(v["files"][0])[4] and len(left(v["files"][0])) == 1
    c.bring(f, payers=pay)
    x = {r["last_name"][len(a):]: r for r in c.rows("SELECT * FROM patients WHERE last_name LIKE %s", a + "%")}
    assert (x[""]["insurance_payer_id"], x[""]["insurance_member_id"], x[""]["second_payer_id"], x[""]["second_member_id"], x[""]["insurance_holder"]) == ("60054", "W1", "MB", "1EG4", None)
    assert x["x"]["insurance_holder"] == {"relation": "spouse", "first_name": "Cy", "last_name": a + "x", "dob": "1979-03-20"} and x["y"]["insurance_payer_id"] is None and x["z"]["insurance_payer_id"] is None


def test_bookings_keep_their_time_and_their_doctor(c):
    a, n, day = name(), int(num()), soon()
    p = file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a},Al,2/13/1950,\n")
    iso = f"{day:%Y-%m-%d}"
    b = file("b.csv", f"MRN,Appointment Date,Time,Provider,Reason,Status\n{n},{iso},09:15,Dr. Nobody,Check,Confirmed\n{n},{iso},,Demo Provider,Check,\n{n},2020-01-02,9:00,Demo Provider,Check,\n"
             f"{n},{iso},10:00,Demo Provider,Check,Cancelled by patient\n{n},{iso},11:00,Demo Provider,Sudden loss of vision right eye,Scheduled\n{n},{iso}T12:00:00-05:00,,Demo Provider,Later,\n{n},{iso},11:00,Demo Provider,Twice,\n")
    v = c.look(p, b)
    whole(v)
    f = v["files"][1]
    assert {r: w for r, w in left(f).items() if r in (2, 3)} == {2: 'no doctor is chosen for "Dr. Nobody"', 3: "there is no time"} and v["urgent"][0]["reason"].startswith("Sudden loss")
    assert {q["why"] for q in f["skipped"]} == {"the day is over", '"cancelled by patient" in the old system'} and "same minute (Sudden loss" in left(f)[8]
    me = v["providers"][0]["user_id"]
    i = c.bring(p, b, doctors={"Dr. Nobody": me})["bring_id"]
    pid = c.rows("SELECT patient_id FROM patients WHERE last_name = %s", a)[0]["patient_id"]
    assert sorted(r["starts_at"].astimezone(dt.timezone.utc).strftime("%H:%M") for r in c.rows("SELECT starts_at FROM appointments WHERE patient_id = %s", pid)) == ["09:15", "11:00", "17:00"]
    assert [r["urgent"] for r in c.rows("SELECT urgent FROM patient_calls WHERE patient_id = %s", pid)] == [True]      # a doctor sees it now, not on that day
    c.back(i)
    assert not c.rows("SELECT 1 FROM patient_calls WHERE patient_id = %s", pid) and not c.rows("SELECT 1 FROM patients WHERE patient_id = %s", pid)


# ---------- taking it back ----------

def test_taken_back_unless_somebody_has_worked_on_it(c):
    a, n = name(), int(num())
    p = file("p.csv", "MRN,Last Name,First Name,DOB,Phone,Allergies\n" + "".join(f"{n + i},{a}{LETTERS[i]},Al,2/{13 + i}/1950,,Latex\n" for i in range(6)))
    i = c.bring(p)["bring_id"]
    pid = [str(r["patient_id"]) for r in c.rows("SELECT patient_id FROM patients WHERE last_name LIKE %s ORDER BY last_name", a + "%")]
    c.c.get(f"/patients/{pid[0]}", headers=c.h["provider"])                                                                          # looked at: not worked on
    assert c.c.post(f"/patients/{pid[1]}/allergies", headers=c.h["technician"], json={"substance": "Iodine"}).status_code == 201        # something new
    x = c.rows("SELECT allergy_id FROM allergies WHERE patient_id = %s", pid[2])[0]["allergy_id"]
    assert c.c.post(f"/allergies/{x}/remove", headers=c.h["technician"], json={"reason": "not allergic"}).status_code == 200             # something changed
    assert c.c.post("/encounters", headers=c.h["provider"], json={"patient_id": pid[3]}).status_code == 201                              # a visit
    r = c.back(i, code=409)["detail"]
    assert r["code"] == "worked_on" and set(r["keep"]) == set(pid[1:4]) and len(r["some"]) == 3 and len(c.rows("SELECT 1 FROM patients WHERE last_name LIKE %s", a + "%")) == 6
    assert c.back(i, keep=r["keep"][:2], code=409)["detail"]["code"] == "worked_on"
    assert c.back(i, keep=r["keep"]) == {"kept": 3}
    assert {str(x["patient_id"]) for x in c.rows("SELECT patient_id FROM patients WHERE last_name LIKE %s", a + "%")} == set(pid[1:4])
    assert len(c.rows("SELECT 1 FROM allergies WHERE patient_id = ANY(%s)", [uuid.UUID(q) for q in pid])) == 4
    c.back(i, code=409)
    assert c.look(p)["made"]["patients"] == 3      # what stayed is still known
    log = c.rows("SELECT action, count(*) AS n FROM audit_logs WHERE table_name = 'patients' AND record_id = ANY(%s) AND action = 'DELETE' GROUP BY 1", pid)
    assert log[0]["n"] == 3


def test_a_later_import_goes_back_first(c):
    a, n = name(), num()
    one = c.bring(file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a},Al,2/13/1950,\n"))["bring_id"]
    two = c.bring(file("a.csv", f"MRN,Allergen,Reaction\n{n},Latex,rash\n"))["bring_id"]
    assert "Take that one back first" in c.back(one, code=409)["detail"]
    c.back(two)
    c.back(one)
    assert not c.rows("SELECT 1 FROM patients WHERE last_name = %s", a)


def test_nothing_is_stored_when_something_changed_meanwhile(c):
    a, n = name(), num()
    f = file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a},Kathy,2/13/1950,\n")
    state = c.look(f)["state"]
    c.register(first_name="Katherine", last_name=a, dob="1950-02-13")      # the front desk was quicker
    r = c.bring(f, state=state, code=409)["detail"]
    assert r["code"] == "changed" and r["look"]["asking"] == 1 and len(c.rows("SELECT 1 FROM patients WHERE last_name = %s", a)) == 1


def test_another_clinic_sees_and_moves_nothing(env, c):  # noqa: F811
    a, n = name(), num()
    f = file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a},Al,2/13/1950,\n")
    i = c.bring(f)["bring_id"]
    r = c.rows("INSERT INTO clinics (name, npi, tax_id, address_line, city, state, zip, time_zone) SELECT 'Other', npi, tax_id, address_line, city, state, zip, 'UTC' FROM clinics LIMIT 1 RETURNING clinic_id")[0]["clinic_id"]
    mail = f"{name().lower()}@demo.example"
    c.rows("INSERT INTO users (clinic_id, email, full_name, role, password_hash) SELECT %s, %s, 'Other Admin', 'admin', password_hash FROM users WHERE email = 'admin@demo.example' RETURNING 1", r, mail)
    other = Clinic(env, {**c.h, "admin": login(c.c, mail)})
    assert other.c.get("/bring-over", headers=other.h["admin"]).json() == [] and other.back(i, code=404)
    v = other.look(f)
    assert v["made"]["patients"] == 1 and v["asking"] == 0 and v["providers"] == []      # the same number there is another patient's


# ---------- a clinic of thousands, and files nobody has thought of ----------

def spoil(r, text):
    """One accident that happens to exported files."""
    lines = text.split("\n")
    i = r.randrange(1, len(lines))
    cells = lines[i].split(",")
    j = r.randrange(len(cells))
    match r.randrange(11):
        case 0: cells.pop(j)
        case 1: cells.insert(j, "")
        case 2: cells[j] = '"' + cells[j]
        case 3: cells[j] += ", Jr."
        case 4: cells[j] = ""
        case 5: cells[j] = cells[j].encode().decode("cp1252", errors="replace") + "Ã¼"
        case 6: lines[i] = lines[i][:r.randrange(len(lines[i]) + 1)]
        case 7: return "\n".join(lines[:i]) + "\n" + lines[i][:r.randrange(len(lines[i]) + 1)]
        case 8: cells[j], cells[j - 1] = cells[j - 1], cells[j]
        case 9: cells[j] = cells[j] + '"'
        case 10: cells[j] = cells[j] + "\n" + cells[j]
    lines[i] = ",".join(cells) if cells and lines[i].count(",") else lines[i]
    return "\n".join(lines)


def test_accidents_never_put_an_allergy_on_the_wrong_chart(c):
    """Random accidents in two files that belong together. Whatever would be brought in is true: this person exists with this birthday, and this allergy is theirs."""
    r = random.Random(11)
    for _ in range(120):
        n = r.randrange(10**7, 10**9)
        who = {str(n + i): (name(), r.choice(["Ann", "Bo", "Cy", "Di"]), dt.date(1950, r.randint(1, 12), r.randint(13, 28)), f"Drug{chr(65 + i)}") for i in range(12)}
        p = "MRN,Last Name,First Name,DOB,City\n" + "\n".join(f"{k},{x[0]},{x[1]},{us(x[2])},Boston" for k, x in who.items())
        a = "MRN,Last Name,Allergen,Reaction\n" + "\n".join(f"{k},{x[0]},{x[3]},hives" for k, x in who.items())
        for _ in range(r.randint(1, 4)):
            p = spoil(r, p) if r.random() < .5 else p
            a = spoil(r, a) if r.random() < .7 else a
        body = bring_over.LookIn(files=[file("p.csv", p), file("a.csv", a)])
        with scope(c) as conn:
            plan = bring_over.Plan(conn, body)
            whole(plan.answer())
        true = {x[0]: x for x in who.values()}
        for t, q, d, _ in plan.entries:
            last = q["last_name"].split("\n")[0]
            assert last in true or q["last_name"] in ("Boston", *(x[1] for x in who.values())), (q, p)
            if last in true and d["substance"].startswith("Drug"):
                assert d["substance"].split("\n")[0].split(",")[0] == true[last][3], (q, d, p, a)


def test_ten_thousand_patients_are_quick(c):
    r, n = random.Random(3), int(num())
    P, A = ["MRN,Last Name,First Name,DOB,Sex,Phone"], ["MRN,Allergen,Reaction"]
    for i in range(10_000):
        P.append(f"{n + i},{name()},{name()},{r.randint(1, 12)}/{r.randint(1, 28)}/{r.randint(1930, 2010)},F,214-{r.randint(200, 999)}-{r.randint(1000, 9999)}")
        A.append(f"{n + i},Penicillin,hives")
    f = [file("p.csv", "\n".join(P)), file("a.csv", "\n".join(A))]
    took, v = [time.time()], c.look(*f)
    took.append(time.time())
    i = c.bring(*f, state=v["state"])
    took.append(time.time())
    c.back(i["bring_id"])
    took.append(time.time())
    steps = [b - a for a, b in zip(took, took[1:])]
    assert i["made"]["patients"] == 10_000 and max(steps) < 25, steps      # the browser gives up on a silent answer after 30 seconds


# ---------- what the first two reviewers found ----------

def plan(c, *files, **kw):
    """The rows as the server judged them, without the page: [[(row, new | here | skip | bad | ask, why, entries)] per file]."""
    with scope(c) as conn:
        p = bring_over.Plan(conn, bring_over.LookIn(files=list(files), **kw))
        return [f.stop or [(r.n, r.out, "; ".join([r.why, *r.notes]).strip("; "), [d for _, d in r.made]) for r in f.rows] for f in p.files], p


def many(c, heads, *rows, people=1, **kw):
    """One new patient and a file about them: what becomes of each row."""
    n = int(num())
    p = file("p.csv", "MRN,Last Name,First Name,DOB,Phone\n" + "".join(f"{n + i},{name()},Wilfreda,11/{13 + i}/1929,\n" for i in range(people)))
    f = file("x.csv", f"MRN,{heads}\n" + "".join(f"{n},{r}\n" for r in rows), **kw.pop("file", {}))
    return plan(c, p, f, **kw)[0][1]


def test_the_right_number_among_several(c):
    a, n = name(), int(num())
    p = file("p.csv", f"Patient ID,MRN,Account Number,Last Name,First Name,DOB,Phone\n{n},{n + 1},77{n},{a},Al,2/13/1950,\n{n + 1},{n + 5},77{n},{a}x,Bo,2/14/1950,\n")
    both = file("a.csv", f"Patient ID,MRN,Allergen,Reaction\n{n},{n + 1},Sulfa,rash\n{n},{n + 5},Latex,rash\n")
    (rows, got), pl = plan(c, p, both)
    assert [r[1] for r in rows] == ["new", "new"] and got[0][1] == "new" and got[1][1] == "bad" and "two different patients" in got[1][2]
    assert pl.entries[0][1]["last_name"] == a                                   # and not the patient whose Patient ID is Al's MRN
    (_, got), pl = plan(c, p, file("a.csv", f"MRN,Allergen,Reaction\n{n + 1},Sulfa,rash\n"))
    assert pl.entries[0][1]["last_name"] == a
    (_, got), _ = plan(c, p, file("a.csv", f"Chart Number,Allergen,Reaction\n{n},Sulfa,rash\n"))
    assert got[0][1] == "bad" and ("not one of the numbers" in got[0][2] or "there is no patient" in got[0][2])
    (_, got), _ = plan(c, p, file("a.csv", f"Account Number,Allergen,Reaction\n77{n},Sulfa,rash\n"))
    assert got[0][1] == "bad" and "two people" in got[0][2]                       # a family's account: the patients come, by their own numbers, and nothing is hung on it
    c.bring(p)
    (got,), pl = plan(c, both)
    assert got[0][1] == "new" and pl.entries[0][1]["last_name"] == a and got[1][1] == "bad"


def test_a_number_never_finds_an_older_patient_in_place_of_the_one_in_the_file(c):
    a, n = name(), int(num())
    c.bring(file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a},Al,2/13/1950,\n"))
    m = file("m.csv", f"MRN,Medication,Sig\n{n},Timolol 0.5%,twice a day\n")
    # the row of this patient cannot be read, or says somebody else: his medicine does not go to Al
    for row in (f"{n},{a}y,Bo,,\n", f"{n},{a}y,Bo,2/14/1961,\n"):
        (_, got), _ = plan(c, file("p2.csv", "MRN,Last Name,First Name,DOB,Phone\n" + row), m)
        assert got[0][1] == "bad", got
    # a list of patients without numbers, and a list of medicines with them
    p = file("p3.csv", f"Last Name,First Name,DOB,Phone\n{a}z,Cy,2/15/1950,\n")
    (_, got), _ = plan(c, p, m)
    assert got[0][1] == "bad" and "no number" in got[0][2]
    (_, got), pl = plan(c, p, file("m.csv", f"MRN,Last Name,First Name,DOB,Medication,Sig\n{n},{a}z,Cy,2/15/1950,Timolol 0.5%,twice a day\n"))
    assert got[0][1] == "new" and pl.entries[0][1]["last_name"] == a + "z"
    v = c.look(m)["files"][0]
    assert v["count"]["new"] == 1 and "found by the number alone" in " ".join(v["says"])


def test_one_person_registered_twice_in_the_old_system(c):
    a, n = name(), int(num())
    p = file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a},Al,2/13/1950,\n{n + 1},{a},Al,2/13/1950,\n")
    m = file("a.csv", f"MRN,Allergen,Reaction\n{n + 1},Sulfa,rash\n")
    (rows, got), _ = plan(c, p, m)
    assert [r[1] for r in rows] == ["new", "ask"] and got[0][1] == "ask"
    v = c.look(p, m)
    assert v["ask"][0]["charts"][0]["patient_id"] == "row:0:2" and "another number" in v["ask"][0]["charts"][0]["why"]
    (rows, got), pl = plan(c, p, m, answers={"0:3": "row:0:2"})
    assert [r[1] for r in rows] == ["new", "skip"] and got[0][1] == "new" and pl.made()["patients"] == 1
    c.bring(p, m, answers={"0:3": "row:0:2"})
    assert len(c.chart(a)["allergies"]) == 1
    v = c.look(p, m)
    assert not any(v["made"].values()) and not v["asking"]                          # both numbers are known now
    # a third number, in a later file: neither made again in silence nor taken for the same
    v = c.look(file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n + 7},{a},Al,2/13/1950,\n"))
    assert v["files"][0]["count"]["ask"] == 1 and "with another number of the old system" in v["ask"][0]["charts"][0]["why"]


def test_a_name_finds_nobody_while_two_may_be_meant(c):
    a = name()
    p = file("p.csv", f"Last Name,First Name,DOB,Phone,Status\n{a},Olaf,7/3/1931,,Deceased\n{a}x,Bo,2/14/1950,,Zombie\n")
    c.register(first_name="Olaf", last_name=a, dob="1931-07-03", sex="M")
    (_, got), _ = plan(c, p, file("a.csv", f"Last Name,First Name,DOB,Allergen,Reaction\n{a},Olaf,7/3/1931,Sulfa,rash\n{a}x,Bo,2/14/1950,Sulfa,rash\n"))
    assert [r[1] for r in got] == ["bad", "ask"]


@pytest.mark.parametrize("cells,want", [      # day, time
    ("{d} 10:30 - 11:00 AM,", "10:30"), ("{d},1:00-1:30 PM", "13:00"), ("{d},11:30 - 12:15 PM", "11:30"), ("{d},10:30", "10:30"), ("{d},10:30:00-05:00", "15:30"),
    ("{d},1/1/1900 2:15 PM", "14:15"), ("{d} 00:00:00,2:15 PM", "14:15"), ("{d},1/2/2020 2:15 PM", "another day"), ("{d} 9:00 AM,10:00 AM", "beside the day"), ("{d},2:30 AM", "in the night"),
    ("{d},10:30-05:00", "not a time"), ("{d},2:30", "ask"), ("{d},25:00", "not a time"), ("{d}T10:00:00+99:99,", "not a time"), ("9999-12-31T22:00:00-05:00,", "not a time"),
])
def test_the_hour_of_a_booking(c, cells, want):
    day = f"{soon():%Y-%m-%d}"
    n, a = num(), name()
    files = file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a},Al,2/13/1950,\n"), file("b.csv", f"MRN,Appointment Date,Appointment Time,Provider\n{n},{cells.format(d=day)},Demo Provider\n")
    r = plan(c, *files)[0][1][0]
    if want[0].isdigit():
        assert r[1] == "new" and r[3][0]["at"].strftime("%H:%M") == want, r
    elif want == "ask":
        assert r[1] == "ask"
        v = c.look(*files)
        (q,) = v["words"]
        assert q["topic"] == "times" and plan(c, *files, words={q["key"]: "on"})[0][1][0][3][0]["at"].strftime("%H:%M") == "14:30" and plan(c, *files, words={q["key"]: "over"})[0][1][0][1] == "bad"
    else:
        assert r[1] == "bad" and want in r[2], r


def test_two_thirty_beside_times_of_the_24_hour_clock_is_the_night(c):
    d = f"{soon():%Y-%m-%d}"
    got = many(c, "Appointment Date,Appointment Time,Provider", f"{d},14:15,Demo Provider", f"{d},2:30,Demo Provider", f"{d},6:45,Demo Provider")
    assert [r[1] for r in got] == ["new", "bad", "new"] and "in the night" in got[1][2]


@pytest.mark.parametrize("heads,row,want", [
    ("Medication,Sig,Status", "Timolol,bid,Active", "new"), ("Medication,Sig,Status", "Timolol,bid,Discontinued by PCP", "skip"), ("Medication,Sig,Status", "Timolol,bid,on hold", "ask"),
    ("Medication,Sig,Status", "Timolol,bid,Not Active", "skip"), ("Medication,Sig,Active", "Timolol,bid,N", "skip"), ("Medication,Sig,Active", "Timolol,bid,Y", "new"), ("Medication,Sig,Is Active,Status", "Timolol,bid,Y,Stopped", "skip"),
    ("Medication,Sig,End Date", "Timolol,bid,6/30/99", "skip"), ("Medication,Sig,End Date", "Timolol,bid,1/1/1900", "new"), ("Medication,Sig,End Date", "Timolol,bid,0000-00-00", "new"), ("Medication,Sig,End Date", "Timolol,bid,12/31/2099", "new"),
    ("Medication,Sig,End Date,Discontinued Date", "Timolol,bid,,6/30/2020", "skip"), ("Medication,Sig,Discontinued", "Timolol,bid,Yes", "skip"), ("Medication,Sig,Discontinued", "Timolol,bid,No", "new"), ("Medication,Sig,Discontinued", "Timolol,bid,maybe", "bad"),
    ("Allergen,Reaction,Status", "Sulfa,rash,Refuted", "skip"), ("Allergen,Reaction,Status", "Sulfa,rash,Entered in error", "skip"), ("Allergen,Reaction,Status", "Sulfa,rash,A", "ask"),
    ("Diagnosis,ICD10,Status", "Glaucoma,H40.9,Family history", "skip"), ("Diagnosis,ICD10,Status", "Glaucoma,H40.9,Rule out", "skip"), ("Diagnosis,ICD10,Status", "Glaucoma,H40.9,Stable", "ask"), ("Diagnosis,ICD10,Date Resolved", "Glaucoma,H40.9,3/2/2019", "skip"),
])
def test_what_is_over_does_not_stand_on_the_chart_as_current(c, heads, row, want):
    (r,) = many(c, heads, row)
    assert r[1] == want, r


def test_a_word_of_the_old_system_is_asked_about_once(c):
    n, a, d = num(), name(), f"{soon():%Y-%m-%d}"
    p = file("p.csv", f"MRN,Last Name,First Name,DOB,Phone,Status\n{n},{a},Al,2/13/1950,,Active\n{n}1,{a}x,Bo,2/13/1950,,Inactive\n{n}2,{a}y,Cy,2/13/1950,,Expired\n")
    b = file("b.csv", f"MRN,Appointment Date,Appointment Time,Provider,Appointment Status\n{n},{d},9:00,Demo Provider,RSCH\n{n},{d},9:30,Demo Provider,rsch.\n{n},{d},10:00,Demo Provider,Left message\n{n},2020-01-02,10:00,Demo Provider,Checked out late\n")
    v = c.look(p, b)
    assert {(q["topic"], q["word"], q["n"]) for q in v["words"]} == {("patients", "Inactive", 1), ("appointments", "RSCH", 2), ("appointments", "Left message", 1)}
    assert v["files"][0]["count"]["ask"] == 1 and v["files"][1]["count"]["ask"] == 3
    say = {q["key"]: "over" if q["word"] == "RSCH" else "on" for q in v["words"]}
    (rows, got), _ = plan(c, p, b, words=say)
    assert [r[1] for r in rows] == ["new", "new", "skip"] and [r[1] for r in got] == ["skip", "skip", "new", "skip"]


def test_what_was_called_off_there_and_stands_here_is_said_out_loud(c):
    n, a, d = num(), name(), f"{soon():%Y-%m-%d}"
    p = file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a},Al,2/13/1950,\n")
    b = lambda word, at="9:00": file("b.csv", f"MRN,Appointment Date,Appointment Time,Provider,Appointment Status\n{n},{d},{at},Demo Provider,{word}\n")      # noqa: E731
    m = lambda word: file("m.csv", f"MRN,Medication,Sig,Status\n{n},Timolol 0.5%,twice a day,{word}\n")      # noqa: E731
    c.bring(p, b("Scheduled"), m("Active"))
    (x, y), _ = plan(c, b("Cancelled"), m("Stopped"))
    assert x[0][1] == y[0][1] == "bad" and "stands on the schedule here" in x[0][2] and "stands on the chart here" in y[0][2]
    (x,), _ = plan(c, b("Scheduled", "11:00"))
    assert x[0][1] == "new" and "was it moved?" in x[0][2]


def test_what_somebody_ended_here_does_not_come_back_in_other_words(c):
    n, a = num(), name()
    c.bring(file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a},Al,2/13/1950,\n"), file("m.csv", f"MRN,Medication,Sig,Eye\n{n},Timolol 0.5%,twice a day,OD\n{n},Latanoprost,at bedtime,OU\n"),
            file("a.csv", f"MRN,Allergen,Reaction\n{n},Sulfa,rash\n"))
    chart = c.chart(a)
    x = next(m for m in chart["medications"] if m["name"].startswith("Tim"))["med_id"]
    assert c.c.post(f"/medications/{x}/stop", headers=c.h["provider"], json={"reason": "bradycardia"}).status_code == 200
    assert c.c.post(f"/allergies/{chart['allergies'][0]['allergy_id']}/remove", headers=c.h["technician"], json={"reason": "it was a cousin"}).status_code == 200
    (m, al), _ = plan(c, file("m.csv", f"MRN,Medication,Sig,Eye\n{n},Timoptic 0.5% drops,1 gtt BID,OD\n{n},Timolol 0.5%,twice a day,OS\n{n},Xalatan,1 drop nightly,OD\n"), file("a.csv", f"MRN,Allergen,Reaction\n{n},Sulfa drugs,hives\n{n},Penicillin,hives\n"))
    assert [r[1] for r in m] == ["here", "new", "here"] and "bradycardia" in m[0][2] and "in other words" in m[2][2]
    assert [r[1] for r in al] == ["here", "new"] and "it was a cousin" in al[0][2]


@pytest.mark.parametrize("heads,row,want", [
    ("Allergen,Reaction", ",hives", "bad"), ("Allergen,Reaction", "NKDA,", "skip"), ("Allergen,Reaction", "No known drug allergy (situation),", "skip"), ("Allergen,Reaction", "NKDA except sulfa,", "bad"), ("Allergen,Reaction", "No latex allergy,", "bad"),
    ("Allergen,Reaction", "Denies penicillin,", "bad"), ("Allergen,Reaction", "Novocain,", "new"), ("Allergen,Reaction", "Other,", "bad"), ("Allergen,Reaction", "Penicillin,", "new"),
    ("Medication,Sig", "none,", "skip"), ("Medication,Sig", "Patient denies taking any medications,", "skip"), ("Medication,Sig", "Not taking timolol,", "bad"), ("Medication,Strength,Sig", "Dorzolamide 2%,0.5%,bid", "bad"),
    ("Medication,Eye,Sig", "Timolol 0.5%,OD,1 gtt left eye bid", "bad"), ("Diagnosis,ICD10", "Y,", "bad"), ("Diagnosis,ICD10", "No diabetic retinopathy,", "bad"), ("Diagnosis,ICD10", "Glaucoma,H40.9", "new"),
    ("Diagnosis,ICD10,Eye", "Glaucoma suspect,H40.001,OS", "bad"), ("Diagnosis,ICD10", ",Z99.99", "bad"),
])
def test_what_an_entry_says(c, heads, row, want):
    (r,) = many(c, heads, row)
    assert r[1] == want, r


def test_details_of_an_entry(c):
    one = lambda heads, row: many(c, heads, row)[0][3][0]      # noqa: E731
    m = one("Medication,Strength,Units,Route,Sig", "Timolol,0.5,%,OD,twice a day")
    assert (m["name"], m["eye"], m["sig"]) == ("Timolol 0.5 %", "OD", "twice a day")
    m = one("Medication,Strength,Sig", "Timolol 0.5%,1 drop,twice a day")
    assert (m["name"], m["sig"]) == ("Timolol 0.5%", "1 drop twice a day")
    m = one("Medication,Strength,Route,Sig", "Insulin,100 unit,subcutaneous,at night")
    assert (m["name"], m["eye"], m["sig"]) == ("Insulin 100 unit", "NA", "at night subcutaneous")
    d = one("Diagnosis,ICD10,Eye", "Breast cancer,C50.911,Right")
    assert (d["description"], d["eye"], d["code"]) == ("Breast cancer, Right", "NA", "C50.911")
    (r,) = many(c, "Diagnosis,ICD10", "Lens replaced by implant,V43.1")
    assert r[1] == "new" and r[3][0]["code"] is None and "ICD-10" in r[2]


def test_a_file_without_a_heading_keeps_its_first_patient(c):
    a, n = name(), int(num())
    f = file("p.csv", f"{n},{a},Al,2/13/1950\n{n + 1},{a}x,Bo,2/14/1950\n")
    v = c.look({**f, "kind": "patients"})["files"][0]
    assert v["heads"] == {"ask": True, "none": True} and [x["head"] for x in v["columns"]] == ["column 1", "column 2", "column 3", "column 4"]
    f |= {"kind": "patients", "columns": {"0": "number", "1": "last", "2": "first", "3": "dob"}}
    assert [r[0] for r in plan(c, f)[0][0]] == [1, 2] and len(plan(c, {**f, "heads": "yes"})[0][0]) == 1


def test_rows_that_are_too_wide_and_rows_above_the_heading(c):
    a, n = name(), int(num())
    got = plan(c, file("p.csv", f"Export of June 5\nMRN,Last Name,First Name,DOB,Phone\n{n},{a},Al,2/13/1950,\n{n + 1},{a}, Jr,Bo,2/14/1950,\n{n + 2},{a}y,Cy,2/15/1950,,\n"))[0][0]
    assert [r[1] for r in got] == ["new", "bad", "bad"]
    v = c.look(file("p.csv", f"Export of June 5\nMRN,Last Name,First Name,DOB,Phone\n{n},{a},Al,2/13/1950,"))["files"][0]
    assert any("Export of June 5" in s for s in v["says"]) and any("without a line break" in s for s in v["says"])
    v = c.look(file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a},Al,2/13/1950,,\n{n + 1},{a}x,Al,2/13/1950,,\n"))["files"][0]
    assert v["count"]["new"] == 2                                                   # a comma at the end of every row


def test_each_date_column_shows_its_own_order(c):
    d = soon()
    text = f"MRN,Last Name,First Name,DOB,Appointment Date,Appointment Time,Provider\n{{n}},{{a}},Al,14.03.1950,{d.month}/{d.day}/{d.year},9:00,Demo Provider\n"
    f = file("b.csv", text.format(n=num(), a=name()))
    (p,), _ = plan(c, file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{num()},{name()},Al,14.03.1950,\n{num()},{name()},Bo,02.03.1950,\n"))
    assert p[1][3][0]["dob"] == dt.date(1950, 3, 2)
    got = bring_over.File(0, bring_over.FileIn(**f), dt.date.today()).ways
    assert got["dob"][0] == "dmy" and (d.day > 12 or got["day"][0] is None or d.day == d.month)      # 1/5/2027 beside 14.03.1950: nobody can know


def test_a_file_that_excel_has_turned_around_is_refused(c):
    n, a = int(num()), name()
    rows = ["1950-04-03", "25/03/1950", "1961-02-01", "28/11/1949", "1970-12-05", "13/01/1940"]
    (got,), _ = plan(c, file("p.csv", "MRN,Last Name,First Name,DOB,Phone\n" + "".join(f"{n + i},{a}{LETTERS[i]},Al,{d},\n" for i, d in enumerate(rows))))
    assert [r[1] for r in got] == ["bad", "new"] * 3 and "Excel" in got[0][2]


def test_phones_and_birthdays_that_are_none(c):
    n, a = int(num()), name()
    (got,), _ = plan(c, file("p.csv", f"MRN,Last Name,First Name,DOB,Home Phone,Cell Phone\n{n},{a},Al,2/13/1950,000-000-0000,214-555-7731\n{n + 1},{a}x,Bo,1/1/1900,,\n"))
    assert got[0][3][0]["phone"] == "214-555-7731" and "000-000-0000" in got[0][2] and got[1][1] == "bad"
    v = c.look(file("p.csv", f"MRN,Last Name,First Name,DOB,Home Phone,Cell Phone\n{n},{a},Al,2/13/1950,214-555-7741,214-555-7742\n"))["files"][0]
    assert any("second phone number" in s for s in v["says"])
    v = c.look(file("p.csv", f"MRN,Last Name,First Name,DOB,Sex,Emergency Contact,Phone,Alert\n{n},{a},Al,2/13/1950,M,Eve,214-555-0101,Glaucoma\n"))["files"][0]
    assert v["columns"][6]["field"] == "" and v["columns"][6]["behind"] == "Emergency Contact" and v["columns"][7]["grave"]


def test_a_father_of_the_same_name_holds_his_own_plan(c):
    n, a = int(num()), name()
    (got,), _ = plan(c, file("p.csv", f"MRN,Last Name,First Name,DOB,Payer ID,Policy Number,Relationship to Insured,Subscriber Name,Subscriber DOB\n{n},{a},Al,2/13/1990,60054,W1,Self,\"{a}, Al\",2/13/1955\n"
                               f"{n + 1},{a}x,Bo,2/13/1990,60054,W2,,\"{a}x, Bo\",2/13/1990\n"))
    assert "insurance_payer_id" not in got[0][3][0] and "says that the patient holds it" in got[0][2] and got[1][3][0]["insurance_payer_id"] == "60054"


def test_alphabets(c):
    n, a = num(), name()
    v = c.look(file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a}é,Zoë,2/13/1950,\n", encoding="cp1252"))["files"][0]
    assert v["count"]["new"] == 1 and any("Zoë" in s for s in v["says"])
    (got,), _ = plan(c, file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a}é,Zoë,2/13/1950,\n".encode().decode("cp1252")))
    assert got[0][1] == "bad"


def test_the_file_of_leftovers_remembers_how_dates_and_names_are_written(c):
    n, a = int(num()), name()
    f = file("p.csv", f"MRN,Patient Name,DOB,Phone\n{n},{a} Al,3/4/1950,\n{n + 1},{a}x Bo,,\n", dates="dmy", names="last_first")
    v = c.look(f)["files"][0]
    back = v["leftovers"].replace(f"{a}x Bo,", f"{a}x Bo,5/6/1951")
    (got,), _ = plan(c, file("left.csv", back))
    assert got[0][1] == "new" and got[0][3][0]["dob"] == dt.date(1951, 6, 5) and got[0][3][0]["first_name"] == "Bo", got


@pytest.mark.parametrize("body", [{"files": [{"name": "x\u0000.csv", "data": "QQ=="}]}, {"files": [{"name": "x.csv", "data": "ünicode"}]}, {"files": [{"name": "x.csv", "data": ""}]}, {"files": [{"name": "x.csv", "data": "QQ==", "columns": {"99": "dob"}}]}])
def test_odd_requests_are_answered(c, body):
    assert c.c.post("/bring-over/look", headers=c.h["admin"], json=body).status_code in (200, 422)
    n = num()
    p = file("p.csv", f"MRN,Last Name,First Name,DOB,Insurance Name\n{n},{name()},Al,2/13/1950,Aetna\n")
    c.look(p, payers={"Aetna": "6\u00000054"}, code=422)
    c.look(p, payers={"Aetna": "6" * 81}, code=422)


def test_taking_back_sees_answers_to_calls_and_opens_reminders_again(c):
    n, a, d = num(), name(), f"{soon():%Y-%m-%d}"
    p = file("p.csv", f"MRN,Last Name,First Name,DOB,Phone\n{n},{a},Al,2/13/1950,\n")
    i = c.bring(p, file("b.csv", f"MRN,Appointment Date,Appointment Time,Provider,Reason\n{n},{d},9:00,Demo Provider,Sudden loss of vision right eye\n"))["bring_id"]
    call = c.rows("SELECT call_id, patient_id FROM patient_calls WHERE patient_id = (SELECT patient_id FROM patients WHERE last_name = %s)", a)[0]
    r = c.c.post(f"/calls/{call['call_id']}/answer", headers=c.h["provider"], json={"answer": "callback"})
    assert r.status_code in (200, 201), r.text
    assert c.back(i, code=409)["detail"]["keep"] == [str(call["patient_id"])]
    # an allergy said at a visit leaves a reminder; the file brings that allergy and closes it; taken back, it is open again, and nothing of this counts as work on the chart
    b = name()
    pid = c.register(first_name="Oskar", last_name=b, dob="1932-08-04", sex="M")
    who = c.rows("SELECT clinic_id, user_id FROM users WHERE email = 'admin@demo.example'")[0]
    with db.scoped(str(who["clinic_id"]), str(who["user_id"])) as conn:
        from app import said_risks
        title = said_risks.ALLERGY_TASK + "penicillin"
        t = conn.execute("INSERT INTO tasks (clinic_id, patient_id, kind, role, title) VALUES (%s, %s, 'clinical', 'technician', %s) RETURNING task_id", (who["clinic_id"], pid, title)).fetchone()["task_id"]
        assert said_risks.recorded(title, {"allergies": [{"substance": "Penicillin"}], "problems": []})
    f = file("a.csv", f"Last Name,First Name,DOB,Allergen,Reaction\n{b},Oskar,1932-08-04,Penicillin,hives\n")
    i = c.bring(f)["bring_id"]
    state = lambda: c.rows("SELECT status FROM tasks WHERE task_id = %s", t)[0]["status"]      # noqa: E731
    assert state() == "done"
    c.back(i)
    assert state() == "open" and not c.chart(b)["allergies"]


def test_after_two_joined_charts_are_separated_the_same_file_asks_again(c):
    a, n = name(), num()
    from tests.test_join_charts import joined, separate
    one, two = c.register(first_name="Otto", last_name=a, dob="1933-09-05", sex="M"), c.register(first_name="Ottokar", last_name=a, dob="1933-09-05", sex="M")
    join = joined(c.env, c.h, one, two)
    f = file("p.csv", f"MRN,Last Name,First Name,DOB,Phone,Allergies\n{n},{a},Otto,1933-09-05,,Latex\n")
    c.bring(f, answers={"0:2": one})
    assert not any(c.look(f)["made"].values())
    r = separate(c.env, c.h, join)
    assert r.status_code in (200, 201), r.text
    v = c.look(f)
    assert v["files"][0]["count"]["here"] == 1 or v["files"][0]["count"]["ask"] == 1      # nothing is taken for known
    assert all(k["key"].startswith("separated:") for k in c.rows("SELECT key FROM brought_rows WHERE chart = %s", one))


# ---------- found while the first reviewers' files ran against the repaired version ----------

def some_doctor(c):
    return str(c.rows("SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0]["user_id"])


def test_a_time_range_does_not_hide_how_the_days_are_written(c):
    """"07.04.2027 8:45 AM - 9:45 AM": the order of day and month was looked for in the whole cell, not found, and taken for month first."""
    y = dt.date.today().year + 1
    one = many(c, "Appointment Date/Time,Provider,Status", f"07.04.{y} 8:45 AM - 9:45 AM,,Scheduled", doctors={"": some_doctor(c)})
    assert one[0][1] in ("ask", "bad") and "two ways" in one[0][2]
    two = many(c, "Appointment Date/Time,Provider,Status", f"07.04.{y} 8:45 AM - 9:45 AM,,Scheduled", f"29.04.{y} 1:00 PM - 2:00 PM,,Scheduled", doctors={"": some_doctor(c)})
    assert [r[1] for r in two] == ["new", "new"] and two[0][3][0]["at"].date() == dt.date(y, 4, 7)


def test_a_booking_asks_for_its_doctor_and_its_word_at_once(c):
    y = dt.date.today().year + 1
    n = int(num())
    p = file("p.csv", f"MRN,Last Name,First Name,DOB\n{n},{name()},Al,2/13/1950\n")
    _, pl = plan(c, p, file("b.csv", f"MRN,Date,Time,Provider,Status\n{n},{y}-04-07,9:15 AM,Dr. Oldname,Left message\n"))
    assert list(pl.asked.doctors) == ["Dr. Oldname"] and len(pl.asked.words) == 1


def test_a_reason_that_says_cancelled_is_no_booking(c):
    y = dt.date.today().year + 1
    rows = many(c, "Date,Time,Reason,Status", f"{y}-04-07,9:15 AM,CANCELLED - flu,Scheduled", f"{y}-04-08,9:15 AM,,CXL", doctors={"": some_doctor(c)})
    assert rows[0][1] == "ask" and "CANCELLED - flu" in rows[0][2] and rows[1][1] == "skip"


# ---------- what the second pair of reviewers found ----------

def iso(d):
    return f"{d:%Y-%m-%d}"


A, R, S, M, D = "Allergen,Reaction", "Allergen,Reaction,Status", "Medication,Sig,Status", "Medication,Sig", "Diagnosis,ICD10"


@pytest.mark.parametrize("heads,row,want", [
    # a tick is a tick, in whatever column it stands
    ("Medication,Sig,Discontinued", "Timolol,bid,X", "skip"), ("Allergen,Reaction,Inactive", "Sulfa,rash,x", "skip"), ("Diagnosis,ICD10,Resolved", "Glaucoma,H40.9,X", "skip"), ("Medication,Sig,Active", "Timolol,bid,X", "ask"),
    # "active" with something behind it
    (S, "Timolol,bid,Active - Discontinued", "ask"), (S, "Timolol,bid,Active until 1/1/2020", "ask"), (R, "Sulfa,rash,active?", "ask"), (R, "Sulfa,rash,Active - tolerated", "ask"), (S, "Timolol,bid,Active Medication", "new"), (S, "Timolol,bid,active (verified)", "new"),
    # the words of the entry itself
    (M, "Aspirin (stopped),daily", "bad"), (M, "Aspirin,(not taking) daily", "bad"), (M, "Aspirin,Stop taking", "bad"), (M, "Doxycycline,daily for 7 days then stop", "new"), (A, "Penicillin (resolved),", "bad"), (A, "Tolerates penicillin,", "bad"),
    (A, "Family history of penicillin allergy,", "bad"), (A, "Penicillin - NOT allergic,", "bad"), (A, "Latex - none,", "bad"), (A, "Penicillin,NKDA", "bad"), (D, "Iritis OD - resolved,", "bad"), (D, "Family history of glaucoma,Z83.511", "new"),
    # none, and no word of what it is
    *((A, f"{x},", "skip") for x in ("Negative", "Nothing known", "Zero", "0 allergies", "NKAD", "UNKNOWN ALLERGIES", "Unable to assess", "Allergy status unknown", "Non-contributory")), (M, "Patient takes no medications,", "skip"), (M, "zero,", "skip"),
    (M, "See med list,", "bad"), (M, "Medications reviewed,", "bad"), (A, "Reviewed,", "bad"), *((D, f"{x},", "skip") for x in ("Healthy", "Normal exam", "WNL", "Unremarkable")), (D, "Normal tension glaucoma,", "new"), (D, "366.16,", "bad"), (A, "12345,", "bad"),
    # the end of something
    *(("Medication,Sig,End Date", f"Timolol,bid,{x}", "new") for x in ("1753-01-01", "1/1/1753", "12/30/1899", "12/31/1899 12:00:00 AM", "1/1/1970", "01/01/1901", "  /  /", "12:00:00 AM", "ongoing", "Present", "9999-12-31", "12/31/9999")),
    ("Medication,Sig,End Date", "Timolol,bid,2/1/1970", "skip"), ("Medication,Sig,End Date", "Timolol,bid,1/1/2001", "skip"),
])
def test_ticks_ends_and_words_that_say_it_is_over(c, heads, row, want):
    (r,) = many(c, heads, row)
    assert r[1] == want, r


def test_a_row_without_the_tick_is_asked_about(c):
    rows = many(c, "Medication,Sig,Active", "Timolol,bid,X", "Aspirin,daily,")
    assert [r[1] for r in rows] == ["ask", "ask"]
    n = int(num())
    p, m = file("p.csv", f"MRN,Last Name,First Name,DOB,Interpreter Needed\n{n},{name()},Al,2/13/1950,X\n"), file("m.csv", f"MRN,Medication,Sig,Active\n{n},Timolol,bid,X\n{n},Aspirin,daily,\n")
    v = c.look(p, m)
    say = {q["key"]: "on" if q["word"] == "X" else "over" for q in v["words"]}
    (x, got), _ = plan(c, p, m, words=say)
    assert len(say) == 2 and [r[1] for r in got] == ["new", "skip"] and x[0][3][0]["needs_interpreter"] is True


@pytest.mark.parametrize("row,code,words,eye", [
    ("J45.909,", "J45.909", "asthma", "NA"), ("H40.1111 Primary open-angle glaucoma right eye moderate,", "H40.1111", "Primary open-angle glaucoma right eye moderate", "OD"), ("Dry eye (H04.123),", "H04.123", "Dry eye", "OU"),
    ("H401131 - POAG,", "H40.1131", "POAG", "OU"), ("B12 deficiency,", None, "B12 deficiency", "NA"), ("366.16 Nuclear sclerosis,", None, "366.16 Nuclear sclerosis", "NA"), ("H40.9 Glaucoma,H40.9", "H40.9", "Glaucoma", "NA"),
])
def test_a_code_among_the_words_is_known_as_one(c, row, code, words, eye):
    """Asthma as "J45.909" in the column of the diagnosis: no drug check would have known it."""
    (r,) = many(c, D, row)
    d = r[3][0]
    assert d["code"] == code and words.lower() in d["description"].lower() and d["eye"] == eye, r
    n = num()
    (r,), _ = plan(c, file("p.csv", f"MRN,Last Name,First Name,DOB,Problems\n{n},{name()},Al,2/13/1950,J45.909; Dry eye\n"))
    assert [x.get("code") for x in r[0][3][1:]] == ["J45.909", None]


def test_two_codes_that_differ(c):
    assert many(c, D, "H40.1131 Glaucoma,H25.11")[0][1] == "bad"


@pytest.mark.parametrize("heads,row,eye", [
    ("Medication,Route,Sig", "Acetazolamide,PO,1 cap OD for eye pressure", "NA"), (M, "Acetazolamide,1 tab OD for eye pressure", "NA"), (M, "Timolol,1 gtt OD", "OD"), ("Medication,Eye,Sig", "Timolol,Left eye (OS),bid", "OS"), ("Medication,Eye,Sig", "Timolol,right & left,bid", "OU"),
    ("Diagnosis,ICD10,Side", "Otitis externa,H60.91,Right", "NA"), ("Diagnosis,ICD10,Side", "Knee pain,,Right", "NA"), ("Diagnosis,ICD10,Side", "Stroke,,Left", "NA"), ("Diagnosis,ICD10,Side", "Corneal abrasion,S05.02XA,Left", "OS"), ("Diagnosis,ICD10,Side", "Iritis,,Left", "OS"),
])
def test_which_eye_and_whether_it_is_one(c, heads, row, eye):
    (r,) = many(c, heads, row)
    assert r[1] == "new" and r[3][0]["eye"] == eye, r


def test_nothing_of_a_medicine_is_lost(c):
    one = lambda heads, row: many(c, heads, row)[0][3][0]      # noqa: E731
    assert one("Medication,Strength,Route,Sig", "Insulin,1 unit,nasal,11 units daily opposite side")["sig"] == "11 units daily opposite side nasal"
    m = one("Medication,Dose,Sig", "Prednisone 5 mg,20 mg,daily")
    assert (m["name"], m["sig"]) == ("Prednisone 5 mg", "20 mg daily")


@pytest.mark.parametrize("who", ["Đặng", "Đỗ", "Wałęsa", "Kość", "Nguye\u0302\u0303n", "Иванов", "Παππάς", "王", "김", "حسن", "כהן", "सीता"])
def test_names_of_every_alphabet(c, who):
    n = num()
    (r,), _ = plan(c, file("p.csv", f"MRN,Last Name,First Name,DOB\n{n},{who},{name()},2/13/1950\n"))
    assert r[0][1] == "new" and r[0][3][0]["last_name"] == who, r


@pytest.mark.parametrize("who", ["Meyer (deceased)", "Meyer - DECEASED", "DO NOT USE", "Test"])
def test_a_name_that_says_there_is_no_patient(c, who):
    (r,), _ = plan(c, file("p.csv", f"MRN,Last Name,First Name,DOB\n{num()},{who},{name()},2/13/1950\n"))
    assert r[0][1] == "bad"


@pytest.mark.parametrize("heads,row,member,holder,note", [
    ("Primary Insurance ID", "W-1", "W-1", None, ""), ("Insurance 1 ID", "W-1", "W-1", None, ""), ("Member ID,Relationship", "W-1,Self", "W-1", None, ""), ("Member ID,Relationship", "W-1,Spouse", None, None, "held by somebody else"),
    ("Member ID,Relationship,Subscriber Name,Subscriber DOB", 'W-1,Spouse,"Meyer, Eva",3/4/1951', "W-1", "Eva", ""), ("Member ID,Rel Code", "W-1,Spouse", None, None, "who holds it"), ("Member ID,Subscriber Name", "W-1,SELF", "W-1", None, ""), ("Member ID,Subscriber Name", "W-1,Same as patient", "W-1", None, ""),
])
def test_whose_plan_it_is(c, heads, row, member, holder, note):
    (r,), _ = plan(c, file("p.csv", f"MRN,Last Name,First Name,DOB,Primary Insurance,{heads}\n{num()},{name()},Al,2/13/1950,Aetna,{row}\n"), payers={"Aetna": "60054"})
    d = r[0][3][0]
    assert d.get("insurance_member_id") == member and (d.get("insurance_holder") or {}).get("first_name") == holder and note in r[0][2], r


def test_a_relative_s_disease_is_not_the_patient_s(c):
    rows = many(c, "Diagnosis,Relationship,ICD10", "Glaucoma,Mother,H40.9", "Glaucoma,Self,H40.9", "Dry eye,,")
    assert [r[1] for r in rows] == ["bad", "new", "new"] and "family" in rows[0][2]


def test_shifted_rows_do_not_come_in_uncorrected(c):
    """A row with a cell too few comes back filled up at its end: chosen again as it is, every cell would stand one column too far to the left."""
    n = num()
    p = file("p.csv", f"MRN,Last Name,First Name,DOB,Phone,City\n{n},{name()},Al,2/13/1950,Boston\n{n}1,{name()},Bo,2/14/1950,,Boston\n")
    f = c.look(p)["files"][0]
    assert f["count"]["bad"] == 1
    again = file("p left.csv", f["leftovers"])
    g = c.look(again)["files"][0]
    assert g["count"]["bad"] == 1 and "Put every cell into its column" in g["bad"][0]["why"]
    h_, row = list(csv.reader(io.StringIO(f["leftovers"].removeprefix("\ufeff"))))
    row[5], row[4], row[-1] = "Boston", "", ""
    out = io.StringIO()
    csv.writer(out).writerows([h_, row])
    assert c.look(file("p.csv", out.getvalue()))["files"][0]["count"]["new"] == 1


@pytest.mark.parametrize("cells,want", [
    ("{d} 9:00,900", "09:00"), ("{d},930A", "09:30"), ("{d} at 9:00 AM,", "09:00"), ("{d},Noon", "12:00"), ("{d} 12:00:00 AM,9:15 AM", "09:15"),
])
def test_more_ways_to_write_the_hour(c, cells, want):
    (r,) = many(c, "Appointment Date,Appointment Time,Provider", cells.format(d=iso(soon())) + ",Demo Provider")
    assert r[1] == "new" and r[3][0]["at"].strftime("%H:%M") == want, r


def test_a_quarter_past_five_beside_a_day_that_begins_with_its_year(c):
    """"2027-04-09 5:15": the 20 of the year was taken for an hour of the 24-hour clock, and nobody was asked whether the afternoon is meant."""
    assert many(c, "Appointment Date/Time,Provider", f"{soon():%Y-%m-%d} 5:15,Demo Provider")[0][1] == "ask"


def test_the_day_of_the_visit_beats_the_day_it_was_booked(c):
    (r,) = many(c, "Date,Appointment Date/Time,Provider", f"{iso(soon(3))},{iso(soon(9))} 9:00 AM,Demo Provider")
    assert r[3][0]["at"].date() == soon(9)


@pytest.mark.parametrize("reason,want", [("Patient canceled via phone", "ask"), ("pt called to cancel", "ask"), ("CX'd", "ask"), ("rescheduled to 6/3", "ask"), ("rescheduled from 6/3", "new"), ("Pressure check", "new")])
def test_reasons_that_call_the_booking_off(c, reason, want):
    (r,) = many(c, "Appointment Date,Appointment Time,Provider,Reason", f"{iso(soon())},9:00 AM,Demo Provider,{reason}")
    assert r[1] == want, r


def test_a_cell_of_twenty_thousand_spaces_costs_nothing(c):
    start = time.time()
    rows = many(c, "Appointment Date,Appointment Time,Provider", f"{iso(soon())}{' ' * 40_000}x,9:00{' ' * 40_000}x,Demo Provider")
    assert rows[0][1] == "bad" and time.time() - start < 5


@pytest.mark.parametrize("heads,field", [
    ("Patient #,Last Name,First Name,DOB,Sex", "number"), ("Person Nbr,Name (Last First),Date of Birth (MM/DD/YYYY),Sex (M/F)", "number"), ("Med Rec Nbr,Legal Last Name,Legal First Name,DOB,M/F", "number"),
])
def test_more_headings(heads, field):
    got = bf.columns("patients", heads.split(","))
    assert got[0] == field and "" not in got and "dob" in got and "sex" in got, got
    assert bf.columns("patients", ["DOB (Guarantor)"]) == [""]


# ---- which chart

def people(c, *rows, heads="MRN,Last Name,First Name,DOB,Phone", **kw):
    return file("p.csv", heads + "\n" + "\n".join(rows) + "\n", **kw)


def test_the_numbers_of_two_practices(c):
    """The second practice counts its patients from 1 as well. Its list came in with the number column switched off, as the page advises: from then on a number alone says nothing."""
    n, a, b = num(), name(), name()
    c.bring(people(c, f"{n},{a},Al,2/13/1950,"))
    second = people(c, f"{n},{b},Bo,3/14/1951,")
    assert "Another old system?" in c.look(second)["files"][0]["bad"][0]["why"]
    i = c.bring({**second, "columns": {"0": ""}})["bring_id"]
    al = file("a.csv", f"MRN,Allergen,Reaction\n{n},Penicillin,hives\n")
    (r,), _ = plan(c, al)
    assert r[0][1] == "bad" and "came without their numbers" in r[0][2]
    (_, r), _ = plan(c, people(c, f"{n},{a},Al,2/13/1950,"), al)
    assert r[0][1] == "new"
    c.back(i)                                      # and the tests behind this one bring numbers alone again


def test_the_same_person_from_a_second_practice_is_asked_about(c):
    n, a = num(), name()
    c.bring(people(c, f"{n},{a},Katherine,5/17/1933,"))
    (r,), _ = plan(c, people(c, f"{n}77,{a},Kathy,5/17/1933,"))
    assert r[0][1] == "ask"
    (r,), _ = plan(c, people(c, f"{n}78,{a},Bruno,5/17/1933,"))      # born the same day, another first name: a twin has a number of their own
    assert r[0][1] == "new"


def test_allergies_that_only_begin_alike(c):
    n, a = num(), name()
    c.bring(people(c, f"{n},{a},Al,2/13/1950,"), file("a.csv", f"MRN,Allergen,Reaction\n{n},Allergy to latex,rash\n{n},Tree nuts,rash\n"))
    for x in c.chart(a)["allergies"]:
        assert c.c.post(f"/allergies/{x['allergy_id']}/remove", headers=c.h["technician"], json={"reason": "a mistake"}).status_code == 200
    (r,), _ = plan(c, file("a.csv", f"MRN,Allergen,Reaction\n{n},Allergy to penicillin,rash\n{n},Tree pollen,rash\n{n},Latex allergy,hives\n"))
    assert [x[1] for x in r] == ["new", "new", "here"] and "a mistake" in r[2][2]


def test_a_code_for_many_things_makes_no_two_problems_one(c):
    n, a = num(), name()
    c.bring(people(c, f"{n},{a},Al,2/13/1950,"), file("d.csv", f"MRN,Diagnosis,ICD10\n{n},Allergy to penicillin,Z88.0\n{n},POAG,H40.1131\n"))
    (r,), _ = plan(c, file("d.csv", f"MRN,Diagnosis,ICD10\n{n},Allergy to ampicillin,Z88.0\n{n},Primary open-angle glaucoma,H40.1131\n"))
    assert [x[1] for x in r] == ["new", "here"]


def test_an_external_number_is_not_taken_for_the_mrn(c):
    n = num()
    p, al = people(c, f"{n},{name()},Al,2/13/1950,"), file("a.csv", f"External ID,Allergen,Reaction\n{n},Penicillin,hives\n")
    v = c.look(p, al)
    (q,) = v["words"]
    assert q["topic"] == "numbers" and v["files"][1]["count"]["ask"] == 1
    assert plan(c, p, al, words={q["key"]: "on"})[0][1][0][1] == "new" and plan(c, p, al, words={q["key"]: "over"})[0][1][0][1] == "bad"
    c.rows("DELETE FROM brought_rows WHERE key LIKE 'n:chart:%%' RETURNING 1")      # as in a clinic that never brought chart numbers (all tests share one)
    v = c.look(p, file("a.csv", f"Chart No,Allergen,Reaction\n{n},Penicillin,hives\n"))
    assert v["made"]["allergies"] == 1 and any("same number" in s for s in v["files"][1]["says"])      # one number in each file: said, not asked


def test_two_people_of_one_name_and_birthday(c):
    a = name()
    c.bring(people(c, f"{a},Orsolya,6/19/1931,214-555-0141", heads="Last Name,First Name,DOB,Phone"))      # a list without numbers, until its patients get one below
    c.register(first_name="Orsolya", last_name=a, dob="1931-06-19", phone="972-555-0142")
    (r,), _ = plan(c, people(c, f"{a},Orsolya,6/19/1931,", heads="Last Name,First Name,DOB,Phone"))
    assert r[0][1] == "ask"                                 # no number says which of the two
    ids = {x["phone"]: str(x["patient_id"]) for x in c.rows("SELECT patient_id, phone FROM patients WHERE last_name = %s", a)}
    n = num()
    p = people(c, f"{n},{a},Orsolya,6/19/1931,214-555-0141", f"{n}1,{a},Orsolya,6/19/1931,972-555-0142")
    say = {"0:2": ids["214-555-0141"], "0:3": ids["972-555-0142"]}
    made = c.bring(p, answers=say)["made"]                  # both were here: only their numbers are kept, and that is something to store
    assert made["matched"] == 2 and not any(c.look(p)["made"].values())
    (r,), _ = plan(c, file("a.csv", f"MRN,Allergen,Reaction\n{n}1,Penicillin,hives\n"))
    assert r[0][1] == "new"


def test_a_booking_that_stands_here_with_other_words(c):
    n, a = num(), name()
    b = lambda why: file("b.csv", f"MRN,Appointment Date,Appointment Time,Provider,Reason\n{n},{iso(soon())},9:00 AM,Demo Provider,{why}\n")      # noqa: E731
    c.bring(people(c, f"{n},{a},Al,2/13/1950,"), b("Pressure check"))
    (r,), _ = plan(c, b("Sudden loss of vision"))
    assert r[0][1] == "here" and "Pressure check" in r[0][2]
    (r,), _ = plan(c, b("Pressure check"))
    assert r[0][1:3] == ("here", "stands on the chart already, or was taken off there")


def test_a_family_s_account_number_beside_the_patient_s_own(c):
    n = num()
    p = people(c, f"{n},{n}9,{name()},Al,2/13/1950,", f"{n}1,{n}9,{name()},Bo,3/14/1980,", heads="MRN,Account Number,Last Name,First Name,DOB,Phone")
    (_, r), _ = plan(c, p, file("a.csv", f"MRN,Account Number,Allergen,Reaction\n{n},{n}9,Penicillin,hives\n,{n}9,Sulfa,rash\n"))
    assert [x[1] for x in r] == ["new", "bad"]


def test_an_urgent_booking_calls_the_doctor_once(c):
    n, a = num(), name()
    one = c.register(first_name="Al", last_name=a, dob="1950-02-13", phone="214-555-0143")
    assert c.c.post(f"/patients/{one}/calls", headers=c.h["frontdesk"], json={"call_id": str(uuid.uuid4()), "said": "sudden loss of vision right eye"}).status_code == 201
    c.bring(people(c, f"{n},{a},Al,2/13/1950,2145550143"), file("b.csv", f"MRN,Appointment Date,Appointment Time,Provider,Reason\n{n},{iso(soon())},9:00 AM,Demo Provider,Sudden loss of vision right eye\n"))
    assert c.rows("SELECT count(*) AS n FROM patient_calls WHERE patient_id = %s", one)[0]["n"] == 1


def test_what_a_note_repeats_from_a_chart_stands_in_the_access_log(c):
    n, a = num(), name()
    one = c.register(first_name="Al", last_name=a, dob="1950-02-13", phone="214-555-0144")
    had = c.rows("SELECT count(*) AS n FROM audit_logs WHERE record_id = %s AND action = 'READ' AND detail ->> 'route' LIKE '%%bring-over%%'", one)[0]["n"]
    c.look(people(c, f"{n},{a},Al,2/13/1950,2145550144,Boston", heads="MRN,Last Name,First Name,DOB,Phone,City"))
    assert c.rows("SELECT count(*) AS n FROM audit_logs WHERE record_id = %s AND action = 'READ' AND detail ->> 'route' LIKE '%%bring-over%%'", one)[0]["n"] == had + 1


# ---------- what the fifth reviewer found in those fixes ----------

@pytest.fixture
def chicago(c):
    c.rows("UPDATE clinics SET time_zone = 'America/Chicago' WHERE name = 'Demo Eye Clinic' RETURNING 1")
    yield
    c.rows("UPDATE clinics SET time_zone = 'UTC' WHERE name = 'Demo Eye Clinic' RETURNING 1")


def test_a_time_of_another_zone_is_not_the_clinics(c, chicago):
    """"9:45 AM EST" of a vendor in New York is 8:45 in Chicago: stored as 9:45 every booking of the file was an hour off."""
    heads = "Appointment Date,Appointment Time,Provider"
    for cell, out in (("9:45 AM CST", "new"), ("9:45 AM CT", "new"), ("9:45 AM CDT", "new"), ("9:45 AM", "new"), ("9:45 AM EST", "bad"), ("9:45 AM PT", "bad"), ("09:45 MST", "bad")):
        (r,) = many(c, heads, f"{iso(soon())},{cell},Demo Provider")
        assert r[1] == out and (out == "bad" or r[3][0]["at"].strftime("%H:%M") == "09:45"), (cell, r)
        assert out == "new" or "another time zone" in r[2]
    (r,) = many(c, "Appointment Date/Time,Provider", f"{iso(soon())} 9:45 AM EST,Demo Provider")
    assert r[1] == "bad"


def test_two_practices_with_the_same_numbers(c):
    """Practice A's MRN 41 was brought in long ago. Practice B's patients have "Patient ID" 41, and its allergies "MRN" 41: they went to A's patient, and nobody was asked."""
    n, a, b = num(), name(), name()
    c.bring(people(c, f"{n},{a},Adalind,7/29/1934,"))
    p, al = file("b.csv", f"Patient ID,Last Name,First Name,DOB\n{n},{b},Borislav,8/30/1961\n"), file("a.csv", f"MRN,Allergen,Reaction\n{n},Penicillin,hives\n")
    v = c.look(p, al)
    (q,) = [w for w in v["words"] if w["topic"] == "numbers"]
    assert v["made"]["allergies"] == 0 and v["files"][1]["count"]["ask"] == 1
    for says, whose in (("on", b), ("over", a)):      # both files speak of the same number; or the allergies are the first practice's
        _, P = plan(c, p, al, words={q["key"]: says})
        (who,) = [w for t, w, *_ in P.entries if t == "allergies"]
        assert who["last_name"] == whose


@pytest.mark.parametrize("row,want", [
    ("Cataract OS,H25.11,", "OS"), ("Wet AMD OS,H35.3211,", "OS"), ("Corneal ulcer O.S.,H16.001,", "OS"), ("CRVO right,H34.8120,", "OD"), ("H25.11 Nuclear cataract OS,,", "OS"), ("Cataract os,H25.11,", "OS"), ("Cataract LE,H25.11,", "OS"), ("Chalazion LUL,H00.11,", "OS"), ("POAG OS with field loss,H40.1113,", "OS")])
def test_od_and_os_in_the_words_of_a_diagnosis_count(c, row, want):
    """The code said the right eye and the words the left one: stored for the right eye without a word."""
    (r,) = many(c, "Diagnosis,ICD10,Eye", row)
    assert r[1] == "bad" and f"the row says {want}" in r[2], r


@pytest.mark.parametrize("row,eye", [
    ("Cataract OD,,", "OD"), ("PDR OS,,", "OS"), ("Pterygium OU,,", "OU"), ("Right eye worse than left eye dry eye,,", "NA"), ("Right homonymous hemianopia,,", "NA"), ("Cataract OD,H25.11,", "OD"),
    ("Thyroid eye disease,,Right", "OD"), ("Thyroid ophthalmopathy,,R", "OD"), ("Amaurosis fugax (carotid stenosis),,Left", "OS"), ("Hand motions vision,,OS", "OS"), ("Knee pain,,Left", "NA"), ("Left knee pain,,", "NA"),
    ("Breast cancer right,C50.911,", "NA"), ("Left ventricular hypertrophy,,", "NA"), ("Right heart failure,,", "NA"), ("Right knee replacement,Z96.651,", "NA"), ("Right BKA,Z89.511,", "NA"), ("Opioid OD 2015,,", "NA"), ("Glaucoma suspect per John Smith OD,,", "NA"),
    ("CRVO right,,", "NA"), ("CRVO right,H34.8110,", "OD"), ("Vision left after stroke,,", "NA")])
def test_the_eye_of_a_diagnosis(c, row, eye):
    (r,) = many(c, "Diagnosis,ICD10,Eye", row)
    assert r[1] == "new" and r[3][0]["eye"] == eye, r


def test_two_codes_in_one_cell_are_two_diagnoses(c):
    """"H40.1131; J45.909" was one diagnosis with the words "J45.909", and timolol was given to somebody with asthma without a warning."""
    codes = lambda r: [d["code"] for d in r[3]]      # noqa: E731
    for cell in ("H40.1131; J45.909", "H40.1131 J45.909", '"H40.1131, J45.909"', "H40.1131 / J45.909", "(H40.1131) (J45.909)"):
        (r,) = many(c, "Diagnosis", cell)
        assert codes(r) == ["H40.1131", "J45.909"], (cell, r)
    (r,) = many(c, "Diagnosis", '"Diabetes E11.9, COPD J44.9"')
    assert [(d["code"], d["description"]) for d in r[3]] == [("E11.9", "Diabetes"), ("J44.9", "COPD")]
    (r,) = many(c, "ICD10", "H40.1131; J45.909")
    assert codes(r) == ["H40.1131", "J45.909"]
    (r,) = many(c, "Diagnosis", "Asthma J45.909 with glaucoma H40.1131 since 2010")
    assert r[1] == "bad" and "more than one code" in r[2]
    n, a = num(), name()
    c.bring(file("p.csv", f'MRN,Last Name,First Name,DOB,Problems\n{n},{a},Codrin,9/28/1937,"H40.1131, J45.909"\n'))
    assert [x["code"] for x in c.rows("SELECT code FROM problems JOIN patients USING (patient_id) WHERE last_name = %s ORDER BY code", a)] == ["H40.1131", "J45.909"]


@pytest.mark.parametrize("row,drug,sig", [
    ("AREDS 2,2,daily", "AREDS 2", "2 daily"), ("Novolin 70/30,30,units twice a day", "Novolin 70/30", "30 units twice a day"), ("Cosopt 2-0.5%,2,", "Cosopt 2-0.5%", "2"), ("Omega-3,3,daily", "Omega-3", "3 daily"),
    ("Metformin,2,Take by mouth 2 times daily", "Metformin", "2 Take by mouth 2 times daily"), ("Albuterol HFA,2,puffs q2h prn", "Albuterol HFA", "2 puffs q2h prn"), ("Humalog,4,units q4h", "Humalog", "4 units q4h"),
    ("Tylenol,2,by mouth 2-3 times daily", "Tylenol", "2 by mouth 2-3 times daily"), ("Tylenol 325 mg,2,tabs at 8am and 2pm", "Tylenol 325 mg", "2 tabs at 8am and 2pm"), ("Tylenol,4,every 4-6 hours", "Tylenol", "4 every 4-6 hours"),
    ("Metformin,2,2 tablets daily", "Metformin", "2 tablets daily"), ("Timolol,1,Instill 1 drop into both eyes", "Timolol", "Instill 1 drop into both eyes"), ("Metformin,2,Take 2 tablets daily", "Metformin", "Take 2 tablets daily"),
    ("Prednisone 20 mg,20,daily", "Prednisone 20 mg", "daily"), ("Timolol 0.5%,.5%,BID", "Timolol 0.5%", "BID"), ("Timolol 0.50%,0.5%,BID", "Timolol 0.50%", "BID"), ("Timolol 0.5%,0.5,BID", "Timolol 0.5%", "BID")])
def test_a_bare_number_is_how_many(c, row, drug, sig):
    """The 2 of "AREDS 2" is a name, and the dose of 2 beside it vanished."""
    (r,) = many(c, "Medication,Dose,Sig", row)
    assert r[1] == "new" and (r[3][0]["name"], r[3][0]["sig"]) == (drug, sig), r


def test_headings_that_end_in_a_sign(c):
    assert [bf.columns("patients", [h])[0] for h in ("Telephone #", "Tel #", "Primary Phone #", "Home #", "Cell #", "Apt #", "Med Rec #", "Patient #", "Policy #")] == ["phone"] * 5 + ["address2", "number", "number", "member"]


def test_a_start_beside_a_date_is_a_time(c):
    d = iso(soon())
    (r,) = many(c, "Date,Start,End,Appointment Type,Provider", f"{d},9:00 AM,9:30 AM,Follow-up,Demo Provider")
    assert r[1] == "new" and r[3][0]["at"].strftime("%Y-%m-%d %H:%M") == f"{d} 09:00", r
    (r,) = many(c, "Start,End,Appointment Type,Provider", f"{d} 9:00 AM,{d} 9:30 AM,Follow-up,Demo Provider")
    assert r[1] == "new" and r[3][0]["at"].strftime("%H:%M") == "09:00", r


def test_whose_relation_a_column_tells(c):
    """One "Relationship" behind the second insurer may speak of either plan: asked, never said of the first one alone. The emergency contact's has nothing to do with a plan."""
    two = "Primary Insurance Payer ID,Primary Policy #,Secondary Insurance Payer ID,Secondary Policy #"
    f = lambda h, r: c.look(file("p.csv", f"MRN,Last Name,First Name,DOB,{h}\n{num()},{name()},Ottoline,12/19/1931,{r}\n"))["files"][0]      # noqa: E731
    v = f(f"{two},Relationship", "60054,W1,87726,W2,Spouse")
    assert "Say below what that column is" in str(v["notes"])
    assert bf.columns("patients", ["Primary Insurance", "Relationship", "Secondary Insurance", "Relationship"]) == ["payer_name", "relation", "payer_name2", "relation2"]
    for h in ("Relationship to Emergency Contact", "Emergency Contact Relationship", "Relationship to Guarantor"):
        assert "who holds it" not in str(f(f"Primary Insurance Payer ID,Primary Policy #,{h}", "60054,W1,Spouse")["notes"]), h


def test_a_dead_husband_and_the_account_of_the_house(c):
    """Al is dead, Betty has the same account number: her allergy was refused with "deceased", as if she were."""
    n, m, acc, a = num(), num(), num(), name()
    p = file("p.csv", f"MRN,Account Number,Last Name,First Name,DOB,Status\n{n},{acc},{a},Al,2/13/1950,Deceased\n{m},{acc},{a},Betty,3/14/1952,Active\n")
    (rows, P) = plan(c, p, file("a.csv", f"MRN,Account Number,Allergen,Reaction\n{m},{acc},Penicillin,hives\n{n},{acc},Sulfa,rash\n"))
    assert [(w["first_name"], d["substance"]) for t, w, d, _ in P.entries if t == "allergies"] == [("Betty", "Penicillin")]
    assert "deceased" in rows[1][1][2]


def test_cross_linking_is_no_cancellation(c):
    d = iso(soon())
    for reason, out in (("Corneal cross-linking CXL OS", "new"), ("CXL OD", "new"), ("CXL epi-on OS", "new"), ("CXL/PRK", "new"), ("rescheduled from 2/3", "new"), ("CXL consult", "ask"), ("Pt CXL", "ask"), ("CXL both appts", "ask"), ("rescheduled to 2/3 per text from pt", "ask"), ("cross-linking OD cancelled", "ask"), ("No show fee discussion", "new"), ("R/S pt from Dr Lee", "new"), ("CXL", "ask"), ("CXL per pt", "ask"), ("cxl'd by patient", "ask"), ("Pt no show", "ask"), ("cancelled", "ask")):
        (r,) = many(c, "Appointment Date,Time,Provider,Reason", f"{d},9:00 AM,Demo Provider,{reason}")
        assert r[1] == out, (reason, r)


@pytest.mark.parametrize("row,out", [("Lumigan (D/C),daily", "bad"), ("Lumigan,DC 3/2019", "bad"), ("Lumigan,completed", "bad"), ("Lumigan,hold", "bad"), ("Pred Forte,1 drop qid until discontinued", "new"), ("Ibuprofen,stop taking if stomach pain", "new"),
    ("Moxifloxacin,use until completed", "new"), ("Latanoprost,hold the lid down for a minute", "new"), ("Moxifloxacin,D/C after 1 week", "new"),
    ("Lumigan d/c per PCP,", "bad"), ("Lumigan,D/C by Dr Lee", "bad"), ("Lumigan,D/C: 3/2019", "bad"), ("Lumigan,DCed", "bad"), ("Lumigan,qhs OU stop 3/2019", "bad"), ("Plavix held,", "bad"),
    ("Pred Forte,1 gtt QID x 7 days then d/c", "new"), ("Pred Forte,QID x1wk; BID x1wk; d/c", "new"), ("Ofloxacin,QID until course completed", "new"), ("Ofloxacin,Take until all medication is completed", "new"), ("Albuterol,inhale 2 puffs and hold", "new")])
def test_over_or_only_a_direction(c, row, out):
    (r,) = many(c, "Medication,Sig", row)
    assert r[1] == out, r


def test_small_things_in_a_list_of_patients(c):
    row = lambda **k: bf.names({"last": "Quill", **k}, None)[0]      # noqa: E731
    assert (row(first="José", middle="Jose"), row(first="Mary-Ann", middle="Ann"), row(first="Mary", middle="Ann")) == ("José", "Mary-Ann", "Mary Ann")
    v = c.look(file("p.csv", f"MRN,Last Name,First Name,DOB,Phone,Insurance Name,Policy Number\n{num()},{name()},Peregrin,12/20/1932,2145550100.0,Coventry,1\n{num()},{name()},Isolde,12/21/1933,,Coventry (First Health),2\n"))
    assert [p["name"] for p in v["payers"]] == ["Coventry", "Coventry (First Health)"] and ".0" not in str(v["files"][0]["first"])
    assert many(c, "Diagnosis", "Grandmother had glaucoma")[0][1] == many(c, "Diagnosis", "Mom had glaucoma")[0][1] == "bad"


def test_no_code_is_lost_beside_another(c):
    codes = lambda r: [(d["code"], d["description"]) for d in r[3]]      # noqa: E731
    known = lambda cell, heads="Diagnosis": codes(many(c, heads, cell)[0])      # noqa: E731
    both = known("H40.1131; J45.909")
    assert [k for k, _ in both] == ["H40.1131", "J45.909"]
    for cell in ('"H40.1131, J45.909."', "H40.1131 & J45.909", "H40.1131+J45.909", "H40.1131. J45.909."):
        assert known(cell) == known(cell, "ICD10") == both, cell
    assert known("H40.1131*") == both[:1] and known("H40.1131 (POAG); J45.909 (Asthma)") == [("H40.1131", "POAG"), ("J45.909", "Asthma")]
    assert known('Diabetic retinopathy,"E11.3292, Z79.4"', "Diagnosis,ICD10")[0] == ("E11.3292", "Diabetic retinopathy") and len(known('Diabetic retinopathy,"E11.3292, Z79.4"', "Diagnosis,ICD10")) == 2
    assert known("POAG; Asthma,H40.1131; J45.909", "Diagnosis,ICD10") == [("H40.1131", "POAG"), ("J45.909", "Asthma")]
    assert known("H40.1131; Asthma")[1] == (None, "Asthma") and known("Hyperlipidemia (E78.5); Asthma") == [("E78.5", "Hyperlipidemia"), (None, "Asthma")]      # glaucoma with the words "Asthma": no drug check knew the asthma
    assert many(c, "Diagnosis", "Cataract H25.11; right")[0][1] == many(c, "Diagnosis", "Diabetes E11.9 w/ retinopathy E11.319")[0][1] == "bad"
    assert many(c, "Diagnosis,ICD10", "POAG; Asthma; Gout,H40.1131; J45.909")[0][1] == "bad"
    assert known('"Cataract, nuclear H25.11; Diabetes E11.9"') == [("H25.11", "Cataract, nuclear"), ("E11.9", "Diabetes")]


def test_two_and_tablets_beside_two_milligrams(c):
    assert many(c, "Medication,Dose,Sig", "Warfarin 2 mg,2,tablets on Monday")[0][1] == "bad"


def test_a_time_zone_beside_the_day_counts_too(c, chicago):
    d = iso(soon())
    assert many(c, "Appointment Date/Time,Time,Provider", f"{d} 9:00 AM EST,9:00 AM,Demo Provider")[0][1] == "bad"
    assert bf.GRAVE.search("Time Zone") and bf.GRAVE.search("Appt TimeZone")


def test_every_row_of_a_second_practice_goes_the_same_way(c):
    """Only one of its numbers is known from the first practice; the others were refused with "there is no patient", though their patients stood in the file beside it."""
    m, n = num(), num()
    c.bring(people(c, f"{n},{name()},Emmerich,10/29/1936,"))
    p = file("b.csv", f"Patient ID,Last Name,First Name,DOB\n{m},{name()},Undine,10/30/1941\n{n},{name()},Lorcan,10/31/1942\n")
    al = file("a.csv", f"MRN,Allergen,Reaction\n{m},Sulfa,rash\n{n},Penicillin,hives\n")
    (q,) = c.look(p, al)["words"]
    assert q["n"] == 2
    _, P = plan(c, p, al, words={q["key"]: "on"})
    assert [w["first_name"] for t, w, *_ in P.entries if t == "allergies"] == ["Undine", "Lorcan"]


def test_the_day_it_was_booked_beside_the_start(c):
    gone, d = (dt.date.today() - dt.timedelta(days=20)).isoformat(), iso(soon())
    (r,) = many(c, "Date,Start,End,Appointment Type,Provider", f"{gone},{d} 9:00 AM,{d} 9:30 AM,Follow-up,Demo Provider")
    assert r[1] == "bad" and "another day" in r[2]
    (r,) = many(c, "Date of Service,Start,End,Appointment Type,Provider", f"{d},9:00 AM,9:30 AM,Follow-up,Demo Provider")
    assert r[1] == "new"


def test_relationship_to_insured_behind_two_plans(c):
    h = ["Primary Insurance", "Secondary Insurance", "Relationship to Insured"]
    assert bf.columns("patients", h)[2] == "" and bf.columns("patients", ["Primary Insurance", "Relationship to Insured", "Secondary Insurance", "Relationship to Insured"])[1::2] == ["relation", "relation2"]
