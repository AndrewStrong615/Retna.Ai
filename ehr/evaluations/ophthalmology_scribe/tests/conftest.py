import pathlib
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import pytest  # noqa: E402

from scribe_eval import dataset, runs  # noqa: E402


@pytest.fixture(scope="session")
def cases():
    return dataset.load_cases()


@pytest.fixture(scope="session")
def by_id(cases):
    return {c["id"]: c for c in cases}


@pytest.fixture(scope="session")
def baseline_run(cases):
    return runs.run_baseline(cases)


def mini_case(exam=(), abstain=(), forbid=(), orders=(), meds=(), assessment=True, plan=True, follow_up=None, review=(), text="Cornea OD clear. Lens OS mild opacity. Assessment: a. Plan: b.", cat="routine", done=()):
    """A hand-built case for scorer unit tests (spans located in `text`)."""
    from scribe_eval.text import locate
    sp = lambda q: [list(locate(text, q)[0])]
    return {"id": "t", "split": "development", "category": cat, "dictation_scored": text,
            "expect": {"exam": [dict(fact_id=f"t.f{i}", field=f, accept=a.split("|"), polarity=p, certainty=c, time="current", spans=sp(q))
                                for i, (f, a, q, p, c) in enumerate(exam)],
                       "abstain": [{"fields": list(abstain), "why": ""}] if abstain else [], "forbid": list(forbid),
                       "assessment": {"dictated": assessment, "accept": ["a"], "spans": sp("Assessment: a")},
                       "plan": {"dictated": plan, "accept": ["b"], "spans": sp("Plan: b")},
                       "orders": list(orders), "medications": list(meds), "done_today": list(done),
                       "follow_up": follow_up, "review": list(review), "human_judgment": []}}


def cand(findings=None, evidence=(), orders=(), meds=(), follow_up=None, review=(), billing=None):
    f = {"assessment_text": "a", "plan_text": "b"}
    f.update(findings or {})
    return {"findings": f, "billing": billing or {"visit_code": {"code": "92012", "description": "", "modifiers": []}, "procedures": [], "diagnostics": [], "icd10_codes": [], "ncci_flags": []},
            "evidence": [{"field": k, "quote": q} for k, q in evidence], "review": list(review), "orders": list(orders),
            "medications": list(meds), "follow_up": follow_up}
