"""They were two people after all: a join (join_charts.py) is taken back.

chart_separate() (migration 048) moves back what came from the other chart, with everything written since on its visits. That alone loses things, because while the charts were joined every
signature was compared with both persons' lists together: a diagnosis the other one had already was not written down, and a medicine it stopped may have been the other one's. So
1. what belongs to nobody for sure (an allergy typed in between) stands on both, and what was taken off is back (_sort_out): the drug checks must not lose it;
2. every note signed in between is told once more to the lists of the patient it is about (_signed_again);
3. all of it, and all that no program can decide, is named to the technician, the front desk and the biller, who ask both patients."""
import json
from types import SimpleNamespace
from uuid import UUID

import psycopg
from fastapi import BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from . import auth, claims, db, deid, insured, letters, med_list, next_time, paper_words, problem_list, said_risks, same_again, scan_orders, second_claims, summary, told as told_mod, told_meds
from .join_charts import BUSY, DESK, DESK_ONLY, GROUPS, MIXED, MIXED_DESK, _checked_again, _day, _hold, _locked, _on, _unsent, leads_on
from .main import _latest_draft, _reminders_met, _send_rx, _task, app, chart_lists, conn_for, order_due
from .textcheck import required_text


def _eye(r) -> str:
    return "" if r["eye"] in (None, "NA") else f" {r['eye']}"


class Separate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 300)


@app.post("/chart-joins/{join_id}/separate")
def separate(join_id: UUID, body: Separate, background: BackgroundTasks, user=Depends(auth.require_role(*DESK)), conn=conn_for):
    j = conn.execute("SELECT * FROM chart_joins WHERE join_id = %s", (join_id,)).fetchone()
    if not j:
        raise HTTPException(404, "these charts are not joined")
    from . import calls      # imports what this module helps to build
    both = (j["kept"], j["other"])
    try:
        _locked(conn, *both)
        unsent = _unsent(conn, j["kept"])
        before = conn.execute("SELECT * FROM patients WHERE patient_id = %s", (j["kept"],)).fetchone()
        if not before:
            leads_on(conn, j["kept"])
        conn.execute("SELECT chart_separate(%s, %s)", (join_id, body.reason))
        _hold(conn, unsent, "Two charts that had been joined were separated again.", *both)
        # opened while they were joined: whoever pressed it had one chart before them, and a booking that was checked in says whose booking it was, not who came
        doubtful = conn.execute("SELECT * FROM encounters e WHERE patient_id = ANY(%s) AND status <> 'cancelled' AND NOT %s::jsonb ? encounter_id::text ORDER BY date_of_service",
                                (list(both), json.dumps([*j["moved"].get("encounters", []), *j["had"].get("encounters", [])]))).fetchall()
        doubtful = [v for v in doubtful if v["created_at"] > j["joined_at"]]
        _claims(conn, j, doubtful)
        for pid in both:
            second_claims.gone(conn, pid)
    except psycopg.errors.LockNotAvailable:
        raise HTTPException(409, BUSY)
    # an allergy that was said was "recorded on the chart" by the other person's entry: open again, and closed below if it is on this patient's own list
    conn.execute("UPDATE tasks SET status = 'open', done_at = NULL, done_by = NULL, resolution = NULL WHERE patient_id = ANY(%s) AND status = 'done' AND resolution = 'recorded on the chart' AND done_at > %s", (list(both), j["joined_at"]))
    clinical, desk = _sort_out(conn, j, before, user, doubtful)
    clinical += _signed_again(conn, j, user)
    calls.separated(conn, user, j)
    clinical += _refills_again(conn, j, user)
    clinical += _touched(conn, j, clinical)
    clinical += _uses(conn, j, [v["encounter_id"] for v in doubtful])
    desk += _sent_out(conn, j)
    first, last = _on(conn, j["joined_at"]), _day(db.today(conn))
    days = f"This chart was joined with another person's {f'on {first}' if first == last else f'from {first} to {last}'}, by mistake, and is separate again."
    for pid, here, there in ((*both, "the other chart"), (*both[::-1], "this chart")):
        names = {"{kept}": "the other chart" if there == "this chart" else "this chart", "{other}": there}
        lines = lambda x: "\n".join(f"- {_named(t, names)}" for t in dict.fromkeys(x))      # noqa: E731, B023
        _task(conn, pid, None, "clinical", MIXED, None, "technician", detail=f"{days} Ask this patient about every allergy, medicine and problem." + (f" From that time, for one of the two:\n{lines(clinical)}" if clinical else ""))
        if desk:
            _task(conn, pid, None, "clinical", MIXED_DESK, None, "frontdesk", detail=f"{days} From that time, for one of the two:\n{lines(desk)}")
        _reminders_met(conn, user, pid)
        scan_orders.settle(conn, pid, user["sub"])        # an order closed by the other person's scan is open again
        _checked_again(conn, pid)
        background.add_task(summary.look, user["clinic"], user["sub"], pid)
    told = desk if user["role"] in DESK_ONLY else clinical + desk
    return {"kept": j["kept"], "other": j["other"], "stayed": [_named(t, {"{kept}": "this chart", "{other}": "the other chart"}) for t in dict.fromkeys(told)]}


