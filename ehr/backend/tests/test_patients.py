"""One chart per person (C10.1): the search finds people the way they give their name, a second chart is asked about first, a wrong name or
birthday can be corrected without losing the old one, and a taken time is said."""
import datetime as dt
import threading
import uuid

import psycopg
import pytest

from app import config, deid, patients
from tests.test_phase1 import ADMIN, env, login  # noqa: F401  (env: a fresh database for this module)

pytestmark = pytest.mark.skipif(not ADMIN, reason="set EHR_TEST_ADMIN_URL")
NOON = dt.datetime.now(dt.timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)


@pytest.fixture(scope="module")
def h(env):
    return {r: login(env["client"], f"{r}@demo.example") for r in ("provider", "technician", "frontdesk", "biller")}


def owner(env):
    return psycopg.connect(env["owner"], autocommit=True)


def register(env, h, ok=201, confirm=False, **b):
    r = env["client"].post("/patients" + "?confirm_new=true" * confirm, headers=h["frontdesk"], json=b)
    assert r.status_code == ok, r.text
    return r.json() if ok == 201 else r.json()["detail"]


@pytest.fixture(scope="module")
def grace(env, h):
    p = register(env, h, confirm=True, first_name="Grace", last_name="Okafor", dob="1960-01-22", phone="(214) 555-0112")
    env["client"].post(f"/patients/{p['patient_id']}/allergies", headers=h["technician"], json={"substance": "sulfa"})
    return p


def find(env, h, q, role="frontdesk"):
    r = env["client"].post("/patients/search", headers=h[role], json={"q": q})
    assert r.status_code == 200, r.text
    return r.json()


# ---------- search ----------

@pytest.mark.parametrize("q", ["Grace Okafor", "okafor grace", "Grace", "OKAF", "kafor", "Okafor, Grace", "okafor,gr", "01/22/1960", "1/22/1960", "1-22-1960", "1/22/60", "1.22.1960",
                               "01221960", "1960-01-22", "22/1/1960", "214-555-0112", "(214) 555-0112", "2145550112", "+1 214 555 0112", "1-214-555-0112", "0112", "5550112",
                               "okafor 1/22/1960", "Grace 0112", "1960-01-22 grace okafor",
                               "Mrs. Okafor", "Dr Okafor", "Grace M. Okafor", "Okafor Jr", "Jan 22 1960", "January 22nd, 1960", "22 Jan 1960", "1 22 1960", "DOB 1/22/1960", "(Okafor)", "Okafor/Grace",
                               "Okafor.Grace", "Okafor\u200b", "214-555-0112 ext 12", "2145550112 x9", "graceokafor", "Okafor 1", "２１４５５５０１１２"])
def test_grace_is_found(env, h, grace, q):
    assert grace["patient_id"] in [r["patient_id"] for r in find(env, h, q)], q


@pytest.mark.parametrize("q", ["Grace Smithers", "01/23/1960", "13/45/1960", "1999-99-99", "214-555-0113", "1/22/1961", "okafor 1/22/1961", "4", "?", "%", "_", "\\", "Gr_ce", "Okafor 9999", "ʼ", "Mrs", "12", "Jan 23 1960", "1 23 1960",
                               "Grace M. Smithers", "Al"])
def test_and_nobody_else(env, h, grace, q):
    assert find(env, h, q) == [], q


def test_accents_apostrophes_and_order(env, h):
    a = register(env, h, confirm=True, first_name="José Ángel", last_name="Núñez-O’Brien", dob="1971-03-04")
    b = register(env, h, confirm=True, first_name="Ann", last_name="Obrienson", dob="1980-01-05")
    c = register(env, h, confirm=True, first_name="Moira", last_name="McObrien", dob="1981-01-05")
    d = register(env, h, confirm=True, first_name="सीता", last_name="देवी", dob="1966-06-06")
    ids = lambda q: [r["patient_id"] for r in find(env, h, q)]      # noqa: E731
    for q in ("jose nunez", "NUÑEZ", "o'brien josé", "nunez-obrien", "Nunez O Brien", "jose angel", "joseangel"):
        assert ids(q) == [a["patient_id"]], q
    assert ids("obrien") == [b["patient_id"], c["patient_id"], a["patient_id"]] or ids("obrien")[0] == b["patient_id"]     # names that begin so come first
    assert ids("सीता") == [d["patient_id"]] and ids("सती") == []


