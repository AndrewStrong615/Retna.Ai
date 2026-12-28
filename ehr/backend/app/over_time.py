"""One eye over the years, for a physician who asks "Chart, show the pressure history": every pressure and vision of the signed visits, and beside them what
was done in between: drops that lower the pressure and steroids by the days they stood on the medication list, treatments, target pressures.

It arranges what is on file and concludes nothing. It never says that a drop worked: it gives the pressure of the day a drop was put on the list and the ones
that followed while it stood there; what else changed on those days stands in the same table. "On the list" is all that is known, not that it was used.
The rows are those of the chart (main._chart), so the public demo runs this same code (web/demo_engine/bridge.py).
"""
import datetime as dt
import re

from fastapi import Depends
from uuid import UUID

from . import audit, auth, db, main, pressure_change, told_meds
from .main import _own_open_encounter, app, conn_for

EYES = ("OD", "OS")
_INTO_THE_EYE = re.compile(r"intravitreal", re.I)
# the only entries that surely put no drug into the eye: every other name ("Beovu", "IVT OD") may have, and then the days between two injections are not known
_NO_DRUG_IN = re.compile(r"\b(?:laser|trabeculoplasty|slt|alt|iridotomy|lpi|capsulotomy|yag|photocoagulation|prp|cataract|phaco\w*|punctal|plugs?|chalazion|blepharoplasty)\b", re.I)


def _day(x):
    return x.date() if isinstance(x, dt.datetime) else x


def _number(v) -> bool:
    return bool(re.fullmatch(r"\d{1,2}(?:\.\d)?", str(v if v is not None else "").strip()))


def _corrected(notes) -> bool:
    return any(n["kind"] == "amendment" and not n["content"].get("glasses") for n in notes)


def _visits(chart, eye) -> list[dict]:
    """The signed visits that measured this eye, oldest first, as they were signed."""
    out, side = [], eye.lower()
    for v in chart["encounters"]:
        notes = [n for n in chart["notes"] if n["encounter_id"] == v["encounter_id"]]
        signed = [n for n in notes if n["kind"] == "signed"]
        if v["status"] not in ("signed", "billed") or not signed:
            continue
        f = max(signed, key=lambda n: n["version"])["content"].get("findings") or {}
        said = lambda k: str(f.get(f"{k}_{side}") if f.get(f"{k}_{side}") is not None else "").strip() or None      # noqa: B023, E731
        row = {"on": v["date_of_service"], "visit": str(v["encounter_id"]), "iop": said("iop"), "va_cc": said("va_cc"), "va_sc": said("va_sc"), "corrected": _corrected(notes), "at": str(v.get("created_at") or "")}      # when the visit began: a morning visit may be signed in the evening
        if row["iop"] or row["va_cc"] or row["va_sc"]:
            out.append(row)
    return sorted(out, key=lambda r: (r["on"], r["at"], r["visit"]))


def _runs(chart, eye, today, any_drug=False) -> list[dict]:
    """Each drop of this eye that lowers the pressure, and each steroid, from the day it was put on the list to the day it came off. Lines of one name that
    follow each other without a gap (another frequency, one eye of two) are one, with every line in `lines`. A line that names no eye is one of its own: nobody knows
    that it was this eye's. any_drug: every other line of the list, too (may_have.py)."""
    days = {v["encounter_id"]: v["date_of_service"] for v in chart["encounters"]}
    rows = []
    for m in chart["medications"]:
        kind = "pressure" if pressure_change.lowers(m["name"]) else "steroid" if pressure_change.steroid(m["name"]) else None
        if m.get("mistake") or not (kind or any_drug) or m["eye"] not in (eye, "OU", "NA", None):
            continue
        tablet = pressure_change.tablet({**m, "eye": m["eye"] or "NA"})
        since = days.get(m.get("encounter_id")) or _day(m["recorded_at"])
        off = None if m["status"] == "active" else days.get(m.get("stopped_encounter")) or _day(m["stopped_at"]) or since
        rows.append({**m, "kind": kind, "tablet": tablet, "no_eye": m["eye"] in ("NA", None) and not tablet, "since": since, "until": max(off, since) if off else None})
    runs: dict[tuple, list[dict]] = {}
    for m in sorted(rows, key=lambda m: (m["since"], m["until"] or dt.date.max, str(m["recorded_at"]), str(m["med_id"]))):
        mine = runs.setdefault((" ".join(m["name"].lower().split()), m["no_eye"], m["tablet"]), [])
        if mine and (mine[-1]["until"] is None or m["since"] <= mine[-1]["until"]):
            last = mine[-1]
            last["until"] = None if None in (last["until"], m["until"]) else max(last["until"], m["until"])
            last["rows"].append(m)
        else:
            mine.append({"since": m["since"], "until": m["until"], "rows": [m]})
    out = []
    for r in (r for mine in runs.values() for r in mine):
        last = next((m for m in reversed(r["rows"]) if m["until"] == r["until"]), r["rows"][-1])      # the line that stands, or the one that came off last: its reason is the one to read
        line = lambda m: {"since": str(m["since"]), "until": str(m["until"]) if m["until"] else None, "sig": m["sig"] or None, "why": (m.get("stopped_reason") or None) if m["until"] else None, "known": m.get("source") != "old system",
                          "use": told_meds.used(m) or None if not m["until"] else None}      # noqa: E731
        out.append({"name": last["name"], "kind": last["kind"], "since": r["since"], "until": r["until"], "why": line(last)["why"], "lines": [line(m) for m in r["rows"]],
                    "known": r["rows"][0].get("source") != "old system",      # else nobody knows since when it was used, only when it was brought over
                    "no_eye": last["no_eye"], "tablet": last["tablet"]})
    return sorted(out, key=lambda r: (r["since"], r["name"].lower()))


