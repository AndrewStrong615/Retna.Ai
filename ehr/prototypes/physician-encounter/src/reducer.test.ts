import { describe, expect, it } from "vitest";
import { createMockAdapter, scriptText } from "./adapter";
import { getPatient, defaultScenarios } from "./fixtures";
import { reducer, referenceState, type Action } from "./reducer";
import { blockers, finalText, pendingSegments, reviewCount } from "./selectors";
import type { State } from "./types";

const run = (s: State, ...as: Action[]) => as.reduce(reducer, s);
const ticks = (s: State, n: number) => { for (let i = 0; i < n; i++) s = reducer(s, { type: "TICK" }); return s; };
const fresh = (patient: "mitchell" | "okafor" = "mitchell"): State => run(referenceState(patient), { type: "SWITCH", patient });

/** Dictate the whole script, press Finish and let the clock run until the draft request is made. */
function toGenerating(s: State): State {
  s = run(s, { type: "DICTATE_START" });
  const n = getPatient(s.patient).script.length;
  while (s.segs.length < n) s = ticks(s, 1);
  s = run(s, { type: "DICTATE_FINISH" });
  while (s.gen.status !== "running") s = ticks(s, 1);
  return s;
}
async function toDrafted(s: State): Promise<State> {
  s = toGenerating(s);
  const r = await createMockAdapter(0).generateDraft({ patient: s.patient, transcript: finalText(s), scenarios: s.scenarios });
  if (!r.ok) throw new Error(r.message);
  return reducer(s, { type: "GEN_DONE", epoch: s.epoch, reqId: s.gen.reqId, draft: r.draft, revision: r.revision });
}
const resolveAll = (s: State) => run(s, { type: "RESOLVE", id: "follow_up_unclear", choice: 0 });

describe("fixtures", () => {
  it("latest pressure trend point equals today's measurement strip, previous equals last visit", () => {
    for (const k of ["mitchell", "okafor"] as const) {
      const f = getPatient(k), t = f.trend;
      expect(t[t.length - 1]).toMatchObject({ od: f.measurements.iop.od, os: f.measurements.iop.os });
      expect(t[t.length - 2]).toMatchObject({ od: f.profile.lastVisit.iop.od, os: f.profile.lastVisit.iop.os });
    }
  });
  it("reference screen = dictation finished, one outstanding review item, blocked only by that item", () => {
    const s = referenceState();
    expect(s.phase).toBe("drafted");
    expect(reviewCount(s)).toBe(1);
    expect(blockers(s).map((b) => b.id)).toEqual(["review-follow_up_unclear"]);
  });
  it("never populates an undocumented finding", () => {
    const f = referenceState().draft!.fields;
    expect(f.lens_od.value).toBeNull(); expect(f.macula_os.value).toBeNull();
  });
});

describe("dictation and finalization", () => {
  it("a delayed last sentence is in the final draft transcript exactly once", async () => {
    const s = await toDrafted(fresh());
    const text = finalText(s);
    const last = getPatient("mitchell").script.at(-1)!.text;
    expect(text.split(last).length - 1).toBe(1);
    expect(text).toBe(scriptText("mitchell"));
  });
  it("draft creation waits for every pending segment", () => {
    let s = run(fresh(), { type: "DICTATE_START" });
    while (s.segs.length < 6) s = ticks(s, 1);
    s = run(s, { type: "DICTATE_FINISH" });
    expect(pendingSegments(s)).toBeGreaterThan(0);
    expect(s.gen.status).toBe("idle");
    while (pendingSegments(s) > 0) { expect(s.gen.status).toBe("idle"); s = ticks(s, 1); }
    s = ticks(s, 1);
    expect(s.gen.status).toBe("running");
  });
  it("repeated Finish and extra ticks make exactly one draft request", () => {
    let s = toGenerating(fresh());
    const id = s.gen.reqId;
    s = run(s, { type: "DICTATE_FINISH" }, { type: "DICTATE_FINISH" });
    s = ticks(s, 5);
    expect(s.gen.reqId).toBe(id);
    expect(s.clock).toBe(id);
  });
  it("finishing early is refused by the adapter with an actionable message (no improvised draft)", async () => {
    let s = run(fresh(), { type: "DICTATE_START" });
    s = ticks(s, 4); s = run(s, { type: "DICTATE_FINISH" });
    while (s.gen.status !== "running") s = ticks(s, 1);
    const r = await createMockAdapter(0).generateDraft({ patient: "mitchell", transcript: finalText(s), scenarios: defaultScenarios });
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.kind).toBe("unsupported");
  });
  it("generation failure keeps the dictation and retry succeeds", async () => {
    let s = toGenerating({ ...fresh(), scenarios: { ...defaultScenarios, genFailure: true } });
    const t = finalText(s);
    s = reducer(s, { type: "GEN_FAILED", epoch: s.epoch, reqId: s.gen.reqId, kind: "failed", message: "x" });
    expect(s.gen.status).toBe("failed"); expect(finalText(s)).toBe(t);
    expect(blockers(s).map((b) => b.id)).toContain("genfail");
    s = reducer(s, { type: "GEN_RETRY" }); expect(s.gen.status).toBe("running");
    const r = await createMockAdapter(0).generateDraft({ patient: "mitchell", transcript: finalText(s), scenarios: s.scenarios });
    expect(r.ok).toBe(true);
  });
});