def test_short_forms_numbers_and_seven_digits(env, h):
    new = lambda **b: register(env, h, confirm=True, **b)["patient_id"]      # noqa: E731
    robert = new(first_name="Robert", last_name="Tabbert Jr.", dob="1950-05-05", phone="555-7788")
    one, two = (new(first_name=f"Baby Boy {n}", last_name="Garzon", dob="2026-12-01") for n in (1, 2))
    ming, min_jun = new(first_name="小明", last_name="王", dob="1980-08-08"), new(first_name="Min-jun", last_name="Kimm", dob="1990-09-09")
    ids = lambda q: [r["patient_id"] for r in find(env, h, q)]      # noqa: E731
    for q in ("Bob Tabbert", "tabbert jr", "Robert Tabbert Sr", "972-555-7788", "555-7788"):
        assert ids(q) == [robert], q
    loose = lambda q: [bool(r.get("loose")) for r in find(env, h, q)]      # noqa: E731
    assert loose("Baby Boy 1 Garzon") == [False, True] and loose("Robert Tabbert Jr") == [False] == loose("Mr. Robert Tabbert")
    assert loose("Robert Tabbert Sr") == loose("Robert M Tabbert") == loose("Robert E Tabbert") == loose("Bob Tabbert") == [True]          # seen first, then opened: somebody else can be meant
    assert ids("Baby Boy 1 Garzon") == [one, two] and ids("garzon baby boy 2") == [two, one]          # the number says who stands first
    assert ids("王小明") == ids("小明王") == [ming] and ids("minjun kimm") == ids("Kimm Min Jun") == [min_jun]


def test_a_name_that_looks_like_something_else_stands_first(env, h):
    new = lambda f, n, d: register(env, h, confirm=True, first_name=f, last_name=n, dob=d)["patient_id"]      # noqa: E731
    for n, (f, last) in enumerate([("Jorge", "Aardal"), ("Maxine", "Abel"), ("Teresa", "Abbas"), ("Max", "Abt")]):
        new(f, last, f"194{n}-02-03")
    for q, f, last in (("J.R.", "J.R.", "Ewing"), ("Max Born", "Max", "Born"), ("Sr. Teresa", "Sr. Teresa", "Zoll"), ("ΝΙΚΟΣ ΣΤΑΥΡΟΣ", "Νίκος", "Σταύρος")):
        p = new(f, last, str(next(BIRTHDAYS)))
        assert find(env, h, q)[0]["patient_id"] == p, q


@pytest.mark.parametrize("chart, typed", [("Joanna|Smithson", "Ann Smith"), ("Christian|Leeman", "Ian Lee"), ("Robert|Tabbert Jr.", "T Tabbert; Robert J Tabbert; Robert T Tabbert"), ("Grace Marie|Okafor", "Grace O Okafor; Grace Marie M Okafor"),
                                          ("Robert|Aldous", "Bob Aldous")])
def test_enter_does_not_open_somebody_who_was_not_typed(chart, typed):
    first, last = chart.split("|")
    for q in typed.split("; "):
        want = patients.read_query(q, dt.date(2026, 12, 23))
        assert not patients._fits(dict(first_name=first, last_name=last, phone=None, former_names=None), want, want["words"]), q


@pytest.mark.parametrize("chart, typed", [("Grace Marie|Okafor", "Grace M Okafor; Okafor, Grace M; G Okafor; Dr. Okafor; okafor grace; Marie; 1/22/1960; 214-555-7788; Grace Formerly"), ("J.R.|Ewing", "J.R. Ewing; J R Ewing; JR Ewing"), ("Rose|O'Brien", "O Brien; OBrien; Rose O Brien; O’Brien Rose"),
                                          ("Ana|Nunez-Vega", "NunezVega; Vega; Ana Nunez Vega"), ("Jo Ann|Li", "JoAnn Li; Jo Ann"), ("王小|明", "王小明"), ("小明|王", "王小明"), ("Robert|Tabbert Jr.", "Robert Tabbert Jr; Tabbert"), ("Max|Born", "Max Born")])
def test_enter_opens_the_only_one_who_was_typed(chart, typed):
    first, last = chart.split("|")
    for q in typed.split("; "):
        want = patients.read_query(q, dt.date(2026, 12, 23))
        assert patients._fits(dict(first_name=first, last_name=last, phone="(214) 555-7788", former_names=["Grace Formerly"] if first == "Grace Marie" else None), want, want["words"]), q


SECOND_WORD = "Mary Beth=Mary Elizabeth; Mary Kate=Mary Katherine; Mary Sue=Mary Susan; Maria Lupe=Maria Guadalupe; Maria Gpe=Maria Guadalupe; Jose Fco=Jose Francisco; Kate Ann=Katherine Anne; Pepe Luiz=Jose Luis; Ma Elena=Maria Helena; Bill Jim=William James; Betsy Jo=Elizabeth Josephine; J Robert=Bob"


