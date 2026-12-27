"""The note is made again: what the physician had corrected in the last one stays corrected.

Before 2026-12-27 a new draft replaced every correction in silence: "timolol, left eye only" was "both eyes" again, and it was signed. Now three notes are
compared: the last AI draft with the rows that were pressed (`was`), the physician's copy of it (`mine`), and the new draft (`now`). Whatever differs between the
first two is a correction. It goes into the new working copy by itself ONLY where the new draft holds exactly the old value again and nothing dictated since may speak of it;
it was pressed or typed before, so nothing new happens. Everything else is ONE blocking question with both values ("You had changed this: ... The new note says ..."), and the
new draft's value stands until it is answered. Nothing is dropped without one of the two. The AI draft itself is stored as it was made: the review compares it as always.

The questions use the form of additions.py (content["added"]["choices"], code `added_words`), with `kept` set; `new` None = the line was taken out."""
import difflib
import re

from psycopg.types.json import Jsonb
from pydantic import ValidationError

from . import additions as add
from . import physician_drafts as pd
from . import scribe
from . import scribe_review as sr
from . import told as told_mod

_EYE = {"OD": ", right eye", "OS": ", left eye", "OU": ", both eyes"}
_SIDE = {"od": " right eye", "os": " left eye"}
_LABEL = {"anterior_chamber": "anterior chamber", "optic_nerve": "optic nerve", "visual_fields": "visual field", "eom": "eye movements", "test_results": "tests", "refraction": "glasses numbers"}

# "Get the scan today." after the OCT was taken out: said without a name, it may be this line
_ANY_OF = {"medications": re.compile(r"\b(?:the|her|his|these|those|that|all) (?:\w+ )?(?:drops?|medicines?|medications?|prescriptions?)\b", re.I),
           "orders": re.compile(r"\b(?:the|that|those|all) (?:\w+ )?(?:scans?|imaging|images?|pictures?|photos?|tests?|orders?|referrals?)\b", re.I)}


_OFTEN = re.compile(r"\b(?:once|twice|(?:two|three|four|six|\d) times) (?:a day|daily|per day)\b", re.I)      # how often a drop is taken is no return visit


def _eye(x) -> str:
    """The eye of a line; an order filed without one may name it in its title ("Order visual field both eyes")."""
    named = sr.sides(getattr(x, "title", "")) if x.eye == "NA" else ()
    return "OU" if len(named) == 2 else next(iter(named), x.eye)


def say(lst: str, x) -> str:
    """A line in plain words, as the question and the notice name it."""
    if lst == "medications":
        return f"{'refill ' if x.refill else ''}{x.name}{_EYE.get(x.eye, '')}: {x.sig}"
    if lst == "orders":
        return add.VERB.sub("", x.title, count=1) + ("" if sr.sides(x.title) else _EYE.get(x.eye, ""))
    if lst == "icd10_codes":
        return f"{x.code} {x.description}{_EYE.get(x.eye, '')}"
    return "-".join([x.code, *x.modifiers]) + (f" {x.description}" if x.description else "")


def _where(k: str) -> str:
    name, eye = (k[:-3], _SIDE[k[-2:]]) if k[-3:] in ("_od", "_os") else (k, "")
    return _LABEL.get(name, name) + eye


def fresh_words(now: str, was: str) -> str:
    """The sentences of the dictation that the last note was not made from."""
    if (more := add.new_words(now, was)) is not None:
        return more
    old = {tuple(sr.words(was[a:b])) for a, b in sr.sentences(was or "")}
    return " ".join(s for a, b in sr.sentences(now or "") if (s := now[a:b].strip()) and tuple(sr.words(s)) not in old)


def _kin(lst: str, a, b) -> bool:
    """Two lines about one thing, whatever the eye: one of them in the place of the other is a change."""
    if lst in ("medications", "orders", "icd10_codes") and a.eye != b.eye:
        a, b = a.model_copy(update={"eye": "OU"}), b.model_copy(update={"eye": "OU"})
    return add.LISTS[lst][2](a, b)


