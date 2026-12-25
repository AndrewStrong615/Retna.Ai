"""One eye over the years (app/over_time.py): every pressure and vision of the signed visits, the drops by the days they stood on the list, treatments and targets. It arranges and concludes nothing."""
import datetime as dt
import random
import uuid

import psycopg
import pytest

from app import over_time
from tests.test_integrity import h  # noqa: F401
from tests.test_look_up import CHART, D, T, V1, V2, V3, med, note
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_recap import back, listed, open_visit, owner

TODAY = D(2026, 12, 25)


def eye(side="OD", **k):
    return over_time.build({**CHART, **k}, TODAY)[side]


def drops(*meds, side="OD", **k):
    return [(d["name"], d["since"], d["until"]) for d in eye(side, medications=list(meds), **k)["drops"]]


def test_the_visits_of_an_eye():
    a = eye()
    assert [(v["on"], v["iop"], v["corrected"]) for v in a["visits"]] == [("2025-09-10", "21", False), ("2026-03-10", "17", False), ("2026-09-12", "16", True)]      # the open visit is not among them
    assert [v["iop"] for v in eye("OS")["visits"]] == ["20", "16", "15"]
    glasses = eye(notes=[*CHART["notes"][:2], note(V2, {"text": "New lenses.", "glasses": True}, "amendment", 2)])
    assert [v["corrected"] for v in glasses["visits"]] == [False, False]      # another prescription for glasses corrects no pressure


def test_a_drop_and_the_pressures_while_it_stood_on_the_list():
    a = eye()["drops"]
    assert [(d["name"], d["since"], d["until"], d["why"]) for d in a] == [("timolol 0.5%", "2025-09-10", "2026-03-10", "burning"), ("latanoprost 0.005%", "2026-03-10", None, None)]      # no blood thinner, and no line that was entered by mistake
    assert a[0]["before"]["iop"] == "21" and [m["iop"] for m in a[0]["then"]] == ["17"] and a[1]["before"]["iop"] == "17" and [m["iop"] for m in a[1]["then"]] == ["16"]
    same = eye(medications=[{**med("timolol 0.5%", since=T(2025, 9, 10)), "source": "old system"}])["drops"][0]
    assert [m["iop"] for m in same["then"]] == ["21", "17", "16"]      # measured on the day it was brought over: while it stood there
    old = eye(medications=[{**med("timolol 0.5%", since=T(2025, 9, 10)), "source": "old system"}])["drops"][0]
    assert not old["known"] and old["before"] is None      # nobody knows since when it was used


def test_lines_of_one_name_without_a_gap_are_one():
    a, b = med("timolol 0.5%", "once daily", status="stopped", since=T(2025, 9, 10), off=T(2026, 3, 10), why="replaced", by="x"), med("Timolol 0.5%", "twice a day", "OD", since=T(2026, 3, 10))
    assert drops(a, b) == [("Timolol 0.5%", "2025-09-10", None)] and drops(a, b, side="OS") == [("timolol 0.5%", "2025-09-10", "2026-03-10")]
    assert drops(a, {**b, "recorded_at": T(2026, 3, 20)}) == [("timolol 0.5%", "2025-09-10", "2026-03-10"), ("Timolol 0.5%", "2026-03-20", None)]      # ten days without it are ten days without it
    both = eye(medications=[a, b])["drops"][0]["lines"]      # what happened inside it is not lost: each line with its own days and directions
    assert [(x["since"], x["until"], x["sig"], x["why"]) for x in both] == [("2025-09-10", "2026-03-10", "once daily", "replaced"), ("2026-03-10", None, "twice a day", None)]
    here = eye(medications=[{**a, "source": "old system"}, b])["drops"][0]
    assert not here["known"] and [x["known"] for x in here["lines"]] == [False, True]
    assert [(d["since"], d["no_eye"]) for d in eye(medications=[med("latanoprost", eye="NA", since=T(2020, 1, 1)), med("latanoprost", eye="OD")])["drops"]] == [("2020-01-01", True), ("2026-03-10", False)]      # nobody knows that the first was this eye's
    assert drops(med("Pred Forte", eye="OS"), med("prednisone 20 mg", eye="NA"), med("Diamox 250 mg", eye="NA")) == [("Diamox 250 mg", "2026-03-10", None), ("prednisone 20 mg", "2026-03-10", None)]
    x = eye(medications=[med("latanoprost", eye="NA"), med("prednisone 20 mg", eye="NA")])["drops"]
    assert [(d["no_eye"], d["tablet"], d["kind"]) for d in x] == [(True, False, "pressure"), (False, True, "steroid")]


def test_treatments_and_the_days_between_injections():
    assert [(g["on"], g["days"]) for g in eye()["given"]] == [("2026-05-05", None), ("2026-06-05", 31)] and [(g["on"], g["days"]) for g in eye("OS")["given"]] == [("2026-07-05", None)]      # what was taken off is gone
    laser = dict(name="Selective laser trabeculoplasty (SLT)", drug=None, note=None, done_on=D(2026, 5, 20), eye="OD", removed_at=None)
    assert [(g["name"][:9], g["days"]) for g in eye(treatments=[*CHART["treatments"], laser])["given"]] == [("Intravitr", None), ("Selective", None), ("Intravitr", 31)]
    for name, e in (("Eylea injection", "OD"), ("Beovu", "OD"), ("IVT OD", "OU"), ("Intravitreal injection", "NA"), ("Intravitreal injection", None)):      # may have been one in between: no number of days
        assert [g["days"] for g in eye(treatments=[*CHART["treatments"], dict(name=name, drug=None, note=None, done_on=D(2026, 5, 20), eye=e, removed_at=None)])["given"]] == [None, None, None]
    assert [t["mmhg"] for t in eye(targets=[dict(eye="OD", mmhg=None, set_at=T(2026, 9, 12)), dict(eye="OS", mmhg=14, set_at=T(2026, 9, 1)), dict(eye="OD", mmhg=18, set_at=T(2026, 3, 10))])["targets"]] == [18, None]


