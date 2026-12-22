"""Words said after the note was made ADD to it: POST /encounters/{id}/add-words.

Before, one forgotten sentence meant making the whole note again, which threw away every correction and every answer.

- Only the NEW words are structured (the earlier dictation goes along as context), so nothing that stands in the note can be reworded by a second run.
- What they bring goes into free places: an empty finding, a new line, the end of the plan. Whatever already stands there is never overwritten: the
  physician sees both and answers (a blocking review item, code CODE, enforced by /sign like every other).
- A sentence that may take something back ("sorry, the left eye", "cancel that"), names something the note already holds, or found no place, is asked
  about in its own words. This only ever ADDS questions: silence needs a sentence that plainly landed in a free place.
- The new AI draft is the old one plus the additions, stored with the WHOLE dictation, so every review check reads all of it. The physician's working copy
  gets the same additions. An earlier answer stays only while the server computes the same item for it: same value, same chart value, same message.
"""
import re
import time
from dataclasses import dataclass, field
from uuid import UUID

from fastapi import Depends
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import auth, coverage, deid, diagnoses, directions, physician_drafts as pd, returns, scribe, scribe_review as sr, treatments
from .ambient import lexicon as L
from .main import _not_closed, _own_open_encounter, app, conn_for, draft_out, run_scribe, scribe_input

CODE = "added_words"
TEXTS = ("assessment_text", "plan_text")
I = re.I
# Words that point back at the note. REFERS counts always; BACK only when the sentence did not land as an exam finding ("No cells or flare").
REFERS = re.compile(diagnoses.FIX.pattern + r"|\b(?:cancel|instead|wrong|mistake\w*|incorrect|swap\w*|switch\w*|replace\w*|revers\w+|opposite|undo|forget|ignore|disregard|remove|delete|"
                    r"strike|take (?:out|off|back)|other|same|former|latter|previous|earlier|above|before|as well|too|only)\b", I)
BACK = re.compile(r"\b(?:no|not|never|none|without|nothing|it|its|that|this|these|those|them|one|ones|skip|leave|longer|change\w*|make)\b|n['’]t\b", I)
FILLER = re.compile(r"(?:\W*\b(?:ok(?:ay)?|um+|uh+|so|and|also|alright|all right|good|great|thanks?|thank you|that(?:'s| is| will be) (?:all|it|everything)|done)\b)*\W*", I)
OPENS = re.compile(r"^\W*(?:(?:" + diagnoses.FIX.pattern + r")\W*)+", I)
SAID = set("also please add note her his him their have get will want like need again plan assessment impression".split())


@dataclass
class Steps:
    findings: dict = field(default_factory=dict)       # exam field -> value, into a free place
    texts: dict = field(default_factory=dict)          # assessment / plan: words to put at the end
    lines: dict = field(default_factory=dict)          # list -> lines
    follow_up: str | None = None
    conflicts: list = field(default_factory=list)      # {field, old, new, list?}: what the physician decides, with the two values


def _flat(t) -> str:
    return " ".join((t or "").split())


def _same(a, b) -> bool:
    return sr.words(str(a or "")) == sr.words(str(b or ""))


def _join(old, new) -> str:
    return f"{old.strip().rstrip('.;')}. {new}" if (old or "").strip() else new


def _holds(old, new) -> bool:
    return f" {' '.join(sr.words(new or ''))} " in f" {' '.join(sr.words(old or ''))} "


def new_words(now: str, was: str) -> str | None:
    """What was said after `was`, or None when the earlier dictation itself was changed."""
    now, was = _flat(now), _flat(was)
    return now[len(was) + 1:] if was and now.startswith(was + " ") else None


def _meet(a: str, b: str) -> bool:
    """Two lines that can be about one eye (OU and "no eye given" are about both)."""
    return a == b or bool({a, b} & {"OU", "NA"})


def _tests(title: str) -> set[str]:
    return {n for n, rx in coverage.ORDER_RX if rx.search(title)} | coverage._services(title)