def _claims(conn, j: dict, doubtful: list[dict]):
    """Claims with the number of an authorization that the other person has, sent or not (it can never be sent again as it is: claims.anothers_authorization); and claims of a visit of which
    nobody knows whose it was. What has not been sent waits for the biller."""
    both = [j["kept"], j["other"]]
    for c in conn.execute("SELECT b.claim_id, b.encounter_id, b.prior_auth_number, b.clearinghouse_status, e.patient_id FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) "
                          "WHERE e.patient_id = ANY(%s) AND b.superseded_at IS NULL AND b.closed_at IS NULL AND (b.prior_auth_number IS NOT NULL OR b.encounter_id = ANY(%s)) FOR UPDATE OF b",
                          (both, [v["encounter_id"] for v in doubtful])).fetchall():
        number, waits = claims.anothers_authorization(conn, c), c["clearinghouse_status"] in ("review", "pending", "queued", "submitting")
        if c["clearinghouse_status"] == "submitting":
            raise HTTPException(409, BUSY)
        title, text = (("This claim has another person's prior authorization", f"Two charts had been joined by mistake: {number}{' before it is sent' if waits else ''}.") if number else
                       ("Whose visit is this claim for?", "The visit was opened while two charts were joined by mistake. Ask the technician whose visit it was" + (" before the claim is sent." if waits else ": the claim has gone out already.")))
        if waits:
            conn.execute("UPDATE billing_claims SET clearinghouse_status = CASE WHEN clearinghouse_status = 'review' OR last_attempt_at IS NULL THEN 'review' ELSE 'error' END, status_detail = concat_ws(' ', status_detail, %s::text) WHERE claim_id = %s", (text, c["claim_id"]))
        _task(conn, c["patient_id"], c["encounter_id"], "claim-rejected", title, None, "biller", detail=text)
    for s in conn.execute("SELECT s.second_id, s.encounter_id, s.status, s.payer_id, e.patient_id FROM second_claims s JOIN encounters e USING (encounter_id, clinic_id) "
                          "WHERE s.encounter_id = ANY(%s) AND s.superseded_at IS NULL AND s.status NOT IN ('closed') FOR UPDATE OF s", ([v["encounter_id"] for v in doubtful],)).fetchall():
        if s["status"] == "submitting":
            raise HTTPException(409, BUSY)
        text = f"The visit was opened while two charts were joined by mistake. Ask the technician whose visit it was{' before the claim is sent' if s['status'] in ('review', 'pending') else ': the claim has gone out already'}."
        conn.execute("UPDATE second_claims SET status = 'review', status_detail = concat_ws(' ', status_detail, %s::text) WHERE second_id = %s AND status IN ('review', 'pending')", (text, s["second_id"]))
        _task(conn, s["patient_id"], s["encounter_id"], "claim-rejected", "Whose visit is the claim to the second insurer for?", None, "biller", detail=f"{s['payer_id']}: {text}")


def _touched(conn, j: dict, named: list[str]) -> list[str]:
    """Nothing on the medication list changes without being named: every medicine that was written, changed or stopped while the charts were joined and is in no line so far."""
    said, out = "\n".join(named).lower(), []
    for m in conn.execute("SELECT m.*, e.date_of_service, m.recorded_at > %(at)s AS new FROM medications m LEFT JOIN encounters e ON e.encounter_id = coalesce(m.stopped_encounter, m.encounter_id) WHERE m.patient_id IN (%(kept)s, %(other)s) "
                          "AND (m.recorded_at > %(at)s AND m.recorded_at < now() OR m.stopped_at > %(at)s AND m.stopped_at < now()) ORDER BY m.recorded_at", {"at": j["joined_at"], "kept": j["kept"], "other": j["other"]}).fetchall():
        if med_list.label(m).lower() not in said:
            out.append(f"Medicine {med_list.label(m)}: {'written' if m['new'] and m['status'] == 'active' else 'stopped or changed'}{f' at the visit of {_day(m['date_of_service'])}' if m['date_of_service'] else ''}, on {'{kept}' if m['patient_id'] == j['kept'] else '{other}'}.")
    return out


def _uses(conn, j: dict, doubtful: list) -> list[str]:
    """What was said about using a medicine (told_meds.used) while the charts were joined, or taken over from the other chart's line. Said at the other person's visit: off this line; at a visit
    opened while they were joined, nobody knows who came: it stays, to be asked. All of it is named."""
    out = []
    for m in conn.execute("SELECT m.*, v.patient_id AS said_by, m.use_on >= %(at)s::date AS since, EXISTS (SELECT 1 FROM medications o WHERE o.patient_id = %(other)s AND o.patient_id <> m.patient_id AND o.status = 'active' AND (lower(btrim(o.name)), o.eye) = (lower(btrim(m.name)), m.eye) "
                          "AND (o.use_words, o.use_on) = (m.use_words, m.use_on)) AS theirs FROM medications m LEFT JOIN encounters v ON v.encounter_id = m.use_encounter WHERE m.patient_id IN (%(kept)s, %(other)s) AND m.use_kind IS NOT NULL ORDER BY m.recorded_at",
                          {"kept": j["kept"], "other": j["other"], "at": j["joined_at"]}).fetchall():
        wrong = m["theirs"] or m["said_by"] not in (None, m["patient_id"]) and m["use_encounter"] not in doubtful
        if wrong:
            conn.execute("UPDATE medications SET use_kind = NULL, use_words = NULL, use_on = NULL, use_by = NULL, use_encounter = NULL WHERE med_id = %s", (m["med_id"],))
        if wrong or m["since"]:
            out.append(f"Medicine {m['name']}{_eye(m)} on {'{kept}' if m['patient_id'] == j['kept'] else '{other}'}: {told_meds.used(m)}. {'Said by the other person, so taken off this line.' if wrong else 'Ask whether this patient said so.'}")
    return out


def _named(line: str, names: dict) -> str:
    for k, v in names.items():
        line = line.replace(k, v)
    return line


