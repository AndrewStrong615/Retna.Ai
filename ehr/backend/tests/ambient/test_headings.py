"""The heading a sentence was dictated under is not part of the sentence: no "Assessment: Assessment: ..." in the signed note."""
from types import SimpleNamespace

from app.ambient import reconcile


def test_note_words_lose_their_dictated_heading():
    B = SimpleNamespace(changed=set())
    say = lambda t: reconcile._text(B, SimpleNamespace(id="1", text=t, eye=None))
    assert say("Assessment: wet AMD OD.") == "wet AMD OD."
    assert say("plan: return in 4 weeks") == "return in 4 weeks"
    assert say("Continue the plan: drops") == "Continue the plan: drops"
    assert say("Plan:") == "Plan:"                 # never empty


def test_an_order_keeps_its_heading_so_the_wrong_eye_is_still_asked_about():
    """"plan" is the word that ties the order to its own sentence; without it the exam sentence about the same test answered for it."""
    from app import scribe
    from app.ambient.contracts import Segment
    from app.ambient.extractors import RuleExtractor
    from app.ambient.session import AmbientSession
    said = ["OCT macula OD today shows fluid.", "Plan: OCT macula OS.", "Actually the right eye has more fluid."]
    s = AmbientSession("x", RuleExtractor())
    s.give_consent("patient", "verbal")
    for i, x in enumerate(said):
        s.ingest([Segment(id=str(i), speaker="physician", text=x, start_ms=i * 3000, final=True)])
    assert "eye_mismatch" in [i.code for i in scribe.review(s.draft().scribe_result, "\n".join(said), {})]