@pytest.mark.parametrize("pair", SECOND_WORD.split("; "))
def test_the_second_word_of_a_first_name_can_be_a_short_form_too(pair):
    a, b = (dict(first_name=f, last_name="Miller", dob=d, phone=None) for f, d in zip(pair.split("="), (dt.date(1970, 2, 2), dt.date(1970, 2, 12))))
    assert patients.alike(a, b)[0] and patients.alike(b, a)[0]


def test_names_are_compared_the_same_way_here_and_in_the_database(env):
    with owner(env) as c:
        for n in ("José Ángel", "Núñez-O’Brien", "St. John", "Łukasz", "Weiß", "Ægir", "Øystein", "İpek", "सीता", "Nguyễn Văn Hoà", "O'Neil, Jr.", "\ttab", "王", "Петров", "ΣΤΑΥΡΟΣ", "Σταύρος"):
            assert patients.plain(n) == c.execute("SELECT plain_name(%s)", (n,)).fetchone()[0], n


def test_what_a_row_shows(env, h, grace):
    [r] = find(env, h, "grace okafor")
    assert set(r) == {"patient_id", "clinic_id", "first_name", "last_name", "dob", "sex", "phone", "language", "needs_interpreter", "former_names", "provider_id"}   # nothing of the chart
    assert r["phone"] == "(214) 555-0112" and r["provider_id"] is None
    doctor = env["client"].get("/auth/me", headers=h["provider"]).json()["user_id"]
    p = register(env, h, confirm=True, first_name="Has", last_name="Doctor" + uuid.uuid4().hex[:5], dob="1950-05-05")
    env["client"].post("/appointments", headers=h["frontdesk"], json={"patient_id": p["patient_id"], "provider_id": doctor, "starts_at": NOON.isoformat()})
    assert find(env, h, p["last_name"])[0]["provider_id"] == doctor
    assert "name_key" not in p and "name_key" not in env["client"].get(f"/patients/{p['patient_id']}", headers=h["frontdesk"]).json()


# ---------- the question before a second chart ----------

@pytest.mark.parametrize("b, why", [
    (dict(first_name="Grace", last_name="Okafor", dob="1960-01-22"), "same name, same birthday"),
    (dict(first_name="Grace", last_name="Okafor", dob="1960-01-12"), "birthday almost the same"),       # one wrong digit
    (dict(first_name="Grace", last_name="Okafor", dob="1966-01-22"), "birthday almost the same"),
    (dict(first_name="Grace", last_name="Okafro", dob="1960-01-22"), "nearly the same name, same birthday"),
    (dict(first_name="Grace", last_name="Okafro", dob="1960-01-21"), "nearly the same name"),
    (dict(first_name="Grace", last_name="Whitfield", dob="1960-01-22"), "same first name, same birthday"),   # married
    (dict(first_name="Grace", last_name="Whitfield", dob="1958-07-03", phone="214.555.0112"), "same phone"),
    (dict(first_name="Okafor", last_name="Grace", dob="1960-01-22"), "same name, same birthday"),         # in the wrong boxes
    (dict(first_name="G", last_name="Okafor", dob="1960-01-22"), "same birthday"),
    (dict(first_name="GRACE ", last_name=" okafor", dob="1931-11-30"), "same name"),                      # the birthday is not even close
    (dict(first_name="Gracie", last_name="Okafor-Lee", dob="1960-01-22"), "nearly the same name, same birthday"),
    (dict(first_name="Xochitl", last_name="Zamora", dob="1960-01-22", phone="+1 (214) 555-0112"), "same birthday, same phone")])
def test_a_near_match_is_asked_about(env, h, grace, b, why):
    d = register(env, h, ok=409, **b)["possible_duplicates"]
    [m] = [r for r in d if r["patient_id"] == grace["patient_id"]]
    assert why in m["why"], m["why"]
    assert m["dob"] == "1960-01-22" and m["phone"]


