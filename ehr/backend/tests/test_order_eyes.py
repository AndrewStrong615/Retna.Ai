"""Orders and referrals of the same kind for different eyes: each is checked against the sentence it came from. Synthetic text."""
import pytest

from app import scribe
from app.scribe_review import order_issues
from tests.test_integrity import h, new_visit, sign  # noqa: F401
from tests.test_phase1 import env  # noqa: F401


def orders(title, *eyes, kind="imaging"):
    return [scribe.Order(kind=kind, title=title, eye=e) for e in eyes]


def codes(text, filed):
    return [i["code"] for i in order_issues(filed, text)]


@pytest.mark.parametrize("text,filed", [
    ("Refer to cornea OS. Refer to cornea OD.", orders("Refer to cornea", "OS", "OD", kind="referral")),
    ("Cornea clear OD. Refer to cornea OS.", orders("Refer to cornea", "OS", kind="referral")),          # the exam sentence shares its word
    ("Retina attached OD. Refer to retina OS.", orders("Refer to retina", "OS", kind="referral")),
    ("OCT shows fluid OD. Order OCT OS.", orders("OCT", "OS")),
    ("Order OCT OD. Order OCT OS.", orders("OCT", "OD", "OS")),
    ("Order OCT OD. Order OCT OS.", orders("OCT", "OU")),
    ("Order OCT OD. Sorry, order OCT OS.", orders("OCT", "OS")),
    ("Order OCT OD. Do not order OCT OS.", orders("OCT", "OD")),
    ("Order OCT OD. Actually, order OCT OS too.", orders("OCT", "OD", "OS")),
])
def test_a_rightly_filed_eye_is_not_questioned(text, filed):
    assert codes(text, filed) == []


@pytest.mark.parametrize("text,filed,code", [
    ("Cornea clear OD. Refer to cornea OS.", orders("Refer to cornea", "OD", kind="referral"), "eye_mismatch"),
    ("Refer to cornea OS. Cornea clear OD.", orders("Refer to cornea", "OD", kind="referral"), "eye_mismatch"),
    ("Refer to retina OD. Refer to cornea OS.", orders("Refer to cornea", "OD", kind="referral"), "eye_mismatch"),
    ("Order OCT OD. Sorry, order OCT OS.", orders("OCT", "OD"), "eye_mismatch"),
    ("Order OCT OD.", orders("OCT", "OU"), "eye_mismatch"),
    ("Order OCT OS. Order OCT OD.", orders("OCT", "OD"), "eye_mismatch"),
    # an earlier version of this check went silent on these (independent review)
    ("OCT macula OD today. We need the OCT macula before the injection.", orders("OCT macula", "OS"), "eye_mismatch"),
    ("OCT OD today. Schedule OCT again in six months.", orders("OCT", "OS"), "eye_mismatch"),
    ("OCT OD was done this morning. Plan discussed after OCT.", orders("OCT", "OD"), "already_done"),
    ("Order OCT OD. Actually, order the OCT today.", orders("OCT", "OS"), "eye_mismatch"),
    ("Order OCT OD. Do not order OCT OS.", orders("OCT", "OU"), "eye_mismatch"),
    ("Order OCT OD. Do not order OCT OS.", orders("OCT", "OD", "OS"), "eye_mismatch"),
    ("Refer to retina OD. Was referred to retina OS last year.", orders("Refer to retina", "OU", kind="referral"), "eye_mismatch"),
    ("Refer to cornea OD for ulcer. Plan cornea drops OS.", orders("Refer to cornea", "OD", "OS", kind="referral"), "eye_mismatch"),
    ("OCT macula OD shows fluid. Don't order OCT macula OS.", orders("OCT macula", "OS"), "eye_mismatch"),
    ("Order OCT OD. Don't order OCT OS.", orders("OCT", "OD", "OS"), "eye_mismatch"),
    ("Order OCT OD. Cancel the order for OCT OS.", orders("OCT", "OU"), "eye_mismatch"),
    ("OCT macula OD today. Order OCT macula OS.", orders("OCT macula", "OS"), "eye_mismatch"),
    ("Please arrange OCT OD. Order OCT OS.", orders("OCT", "OS"), "eye_mismatch"),
    ("Refer to retina OD without delay. Refer to retina OS.", orders("Refer to retina", "OS", kind="referral"), "eye_mismatch"),
    ("Retina attached OD. Retina consult note OS reviewed. Refer to retina OD.", orders("Refer to retina", "OS", kind="referral"), "eye_mismatch"),
    ("Order OCT OD. Outside doctor wants to order OCT OS.", orders("OCT", "OD", "OS"), "eye_mismatch"),
    ("Order OCT OD. Actually, order OCT OS too.", orders("OCT", "OS"), "eye_mismatch"),
    ("Urgent retina evaluation OD. Refer to retina OS as well.", orders("Refer to retina", "OS", kind="referral"), "eye_mismatch"),
    ("OCT OD dry. OCT OS wet. Repeat OCT OS.", orders("OCT", "OD", "OS"), "eye_mismatch"),
    ("OCT stable OD. No repeat OCT OS.", orders("OCT", "OS"), "eye_mismatch"),
    ("Order OCT OD. Order OCT OS was declined.", orders("OCT", "OD", "OS"), "eye_mismatch"),
    ("OCT OD shows fluid. Repeat OCT OS stable. Order OCT OD.", orders("OCT", "OS"), "eye_mismatch"),
    ("Order OCT OD. Repeat OCT OS stable.", orders("OCT", "OU"), "eye_mismatch"),
    ("Refer to retina OD. Send retina records OS.", orders("Refer to retina", "OD", "OS", kind="referral"), "eye_mismatch"),
    ("Call retina about OD now. Refer to retina OS.", orders("Refer to retina", "OS", kind="referral"), "eye_mismatch"),
    ("Order OCT OD. Order OCT OS. Scratch that last one.", orders("OCT", "OD", "OS"), "eye_mismatch"),
    ("OCT OD to rule out flat PED. Order OCT OS.", orders("OCT", "OS"), "eye_mismatch"),
    ("Order OCT macula right eye. Order OCT macula left eye. Actually only right.", orders("OCT macula", "OD", "OS"), "eye_mismatch"),
    ("Order OCT OD. Order OCT OS. Hold off on the left.", orders("OCT", "OD", "OS"), "eye_mismatch"),
    ("Order OCT OD. Order OCT OS. Patient declined the left.", orders("OCT", "OU"), "eye_mismatch"),
    ("OCT OD shows fluid, repeat in 4 weeks. Order OCT OS.", orders("OCT", "OS"), "eye_mismatch"),
    ("Retina clinic OS. Refer to retina OD.", orders("Refer to retina", "OD", kind="referral"), "eye_mismatch"),
    ("Order OCT OD. Order OCT OS in 6 months.", orders("OCT", "OU"), "eye_mismatch"),
    ("OCT OD normal. Order OCT OS. Repeat OCT OD.", orders("OCT", "OS"), "eye_mismatch"),
    ("Order OCT OD. If vision drops, order OCT OS.", orders("OCT", "OD", "OS"), "eye_mismatch"),
])
def test_a_wrong_or_lost_eye_is_asked_about(text, filed, code):
    assert codes(text, filed) == [code]