describe("late results never leak across encounters", () => {
  it("a draft that arrives after switching patients is ignored", () => {
    const s = toGenerating(fresh());
    const { epoch, gen } = s;
    let n = reducer(s, { type: "SWITCH", patient: "okafor" });
    n = reducer(n, { type: "GEN_DONE", epoch, reqId: gen.reqId, draft: getPatient("mitchell").draft, revision: 1 });
    expect(n.patient).toBe("okafor"); expect(n.draft).toBeNull(); expect(n.phase).toBe("start");
  });
  it("a late save or signature result for the old encounter is ignored", () => {
    let s = run(referenceState(), { type: "SAVE_START" });
    const old = { epoch: s.epoch, reqId: s.save.reqId };
    s = run(s, { type: "RESET" });
    s = reducer(s, { type: "SAVE_DONE", ...old, at: "10:00" });
    expect(s.save.at).toBeNull();
    s = reducer(s, { type: "SIGN_DONE", ...old });
    expect(s.phase).toBe("start");
  });
});

describe("review and edits", () => {
  it("editing one OD field leaves OS and unrelated review items alone, and records the correction", () => {
    let s = referenceState();
    s = run(s, { type: "EDIT_FIELD", key: "cornea_od", value: "Trace edema" });
    const f = s.draft!.fields;
    expect(f.cornea_od).toMatchObject({ value: "Trace edema", source: "physician", originalValue: "Clear" });
    expect(f.cornea_os).toMatchObject({ value: "Clear", source: "dictation" });
    expect(s.draft!.history).toHaveLength(1);
    expect(blockers(s).map((b) => b.id)).toEqual(["review-follow_up_unclear"]);
  });
  it("repeated keystrokes on one field stay one history entry", () => {
    let s = referenceState();
    for (const v of ["T", "Tr", "Tra"]) s = run(s, { type: "EDIT_FIELD", key: "cornea_od", value: v });
    expect(s.draft!.history).toHaveLength(1); expect(s.draft!.history[0].to).toBe("Tra");
  });
  it("confirm, correct and remove are each a real decision; routine follow-ups raise no item", () => {
    expect(blockers(resolveAll(referenceState())).length).toBe(0);
    const corrected = run(referenceState(), { type: "RESOLVE", id: "follow_up_unclear", choice: 1 });
    expect(corrected.draft!.fields.follow_up).toMatchObject({ value: "4 months", source: "physician" });
    expect(blockers(corrected)).toEqual([]);
    const removed = run(referenceState(), { type: "RESOLVE", id: "follow_up_unclear", choice: 2 });
    expect(removed.draft!.fields.follow_up.value).toBeNull(); expect(blockers(removed)).toEqual([]);
    expect(reviewCount(referenceState("okafor"))).toBe(0); // plain "twelve months" needs no confirmation
  });
  it("editing the flagged field is itself the decision; changing it back and forth keeps it resolved by the latest value", () => {
    let s = run(referenceState(), { type: "EDIT_FIELD", key: "follow_up", value: "5 months" });
    expect(blockers(s)).toEqual([]);
    s = run(s, { type: "EDIT_FIELD", key: "follow_up", value: "" });
    expect(s.draft!.review[0].resolution).toMatchObject({ kind: "remove" });
  });
  it("missing assessment cannot be acknowledged away and removal of an unrelated field does not clear it", () => {
    let s = resolveAll(referenceState());
    s = run(s, { type: "EDIT_FIELD", key: "assessment", value: "" });
    expect(blockers(s).map((b) => b.id)).toEqual(["assessment"]);
    s = run(s, { type: "EDIT_FIELD", key: "cornea_od", value: "" });
    expect(blockers(s).map((b) => b.id)).toEqual(["assessment"]);
    s = run(s, { type: "SIGN_SUBMIT" });
    expect(s.sign.status).toBe("idle");
  });
});

