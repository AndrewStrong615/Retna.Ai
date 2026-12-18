"""Consent, visible recording status, pause/resume/stop, discard and withdrawal."""
import pytest

from app.ambient.contracts import Segment
from app.ambient.privacy import ConsentError
from app.ambient.session import AmbientSession


def seg(i, text="Right macula has drusen.", t=0):
    return Segment(id=i, speaker="physician", text=text, start_ms=t, end_ms=t + 1000)


def test_nothing_is_accepted_before_consent():
    s = AmbientSession("synthetic-c1")
    assert s.status()["recording"] is False and s.status()["state"] == "awaiting_consent"
    with pytest.raises(ConsentError):
        s.ingest([seg("1")])
    with pytest.raises(ConsentError):
        s.draft()
    assert not s.store.segments


def test_consent_needs_who_and_how():
    s = AmbientSession("synthetic-c2")
    with pytest.raises(ConsentError):
        s.give_consent("nurse", "verbal")
    with pytest.raises(ConsentError):
        s.give_consent("patient", "assumed")
    s.give_consent("guardian", "written")
    st = s.status()
    assert st["recording"] and st["consented"] and st["consent_log"][0]["given_by"] == "guardian"


def test_pause_rejects_new_speech_resume_accepts_it():
    s = AmbientSession("synthetic-c3"); s.give_consent("patient", "verbal")
    s.ingest([seg("1")])
    s.pause()
    assert s.status()["recording"] is False
    assert s.ingest([seg("2", "Left macula is flat.", 2000)])["rejected"] == 1
    assert "2" not in s.store.segments
    s.resume()
    assert s.ingest([seg("2", "Left macula is flat.", 2000)])["added"] == 1
    assert [e["event"] for e in s.status()["consent_log"]] == ["consent_given", "paused", "resumed"]


def test_discard_wipes_everything():
    s = AmbientSession("synthetic-c4"); s.give_consent("patient", "verbal")
    s.ingest([seg("1")]); s.draft()
    s.discard()
    assert not s.store.segments and not s.cache and s.status()["recording"] is False
    with pytest.raises(ConsentError):
        s.draft()
    with pytest.raises(ConsentError):
        s.ingest([seg("2")])
    assert "Right macula" not in str(s.snapshot())


def test_withdrawal_wipes_and_cannot_be_restored():
    s = AmbientSession("synthetic-c5"); s.give_consent("patient", "verbal")
    s.ingest([seg("1")]); s.stop()
    s.withdraw_consent()
    st = s.status()
    assert st["state"] == "withdrawn" and st["consented"] is False and st["segments"] == 0
    with pytest.raises(ConsentError):
        s.draft()
    with pytest.raises(ConsentError):
        AmbientSession.restore(s.snapshot())


def test_consent_log_has_times_but_no_words():
    s = AmbientSession("synthetic-c6"); s.give_consent("patient", "electronic")
    s.ingest([seg("1")]); s.pause(); s.stop()
    log = s.status()["consent_log"]
    assert all("at" in e for e in log) and "macula" not in str(log)