SAME = """Grace M|Okafor|1960-02-23 = Grace|Okafor|1960-01-22; Mrs. Grace|Okafor|1960-01-21 = Grace|Okafor|1960-01-22; Robert|Smith Jr.|1950-05-15 = Robert|Smith|1950-05-05
Bob J|Smith|1950-05-06 = Robert|Smith|1950-05-05; Peggy Ann|Jones|1944-02-03 = Margaret|Jones|1944-02-13; Betsy|Jones|1944-02-03 = Elizabeth|Jones|1944-02-13
Chuy|Garza|1964-02-03 = Jesus|Garza|1964-02-04; Ma. Elena|Garcia|1970-02-02 = Maria Elena|Garcia Ruiz|1970-02-02; Jose|de la Cruz|1970-02-12 = Jose|Cruz|1970-02-02
Jose|Cruz Reyes|1970-02-03 = Jose|Reyes Cruz|1970-02-02; Maria Garcia|Lopez|1970-02-12 = Maria|Garcia Lopez|1970-02-02; Nguyen|Van An|1970-02-02 = An|Nguyen|1970-02-02
Nguyen Van|An|1970-02-02 = Van An|Nguyen|1970-02-02; Thi Hoa|Nguyen|1970-02-03 = Hoa|Nguyen|1970-02-02; Le|Thi Ha|1970-02-02 = Ha|Le|1970-02-02
Xiao Wei|Li|1970-02-02 = Li|Xiaowei|1970-02-02; Ian|St. John|1944-02-03 = Ian|Saint John|1944-02-04; Rene|Ægir|1960-01-12 = Rene|Aegir|1960-01-22
Mary|O Brien|1944-02-03 = Mary|O'Brien|1970-07-07; Robert|Smith|1950-05-05 = Robert A|Smith|1980-01-02; J Carlos|Perez|1970-02-12 = Juan Carlos|Perez|1970-02-02"""
OTHERS = """Robert|Smith Jr|1980-05-05 = Robert|Smith|1950-01-12; Maria Elena|Garcia|1980-05-05 = Maria|Garcia|1950-01-12; Mary|Williams|1990-05-06 = Mark|Williams|1970-02-12
Hoa|Nguyen|1970-02-02 = Hanh|Nguyen|1970-02-12; Min|Kim|1970-02-02 = Jun|Kim|1970-02-12; Linda|Smith|1970-02-02 = Thomas|Baker|1970-02-02; -|Smith|1970-02-02 = -|Baker|1980-05-01
Robert B|Smith|1948-01-02 = Robert A|Smith|1970-06-07; Petra|St. Clair|1970-02-02 = Olaf|St. John|1970-02-02"""
PHONE = [("Jose Antonio", "Jose Luis"), ("Mary Beth", "Mary Ann"), ("John Paul", "John Henry")]


@pytest.mark.parametrize("one, two", PHONE)
def test_sisters_and_brothers_on_one_phone_are_not_asked_about(one, two):
    a, b = (dict(first_name=f, last_name="Garza", dob=d, phone="2145551111") for f, d in ((one, dt.date(1970, 2, 2)), (two, dt.date(1974, 9, 11))))
    assert patients.alike(a, b) == (0, "")


@pytest.mark.parametrize("pair, same", [(p.strip(), x == SAME) for x in (SAME, OTHERS) for p in x.replace("\n", ";").split(";")])
def test_who_can_be_one_person(pair, same):
    a, b = ({"first_name": f, "last_name": n, "dob": dt.date.fromisoformat(d), "phone": None} for f, n, d in (x.split("|") for x in pair.split(" = ")))
    assert bool(patients.alike(a, b)[0]) == bool(patients.alike(b, a)[0]) == same, pair


def test_registered_again_as_it_was_before_the_correction(env, h):
    """The other desk still has the old card: her corrected chart, with the allergies, is the one to use."""
    p = fresh(env, h, first="Wilhelmine")
    correct(env, h, p, last_name=some_name("Zuber"), dob=day_after(p), confirm=True)
    q = register(env, h, ok=409, first_name="Wilhelmine", last_name=p["last_name"], dob=p["dob"])["possible_duplicates"]
    assert [(r["patient_id"], r["why"]) for r in q] == [(p["patient_id"], "same name, same birthday (before a correction)")]


def test_a_yes_counts_only_for_the_charts_that_were_shown(env, h):
    """Two clicks on "someone else", or a second desk meanwhile: the chart made first is a new question."""
    a = fresh(env, h, first="Yvonne", dob="1948-08-08")
    b = dict(first_name="Yvonne", last_name=a["last_name"], dob="1948-08-09")
    seen = [r["patient_id"] for r in register(env, h, ok=409, **b)["possible_duplicates"]]
    new = register(env, h, confirm=True, **b, seen=seen)
    again = register(env, h, ok=409, confirm=True, **b, seen=seen)["possible_duplicates"]
    assert {r["patient_id"] for r in again} == {a["patient_id"], new["patient_id"]}
    c = fresh(env, h, first="Ottilie")
    d = correct(env, h, c, ok=409, first_name="Yvonne", last_name=a["last_name"], dob="1948-08-08", confirm=True, seen=[a["patient_id"]])
    assert new["patient_id"] in [r["patient_id"] for r in d["possible_duplicates"]]


