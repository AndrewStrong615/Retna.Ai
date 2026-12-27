"""Value-bound review: which review items exist for the EXACT note being saved or signed, and which confirmations
count. One function (`evaluate`) is used by GET/PUT physician-draft and by /sign, so the three always agree.

Why: an acknowledgment used to be a bare id ("uncertain:lens_os"). The id names a kind of warning on a field, not the
value the physician looked at, so a confirmation of "3+ NS" also signed "4+ NS". Now every item carries a
`fingerprint` the SERVER computes from the current state:

    sha256(encounter, source AI draft version, item id, the item's own clinical content, the technician value it
           is compared with, the warning text)

A confirmation is `{item_id, fingerprint}`. It counts only if the item exists in the note being judged AND the
fingerprint equals the one the server computes for it now. Change the value, the eye, the directions, the technician
measurement, the dictation (new AI draft) or the warning itself and the old confirmation silently stops counting
(it is reported as rejected, without clinical content). Nothing else about the note is in the fingerprint, so an
unrelated edit leaves other confirmations valid.

Lists: when signing.review_submission exists (PR 75) the final medication, order, procedure and follow-up lines come
from it, one item per line with an id bound to that line's values (kind:medications[key]#digest), so confirming one
line can never cover another eye, other directions or another drug. The clinical rules are not here: findings and
lists come from signing.py, alerts from cds.alerts. This file only identifies, binds and judges them.
"""
import hashlib
import json

from . import coverage, own_words, plan_lines, refraction, said_findings, same_again, scribe, signing, test_results, unchanged

EXAM_FIELDS = set(scribe.Exam.model_fields)


def _h(*parts, n=16) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()[:n]


