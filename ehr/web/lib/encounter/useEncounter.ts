"use client";
// All state and server calls of one encounter in the workspace. One instance per encounter id (mounted with key=id), and
// every async answer is checked before it is used:
//  - `alive`: the screen still shows this encounter (a late answer for a patient you left changes nothing);
//  - the answer's own encounter_id must equal the requested id;
//  - `genSeq`: only the NEWEST structuring request may fill the draft;
//  - saves are SERIALIZED (one in flight), each carries the revision it was based on and a request id that is reused only to
//    retry that same attempt; an answer that arrives after newer edits does not mark them saved;
//  - `signing`: one signature request at a time; "Signed" only after the server's 200.
// Review state: when the server keeps working drafts (PR 76), the server's own review of the saved content is the authority
// (open items, fingerprints). Until the latest edit has been saved and re-reviewed, the count is provisional and signing is
// blocked. A confirmation is bound to the value it was made about: change the value and it no longer counts.
// Nothing clinical is written to browser storage.
import { useCallback, useEffect, useRef, useState } from "react";
import { claim, errText, leaveTo, noteArrived, role, type Role } from "@/lib/api";
import { useReturn } from "@/lib/useReturn";
import * as srv from "./adapter";
import * as dr from "./drafts";
import { answered } from "./answered";
import { contentKey, useCorrections, type Undo } from "./useCorrections";
import { choiceOf, notPutBack, planSays, withRow, BLOCKING, carry, changedSince, isEmpty, madeUnder, newerChart, recordingOf, reworded, saidSince, type ExamLine, type Unchanged, type Own, type Rx, type Write, type Findings, type Item, type Note } from "./model";
import { readinessOf, reviewInputs, snapshotOf, RECHECK, lateralCodes, type Req, type ServerProblem } from "./readiness";
import { givenToday, warnedAbout } from "./treatments";
import { clock, useSpokenWords } from "./useSpokenWords";
import { useWrongChart } from "./useWrongChart";

export type Gen = { status: "idle" | "processing" | "failed"; error?: string; retryable?: boolean; unknown?: boolean };      // unknown: no answer, the note may be there
export type SignState = { status: "idle" | "submitting" | "rejected" | "stale" | "failed" | "unknown" | "signed"; problems?: string[]; message?: string; claim?: string; code?: string };
export type Mode = "unknown" | "on" | "off";
export type SyncStatus = "none" | "modified" | "saving" | "saved" | "failed" | "conflict";
export type Conflict = { kind: "revision" | "source" | "signed" | "stale_sign" | "remote"; working?: dr.Working | null; current?: number; latestSource?: number };
export type Decision = { item_id: string; decision: dr.DecisionKind; fingerprint: string; scope: string };
export type ItemState = "open" | "confirmed" | "reopened" | "checking";
export type ReviewRow = { id: string; kind: string; field: string | null; message: string; fingerprint: string | null; actions: string[]; category: string; blocking: boolean; code?: string | null; lines?: ExamLine[]; rest?: string[]; own?: Own[]; rx?: Rx[]; write?: Write[]; test?: Item["test"]; tasks?: Item["tasks"]; again?: Item["again"]; state: ItemState; decision?: dr.DecisionKind } & Unchanged;
const IDLE_AFTER_MS = 15000, DEBOUNCE_MS = 1200, POLL_MS = 15000;
const NOTHING: Findings = {};
const FINDING_FIELD = /^[a-z_]+_(od|os)$|^(eom|test_results|assessment_text|plan_text)$/;

const NOTHING_NEW = "The dictated words say nothing new, so your note stays as it is.";

