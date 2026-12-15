import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { defaultScenarios } from "./fixtures";
import { emptyState, hydrate, reducer, referenceState, type Action } from "./reducer";
import { blockers } from "./selectors";
import { clearDraft, loadDraft, saveDraft, storageKey, toRecord, validate } from "./store";
import type { State } from "./types";

const run = (s: State, ...as: Action[]) => as.reduce(reducer, s);
/** Reference screen -> decision made -> simulated signature accepted. */
function signed(): State {
  let s = run(referenceState(), { type: "RESOLVE", id: "follow_up_unclear", choice: 0 }, { type: "SIGN_SUBMIT" });
  return reducer(s, { type: "SIGN_DONE", epoch: s.epoch, reqId: s.sign.reqId });
}

describe("a signed record is immutable in the reducer", () => {
  it("every clinical mutation leaves the state untouched", () => {
    const s = signed();
    expect(s.phase).toBe("signed");
    const attacks: Action[] = [
      { type: "EDIT_FIELD", key: "iop_od", value: "99" }, { type: "EDIT_FIELD", key: "assessment", value: "changed" },
      { type: "RESOLVE", id: "follow_up_unclear", choice: 1 }, { type: "MANUAL", field: "iopOd", value: "99" }, { type: "NOT_OBTAINED" },
      { type: "EDIT_TRANSCRIPT", text: "x" }, { type: "REVERT_TRANSCRIPT" }, { type: "RECONCILE" },
      { type: "DICTATE_START" }, { type: "DICTATE_PAUSE" }, { type: "DICTATE_FINISH" }, { type: "GEN_RETRY" },
      { type: "REFRESH_REVISION" }, { type: "SAVE_START" }, { type: "SIGN_SUBMIT" },
      { type: "SET_SCENARIO", key: "missingIntake", value: true }, { type: "SET_SCENARIO", key: "signRejection", value: true },
    ];
    for (const a of attacks) expect(reducer(s, a), a.type).toBe(s);
    expect(run(s, ...attacks)).toBe(s);
  });
  it("only navigation, counting and an explicit reset or patient change are allowed", () => {
    const s = signed();
    expect(reducer(s, { type: "SET_TAB", tab: "transcript" }).phase).toBe("signed");
    expect(reducer(s, { type: "RESET" }).phase).toBe("start");
  });
  it("the note is frozen while the signature request is in flight, so what is signed is what is on screen", () => {
    const s = run(referenceState(), { type: "RESOLVE", id: "follow_up_unclear", choice: 0 }, { type: "SIGN_SUBMIT" });
    expect(s.sign.status).toBe("submitting");
    for (const a of [{ type: "EDIT_FIELD", key: "plan", value: "x" }, { type: "MANUAL", field: "iopOs", value: "1" }, { type: "RESOLVE", id: "follow_up_unclear", choice: 2 }] as Action[])
      expect(reducer(s, a)).toBe(s);
  });
});

/** Minimal in-memory localStorage; `failing` makes writes throw (quota / private mode), `lossy` silently drops them. */
function fakeStorage(mode: "ok" | "failing" | "lossy" = "ok") {
  const m = new Map<string, string>();
  return {
    mode, m,
    getItem: (k: string) => m.get(k) ?? null,
    setItem: (k: string, v: string) => { if (mode === "failing") throw new DOMException("full", "QuotaExceededError"); if (mode === "ok") m.set(k, v); },
    removeItem: (k: string) => { m.delete(k); },
  };
}
const install = (st: ReturnType<typeof fakeStorage>) => { (globalThis as unknown as { localStorage: unknown }).localStorage = st; };