class _Merge:
    def __init__(self, mine, now, fresh: str, taken: dict, pressed_visit: bool):
        self.note = now.model_copy(deep=True)
        self.mine, self.fresh, self.taken, self.pressed_visit = mine, fresh, taken, pressed_visit
        self.back = bool(add.REFERS.search(add.BOTH.sub("", fresh)))      # "sorry", "instead", "cancel": it may be meant for anything
        self.put: list[str] = []
        self.picks: list[dict] = []

    # ---- does something said since perhaps speak of it?
    def _line(self, lst: str, *xs) -> bool:
        if not self.fresh:
            return False
        if lst in ("medications", "orders"):
            return bool(_ANY_OF[lst].search(self.fresh)) or told_mod.against([{"list": lst, **x.model_dump(), "eye": _eye(x)} for x in xs], self.fresh, another=True)
        return self.back or any(add._stems(x.description) & add._stems(self.fresh) for x in xs)

    def _field(self, k: str) -> bool:
        name = k[:-3] if k[-3:] in ("_od", "_os") else k
        return bool(self.fresh) and (self.back or bool(set(add.LABELS.get(name, name.replace("_", " ")).split()) & set(sr.words(self.fresh))))

    def _item(self, words: str) -> list[str]:
        return ["contradiction", f"added_words[{sr.item_key('kept ' + words, self.taken)}]"]

    def ask(self, *, had: str, new, was: str, **where):
        """One question. had: the physician's words for it; was: what the new note says there ("" = nothing)."""
        if where.get("old") is None and "list" in where or not was:
            message = f'You had written this: "{had}". It is not in the new note.'
        elif new is None:
            message = f'You had taken this out: "{had}". ' + ("The new note holds it again." if had == was else f'The new note says "{was}".')
        else:
            message = f'You had changed this: "{had}". The new note says "{was}".'
        self.picks.append({"item": self._item(had), "new": new, "message": message, "was": was, "say": had if new is not None else "", "kept": True, **where})

    # ---- the boxes
    def boxes(self, was, now):
        for k in scribe.Exam.model_fields:
            if k in add.TEXTS:
                continue
            a, b, n = (getattr(x.findings, k) or None for x in (was, self.mine, now))
            if add._same(a, b) or add._same(b, n):
                continue
            if add._same(n, a) and not self._field(k):
                setattr(self.note.findings, k, b)
                self.put.append(f"{_where(k)}: {b}" if b else f"nothing under {_where(k)}")
            elif b is None and not n:
                continue
            else:
                self.ask(field=k, old=n, new=b, was=f"{_where(k)}: {n}" if n else "", had=f"{_where(k)}: {b or a}")

    def visit(self, was, now):
        a, b, n = (x.follow_up or None for x in (was, self.mine, now))
        if add._same(a, b) or add._same(b, n):
            return
        touched = bool(self.fresh) and told_mod.against([{"list": "follow_up", "text": b or a}], _OFTEN.sub("", self.fresh), another=True)
        if not touched and (add._same(n, a) or not n and b and self.pressed_visit):      # pressed, then corrected: its old words stand nowhere any more
            self.note.follow_up = b
            self.put.append(b or "no return visit")
        elif b or n:
            self.ask(field="follow_up", old=n, new=b, was=n or "", had=b or a, **self._plan("follow_up", None, n, b))

    def _plan(self, fld, lst, old, new) -> dict:
        """The plan's own sentence that still says the old value (additions._in_plan)."""
        if not old or not new:
            return {}
        c = {"field": fld, "old": old, "new": new, "was": old, "say": new} if fld else {"list": lst, "old": old.model_dump(), "new": new.model_dump(), "was": add.LISTS[lst][3](old), "say": add.LISTS[lst][3](new)}
        return add._in_plan(c, self.note.findings.plan_text or "")

    # ---- the lists
    def lines(self, lst: str, was, drafted, now):
        of, same, _, _ = add.LISTS[lst]
        old, mine, new = of(was), of(self.mine), of(now)
        out = of(self.note)                                      # the list of the working copy, changed in place
        off = [a for i, a in enumerate(old) if not any(same(a, x) for x in (*mine, *old[:i]))]      # said twice, it is one line here
        on = [m for m in mine if not any(same(a, m) for a in old)]
        pairs, left = [], list(on)
        for a in off:
            kin = [m for m in left if _kin(lst, a, m)]
            if len(kin) == 1 and sum(_kin(lst, x, kin[0]) for x in off) == 1:
                pairs.append((a, kin[0]))
                left.remove(kin[0])
            else:
                pairs.append((a, None))
        at = lambda x: next((i for i, y in enumerate(out) if same(x, y)), None)      # noqa: E731
        # "Order visual field both eyes" is the same order when the new draft leaves its eye open, because another eye was named since
        alike = lambda x, y: same(x, y) or lst == "orders" and same(x.model_copy(update={"eye": _eye(x)}), y.model_copy(update={"eye": _eye(y)}))      # noqa: E731
        # a line of the new draft that nobody has seen yet, about the same thing: it may be this one in other words
        strange = lambda x: next((y for y in new if _kin(lst, x, y) and not any(same(y, z) for z in (*old, *mine))), None)      # noqa: E731
        for a, m in pairs:
            i, there = next((i for i, y in enumerate(out) if alike(a, y)), None), m is not None and at(m) is not None
            touched = self._line(lst, a, *([m] if m else []))
            if i is None and there:
                continue
            if i is not None:
                if touched:
                    self._ask_line(lst, out[i], None if there else m, a)
                    continue
                if m is not None and not there:
                    out[i] = m.model_copy()
                out[:] = [x for x in out if m is not None and same(m, x) or not alike(a, x)]
                self.put.append(f"no {say(lst, a)}" if m is None else say(lst, m))
            elif other := strange(m or a):
                self._ask_line(lst, other, m, a)
            elif m is not None:
                if touched or any(same(a, d) for d in of(drafted)):      # it was dictated, and the new note has nothing of it
                    self._ask_line(lst, None, m, a)
                else:
                    out.append(m.model_copy())
                    self.put.append(say(lst, m))
        for m in left:
            if at(m) is not None:
                continue
            other = strange(m)
            if other or self._line(lst, m):
                self._ask_line(lst, other, m, None)
            else:
                out.append(m.model_copy())
                self.put.append(say(lst, m))

    def _ask_line(self, lst, now, mine, before):
        self.ask(list=lst, old=now.model_dump() if now else None, new=mine.model_dump() if mine else None, was=say(lst, now) if now else "", had=say(lst, mine or before),
                 **(self._plan(None, lst, now, mine) if lst in ("medications", "orders") else {}))

    # ---- assessment and plan, sentence by sentence
    def text(self, k: str, was, now):
        a, b, n = (getattr(x.findings, k) or "" for x in (was, self.mine, now))
        if add._same(a, b) or add._same(b, n):
            return
        if add._same(a, n) and not self.back:
            setattr(self.note.findings, k, b or None)
            self.put.append("the plan as you wrote it" if k == "plan_text" else "the assessment as you wrote it")
            return
        cut = lambda t: [x.strip() for x in told_mod.plan_sentences(t) if x.strip()]      # noqa: E731
        key = lambda x: tuple(sr.words(x))      # noqa: E731
        sa, sb, sn = cut(a), cut(b), cut(n)
        name, did = "plan" if k == "plan_text" else "assessment", False
        ka, seen = [key(x) for x in sa], {key(x) for x in (*sa, *sb)}
        for op, i, j, p, q in difflib.SequenceMatcher(None, ka, [key(x) for x in sb], autojunk=False).get_opcodes():
            if op == "equal":
                continue
            gone, came, kn = ka[i:j], sb[p:q], [key(x) for x in sn]
            spots = [s for s in range(len(kn) - len(gone) + 1) if kn[s:s + len(gone)] == gone] if gone else []
            come = [x for x in came if key(x) not in kn]
            if len(spots) == 1 and not self.back:
                sn[spots[0]:spots[0] + len(gone)] = come
                did = True
            elif not gone and not self.back:
                before = [s for s in range(len(kn)) if i and kn[s] == ka[i - 1]]
                spot = before[-1] + 1 if before else len(sn)
                if come:
                    sn[spot:spot] = come
                    did = True
            else:
                other = [x for x in sn if key(x) not in seen and any(len(set(key(x)) & set(g)) * 2 >= min(len(set(key(x))), len(set(g))) for g in gone)]
                if come or spots or other:
                    self._ask_text(k, " ".join(sa[i:j]), " ".join(come))
        if did:
            setattr(self.note.findings, k, " ".join(x if x[-1] in ".!?" else x + "." for x in sn[:-1]) + (" " if len(sn) > 1 else "") + sn[-1] if sn else None)
            self.put.append(f"the {name} as you changed it")

    def _ask_text(self, k: str, gone: str, words: str) -> None:
        """The changed sentence stands otherwise in the new note. The answer puts the physician's sentence behind it; where one was only taken out there is nothing to put in."""
        name, have = "plan" if k == "plan_text" else "assessment", getattr(self.note.findings, k)
        if words:
            message = f'You had changed the {name}' + (f', instead of "{gone}"' if gone else "") + f': "{words}". The new note words it differently.'
        else:
            message = f'You had taken this out of the {name}: "{gone}". The new {name} may say it again.'
        self.picks.append({"item": self._item(words or gone), "field": k, "old": have, "new": add._join(have, words) if words else have, "message": message, "was": have or "",
                           "say": words, "gone": gone, "kept": True})