export function useEncounter(id: string) {
  const [me, setMe] = useState<Role | null>(null);
  const [enc, setEnc] = useState<any>(null);
  const [loadError, setLoadError] = useState("");
  const [transcript, setTranscript] = useState("");
  const [made, setMade] = useState("");       // the dictation the note on screen was made from
  const [note, setNote] = useState<Note | null>(null);
  const [base, setBase] = useState<Note | null>(null);          // the AI draft as it was made: "your edit", "restore" and what a new draft would replace are measured against it
  const baseline: Findings = base?.findings ?? NOTHING, baseBilling = base?.billing ?? null;
  // Problems the SERVER reported (the draft's coding check from /process, a refused signature), each bound to the content it was about (readiness.ts)
  const [serverProblems, setServerProblems] = useState<ServerProblem[]>([]);
  const [edits, setEdits] = useState(0);
  const [gen, setGen] = useState<Gen>({ status: "idle" });
  const [sign, setSign] = useState<SignState>({ status: "idle" });
  const [fulfil, setFulfilS] = useState<Set<string> | null>(null);
  const [rescued, setRescued] = useState<{ field: string; value: string | null }[]>([]);
  const [next, setNext] = useState<any>(null);
  const [signedHere, setSignedHere] = useState(false);
  // review decisions (the physician's own), alert acknowledgements, both bound to the value they were made about
  const [decisions, setDecisions] = useState<Decision[]>([]);
  // server persistence
  const [mode, setMode] = useState<Mode>("unknown");
  const [status, setStatus] = useState<SyncStatus>("none");
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [syncError, setSyncError] = useState<{ message: string; retryable: boolean } | null>(null);
  const [conflict, setConflict] = useState<Conflict | null>(null);
  const [review, setReview] = useState<dr.ServerReview | null>(null);
  const [seq, setSeq] = useState(0), [reviewSeq, setReviewSeq] = useState(-1);   // local change counter; the change counter the server's review belongs to
  const [staleSource, setStaleSource] = useState<{ working: dr.Working; mine: { field: string; mine: string; theirs: string }[] } | null>(null);
  const [notice, setNotice] = useState("");
  const [external, setExternal] = useState<Req[]>([]);   // ambient blockers (identity hold, live recording), fed by the workspace
  const alive = useRef(true), genSeq = useRef(0), signing = useRef(false);
  const ownSaves = useRef(new Set<string>());   // the request ids of this window's own saves: what stands on the server under one of them is no other window's change
  const lostMade = useRef<{ text: string; seq: number } | null>(null), makeRef = useRef<(text?: string, producer?: undefined, first?: boolean) => Promise<void>>(async () => {});     // the text whose note was asked for without an answer
  const lostAdd = useRef(0), loadRef = useRef<() => Promise<void>>(async () => {});      // the draft whose added words were sent without an answer
  const making = useRef(false); making.current = gen.status === "processing";
  const noteRef = useRef(note); noteRef.current = note;
  const decRef = useRef(decisions); decRef.current = decisions;
  const fulfilRef = useRef(fulfil); fulfilRef.current = fulfil;
  const modeRef = useRef<Mode>("unknown"); modeRef.current = mode;
  const conflictRef = useRef(conflict); conflictRef.current = conflict;
  const openRef = useRef(false);
  const seqRef = useRef(0), savedSeqRef = useRef(0), revisionRef = useRef(0);
  const saving = useRef<Promise<boolean> | null>(null), pending = useRef<{ requestId: string; seq: number; body: Parameters<typeof dr.putDraft>[1] } | null>(null);
  const reviewRef = useRef<dr.ServerReview | null>(null), retries = useRef(0), timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const tm = useRef({ active: 0, dictation: 0, review: 0, idle: 0, background: 0, manual: 0, lastInput: 0, openedAt: 0, contextMs: null as number | null,
    structMs: null as number | null, startAt: 0, startMs: null as number | null, partialMs: null as number | null, stopAt: 0, finalMs: null as number | null });
  const [secs, setSecs] = useState(0);
  const listeningRef = useRef(false);

  useEffect(() => {
    alive.current = true; setMe(role()); tm.current.openedAt = tm.current.lastInput = performance.now();
    const touched = () => { tm.current.lastInput = performance.now(); };
    addEventListener("pointerdown", touched); addEventListener("keydown", touched);
    return () => { alive.current = false; if (timer.current) clearTimeout(timer.current); removeEventListener("pointerdown", touched); removeEventListener("keydown", touched); };
  }, []);

  // ---- what a decision is bound to ----------------------------------------------------------------------------------
  // The current value of the thing a review item is about. A decision made about one value does not stand for another.
  const scopeOf = (n: Note | null, itemId: string): string => {
    if (!n) return "";
    // Item ids are opaque (several distinct alerts may concern one medication): the server's own category + field say what an item is about.
    const m = reviewRef.current?.items.find((i) => i.item_id === itemId);
    if (m) {
      if (m.category === "alert") return warnedAbout(n, itemId);
      if (m.category === "medication") return JSON.stringify(n.medications);
      if (m.category === "order") return JSON.stringify(n.orders);
      if (m.category === "procedure") return JSON.stringify([n.billing.procedures, n.billing.diagnostics]);
      if (m.category === "follow_up") return n.follow_up ?? "";
      if (m.category === "finding" && m.field) return String(n.findings[m.field] ?? "");
    }
    // Without the physician-draft API (an old server) there is no server item to look up: a decision-support
    // alert ("cds:allergy:...") is about the medication list (or the drugs given today), exactly as decide() records it. Before, its confirmation
    // never matched again and kept reopening.
    if (itemId.startsWith("cds:")) return warnedAbout(n, itemId);
    const field = itemId.split(":").slice(1).join(":");
    if (field in n.findings || FINDING_FIELD.test(field)) return String(n.findings[field] ?? "");
    if (field === "medications") return JSON.stringify(n.medications);
    if (field === "orders") return JSON.stringify(n.orders);
    if (field === "follow_up") return n.follow_up ?? "";
    if (field === "procedures") return JSON.stringify(n.billing.procedures);
    if (field === "diagnostics") return JSON.stringify(n.billing.diagnostics);
    return "";   // chart-side values (technician measurements, chief complaint): not editable here
  };
  const valid = (d: Decision, n: Note | null) => d.decision === "remove" ? isEmpty(n?.findings[d.item_id.split(":").slice(1).join(":")]) : scopeOf(n, d.item_id) === d.scope;

  // ---- local change tracking ---------------------------------------------------------------------------------------------
  const touch = () => {
    seqRef.current++; setSeq(seqRef.current);
    if (modeRef.current === "on" && openRef.current && !conflictRef.current) setStatus((s) => (s === "saving" ? s : "modified"));
  };

  // ---- server working draft: save (serialized) ---------------------------------------------------------------------------------
  const sendable = (n: Note) => decRef.current.filter((d) => valid(d, n)).map(({ item_id, decision, fingerprint }) => ({ item_id, decision, fingerprint }));
  const saveNow = useCallback((background = false): Promise<boolean> => {   // background: the page sends a lost save again by itself, nobody pressed anything
    if (saving.current) return saving.current.then(() => (seqRef.current === savedSeqRef.current && !pending.current && !conflictRef.current) || saveNow(background));
    if (timer.current) { clearTimeout(timer.current); timer.current = null; }
    const run = async (): Promise<boolean> => {
      for (let guard = 0; guard < 20; guard++) {
        const n = noteRef.current;
        if (!n || modeRef.current !== "on" || conflictRef.current || !openRef.current) return false;
        if (seqRef.current === savedSeqRef.current && !pending.current) { setStatus("saved"); return true; }
        // A save whose outcome is unknown is sent AGAIN exactly as it was (same request id); newer edits go in the next round.
        const attempt = pending.current ?? { requestId: dr.uuid(), seq: seqRef.current, body: { source_draft_version: n.draft_version!, expected_revision: revisionRef.current,
          request_id: "", content: dr.contentOf(n, [...(fulfilRef.current ?? [])]), review_decisions: sendable(n) } };
        attempt.body.request_id = attempt.requestId; ownSaves.current.add(attempt.requestId);
        setStatus("saving"); setSyncError(null);
        try {
          const r = await dr.putDraft(id, attempt.body, background);
          if (!alive.current) return false;
          pending.current = null; retries.current = 0;
          revisionRef.current = r.working!.revision; savedSeqRef.current = Math.max(savedSeqRef.current, attempt.seq);
          setSavedAt(r.working!.updated_at); reviewRef.current = r.review; setReview(r.review); setReviewSeq(attempt.seq);
          if (seqRef.current !== attempt.seq) { setStatus("modified"); continue; }   // typed while saving: save again, never mark these as saved
          setStatus("saved"); return true;
        } catch (x) {
          if (!alive.current) return false;
          const e = dr.toError(x);
          if (e.retryable) {   // outcome unknown: keep the attempt, say so, try twice more shortly, then with every look at the server (the poll below)
            pending.current = attempt; setStatus("failed"); setSyncError({ message: e.message, retryable: true });
            if (retries.current++ < 2) timer.current = setTimeout(() => { saveNow(true); }, 4000 * retries.current);
            return false;
          }
          pending.current = null;
          if (e.code === "request_id_reused") continue;   // new id next round
          if (e.code === "invalid_review_decisions") {   // drop only the decisions the server named (it starts each problem with the item id); none matched = drop all
            const named = decRef.current.filter((d) => (e.problems ?? []).some((p) => p.startsWith(d.item_id + ":")));
            const keep = named.length ? decRef.current.filter((d) => !named.includes(d)) : [];
            decRef.current = keep; setDecisions(keep); seqRef.current++; setSeq(seqRef.current);
            setNotice("The server did not accept some confirmations for the current text. Please confirm those items again."); continue; }
          if (e.code === "revision_conflict" && e.working && ownSaves.current.has(e.working.request_id ?? "")) { revisionRef.current = e.working.revision; continue; }   // a save of this window that nobody had heard about
          if (e.code === "revision_conflict") { setConflict({ kind: "revision", working: e.working, current: e.current_revision }); setStatus("conflict"); return false; }
          if (e.code === "source_draft_changed") { setConflict({ kind: "source", working: e.working, latestSource: e.latest_source_draft_version }); setStatus("conflict"); return false; }
          if (e.code === "already_signed" && unsure.current) { signedNow(srv.signedText(sent.current, screen())); return false; }   // by this window's own lost signature
          if (e.code === "already_signed" || e.code === "visit_cancelled") { setConflict({ kind: "signed" }); setStatus("conflict"); return false; }
          if (e.code === "unavailable") { setMode("off"); modeRef.current = "off"; setStatus("none"); return false; }
          setStatus("failed"); setSyncError({ message: e.message + (e.problems?.length ? " " + e.problems.join("; ") : ""), retryable: false }); return false;
        }
      }
      return false;
    };
    const p = run().finally(() => { saving.current = null; });
    saving.current = p; return p;
  }, [id]);   // eslint-disable-line react-hooks/exhaustive-deps

  // debounced autosave: one request after typing pauses, never one per keystroke
  useEffect(() => {
    if (mode !== "on" || !openRef.current || conflict || seq === savedSeqRef.current || !noteRef.current) return;
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => { saveNow(); }, DEBOUNCE_MS);
    return () => { if (timer.current) clearTimeout(timer.current); };
  }, [seq, mode, conflict, saveNow]);

  // ---- loading and resuming -------------------------------------------------------------------------------------------------------
  const applyWorking = (ai: Note, w: dr.Working, body: dr.DraftBody) => {
    const n: Note = { ...ai, findings: { ...ai.findings, ...w.content.findings }, billing: w.content.billing, orders: w.content.orders, medications: w.content.medications, follow_up: w.content.follow_up, treatments: w.content.treatments ?? ai.treatments, told: w.content.told?.length ? w.content.told : ai.told };
    const ds: Decision[] = w.review_decisions.map((d) => ({ item_id: d.item_id, decision: d.decision, fingerprint: d.fingerprint, scope: scopeOf(n, d.item_id) }));
    revisionRef.current = w.revision; setSavedAt(w.updated_at); setReview(body.review); reviewRef.current = body.review;
    // The follow-ups this visit completes are part of the working copy. An empty saved list is a decision ("completes none"), not "nothing saved":
    // it replaces the appointment's default. The default stays only when no working copy is applied.
    if (Array.isArray(w.content.fulfilled_recalls)) { const f = new Set(w.content.fulfilled_recalls); fulfilRef.current = f; setFulfilS(f); }
    return { n, ds };
  };
  const load = useCallback(async (restoreDraft = true) => {
    try {
      const e = await srv.getEncounter(id);
      if (!alive.current) return;
      if (e.encounter_id !== id) throw new Error("The server answered for a different encounter. Nothing was shown.");
      tm.current.contextMs ??= Math.round(performance.now() - tm.current.openedAt);
      chartSeq.current++; setEnc(e); setLoadError(""); setMe(role());   // again: a new browser tab knows its role only after the first answer
      const isOpen = ["queued", "in-progress"].includes(e.status);
      openRef.current = isOpen && !signedHereRef.current;
      const dflt: string[] = (e.context?.recalls ?? []).filter((r: any) => r.booked_for_this_visit).map((r: any) => r.recall_id);   // the appointment's own default
      setFulfilS((cur) => cur ?? new Set(dflt));
      const d = [...(e.notes ?? [])].reverse().find((n: any) => n.kind === "ai_draft");
      if (restoreDraft && d && isOpen && !noteRef.current) {
        let n: Note = { ...d.content, draft_version: d.version, sent_to_llm: d.content.sent_to_llm ?? "" };
        let ds: Decision[] = [], found = false, resumed = false;
        if (role() === "provider" && modeRef.current !== "off") {
          try {
            const body = await dr.getDraft(id);
            if (!alive.current) return;
            setMode("on"); modeRef.current = "on"; found = true;
            if (body.working && !body.stale_source) { const a = applyWorking(n, body.working, body); n = a.n; ds = a.ds; resumed = true; savedSeqRef.current = seqRef.current; setReviewSeq(seqRef.current); setStatus("saved"); }
            else if (body.working && body.stale_source) {   // saved edits belong to an EARLIER AI draft: shown, never applied
              revisionRef.current = body.working.revision;
              setStaleSource({ working: body.working, mine: dr.diffContent(body.working.content, dr.contentOf(n, [...(fulfilRef.current ?? dflt)])) });
            }
          } catch (x) {
            const er = dr.toError(x);
            if (er.code === "unavailable") { setMode("off"); modeRef.current = "off"; } else { setSyncError({ message: er.message, retryable: true }); }
          }
        }
        setBase(d.content); setServerProblems(draftProblems(d.content)); setTranscript((t) => carry(t, "", d.transcript ?? "")); setMade(d.transcript ?? ""); setDecisions(ds); decRef.current = ds; noteRef.current = n; setNote(n);
        // a draft that has no saved working copy yet is saved at once (unchanged), so the server can review it and give each item its identity
        if (found && modeRef.current === "on" && !resumed) { savedSeqRef.current = -1; touch(); setTimeout(() => { saveNow(); }, 0); }
      }
      return e;
    } catch (x) { if (alive.current) setLoadError(errText(x)); }
  }, [id]);   // eslint-disable-line react-hooks/exhaustive-deps
  const signedHereRef = useRef(false);
  // The chart around the note (allergies, measurements, images' owner) can change while this screen is open: read again on coming back to the
  // window, with every new draft and when the signing window opens. The note is never touched. Sign re-checks allergies on the server anyway.
  const chartSeq = useRef(0);
  const refreshChart = useCallback(async (background = false): Promise<any> => {   // background: the page asks by itself, nobody is at work
    const mine = ++chartSeq.current;   // a slower, older answer never replaces a newer one
    const still = () => alive.current && openRef.current && !signing.current;
    if (!still()) return;
    try { const e = await srv.getEncounter(id, background); if (still() && mine === chartSeq.current && e.encounter_id === id && ["queued", "in-progress"].includes(e.status)) setEnc((old: any) => newerChart(old, e, fulfilRef.current)); return e; } catch { /* what is shown stays */ }
  }, [id]);
  useReturn(() => void refreshChart());
  // the coding problems /process reported for an AI draft, bound to that draft's own codes
  // a side-modifier message says the code is a lateral procedure: that stays true for this visit, so a fresh draft that
  // no longer reports it (because it was fixed) keeps the rule live for every line of that code
  function withSides(cur: ServerProblem[], next: ServerProblem[]): ServerProblem[] {
    const have = lateralCodes(next);
    return [...next, ...cur.filter((p) => { const c = [...lateralCodes([p])][0]; return c && !have.has(c); })];
  }
  function draftProblems(c: any): ServerProblem[] { return (c?.problems ?? []).map((t: string) => ({ text: String(t), scope: "billing" as const, snapshot: c.billing ? snapshotOf(c as Note, "billing") : "", from: "draft" as const })); }
  const [shown, setShown] = useState(false);       // what the server had for this visit is on the screen
  useEffect(() => { if (id) load().then(() => alive.current && setShown(true)); else setLoadError("No encounter selected."); }, [id, load]);
  const open = !!enc && !signedHere && ["queued", "in-progress"].includes(enc.status);
  openRef.current = open;
  const provider = me === "provider";
  const words = useSpokenWords({ id, on: shown && open && provider && enc.provider_id === claim("sub"), text: transcript, made, version: note?.draft_version ?? 0, barred: !!recordingOf(base), notes: enc?.notes, loaded: enc?.words_revision, setText: setTranscript });
  // the words speak of somebody else than the patient on the screen: asked before a note is made of them
  const whose = useWrongChart({ id, on: !!open && !!provider && enc?.provider_id === claim("sub") && !recordingOf(base) && sign.status !== "submitting", text: transcript, words, version: note?.draft_version ?? 0, chart: () => refreshChart() }), whoseRef = useRef(whose); whoseRef.current = whose;

  // other windows: a light background poll tells this one early (the revision check at save/sign remains the guard)
  useEffect(() => {
    if (mode === "off" || !open) return;
    const t = setInterval(async () => {
      if (modeRef.current !== "on" && !lostMade.current) return;      // before the first note there is nothing to look for, except that note itself
      const g = genSeq.current;
      if (making.current || saving.current || signing.current || conflictRef.current || document.visibilityState !== "visible") return;
      // A save of this window has no answer yet: it is sent again (it is stored once), and that answer says how things stand. Without this, the page's own save looked like another window's.
      if (pending.current) { void saveNow(true); return; }
      try {
        const b = await dr.getDraft(id, true);
        if (!alive.current || pending.current || saving.current || signing.current || conflictRef.current || g !== genSeq.current) return;   // g: this window made or added to the note meanwhile
        if (unsure.current && ["signed", "billed"].includes(b.encounter_status)) signedNow(srv.signedText(sent.current, screen()));
        else if (["signed", "billed", "cancelled"].includes(b.encounter_status)) setConflict({ kind: "signed" });
        // the answer to this window's own words got lost, but they arrived: load that note, unless something was typed since (then it is a conflict like any other)
        // the same for a note this window asked for: the server says whether the newer one is that note
        else if (lostMade.current && b.latest_source_draft_version != null && b.latest_source_draft_version > (noteRef.current?.draft_version ?? 0) && seqRef.current === lostMade.current.seq) {
          const lost = lostMade.current, ours = await noteArrived(id);
          if (!alive.current || making.current || lostMade.current !== lost) return;
          if (ours && seqRef.current === lost.seq) await makeRef.current(lost.text);
          else { lostMade.current = null; if (!noteRef.current) await makeRef.current(lost.text, undefined, true); }   // another window's: shown when there is no note here yet, else the next look asks. Nothing written since is replaced unasked
        }
        else if (lostAdd.current && b.working && b.latest_source_draft_version === lostAdd.current + 1 && noteRef.current?.draft_version === lostAdd.current && seqRef.current === savedSeqRef.current && b.working.source_draft_version === b.latest_source_draft_version) {
          making.current = true; setGen({ status: "processing" }); setAdding(true);       // nothing can be typed into the note that is about to be replaced
          const from = lostAdd.current; await loadRef.current();
          if (!alive.current) return;
          setGen({ status: "idle" }); setAdding(false);
          if (noteRef.current?.draft_version === from + 1) { lostAdd.current = 0; setRescued([]); setFailed({ why: "", said: "" }); setNotice("The words were added; only the answer had got lost."); } }   // else: could not be read, the next look tries again

        else if (b.latest_source_draft_version != null && noteRef.current?.draft_version != null && b.latest_source_draft_version > noteRef.current.draft_version) { setConflict({ kind: "source", working: b.working, latestSource: b.latest_source_draft_version }); setStatus("conflict"); }
        else if (b.working && b.working.revision > revisionRef.current && ownSaves.current.has(b.working.request_id ?? "")) revisionRef.current = b.working.revision;
        else if (b.working && b.working.revision > revisionRef.current) { setConflict({ kind: "remote", working: b.working, current: b.working.revision }); setStatus("conflict"); }
      } catch { /* a poll that fails says nothing */ }
    }, POLL_MS);
    return () => clearInterval(t);
  }, [mode, open, id]);

  // ---- timing (sent with the signature, no PHI) ----------------------------------------------------------------------------------
  const setListening = (v: boolean) => { listeningRef.current = v; };
  useEffect(() => {
    const t = setInterval(() => {
      if (!openRef.current || role() !== "provider") return;
      const c = tm.current;
      if (document.visibilityState !== "visible") c.background++;
      else if (listeningRef.current) c.dictation++;
      else if (performance.now() - c.lastInput < IDLE_AFTER_MS) setSecs(++c.active);
      else c.idle++;
      if (noteRef.current) c.review++;
    }, 1000);
    return () => clearInterval(t);
  }, []);
  const onCommit = useCallback((t: string) => {
    const c = tm.current;
    if (c.stopAt && c.finalMs == null) c.finalMs = Math.round(performance.now() - c.stopAt);
    setTranscript((s) => (s ? s + " " : "") + t);
  }, []);

  // ---- structuring ------------------------------------------------------------------------------------------------------------
  // `producer` (ambient conversation): the AI draft comes from POST /ambient/v1/sessions/{sid}/finalize instead of /process; every
  // step after it (review, durable working draft, conflicts, signing) is the same. `textOverride` = the conversation as this window heard it (after a reload
  // only its last part, or nothing), so the box takes the text the server made the note from. Words typed or dictated beside the conversation are not in it: they stay.
  // `first`: nobody pressed anything, so another window's note is loaded, never replaced.
  const structure = useCallback(async (textOverride?: string, producer?: () => Promise<Note>, first = false) => {
    const text = typeof textOverride === "string" ? textOverride : transcript;
    if ((!producer && (!text.trim() || recordingOf(base))) || gen.status === "processing" || sign.status === "submitting") return;
    if (!producer && whoseRef.current.holds) return whoseRef.current.want(first ? "auto" : "make");      // first the question whose words these are
    const mine = ++genSeq.current;
    setGen({ status: "processing" });
    const t0 = performance.now();
    try {
      const there = first && !lostMade.current ? await srv.getEncounter(id) : null;   // signed or cancelled elsewhere: the server refuses below, and the page says so with the words kept
      if (there && ["queued", "in-progress"].includes(there.status) && there.notes?.some((x: any) => x.kind === "ai_draft")) {
        if (!alive.current || mine !== genSeq.current) return;
        await load();
        if (!noteRef.current) throw Object.assign(new Error("A note was already made in another window, but it could not be read. Reload the page."), { retryable: false });
        setGen({ status: "idle" }); return setNotice("A note was already made in another window; it is shown here.");
      }
      if (!producer) await words.flush(3000);   // kept as they stand now: should this page end before the answer comes, no older wording comes back beside the note
      setNotice((x) => (x === NOTHING_NEW ? "" : x));
      // A note stands here already: what the physician changed or confirmed in it stays (backend/app/additions.py, keep), so it is saved first, and the server adds the new words to exactly that.
      const again = !producer && !!noteRef.current && modeRef.current === "on";
      if (again && (!await saveNow() || seqRef.current !== savedSeqRef.current)) {
        if (!alive.current || mine !== genSeq.current) return;
        return setGen(conflictRef.current ? { status: "idle" } : { status: "failed", error: "Your latest changes could not be saved, so no new note was made", retryable: true });
      }
      const asked = seqRef.current;      // whatever is written into the note after this is not replaced without a question
      const sent = pressed.current.filter((s) => text.includes(s));      // one pressed while the note is being made stays for the next one
      const n = await (producer ? producer() : srv.structure(id, text, sent, again ? revisionRef.current : undefined, whoseRef.current.ok(), words.known()).catch((x) => { lostMade.current = dr.unknown(x) ? { text, seq: asked } : null; throw x; }));
      lostMade.current = null;
      if (!alive.current || mine !== genSeq.current) return;
      tm.current.structMs = Math.round(performance.now() - t0);
      if (producer) {
        const heard = (await refreshChart())?.notes?.find((x: any) => x.version === n.draft_version && x.kind === "ai_draft")?.transcript ?? text;
        if (!alive.current || mine !== genSeq.current) return;
        setTranscript((t) => carry(t, madeUnder(made, base, n), heard)); setMade(heard);
      } else {      // the rows of a pressed instruction stand in the note as they were shown: its sentence is no dictated text any more
        const reads = (n as { transcript?: string }).transcript ?? text; delete (n as { transcript?: string }).transcript; pressed.current = pressed.current.filter((s) => !sent.includes(s));
        if (reads !== text) setTranscript((t) => (t.startsWith(text) ? reads + t.slice(text.length) : carry(t, text, reads)));
        setMade(reads); void refreshChart();
      }
      const { kept, ...draft } = n as Note & { kept?: Parameters<typeof applyWorking>[2] };
      if (kept?.working) {      // the note as the physician has it, with the new words in it, is saved already
        const a = applyWorking(draft, kept.working, kept), same = draft.draft_version === noteRef.current!.draft_version;
        if (same) setNotice(NOTHING_NEW);
        noteRef.current = a.n; setNote(a.n); setBase(draft); decRef.current = a.ds; setDecisions(a.ds); setServerProblems((cur) => withSides(cur, draftProblems(draft)));
        setRescued([]); setGen({ status: "idle" }); setSign({ status: "idle" }); setStaleSource(null); pending.current = null;
        seqRef.current++; savedSeqRef.current = seqRef.current; setSeq(seqRef.current); setReviewSeq(seqRef.current); if (!same) setAddedAt(seqRef.current); setStatus("saved");
        return;
      }
      const gone = notPutBack(noteRef.current, n); if (gone.length) setNotice(`From your own plan, not in the new note: ${gone.join("; ")}. Please check.`);
      setBase(n); setServerProblems((cur) => withSides(cur, draftProblems(n))); noteRef.current = n; setNote(n); setDecisions([]); decRef.current = [];  setEdits(0); setRescued([]); setGen({ status: "idle" });
      setSign({ status: "idle" }); setReview(null); reviewRef.current = null; setReviewSeq(-1); setStaleSource(null); pending.current = null;
      // a new AI draft: the first copy is saved at once so the server can review it (same counter, new source version)
      seqRef.current++; setSeq(seqRef.current); if (modeRef.current !== "off") { if (modeRef.current === "unknown") { try { await dr.getDraft(id); setMode("on"); modeRef.current = "on"; } catch (x) { if (dr.toError(x).code === "unavailable") { setMode("off"); modeRef.current = "off"; } } } if (modeRef.current === "on") { setStatus("modified"); saveNow(); } }
    } catch (x: any) {
      if (!alive.current || mine !== genSeq.current) return;
      if (!producer && x?.detail?.code === "wrong_chart") { setGen({ status: "idle" }); return whoseRef.current.refused(x.detail.marks, first ? "auto" : "make"); }      // nothing was made: the question stands over the words
      if (!producer && x?.status === 409 && x.detail?.code === "revision_conflict") {      // another window saved or made a note meanwhile: nothing was made here
        const e = dr.toError(x); setGen({ status: "idle" }); setConflict({ kind: "revision", working: e.working, current: e.current_revision }); return setStatus("conflict");
      }
      setGen({ status: "failed", error: errText(x), unknown: dr.unknown(x), retryable: x?.detail?.retryable ?? x?.retryable ?? true });
      if (producer) throw x;
    }
  }, [id, transcript, made, base, gen.status, sign.status, saveNow, load]);
  makeRef.current = structure;

  // ---- an instruction to the visit assistant was pressed (backend/app/told.py) ---------------------------------------------------------
  const pressed = useRef<string[]>([]);                                            // before there is a note: they stand in the dictated text, and their rows are filed when it is made
  /** With a note the rows go into it at once, as if the physician had typed them. "text": the sentence has to be read like dictated words. */
  const tell = async (words: string, after: string): Promise<"filed" | "there" | "text"> => {
    if (!noteRef.current) { pressed.current = [...pressed.current.filter((s) => s !== words), words]; return "text"; }
    if (modeRef.current !== "on") return "text";
    for (let n = 0; n < 3; n++) {
      const seen = seqRef.current, { rows } = await srv.told(id, words, noteRef.current, after);
      if (!alive.current || !rows.length) return "text";
      if (seen !== seqRef.current) continue;                                       // the note was changed meanwhile: it may hold this by now
      if (!canEdit.current) throw new Error("The note cannot be changed right now. Press again in a moment.");
      const add = rows.filter((r) => !r.there);
      mutate((x) => add.reduce(withRow, { ...x, told: [...(x.told ?? []).filter((s) => s !== words), words] }));
      if (!noteRef.current?.told?.includes(words)) throw new Error("The note cannot be changed right now. Press again in a moment.");
      return add.length ? "filed" : "there";
    }
    throw new Error("The note is being changed. Press again in a moment.");
  };

  /** A fact about the patient (lib/assistant/useFacts.ts) stands among the told sentences of the note, where every drug check reads it; on = false takes it out. False: not possible right now. */
  const noteFact = (words: string, on: boolean): boolean => {
    if (!noteRef.current || modeRef.current !== "on" || !canEdit.current) return false;
    if (!!noteRef.current.told?.includes(words) !== on) mutate((x) => ({ ...x, told: [...(x.told ?? []).filter((s) => s !== words), ...(on ? [words] : [])] }));
    return !!noteRef.current.told?.includes(words) === on;
  };

  /** The ticked rows of the doctor's own plan, exactly as they stood on its card (backend/app/own_plans.py). Each brings its own entry for `told`. */
  const fileOwn = (rows: { row: srv.FiledRow; told: string }[]) => {
    if (modeRef.current !== "on" || !canEdit.current) throw new Error("The note cannot be changed right now. Press again in a moment.");
    const all = rows.map((r) => r.told);
    mutate((x) => rows.map((r) => r.row).reduce(withRow, { ...x, told: [...(x.told ?? []).filter((s) => !all.includes(s)), ...all] }));
    if (!all.every((s) => noteRef.current?.told?.includes(s))) throw new Error("The note cannot be changed right now. Press again in a moment.");
  };

  // ---- words said after the note was made: added to it, nothing else changes (backend/app/additions.py) -----------------------------
  // Everything on screen is saved first, so the server adds to exactly this note. What fails leaves the note and the words where they are.
  const [addedAt, setAddedAt] = useState(-1);                                       // the change counter right after an addition: "nothing new" is only true until the next edit
  const [failed, setFailed] = useState({ why: "", said: "" }), [adding, setAdding] = useState(false);
  const addWords = useCallback(async () => {
    const said = saidSince(transcript, made);
    if (!said && modeRef.current === "on") return setNotice("No new words were heard, so nothing was added.");
    if (modeRef.current !== "on" || !said || changedSince(transcript, made) || recordingOf(base) || gen.status === "processing" || signing.current || conflictRef.current || !openRef.current) return;
    if (whoseRef.current.holds) return whoseRef.current.want("add");
    const mine = ++genSeq.current, t0 = performance.now(), stop = (why: string) => { if (alive.current && mine === genSeq.current) { setGen({ status: "idle" }); setAdding(false); setFailed({ why, said }); } };
    setGen({ status: "processing" }); setFailed({ why: "", said: "" }); setNotice(""); setAdding(true);
    if (!await saveNow() || seqRef.current !== savedSeqRef.current) return stop(conflictRef.current ? "" : "Your latest edits could not be saved, so the words were not added yet. Try again.");
    await words.flush(3000);
    try {
      const r = await dr.addWords(id, { transcript, draft_version: noteRef.current!.draft_version!, working_revision: revisionRef.current, chart_ok: whoseRef.current.ok(), known: words.known() });
      if (!alive.current || mine !== genSeq.current) return;
      tm.current.structMs = Math.round(performance.now() - t0);
      const a = applyWorking({ ...r.draft, sent_to_llm: r.draft.sent_to_llm ?? "" }, r.working!, r);
      noteRef.current = a.n; setNote(a.n); setBase(r.draft); setMade(transcript); decRef.current = a.ds; setDecisions(a.ds);
      setServerProblems((cur) => withSides(cur, draftProblems(r.draft))); setSign({ status: "idle" }); setStaleSource(null); pending.current = null;
      seqRef.current++; savedSeqRef.current = seqRef.current; setSeq(seqRef.current); setReviewSeq(seqRef.current); setAddedAt(seqRef.current); setStatus("saved"); setGen({ status: "idle" }); setAdding(false);
      void refreshChart();
    } catch (x: any) {
      if (!alive.current || mine !== genSeq.current) return;
      const e = dr.toError(x), code = x?.detail?.code;
      if (code === "wrong_chart") { stop(""); return whoseRef.current.refused(x.detail.marks, "add"); }
      if (code === "revision_conflict") { setConflict({ kind: "revision", working: e.working, current: e.current_revision }); setStatus("conflict"); return stop(""); }
      if (code === "source_draft_changed") { setConflict({ kind: "source", working: e.working, latestSource: e.latest_source_draft_version }); setStatus("conflict"); return stop(""); }
      if (x?.status === 409 && !code) { setConflict({ kind: "signed" }); setStatus("conflict"); return stop(""); }   // signed or cancelled meanwhile
      if (dr.unknown(x)) lostAdd.current = noteRef.current!.draft_version!;
      stop(dr.unknown(x) ? "The server did not answer, so it is not known yet whether these words were added. They are never added twice."
        : x?.detail?.scribe_error ? `The words could not be added. ${x.detail.message}` : x?.status === 404 && !code ? "This server cannot add words to a note yet: make the note again." : `The words could not be added. ${errText(x)}`);
    }
  }, [id, transcript, made, base, gen.status, saveNow]);   // eslint-disable-line react-hooks/exhaustive-deps

  // ---- editing ------------------------------------------------------------------------------------------------------------------------
  // hold: a new draft was asked for and only waits for the last dictated words. It would replace whatever is typed into this one meanwhile.
  const [hold, setHold] = useState(false);
  const editable = open && provider && !hold && gen.status !== "processing" && sign.status !== "submitting";
  const canEdit = useRef(editable); canEdit.current = editable;
  const mutate = (fn: (n: Note) => Note) => { if (!editable || signing.current || making.current) return; setEdits((c) => c + 1); const n = noteRef.current && fn(noteRef.current); if (n) { noteRef.current = n; setNote(n); touch(); } };
  const setField = (k: string, v: string) => mutate((n) => ({ ...n, findings: { ...n.findings, [k]: v || null } }));
  const upd = (fn: (n: Note) => Note) => mutate(fn);
  // Same lock as every other field: while a signature is on its way (and while a draft is being made) the choice cannot change, so what is signed is what was shown.
  const setFulfil = (f: Set<string>) => { if (!editable || signing.current || making.current) return; setFulfilS(f); fulfilRef.current = f; touch(); };
  const setText = (t: string, manual = true) => { if (manual) tm.current.manual++; setTranscript(t); };
  const flush = () => { if (modeRef.current === "on" && seqRef.current !== savedSeqRef.current) saveNow(); };   // leaving a field saves now

  // prescriptions or the drugs given today changed: the same allergy / drug-disease checks the server applies at Sign
  const medKey = JSON.stringify(note && [note.medications, givenToday(note), note.told]), chartKey = [...(enc?.context?.allergies ?? []), ...(enc?.context?.problems ?? [])].map((a: any) => a.allergy_id ?? a.problem_id).join();
  useEffect(() => {
    if (!note || !open) return;
    let newest = true;   // the answer about an earlier list may come late, after the newer one
    const t = setTimeout(() => srv.checkMeds(id, note)
      .then((stop) => alive.current && newest && setNote((n) => n && { ...n, alerts: [...n.alerts.filter((a) => a.severity !== "stop"), ...stop] })).catch(() => {}), 400);
    return () => { newest = false; clearTimeout(t); };
  }, [medKey, chartKey, note?.draft_version]);   // eslint-disable-line react-hooks/exhaustive-deps

  // ---- review: what is open, what is confirmed, what is being re-checked -------------------------------------------------------
  // With server drafts the server's review of the SAVED note is the authority: its items (with the server's own fingerprints and the
  // actions it allows), which decisions are resolved, and what is still open. Nothing is computed locally except "this is not saved yet".
  const inSync = mode === "on" && status === "saved" && seq === savedSeqRef.current && reviewSeq === savedSeqRef.current && !!review;
  type Src = { id: string; kind: string; field: string | null; message: string; fingerprint: string | null; actions: string[]; category: string; blocking: boolean; code?: string | null; lines?: ExamLine[]; rest?: string[]; own?: Own[]; rx?: Rx[]; write?: Write[]; test?: Item["test"]; tasks?: Item["tasks"]; again?: Item["again"] } & Unchanged;
  const FIELDY = (f: string | null) => !!f && FINDING_FIELD.test(f);
  const meds = JSON.stringify(note?.medications ?? []);
  const sourceItems: Src[] = mode === "on" && review
    ? review.items.map((i) => ({ id: i.item_id, kind: i.kind, field: i.field, message: i.message, fingerprint: i.fingerprint, actions: i.actions, category: i.category, blocking: i.blocking, code: i.code ?? null, lines: i.lines, rest: i.rest, own: i.own, rx: i.rx, write: i.write, test: i.test, tasks: i.tasks, again: i.again, last: i.last, out: i.out }))
    : [...(note?.review ?? []).map((i) => ({ id: `${i.kind}:${i.field ?? "-"}`, kind: i.kind, field: i.field, message: i.message, fingerprint: null, actions: FIELDY(i.field) ? ["confirm", "correct", "remove"] : ["confirm"], category: FIELDY(i.field) ? "finding" : "other", blocking: BLOCKING.includes(i.kind), code: i.code ?? null })),
      ...(note?.alerts ?? []).filter((a) => a.severity === "stop").map((a) => ({ id: a.id, kind: "alert", field: null, message: a.message, fingerprint: null, actions: ["confirm"], category: "alert", blocking: true }))];
  const rows: ReviewRow[] = sourceItems.filter((i) => i.blocking).map((it) => {
    const d = decisions.find((x) => x.item_id === it.id);
    const sd = review?.decisions.find((x) => x.item_id === it.id);
    let state: ItemState = "open";
    if (mode === "on") { if (d && !inSync) state = "checking"; else if (sd?.status === "resolved") state = "confirmed"; else if (sd?.status === "reopened") state = "reopened"; }
    else if (d && valid(d, note)) state = "confirmed";
    else if (d) state = "reopened";
    else if (it.kind !== "alert" && FIELDY(it.field) && isEmpty(note?.findings[it.field!]) && !isEmpty(baseline[it.field!]) && it.kind !== "contradiction") state = "confirmed";   // old server only: a removed finding has nothing left to question
    return { ...it, state, decision: d?.decision };
  });
  const softItems = sourceItems.filter((i) => !i.blocking);
  // review items + the assessment gap: one pure function (readiness.ts reviewInputs), never dropping a blocker
  const ri = reviewInputs(note, inSync, review, rows);
  const { noAssessment, openCount } = ri;
  const checking = mode === "on" && !!note && !inSync && !conflict;
  // Words said or typed after the note was made are in no note yet. They are never dropped silently: they count as unsaved work, and signing asks for a
  // decision (make the note again, or leave them out).
  const since = open && provider && note ? saidSince(transcript, made) : "";
  const leaveOut = () => setTranscript(made);
  const changed = !!since && changedSince(transcript, made), instead = changed ? reworded(transcript, made) : "";
  const fromRecording = !!recordingOf(base);   // then new words are written into the note by hand (model.recordingOf)
  const more: Req[] = since ? [{ id: "clinical:dictated_more", group: "clinical", fix: "dictation", message: changed ? "The dictation was changed after this note was made" + (instead ? `: “${instead}”` : ".") : `Not in this note yet: “${since}”` + (fromRecording ? " This note was made from the conversation: write into it what belongs there." : "") }] : [];
  if (note && words.other) more.push({ id: "clinical:words_elsewhere", group: "clinical", fix: "none", message: `Other words were dictated for this visit at ${clock(words.other.saved_at)}, in another window. They are in no note: bring them in at the dictation.` });
  const addError = failed.said === since ? failed.why : "";                      // about those words only
  const canAdd = open && provider && !!note && mode === "on" && !changed && !fromRecording && !conflict;   // otherwise the words are added by making the note again
  // what a new draft would replace, also when it was corrected before this page was opened (the count of this window's edits forgets that)
  const corrections = note && base ? dr.diffContent(dr.contentOf(note, []), dr.contentOf(base, [])).length : 0;
  const dirty = open && ((!words.saved && (!!since || (!note && transcript.trim().length > 0))) || (mode === "on" ? !!note && (seq !== savedSeqRef.current || status === "failed") : (!!note && (edits > 0 || decisions.length > 0))));

  // ---- signing readiness: the ONE answer the panel, the action bar and the Sign button all show (readiness.ts) ----------------------
  const saveBlocked = mode === "on" && (status === "failed" || status === "saving" || status === "modified") ? (status === "failed" ? "Your edits could not be saved. Retry the save." : "Saving your latest edit…") : null;
  const readiness = readinessOf({ note, provider: me === "provider", open, generating: gen.status === "processing", checking: checking && status !== "failed", conflict: !!conflict, stale: sign.status === "stale",
    submitting: sign.status === "submitting", adding, saveBlocked, openReview: ri.openReview, assessmentMissing: ri.assessmentMissing, serverProblems, fulfilled: [...(fulfil ?? [])], external: [...external, ...more] });
  // "Check again when I sign": the physician believes a server-reported problem no longer applies (e.g. something outside this note changed).
  // The message stays visible as "re-checked when you sign"; the server decides at Sign.
  const recheckAtSign = () => setServerProblems((cur) => cur.map((p) => ({ ...p, snapshot: RECHECK })));
  // Correction paths for billing requirements. Nothing is added automatically: each is one explicit choice by the physician.
  // fromHistory: codes the physician added from the patient's PROBLEM LIST (earlier visits) after confirming they apply today;
  // kept on this screen only, so the sign summary can say where each diagnosis came from
  const [fromHistory, setFromHistory] = useState<string[]>([]);
  const addDiagnosis = (d: { code: string; description: string; eye: string }, origin: "typed" | "history" = "typed") => { if (origin === "history") setFromHistory((c) => c.includes(d.code) ? c : [...c, d.code]); mutate((n) => n.billing.icd10_codes.some((x) => x.code === d.code) ? n : ({ ...n, billing: { ...n.billing, icd10_codes: [...n.billing.icd10_codes, d] } })); };
  const restoreDiagnoses = () => { const base = baseBilling?.icd10_codes ?? []; mutate((n) => ({ ...n, billing: { ...n.billing, icd10_codes: [...n.billing.icd10_codes, ...base.filter((b) => !n.billing.icd10_codes.some((x) => x.code === b.code))] } })); };

  const decide = (r: ReviewRow, kind: dr.DecisionKind) => {
    if (!editable || signing.current || !note || !r.actions.includes(kind)) return;
    if (mode === "on" && !(inSync && r.fingerprint)) return;   // the identity of the value is the server's fingerprint of what it last reviewed
    if (kind === "remove") {   // removal = the value is gone from the note; the decision records that the physician did it on purpose
      if (r.category !== "finding") return;   // an order, prescription or code line is removed in its own list; the server then drops the item
      if (FIELDY(r.field)) mutate((n) => ({ ...n, findings: { ...n.findings, [r.field!]: null } }));
      else return;
    }
    const n = noteRef.current!;
    const d: Decision = { item_id: r.id, decision: kind, fingerprint: r.fingerprint ?? "", scope: kind === "remove" ? "" : r.kind === "alert" ? warnedAbout(n, r.id) : scopeOf(n, r.id) };
    const ds = [...decRef.current.filter((x) => x.item_id !== r.id), d]; decRef.current = ds; setDecisions(ds); touch();
    if (mode === "on") setTimeout(() => saveNow(), 0);
  };
  const undecide = (r: ReviewRow) => { if (!editable || signing.current) return;
    const t = took.current.get(r.id), n = noteRef.current; took.current.delete(r.id);
    if (t && n && t.before.draft_version === n.draft_version && JSON.stringify(dr.contentOf(n, [])) === t.after) mutate((x) => ({ ...x, ...dr.noteOnly(t.before) }));
    const ds = decRef.current.filter((x) => x.item_id !== r.id); decRef.current = ds; setDecisions(ds); touch(); if (mode === "on") setTimeout(() => saveNow(), 0); };
  // A question with both values (words added later against the note): one press changes the note and answers that question, but only once the server has
  // reviewed the note with exactly this change and still asks the same.
  const took = useRef(new Map<string, { before: Note; after: string }>());         // so that Undo takes back what the press changed, not only the answer
  const take = async (r: ReviewRow, change: (n: Note) => Note | null) => {
    const before = noteRef.current, next = before && change(before);
    if (!editable || signing.current || !inSync || !next) return;
    mutate(() => next);
    const c = choiceOf(next, r), want = JSON.stringify(dr.contentOf(next, []));
    took.current.set(r.id, { before: before!, after: want });
    if (c && planSays(next, c)) return;                                         // the plan still says the old value: that is the physician's to settle, so the question stays
    if (!await saveNow() || !alive.current || JSON.stringify(dr.contentOf(noteRef.current!, [])) !== want) return;   // edited meanwhile: the question stays open
    const it = reviewRef.current?.items.find((i) => i.item_id === r.id);
    if (!it || it.message !== r.message || !it.actions.includes("correct")) return;
    const ds = [...decRef.current.filter((x) => x.item_id !== r.id), { item_id: r.id, decision: "correct" as const, fingerprint: it.fingerprint, scope: scopeOf(noteRef.current, r.id) }];
    decRef.current = ds; setDecisions(ds); touch(); void saveNow();
  };
  // A correction of the note, pressed (useCorrections.ts, backend/app/corrections.py). What the press answers beside it: answered.ts
  const applyFix = async (f: srv.Fix, seen: string): Promise<false | Undo> => {
    if (modeRef.current !== "on" || !canEdit.current || signing.current || making.current) throw new Error("The note cannot be changed right now. Press again in a moment.");
    if (seqRef.current !== savedSeqRef.current && !await saveNow()) throw new Error("Your latest edits could not be saved, so nothing was changed. Try again.");
    const before = noteRef.current, was = reviewRef.current?.items ?? []; let mine: Decision[] = [], gone: Decision[] = [];
    if (!before || contentKey(before) !== seen) return false;
    const { icd10_codes, findings, ...more } = f.set;
    mutate((n) => ({ ...n, ...more, findings: { ...n.findings, ...findings }, ...(icd10_codes && { billing: { ...n.billing, icd10_codes } }) }));
    const after = noteRef.current && contentKey(noteRef.current);
    if (!after || after === seen) throw new Error("The note cannot be changed right now. Press again in a moment.");
    if (await saveNow() && alive.current && noteRef.current && contentKey(noteRef.current) === after) {
      const own = (reviewRef.current?.items ?? []).filter((i) => answered(f, i, was));
      if (own.length) {
        gone = decRef.current.filter((d) => own.some((i) => i.item_id === d.item_id));
        mine = own.map((i) => ({ item_id: i.item_id, decision: "correct" as const, fingerprint: i.fingerprint, scope: scopeOf(noteRef.current, i.item_id) }));
        const ds = [...decRef.current.filter((d) => !gone.includes(d)), ...mine]; decRef.current = ds; setDecisions(ds); touch(); void saveNow();
      }
    }
    return { before, after, mine, gone };
  };
  const revertFix = (u: Undo): boolean => {
    if (!canEdit.current || signing.current || !noteRef.current || contentKey(noteRef.current) !== u.after || noteRef.current.draft_version !== u.before.draft_version) return false;
    mutate((n) => ({ ...n, ...dr.noteOnly(u.before) })); const ds = [...decRef.current.filter((d) => !u.mine.some((x) => x.item_id === d.item_id && x.fingerprint === d.fingerprint)), ...u.gone];      // the answers given since the press stay
    decRef.current = ds; setDecisions(ds); void saveNow(); return true;
  };
  const fixes = useCorrections({ id, note, since: canAdd ? since : "", transcript, made, setText: (t) => setText(t, false), can: editable && mode === "on" && !conflict, visits: (review?.items ?? []).some((i) => i.field === "follow_up" && i.code === "not_in_draft"), apply: applyFix, revert: revertFix });
  const restore = (field: string) => { if (field in baseline) setField(field, String(baseline[field] ?? "")); };

  // ---- signing -------------------------------------------------------------------------------------------------------------------------
  // Server drafts: value-bound acknowledgements ({item_id, fingerprint} the server itself reported as resolved), never bare ids.
  const acknowledgements = () => decRef.current.filter((d) => d.decision !== "remove" && reviewRef.current?.decisions.find((x) => x.item_id === d.item_id)?.status === "resolved").map(({ item_id, fingerprint }) => ({ item_id, fingerprint }));
  const acknowledged = (): string[] => decRef.current.filter((d) => d.decision !== "remove" && valid(d, noteRef.current)).map((d) => d.item_id);   // old servers only
  const unsure = useRef(false), sent = useRef<dr.Content | null>(null);   // a signature went out and its answer was lost; what it held
  const screen = () => (noteRef.current ? dr.contentOf(noteRef.current, [...(fulfilRef.current ?? [])].sort()) : null);
  const signedNow = (claim: string) => {   // only here, on the server's word, is the visit signed
    signedHereRef.current = true; openRef.current = false; setSignedHere(true); setSign({ status: "signed", claim }); setNote(null); load(false);
    srv.nextReady(id).then((x) => alive.current && setNext(x)).catch(() => {});
  };
  const settle = (s: "signed" | "cancelled" | "open" | "unknown") => {
    if (s === "signed") return signedNow(srv.signedText(sent.current, screen()));
    unsure.current = true; setSign({ status: s === "unknown" ? "unknown" : "failed", code: s, message: srv.LOST[s] });
  };
  const doSign = useCallback(async (seen?: srv.MedListSeen, letters?: srv.LettersSeen, glasses?: srv.GlassesSeen, papers?: srv.PapersSeen, medsLeft?: string[]) => {   // seen: the medication list as the dialog showed it, with the answers given there
    const n0 = noteRef.current;
    if (!n0 || signing.current || !openRef.current) return;
    signing.current = true; setSign({ status: "submitting" });
    const clickFulfil = JSON.stringify([...(fulfilRef.current ?? [])].sort());   // the follow-up choice on screen at the click
    try {
      if (unsure.current) { const s = await srv.afterLostAnswer(id, 1); if (!alive.current) return; if (s !== "open") { settle(s); return; } }
      let working: number | undefined;
      await words.flush(4000);                             // words that were just left out must be gone there too
      if (!alive.current) return;
      if (modeRef.current === "on") {
        // The signature must refer to exactly the content that was saved, reviewed and shown: flush first, then check the server's review of it.
        const ok = await saveNow();
        if (!alive.current || signedHereRef.current) return;   // the save itself found out that this visit is signed
        if (!ok || seqRef.current !== savedSeqRef.current) { setSign({ status: "failed", message: "Your latest edits could not be saved, so nothing was signed. Fix the save problem shown below, then try again." }); return; }
        const rv = reviewRef.current;
        if (rv && (rv.open_items.length || rv.assessment_missing)) { setSign({ status: "rejected", code: "review_required", problems: [...rv.open_items.map((i) => i.message), ...(rv.assessment_missing ? ["An assessment is required."] : [])] }); return; }
        working = revisionRef.current;
      }
      const n = noteRef.current!, c = tm.current;
      if (JSON.stringify([...(fulfilRef.current ?? [])].sort()) !== clickFulfil) { setSign({ status: "failed", message: "The follow-up choice changed after you pressed sign, so nothing was signed. Check it and sign again." }); return; }
      sent.current = screen();
      const r: any = await srv.sign(id, { draft_version: n.draft_version, ...(working ? { acknowledgements: acknowledgements() } : { acknowledged: acknowledged() }), findings: n.findings, billing: n.billing, orders: n.orders, medications: n.medications,
        follow_up: n.follow_up, treatments: sent.current!.treatments, ...(n.told?.length && { told: n.told }), fulfilled_recalls: [...(fulfilRef.current ?? [])], ...(seen ? { medication_list: seen } : {}), ...(letters ? { letters } : {}), ...(papers ? { papers } : {}), ...(medsLeft?.length && { meds_left: medsLeft }), ...(glasses ? { glasses } : {}), ...(working ? { working_revision: working } : {}),
        telemetry: { active_seconds: c.active, dictation_seconds: c.dictation, review_seconds: c.review, idle_seconds: c.idle, background_seconds: c.background,
          open_to_context_ms: c.contextMs, dictation_start_ms: c.startMs, partial_latency_ms: c.partialMs, final_transcript_ms: c.finalMs, structuring_ms: c.structMs, edits, manual_entries: c.manual } });
      if (!alive.current) return;
      signedNow(`Claim ${r.claim_review?.length ? "sent to billing review (" + r.claim_review.join("; ") + ")" : "queued for submission"}` + (r.recall_due ? `; follow-up due ${(r.recalls_due ?? [r.recall_due]).join(" and ")}.` : "."));
    } catch (x: any) {
      if (!alive.current) return;
      const lost = srv.lostAnswer(x) ? await srv.afterLostAnswer(id) : unsure.current && x?.status === 409 ? await srv.afterLostAnswer(id, 1) : null;
      if (!alive.current) return;
      const e = dr.toError(x), d = x?.detail, problems: string[] | undefined = d?.problems;
      if (lost && (srv.lostAnswer(x) || lost === "signed")) settle(lost);
      else if (d?.code === "words_elsewhere") words.refusedSign(d.message, (message) => setSign({ status: "failed", message }));
      else if (d?.code === "medication_list_changed") { setSign({ status: "failed", message: d.message }); void refreshChart(); }
      else if (e.code === "working_revision_stale") { setConflict({ kind: "stale_sign", working: e.working, current: e.current_revision }); setStatus("conflict"); setSign({ status: "stale", message: "This visit has a newer saved version than the one on this screen." }); }
      else if (e.code === "already_signed" || (x?.status === 409 && /already|not open|signed|cancelled/i.test(String(d))) ) { setSign({ status: "failed", message: "This visit is no longer open for signing (it may have been signed or cancelled elsewhere). Reload to see its current state." }); }
      else if (x?.status === 409 && /not the latest/.test(problems?.join(" ") ?? "")) setSign({ status: "stale", message: problems!.join("; ") });
      else if (x?.status === 409 || x?.status === 422) {
        const ps = problems ?? [errText(x)];
        setSign({ status: "rejected", problems: ps, code: e.code === "review_required" ? "review_required" : undefined });
        // A refusal for anything but open review items (those come back in the server's review below) blocks signing until the physician fixes what
        // the screen can check (side modifiers, per line) or deliberately chooses "check again when I sign" (readiness.ts); an unrelated edit never clears it.
        if (e.code !== "review_required" || modeRef.current !== "on") { const snap = snapshotOf(n0, "content", [...(fulfilRef.current ?? [])]);
          setServerProblems((cur) => withSides(cur.filter((p) => p.from !== "sign" || lateralCodes([p]).size), [...cur.filter((p) => p.from !== "sign"), ...ps.map((t) => ({ text: String(t), scope: "content" as const, snapshot: snap, from: "sign" as const }))])); }
        // The server may have found something the screen does not show: ask it for its structured review of what is saved.
        if (modeRef.current === "on") dr.getDraft(id).then((b) => { if (alive.current && b.review) { reviewRef.current = b.review; setReview(b.review); setReviewSeq(savedSeqRef.current); } }).catch(() => {});
      } else setSign({ status: "failed", message: errText(x) });
    } finally { signing.current = false; }
  }, [id, load, saveNow, edits]);   // eslint-disable-line react-hooks/exhaustive-deps

  // ---- conflicts: never merged, never silent ------------------------------------------------------------------------------------------
  const mineVsTheirs = (w?: dr.Working | null) => (w && noteRef.current ? dr.diffContent(dr.contentOf(noteRef.current, [...(fulfilRef.current ?? [])]), w.content) : []);
  // Load the server's version. This window's own differing entries are listed (rescued), not applied.
  const loadServerVersion = useCallback(async () => {
    const cw = conflictRef.current?.working, cur = noteRef.current;
    // what this window changed and the loaded version will not contain: against the saved version when there is one, else against the draft it started from
    const lost = cw ? mineVsTheirs(cw).map((d) => ({ field: d.field, value: d.mine || null }))
      : cur ? Object.keys(cur.findings).filter((k) => (cur.findings[k] ?? null) !== (baseline[k] ?? null)).map((k) => ({ field: k, value: (cur.findings[k] as string) ?? null })) : [];
    const e = await load(false);
    if (!e || !alive.current) return;
    if (!["queued", "in-progress"].includes(e.status)) { setConflict(null); setSign({ status: "idle" }); return; }
    try {
      const body: dr.DraftBody | null = modeRef.current === "on" ? await dr.getDraft(id) : null;
      const d = [...(e.notes ?? [])].reverse().find((n: any) => n.kind === "ai_draft");
      if (!d) return;
      let n: Note = { ...d.content, draft_version: d.version, sent_to_llm: d.content.sent_to_llm ?? "" }; let ds: Decision[] = [];
      pending.current = null;
      if (body?.working && !body.stale_source) { const a = applyWorking(n, body.working, body); n = a.n; ds = a.ds; }
      else { setReview(null); reviewRef.current = null; if (body?.working) revisionRef.current = body.working.revision; }
      // the box follows the note that is loaded; words of this window that no note holds stay, and are asked about
      setTranscript((t) => carry(t, madeUnder(made, base, d.content), d.transcript ?? "")); setMade(d.transcript ?? "");
      setBase(d.content); setServerProblems((cur) => withSides(cur, draftProblems(d.content))); noteRef.current = n; setNote(n); setDecisions(ds); decRef.current = ds; setEdits(0); 
      const fromServer = !!(body?.working && !body.stale_source);
      seqRef.current++; setSeq(seqRef.current); savedSeqRef.current = fromServer ? seqRef.current : -1; setReviewSeq(fromServer ? seqRef.current : -1);
      setStatus(modeRef.current !== "on" ? "none" : fromServer ? "saved" : "modified"); setConflict(null); setSign({ status: "idle" }); setRescued(lost);
      setStaleSource(body?.working && body.stale_source ? { working: body.working, mine: dr.diffContent(body.working.content, dr.contentOf(n, [...(fulfilRef.current ?? [])])) } : null);
      if (modeRef.current === "on" && !fromServer) { setTimeout(() => saveNow(), 0); }   // a new AI draft: its first working copy
    } catch (x) { setSyncError({ message: dr.toError(x).message, retryable: true }); }
  }, [id, load, saveNow, baseline, made, base]);   // eslint-disable-line react-hooks/exhaustive-deps
  // Explicit choice: keep THIS window's content and save it over the newer saved version.
  const overwriteServer = () => { const c = conflictRef.current; if (!c || c.current == null) return; revisionRef.current = c.current; pending.current = null; setConflict(null); conflictRef.current = null; setStatus("modified"); seqRef.current++; setSeq(seqRef.current); setSign({ status: "idle" }); setTimeout(() => saveNow(), 0); };
  // What an ambient finalize must name: the AI draft on screen and the physician's latest SAVED working revision (edits are saved
  // first, so values typed by hand reach the server and are passed on as physician_entered, never overwritten).
  const finalizeBasis = async (): Promise<{ draftVersion: number; workingRevision: number | null } | null> => {
    if (modeRef.current === "on" && noteRef.current && seqRef.current !== savedSeqRef.current) { const ok = await saveNow(); if (!ok) return null; }
    return { draftVersion: noteRef.current?.draft_version ?? 0, workingRevision: modeRef.current === "on" && noteRef.current && revisionRef.current > 0 ? revisionRef.current : null };
  };
  const retrySave = () => { retries.current = 0; saveNow(); };
  // a moment for the screen to know that it is saved: then only words that really are nowhere are asked about on the way out
  const saveAndExit = async () => { const ok = await saveNow(); if (ok) { await new Promise((r) => setTimeout(r, 50)); if (alive.current) leaveTo("/worklist"); } return ok; };
  /** Notes for the next visit, as the server answered the press; a look at the chart that is under way knows them not yet, so it is asked again. */
  const setNextTime = (visit: string, rows: srv.NextTime[]) => { setEnc((old: any) => (old?.encounter_id === visit ? { ...old, context: { ...old.context, next_time: rows } } : old)); void refreshChart(); };
  const reloadLatest = loadServerVersion; loadRef.current = loadServerVersion;

  const addAmendment = async (text: string) => { try { await srv.amend(id, text); } finally { await load(false); } };      // after a lost answer, too: it may be there
  return { me, provider, enc, loadError, open, secs, transcript, setText, onCommit, setListening, tm, note, baseline, edits, gen, sign, fulfil, setFulfil,
    rescued, setRescued, next, editable, setField, upd, structure, tell, noteFact, fileOwn, addWords, addError, adding, canAdd, saidMore: !!since, /** dictated words that correct the note: their row waits for a press */ correcting: fixes.rows.some((r) => !r.typed), justAdded: seq === addedAt, take, doSign, reloadLatest, load, refreshChart, setNextTime, addAmendment,
    rows, softItems, noAssessment, openCount, dirty, decide, undecide, restore, flush, checking, inSync,
    mode, status, savedAt, syncError, conflict, review, staleSource, notice, setNotice, saveNow, retrySave, saveAndExit, overwriteServer, loadServerVersion, mineVsTheirs, setSign,
    readiness, recheckAtSign, fixes, /** takes one change back, only while the note is still what it left; the answers that stand now */ revert: revertFix, decided: () => decRef.current, finalizeBasis, setExternal, leaveOut, words, whose, changed, fromRecording, corrections, /** the note is made again around what the physician changed: nothing of it is replaced */ stay: mode === "on" && !(base as { redacted?: boolean } | null)?.redacted, setHold, made, addDiagnosis, restoreDiagnoses, baseBilling, serverProblems, fromHistory };
}
