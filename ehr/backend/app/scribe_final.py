"""Review of the FINAL submitted lists (medications, orders, procedures, follow-up) before signing.

signing.review_final() looks at the physician's edited findings. Everything else a physician can change before signing
(the medication list, orders, billed procedures, follow-up) used to pass unreviewed: a medication drafted for OD and
edited to OS was signed without a word. This module compares the final lists with the original dictation and with the
AI draft, and reports what the physician's edit introduced.

Principles
- It only DESCRIBES. It never alters what the physician submitted and never recommends treatment.
- A physician's edit that agrees with the dictation raises nothing (a correct fix of the AI's mistake is not an error).
  An edit that disagrees with the dictation (or adds something the dictation never mentions) is a blocking item that the
  physician can confirm: a deliberate clinical decision stays possible.
- Items the AI draft already had unchanged are NOT repeated here: scribe.review() reported them on the draft.
- Identity: every item has a stable `id` that is bound to the reviewed VALUES. Two lines of one list ("timolol#1",
  "timolol#2") are two items, and changing the submitted value again (OS -> OU, 6 weeks -> 3 months) changes the id, so an
  earlier confirmation cannot silently cover new content.

Callable interface (also documented in SCRIBE_REVIEW.md):

    review_lists(ai, *, medications, orders, billing, follow_up, transcript, on_file=None) -> list[dict]
    resolve(items, acknowledged) -> dict          # who is still open, what the confirmations covered, which are stale

Each item: {id, kind, category, issue, field, message, blocking, edited, bound}.
"""
import hashlib
import json
import re

from . import diagnoses, directions, order_details, own_words, told as told_mod
from . import scribe_review as sr

BLOCKING_KINDS = {"uncertain", "contradiction", "unsupported", "laterality"}
CATEGORY = {"medications": "medication", "orders": "order", "procedures": "procedure", "diagnostics": "procedure", "follow_up": "follow_up",
            "diagnoses": "diagnosis"}


def item_id(kind: str, field: str, issue: str, bound: dict) -> str:
    """kind:field#digest. The digest covers the issue and the submitted values, so a confirmation names the content it saw."""
    blob = json.dumps({"issue": issue, "bound": bound}, sort_keys=True, default=str)
    return f"{kind}:{field}#{hashlib.sha1(blob.encode()).hexdigest()[:10]}"


def _item(issue: dict, edited: bool) -> dict:
    family = issue["field"].split("[")[0]
    return {"id": item_id(issue["kind"], issue["field"], issue["code"], issue["bound"]), "kind": issue["kind"],
            "category": CATEGORY.get(family, "other"), "issue": issue["code"], "field": issue["field"],
            "message": issue["message"], "blocking": issue["kind"] in BLOCKING_KINDS, "edited": edited,
            "bound": issue["bound"]}


def _same_med(a, b) -> bool:
    return (sr.words(a.name), a.eye, sr.words(a.sig)) == (sr.words(b.name), b.eye, sr.words(b.sig))


def _same_order(a, b) -> bool:
    return (sr.words(a.title), a.eye, a.kind) == (sr.words(b.title), b.eye, b.kind)


def _same_line(a, b) -> bool:
    return (a.code, sorted(a.modifiers)) == (b.code, sorted(b.modifiers))


def _unchanged_keys(final_list, ai_list, label, same) -> set:
    """Keys of final lines that equal a line of the AI draft (same occurrence number of the same words)."""
    ft, at, out = {}, {}, set()
    ai_keys = {}
    for a in ai_list:
        ai_keys[sr.item_key(label(a), at)] = a
    for f in final_list:
        k = sr.item_key(label(f), ft)
        if k in ai_keys and same(f, ai_keys[k]):
            out.add(k)
    return out


def _unchanged_meds(final_list, ai_list) -> set:
    """The same for medications, but a drug's lines count together: "four times a day" was complete only as long as the second line,
    "then twice a day", stood below it. Changing, adding or deleting one line of a drug has all its lines judged again."""
    keep = _unchanged_keys(final_list, ai_list, lambda m: m.name, _same_med)
    def line(m): return sr.words(m.name), m.eye, sr.words(m.sig)
    pairs = {}
    for whole in (final_list, ai_list):
        taken = {}
        for m in whole:
            pairs.setdefault(sr.item_key(m.name, taken), m.name)
    names = {m.name for m in [*final_list, *ai_list]}
    moved = [n for n in names if sorted(line(m) for m in final_list if directions.same_drug(m.name, n)) != sorted(line(m) for m in ai_list if directions.same_drug(m.name, n))]
    return {k for k in keep if not any(directions.same_drug(pairs[k], n) for n in moved)}