def merge(ai_was: scribe.ScribeResult, mine, now: scribe.ScribeResult, *, fresh: str, told=(), open_choices=()) -> tuple[scribe.ScribeResult, list[str], list[dict]]:
    """(the new note with the corrections, what was put back, the questions). ai_was: the last AI draft; mine: the physician's copy of it (told: all sentences pressed for it);
    fresh: what was dictated since, masked; open_choices: questions of this kind that nobody has answered yet."""
    was = told_mod.file(ai_was, list(told))                      # a pressed row stood in the note exactly like this before it was corrected
    taken: dict = {}
    for i in now.review:
        if x := re.fullmatch(r"added_words\[(.+)#(\d+)\]", i.field or ""):
            taken[x[1]] = max(taken.get(x[1], 0), int(x[2]))
    m = _Merge(mine, now, fresh, taken, pressed_visit=not add._same(was.follow_up, ai_was.follow_up))
    m.boxes(was, now)
    for k in add.TEXTS:
        m.text(k, was, now)
    m.visit(was, now)
    for lst in add.LISTS:
        m.lines(lst, was, ai_was, now)
    code = mine.billing.visit_code
    if code.code != was.billing.visit_code.code and code.code != m.note.billing.visit_code.code:
        m.note.billing.visit_code = code.model_copy()
        m.put.append(f"visit code {code.code}" if code.code else "no visit code")
    for p in open_choices:
        _still_open(m, p)
    return m.note, list(dict.fromkeys(m.put)), m.picks