def _sort_out(conn, j: dict, before: dict, user, doubtful: list[dict]) -> tuple[list[str], list[str]]:
    """What was written while the charts were joined and is not tied to a visit can be either person's. An allergy or a disease then stands on both, and what was taken off is back, unless a
    signed note of that patient did it; all the rest is named. Returns the lines for the technician and for the front desk ({kept}, {other} = the two charts)."""
    kept, other, at = j["kept"], j["other"], j["joined_at"]
    where, clinical, desk = {kept: "{kept}", other: "{other}"}, [], []
    # n: written while they were joined, and not at a visit of the other one: it is still on the kept chart
    found = lambda tab, key, more, order="1": conn.execute(      # noqa: E731
        f"SELECT x.*, x.patient_id = %(kept)s AND NOT (%(had)s::jsonb ? x.{key}::text) AS n FROM {tab} x WHERE patient_id IN (%(kept)s, %(other)s) AND {more} ORDER BY {order}",
        {"had": json.dumps(j["had"].get(tab, [])), "kept": kept, "other": other, "at": at}).fetchall()
    since = lambda tab, key, more="true": [x for x in found(tab, key, more) if x["n"]]      # noqa: E731

    def once(tab, r, *charts) -> bool:
        """The entry on these charts too, where it is not there."""
        cols, key = {"allergies": (("substance", "reaction", "severity"), 2), "problems": (("code", "description", "eye"), 3), "medications": (("name", "eye", "sig"), 3)}[tab]
        new = False
        for pid in charts:
            if not conn.execute(f"SELECT 1 FROM {tab} WHERE patient_id = %s AND {'removed_at IS NULL' if tab == 'allergies' else 'status = %s'} AND "
                                + " AND ".join(f"lower({c}) IS NOT DISTINCT FROM lower(%s)" for c in cols[:key]), (pid, *(() if tab == "allergies" else ("active",)), *(r[c] for c in cols[:key]))).fetchone():
                conn.execute(f"INSERT INTO {tab} (clinic_id, patient_id, source, {', '.join(cols)}) VALUES (current_clinic(), %s, %s, {', '.join(['%s'] * len(cols))})", (pid, user["role"], *(r[c] for c in cols)))
                new = True
        return new

    for a in since("allergies", "allergy_id", "removed_at IS NULL"):
        once("allergies", a, other)
        clinical.append(f"Allergy {a['substance']}{f' ({a['reaction']})' if a['reaction'] else ''}, written down on {_on(conn, a['recorded_at'])}: now on both charts.")
    for p in since("problems", "problem_id", "status = 'active' AND encounter_id IS NULL") + conn.execute("SELECT * FROM problems WHERE status = 'active' AND encounter_id = ANY(%s) AND patient_id IN (%s, %s)",
                                                                                                          ([v["encounter_id"] for v in doubtful], kept, other)).fetchall():
        once("problems", p, kept, other)
        clinical.append(f"Problem {p['description']}{_eye(p)}, written down on {_on(conn, p['recorded_at'])}: now on both charts.")
    for m in since("medications", "med_id", "status = 'active' AND encounter_id IS NULL"):
        clinical.append(f"Medicine {m['name']}{_eye(m)}, written down on {_on(conn, m['recorded_at'])}: stands on {{kept}}.")
    back = lambda x: ((kept, other), "both charts") if x["n"] and not x.get("encounter_id") else ((x["patient_id"],), where[x["patient_id"]])      # noqa: E731
    for a in found("allergies", "allergy_id", "removed_at > %(at)s", "removed_at"):
        charts, on = back(a)
        if once("allergies", a, *charts):
            clinical.append(f"Allergy {a['substance']} was taken off on {_on(conn, a['removed_at'])} (\u201c{a['removed_reason']}\u201d): it is on {on} again.")
    for p in found("problems", "problem_id", "ended_at > %(at)s AND NOT EXISTS (SELECT 1 FROM problems r JOIN encounters e USING (encounter_id) WHERE r.problem_id = x.replaced_by AND e.patient_id = x.patient_id)", "ended_at"):
        charts, on = back(p)
        if once("problems", p, *charts):
            clinical.append(f"Problem {p['description']}{_eye(p)} was ended on {_on(conn, p['ended_at'])} (\u201c{p['ended_reason']}\u201d): it is on {on} again.")
    for m in found("medications", "med_id", "stopped_at > %(at)s", "stopped_at"):
        if m["encounter_id"] and conn.execute("SELECT 1 FROM medications r WHERE r.stopped_encounter = %(encounter_id)s AND r.patient_id <> %(patient_id)s AND r.patient_id IN (%(kept)s, %(other)s) AND r.eye = 'OU' "
                                              "AND r.stopped_reason LIKE 'stopped for the %%' AND %(eye)s IN ('OD', 'OS') AND (r.name, r.sig) IS NOT DISTINCT FROM (%(name)s, %(sig)s)", {**m, "kept": kept, "other": other}).fetchone():
            continue      # what was left of the other person's drop after one eye was stopped: never this patient's
        whose = m["stopped_encounter"] and conn.execute("SELECT patient_id FROM encounters WHERE encounter_id = %s", (m["stopped_encounter"],)).fetchone()["patient_id"]
        if whose == m["patient_id"] and not (m["n"] and not m["encounter_id"]):
            continue      # by the note about this patient
        why = f"Medicine {med_list.label(m)} was stopped on {_on(conn, m['stopped_at'])} (\u201c{m['stopped_reason'] or 'no reason given'}\u201d)"
        if whose and whose != m["patient_id"]:
            clinical.append(f"{why} at a visit of the other person: {_goes_on(conn, m, whose, user, where[m['patient_id']])}")
        else:
            clinical.append(f"{why} on {where[m['patient_id']]}: ask both patients whether they still take it.")
    for t in since("treatments", "treatment_id", "encounter_id IS NULL AND removed_at IS NULL"):
        clinical.append(f"Treatment {t['name']}{_eye(t)} of {_day(t['done_on'])}: stands on {{kept}}.")
    for t in since("iop_targets", "target_id"):
        clinical.append(f"Target pressure {t['eye']} {t['mmhg'] or 'taken away'}, set on {_on(conn, t['set_at'])}: stands on {{kept}}. Ask the physician.")
    for x in since("patient_calls", "call_id"):
        clinical.append(f"Phone call of {_on(conn, x['taken_at'])} (\u201c{x['said']}\u201d): stands on {{kept}}.")
        desk.append(clinical[-1])
    for x in next_time.separated(conn, (kept, other), at):
        clinical.append(f"Note for the next visit (\u201c{x['words']}\u201d) was ticked off or put off while the charts were one: it stands on {where[x['patient_id']]} again.")
    for x in conn.execute("SELECT * FROM next_time_notes WHERE encounter_id = ANY(%s) AND end_kind IS DISTINCT FROM 'taken back' ORDER BY written_at", ([v["encounter_id"] for v in doubtful],)).fetchall():
        clinical.append(f"Note for the next visit, said on {_on(conn, x['written_at'])} (\u201c{x['words']}\u201d): stands on {where[x['patient_id']]}. An allergy or a disease in it may be either patient's: ask both.")
    for s in since("imaging_studies", "study_id", "encounter_id IS NULL"):
        clinical.append(f"Images ({s['kind']}{_eye(s)}) filed on {_on(conn, s['created_at'])}: stand on {{kept}}.")
    for v in doubtful:
        line = (f"The visit of {_day(v['date_of_service'])}, with all that was written at it: stands on {where[v['patient_id']]}"
                + (", because the booking was that patient's. Was it that patient who came?" if v["patient_id"] == other else "."))
        clinical.append(line)
        desk.append(line)
    # the day of an appointment is the clinic's, as is every date here
    for a in since("appointments", "appointment_id", "encounter_id IS NULL AND status = 'scheduled'"):
        desk.append(f"Appointment on {_on(conn, a['starts_at'])}{f' ({a['reason']})' if a['reason'] else ''}: stands on {{kept}}.")
    for r in since("recalls", "recall_id", "encounter_id IS NULL AND status IN ('due', 'scheduled') AND created_at < now()"):
        desk.append(f"Follow-up due on {_day(r['due_on'])}: stands on {{kept}}.")
    for r in found("recalls", "recall_id", "status = 'closed' AND done_at > %(at)s AND NOT EXISTS (SELECT 1 FROM recalls k WHERE k.patient_id = x.patient_id AND k.status IN ('due', 'scheduled') AND k.due_on = x.due_on)"):
        conn.execute("INSERT INTO recalls (clinic_id, patient_id, encounter_id, due_on, reason) SELECT clinic_id, patient_id, (SELECT e.encounter_id FROM encounters e WHERE e.encounter_id = r.encounter_id AND e.patient_id = r.patient_id), due_on, reason "
                     "FROM recalls r WHERE recall_id = %s", (r["recall_id"],))
        desk.append(f"Follow-up due on {_day(r['due_on'])} was closed on {_on(conn, r['done_at'])} (\u201c{r['closed_reason']}\u201d): it is due again on {where[r['patient_id']]}.")
    for y in since("patient_payments", "payment_id"):
        desk.append(f"{y['kind'].capitalize()} of ${abs(y['amount'])} ({y['method']}) on {_on(conn, y['taken_at'])}: stands on {{kept}}. If it belongs to {{other}}, take it back on {{kept}} and enter it on {{other}}.")
    for x in since("prior_auths", "auth_id"):
        desk.append(f"Prior authorization for {x['cpt_code']}{_eye(x)} ({x['status']}{f', number {x['auth_number']}' if x['auth_number'] else ''}): stands on {{kept}}.")
    was = {**j["kept_details"], **{k: v[1] for k, v in j["filled"].items()}}
    words = lambda v: f"{v['first_name']} {v['last_name']}, born {v['dob']} (the patient is their {v['relation']})" if isinstance(v, dict) else v or "nothing"      # noqa: E731
    for k in ("first_name", "last_name", "dob", *(k for g in GROUPS for k in g)):
        if (was.get(k) or None) != (str(before[k]) if k == "dob" else before[k] or None):
            desk.append(f"{'Birthday' if k == 'dob' else k.replace('_', ' ').capitalize()} was changed from \u201c{words(was.get(k))}\u201d to \u201c{words(before[k])}\u201d: "
                        + ("taken off {kept} again, with everything of its kind that had come from {other}. Ask whose it is." if k in j["filled"] else "it stands on {kept}."))
    return clinical, desk