def _fields_unchanged(issues, keys, family) -> list[dict]:
    return [i for i in issues if i["field"][len(family) + 1:-1] not in keys]


def replaced_fields(ai, *, medications, orders, billing, follow_up) -> set[str]:
    """Fields of DRAFT review items (scribe.review on the AI draft) about a list line the physician has since changed or
    removed, and "follow_up" if they changed it. Such an item described the AI's line, not what is submitted: the final
    review above judges the submitted line instead, so the draft item must not stay open (fixing a discrepancy resolves it)."""
    gone: set[str] = set()
    for family, ai_list, final_list, label, same in (
            ("medications", ai.medications, medications, lambda m: m.name, _same_med),
            ("orders", ai.orders, orders, lambda o: o.title, _same_order),
            ("procedures", ai.billing.procedures, billing.procedures, lambda c: c.code + " " + "-".join(c.modifiers), _same_line),
            ("diagnostics", ai.billing.diagnostics, billing.diagnostics, lambda c: c.code + " " + "-".join(c.modifiers), _same_line)):
        keep, taken = _unchanged_meds(final_list, ai_list) if family == "medications" else _unchanged_keys(final_list, ai_list, label, same), {}
        for a in ai_list:
            k = sr.item_key(label(a), taken)
            if k not in keep:
                gone.add(f"{family}[{k}]")
    # A diagnosis the physician took off. (The same code with another eye is judged again by review_lists.)
    keep, taken = {(d.code, d.eye) for d in billing.icd10_codes}, {}
    gone |= {f"diagnoses[{k}]" for d in ai.billing.icd10_codes for k in [diagnoses.key(d, taken)] if (d.code, d.eye) not in keep}
    if (follow_up or None) != (ai.follow_up or None):
        gone.add("follow_up")
    return gone


def _drafted_eye(bound: dict, drafted) -> bool:
    """Did the draft bring this eye itself? Then nobody picked it, and an edit of the name or the directions does not make it a choice."""
    first = lambda name: (sr.words(name) or [""])[0]  # noqa: E731
    drugs = lambda name: {n for *_, n in own_words._drugs(name)} | {first(name)}  # noqa: E731       "Pred Forte" is prednisolone acetate
    return any(drugs(m.name) & drugs(bound.get("drug") or "") and m.eye == bound["eye"] for m in drafted)


