"""A module the scribe imports that did not exist at the recorded base (scribe_review.py, scribe_final.py) is registered with a
null base blob: exported and verified, but never "the base"."""
import copy
import subprocess

import pytest
from scribe_eval import backend

NEW = "ehr/backend/app/scribe_review.py"


def _repo(tmp_path):
    root = backend.repo_root()
    fake = tmp_path / "repo"
    for rel, want in backend.manifest()["imported"].items():
        (fake / rel).parent.mkdir(parents=True, exist_ok=True)
        if want is None:
            continue
        cur = (root / rel).read_bytes()
        (fake / rel).write_bytes(cur if backend.blob_id(cur) == want else subprocess.check_output(["git", "cat-file", "blob", want], cwd=root))
    return fake


@pytest.fixture
def man(monkeypatch):
    m = copy.deepcopy(backend.manifest())
    m["approved_updates"] = {k: v for k, v in m.get("approved_updates", {}).items() if k != NEW}
    monkeypatch.setattr(backend, "manifest", lambda: m)
    return m


def test_the_new_modules_are_registered_with_no_base_blob():
    imported = backend.manifest()["imported"]
    assert imported[NEW] is None and imported["ehr/backend/app/scribe_final.py"] is None


def test_absent_at_base_is_fine_and_is_not_exported(tmp_path, man):
    fake = _repo(tmp_path)
    assert {r["path"]: r["state"] for r in backend.classify(fake)}[NEW] == "absent_at_base"
    assert backend.verify(fake) == [] and backend.state(fake) == "base"
    info = backend.export(tmp_path / "x", root=fake)
    assert not (tmp_path / "x" / "app" / "scribe_review.py").exists() and info["backend_state"] == "base"


def test_present_without_an_approval_is_unverified_drift(tmp_path, man):
    fake = _repo(tmp_path)
    (fake / NEW).write_text("X = 1\n")
    assert backend.verify(fake) == [f"changed since base: {NEW}"]
    with pytest.raises(RuntimeError, match="differs from the recorded base"):
        backend.export(tmp_path / "x", root=fake)


def test_only_an_approval_naming_the_exact_blob_makes_it_verified(tmp_path, man):
    fake = _repo(tmp_path)
    (fake / NEW).write_text("X = 1\n")
    blob = backend.blob_id((fake / NEW).read_bytes())
    man["approved_updates"][NEW] = [{"blob": blob, "source": "t", "approved_by": "reviewer", "approved_on": "2026-12-15",
                                     "scope": "behavior_changing_rebaselined", "reason": "t", "reference_run_sha256": "abc"}]
    assert backend.verify(fake) == [] and backend.state(fake) == "approved_update"
    (fake / NEW).write_text("X = 2\n")                                   # any other content is drift again
    assert backend.verify(fake)
    (fake / NEW).write_text("X = 1\n")
    assert backend.export(tmp_path / "y", root=fake)["approved_updates"] == [NEW]
    assert (tmp_path / "y" / "app" / "scribe_review.py").read_text() == "X = 1\n"
