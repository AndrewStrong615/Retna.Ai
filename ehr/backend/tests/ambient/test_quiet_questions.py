"""Questions the ambient review need not ask: "my eyes burn" does not clash with "no discharge", and a blood test has no eye. And the ones it still must."""
import pytest

from app.ambient import reconcile


@pytest.mark.parametrize("text,asked", [
    ("Order HVF and labs", True), ("Get an FA and labs", True), ("Order OCTs and blood work", True), ("Labs and SLT", True), ("Repeat the test and labs this week", True), ("Check for blood today", True), ("Repeat this and get labs", True), ("Get labs this week", False),
    ("get blood tests for inflammation today", False),
    ("Order an OCT to look at the blood vessels", True), ("Order an OCT and labs", True), ("Refer to retina for laser", True),
    ("Get a B-scan because the blood blocks my view", True), ("Schedule a visual field before we refer you", True),
    ("Please get a new A1c from your primary doctor", False), ("We'll get an MRI of the brain and orbits", False), ("I'll write a new glasses prescription", False),
    ("Let's get an OCT", True), ("Schedule a visual field", True), ("Order a B-scan", True),
])
def test_only_an_order_for_an_eye_is_asked_which_eye(text, asked):
    assert (reconcile.NOT_AN_EYE_ORDER.search(text) is None) is asked


def symptoms(*said):
    from .test_review_round5 import provider
    d = provider({t: [(t, "symptom", kw)] for t, kw in said}, *[t for t, _ in said])
    return [i.message for i in d.contradictions]


def test_only_the_same_symptom_can_clash():
    burn, none = ("Your eyes burn.", dict(value="burn")), ("No discharge.", dict(value="discharge", certainty="negated"))
    assert symptoms(burn, none) == []
    assert symptoms(("Pain in the right eye.", dict(value="pain", eye="OD")), ("Floaters in the left eye.", dict(value="floaters", eye="OS"))) == []
    assert "both reported and denied" in symptoms(burn, ("No burning.", dict(value="burning", certainty="negated")))[0]
    assert "different eyes" in symptoms(("Pain in the right eye.", dict(value="pain", eye="OD")), ("Pain in the left eye.", dict(value="pain", eye="OS")))[0]
    assert symptoms(("Pain in the right eye.", dict(value="pain", eye="OD")), ("Eye pain in the left eye.", dict(value="eye pain", eye="OS")))
    assert symptoms(("I see flashes.", dict(value="flashes")), ("No flashes of light.", dict(value="flashes of light", certainty="negated")))
    assert symptoms(("I have pain.", dict(value="pain")), ("No pain.", dict(value="no pain", certainty="negated")))
    assert symptoms(("The right eye is red.", dict(value="red", eye="OD")), ("Redness in the left eye.", dict(value="redness", eye="OS")))
    assert symptoms(("My right eye hurts.", dict(value="hurts", eye="OD")), ("Pain in the left eye.", dict(value="pain", eye="OS")))
    assert symptoms(("I lost vision in the right eye.", dict(value="lost vision", eye="OD")), ("Vision loss in the left eye.", dict(value="vision loss", eye="OS")))
    assert symptoms(("I see double.", dict(value="double")), ("No diplopia.", dict(value="diplopia", certainty="negated")))
    assert symptoms(("I have pain.", dict(value="pain")), ("No pain and redness.", dict(value="pain and redness", certainty="negated")))
    # one complaint we do not know by name: everything is compared, as before
    assert symptoms(("It feels weird.", dict(value="weird")), burn, none)
    # a word we do not know beside one we do
    assert symptoms(("My right eye is red and swollen.", dict(value="red and swollen", eye="OD")), ("Swelling and pain in the left eye.", dict(value="swelling and pain", eye="OS")))
    assert symptoms(("No vision loss.", dict(value="vision loss", certainty="negated")), ("There's a curtain in my right eye.", dict(value="curtain", eye="OD")))
