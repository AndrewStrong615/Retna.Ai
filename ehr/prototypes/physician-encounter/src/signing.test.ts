import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { defaultScenarios, getPatient } from "./fixtures";
import { emptyState, hydrate, reducer, referenceState, type Action } from "./reducer";
import { blockers } from "./selectors";
import { commitSync, loadDraft, remoteKind, resetSync, storageKey, toRecord, validate } from "./store";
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

/** Save through the compare-and-set and carry the new storage revision into the state, like App does on success. */
const save = (s: State, at = "10:00") => { const r = commitSync(s, at); return { r, s: r.ok ? { ...s, sync: { ...s.sync, rev: r.rev } } : s }; };
const reopen = (patient: "mitchell" | "okafor" = "mitchell") => {
  const l = loadDraft(patient);
  if (l.status !== "ok") throw new Error("expected a saved record, got " + l.status);
  return hydrate(emptyState(patient, 0, defaultScenarios), l.saved);
};

describe("persistence", () => {
  let st: ReturnType<typeof fakeStorage>;
  beforeEach(() => { st = fakeStorage(); install(st); });
  afterEach(() => { delete (globalThis as unknown as { localStorage?: unknown }).localStorage; });

  it("a signed record reloads as signed and read-only, never as an editable draft", () => {
    const base = run(referenceState(), { type: "RESOLVE", id: "follow_up_unclear", choice: 0 });
    const a = save(base);                                      // saved while editable
    expect(a.r.ok).toBe(true);
    let s = run(a.s, { type: "SIGN_SUBMIT" });
    s = reducer(s, { type: "SIGN_DONE", epoch: s.epoch, reqId: s.sign.reqId });
    expect(save(s).r.ok).toBe(true);                           // the signed state is stored on top of the editable one
    const back = reopen();
    expect(back.phase).toBe("signed");
    expect(back.sign.status).toBe("signed");
    expect(reducer(back, { type: "EDIT_FIELD", key: "iop_od", value: "99" })).toBe(back);
  });
  it("missing intake survives save and reload: no invented measurements, signing stays blocked", () => {
    let s = run(referenceState(), { type: "SET_SCENARIO", key: "missingIntake", value: true });
    s = reducer(s, { type: "RESOLVE", id: "follow_up_unclear", choice: 0 });
    expect(blockers(s).map((b) => b.id)).toContain("intake");
    const a = save(s);
    const back = reopen();
    expect(back.scenarios.missingIntake).toBe(true);
    expect(blockers(back).map((b) => b.id)).toContain("intake");
    const e = run(a.s, { type: "MANUAL", field: "iopOd", value: "15" }, { type: "MANUAL", field: "iopOs", value: "16" });
    save(e);
    expect(reopen().manual).toMatchObject({ iopOd: "15", iopOs: "16" });
  });
  it("an unresolved review requirement survives reload and still blocks signing", () => {
    save(referenceState());
    expect(blockers(reopen()).some((b) => b.id.startsWith("review-"))).toBe(true);
  });
  it("storage that throws is reported as a failure, never as a save", () => {
    install(fakeStorage("failing"));
    const r = commitSync(referenceState(), "10:00");
    expect(r.ok).toBe(false);
    if (!r.ok && r.reason === "storage") expect(r.error).toMatch(/NOT saved/);
  });
  it("storage that silently drops the write is caught by the read-back", () => {
    install(fakeStorage("lossy"));
    expect(commitSync(referenceState(), "10:00").ok).toBe(false);
  });
  it("a corrupt or foreign record is invalid as a whole and never half-loaded", () => {
    st.setItem(storageKey("mitchell"), "{not json");
    expect(loadDraft("mitchell").status).toBe("invalid");
    const rec = toRecord(referenceState(), "10:00");
    expect(validate({ ...rec, phase: "signed", draft: null }, "mitchell").status).toBe("invalid");
    expect(validate({ ...rec, patient: "okafor" }, "mitchell").status).toBe("invalid");
    expect(validate({ ...rec, version: 1 }, "mitchell").status).toBe("invalid");
    expect(validate({ ...rec, encounterId: 5 }, "mitchell").status).toBe("invalid");
    expect(validate({ ...rec, manual: { iopOd: 5, iopOs: "", notObtained: false } }, "mitchell").status).toBe("invalid");
    expect(validate(rec, "mitchell").status).toBe("ok");
  });
  it("patients are stored apart: switching loads the target's own record only", () => {
    save(referenceState());
    expect(loadDraft("okafor").status).toBe("none");
  });
  it("switching to a patient with a signed record opens it signed; switching to one without opens an empty encounter", () => {
    const rec = toRecord(signed(), "10:00");
    const s = reducer(referenceState(), { type: "SWITCH", patient: "mitchell", saved: rec });
    expect(s.phase).toBe("signed");
    const o = reducer(s, { type: "SWITCH", patient: "okafor" });
    expect(o.phase).toBe("start");
    expect(o.draft).toBeNull();
    expect(o.patient).toBe("okafor");
    expect(o.sync.encounterId).not.toBe(s.sync.encounterId);
  });
});