def test_two_visits_on_one_day_stand_in_the_order_they_began():
    v = lambda n, begun, signed, iop: (dict(encounter_id=uuid.UUID(int=n), date_of_service=D(2026, 5, 1), status="signed", created_at=T(2026, 5, 1).replace(hour=begun), signed_at=T(2026, 5, 1).replace(hour=signed)), note(uuid.UUID(int=n), {"iop_od": iop}))      # noqa: E731
    pairs = [v(1, 9, 20, "40"), v(2, 14, 16, "24")]
    assert [x["iop"] for x in eye(encounters=[p[0] for p in pairs], notes=[p[1] for p in pairs])["visits"]] == ["40", "24"]


def test_an_empty_chart():
    assert over_time.build({"encounters": [], "notes": [], "medications": [], "treatments": []}, TODAY)["OD"] == {"visits": [], "drops": [], "given": [], "targets": []}


@pytest.mark.parametrize("seed", range(150))
def test_against_a_second_account_kept_day_by_day(seed):
    """Random lists: on each day a drop is on the list exactly when a line of that name stood there, and its pressures are those of the days it stood there."""
    r, day0 = random.Random(seed), D(2026, 1, 1)
    at = lambda n: dt.datetime(2026, 1, 1, 15, tzinfo=dt.timezone.utc) + dt.timedelta(days=n)      # noqa: E731
    visits = sorted(r.sample(range(1, 340), r.randint(0, 8)))
    ids = {n: uuid.UUID(int=n + 100) for n in visits}
    meds = []
    for i in range(r.randint(1, 7)):
        a = r.randint(0, 330)
        b = r.choice([None, r.randint(a, 340)])
        meds.append({**med(r.choice(["timolol 0.5%", "latanoprost", "Pred Forte", "artificial tears"]), eye=r.choice(["OD", "OS", "OU", "NA"]), status="active" if b is None else "stopped", since=at(a), off=None if b is None else at(b), mistake=r.random() < .1), "med_id": i})
    chart = {"encounters": [dict(encounter_id=ids[n], date_of_service=day0 + dt.timedelta(days=n), status="signed") for n in visits], "notes": [note(ids[n], {"iop_od": str(10 + n % 20)}) for n in visits], "medications": meds, "treatments": []}
    out = over_time.build(chart, D(2026, 12, 25))["OD"]["drops"]
    for name in ("timolol 0.5%", "latanoprost", "Pred Forte", "artificial tears"):
        mine = [d for d in out if d["name"] == name]
        for n in range(359):
            on = day0 + dt.timedelta(days=n)
            stood = any(m["name"] == name and not m["mistake"] and m["eye"] != "OS" and m["recorded_at"].date() <= on and (m["stopped_at"] is None or on <= m["stopped_at"].date()) for m in meds) and name != "artificial tears"
            assert stood == any(d["since"] <= str(on) and (d["until"] is None or str(on) <= d["until"]) for d in mine), (name, on)
        for d in mine:
            seen = [str(day0 + dt.timedelta(days=n)) for n in visits]
            assert [m["on"] for m in d["then"]] == [s for s in seen if s > d["since"] and (d["until"] is None or s <= d["until"])]
            assert (d["before"] or {}).get("on") == max((s for s in seen if s <= d["since"]), default=None)


# ---------- the route ----------

def test_the_route(env, h):      # noqa: F811
    pid, first = back(env, h, 200, iop_od=24, iop_os=20)
    _, second = back(env, h, 90, pid, iop_od=18, iop_os=19)
    owner(env, "ALTER TABLE notes DISABLE TRIGGER USER")
    for eid, od in ((first, "24"), (second, "18")):      # back() signs without the note
        owner(env, "INSERT INTO notes (encounter_id, clinic_id, version, kind, content) SELECT encounter_id, clinic_id, 99, 'signed', jsonb_build_object('findings', jsonb_build_object('iop_od', %s::text)) FROM encounters WHERE encounter_id = %s", od, eid)
    owner(env, "ALTER TABLE notes ENABLE TRIGGER USER")
    listed(env, pid, "timolol 0.5%", "OD", 200, visit=first)
    eid = open_visit(env, h, pid, iop_od=17)
    url = f"/encounters/{eid}/over-time"
    got = env["client"].get(url, headers=h["provider"])
    assert got.status_code == 200, got.text
    od = got.json()["OD"]
    assert [v["iop"] for v in od["visits"]] == ["24", "18"] and got.json()["OS"]["drops"] == []      # today's number is not signed: the page adds it
    assert [(d["name"], d["before"]["iop"], [m["iop"] for m in d["then"]]) for d in od["drops"]] == [("timolol 0.5%", "24", ["18"])]
    with psycopg.connect(env["owner"]) as conn:
        assert conn.execute("SELECT count(*) FROM audit_logs WHERE action = 'READ' AND detail->>'route' LIKE '%over-time%'").fetchone()[0] > 0
    for role in ("technician", "biller"):
        assert env["client"].get(url, headers=h[role]).status_code == 403