def _still_open(m: _Merge, p: dict) -> None:
    """A question of the last time that nobody answered: it stays one, unless the note holds the physician's value now or that line is asked about already."""
    if p.get("field") in add.TEXTS:
        if not p["say"] or not add._holds(getattr(m.note.findings, p["field"]), p["say"]):
            m._ask_text(p["field"], p["gone"], p["say"])
        return
    if lst := p.get("list"):
        of, same, _, _ = add.LISTS[lst]
        line = {"medications": scribe.MedDraft, "orders": scribe.Order, "icd10_codes": scribe.Diagnosis}.get(lst, scribe.Code)
        new, old = (line(**x) if x else None for x in (p["new"], p["old"]))
        have = of(m.note)
        if any(q.get("list") == lst and (q["new"], q["old"]) == (p["new"], p["old"]) for q in m.picks) or new and any(same(new, x) for x in have):
            return
        there = next((x for x in have if _kin(lst, new or old, x)), None)
        if new or there:
            m._ask_line(lst, there, new, old)
    elif not any(q.get("field") == p["field"] for q in m.picks):
        have = m.note.follow_up if p["field"] == "follow_up" else getattr(m.note.findings, p["field"])
        if not add._same(have, p["new"]):
            visit = p["field"] == "follow_up"
            m.ask(field=p["field"], old=have, new=p["new"], was=(have if visit else f"{_where(p['field'])}: {have}") if have else "", had=p["say"] or p["message"].split('"')[1])


def questions(review: list[scribe.ReviewItem], picks: list[dict]) -> list[scribe.ReviewItem]:
    return [*review, *(scribe.ReviewItem(kind=p["item"][0], field=p["item"][1], message=p["message"], code=add.CODE) for p in picks)]


# ---- /process (main.py)
def replaces(ai_row, row, revision: int) -> None:
    """The saved note must be the one the page shows, else corrections of another window would go."""
    if (ai_row["content"].get("ambient") or {}).get("session_id"):
        raise pd._err(409, "from_recording", "this note was made from a recorded conversation: write the words into the note")
    if not row or row["source_draft_version"] != ai_row["version"] or row["revision"] != revision:
        raise pd._err(409, "revision_conflict", "the working draft changed since you opened it: no new note was made", current_revision=row["revision"] if row else 0, working=pd._public(row) if row else None)