describe("persistence", () => {
  let st: ReturnType<typeof fakeStorage>;
  beforeEach(() => { st = fakeStorage(); install(st); });
  afterEach(() => { delete (globalThis as unknown as { localStorage?: unknown }).localStorage; });

  it("a signed record reloads as signed and read-only, never as an editable draft", () => {
    const earlier = run(referenceState(), { type: "RESOLVE", id: "follow_up_unclear", choice: 0 });
    expect(saveDraft(earlier).ok).toBe(true);                 // saved while editable
    const s = signed();
    expect(saveDraft(s).ok).toBe(true);                       // the signed state overwrites the editable one
    const loaded = loadDraft("mitchell");
    expect(loaded.status).toBe("ok");
    if (loaded.status !== "ok") return;
    const back = hydrate(emptyState("mitchell", 0, defaultScenarios), loaded.saved);
    expect(back.phase).toBe("signed");
    expect(back.sign.status).toBe("signed");
    expect(reducer(back, { type: "EDIT_FIELD", key: "iop_od", value: "99" })).toBe(back);
  });
  it("missing intake survives save and reload: no invented measurements, signing stays blocked", () => {
    let s = run(referenceState(), { type: "SET_SCENARIO", key: "missingIntake", value: true });
    s = reducer(s, { type: "RESOLVE", id: "follow_up_unclear", choice: 0 });
    expect(blockers(s).map((b) => b.id)).toContain("intake");
    saveDraft(s);
    const loaded = loadDraft("mitchell");
    if (loaded.status !== "ok") throw new Error("expected a saved record");
    const back = hydrate(emptyState("mitchell", 0, defaultScenarios), loaded.saved);
    expect(back.scenarios.missingIntake).toBe(true);
    expect(blockers(back).map((b) => b.id)).toContain("intake");
    // After the physician enters values, those (and only those) come back.
    let e = run(s, { type: "MANUAL", field: "iopOd", value: "15" }, { type: "MANUAL", field: "iopOs", value: "16" });
    saveDraft(e);
    const l2 = loadDraft("mitchell");
    if (l2.status !== "ok") throw new Error("expected a saved record");
    const b2 = hydrate(emptyState("mitchell", 0, defaultScenarios), l2.saved);
    expect(b2.manual).toMatchObject({ iopOd: "15", iopOs: "16" });
  });
  it("an unresolved review requirement survives reload and still blocks signing", () => {
    const s = referenceState();
    expect(blockers(s).some((b) => b.id.startsWith("review-"))).toBe(true);
    saveDraft(s);
    const l = loadDraft("mitchell");
    if (l.status !== "ok") throw new Error("expected a saved record");
    const back = hydrate(emptyState("mitchell", 0, defaultScenarios), l.saved);
    expect(blockers(back).some((b) => b.id.startsWith("review-"))).toBe(true);
  });
  it("storage that throws is reported as a failure, never as a save", () => {
    install(fakeStorage("failing"));
    const r = saveDraft(referenceState());
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.error).toMatch(/NOT saved/);
  });
  it("storage that silently drops the write is caught by the read-back", () => {
    install(fakeStorage("lossy"));
    expect(saveDraft(referenceState()).ok).toBe(false);
  });
  it("a corrupt or foreign record is invalid as a whole and never half-loaded", () => {
    st.setItem(storageKey("mitchell"), "{not json");
    expect(loadDraft("mitchell").status).toBe("invalid");
    const rec = toRecord(referenceState(), "10:00");
    expect(validate({ ...rec, phase: "signed", draft: null }, "mitchell").status).toBe("invalid");
    expect(validate({ ...rec, patient: "okafor" }, "mitchell").status).toBe("invalid");
    expect(validate({ ...rec, version: 1 }, "mitchell").status).toBe("invalid");
    expect(validate({ ...rec, manual: { iopOd: 5, iopOs: "", notObtained: false } }, "mitchell").status).toBe("invalid");
    expect(validate(rec, "mitchell").status).toBe("ok");
  });
  it("patients are stored apart: switching loads the target's own record only", () => {
    saveDraft(signed());
    expect(loadDraft("okafor").status).toBe("none");
    clearDraft("mitchell");
    expect(loadDraft("mitchell").status).toBe("none");
  });
  it("switching to a patient with a signed record opens it signed; switching to one without opens an empty encounter", () => {
    const rec = toRecord(signed(), "10:00");
    const s = reducer(referenceState(), { type: "SWITCH", patient: "mitchell", saved: rec });
    expect(s.phase).toBe("signed");
    const o = reducer(s, { type: "SWITCH", patient: "okafor" });
    expect(o.phase).toBe("start");
    expect(o.draft).toBeNull();
    expect(o.patient).toBe("okafor");
  });
});