# list -> (the lines of a note, are two lines the same line, do they compete for one place, how a line reads)
LISTS = {
    "medications": (lambda n: n.medications, lambda a, b: a.eye == b.eye and _same(a.name, b.name) and _same(a.sig, b.sig),
                    lambda a, b: _meet(a.eye, b.eye) and directions.same_drug(a.name, b.name), lambda m: f"{m.name} {m.eye} {m.sig}"),
    "orders": (lambda n: n.orders, lambda a, b: (a.kind, a.eye) == (b.kind, b.eye) and _same(a.title, b.title),
               lambda a, b: _meet(a.eye, b.eye) and (_same(a.title, b.title) or bool(_tests(a.title) and _tests(a.title) == _tests(b.title))), lambda o: o.title + (f" ({o.eye})" if o.eye != "NA" else "")),
    "procedures": (lambda n: n.billing.procedures, lambda a, b: a.code == b.code and sorted(a.modifiers) == sorted(b.modifiers),
                   lambda a, b: a.code == b.code, lambda c: f"{c.description or c.code} {'-'.join([c.code, *c.modifiers])}"),
    "diagnostics": (lambda n: n.billing.diagnostics, lambda a, b: a.code == b.code, lambda a, b: False, lambda c: f"{c.description or c.code} {c.code}"),
    "icd10_codes": (lambda n: n.billing.icd10_codes, lambda a, b: (a.code, a.eye) == (b.code, b.eye), lambda a, b: a.code[:3] == b.code[:3],
                    lambda d: f"{d.code} {d.description}" + (f" ({d.eye})" if d.eye != "NA" else "")),
}


def compare(mine, more: scribe.ScribeResult, added: str, earlier: str) -> Steps:
    """What of `more` (the new words, structured) fits into the note as the physician has it, and what meets something that stands there."""
    st, said = Steps(), scribe._norm(added)
    quotes: dict[str, list[str]] = {}
    for e in more.evidence:
        quotes.setdefault(e.field, []).append(scribe._norm(e.quote))
    for k, new in more.findings.model_dump().items():
        old, qs = getattr(mine.findings, k), quotes.get(k, [])
        if not new or k not in TEXTS and qs and not any(q in said for q in qs) and any(q in scribe._norm(earlier) for q in qs):
            continue                                                     # nothing, or the earlier dictation read out again
        new = new if k in TEXTS else OPENS.sub("", new) or new            # "Sorry, 3+ NS" is filed without the "sorry": the sentence is asked about
        if k in TEXTS:
            if not _holds(old, new):
                st.texts[k] = new
        elif not old or _same(old, new):
            st.findings[k] = new
        else:
            st.conflicts.append({"field": k, "old": old, "new": new})
    stems = _stems(added)
    for name, (of, same, rival, _) in LISTS.items():
        for new in of(more):
            if name == "orders" and not _stems(new.title) & stems:       # an order of the earlier dictation, repeated
                continue
            if any(same(x, new) for x in of(mine)):
                st.lines.setdefault(name, []).append(new)                # already there: the draft gets it too, the note does not change
                continue
            old = [x for x in of(mine) if rival(x, new)]
            if old:
                st.conflicts.append({"list": name, "old": old[0].model_dump() if len(old) == 1 else None, "new": new.model_dump(),
                                     "was": "; ".join(LISTS[name][3](x) for x in old), "say": LISTS[name][3](new)})
            else:
                st.lines.setdefault(name, []).append(new)
    if new := more.follow_up:
        a, b = returns.named_visits(mine.follow_up, field=True), returns.named_visits(new, field=True)
        if not (mine.follow_up or "").strip() or _same(mine.follow_up, new):
            st.follow_up = new
        elif not (_holds(mine.follow_up, new) or b and a == b):
            st.conflicts.append({"field": "follow_up", "old": mine.follow_up, "new": new})
    return st


def apply(note, st: Steps, more=None):
    """A copy of a note (the AI draft or the physician's) with the additions. more: also take over the words behind them (the AI draft)."""
    out = note.model_copy(deep=True)
    for k, v in st.findings.items():
        setattr(out.findings, k, v)
    for k, v in st.texts.items():
        if not _holds(getattr(out.findings, k), v):
            setattr(out.findings, k, _join(getattr(out.findings, k), v))
    for name, new in st.lines.items():
        lines = LISTS[name][0](out)
        lines += [x.model_copy(deep=True) for x in new if not any(LISTS[name][1](y, x) for y in lines)]
    if st.follow_up:
        out.follow_up = st.follow_up
    if more:
        out.evidence = [e for e in out.evidence if e.field not in st.findings] + [e for e in more.evidence if e.field in st.findings or e.field in st.texts]
    return out


def _stems(text: str) -> set[str]:
    return {w[:5] for w in sr.content(text) if w not in SAID and len(w) > 1}


def _things(text: str) -> set[str]:
    """The drugs, tests and referrals a text names."""
    return {n for n, rx in L.MED_RE if rx.search(text)} | {n for n, rx in coverage.ORDER_RX if rx.search(text)} | ({"referral"} if re.search(r"\breferr?(?:al|ed|ing)?\b", text, I) else set())


