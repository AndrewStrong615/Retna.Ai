"""PR 72 final round: imaging documentation can never be blank. Interpretations, no-image resolution reasons and
removal reasons are trimmed (Unicode whitespace and zero-width characters at the ends) before their lengths are
checked, the trimmed text is what is stored, and the database refuses blank or untrimmed text written directly.
Real PostgreSQL; synthetic files and patients only. Written first: the blank cases were accepted on 4d12eb5."""
import psycopg
import pytest

from tests.test_imaging import ada, h, owner, store, study  # noqa: F401
from tests.test_imaging_reads import get, one_image_study, resolve, save, stored
from tests.test_imaging_review2 import sign_api
from tests.test_imaging_safety import Tx, visit
from tests.test_phase1 import env, pytestmark  # noqa: F401

BLANK = {
    "empty": "",
    "spaces": "     ",
    "tabs": "\t\t\t",
    "newlines": "\n\r\n\n",
    "unicode spaces": "  　  ",          # no-break, em, ideographic, thin, narrow no-break
    "line/paragraph separators": "  \u0085",
    "zero-width": "​﻿⁠",
    "mixed": " \t \n​　 ",
}


def nothing_recorded(env, c, h, sid, before):
    """A refused save leaves the study exactly as it was: no review event, same status, same outstanding review."""
    s = get(c, h, sid)
    assert (s["read_status"], s["interpretation"], s["no_images_reason"], s["read_revision"], s["status"]) == before
    assert owner(env, "SELECT count(*) FROM imaging_reads WHERE study_id = %s", (sid,))[0][0] == (
        0 if before[3] is None else owner(env, "SELECT count(DISTINCT image_revision) FROM imaging_reads "
                                                "WHERE study_id = %s", (sid,))[0][0])


def snapshot(c, h, sid):
    s = get(c, h, sid)
    return s["read_status"], s["interpretation"], s["no_images_reason"], s["read_revision"], s["status"]


# ---------- interpretations ----------

@pytest.mark.parametrize("name", list(BLANK))
def test_blank_interpretation_is_refused(env, h, ada, name):
    c = env["client"]
    sid, _ = one_image_study(c, h, ada, 700 + list(BLANK).index(name))
    before = snapshot(c, h, sid)
    r = save(c, h, sid, BLANK[name], get(c, h, sid)["image_revision"])
    assert r.status_code == 422, r.text
    assert "interpretation" in r.text and "whitespace" in r.text                   # says what is wrong
    nothing_recorded(env, c, h, sid, before)
    assert get(c, h, sid)["reads"] == []


def test_interpretation_is_stored_trimmed_with_inner_text_kept(env, h, ada):
    c = env["client"]
    sid, _ = one_image_study(c, h, ada, 720)
    text = "OD: cup-to-disc 0.4, flat macula.\n\nOS: drusen  (small, few); no haemorrhage.\nΔ vs 2025: none — stable."
    r = save(c, h, sid, " \n\t  " + text + "  　\n​", get(c, h, sid)["image_revision"])
    assert r.status_code == 200, r.text
    s = get(c, h, sid)
    assert s["interpretation"] == text and s["reads"][0]["interpretation"] == text   # inner spaces + lines kept
    assert s["read_status"] == "current"


def test_short_legitimate_interpretations_still_accepted(env, h, ada):
    c = env["client"]
    for seed, text in ((721, "N"), (722, "Normal"), (723, "正常"), (724, "सामान्य")):   # previously accepted text
        sid, _ = one_image_study(c, h, ada, seed)
        r = save(c, h, sid, text, get(c, h, sid)["image_revision"])
        assert r.status_code == 200 and get(c, h, sid)["interpretation"] == text, r.text


def test_interpretation_length_limit_kept(env, h, ada):
    c = env["client"]
    sid, _ = one_image_study(c, h, ada, 725)
    rev = get(c, h, sid)["image_revision"]
    assert save(c, h, sid, "x" * 2001, rev).status_code == 422
    assert save(c, h, sid, "   " + "x" * 2000 + "   ", rev).status_code == 200     # the limit counts the text kept


def test_blank_reread_does_not_clear_an_outdated_read_or_allow_signing(env, h, ada):
    c = env["client"]
    eid, _, _ = visit(env, c, h, ada)
    sid, iid = one_image_study(c, h, ada, 726, encounter_id=eid)
    assert save(c, h, sid, "Normal fundus", get(c, h, sid)["image_revision"]).status_code == 200
    stored(c, h, sid, 727)                                                         # read goes out of date
    before = snapshot(c, h, sid)
    assert before[0] == "outdated"
    for text in BLANK.values():
        assert save(c, h, sid, text, get(c, h, sid)["image_revision"]).status_code == 422
    nothing_recorded(env, c, h, sid, before)
    assert sign_api(c, h, eid).status_code == 409                                  # still blocked


# ---------- no-image resolution reasons ----------

def removed_after_read(env, c, h, ada, seed):
    eid, _, _ = visit(env, c, h, ada)
    sid, iid = one_image_study(c, h, ada, seed, encounter_id=eid)
    assert save(c, h, sid, "Normal fundus", get(c, h, sid)["image_revision"]).status_code == 200
    assert c.post(f"/imaging/instances/{iid}/remove", headers=h["provider"], json={"reason": "wrong patient"}
                  ).status_code == 200
    return eid, sid