def _goes_on(conn, m: dict, whose, user, here: str) -> str:
    """A medicine that the other person's visit stopped is taken on: back on the list as it was, its prescription still to be called in where nobody had done that; unless a later note about
    this patient speaks of the drug. Returns what is to be said about it."""
    # stopped for one eye: what was written for the other eye stands on the other person's list. It was not prescribed there (that is told again in _signed_again)
    for r in conn.execute("SELECT med_id FROM medications WHERE patient_id = %s AND encounter_id = %s AND status = 'active' AND (name, sig) IS NOT DISTINCT FROM (%s, %s) AND %s = 'OU' AND eye IN ('OD', 'OS') "
                          "AND %s LIKE 'stopped for the %%'", (whose, m["stopped_encounter"], m["name"], m["sig"], m["eye"], m["stopped_reason"])).fetchall():
        med_list.stop(conn, user, r["med_id"], "it was another person's: two charts had been joined by mistake", mistake=True)
    own = conn.execute("SELECT e.date_of_service, n.content FROM notes n JOIN encounters e USING (encounter_id, clinic_id) WHERE e.patient_id = %s AND n.kind = 'signed' AND n.created_at > %s ORDER BY n.created_at DESC",
                       (m["patient_id"], m["stopped_at"])).fetchall()
    drug = med_list.drugs(m["name"])
    for n in own:
        now = [f"{x['name']} {x['eye']} {x['sig'] or ''}".strip() for x in n["content"]["medications"] if med_list.drugs(x["name"]) & drug]
        if now:
            return f"since then their own visit of {_day(n['date_of_service'])} has prescribed {', '.join(now)}, so it is not put back on {here}."
    said = [f"{_day(n['date_of_service'])}: \u201c{' '.join(s)}\u201d" for n in own if (s := [x for x in letters._sentences(n["content"]["findings"].get("plan_text") or "") if med_list.drugs(x) & drug])]
    if not conn.execute("SELECT 1 FROM medications WHERE patient_id = %s AND status = 'active' AND (lower(name), eye, lower(sig)) IS NOT DISTINCT FROM (lower(%s), %s, lower(%s))", (m["patient_id"], m["name"], m["eye"], m["sig"])).fetchone():
        new = conn.execute("INSERT INTO medications (clinic_id, patient_id, encounter_id, name, eye, sig, erx_status, source) VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s) RETURNING med_id",
                           (m["patient_id"], m["encounter_id"], m["name"], m["eye"], m["sig"], m["erx_status"], m["source"])).fetchone()["med_id"]
        med_list.wanted_again(conn, m["med_id"], new)      # calls.separated then says so to the desk and the technician
    if said:
        return f"it is on {here} again, but their own later note speaks of it ({'; '.join(said)}): ask the physician whether it goes on."
    if m["source"] != "signed visit" and not conn.execute("SELECT 1 FROM tasks WHERE refill_of = %s AND status = 'done'", (m["med_id"],)).fetchone():      # nor a refill by phone that was cancelled at the pharmacy since
        return f"it is on {here} again."
    wanted = conn.execute("UPDATE tasks SET status = 'open', done_at = NULL, done_by = NULL, resolution = NULL, detail = concat_ws(E'\n', detail, concat(current_date, ' WANTED AFTER ALL: it was stopped for another person, whose chart had been joined with this one by mistake.')) "
                          "WHERE patient_id = %s AND encounter_id = %s AND kind = 'rx' AND title = ANY(%s) AND (status = 'open' OR status = 'cancelled' AND done_at = %s AND resolution LIKE 'not needed any more: %%') RETURNING 1",
                          (m["patient_id"], m["encounter_id"], [med_list.rx_title(m), med_list.rx_title(m, failed=True)], m["stopped_at"])).fetchone()
    return f"it is on {here} again." if wanted else f"it is on {here} again. If the pharmacy was told to stop it, tell them that it goes on."


