"use client";
// One ambient (conversation) recording of one encounter: consent, microphone, local transcription, ordered segment upload,
// live preview, identity holds and "finalize into the AI draft". Every rule that matters is the server's (ambient-ehr/1.0):
// this hook only keeps the screen honest about what the server holds.
//
// Rules kept here:
//  - The microphone opens only after consent was recorded AND the browser allowed it; it closes on pause, stop, discard,
//    withdrawal, a transcription failure, a lost sign-in, or when the server says the session ended (another window).
//  - Segments are sent in order, one request at a time, newest version of each id; a failed send keeps them and retries with
//    back-off (the server treats a repeat as a duplicate). Nothing is written to browser storage except the session id
//    (not clinical) so a reload can find the session; the server keeps everything needed to resume.
//  - One window owns the microphone (Web Locks); another window of the same visit follows the session without recording.
//  - The note changes only through finalize -> useEncounter.structure (same path as dictation) and never silently: if the
//    physician has edited the note, finalize waits for an explicit "make a new draft" (values they typed are kept by the server).
//  - Signing is blocked while a hold is open or confirmed wrong, while recording/paused, and when the note was made from an
//    earlier state of the session (the server's /sign refuses the same things; this makes them visible first).
import { useCallback, useEffect, useRef, useState } from "react";
import type { Note } from "@/lib/encounter/model";
import type { Req } from "@/lib/encounter/readiness";
import { pick, type AmbientAdapter, type Finalized } from "./adapter";
import { AmbientError, issuesOf, physicianText, type AmbientDraft, type Capabilities, type ConsentBy, type ConsentMethod, type IdentityAction, type IdentityHold, type Segment, type Session, type Speaker } from "./contract";
import { WhisperTranscriber, type Transcriber } from "./transcriber";

export type Phase = "checking" | "off" | "idle" | "opening" | "recording" | "pausing" | "paused" | "stopping" | "stopped" | "finalizing" | "discarded" | "withdrawn" | "elsewhere" | "interrupted";
export type Failure = { kind: string; message: string; action?: "retry_mic" | "retry_send" | "sign_in" | "retry_finalize" | "reload" | "resume" };
type Basis = { draftVersion: number; workingRevision: number | null };
export type Host = {
  enabled: boolean; encounterId: string; open: boolean; provider: boolean;
  note: Note | null; edits: number;
  finalizeBasis: () => Promise<Basis | null>;
  structure: (text?: string, producer?: () => Promise<Note>, sameSource?: boolean) => Promise<void>;
  reloadLatest: () => Promise<void> | void;
  loadDraft: () => Promise<unknown> | void;   // load the visit's latest AI draft when this window shows none
};

const uuid = () => crypto.randomUUID?.() ?? Math.random().toString(16).slice(2) + Date.now().toString(16);
const PREVIEW_MS = 5000, POLL_MS = 5000;
const storeKey = (eid: string) => "aetheris-ambient-session:" + eid;   // the session id only (no clinical content)

async function openMic(): Promise<MediaStream> {
  if (!navigator.mediaDevices?.getUserMedia) throw new AmbientError("mic_missing", "This browser has no microphone access.");
  try { return await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } }); }
  catch (x: any) {
    if (x?.name === "NotAllowedError" || x?.name === "SecurityError") throw new AmbientError("mic_denied", "The microphone is blocked for this site.");
    throw new AmbientError("mic_missing", "No microphone was found.");
  }
}