@pytest.mark.parametrize("b", [
    dict(first_name="Samuel", last_name="Okafor", dob="1957-08-30", phone="214-555-0112"),     # the husband: same name, same phone
    dict(first_name="Ada", last_name="Lindqvist", dob="1960-01-22"),                           # only the birthday
    dict(first_name="Grace", last_name="Whitfield", dob="1949-02-11"),                         # only the first name
    dict(first_name="Grace", last_name="Okafora", dob="1937-02-11"),                           # a like name, another birthday altogether
    dict(first_name="Peter", last_name="Okafor", dob="1991-12-05")])
def test_one_thing_in_common_is_ordinary(env, h, grace, b):
    before = len(find(env, h, ""))
    assert register(env, h, **b)["patient_id"] and len(find(env, h, "")) == before + 1


def test_registering_twice_at_once_makes_one_chart(env, h):
    """A double click, or two desks: the second one is asked."""
    b = dict(first_name="Doppel", last_name="Klick" + uuid.uuid4().hex[:5], dob="1977-07-07")
    got = []
    ts = [threading.Thread(target=lambda: got.append(env["client"].post("/patients", headers=h["frontdesk"], json=b).status_code)) for _ in range(5)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert sorted(got) == [201, 409, 409, 409, 409] and len(find(env, h, b["last_name"])) == 1


@pytest.mark.parametrize("b", [dict(first_name="  ", last_name="X", dob="1960-01-01"), dict(first_name="A", last_name="B", dob="2190-01-01"), dict(first_name="A", last_name="B", dob="0960-01-22")])
def test_what_cannot_be_a_person_is_refused(env, h, b):
    assert env["client"].post("/patients", headers=h["frontdesk"], json=b).status_code == 422


def test_other_clinics_stay_unknown(env, h, grace):
    other = login(env["client"], "frontdesk@other.example")
    assert env["client"].post("/patients/search", headers=other, json={"q": "okafor"}).json() == []
    assert env["client"].post("/patients", headers=other, json=dict(first_name="Grace", last_name="Okafor", dob="1960-01-22")).status_code == 201
    r = env["client"].post(f"/patients/{grace['patient_id']}/correct", headers=other, json=change(grace, last_name="Mine"))
    assert r.status_code == 404


@pytest.mark.parametrize("a, b, n", [("okafor", "okafro", 1), ("okafor", "okafr", 1), ("okafor", "okafor", 0), ("lee", "li", 2), ("garcia", "garza", 2), ("smith", "jones", 3), ("ab", "ba", 1)])
def test_typos(a, b, n):
    assert patients.typos(a, b, 2) == n == patients.typos(b, a, 2)


# ---------- correcting ----------

def change(p, reason="misspelled at registration", **new):
    was = {k: p[k] for k in ("first_name", "last_name", "dob")} | {"sex": p.get("sex") or "U"}
    extra = {k: new.pop(k) for k in ("confirm", "seen") if k in new}
    return {**was, **new, "was": was, "reason": reason, **extra}


def correct(env, h, p, ok=200, role="frontdesk", **b):
    r = env["client"].post(f"/patients/{p['patient_id']}/correct", headers=h[role], json=change(p, **b))
    assert r.status_code == ok, r.text
    return r.json() if ok == 200 else r.json()["detail"]


def some_name(start="Quill"):
    return start + "".join(chr(97 + int(c, 16)) for c in uuid.uuid4().hex[:9])


BIRTHDAYS = (dt.date(1931, 1, 5) + dt.timedelta(days=431 * n) for n in range(80))


def fresh(env, h, first="Marta", dob=None, **b):
    """A patient like nobody else in the clinic."""
    return register(env, h, confirm=True, first_name=first, last_name=some_name(), dob=dob or str(next(BIRTHDAYS)), **b)


def day_after(p):
    return str(dt.date.fromisoformat(p["dob"]) + dt.timedelta(days=1))


def test_a_correction_keeps_the_old_value(env, h):
    p = fresh(env, h)
    old, now = p["last_name"], some_name("Vandenberg")
    q = correct(env, h, p, last_name=now, reason="  married name  ")
    assert (q["first_name"], q["last_name"], q["dob"]) == ("Marta", now, p["dob"])
    chart = env["client"].get(f"/patients/{p['patient_id']}", headers=h["frontdesk"]).json()
    [c] = chart["corrections"]
    assert (c["last_name"], c["dob"], c["reason"]) == (old, p["dob"], "married name") and c["corrected_by_name"]
    [r] = [r for r in find(env, h, old) if r["patient_id"] == p["patient_id"]]                    # she still says her old name on the phone
    assert r["last_name"] == now and r["former_names"] == [f"Marta {old}"]
    correct(env, h, q, dob=day_after(q), sex="F", reason="read from her licence")
    assert len(env["client"].get(f"/patients/{p['patient_id']}", headers=h["biller"]).json()["corrections"]) == 2


def test_nothing_changes_without_a_reason(env, h):
    p = fresh(env, h, sex="F")
    for bad in ("", "  ", "x"):
        assert env["client"].post(f"/patients/{p['patient_id']}/correct", headers=h["frontdesk"], json=change(p, reason=bad, last_name="Neu")).status_code == 422
    correct(env, h, p, ok=422)                                                                    # nothing is different
    assert env["client"].patch(f"/patients/{p['patient_id']}", headers=h["frontdesk"], json={"last_name": "Neu"}).status_code == 422
    assert env["client"].patch(f"/patients/{p['patient_id']}", headers=h["frontdesk"], json={"sex": "M"}).status_code == 409
    with owner(env) as c:                                                                         # not even past the application
        with pytest.raises(psycopg.errors.CheckViolation, match="only with a reason"):
            c.execute("UPDATE patients SET dob = '1950-01-01' WHERE patient_id = %s", (p["patient_id"],))
    u = fresh(env, h)
    assert env["client"].patch(f"/patients/{u['patient_id']}", headers=h["frontdesk"], json={"sex": "M", "phone": "1"}).json()["sex"] == "M"    # nobody had asked


def test_the_history_cannot_be_written_by_the_application(env, h):
    p = fresh(env, h)
    correct(env, h, p, first_name="Martha")
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as c:
        for q in ("INSERT INTO patient_corrections (clinic_id, patient_id, first_name, last_name, dob, reason) SELECT clinic_id, patient_id, 'x', 'y', dob, 'z' FROM patients",
                  "UPDATE patient_corrections SET reason = 'other'", "DELETE FROM patient_corrections"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(q)
        assert c.execute("SELECT count(*) FROM patient_corrections").fetchone()[0] == 0           # no clinic chosen: nothing visible


def test_a_correction_meanwhile_is_not_undone(env, h):
    p = fresh(env, h)
    correct(env, h, p, first_name="Martha")
    assert "meanwhile" in correct(env, h, p, ok=409, dob=day_after(p))
    assert env["client"].get(f"/patients/{p['patient_id']}", headers=h["frontdesk"]).json()["dob"] == p["dob"]


def test_another_person_and_a_second_chart_are_asked_about(env, h):
    p = fresh(env, h)
    d = correct(env, h, p, ok=409, first_name="Bertrand", last_name="Oyelaran", dob="1938-02-28")
    assert d["different_person"] and d["possible_duplicates"] == []
    twin = fresh(env, h, first="Philomena", dob="1955-10-10", phone="972-555-7788")
    wrong = register(env, h, first_name="Fillo", last_name="Meena", dob="1901-03-03")
    d = correct(env, h, wrong, ok=409, first_name="Philomena", last_name=twin["last_name"], dob="1955-10-10")
    assert d["different_person"] and [r["patient_id"] for r in d["possible_duplicates"]] == [twin["patient_id"]]
    assert correct(env, h, wrong, first_name="Philomena", last_name=twin["last_name"], dob="1955-10-10", confirm=True)["first_name"] == "Philomena"
    sex = env["client"].get(f"/patients/{twin['patient_id']}", headers=h["frontdesk"]).json()
    assert correct(env, h, sex, sex="F")["sex"] == "F"                                            # the name is as it was: no question about twins


@pytest.mark.parametrize("new", [dict(last_name="Married"), dict(dob="1931-05-05"), dict(first_name="Mark")])
def test_an_ordinary_correction_is_not_questioned(env, h, new):
    correct(env, h, fresh(env, h), **new)


def test_a_correction_asks_only_about_charts_that_come_closer(env, h):
    """The twin was a question when the second chart was made. Correcting a letter does not ask again; becoming the same name does."""
    ann = fresh(env, h, first="Annika")
    una = register(env, h, confirm=True, first_name="Unda", last_name=ann["last_name"], dob=ann["dob"])
    una = correct(env, h, una, first_name="Una")
    [d] = correct(env, h, una, ok=409, first_name="Annika")["possible_duplicates"]
    assert d["patient_id"] == ann["patient_id"] and d["why"] == "same name, same birthday"


def test_signed_notes_stay_and_former_names_are_masked(env, h):
    c, p = env["client"], fresh(env, h, first="Marta")
    old = p["last_name"]
    e = c.post("/encounters", headers=h["provider"], json={"patient_id": p["patient_id"]}).json()["encounter_id"]
    said = f"Mrs. {old} is here. Lens OS 2+ NS. Assessment: cataract OS. Plan: observe."
    n = c.post(f"/encounters/{e}/process", headers=h["provider"], json={"transcript": said}).json()
    correct(env, h, p, last_name=some_name("Vandenberg"))                                                    # between the draft and the signature
    s = c.post(f"/encounters/{e}/sign", headers=h["provider"], json={k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")})
    assert s.status_code == 200, s.text
    with owner(env) as o:
        kept = o.execute("SELECT transcript FROM notes WHERE encounter_id = %s ORDER BY version", (e,)).fetchall()
        assert old in kept[0][0]
        both = o.execute(f"SELECT {deid.NAMES} FROM patients p WHERE patient_id = %s", (p["patient_id"],)).fetchone()
    assert deid.mask(both[0].split()[1] + ", once " + said, *both).count("[PATIENT]") == 2 and old not in deid.mask(said, *both)


@pytest.mark.parametrize("how", ["other name", "longer name", "birthday"])
def test_a_correction_between_draft_and_signature_asks_nothing(env, h, how):
    """The quotes of the draft were masked with the chart as it was. Compared with a dictation masked later, "nobody said it"."""
    c, p = env["client"], fresh(env, h, first="Gina")
    right = {"other name": some_name("Stein"), "longer name": p["last_name"] + " Lopez", "birthday": p["last_name"] + f" born {dt.date.fromisoformat(p['dob']):%B %d, %Y}"}[how]
    e = c.post("/encounters", headers=h["provider"], json={"patient_id": p["patient_id"]}).json()["encounter_id"]
    n = c.post(f"/encounters/{e}/process", headers=h["provider"], json={"transcript": f"Gina {right} reports blurry vision OS. {right} has cornea clear OU. Lens OS 2+ NS per Mrs. {right}. Assessment: cataract OS for {right}. Plan: observe."}).json()
    correct(env, h, p, **({"dob": day_after(p)} if how == "birthday" else {"last_name": right}))
    s = c.post(f"/encounters/{e}/sign", headers=h["provider"], json={k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")})
    assert s.status_code == 200, s.text


def test_signing_window_and_signature_know_the_same_letters_after_a_correction(env, h):
    """The window masked the dictation with the new name (Dr. Garza was the patient then), the signature with the one of the draft: 409 every time."""
    c, p = env["client"], fresh(env, h, first="Nora")
    doctor = some_name("Garza")
    e = c.post("/encounters", headers=h["provider"], json={"patient_id": p["patient_id"]}).json()["encounter_id"]
    n = c.post(f"/encounters/{e}/process", headers=h["provider"], json={"transcript": f"Letter to Dr. {doctor} today. Cornea clear OU. Lens OS 2+ NS. Assessment: cataract OS. Plan: observe."}).json()
    correct(env, h, p, last_name=doctor)
    listed = c.post(f"/encounters/{e}/medication-list", headers=h["provider"], json={"medications": n["medications"], "assessment_text": n["findings"]["assessment_text"], "plan_text": n["findings"]["plan_text"], "follow_up": n["follow_up"], "orders": n["orders"]}).json()
    keys = [x["key"] for x in listed["letters"]]
    assert len(keys) == 1
    s = c.post(f"/encounters/{e}/sign", headers=h["provider"], json={**{k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}, "letters": {"shown": keys, "on": keys}})
    assert s.status_code == 200, s.text


def test_a_long_former_name_is_masked_whole():
    assert deid.mask("Maria Garcia Lopez is here, Mrs. Garcia-Lopez", "Maria", "Garcia\nGarcia Lopez") == "[PATIENT] is here, Mrs. [PATIENT]"
    assert deid.mask("Smith-Jones is here", "", "Smith\nSmith-Jones\n-\n- -") == "[PATIENT] is here"


@pytest.mark.parametrize("chart, said", [(("Robert", "Tabbert Jr."), "Robert Tabbert Jr. and Mr. Tabbert"), (("Ana", "Garcia Lopez"), "Mrs. Garcia, Ms Lopez, Ana Lopez and Garcia-Lopez"), (("Rose", "O’Brien"), "O'Brien and O’Brien"),
                                         (("José", "Núñez"), "Jose Nunez, José Núñez, Nun\u0303ez and Nu\u0301n\u0303ez"), (("Mary Ann", "Lee"), "Mary Lee"), (("सीता", "राम"), "सीता राम")])
def test_every_way_of_saying_the_name_is_masked(chart, said):
    left = deid.mask(said, *chart)
    assert not [w for w in ("Tabbert", "Garcia", "Lopez", "Brien", "Nunez", "Núñez", "José", "Jose", "Mary", "Lee", "ez", "राम", "सीता") if w in left], left


@pytest.mark.parametrize("chart, said", [(("Ann", "Green Field"), "Order visual field both eyes, green drops"), (("Ona", "Field-Moss"), "Order visual field OD"), (("Sarah", "Day-Lewis"), "one drop twice a day"), (("Ann", "White-Smith"), "Conjunctiva white and quiet"),
                                         (("Mary Drop", "Lee"), "one drop twice a day"), (("Maria", "Garcia Lopez"), "Letter to Dr. Garcia. Seen by Doctor Lopez"), (("C.F.", "Li"), "C.F. at 3 feet")])
def test_one_word_of_a_longer_name_takes_nothing_else_out(chart, said):
    assert deid.mask(said, *chart) == said


def test_another_doctor_with_the_patients_name_stays_in_the_letter(env, h):
    c = env["client"]
    p = register(env, h, confirm=True, first_name="Gina", last_name="Leeson", dob="1963-06-01", primary_care_name="Dr. Shah")
    e = c.post("/encounters", headers=h["provider"], json={"patient_id": p["patient_id"]}).json()["encounter_id"]
    n = c.post(f"/encounters/{e}/process", headers=h["provider"], json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: observe. Continue care with Dr. Leeson. Letter to primary care."}).json()
    assert c.post(f"/encounters/{e}/sign", headers=h["provider"], json={k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}).status_code == 200
    with owner(env) as o:
        [(letter,)] = o.execute("SELECT letter_id FROM letters WHERE encounter_id = %s", (e,)).fetchall()
    correct(env, h, p, last_name="Whitcombe")
    text = c.get(f"/letters/{letter}", headers=h["frontdesk"]).text
    assert "Continue care with Dr. Leeson" in text and "Dr. Whitcombe" not in text and "Gina Whitcombe" in text


def test_an_odd_old_chart_can_be_corrected(env, h):
    with owner(env) as o:
        clinic = o.execute("SELECT clinic_id FROM users WHERE email = 'frontdesk@demo.example'").fetchone()[0]
        odd = [o.execute("INSERT INTO patients (clinic_id, first_name, last_name, dob) VALUES (%s, %s, %s, %s) RETURNING patient_id::text", (clinic, f, some_name(), d)).fetchone()[0]
               for f, d in ((" ", "1950-01-01"), ("Zero\u200b", "1951-02-02"), ("Old", "1899-01-03"))]
    for i in odd:
        correct(env, h, env["client"].get(f"/patients/{i}", headers=h["frontdesk"]).json(), first_name="Good", confirm=True)


def test_todays_insurance_check_is_asked_again(env, h):
    p = fresh(env, h, insurance_payer_id="60054", insurance_member_id="W123")
    assert correct(env, h, p, first_name="Martha")["insurance"] is None                           # never checked today
    env["client"].post(f"/patients/{p['patient_id']}/eligibility", headers=h["frontdesk"])
    q = env["client"].get(f"/patients/{p['patient_id']}", headers=h["frontdesk"]).json()
    assert correct(env, h, q, dob=day_after(q))["insurance"] in ("active", "not active")
    assert len(env["client"].get(f"/patients/{p['patient_id']}", headers=h["frontdesk"]).json()["eligibility"]) == 2


# ---------- a time that is taken ----------

def test_a_taken_time_is_said_not_refused(env, h):
    c = env["client"]
    doctor = c.get("/auth/me", headers=h["provider"]).json()["user_id"]
    a, b, x = (fresh(env, h, first=f) for f in ("Aldo", "Birgit", "Xenia"))
    at = NOON + dt.timedelta(days=11)
    book = lambda p, m: c.post("/appointments", headers=h["frontdesk"], json={"patient_id": p["patient_id"], "provider_id": doctor, "starts_at": (at + dt.timedelta(minutes=m)).isoformat()}).json()      # noqa: E731
    one = book(a, 0)
    assert one["also_then"] == [] and book(x, 20)["also_then"] == []
    two = book(b, 10)
    assert {r["last_name"] for r in two["also_then"]} == {a["last_name"], x["last_name"]}
    c.post(f"/appointments/{one['appointment_id']}/status", headers=h["frontdesk"], json={"status": "cancelled"})
    m = c.post(f"/appointments/{two['appointment_id']}/move", headers=h["frontdesk"], json={"starts_at": at.isoformat()}).json()
    assert m["also_then"] == []                                                                   # a cancelled one takes no time
    rows = c.get(f"/appointments?day={at.date()}", headers=h["frontdesk"]).json()
    assert {r["provider"] for r in rows} == {"Dr. Demo Provider"} or all(r["provider"] for r in rows)