class Again:
    """The corrections of the saved note, worked out before the new draft is stored (its questions belong to the draft) and saved as its first working copy. Under the visit's lock."""
    def __init__(self, conn, e, body, *, masked_words, result: scribe.ScribeResult, out: dict):
        self.conn, self.e = conn, e
        self.ai_row, self.row = pd._latest_ai(conn, e["encounter_id"]), pd._latest_rev(conn, e["encounter_id"])
        replaces(self.ai_row, self.row, body.working_revision)
        drafted = self.ai_row["content"]
        self.mine = pd.DraftContent(**self.row["content"])
        ai_was = scribe.ScribeResult(**{k: drafted[k] for k in scribe.ScribeResult.model_fields if k in drafted})
        self.before = pd.review_state(conn, e, self.ai_row, self.row["content"], self.row["review_decisions"], self.row["revision"])
        answered = add._answered(self.before)
        waiting = [p for p in (drafted.get("added") or {}).get("choices", []) if p.get("kept") and not {":".join(p["item"]) + "|" + p["message"], ":".join(p["item"])} & answered]
        self.note, self.put, picks = merge(ai_was, self.mine, result, fresh=masked_words(fresh_words(body.transcript, self.ai_row["transcript"])), told=told_mod.of(drafted.get("told"), self.mine), open_choices=waiting)
        self.told = out.get("told") or []
        if picks:
            out["review"] = [i.model_dump() for i in questions(result.review, picks)]
            out["added"] = {"words": "", "nothing": False, "fields": [], "lines": [], "choices": picks}

    def save(self, new_row, user) -> dict:
        scribe.check(self.note.billing, self.e["date_of_service"])                     # fills in the NCCI notes of the lines that came back
        stand = lambda t: any(x.code == t.code and x in self.mine.billing.procedures for x in self.note.billing.procedures)      # noqa: E731
        try:
            saved = pd.DraftContent(findings=self.note.findings, billing=self.note.billing, orders=self.note.orders, medications=self.note.medications, follow_up=self.note.follow_up, told=self.told,
                                    fulfilled_recalls=self.mine.fulfilled_recalls, treatments=[t for t in self.mine.treatments or [] if stand(t)] or None).model_dump(mode="json")
        except ValidationError:
            raise pd._err(422, "too_long", "one of your corrections does not fit into the new note: shorten it, or add the new words to the note instead")
        revision = self.row["revision"] + 1
        # An answer is kept only for a question that a kept correction raises itself ("dictated both eyes, the note says left"), in the same words about the same value. All others are asked again.
        plain = {i["item_id"] for i in pd.review_state(self.conn, self.e, new_row, {k: new_row["content"][k] for k in ("findings", "billing", "orders", "medications", "follow_up")}, [], None)["items"]}
        was = {i["item_id"]: (i["message"], i["fingerprint"]) for i in self.before["items"]}
        judged = {i["item_id"]: i for i in pd.review_state(self.conn, self.e, {**new_row, "version": self.ai_row["version"]}, saved, [], self.row["revision"])["items"]}
        prints = {i["item_id"]: i["fingerprint"] for i in pd.review_state(self.conn, self.e, new_row, saved, [], revision)["items"]}
        decisions = [{"item_id": d["item_id"], "decision": d["decision"], "fingerprint": prints[d["item_id"]], "source_draft_version": new_row["version"]} for d in self.before["decisions"]
                     if d["status"] == "resolved" and d["decision"] != "remove" and (k := d["item_id"]) in prints and k not in plain and k in judged and was.get(k) == (judged[k]["message"], judged[k]["fingerprint"])]
        row = self.conn.execute(
            "INSERT INTO physician_drafts (clinic_id, encounter_id, patient_id, provider_id, revision, source_draft_version, content, review_decisions, request_id, created_by) "
            "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, gen_random_uuid(), %s) RETURNING *",
            (self.e["encounter_id"], self.e["patient_id"], self.e["provider_id"], revision, new_row["version"], Jsonb(saved), Jsonb(decisions), user["sub"])).fetchone()
        return {"kept": {**pd._body(self.conn, self.e, new_row, row), "put": self.put}}