describe("transcript changes invalidate the draft", () => {
  it("editing the transcript blocks signing until the physician reconciles or restores", () => {
    let s = resolveAll(referenceState());
    s = run(s, { type: "EDIT_TRANSCRIPT", text: "changed" });
    expect(blockers(s).map((b) => b.id)).toContain("stale-transcript");
    expect(run(s, { type: "RECONCILE" }).draft!.reconciled).toBe(true);
    expect(blockers(run(s, { type: "RECONCILE" }))).toEqual([]);
    expect(blockers(run(s, { type: "REVERT_TRANSCRIPT" }))).toEqual([]);
  });
  it("regeneration re-applies the physician's edits instead of overwriting them", async () => {
    let s = referenceState();
    s = run(s, { type: "EDIT_FIELD", key: "cornea_od", value: "Trace edema" }, { type: "EDIT_TRANSCRIPT", text: "tweak" }, { type: "REVERT_TRANSCRIPT" }, { type: "GEN_RETRY" });
    const r = await createMockAdapter(0).generateDraft({ patient: "mitchell", transcript: scriptText("mitchell"), scenarios: s.scenarios });
    if (!r.ok) throw new Error("x");
    s = reducer(s, { type: "GEN_DONE", epoch: s.epoch, reqId: s.gen.reqId, draft: r.draft, revision: 2 });
    expect(s.draft!.fields.cornea_od.value).toBe("Trace edema"); expect(s.draft!.keptEdits).toBe(1);
  });
});

describe("signing gates", () => {
  const ready = () => resolveAll(referenceState());
  it("is blocked by active dictation, pending text, an open item, a stale revision, and a failed save", () => {
    expect(blockers(ready())).toEqual([]);
    expect(blockers(referenceState()).map((b) => b.id)).toEqual(["review-follow_up_unclear"]);
    expect(blockers({ ...ready(), phase: "dictating" }).map((b) => b.id)).toContain("dictating");
    expect(blockers({ ...ready(), phase: "finalizing" }).map((b) => b.id)).toContain("pending");
    expect(blockers({ ...ready(), serverRevision: 2 }).map((b) => b.id)).toContain("stale-rev");
    expect(blockers({ ...ready(), save: { status: "failed", at: null, reqId: 1 } }).map((b) => b.id)).toContain("savefail");
  });
  it("a double submit makes one request; a rejection keeps the draft and edits", () => {
    let s = run(ready(), { type: "EDIT_FIELD", key: "cornea_od", value: "Trace edema" }, { type: "SIGN_SUBMIT" });
    const id = s.sign.reqId;
    s = run(s, { type: "SIGN_SUBMIT" }); expect(s.sign.reqId).toBe(id); expect(s.clock).toBe(id);
    s = reducer(s, { type: "SIGN_FAILED", epoch: s.epoch, reqId: id, kind: "rejected", message: "no" });
    expect(s.phase).toBe("drafted"); expect(s.draft!.fields.cornea_od.value).toBe("Trace edema");
    s = run(s, { type: "SIGN_SUBMIT" }); expect(s.sign.status).toBe("submitting");
    s = reducer(s, { type: "SIGN_DONE", epoch: s.epoch, reqId: s.sign.reqId }); expect(s.phase).toBe("signed");
  });
  it("a stale revision keeps edits and refresh clears the blocker", () => {
    let s = run(ready(), { type: "EDIT_FIELD", key: "cornea_od", value: "Trace edema" }, { type: "SET_SCENARIO", key: "staleRevision", value: true });
    expect(blockers(s).map((b) => b.id)).toContain("stale-rev");
    s = run(s, { type: "REFRESH_REVISION" });
    expect(blockers(s)).toEqual([]); expect(s.draft!.fields.cornea_od.value).toBe("Trace edema");
  });
  it("the mock adapter itself rejects a stale revision and a scripted rejection", async () => {
    const a = createMockAdapter(0);
    expect(await a.sign({ patient: "mitchell", revision: 1, serverRevision: 2, scenarios: defaultScenarios })).toMatchObject({ ok: false, kind: "stale" });
    expect(await a.sign({ patient: "mitchell", revision: 1, serverRevision: 1, scenarios: { ...defaultScenarios, signRejection: true } })).toMatchObject({ ok: false, kind: "rejected" });
  });
});

describe("next patient", () => {
  it("carries over no medication, review, imaging, transcript or draft state", () => {
    let s = resolveAll(referenceState());
    s = run(s, { type: "IMAGING", patch: { eye: "OS", crossEye: true } }, { type: "SIGN_SUBMIT" });
    s = reducer(s, { type: "SIGN_DONE", epoch: s.epoch, reqId: s.sign.reqId });
    s = run(s, { type: "NEXT_PATIENT" });
    expect(s.patient).toBe("okafor"); expect(s.phase).toBe("start");
    expect(s.draft).toBeNull(); expect(s.segs).toEqual([]); expect(s.imaging).toMatchObject({ eye: "OD", crossEye: false });
    expect(s.counts.decisions).toBe(0); expect(s.selected).toBeNull();
  });
  it("is only possible after signing", () => { expect(run(referenceState(), { type: "NEXT_PATIENT" }).patient).toBe("mitchell"); });
});