export function useAmbient(h: Host) {
  const [phase, setPhase] = useState<Phase>("checking");
  const [caps, setCaps] = useState<Capabilities | null>(null);
  const [session, setSession] = useState<Session | null>(null);
  const [draft, setDraft] = useState<AmbientDraft | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [offline, setOffline] = useState(false);
  const [unsent, setUnsent] = useState(0);
  const [secs, setSecs] = useState(0);
  const [level, setLevel] = useState(0);
  const [speaker, setSpeakerS] = useState<Speaker>("unknown");
  const [confirmReplace, setConfirmReplace] = useState(false);   // finalize waits: the physician has edited the note
  const [madeFrom, setMadeFrom] = useState<{ sid: string; revision: number; identity: number; version: number } | null>(null);
  const [lastPreview, setLastPreview] = useState<number | null>(null);
  // AI draft versions made from a session that was later discarded / withdrawn: the server erases them and refuses to sign them;
  // the screen blocks them too (and says why) in case it still shows one
  const [dead, setDead] = useState<number[]>([]);

  const ad = useRef<AmbientAdapter | null>(null);
  const alive = useRef(true), sidRef = useRef<string | null>(null), phaseRef = useRef(phase); phaseRef.current = phase;
  const segs = useRef(new Map<string, Segment>());      // newest version of every segment of THIS window
  const sent = useRef(new Map<string, number>());       // id -> revision the server has
  const sending = useRef<Promise<void> | null>(null), backoff = useRef(0), retryTimer = useRef<number | null>(null);
  const tx = useRef<Transcriber | null>(null), stream = useRef<MediaStream | null>(null), meter = useRef<{ ctx: AudioContext; raf: number } | null>(null);
  const lock = useRef<(() => void) | null>(null);
  const speakerRef = useRef(speaker); speakerRef.current = speaker;
  const hostRef = useRef(h); hostRef.current = h;
  const fromRef = useRef(false);   // the note on screen was made from this recording (then its words are in the recording; else they are not)
  const finalSince = useRef(0), previewing = useRef(false);
  const chan = useRef<BroadcastChannel | null>(null);
  const tm = useRef({ stopAt: 0, finalizeMs: null as number | null, firstPreviewMs: null as number | null, startAt: 0 });

  const remember = (sid: string | null) => { sidRef.current = sid; try { sid ? localStorage.setItem(storeKey(h.encounterId), sid) : localStorage.removeItem(storeKey(h.encounterId)); } catch {} };
  const tell = () => { try { chan.current?.postMessage({ sid: sidRef.current }); } catch {} };
  const fail = (f: Failure | null) => { if (alive.current) setFailure(f); };

  // ---- microphone -----------------------------------------------------------------------------------------------------------------
  const closeMic = () => {
    stream.current?.getTracks().forEach((t) => t.stop()); stream.current = null;
    if (meter.current) { cancelAnimationFrame(meter.current.raf); void meter.current.ctx.close(); meter.current = null; }
    setLevel(0);
  };
  const watchLevel = (s: MediaStream) => {
    try {
      const ctx = new AudioContext(), an = ctx.createAnalyser(); an.fftSize = 512; ctx.createMediaStreamSource(s).connect(an);
      const data = new Uint8Array(an.fftSize); let last = 0;
      const loop = (t: number) => { if (t - last > 120) { an.getByteTimeDomainData(data); let p = 0; for (const v of data) p = Math.max(p, Math.abs(v - 128)); setLevel(Math.min(1, p / 64)); last = t; } meter.current!.raf = requestAnimationFrame(loop); };
      meter.current = { ctx, raf: requestAnimationFrame(loop) };
      // a microphone that disappears (unplugged, revoked) stops the recording instead of recording silence
      s.getAudioTracks().forEach((t) => (t.onended = () => { if (phaseRef.current === "recording") void pause("The microphone stopped (unplugged or blocked). The recording is paused."); }));
    } catch { /* level meter is decoration only */ }
  };
  const takeLock = async (): Promise<boolean> => {
    if (lock.current) return true;
    if (!navigator.locks) return true;   // no Web Locks: one window per visit is the clinic's practice; the server still refuses a second session
    return new Promise((res) => {
      navigator.locks.request("aetheris-ambient-mic:" + h.encounterId, { ifAvailable: true }, (l) => {
        if (!l) { res(false); return; }
        res(true); return new Promise<void>((release) => { lock.current = release; });
      });
    });
  };
  const dropLock = () => { lock.current?.(); lock.current = null; };

  // ---- sending segments (ordered, one request at a time, retried) ---------------------------------------------------------------------
  const pendingList = () => [...segs.current.values()].filter((s) => (sent.current.get(s.id) ?? 0) < s.revision).sort((a, b) => (a.start_ms ?? 0) - (b.start_ms ?? 0) || a.seq - b.seq);
  const flushQueue = useCallback((): Promise<void> => {
    if (sending.current) return sending.current.then(() => (pendingList().length ? flushQueue() : undefined));
    const run = async () => {
      while (alive.current && sidRef.current) {
        const batch = pendingList().slice(0, 500);
        setUnsent(batch.filter((s) => s.final).length);
        if (!batch.length) return;
        try {
          const s = await ad.current!.send(sidRef.current, batch);
          for (const g of batch) sent.current.set(g.id, Math.max(sent.current.get(g.id) ?? 0, g.revision));
          backoff.current = 0; setOffline(false); setSession(s);
          if (failure?.kind === "network") fail(null);
          if (s.state !== "recording" && phaseRef.current === "recording") { follow(s); return; }   // stopped / discarded in another window
        } catch (x) {
          const e = x as AmbientError;
          if (e.kind === "network" || e.retryable) {   // keep everything; try again with back-off, and when the browser says it is online
            setOffline(true);
            const ms = Math.min(10000, 1000 * 2 ** backoff.current++);
            if (retryTimer.current) clearTimeout(retryTimer.current);
            retryTimer.current = window.setTimeout(() => { void flushQueue(); }, ms);
            return;
          }
          if (e.kind === "signed_out") { stopEverything(); setPhase("interrupted"); fail({ kind: "signed_out", message: `Your sign-in ended, so the recording stopped. ${pendingList().filter((g) => g.final).length} recent sentence(s) did not reach the server; everything before that is kept there.`, action: "sign_in" }); return; }
          if (e.kind === "consent" || e.kind === "session_expired" || e.kind === "session_not_found") { stopEverything(); await refresh(); fail({ kind: e.kind, message: e.kind === "session_expired" ? "This recording passed its retention limit and was erased. Start a new one." : "The recording was ended (perhaps in another window). Nothing more is recorded." }); return; }
          fail({ kind: e.kind, message: e.message, action: "retry_send" }); return;
        }
      }
    };
    const p = run().finally(() => { sending.current = null; });
    sending.current = p; return p;
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  const onSegment = useCallback((s: Segment) => {
    if (!alive.current) return;
    const held = segs.current.get(s.id);
    if (held && (held.revision >= s.revision || (held.final && !s.final))) return;
    segs.current.set(s.id, s);
    if (s.final) finalSince.current++;
    if (!sending.current) void flushQueue();
  }, [flushQueue]);
  const onTxFail = useCallback((message: string) => {
    if (!alive.current) return;
    void (async () => { await pause(); fail({ kind: "transcriber", message: `${message} The recording is paused; what was transcribed is kept.`, action: "resume" }); })();
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  const makeTranscriber = async (): Promise<Transcriber> => {
    const prefix = "w" + Date.now().toString(36);
    if (ad.current?.kind === "test-mock") { const { ScriptedTranscriber, SCENARIOS, scenarioName } = await import("./mock"); return new ScriptedTranscriber(prefix, SCENARIOS[scenarioName()], session?.segments ?? 0); }
    return new WhisperTranscriber(prefix, () => speakerRef.current);
  };
  const offsetMs = (s: Session | null) => Math.max(0, Date.now() - (s?.created_at ? Date.parse(s.created_at) : tm.current.startAt || Date.now()));

  function stopEverything() { tx.current?.close(); tx.current = null; closeMic(); dropLock(); }
  // the server's state wins: if it ended or paused elsewhere, this window stops its microphone
  function follow(s: Session) {
    setSession(s);
    if (s.state === "recording") return;
    if (lock.current && (phaseRef.current === "recording")) { stopEverything(); }
    setPhase(s.state === "paused" ? (lock.current ? "paused" : "interrupted") : s.state === "stopped" ? "stopped" : s.state === "discarded" ? "discarded" : s.state === "withdrawn" ? "withdrawn" : "idle");
  }
  async function refresh() { const sid = sidRef.current; if (!sid || !ad.current) return null; try { const s = await ad.current.session(sid); if (alive.current) setSession(s); return s; } catch { return null; } }

  // ---- start-up: capability, then any session to resume ------------------------------------------------------------------------------
  useEffect(() => {
    alive.current = true;
    chan.current = typeof BroadcastChannel !== "undefined" ? new BroadcastChannel("aetheris-ambient:" + h.encounterId) : null;
    if (chan.current) chan.current.onmessage = () => { void refresh().then((s) => { if (s) follow(s); if (s && !lock.current && (s.state === "recording" || s.state === "paused")) setPhase("elsewhere"); }); void preview(true); };
    const online = () => { if (pendingList().length) { backoff.current = 0; void flushQueue(); } };
    addEventListener("online", online);
    (async () => {
      if (!h.enabled) { setPhase("off"); return; }
      try {
        ad.current = await pick(h.encounterId);
        const c = await ad.current.capabilities();
        if (!alive.current) return;
        if (!c) { setPhase("off"); return; }
        setCaps(c);
        const list = await ad.current.sessions(h.encounterId);
        if (!alive.current) return;
        setDead(list.filter((s) => s.state === "discarded" || s.state === "withdrawn").flatMap((s) => (s.finalized ?? []).map((f) => f.draft_version)));
        const live = list.find((s) => s.state === "recording" || s.state === "paused");
        const stopped = list.find((s) => s.state === "stopped");
        if (live) {
          remember(live.session_id); setSession(live);
          // someone else holds the microphone lock -> another window is recording; else the recording was interrupted (reload, crash)
          const free = navigator.locks ? !(await navigator.locks.query()).held?.some((l) => l.name === "aetheris-ambient-mic:" + h.encounterId) : true;
          setPhase(free ? "interrupted" : "elsewhere");
          void preview(true);
        } else if (stopped) {
          remember(stopped.session_id); setSession(stopped); setPhase("stopped"); void preview(true);
        } else setPhase("idle");
      } catch (x) { if (alive.current) { setPhase("off"); fail({ kind: (x as AmbientError).kind ?? "server", message: (x as Error).message }); } }
    })();
    return () => { alive.current = false; removeEventListener("online", online); stopEverything(); chan.current?.close(); if (retryTimer.current) clearTimeout(retryTimer.current); };
  }, [h.encounterId]);   // eslint-disable-line react-hooks/exhaustive-deps

  // Another window made a draft from this session: a window that shows no draft yet loads it (nothing of its own can be lost).
  // A window that already has one learns of the newer draft from the workspace's own poll and gets the conflict choice.
  const newest = Math.max(0, ...(session?.finalized ?? []).map((f) => f.draft_version));
  useEffect(() => { if (newest > 0 && !hostRef.current.note && phaseRef.current !== "finalizing") void hostRef.current.loadDraft(); }, [newest]);
  // recording timer
  useEffect(() => { if (phase !== "recording") return; const t = setInterval(() => setSecs((s) => s + 1), 1000); return () => clearInterval(t); }, [phase]);
  // live preview: only after new final speech, at most every PREVIEW_MS (it re-runs reconciliation on the server)
  const preview = useCallback(async (force = false) => {
    const sid = sidRef.current;
    if (!sid || !ad.current || previewing.current || (!force && finalSince.current === 0)) return;
    previewing.current = true; finalSince.current = 0;
    try { const d = await ad.current.draft(sid); if (alive.current && sidRef.current === sid) { setDraft(d); setLastPreview(Date.now()); if (tm.current.firstPreviewMs == null && tm.current.startAt) tm.current.firstPreviewMs = Math.round(performance.now() - tm.current.startAt); } }
    catch (x) { const e = x as AmbientError; if (e.kind === "signed_out") { stopEverything(); if (phaseRef.current === "recording") setPhase("interrupted"); fail({ kind: "signed_out", message: "Your sign-in ended, so the recording stopped.", action: "sign_in" }); } }
    finally { previewing.current = false; }
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!["recording", "paused", "elsewhere", "stopped", "interrupted"].includes(phase)) return;
    const t = setInterval(() => { void preview(phase === "elsewhere"); }, PREVIEW_MS);
    return () => clearInterval(t);
  }, [phase, preview]);
  // follow the session (another window, the retention limit) while it is live
  useEffect(() => {
    if (!["recording", "paused", "elsewhere", "interrupted"].includes(phase)) return;
    const t = setInterval(async () => {
      if (document.visibilityState !== "visible" || !sidRef.current) return;
      try { const s = await ad.current!.session(sidRef.current); if (!alive.current) return; if (s.state !== session?.state || s.row_version !== session?.row_version) { if (phaseRef.current === "elsewhere" && (s.state === "stopped" || s.state === "discarded" || s.state === "withdrawn")) follow(s); else if (phaseRef.current !== "elsewhere") follow(s); else setSession(s); } }
      catch (x) { const e = x as AmbientError; if (e.kind === "session_expired" || e.kind === "session_not_found") { stopEverything(); setPhase("idle"); remember(null); fail({ kind: e.kind, message: "This recording is no longer on the server (retention limit reached). Start a new one." }); } }
    }, POLL_MS);
    return () => clearInterval(t);
  }, [phase, session?.state, session?.row_version]);   // eslint-disable-line react-hooks/exhaustive-deps

  // ---- actions --------------------------------------------------------------------------------------------------------------------------
  // Consent + start. The microphone is asked for FIRST: if the browser refuses, no session is created on the server.
  const begin = async (consent: { given_by: ConsentBy; method: ConsentMethod }) => {
    if (!ad.current || !h.provider || !h.open) return;
    fail(null); setPhase("opening"); tm.current.startAt = performance.now();
    try {
      if (!(await takeLock())) { setPhase("elsewhere"); fail({ kind: "elsewhere", message: "Another window of this visit is using the microphone." }); return; }
      const mic = await openMic();
      let s: Session;
      try { s = await ad.current.start(h.encounterId, uuid(), consent); }
      catch (x) { const e = x as AmbientError; if (e.kind !== "active_session_exists" || !e.extra.session_id) { mic.getTracks().forEach((t) => t.stop()); throw e; } s = await ad.current.act(e.extra.session_id, "resume").catch(() => ad.current!.session(e.extra.session_id)); }
      if (!alive.current) { mic.getTracks().forEach((t) => t.stop()); return; }
      remember(s.session_id); setSession(s); segs.current.clear(); sent.current.clear(); setSecs(0);
      stream.current = mic; watchLevel(mic);
      tx.current = await makeTranscriber();
      await tx.current.start(mic, onSegment, onTxFail, offsetMs(s));
      setPhase("recording"); tell();
    } catch (x) {
      const e = x as AmbientError; stopEverything();
      if (!alive.current) return;
      setPhase("idle");
      fail(e.kind === "mic_denied" ? { kind: e.kind, message: "The microphone is blocked for this site. Allow it in the browser's site settings (the icon left of the address), then try again. Dictation and typing still work.", action: "retry_mic" }
        : e.kind === "mic_missing" ? { kind: e.kind, message: "No microphone was found. Connect one, or dictate / type instead.", action: "retry_mic" }
        : e.kind === "encounter_signed" ? { kind: e.kind, message: "This visit was signed (maybe in another window). Reload.", action: "reload" }
        : { kind: e.kind ?? "server", message: e.message || "The recording could not start." });
    }
  };
  async function pause(reason?: string) {
    const sid = sidRef.current; if (!sid || !ad.current) return;
    setPhase("pausing");
    // words already spoken are transcribed and sent BEFORE the server is told to pause (it accepts only revisions while paused)
    try { await tx.current?.flush(); } catch {}
    closeMic();
    await flushQueue();
    try { const s = await ad.current.act(sid, "pause"); if (alive.current) { setSession(s); setPhase("paused"); tell(); } }
    catch (x) { if (alive.current) { setPhase("paused"); fail({ kind: (x as AmbientError).kind, message: "The microphone is off, but the server did not confirm the pause: " + (x as Error).message, action: "retry_send" }); } }
    if (reason) fail({ kind: "mic_lost", message: reason, action: "resume" });
  }
  const resume = async () => {
    const sid = sidRef.current; if (!sid || !ad.current) return;
    fail(null); setPhase("opening");
    try {
      if (!(await takeLock())) { setPhase("elsewhere"); return; }
      const mic = await openMic();
      const s = await ad.current.act(sid, "resume");
      stream.current = mic; watchLevel(mic); setSession(s);
      if (!tx.current) { tx.current = await makeTranscriber(); await tx.current.start(mic, onSegment, onTxFail, offsetMs(s)); } else tx.current.resume(mic);
      setPhase("recording"); tell();
    } catch (x) {
      const e = x as AmbientError; closeMic();
      setPhase(session?.state === "recording" || session?.state === "paused" ? "paused" : "idle");
      fail(e.kind === "mic_denied" ? { kind: e.kind, message: "The microphone is blocked for this site. Allow it in the browser's site settings, then resume.", action: "resume" } : { kind: e.kind, message: e.message, action: "resume" });
    }
  };
  // Stop, then make the draft at once (the routine path: no extra click), unless the physician has edits on the note.
  const stop = async () => {
    const sid = sidRef.current; if (!sid || !ad.current) return;
    setPhase("stopping"); tm.current.stopAt = performance.now();
    try { await tx.current?.flush(); } catch {}
    stopEverything();
    await flushQueue();
    if (pendingList().length) { setPhase("paused"); fail({ kind: "network", message: "Some speech has not reached the server yet. It will be sent when the connection returns; then press Stop again.", action: "retry_send" }); return; }
    try { const s = await ad.current.act(sid, "stop"); if (!alive.current) return; setSession(s); setPhase("stopped"); tell(); }
    catch (x) { if (alive.current) { setPhase("paused"); fail({ kind: (x as AmbientError).kind, message: (x as Error).message, action: "retry_send" }); } return; }
    void finalize();
  };
  const finalize = async (replaceEdits = false) => {
    const sid = sidRef.current, host = hostRef.current; if (!sid || !ad.current) return;
    if (host.note && host.edits > 0 && !replaceEdits) { setConfirmReplace(true); return; }
    setConfirmReplace(false); fail(null); setPhase("finalizing");
    const t0 = performance.now();
    try {
      const basis = await host.finalizeBasis();
      if (!basis) { setPhase("stopped"); fail({ kind: "save", message: "Your latest edits could not be saved, so no new draft was made. Fix the save problem, then try again.", action: "retry_finalize" }); return; }
      const body = { request_id: uuid(), expected_draft_version: basis.draftVersion, expected_working_revision: basis.workingRevision };
      const text = physicianText([...segs.current.values()]);
      let made: Finalized | null = null;
      await host.structure(transcriptOf(), async () => {
        for (let i = 0; ; i++) {   // session_changed: retry the SAME request (same request_id), as the contract says
          try { made = await ad.current!.finalize(host.encounterId, sid, body, text); return made; }
          catch (x) { if ((x as AmbientError).kind === "session_changed" && i < 2) continue; throw x; }
        }
      }, fromRef.current);
      if (!alive.current) return;
      if (!made) { setPhase("stopped"); return; }   // the workspace was busy (another draft or a signature running): nothing was asked of the server
      const f = made as Finalized;
      tm.current.finalizeMs = Math.round(performance.now() - t0);
      if (f.session) setSession(f.session);
      if (f.ambient?.draft) setDraft(f.ambient.draft);
      setMadeFrom({ sid, revision: f.session?.transcript_revision ?? session?.transcript_revision ?? 0, identity: f.session?.identity.version ?? draft?.identity.version ?? 0, version: f.draft_version ?? 0 });
      setPhase("stopped"); tell();
    } catch (x) {
      if (!alive.current) return;
      const e = x as AmbientError; setPhase("stopped");
      fail(e.kind === "working_draft_exists" ? { kind: e.kind, message: "There are saved edits on this draft that this window has not seen (another window?). Load the saved version first; nothing was replaced.", action: "reload" }
        : e.kind === "draft_version_changed" ? { kind: e.kind, message: "A newer draft exists (made in another window). Load it first; nothing was replaced.", action: "reload" }
        : e.kind === "nothing_to_finalize" ? { kind: e.kind, message: "No speech was recorded, so there is nothing to draft. Record again, or dictate / type." }
        : e.kind === "signed_out" ? { kind: e.kind, message: "Your sign-in ended. Sign in again; the recording is kept on the server.", action: "sign_in" }
        : { kind: e.kind ?? "server", message: (e.message || "The draft could not be made.") + " The recording is kept.", action: "retry_finalize" });
    }
  };
  const endFor = async (action: "discard" | "withdraw-consent") => {
    const sid = sidRef.current; if (!sid || !ad.current) return;
    stopEverything(); segs.current.clear(); sent.current.clear(); setUnsent(0);
    try {
      const s = await ad.current.act(sid, action);
      if (!alive.current) return;
      setSession(s); setDraft(null); setPhase(action === "discard" ? "discarded" : "withdrawn"); tell(); fail(null);
      setDead((d) => [...d, ...(s.finalized ?? []).map((f) => f.draft_version), ...(madeFrom?.sid === sid ? [madeFrom.version] : [])]);
      // a draft made from this session is erased by the server: show the visit as it is now
      if (madeFrom?.sid === sid || (s.finalized?.length ?? 0) > 0) await hostRef.current.reloadLatest();
      setMadeFrom(null); remember(null);
    } catch (x) { fail({ kind: (x as AmbientError).kind, message: "The server did not confirm: " + (x as Error).message + " The microphone is off.", action: "retry_send" }); }
  };
  const resolveIdentity = async (hold: IdentityHold, action: IdentityAction, reason: string) => {
    const sid = sidRef.current; if (!sid || !ad.current || !draft) return { ok: false, message: "No recording." };
    try {
      const r = await ad.current.resolveIdentity(sid, { request_id: uuid(), hold_id: hold.id, action, attest: true, reason, expected_identity_version: draft.identity.version });
      setSession(r.session); await preview(true); tell();
      return { ok: true, message: r.result };
    } catch (x) {
      const e = x as AmbientError;
      await preview(true);
      return { ok: false, message: e.kind === "identity_conflict" ? "The identity question changed since you looked (new words or a decision in another window). Look again, then choose." : e.message };
    }
  };
  const retry = () => {
    const f = failure; fail(null);
    if (f?.action === "retry_send") { backoff.current = 0; void flushQueue(); }
    if (f?.action === "retry_finalize") void finalize();   // asks again when the note was edited since: a retry is not a yes to replacing it
    if (f?.action === "resume") void resume();
    if (f?.action === "reload") void hostRef.current.reloadLatest();
    if (f?.action === "sign_in") location.href = "/?ended=1";
  };
  const transcriptOf = () => [...segs.current.values()].filter((s) => s.final).sort((a, b) => (a.start_ms ?? 0) - (b.start_ms ?? 0) || a.seq - b.seq)
    .map((s) => `${s.speaker === "physician" ? "Physician" : s.speaker === "patient" ? "Patient" : s.speaker[0].toUpperCase() + s.speaker.slice(1)}: ${s.text}`).join("\n");

  // ---- what blocks signing (shown first in the one readiness answer) --------------------------------------------------------------------
  const holds = draft?.identity.holds ?? [];
  const openHolds = holds.filter((x) => x.status !== "resolved");
  const fromThis = !!session && !!h.note && (madeFrom?.sid === session.session_id && madeFrom.version === h.note.draft_version || (session.finalized ?? []).some((f) => f.draft_version === h.note!.draft_version));
  fromRef.current = fromThis;
  const basis = madeFrom && madeFrom.sid === session?.session_id ? madeFrom : session?.finalized?.find((f) => f.draft_version === h.note?.draft_version) ? { revision: session!.finalized.find((f) => f.draft_version === h.note?.draft_version)!.transcript_revision, identity: session!.finalized.find((f) => f.draft_version === h.note?.draft_version)!.identity_version } : null;
  const changedSince = fromThis && !!basis && !!session && (session.transcript_revision > basis.revision || session.identity.version > basis.identity);
  const blockers: Req[] = [];
  if (phase !== "off" && phase !== "checking") {
    if (openHolds.some((x) => x.status === "wrong_patient_confirmed")) blockers.push({ id: "ambient:wrong_patient", group: "server", fix: "identity", message: "You confirmed this conversation is about another patient. This note cannot be signed: discard the recording." });
    else if (openHolds.length || session?.identity.signing_blocked) blockers.push({ id: "ambient:identity", group: "server", fix: "identity", message: "Patient identity was questioned in the conversation. Confirm who this is before signing." });
    if (session && (session.state === "recording" || session.state === "paused")) blockers.push({ id: "ambient:live", group: "state", fix: "conversation", message: session.state === "recording" ? "Stop the recording before signing." : "The recording is paused. Stop it before signing." });
    else if (changedSince) blockers.push({ id: "ambient:changed", group: "state", fix: "conversation", message: "The conversation changed after this draft was made (more speech or an identity decision). Update the draft." });
    if (h.note?.draft_version != null && dead.includes(h.note.draft_version)) blockers.push({ id: "ambient:erased", group: "server", fix: "identity", message: "This draft came from a recording that was discarded or withdrawn. It cannot be signed: make a new draft by dictation or a new recording." });
    if (phase === "finalizing") blockers.push({ id: "ambient:finalizing", group: "state", fix: "conversation", message: "Making the draft from the conversation…" });
  }
  const issues = issuesOf(draft);
  const factCount = draft ? draft.facts.filter((f) => f.status === "active").length : 0;
  const timings = () => ({ ...tm.current });
  const setSpeaker = (s: Speaker) => { speakerRef.current = s; tx.current?.cut?.(); setSpeakerS(s); };   // words already spoken keep the label they were said under
  return { phase, caps, session, draft, failure, offline, unsent, secs, level, speaker, setSpeaker, holds, openHolds, issues, factCount, lastPreview, fromThis, changedSince,
    confirmReplace, setConfirmReplace, blockers, kind: ad.current?.kind ?? null, simulated: !!(caps?.simulated || session?.simulated || draft?.processing.simulated),
    begin, pause: () => pause(), resume, stop, finalize, discard: () => endFor("discard"), withdraw: () => endFor("withdraw-consent"), resolveIdentity, retry, dismiss: () => fail(null), timings };
}
export type Ambient = ReturnType<typeof useAmbient>;