def _refills_again(conn, j: dict, user) -> list[str]:
    """A refill ordered at a visit while the charts were joined may have been written onto one that was open already ("ordered again"): the other person's, or one ordered on the phone that calls.separated
    has just taken back. Then it has no task of its own, and nobody would call it in."""
    out = []
    for e in conn.execute("SELECT e.*, n.content, n.created_at > %s AS joined FROM notes n JOIN encounters e USING (encounter_id, clinic_id) WHERE e.patient_id IN (%s, %s) AND n.kind = 'signed' AND n.created_at > %s::timestamptz - interval '90 days' "
                          "ORDER BY n.created_at", (j["joined_at"], j["kept"], j["other"], j["joined_at"])).fetchall():
        pid, eid, c, who = e["patient_id"], e["encounter_id"], e["content"], conn.execute("SELECT full_name FROM users WHERE user_id = %s", (e["provider_id"],)).fetchone()["full_name"]
        here = "{kept}" if pid == j["kept"] else "{other}"
        for m in (m for m in c["medications"] if m.get("refill")):
            title, line = med_list.refill_title(m), f"Refill of {med_list.label(m)}, ordered at the visit of {_day(e['date_of_service'])}: "
            onto = conn.execute("SELECT patient_id, refill_off, refill_off = %s AND done_at = now() AS just FROM tasks WHERE patient_id IN (%s, %s) AND kind = 'rx' AND title = %s AND strpos(detail, %s) > 0 ORDER BY created_at DESC LIMIT 1",
                                (JOINED, j["kept"], j["other"], title, f"Ordered again by {who} at the visit of {e['date_of_service']:%b %-d, %Y}: ")).fetchone()
            if not onto or not e["joined"] and not onto["just"] or onto["patient_id"] == pid and not onto["refill_off"] or conn.execute("SELECT 1 FROM tasks WHERE encounter_id = %s AND kind = 'rx' AND call_id IS NULL AND title = %s", (eid, title)).fetchone():
                continue
            row = next((r for r in conn.execute("SELECT * FROM medications WHERE patient_id = %s AND status = 'active'", (pid,)).fetchall() if med_list.refill_title(r) == title), None)
            if not row or onto["refill_off"] and onto["refill_off"] != JOINED:
                out.append(line + (f"that medicine is not on {here}" if not row else f"it has ended since ({onto['refill_off']})") + ", so nothing is called in. Ask the physician.")
                continue
            d = _latest_draft(conn, e)
            words = same_again.words_for_refills(deid.mask(d["transcript"], *deid.names_then(conn, pid, d["created_at"], eid)), SimpleNamespace(plan_text=c["findings"].get("plan_text")))
            med_list.refill(conn, user, e, who, [row], words, {}, lambda x: _send_rx(user, x), lambda kind, title, eye, role, detail: _task(conn, pid, eid, kind, title, eye, role, detail=detail))      # noqa: B023
            out.append(line + f"a task of {here} now.")
    return out