def doubts(added: str, more: scribe.ScribeResult, mine, st: Steps) -> list[str]:
    """The sentences of the new words that need the physician's eye: everything that did not plainly land in a free place."""
    f, out = more.findings.model_dump(), []
    exam = [(e.field, scribe._norm(e.quote)) for e in more.evidence if f.get(e.field) and e.field not in TEXTS]
    asked = {c["field"] for c in st.conflicts if "field" in c}
    lines = [LISTS[n][3](x) for n in ("medications", "orders") for x in LISTS[n][0](more)]
    texts = [t for t in (*lines, f["assessment_text"], f["plan_text"], more.follow_up) if t]
    codes = [LISTS[n][3](x) for n in ("procedures", "diagnostics", "icd10_codes") for x in LISTS[n][0](more)]
    note = " ; ".join([mine.findings.assessment_text or "", mine.findings.plan_text or "", mine.follow_up or "",
                       *(LISTS[n][3](x) for n in ("medications", "orders", "procedures", "diagnostics") for x in LISTS[n][0](mine))])
    known = _things(note) - _things(" ; ".join([*lines, *codes]))
    for a, z in sr.sentences(added):
        s = added[a:z].strip()
        n, stems = scribe._norm(s), _stems(s)
        if FILLER.fullmatch(s):
            continue
        here = [k for k, q in exam if q and (q in n or n in q)]
        placed = bool(here) or any(stems and len(stems & _stems(t)) * 2 >= len(stems) for t in texts) or any(
            stems & _stems(t) for t in codes) or bool(more.billing.procedures and (treatments.heard(s) or re.search(r"\binject|\blaser", s, I)))
        shown = bool(asked & set(here)) or "follow_up" in asked and _holds(s, more.follow_up) or any(
            c.get("list") and stems & _stems(c["say"]) for c in st.conflicts)
        rest = diagnoses.FIX.sub(" ", s) if shown else s                 # "Actually, lens OS 3+": the question about the lens shows it already
        if not placed or REFERS.search(rest) or not here and BACK.search(rest) or _things(s) & known:
            out.append(s)
    return out


def ask(items: list[scribe.ReviewItem], kind: str, fld: str, message: str) -> None:
    """Add one question. One id is one question, so a message for an id that is there already joins it (never twice, never dropped)."""
    at = next((n for n, i in enumerate(items) if (i.kind, i.field) == (kind, fld)), None)
    if at is None:
        items.append(scribe.ReviewItem(kind=kind, field=fld, message=message, code=CODE))
        return
    parts = items[at].message.split(" | ")
    parts += [p for p in message.split(" | ") if p not in parts]
    codes = [*(items[at].code or "").split(","), CODE]
    items[at] = items[at].model_copy(update={"message": " | ".join(parts), "code": ",".join(dict.fromkeys(codes))})


def question(st: Steps, unclear: list[str], review: list[scribe.ReviewItem], news: set, asked: set, ai, mine, taken: dict) -> list[dict]:
    """Put the open points into the review; returns the choices behind them for the screen's buttons ({kind, field} names the item).
    asked: the messages that were there before. news: ids of the items the other checks raised about the new words. Where one of them asks about the same thing already, the choice is
    attached to it instead of asking twice."""
    picks = []
    for c in st.conflicts:
        fld, lst = c.get("field"), c.get("list")
        if fld and fld != "follow_up":
            msg = f"{fld}: the note says \"{c['old']}\", the words added later say \"{c['new']}\""
            also = lambda m: m.startswith(f"{fld}: also dictated \"") and m not in asked      # noqa: E731,B023
            at = next((n for n, i in enumerate(review) if (i.kind, i.field) == ("uncertain", fld) and any(map(also, i.message.split(" | ")))), None)
            if at is None:
                kind = "contradiction"
                ask(review, kind, fld, msg)
            else:                                    # the same words, asked about with less on the screen: one question
                kind = "uncertain"
                review[at] = review[at].model_copy(update={"message": " | ".join([msg, *(m for m in review[at].message.split(" | ") if not also(m))]), "code": CODE})
        else:
            kind, fld = "contradiction", None
            if c.get("field") == "follow_up" and any((i.kind, i.field) in news and i.code == coverage.CODE and i.field == "follow_up" for i in review):
                kind, fld = "uncertain", "follow_up"
            elif lst == "medications" and c["old"]:
                old, keys = scribe.MedDraft(**c["old"]), {}
                line = {sr.item_key(m.name, keys): m for m in ai.medications}
                key = next((k for k, m in line.items() if m == old), None)      # the physician's line is the draft's own: its questions are about what stands there
                fld = next((i.field for i in review if key and i.kind == kind and (i.kind, i.field) in news and i.field == f"medications[{key}]"), None)
            if fld is None:
                label = "Follow-up" if "field" in c else c["new"].get("name") or c["new"].get("title") or c["new"].get("description") or c["new"]["code"]
                fld = f"added_words[{sr.item_key(label, taken)}]"
                ask(review, kind, fld, f"{label[:50]}: the note says \"{c.get('was') or c['old']}\", the words added later say \"{c.get('say') or c['new']}\"")
        picks.append({"item": [kind, fld], **{k: c[k] for k in ("field", "list", "old", "new") if k in c}})
    for s in unclear:
        if not re.search(r"[,;]|\band\b", s, I) and any((i.kind, i.field) in news and "stopped_in_dictation" in (i.code or "") and s in i.message for i in review):
            continue                                 # "Stop latanoprost.": the line it stops asks already, in these words
        ask(review, "uncertain", f"added_words[{sr.item_key(s, taken)}]", f"Check the note: “{s}” may change what was said before, or has no place in the note yet")
    return picks


