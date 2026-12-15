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

Lists: each medication, order, billed line and the follow-up gets its own item id (`kind:medications:<hash of that
entry>`), so confirming one entry can never cover another, another eye, or changed directions; identical entries
are interchangeable and numbered. The clinical rules are not here: findings come from signing.review_final, list
entries from scribe_review.check_* (when that module exists), alerts from cds.alerts. This file only identifies,
binds and judges them.
"""
import hashlib
import json

from . import scribe, signing

try:                                    # clinical list checks (PR 75); absent -> list entries raise no items
    from . import scribe_review
except ImportError:                     # pragma: no cover - depends on the branch
    scribe_review = None

LIST_FIELDS = {"medications", "orders", "procedures", "diagnostics", "follow_up"}
EXAM_FIELDS = set(scribe.Exam.model_fields)


def _h(*parts, n=16) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()[:n]


def _ref(entry) -> dict:
    return entry.model_dump(mode="json") if hasattr(entry, "model_dump") else entry


def _keys(entries, canon) -> list[str]:
    """Stable id suffix per list entry: hash of its content + how many identical entries came before it."""
    seen: dict[str, int] = {}
    out = []
    for e in entries:
        c = json.dumps(canon(e), sort_keys=True, default=str)
        seen[c] = seen.get(c, 0) + 1
        out.append(_h(c, seen[c], n=8))
    return out


def _canon_med(m):   return [m.name.strip().lower(), m.eye, " ".join(m.sig.lower().split())]
def _canon_order(o): return [o.kind, o.title.strip().lower(), o.eye]
def _canon_code(c):  return [c.code, sorted(c.modifiers)]


def evaluate(*, encounter_id, source_version: int, working_revision: int | None, ai: scribe.ScribeResult, masked: str,
             on_file: dict, findings: scribe.Exam, billing: scribe.Billing, orders, medications, follow_up,
             stops: list[dict], acks: list[tuple[str, str]], legacy_ids=()) -> dict:
    """Review the exact submitted note. acks: [(item_id, fingerprint)] confirmations to judge. legacy_ids: bare ids
    from the old protocol (only passed when the caller allows them). Returns
      items      every current item, structured (see `public`)
      open       the blocking items nothing valid confirms
      accepted   {item_id: how} confirmations that count
      rejected   [{item_id, reason}] confirmations that do not (unknown_item | stale_fingerprint | not_confirmable)
      r          signing.review_final's result for the accepted finding ids (provenance, corrections, ...)
    """
    r0 = signing.review_final(ai, findings, masked, on_file, [])
    fdict = findings.model_dump()
    raw = []   # (id, kind, field, message, content, list_ref, tech)
    for i in r0["items"]:
        field = i["field"]
        if field in LIST_FIELDS:
            continue                      # list entries are judged on the FINAL lists below, not on the AI draft's
        content = fdict.get(field) if field in EXAM_FIELDS else _h(fdict, billing.model_dump(mode="json"))
        raw.append((f"{i['kind']}:{field or '-'}", i["kind"], field, i["message"], content, None, on_file.get(field)))
    if scribe_review:
        def per(entries, field, canon, check):
            for n, (e, k) in enumerate(zip(entries, _keys(entries, canon))):
                by: dict[str, list[str]] = {}
                for kind, f, msg in check(e):
                    by.setdefault(kind, []).append(msg)
                for kind, msgs in by.items():
                    raw.append((f"{kind}:{field}:{k}", kind, field, " | ".join(dict.fromkeys(msgs)), _ref(e),
                                {"list": field, "index": n}, None))
        per(medications, "medications", _canon_med, lambda m: scribe_review.check_medications([m], masked))
        per(orders, "orders", _canon_order, lambda o: scribe_review.check_orders([o], masked))
        for field, lines in (("procedures", billing.procedures), ("diagnostics", billing.diagnostics)):
            per(lines, field, _canon_code, lambda c, f=field: scribe_review.check_billed_today(
                scribe.Billing(visit_code=billing.visit_code, procedures=[c] if f == "procedures" else [],
                               diagnostics=[c] if f == "diagnostics" else [], icd10_codes=[], ncci_flags=[]), masked))
        by = {}
        for kind, f, msg in scribe_review.check_follow_up(follow_up, masked):
            by.setdefault(kind, []).append(msg)
        for kind, msgs in by.items():
            raw.append((f"{kind}:follow_up", kind, "follow_up", " | ".join(msgs), follow_up, None, None))
    for a in stops:
        raw.append((a["id"], "alert", None, a["message"], a["message"], None, None))
    items = []
    for item_id, kind, field, message, content, ref, tech in raw:
        blocking = kind in scribe.BLOCKING or kind == "alert"
        items.append({"item_id": item_id, "kind": kind, "field": field, "message": message, "blocking": blocking,
                      "fingerprint": _h(str(encounter_id), source_version, item_id, content, tech, message),
                      "source_draft_version": source_version, "working_revision": working_revision, "ref": ref,
                      "actions": (["confirm", "correct", "remove"] if kind != "alert" else ["confirm", "remove"])
                      if blocking else []})
    if r0["required"]:
        items.append({"item_id": "required:assessment_text", "kind": "required", "field": "assessment_text",
                      "message": r0["required"][0], "blocking": True, "fingerprint": _h("required", str(encounter_id)),
                      "source_draft_version": source_version, "working_revision": working_revision, "ref": None,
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
                    it["item_id"] == lid or (it["ref"] is not None and it["item_id"].startswith(lid + ":"))):
                accepted.setdefault(it["item_id"], "legacy-unbound")
    rejected = [x for x in rejected if x["item_id"] not in accepted]
    r = signing.review_final(ai, findings, masked, on_file, list(accepted))   # ignores ids it has no item for
    return {"items": items, "open": [i for i in items if i["blocking"] and i["item_id"] not in accepted],
            "accepted": accepted, "rejected": rejected, "r": r}


def _reject(rejected: list, item_id: str, reason: str):
    if {"item_id": item_id, "reason": reason} not in rejected:
        rejected.append({"item_id": item_id, "reason": reason})


def problems(open_items) -> list[str]:
    """The old human-readable list, kept so existing clients still show something."""
    return ["resolve before signing: " + i["message"] for i in open_items]