def review_lists(ai, *, medications, orders, billing, follow_up, transcript: str, on_file: dict | None = None, plan: str | None = None,
                 told: list[str] | None = None, assessment: str | None = None) -> list[dict]:
    """What the physician's final medication, order, procedure and follow-up lists got wrong against the dictation.
    ai: the stored scribe.ScribeResult. medications/orders: lists of scribe.MedDraft/Order. billing: scribe.Billing.
    told: sentences the physician pressed at the visit assistant: a line that is exactly such a row was seen and pressed, so nobody has to have dictated it (ai comes without them).
    Returns the items (see module doc), most urgent first. Pure and deterministic."""
    out: list[dict] = []
    if pressed := told_mod.answered(told):
        if any(told_mod.own_row(t) for t in told):      # rows of the physician's own saved plan: what was said about them after the press
            from . import own_plans      # late: it reads the drug check, which reads this
            here = {"medications": medications, "orders": orders, "follow_up": [follow_up] if follow_up else [], "plan": told_mod.plan_sentences(plan)}
            for c in own_plans.contradicted(told, lambda r: any(told_mod.same_row(r, x) for x in here[r["list"]]), transcript, assessment, plan):
                name = c["row"].get("name") or c["row"].get("title") or c["row"]["text"]
                out.append(_item({"kind": "contradiction", "field": f"{'plan_text' if c['row']['list'] == 'plan' else c['row']['list']}[own:{'-'.join(sr.words(name)[:4])}]", "code": "own_plan", "message": c["message"],
                                  "bound": {"row": c["row"], "said": c["said"]}}, edited=True))
        out += [_item(i, edited=True) for i in told_mod.other_eye(pressed, orders, medications, assessment)]
        medications = [m for m in medications if not told_mod.is_told(pressed, "medications", m)]
        orders = [o for o in orders if not told_mod.is_told(pressed, "orders", o)]
        follow_up = None if told_mod.is_told(pressed, "follow_up", follow_up) else follow_up
    # medications
    medications = [m for m in medications if not m.refill]      # a refill repeats a line of the patient's list: it is compared with that list (main.sign), not with the dictation
    same = _unchanged_meds(medications, ai.medications)
    named = own_words.eyes_of_the_visit(transcript)
    for i in _fields_unchanged(sr.medication_issues(medications, transcript), same, "medications"):
        # nobody said the eye of these drops, so the physician picked it: asked again only when the assessment is about the other eye
        if i["code"] == "eye_not_dictated" and not _drafted_eye(i["bound"], ai.medications) and ({"OD", "OS"} if i["bound"]["eye"] == "OU" else {i["bound"]["eye"]}) <= named:
            continue
        # "right eye timolol twice a day, left eye latanoprost at bedtime": that check reads the eyes of the whole sentence, this line is what was said of the drug
        if i["code"] == "eye_mismatch" and own_words.as_dictated(i["bound"], transcript):
            continue
        out.append(_item(i, edited=True))
    # a drafted medication the dictation clearly started that the final list no longer has: information only
    # (a renamed line, e.g. drops -> ointment, is reported by its own item, not as a removal)
    final_names = {(sr.words(m.name) or [""])[0] for m in medications}
    for m in ai.medications:
        if (sr.words(m.name) or [""])[0] not in final_names:
            out.append(_item({"kind": "missing", "field": f"medications[{'-'.join(sr.words(m.name)[:4])}#removed]", "code": "removed",
                              "message": f"{m.name} {m.eye} {m.sig}: in the AI draft, not in the final list",
                              "bound": {"drug": m.name, "eye": m.eye, "directions": m.sig}}, edited=True))
    # orders
    same = _unchanged_keys(orders, ai.orders, lambda o: o.title, _same_order)
    for i in _fields_unchanged(sr.order_issues(orders, transcript), same, "orders"):
        out.append(_item(i, edited=True))
    if plan is not None:      # what an order lost or exchanged: every order, since a change of the plan or of another order can answer it too
        out += [_item(i, edited=False) for i in order_details.issues(orders, transcript, order_details.plan_of(plan, follow_up))]
    # procedures and tests billed today
    for name in ("procedures", "diagnostics"):
        final_lines, ai_lines = getattr(billing, name), getattr(ai.billing, name)
        same = _unchanged_keys(final_lines, ai_lines, lambda c: c.code + " " + "-".join(c.modifiers), _same_line)
        for i in _fields_unchanged([x for x in sr.procedure_issues(billing, transcript) if x["field"].startswith(name + "[")], same, name):
            out.append(_item(i, edited=True))
    # A drafted diagnosis whose eye was changed. A code the draft did not have is the physician's own: not compared with the dictation.
    drafted, same = {d.code for d in ai.billing.icd10_codes}, {(d.code, d.eye) for d in ai.billing.icd10_codes}
    for i in diagnoses.issues([d for d in billing.icd10_codes if d.code in drafted and (d.code, d.eye) not in same], transcript):
        out.append(_item(i, edited=True))
    # follow-up: only when the physician changed or added it
    if (follow_up or None) != (ai.follow_up or None) and follow_up:
        for kind, field, msg in sr.check_follow_up(follow_up, transcript):
            bound = {"follow_up": follow_up}
            out.append(_item({"kind": kind, "field": field, "code": "interval", "message": msg + " (changed from the AI draft)"
                              if ai.follow_up else msg, "bound": bound}, edited=True))
    return sorted(out, key=lambda i: (not i["blocking"], sr.PRIORITY[i["kind"]], i["field"]))


def resolve(items: list[dict], acknowledged: list[str]) -> dict:
    """Which blocking items are still open, which confirmations were honoured, and which named nothing current.
    A confirmation counts only if its id equals an item's id, i.e. the issue AND the submitted values are the ones reviewed."""
    by_id = {i["id"]: i for i in items if i["blocking"]}
    acked = {k: by_id[k]["message"] for k in acknowledged if k in by_id}
    return {"open": [i for i in by_id.values() if i["id"] not in acked],
            "acknowledged": acked,
            "stale": [k for k in acknowledged if k not in by_id and re.search(r"#[0-9a-f]{10}$", k)]}