def merge(ai: scribe.ScribeResult, mine, more: scribe.ScribeResult, *, earlier: str, added: str, whole: str, baseline: dict, before: dict):
    """The two notes with the additions: (AI draft, physician's copy, what came in). Texts are de-identified. before: content["added"] of the old draft."""
    st = compare(mine, more, added, earlier)
    new_ai, new_mine = apply(ai, st, more), apply(mine, st)
    # Items the provider reported itself are kept; what the checks computed is computed again, on the whole dictation. Questions of an earlier
    # addition come back last: scribe.review must not take them for its own.
    old_checks = scribe.review(ai.model_copy(update={"review": []}), earlier, baseline)
    computed = {(i.kind, i.field, i.message) for i in old_checks}
    before_ids = {(i.kind, i.field) for i in ai.review}
    earlier_mine = [i for i in ai.review if CODE in (i.code or "").split(",")]
    new_ai.review = [i for i in ai.review if (i.kind, i.field, i.message) not in computed and i not in earlier_mine] + [i for i in more.review if i.kind != "missing"]
    review = scribe.review(new_ai, whole, baseline)
    news = {(i.kind, i.field) for i in review if i.kind in scribe.BLOCKING} - before_ids
    asked = {m for i in (*ai.review, *old_checks) for m in i.message.split(" | ")}
    for i in earlier_mine:                                   # in the words the physician saw and may have answered; only what is new joins them
        at = next((n for n, x in enumerate(review) if (x.kind, x.field) == (i.kind, i.field)), None)
        if at is None:
            review.append(i)
        else:
            review[at] = i.model_copy(update={"message": " | ".join([i.message, *(m for m in review[at].message.split(" | ") if m not in asked)])})
    for k, fld, msg in sr.check_truncated(ai, earlier):      # a dictation that broke off in the middle of a word is still broken there when words follow
        ask(review, k, fld, msg)
    taken: dict = {}
    for i in earlier_mine:
        if m := re.fullmatch(r"added_words\[(.+)#(\d+)\]", i.field or ""):
            taken[m[1]] = max(taken.get(m[1], 0), int(m[2]))
    picks = question(st, doubts(added, more, mine, st), review, news, asked, ai, mine, taken)
    new_ai.review = review
    came = [{"list": n, "say": LISTS[n][3](x)} for n, xs in st.lines.items() for x in xs if not any(LISTS[n][1](x, y) for y in LISTS[n][0](mine))]
    fields = [k for k in (*st.findings, *st.texts) if getattr(new_mine.findings, k) != getattr(mine.findings, k)] + (["follow_up"] if new_mine.follow_up != mine.follow_up else [])
    return new_ai, new_mine, {"words": added, "fields": fields, "lines": came,
                              "choices": [p for p in before.get("choices", []) if p["item"] not in [q["item"] for q in picks]] + picks}