describe("compare-and-set: a stale window can never overwrite a newer record", () => {
  let st: ReturnType<typeof fakeStorage>;
  beforeEach(() => { st = fakeStorage(); install(st); });
  afterEach(() => { delete (globalThis as unknown as { localStorage?: unknown }).localStorage; });
  const stored = () => JSON.parse(st.m.get(storageKey("mitchell"))!);
  /** Two windows that both opened the same saved encounter. */
  const twoWindows = () => {
    const first = save(run(referenceState(), { type: "RESOLVE", id: "follow_up_unclear", choice: 0 })).s;
    return { a: reopen(), b: reopen(), first };
  };
  const signIt = (s: State) => { const x = run(s, { type: "SIGN_SUBMIT" }); return reducer(x, { type: "SIGN_DONE", epoch: x.epoch, reqId: x.sign.reqId }); };

  it("A signs; B's stale save is refused as 'signed' and the stored record stays signed and unchanged", () => {
    const { a, b } = twoWindows();
    expect(commitSync(signIt(a), "10:01").ok).toBe(true);
    const before = st.m.get(storageKey("mitchell"));
    const staleEdit = run(b, { type: "EDIT_FIELD", key: "iop_od", value: "99" });
    const r = commitSync(staleEdit, "10:02");
    expect(r).toEqual({ ok: false, reason: "conflict", kind: "signed" });
    expect(st.m.get(storageKey("mitchell"))).toBe(before);
    expect(stored().phase).toBe("signed");
  });
  it("A signs; B's attempt to sign the same encounter is refused", () => {
    const { a, b } = twoWindows();
    expect(commitSync(signIt(a), "10:01").ok).toBe(true);
    expect(commitSync(signIt(b), "10:02")).toEqual({ ok: false, reason: "conflict", kind: "signed" });
  });
  it("A saves a newer draft; B's older save is refused as 'updated' and A's content stays", () => {
    const { a, b } = twoWindows();
    const aEdit = run(a, { type: "EDIT_FIELD", key: "assessment", value: "A's wording" });
    expect(commitSync(aEdit, "10:01").ok).toBe(true);
    const r = commitSync(run(b, { type: "EDIT_FIELD", key: "assessment", value: "B's wording" }), "10:02");
    expect(r).toEqual({ ok: false, reason: "conflict", kind: "updated" });
    expect(stored().draft.fields.assessment.value).toBe("A's wording");
    expect(stored().rev).toBe(a.sync.rev + 1);
  });
  it("two writers holding the same revision: exactly one wins, whatever the order", () => {
    for (const order of [[0, 1], [1, 0]]) {
      st.m.clear();
      const { a, b } = twoWindows();
      const ws = [signIt(a), run(b, { type: "EDIT_FIELD", key: "plan", value: "x" })];
      const results = order.map((i) => commitSync(ws[i], "10:01"));
      expect(results.filter((r) => r.ok)).toHaveLength(1);
      expect(results.filter((r) => !r.ok)).toHaveLength(1);
    }
  });
  it("a demo reset changes the encounter identity: a window from before cannot restore the old record, even unsigned", () => {
    const { a, b } = twoWindows();
    const r = resetSync("mitchell", "start");
    expect(r.ok).toBe(true);
    expect(commitSync(a, "10:03")).toEqual({ ok: false, reason: "conflict", kind: "reset" });
    expect(stored().tombstone).toBe(true);
    const l = loadDraft("mitchell");
    expect(l.status === "none" && l.identity?.mode).toBe("start");
    void b;
  });
  it("a reset also replaces a SIGNED record (explicit), and the signed window then conflicts as 'reset'", () => {
    const { a, b } = twoWindows();
    expect(commitSync(signIt(a), "10:01").ok).toBe(true);
    expect(resetSync("mitchell", "reference").ok).toBe(true);
    expect(commitSync(b, "10:02")).toEqual({ ok: false, reason: "conflict", kind: "reset" });
  });
  it("a record that disappeared after this window read it is a conflict, not a fresh save", () => {
    const { a } = twoWindows();
    st.m.clear();
    expect(commitSync(a, "10:01")).toEqual({ ok: false, reason: "conflict", kind: "reset" });
  });
  it("remoteKind tells windows what another window did, and nothing for their own write", () => {
    const { a } = twoWindows();
    expect(remoteKind(st.m.get(storageKey("mitchell"))!, a.sync)).toBeNull();
    commitSync(run(a, { type: "EDIT_FIELD", key: "plan", value: "x" }), "10:01");
    expect(remoteKind(st.m.get(storageKey("mitchell"))!, a.sync)).toBe("updated");
    const s = signIt(reopen());
    commitSync(s, "10:02");
    expect(remoteKind(st.m.get(storageKey("mitchell"))!, a.sync)).toBe("signed");
    expect(remoteKind(null, a.sync)).toBe("reset");
  });
  it("a window in conflict cannot save or sign, keeps its text, and LOAD_LATEST lists (never merges) its unsaved entries", () => {
    const { a, b } = twoWindows();
    commitSync(signIt(a), "10:01");
    let w = run(b, { type: "EDIT_FIELD", key: "plan", value: "typed in B" }, { type: "CONFLICT", epoch: b.epoch, kind: "signed", source: "remote" });
    expect(w.sync.conflict).toBe("signed");
    expect(w.draft!.fields.plan.value).toBe("typed in B");
    expect(reducer(w, { type: "SAVE_START" })).toBe(w);
    expect(reducer(w, { type: "SIGN_SUBMIT" }).sign.status).not.toBe("submitting");
    expect(blockers(w)[0].id).toBe("conflict");
    w = reducer(w, { type: "CONFLICT", epoch: w.epoch, kind: "updated", source: "remote" });
    expect(w.sync.conflict).toBe("signed");                      // never downgraded
    const l = loadDraft("mitchell");
    if (l.status !== "ok") throw new Error("expected record");
    const loaded = reducer(w, { type: "LOAD_LATEST", saved: l.saved });
    expect(loaded.phase).toBe("signed");
    expect(loaded.sync.conflict).toBeNull();
    expect(loaded.rescued?.some((r) => r.field === "plan" && r.value === "typed in B")).toBe(true);
    expect(loaded.draft!.fields.plan.value).not.toBe("typed in B"); // the other window's record, untouched
  });
  it("late async results cannot reach a signed or switched encounter", () => {
    const s = signed();
    expect(reducer(s, { type: "GEN_DONE", epoch: s.epoch, reqId: s.gen.reqId, draft: getPatient("mitchell").draft, revision: 9 })).toBe(s);
    expect(reducer(s, { type: "SAVE_DONE", epoch: s.epoch, reqId: s.save.reqId, at: "x" })).toBe(s);
    expect(reducer(s, { type: "SAVE_FAILED", epoch: s.epoch, reqId: s.save.reqId, error: "x" })).toBe(s);
  });
});