JOINED = "two charts had been joined by mistake"      # tasks.refill_off, as calls.separated writes it


def _signed_again(conn, j: dict, user) -> list[str]:
    """Each note signed while the charts were joined, oldest first, told once more to the lists of ITS patient, as /sign does: what is there already (written then, or since) stays as it is."""
    notes = conn.execute("SELECT e.*, n.content, n.created_at AS noted FROM notes n JOIN encounters e USING (encounter_id, clinic_id) WHERE e.patient_id IN (%s, %s) AND n.kind = 'signed' AND n.created_at > %s "
                         "ORDER BY n.created_at", (j["kept"], j["other"], j["joined_at"])).fetchall()
    out, now = [], conn.execute("SELECT now() AS t").fetchone()["t"]
    for i, e in enumerate(notes):
        pid, eid, c, on = e["patient_id"], e["encounter_id"], e["content"], _day(e["date_of_service"])
        here = "{kept}" if pid == j["kept"] else "{other}"
        later = {x["encounter_id"] for x in notes[i + 1:]}
        of = lambda tab: conn.execute(f"SELECT * FROM {tab} WHERE patient_id = %s ORDER BY recorded_at", (pid,)).fetchall()      # noqa: E731, B023
        since = lambda r: e["noted"] < r["recorded_at"] < now       # noqa: E731, B023 (written after this note, and not just now by the separation: the note says nothing about it)
        for d in c["billing"]["icd10_codes"]:
            rows = of("problems")
            add, old = problem_list.step([p for p in rows if p["status"] == "active" and (p["encounter_id"] != eid or p["recorded_at"] < j["joined_at"])], d["code"], d["eye"])
            new = next((p for p in rows if p["encounter_id"] == eid and (p["code"], p["eye"]) == (d["code"], d["eye"])), None)
            if not add or new and new["status"] != "active":
                continue
            if not new:
                new = conn.execute("INSERT INTO problems (clinic_id, patient_id, encounter_id, code, description, eye, source) VALUES (current_clinic(), %s, %s, %s, %s, %s, 'signed visit') RETURNING *",
                                   (pid, eid, d["code"], d["description"], d["eye"])).fetchone()
                out.append(f"Problem {d['description']}{_eye(d)}, signed at the visit of {on}: now on {here} too.")
            conn.execute("UPDATE problems SET status = 'replaced', ended_at = now(), ended_by = %s, ended_reason = %s, replaced_by = %s WHERE problem_id = ANY(%s) AND status = 'active'",
                         (user["sub"], f"signed as {d['code']} on {e['date_of_service']}", new["problem_id"], [p["problem_id"] for p in old if p["encounter_id"] not in later and not since(p)]))
        # medicines: what the note changed or stopped on the list, by the words of the line, then what it prescribed
        rows, said = of("medications"), c.get("medication_list") or {}
        mine, own = [m for m in rows if m["encounter_id"] == eid], [m for m in rows if m["status"] == "active" and m["encounter_id"] != eid and m["encounter_id"] not in later and not since(m)]
        same = lambda a, b: a.lower().split() == b.lower().split()      # noqa: E731
        for word, was in [("changed", x["from"]) for x in said.get("changed", [])] + [("stopped", x["was"]) for x in said.get("stopped", [])]:
            if not any(same(med_list.label(m), was) for m in rows if m in own or m["stopped_encounter"] == eid):       # it was the other person's line, in other words than this patient's
                out += [f"The visit of {on} {word} {was}. On {here} stands {med_list.label(m)}: ask whether that is meant." for m in own if med_list.drugs(m["name"]) & med_list.drugs(was)]
        for x in said.get("changed", []):
            for m in (m for m in own if same(med_list.label(m), x["from"])):
                med_list.stop(conn, user, m["med_id"], "directions changed at a signed visit", eid, next((n["med_id"] for n in mine if med_list.label(n) == x["to"]), None), instead=x["to"])
                out.append(f"Medicine {x['from']} was changed to {x['to']} at the visit of {on}: changed on {here} too.")
        stopped = [(m, x["eye"]) for x in said.get("stopped", []) for m in own if same(med_list.label(m), x["was"])]
        out += [f"Medicine {med_list.label(m)} was stopped at the visit of {on}: stopped on {here} too." for m, _ in stopped]
        meds = [SimpleNamespace(**m) for m in c["medications"] if not m.get("refill")]
        # a refill is no prescription: it stands for a line of the list, which may have been the other person's
        for t in conn.execute("SELECT t.* FROM tasks t WHERE t.encounter_id = %s AND t.kind = 'rx' AND t.call_id IS NULL AND starts_with(t.title, 'Refill') AND t.refill_off IS NULL AND t.status IN ('open', 'done') "
                              "AND NOT EXISTS (SELECT 1 FROM medications m WHERE m.med_id = t.refill_of AND m.patient_id = t.patient_id) FOR UPDATE", (eid,)).fetchall():
            line = med_list.refilled(t)
            if mine_ := next((r for r in rows if r["status"] == "active" and same(med_list.label(r), line)), None):
                conn.execute("UPDATE tasks SET refill_of = %s WHERE task_id = %s", (mine_["med_id"], t["task_id"]))
                continue
            med_list.refills_over(conn, user, [t], "two charts had been joined by mistake", "two charts had been joined by mistake")
            out.append(f"Refill of {line}, ordered at the visit of {on}: that medicine is not on {here}, so the refill was taken back. Ask the physician.")
        there = lambda m: any(med_list.drugs(r["name"]) & med_list.drugs(m.name) and r["eye"] == m.eye and (r["encounter_id"] in later or r["encounter_id"] == eid and (r["sig"] or "") == (m.sig or "")) for r in rows)      # noqa: E731, B023
        off = {m["med_id"] for m, _ in stopped}
        plan = med_list.changes([m for m in conn.execute("SELECT * FROM medications WHERE patient_id = %s AND status = 'active'", (pid,)).fetchall() if m["med_id"] not in off], [m for m in meds if not there(m)])
        out += [f"Medicine {med_list.label(x['line'])}, prescribed at the visit of {on}: now on {here} too." for x in plan]
        tell = lambda kind, title, eye, role, detail: _task(conn, pid, eid, kind, title, eye, role, detail=detail)      # noqa: E731, B023
        med_list.apply(conn, user, pid, eid, plan, stopped, lambda line: _send_rx(user, line), tell)
        # orders and referrals: "ordered again" may stand on a task of the other person
        for o in c["orders"]:
            kind = "referral" if o["kind"] == "referral" else "order"
            if kind == "order" and (c.get("letters") or c.get("letters_off")) and letters.only_a_letter(o["title"]) or c.get("papers") is not None and paper_words.only_a_paper(o["title"]) or conn.execute(
                    "SELECT 1 FROM tasks WHERE patient_id = %s AND kind = %s AND eye IS NOT DISTINCT FROM %s AND rtrim(lower(title), ' .') = rtrim(lower(%s), ' .') "
                    "AND (encounter_id = %s OR status = 'open' OR status = 'done' AND done_at > %s)", (pid, kind, o["eye"], o["title"][:300], eid, e["noted"])).fetchone():
                continue
            soon = order_due(o["title"], c["findings"].get("plan_text"), e["date_of_service"])
            _task(conn, pid, eid, kind, o["title"], o["eye"], "frontdesk" if kind == "referral" else "technician", due=soon, urgent=soon is not None)
            out.append(f"{kind.capitalize()} \u201c{o['title']}\u201d of the visit of {on}: open on {here} too.")
        for title, words, ask in said_risks.reminders(*said_risks.not_on_chart(chart_lists(conn, pid, True), told_mod.said(_latest_draft(conn, e)["transcript"], c.get("told")))):
            if not conn.execute("SELECT 1 FROM tasks WHERE patient_id = %s AND title = %s AND (status = 'open' OR encounter_id = %s)", (pid, title, eid)).fetchone():
                _task(conn, pid, eid, "clinical", title, None, "technician", detail=f"Said at the visit: \u201c{words}\u201d Ask the patient and {ask}; close with what was found.")
                out.append(f"{title} (visit of {on}): a task for {here}.")
    return out