class AddWords(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transcript: str = Field(min_length=1, max_length=20000)      # the whole dictation: what the draft was made from, then the new words
    draft_version: int = Field(ge=1)                             # the AI draft and the saved working copy the words are added to
    working_revision: int = Field(ge=1)


def _answer(conn, e, ai_row, row) -> dict:
    return {"draft": {**ai_row["content"], "draft_version": ai_row["version"], "transcript": ai_row["transcript"]}, **pd._body(conn, e, ai_row, row)}


@app.post("/encounters/{encounter_id}/add-words")
def add_words(encounter_id: UUID, body: AddWords, user=Depends(auth.require_role("provider")), conn=conn_for):
    e = _own_open_encounter(conn, encounter_id, user, lock=False)       # no lock across the (slow) AI call, as in /process
    masked = lambda t: deid.mask(t, e["first_name"], e["last_name"], e["dob"])      # noqa: E731
    baseline = scribe_input(conn, e)
    now = pd._latest_ai(conn, encounter_id)
    if not now:
        raise pd._err(404, "no_ai_draft", "there is no AI draft for this visit: structure the dictation first")
    from_ = (now["content"].get("added") or {}).get("from")
    if from_ == body.draft_version and _flat(now["transcript"]) == _flat(body.transcript):      # sent again because the first answer was lost
        row = pd._latest_rev(conn, encounter_id)
        if row and row["source_draft_version"] == now["version"]:
            return _answer(conn, e, now, row)

    def latest():
        ai_row, row = pd._latest_ai(conn, encounter_id), pd._latest_rev(conn, encounter_id)
        if ai_row["version"] != body.draft_version:
            raise pd._err(409, "source_draft_changed", "a newer AI draft exists: load it before adding words", latest_source_draft_version=ai_row["version"], working=pd._public(row) if row else None)
        if not row or row["source_draft_version"] != ai_row["version"] or row["revision"] != body.working_revision:
            raise pd._err(409, "revision_conflict", "the working draft changed since you opened it: nothing was added", current_revision=row["revision"] if row else 0, working=pd._public(row) if row else None)
        return ai_row, row
    ai_row, _ = latest()
    if (ai_row["content"].get("ambient") or {}).get("session_id"):
        raise pd._err(409, "from_recording", "this note was made from a recorded conversation: write the words into the note")
    added = new_words(body.transcript, ai_row["transcript"])
    if not added:
        raise pd._err(422, "dictation_changed", "the earlier dictation itself was changed: make the note again")
    earlier, said, whole = masked(ai_row["transcript"]), masked(added), ai_row["transcript"].rstrip() + "\n" + added
    t0 = time.perf_counter()
    more = run_scribe(said, {**baseline, "earlier dictation, already in the note (context for the new words only)": earlier})
    ms = round((time.perf_counter() - t0) * 1000)
    _not_closed(conn.execute("SELECT status FROM encounters WHERE encounter_id = %s FOR UPDATE", (encounter_id,)).fetchone())
    ai_row, row = latest()                                               # again under the lock
    old = ai_row["content"]
    ai = scribe.ScribeResult(**{k: old[k] for k in scribe.ScribeResult.model_fields if k in old})
    new_ai, mine, came = merge(ai, pd.DraftContent(**row["content"]), more, earlier=earlier, added=said, whole=masked(whole), baseline=baseline, before=old.get("added") or {})
    new_ai._served_by = more._served_by
    scribe.check(mine.billing, e["date_of_service"])                     # fills in the NCCI notes of the new lines
    content = {**draft_out(conn, e, new_ai, masked(whole), ms), "added": {**came, "from": ai_row["version"]}}
    version = conn.execute("SELECT coalesce(max(version), 0) + 1 AS v FROM notes WHERE encounter_id = %s", (encounter_id,)).fetchone()["v"]
    new_row = conn.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, transcript, content, model, created_by) VALUES (current_clinic(), %s, %s, 'ai_draft', %s, %s, %s, %s) "
                           "RETURNING version, transcript, content", (encounter_id, version, whole, Jsonb(content), scribe.label(), user["sub"])).fetchone()
    saved = mine.model_dump(mode="json")
    # Which earlier answers still stand: the new note judged as if it were the old draft, so only a changed value, chart value or message makes a difference.
    then = pd.review_state(conn, e, {**new_row, "version": ai_row["version"]}, saved, row["review_decisions"], row["revision"])
    prints = {i["item_id"]: i["fingerprint"] for i in pd.review_state(conn, e, new_row, saved, [], row["revision"] + 1)["items"]}
    decisions = [{"item_id": d["item_id"], "decision": d["decision"], "fingerprint": prints.get(d["item_id"], d["fingerprint"]), "source_draft_version": version} for d in then["decisions"]
                 if d["status"] == "resolved" and (d["decision"] != "remove" or not saved["findings"].get(d["item_id"].split(":")[1]))]
    new_rev = conn.execute(
        "INSERT INTO physician_drafts (clinic_id, encounter_id, patient_id, provider_id, revision, source_draft_version, content, review_decisions, request_id, created_by) "
        "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, gen_random_uuid(), %s) RETURNING *",
        (encounter_id, e["patient_id"], e["provider_id"], row["revision"] + 1, version, Jsonb(saved), Jsonb(decisions), user["sub"])).fetchone()
    return _answer(conn, e, new_row, new_rev)