def _pressures(run, visits) -> dict:
    """The pressure of the day it was put on the list (else the last one before that) and those measured later, up to the day it came off."""
    measured = [v for v in visits if _number(v["iop"])]
    before = [v for v in measured if v["on"] <= run["since"]]
    after = [v for v in measured if (v["on"] > run["since"] or not run["known"] and v["on"] == run["since"]) and (run["until"] is None or v["on"] <= run["until"])]
    one = lambda v: {"on": str(v["on"]), "iop": v["iop"], "corrected": v["corrected"]}      # noqa: E731
    return {"before": one(before[-1]) if before and run["known"] else None, "then": [one(v) for v in after]}


def _given(chart, eye) -> list[dict]:
    """The treatments; `days` = since the injection before, only when nothing in between may have been one as well (typed by hand, or without its eye)."""
    out, last = [], None
    rows = [t for t in chart["treatments"] if not t.get("removed_at") and t["eye"] in (eye, "OU", "NA", None)]
    for t in sorted(rows, key=lambda t: (t["done_on"], str(t.get("recorded_at")), t["name"])):
        named = t["eye"] in (eye, "OU")
        shot = bool(_INTO_THE_EYE.search(t["name"])) and named
        out.append({"on": t["done_on"], "name": t["name"], "drug": t["drug"] or None, "no_eye": not named, "days": (t["done_on"] - last).days if shot and last and t["done_on"] > last else None})
        last = t["done_on"] if shot else last if _NO_DRUG_IN.search(t["name"]) and not t["drug"] else None
    return out


def build(chart: dict, today: dt.date) -> dict:
    """{eye: {"visits", "drops", "given", "targets"}}, all oldest first."""
    out = {}
    for eye in EYES:
        visits = _visits(chart, eye)
        out[eye] = {"visits": [{**{k: v[k] for k in ("visit", "iop", "va_cc", "va_sc", "corrected")}, "on": str(v["on"])} for v in visits],
                    "drops": [{**r, "since": str(r["since"]), "until": str(r["until"]) if r["until"] else None, **_pressures(r, visits)} for r in _runs(chart, eye, today)],
                    "given": [{**t, "on": str(t["on"])} for t in _given(chart, eye)],
                    "targets": [{"on": str(_day(t["set_at"])), "mmhg": t["mmhg"]} for t in reversed(chart.get("targets") or []) if t["eye"] == eye]}
    return {**out, "today": str(today)}


@app.get("/encounters/{encounter_id}/over-time")
def over_time(encounter_id: UUID, user=Depends(auth.require_role("provider")), conn=conn_for):
    """Reads only, when a person asks for it."""
    return of_patient(conn, _own_open_encounter(conn, encounter_id, user, lock=False)["patient_id"])


def of_patient(conn, pid) -> dict:
    sections = main._chart(conn, pid)
    targets = audit.read(conn, "iop_targets", conn.execute("SELECT * FROM iop_targets WHERE patient_id = %s ORDER BY set_at DESC, eye", (pid,)).fetchall(), "target_id")
    return build({**{k: sections[k]() for k in ("encounters", "notes", "medications", "treatments")}, "targets": targets}, db.today(conn))