def _sent_out(conn, j: dict) -> list[str]:
    """Claims and letters that left while the charts were joined, with the other person's insurer or doctor; and letters that have not gone yet, addressed to the other one's doctor."""
    both, out = (j["kept"], j["other"]), []
    for c in conn.execute("SELECT b.claim_id, b.encounter_id, b.payer_id, b.member_id, e.patient_id, e.date_of_service, payer_key(b.payer_id) AS payer, payer_key(b.member_id) AS member, payer_key(w.d ->> 'insurance_payer_id') AS own_payer, "
                          "payer_key(w.d ->> 'insurance_member_id') AS own_member, b.plan_holder AS holder, nullif(w.d -> 'insurance_holder', 'null') AS own_holder FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p ON p.patient_id = e.patient_id "
                          "CROSS JOIN LATERAL (SELECT CASE WHEN e.patient_id = %s THEN %s::jsonb ELSE %s::jsonb END AS d) w "
                          "WHERE e.patient_id IN (%s, %s) AND b.superseded_at IS NULL AND greatest(b.submitted_at, b.last_attempt_at) > %s AND payer_key(b.payer_id) IS NOT NULL "
                          "AND b.clearinghouse_status IN ('submitted', 'accepted', 'rejected', 'error', 'paid', 'denied') "
                          "AND (payer_key(b.payer_id), payer_key(b.member_id), b.plan_holder) IS DISTINCT FROM (payer_key(p.insurance_payer_id), payer_key(p.insurance_member_id), p.insurance_holder) ORDER BY e.date_of_service",
                          (j["kept"], json.dumps(j["kept_details"], default=str), json.dumps(j["details"], default=str), *both, j["joined_at"])).fetchall():
        if (c["payer"], c["member"], c["holder"]) == (c["own_payer"], c["own_member"], c["own_holder"]):       # the insurance this patient had when the charts were joined: it has only changed since
            continue
        line = f"The claim for the visit of {_day(c['date_of_service'])} went to {' '.join(v for v in (c['payer_id'], c['member_id']) if v)} while two charts were joined by mistake"
        _task(conn, c["patient_id"], c["encounter_id"], "claim-rejected", "This claim went to another person's insurance", None, "biller", detail=f"{line}. This patient's chart does not name exactly this plan. Correct the claim on the Claims page.")
        out.append(f"{line}: the biller is asked to correct it.")
    for c in conn.execute("SELECT s.encounter_id, s.payer_id, s.member_id, s.plan_holder, e.patient_id, e.date_of_service, to_jsonb(p) AS now FROM second_claims s JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p USING (patient_id) "
                          "WHERE e.patient_id IN (%s, %s) AND greatest(s.created_at, s.sent_at, s.posted_at) > %s AND (s.sent_at IS NOT NULL OR s.status = 'submitting') ORDER BY e.date_of_service", (*both, j["joined_at"])).fetchall():      # not sent yet: the worker looks at the chart
        then = {**dict.fromkeys(insured.FIELDS), **(j["kept_details"] if c["patient_id"] == j["kept"] else j["details"])}
        if any((p["payer"], insured.key(p["member"]), p["holder"]) == (c["payer_id"], insured.key(c["member_id"]), c["plan_holder"]) for p in insured.plans(c["now"]) + insured.plans(then)):
            continue
        line = f"The claim to the second insurer for the visit of {_day(c['date_of_service'])} went to {' '.join(v for v in (c['payer_id'], c['member_id']) if v)} while two charts were joined by mistake"
        _task(conn, c["patient_id"], c["encounter_id"], "claim-rejected", "This claim went to another person's insurance", None, "biller", detail=f"{line}. This patient's chart does not name exactly this plan. Ask {c['payer_id']} to take it back.")
        out.append(f"{line}: the biller is asked to have it taken back.")
    for g in conn.execute("SELECT l.*, e.date_of_service, t.status AS task_status, p.primary_care_name, p.referring_name FROM letters l JOIN tasks t USING (task_id) JOIN encounters e ON e.encounter_id = l.encounter_id "
                          "JOIN patients p ON p.patient_id = l.patient_id WHERE l.patient_id IN (%s, %s) AND l.recipient IN ('primary care', 'referring') AND l.named IS NULL AND greatest(l.created_at, l.sent_at) > %s", (*both, j["joined_at"])).fetchall():
        own = g["primary_care_name"] if g["recipient"] == "primary care" else g["referring_name"]
        if not g["to_name"] or own and (own == g["to_name"] or letters.same_doctor(own, g["to_name"])):
            continue
        if g["sent_at"]:
            line = f"The letter about the visit of {_day(g['date_of_service'])} went to {g['to_name']}, who may be the other person's doctor"
            _task(conn, g["patient_id"], g["encounter_id"], "system", "A letter may have gone to another person's doctor", None, "admin", detail=f"{line}: two charts were joined by mistake. Decide who has to be told.")
            out.append(f"{line}: the administrator is told.")
        elif g["task_status"] == "open":
            conn.execute("UPDATE letters SET to_name = %s, to_contact = NULL WHERE letter_id = %s", (own, g["letter_id"]))
            conn.execute("UPDATE tasks SET title = %s, detail = concat_ws(E'\\n', detail, %s::text) WHERE task_id = %s",
                         (f"Letter to {g['label']}" + (f": {own}" if own else ""), "It named another person's doctor while two charts were joined by mistake." + ("" if own else " No name on file: ask the patient or the physician."), g["task_id"]))
    for g in conn.execute("SELECT p.patient_id, p.encounter_id, p.drug, p.given_at::date AS on FROM papers p WHERE p.patient_id IN (%s, %s) AND p.kind = 'insurer' AND p.given_at > %s ORDER BY p.given_at", (*both, j["joined_at"])).fetchall():
        line = f"The facts for the insurer about {g['drug']}, given out on {_day(g['on'])}, may hold the other person's record"
        _task(conn, g["patient_id"], g["encounter_id"], "system", "An insurer may have got another person's record", None, "admin", detail=f"{line}: two charts were joined by mistake. Decide who has to be told, and ask for the sheet back.")
        out.append(f"{line}: the administrator is told.")
    for g in conn.execute("SELECT x.patient_id, x.encounter_id, x.whom, x.given_at::date AS on, x.content ->> 'patient' AS who FROM papers x JOIN patients p USING (patient_id, clinic_id) WHERE x.patient_id IN (%s, %s) AND x.kind = 'work' "
                          "AND x.given_at > %s AND x.content ->> 'patient' <> concat(p.first_name, ' ', p.last_name) ORDER BY x.given_at", (*both, j["joined_at"])).fetchall():
        line = f"The note for {g['whom']}, given out on {_day(g['on'])}, says that {g['who']} was here. It was the other person's visit"      # papers.look writes the one with the right name
        _task(conn, g["patient_id"], g["encounter_id"], "system", f"A note for {g['whom']} names the wrong person", None, "admin", detail=f"{line}: two charts were joined by mistake. Decide who has to be told, and ask for the note back.")
        out.append(f"{line}: the administrator is told.")
    for c in conn.execute("SELECT patient_id, coalesce(given_to, asked_name, 'the patient') AS who, coalesce(given_at, made_at)::date AS on FROM record_copies WHERE patient_id IN (%s, %s) AND made_at > %s ORDER BY made_at", (*both, j["joined_at"])).fetchall():
        line = f"A copy of the whole record, made for {c['who']} on {_day(c['on'])}, holds both persons' records"
        _task(conn, c["patient_id"], None, "system", "A copy of the record holds another person's record too", None, "admin", detail=f"{line}: two charts were joined by mistake. Get it back if you can, and decide who has to be told.")
        out.append(f"{line}: the administrator is told.")
    for s in conn.execute("SELECT patient_id, amount, content ->> 'patient' AS who, printed_at::date AS on FROM patient_statements WHERE patient_id IN (%s, %s) AND printed_at > %s ORDER BY printed_at", (*both, j["joined_at"])).fetchall():
        line = f"The statement of {_day(s['on'])} for {s['who']} (${s['amount']}) may name visits and payments of both persons"
        _task(conn, s["patient_id"], None, "system", "A statement may name another person's visits", None, "admin", detail=f"{line}: two charts were joined by mistake. Get it back if you can, and decide who has to be told. Under Balances a new one is ready if it asked for too much.")
        out.append(f"{line}: the administrator is told.")
    return out
