"""What may be signed: the server's own review of the final note, never the browser's.

At /sign the server rebuilds everything from what it stored itself (the AI draft and the original dictation) and the
chart (technician values), compares it with the final note the physician submits, and decides which items are open.
The browser only contributes the physician's final values and the items they explicitly acknowledged.

Rules (each one is tested in tests/test_signing.py):
- No draft, or not the latest draft -> no signing (the physician must sign what they reviewed).
- Every finding gets a source: "dictation" (the AI's extraction, with its quote), "chart" (technician or earlier
  entry), or "physician" (changed or added by the signer, recorded as a correction with the AI's value).
- A field the physician removed (empty) is not documented, so its review items no longer apply.
- Changing a flagged field does NOT clear its items: the physician must acknowledge each one. Items of other fields
  are untouched by the edit.
- A final value that differs from a technician measurement is a contradiction to acknowledge.
- An assessment is required, and glasses measurements must be possible ones; neither can be acknowledged away.
"""
from . import agreement, coverage, exam_details, plan_lines, refraction, said_findings, scribe, scribe_final, scribe_review, test_results, told as told_mod

TECH_FIELDS = {"pupils_od", "pupils_os", "eom", "visual_fields_od", "visual_fields_os", *refraction.FIELDS.values()}   # Exam fields a tech can enter


def review_final(ai: scribe.ScribeResult, final: scribe.Exam, masked: str, on_file: dict,
                 acknowledged: list[str], taken: dict | None = None) -> dict:
    """ai: the stored AI draft. final: the physician's note. masked: the original dictation, de-identified exactly as
    it was sent. on_file: the encounter's clinical_findings row (technician values). taken: the fields one press took over from the last exam
    ("unchanged"), with the day they were described (unchanged.taken). Returns open items, provenance."""
    baseline = {k: v for k, v in on_file.items() if k.startswith(("iop_", "va_")) and v is not None}
    items = scribe.review(ai, masked, baseline)          # recomputed, not read back from the stored draft
    quotes: dict[str, list[str]] = {}
    for e in ai.evidence:
        quotes.setdefault(e.field, []).append(e.quote)
    provenance, corrections, removed = {}, [], set()
    a, f = ai.findings.model_dump(), final.model_dump()
    for field, fv in f.items():
        av, ov = a.get(field), on_file.get(field)
        if fv in (None, ""):
            if av not in (None, ""):
                removed.add(field)
                corrections.append({"field": field, "ai_value": av, "final_value": None, "change": "removed"})
            continue
        if fv == av:
            provenance[field] = {"source": "dictation", "quotes": quotes.get(field, [])}
        elif ov is not None and str(fv) == str(ov):
            provenance[field] = {"source": "chart"}
            if av not in (None, ""):
                corrections.append({"field": field, "ai_value": av, "final_value": fv, "change": "kept chart value"})
        else:
            provenance[field] = {"source": "last exam", "since": taken[field]} if field in (taken or {}) else {"source": "physician"}
            corrections.append({"field": field, "ai_value": av, "final_value": fv,
                                "change": "added" if av in (None, "") else "changed"})
        if field in TECH_FIELDS and ov is not None and str(fv) != str(ov) and not (field in refraction.FIELDS.values() and refraction.is_answered(field, fv, ov, masked)):
            items.append(scribe.ReviewItem(kind="contradiction", field=field,
                                           message=f"{field}: note says \"{fv}\", technician recorded \"{ov}\""))
    # Slips the physician's own edits introduced (finding moved to the other eye, a number nobody said, assessment and
    # plan about different eyes). New wording is never flagged: see scribe_review.final_note_checks.
    have = {scribe.item_id(i) for i in items}
    # What was taken over from the last exam is worded as it was that day: nobody said its numbers today.
    items += [i for k, fld, m in scribe_review.final_note_checks(a, f, masked, on_file)
              if fld not in (taken or {}) and scribe.item_id(i := scribe.ReviewItem(kind=k, field=fld, message=m)) not in have]
    # Whether the note agrees with itself is judged on the note as submitted: correcting the exam or the assessment answers it.
    # So is what a finding lost or swapped, for the findings the draft was asked about.
    items = scribe.unjoined(items)
    scribe.add_joined(items, exam_details.differences(a, ai.evidence, masked, f), exam_details.CODE)
    scribe.add_joined(items, agreement.conflicts(f), agreement.CODE)
    # A removed finding is not documented, so nothing about it can be wrong any more. Nothing else is cleared.
    items = [i for i in items if not (i.field in removed and i.kind in ("unsupported", "laterality", "uncertain"))]
    # A finding that one press filed with its doubt ("possibly hazy") is not asked about once more.
    items = [i for i in items if not scribe_review.filed_as_said(i.field, i.message, a, f, masked)]
    # Exam findings the draft had lost are asked about until the note holds every one the question quotes.
    items = [i for i in items if not (i.field == said_findings.FIELD and said_findings.answered(i.message, coverage.physician_words(masked), final))]
    # So are glasses measurements.
    items = [i for i in items if i.code != refraction.CODE] + [scribe.ReviewItem(kind=k, field=fld, message=m, code=refraction.CODE)
                                                               for k, fld, m in refraction.questions(masked, final, on_file)]
    # And the results of tests.
    items = [i for i in items if i.code != test_results.CODE] + [scribe.ReviewItem(kind=k, field=fld, message=m, code=test_results.CODE) for k, fld, m in test_results.questions(masked, final)]
    blocking = [i for i in items if i.kind in scribe.BLOCKING]
    valid = {scribe.item_id(i): i.message for i in blocking}
    acked = {k: valid[k] for k in acknowledged if k in valid}
    open_ = [i.message for i in blocking if scribe.item_id(i) not in acked]
    required = {} if (final.assessment_text or "").strip() else {"assessment_text": "an assessment is required before signing"}
    required |= refraction.problems(final)
    return {"open": open_, "required": required, "acknowledged": acked, "provenance": provenance,
            "corrections": corrections, "items": [i.model_dump() for i in items]}