@pytest.mark.parametrize("title,kind", [
    ("Order a retina consult OD", "referral"), ("Schedule consultation with cornea", "referral"), ("Neuro-ophthalmology consult", "referral"),
    ("Order a CBC before the cornea consult", "test"), ("Blood work per the retina consult", "test"), ("Order preferred lens OD", "test"),
    ("Order ESR CRP with rheumatology consult", "test"), ("Order labs requested by retina consult", "test"), ("Obtain retina consult report", "test"),
    ("Cancel retina consult", "test"), ("Retina consult on file", "test"), ("Glaucoma consult cancelled", "test"), ("Order consult lens OD", "test"),
    ("Order retinal consult", "referral"), ("Consult patient about diet", "test"), ("Retina consult completed", "test"), ("Declined retina consult", "test"), ("Review retina consult", "test"),
    ("Order B-scan while awaiting retina consult", "test"), ("Order ESR CRP rheumatology consult", "test"), ("Consult cornea", "referral"), ("Schedule an urgent same day outside neuro-ophthalmology consult", "referral"),
])
def test_a_consult_is_a_referral_whoever_filed_it(title, kind):
    assert scribe.Order(kind="test", title=title, eye="NA").kind == kind
    if title.startswith(("Order", "Schedule")):
        assert [o.kind for o in scribe.structure(f"{title}.", {}).orders] == [kind]


def test_eyes_swapped_between_two_orders_are_asked_about():
    swapped = orders("OCT macula right eye", "OS") + orders("OCT macula left eye", "OD")
    assert "eye_mismatch" in codes("Order OCT macula right eye. Order OCT macula left eye.", swapped)


@pytest.mark.parametrize("text", ["Order OCT macula right eye, sorry, left eye.", "OCT macula OD, sorry, OS.", "Order OCT both eyes.", "OCT right eye, no wait, left eye today."])
def test_an_image_order_without_an_eye_is_asked_about_when_any_eye_was_said(text):
    title = text.rstrip(".")
    assert codes(text, orders(title, "NA")) == ["eye_mismatch"]
    assert codes("Right eye pain and left eye blur, order MRI brain.", orders("MRI brain", "NA")) == []
    assert codes("Order OCT macula.", orders("Order OCT macula", "NA")) == []


def test_what_add_to_note_files_for_a_spoken_correction_cannot_be_signed_without_an_eye(env, h):
    c, text = env["client"], "Lens OU 1+ NS. Assessment: cataract OU. Plan: Order OCT macula right eye, sorry, left eye. Return 1 year."
    eid, _, note, body = new_visit(c, h, text=text)
    assert any(i["field"] == "orders[oct]" for i in note["review"])        # the draft lost it: asked about, "Add to note" files the words
    body["orders"] = [{"kind": "imaging", "title": "Plan: Order OCT macula right eye, sorry, left eye.", "eye": "NA"}]
    r = sign(c, h, eid, body)
    assert r.status_code == 422 and "filed without an eye" in r.text, r.text