def test_blank_or_short_resolution_reason_is_refused(env, h, ada):
    c = env["client"]
    eid, sid = removed_after_read(env, c, h, ada, 730)
    before = snapshot(c, h, sid)
    assert before[0] == "outdated"
    rev = get(c, h, sid)["image_revision"]
    for reason in [*BLANK.values(), "abcd", "  abcd  ", " ab　\n", "\tx\t\t\t\t"]:
        r = resolve(c, h, sid, reason, rev)
        assert r.status_code == 422, (reason, r.text)
        assert "reason" in r.text
    nothing_recorded(env, c, h, sid, before)
    assert sign_api(c, h, eid).status_code == 409                                  # still blocked
    reason = "Filed to the wrong patient;\nno image of this study remains."
    r = resolve(c, h, sid, "\n  " + reason + "  ", rev)
    assert r.status_code == 200, r.text
    s = get(c, h, sid)
    assert s["no_images_reason"] == reason and s["reads"][-1]["reason"] == reason   # stored trimmed
    assert sign_api(c, h, eid).status_code == 200


def test_five_meaningful_characters_suffice(env, h, ada):
    c = env["client"]
    _, sid = removed_after_read(env, c, h, ada, 731)
    assert resolve(c, h, sid, "  dup.  ", get(c, h, sid)["image_revision"]).status_code == 422   # 4 after trimming
    assert resolve(c, h, sid, "  dupl.  ", get(c, h, sid)["image_revision"]).status_code == 200


# ---------- removal reasons (same rule, existing minimum of 3) ----------

def test_blank_removal_reason_is_refused_and_stored_trimmed(env, h, ada):
    c = env["client"]
    sid, iid = one_image_study(c, h, ada, 740)
    for reason in [*BLANK.values(), " ab ", "　a　"]:
        r = c.post(f"/imaging/instances/{iid}/remove", headers=h["provider"], json={"reason": reason})
        assert r.status_code == 422, (reason, r.text)
    assert get(c, h, sid)["instances"][0]["status"] == "stored"                      # nothing changed
    r = c.post(f"/imaging/instances/{iid}/remove", headers=h["provider"], json={"reason": "\t wrong eye \n"})
    assert r.status_code == 200, r.text
    assert get(c, h, sid)["instances"][0]["removed_reason"] == "wrong eye"


# ---------- the database refuses blank text written around the API ----------

def test_database_refuses_blank_documentation(env, h, ada):
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid, iid = one_image_study(c, h, ada, 750, encounter_id=eid)
    read_sql = ("UPDATE imaging_studies SET interpretation = %s, reviewed_by = %s, reviewed_at = now(), "
                "read_revision = image_revision WHERE study_id = %s")
    for text in [*BLANK.values(), "  Normal", "Normal\n", " Normal"]:        # blank, or stored untrimmed
        t = Tx(clinic, prov).run((read_sql, (text, prov, sid)))
        assert isinstance(t.finish().error, psycopg.errors.CheckViolation), repr(text)
    assert get(c, h, sid)["reads"] == [] and get(c, h, sid)["read_status"] == "none"
    assert Tx(clinic, prov).run((read_sql, ("Normal", prov, sid))).finish().error is None   # trimmed text: fine
    # removal reason: blank or untrimmed refused in the database too
    rm_sql = ("UPDATE imaging_instances SET status = 'deleted', removed_reason = %s, removed_by = %s, "
              "removed_at = now(), updated_at = now() WHERE instance_id = %s")
    for reason in [*BLANK.values(), " wrong", "wrong\t"]:
        t = Tx(clinic, prov).run((rm_sql, (reason, prov, iid)))
        assert isinstance(t.finish().error, psycopg.errors.CheckViolation), repr(reason)
    assert Tx(clinic, prov).run((rm_sql, ("wrong patient", prov, iid))).finish().error is None
    # no-image resolution: blank, short-after-trim or untrimmed reason refused in the database
    res_sql = ("UPDATE imaging_studies SET interpretation = NULL, no_images_reason = %s, reviewed_by = %s, "
               "reviewed_at = now(), read_revision = image_revision WHERE study_id = %s")
    for reason in [*BLANK.values(), "     abcd", "abcd　　", " valid reason"]:
        t = Tx(clinic, prov).run((res_sql, (reason, prov, sid)))
        assert isinstance(t.finish().error, psycopg.errors.CheckViolation), repr(reason)
    assert get(c, h, sid)["read_status"] == "outdated"
    assert sign_api(c, h, eid).status_code == 409
    # review history cannot be written directly at all (only the trigger writes it)
    t = Tx(clinic, prov).run(("INSERT INTO imaging_reads (clinic_id, study_id, kind, interpretation, image_revision, "
                              "reviewed_by, reviewed_at) VALUES (%s, %s, 'read', '   ', 99, %s, now())",
                              (clinic, sid, prov)))
    assert isinstance(t.finish().error, (psycopg.errors.InsufficientPrivilege, psycopg.errors.CheckViolation))


def test_api_and_database_trim_the_same_characters(env):
    """The API (textcheck.EDGE) and the database (imaging_text_ok) must agree on every character, so text the API
    accepts is never refused by the database and blank text never passes either."""
    from app.textcheck import EDGE, trim
    for ch in EDGE:
        assert trim("a" + ch) == "a" and trim(ch + "a" + ch + "a") == "a" + ch + "a"
        ok = owner(env, "SELECT imaging_text_ok(%s, 1, 10), imaging_text_ok(%s, 1, 10), imaging_text_ok(%s, 1, 10)",
                   ("a" + ch, ch + "a", "a" + ch + "a"))[0]
        assert ok == (False, False, True), hex(ord(ch))                    # at an end refused, inside kept
    for ch in "‍‌.-":                                            # meaningful joiners / punctuation: kept
        assert trim(ch) == ch and owner(env, "SELECT imaging_text_ok(%s, 1, 10)", (ch,))[0][0] is True