def list_diff(ai: list, final: list, key) -> dict:
    """What the physician added to / removed from an AI-suggested list (orders, medications, codes)."""
    a, f = {key(x) for x in ai}, {key(x) for x in final}
    return {"added": sorted(f - a), "removed": sorted(a - f)}


def review_submission(ai: scribe.ScribeResult, final: scribe.Exam, masked: str, on_file: dict, acknowledged: list[str], *,
                      medications: list, orders: list, billing: scribe.Billing, follow_up: str | None, taken: dict | None = None, told: list[str] | None = None) -> dict:
    """review_final() for the findings PLUS scribe_final.review_lists() for the final medication, order, procedure and
    follow-up lists, in one report. The report has review_final's keys unchanged, and:
      items      every item (findings: kind/field/message as before, plus id/blocking/category/edited)
      open_items open blocking items (dicts), open: their messages (still what the /sign error shows)
      stale      confirmations that name content no longer submitted
    Confirmations (`acknowledged`) are ids: legacy "kind:field" for findings, "kind:field#digest" for list items."""
    ai = told_mod.less(ai, told or [])      # what was pressed at the visit assistant is the physician's own: only what contradicts the note is asked about it
    rep = review_final(ai, told_mod.without(final, told or []), masked, on_file, acknowledged, taken)
    # Something dictated that the draft had lost stops being open once the submitted note holds it (never by any other edit).
    still = {f for _, f, _ in coverage.unfiled(ai, masked, medications=medications, orders=orders, billing=billing,
                                               follow_up=follow_up, findings=final)} | {said_findings.FIELD}      # review_final has judged that one
    found = {i["field"] for i in rep["items"] if i.get("code") == coverage.CODE} - still
    # A test done today is offered until it is on the submitted claim.
    offers = [scribe.ReviewItem(kind=k, field=fld, message=m, code=test_results.OFFER).model_dump() for k, fld, m in test_results.offers(masked, billing, ai.billing)]
    changed = offers != [i for i in rep["items"] if i.get("code") == test_results.OFFER]
    rep["items"] = [i for i in rep["items"] if i.get("code") != test_results.OFFER] + offers
    rep["items"] = [i for i in rep["items"] if not (i.get("code") == coverage.CODE and i["field"] in found)]
    if found:       # "Disc hemorrhage and an inferior notch": the hemorrhage is in the note now, the question about the notch must not go with it
        rest = said_findings.unasked(coverage.physician_words(masked), ai.findings, final, [i["message"] for i in rep["items"] if i["kind"] in scribe.BLOCKING])
        if rest:
            old = next((i for i in rep["items"] if i["field"] == said_findings.FIELD), None)
            kind, field, message = said_findings.ask([*said_findings.quoted(old["message"]), *rest] if old else rest)
            rep["items"] = [i for i in rep["items"] if i is not old] + [scribe.ReviewItem(kind=kind, field=field, message=message, code=coverage.CODE).model_dump()]
    # The lines of the plan that nobody is told about: judged on the submitted plan and lists, after the other questions.
    asked = [(i["kind"], i["field"], i["message"]) for i in rep["items"] if i["kind"] in scribe.BLOCKING and i.get("code") != plan_lines.CODE]
    plan = [scribe.ReviewItem(kind=k, field=fld, message=m, code=plan_lines.CODE).model_dump()
            for k, fld, m in plan_lines.questions(coverage.physician_words(masked), ai.findings.plan_text, final.plan_text, orders, billing, asked)]
    changed = changed or plan != [i for i in rep["items"] if i.get("code") == plan_lines.CODE]
    rep["items"] = [i for i in rep["items"] if i.get("code") != plan_lines.CODE] + plan
    gone = scribe_final.replaced_fields(ai, medications=medications, orders=orders, billing=billing, follow_up=follow_up)
    if gone or found or changed:       # draft items about AI lines the physician changed or removed are judged again below, on the submitted line
        rep["items"] = [i for i in rep["items"] if i["field"] not in gone]
        blocking = [i for i in rep["items"] if i["kind"] in scribe.BLOCKING]
        valid = {f"{i['kind']}:{i['field'] or '-'}": i["message"] for i in blocking}
        rep["acknowledged"] = {k: valid[k] for k in acknowledged if k in valid}
        rep["open"] = [m for k, m in valid.items() if k not in rep["acknowledged"]]
    lists = scribe_final.review_lists(ai, medications=medications, orders=orders, billing=billing, follow_up=follow_up,
                                      transcript=masked, on_file=on_file, plan=final.plan_text or "", told=told, assessment=final.assessment_text)
    res = scribe_final.resolve(lists, acknowledged)
    findings = [{**i, "id": f"{i['kind']}:{i['field'] or '-'}", "blocking": i["kind"] in scribe.BLOCKING, "category": "finding",
                 "edited": False} for i in rep["items"]]
    rep["acknowledged"] = {**rep["acknowledged"], **res["acknowledged"]}
    rep["open"] = rep["open"] + [i["message"] for i in res["open"]]
    rep["open_items"] = [i for i in findings if i["blocking"] and i["id"] not in rep["acknowledged"]] + res["open"]
    rep["items"] = findings + lists
    rep["stale"] = res["stale"]
    return rep