def evaluate(*, encounter_id, source_version: int, working_revision: int | None, ai: scribe.ScribeResult, masked: str,
             on_file: dict, findings: scribe.Exam, billing: scribe.Billing, orders, medications, follow_up,
             stops: list[dict], acks: list[tuple[str, str]], legacy_ids=(), carried=(), on_list=(), last: unchanged.Last | None = None, again: dict | None = None, told=()) -> dict:
    """Review the exact submitted note. acks: [(item_id, fingerprint)] confirmations to judge. legacy_ids: bare ids
    from the old protocol (only passed when the caller allows them). stops: cds.alerts for the submitted medications (only severity "stop" blocks). on_list: the patient's active medication rows. again: the last signed visit and the refills on their way, when "refill all drops" or "same plan" was said (same_again.on_file). last: the last signed exam, when "unchanged" was said (unchanged.on_file). Returns
      items      every current item, structured (see `public`)
      open       the blocking items nothing valid confirms
      accepted   {item_id: how} confirmations that count
      rejected   [{item_id, reason}] confirmations that do not (unknown_item | stale_fingerprint | not_confirmable)
      unchanged  {field: day}: findings taken over from the last exam, with the day they were really described
      r          signing.review_final's result for the accepted finding ids (provenance, corrections, ...)
    """
    # The clinical review of the submitted note. signing.review_submission (scribe thread, PR 75) also judges the final
    # medication / order / procedure / follow-up lists, one item per line with an id bound to the line's values; without
    # it (older branches) only the findings are reviewed, as before. The rules live there; this file only binds.
    sub = getattr(signing, "review_submission", None)
    said = coverage.physician_words(masked)
    taken = unchanged.taken(ai.findings, said, findings, last)
    if sub:
        r0 = sub(ai, findings, masked, on_file, [], medications=medications, orders=orders, billing=billing,
                 follow_up=follow_up, taken=taken, told=told)
    else:
        r0 = signing.review_final(ai, findings, masked, on_file, [])
    fdict = findings.model_dump()
    codes = {}   # item id -> machine name of the discrepancy ("not_in_draft"), so a screen can word its button for it
    raw = []   # (id, kind, field, message, content, category, tech)
    for i in r0["items"]:
        field = i["field"]
        content = i["bound"] if "bound" in i else (fdict.get(field) if field in EXAM_FIELDS else None)
        codes[i.get("id") or f"{i['kind']}:{field or '-'}"] = i.get("code")
        raw.append((i.get("id") or f"{i['kind']}:{field or '-'}", i["kind"], field, i["message"], content,
                    i.get("category", "finding"), on_file.get(field)))
    for a in stops:      # what a label rules out is blocking; a caution, or a drug that could not be checked, is one quiet line ("note")
        raw.append((a["id"], "alert" if a.get("severity", "stop") == "stop" else "note", None, a["message"], a.get("bound", a["message"]), "alert", None))
    # Ambient drafts (app/ambient_ehr.py): the engine's blocking issues were stored with the AI draft. Unlike the scribe's
    # items they cannot be recomputed from the dictation here, so they are carried from the stored draft and judged like
    # any other item (value-bound to this draft version). Identity holds are carried as NOT confirmable: only the
    # resolution action and a new draft clear them. Empty for every non-ambient draft, so nothing changes there.
    locked = set()
    for c in carried:
        raw.append((c["item_id"], c["kind"], c.get("field"), c["message"], c.get("content"), "ambient", None))
        if not c.get("confirmable", True):
            locked.add(c["item_id"])
    # "exam unchanged": the draft's own review does not know what is on file. What the last exam holds and nobody may copy ("new subretinal hemorrhage") stays asked about
    # after the rest was filed; and words of that exam that stand here although something speaks against them by now are asked about.
    if last and not any(row[2] == unchanged.FIELD for row in raw) and (q := unchanged.questions(said, findings, last)):
        left = unchanged.lines(said, findings, last)
        if any(x.get("since") for x in left["lines"]) or any(not x["why"].startswith("today:") for x in left["out"]):
            raw.append((f"{q[0][0]}:{q[0][1]}", q[0][0], q[0][1], q[0][2], None, "finding", None))
    if last and (odd := unchanged.doubtful(ai.findings, said, findings, last)):
        raw.append((f"uncertain:{unchanged.DOUBT}", "uncertain", unchanged.DOUBT, odd[0], odd[1], "finding", None))
    # "refill all drops", "same plan as last time": the net asked without knowing the list or the last visit; here both are known
    about = lambda row: codes.get(row[0]) == coverage.CODE and row[2].startswith("medications[") and row[5] != "ambient"
    repeat, held = same_again.judge(said, findings, orders, medications, follow_up, on_list, again, [x for row in raw if about(row) for x in own_words.quoted(row[3])]), []
    for row in list(raw):
        item_id, _, field, message, content, category, _ = row
        if category == "ambient":
            continue
        if field == same_again.FIELD or about(row) and (q := own_words.quoted(message)) and all(same_again.replaced(field, x, said, findings, on_list, again) for x in q) \
                or same_again.from_last(row[1], content, said, findings, again) or repeat and field == "follow_up" and message.endswith("no return interval in it"):
            raw.remove(row)
            held.append(item_id)
    if repeat:
        raw.append((f"uncertain:{same_again.FIELD}", "uncertain", same_again.FIELD, repeat["message"], None, "finding", None))
        codes[f"uncertain:{same_again.FIELD}"] = same_again.CODE
        held = [x for x in held if x != f"uncertain:{same_again.FIELD}"]
    for field, message in same_again.other_directions(said, findings, medications, on_list):
        raw.append((f"contradiction:{field}#refill", "contradiction", field, message, [m.model_dump() for m in medications if m.refill], "finding", None))
    # Fail safe, never collapse: two distinct blocking items must never share an id (a dict keyed by id would let one
    # confirmation resolve both). Ids are made unique deterministically by their order (~2, ~3 ...); the fingerprint
    # carries the new id, so a confirmation of one cannot be replayed on the other.
    used: dict[str, int] = {}
    uniq = []
    for row in raw:
        n = used[row[0]] = used.get(row[0], 0) + 1
        uniq.append(row if n == 1 else (f"{row[0]}~{n}", *row[1:]))
    raw = uniq
    asked: dict[str, list[str]] = {}      # which questions about lost words there are, and the sentences each one is about
    for i, _, f, message, *_ in raw:
        if f and codes.get(i) == coverage.CODE:
            asked.setdefault(f, []).extend(own_words.quoted(message))
    filed = " ; ".join([findings.plan_text or "", follow_up or "", *(o.title for o in orders or []), *(f"{m.name} {m.sig}" for m in medications or [])])
    items = []      # held: "continue latanoprost at bedtime both eyes", in the plan and on the patient's list exactly so: nothing to ask; "exam unchanged", and the note holds that exam
    for item_id, kind, field, message, content, category, tech in raw:
        more = own_words.extras(field, message, said, asked, filed) if codes.get(item_id) == coverage.CODE and category != "ambient" else {}
        if own_words.on_the_list(more, on_list, findings.plan_text) and not same_again.refills(message) or field == unchanged.FIELD and category != "ambient" and not unchanged.questions(said, findings, last):
            held.append(item_id)
            continue
        blocking = kind in scribe.BLOCKING or kind == "alert" or category == "ambient"
        actions = (["confirm", "correct", "remove"] if kind != "alert" else ["confirm", "remove"]) if blocking else []
        if category == "ambient":
            actions = [] if item_id.split("~")[0] in locked else ["confirm"]
        items.append({"item_id": item_id, "kind": kind, "field": field, "message": message, "blocking": blocking,
                      "fingerprint": _h(str(encounter_id), source_version, item_id, content, tech, message),
                      "source_draft_version": source_version, "working_revision": working_revision, "category": category,
                      "actions": actions, "code": codes.get(item_id)})
        items[-1].update(more)        # the item's own words and the line one press may prescribe: no part of the fingerprint (they follow from the message)
        if field == said_findings.FIELD:      # what one press may put into the exam; no part of the fingerprint (it follows from the message)
            items[-1]["lines"], items[-1]["rest"] = said_findings.lines(said, findings, said_findings.quoted(message))
        if field == unchanged.FIELD and category != "ambient":
            items[-1].update(unchanged.lines(said, findings, last, {row[2] for row in raw}))
        if field == refraction.FIELD and category != "ambient":
            items[-1]["lines"], items[-1]["rest"] = refraction.lines(said, findings, on_file)
        if codes.get(item_id) == test_results.CODE and kind == "uncertain" and category != "ambient":
            items[-1]["lines"], items[-1]["rest"] = test_results.lines(said, findings)
        if codes.get(item_id) == test_results.OFFER and category != "ambient":
            items[-1]["test"] = test_results.offered(field, message)
        if codes.get(item_id) == same_again.CODE:
            items[-1]["again"] = {k: v for k, v in repeat.items() if k != "message"}
        if codes.get(item_id) == plan_lines.CODE and category != "ambient":
            items[-1]["tasks"] = plan_lines.tasks(message)
    for field, message in r0["required"].items():
        items.append({"item_id": f"required:{field}", "kind": "required", "field": field,
                      "message": message, "blocking": True, "fingerprint": _h("required", str(encounter_id)),
                      "source_draft_version": source_version, "working_revision": working_revision, "category": "finding",
                      "actions": ["correct"]})
    by_id = {i["item_id"]: i for i in items}
    accepted, rejected = {}, []
    for item_id, fp in acks:
        it = by_id.get(item_id)
        if it is None:
            _reject(rejected, item_id, "unknown_item")
        elif not it["actions"] or "confirm" not in it["actions"]:
            _reject(rejected, item_id, "not_confirmable")
        elif fp != it["fingerprint"]:
            _reject(rejected, item_id, "stale_fingerprint")
        else:
            accepted[item_id] = "value-bound"
    for lid in legacy_ids:                # old protocol: bare id, covers every current item of that id or kind:field
        for it in items:
            if it["blocking"] and "confirm" in it["actions"] and (
                    it["item_id"] == lid):
                accepted.setdefault(it["item_id"], "legacy-unbound")
    rejected = [x for x in rejected if x["item_id"] not in accepted]
    if sub:
        r = sub(ai, findings, masked, on_file, [*accepted, *held], medications=medications, orders=orders, billing=billing,
                follow_up=follow_up, taken=taken)
    else:
        r = signing.review_final(ai, findings, masked, on_file, list(accepted))   # ignores ids it has no item for
    return {"items": items, "open": [i for i in items if i["blocking"] and i["item_id"] not in accepted],
            "accepted": accepted, "rejected": rejected, "unchanged": taken, "r": r}


def carried(content: dict | None) -> list[dict]:
    """The review items an ambient AI draft stored with itself (content["ambient"]["review_items"]); [] otherwise."""
    amb = (content or {}).get("ambient") or {}
    return [dict(i) for i in amb.get("review_items") or [] if isinstance(i, dict) and i.get("item_id")]


def _reject(rejected: list, item_id: str, reason: str):
    if {"item_id": item_id, "reason": reason} not in rejected:
        rejected.append({"item_id": item_id, "reason": reason})


def problems(open_items) -> list[str]:
    """The old human-readable list, kept so existing clients still show something."""
    return ["resolve before signing: " + i["message"] for i in open_items]
