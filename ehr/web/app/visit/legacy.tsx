"use client";
// The physician's one screen: prepared context (left), measurements and alerts (header), dictation,
// the structured draft with every uncertain item flagged, and Review & Sign. Nothing is saved to the
// chart until Sign; the server re-checks every open item, so the browser cannot skip one.
// While the physician talks, a provisional draft is built in the background (never stored, never signable);
// "Done" makes the real draft. Timing is measured here (active input, dictation, review, idle, background)
// and sent with the signature; no PHI in it.
import { UseWords } from "@/components/UseWords";
import { useCallback, useEffect, useRef, useState } from "react";
import { DoneToday, SignedTreatments, TreatmentHistory } from "@/components/Treatments";
import { useSpokenWords } from "@/lib/encounter/useSpokenWords";
import { Reminders } from "@/components/encounter/Assistant";
import { NextTime } from "@/components/encounter/NextTime";
import "@/components/encounter/encounter.css";
import { WordsKept } from "@/components/encounter/WordsKept";
import { afterLostAnswer, checkMeds, LOST, lostAnswer, nextReady, signedText } from "@/lib/encounter/adapter";
import * as dr from "@/lib/encounter/drafts";
import { api, claim, DEMO, errText, go, leaveTo, link, qs, role, type Role } from "@/lib/api";
import { useDictation } from "@/lib/useDictation";
import { Heard, SpeechLoading } from "@/components/Heard";
import { chartOf } from "@/lib/speech/open";
import { hasBrowserSpeech, useBrowserSpeech } from "@/lib/useBrowserSpeech";
import { UrgentLine } from "@/components/UrgentLine";
import { useReturn } from "@/lib/useReturn";
import { useWave } from "@/lib/useWave";
import { day, EYE, Msg, Shell } from "@/components/Shell";
import { carry, changedSince, dropDiagnosis, madeUnder, reworded, MEASURED, newerChart, recordingOf, saidSince } from "@/lib/encounter/model";
import { editProcedure, givenToday, warnedAbout } from "@/lib/encounter/treatments";
import { LanguageChip } from "@/components/Language";
import { saidNone } from "@/components/ChartLists";
import { OtherChart } from "@/components/JoinCharts";
import { ImagingPanel } from "@/components/Imaging";
import { CancelledView, CancelVisit, CLOSED } from "@/components/CancelVisit";
import * as keys from "@/lib/keys";
import { ASSISTANT_ENABLED, WORKSPACE_ENABLED } from "@/lib/encounter/flag";
import { useKept } from "@/lib/assistant/useKept";

const EXAM: [string, string, string][] = [
  ["refraction", "Glasses", "Refraction"],
  ["lids", "Lids", "Anterior"], ["conjunctiva", "Conjunctiva", "Anterior"], ["cornea", "Cornea", "Anterior"],
  ["anterior_chamber", "Anterior chamber", "Anterior"], ["iris", "Iris", "Anterior"], ["lens", "Lens", "Anterior"],
  ["vitreous", "Vitreous", "Posterior"], ["macula", "Macula", "Posterior"], ["optic_nerve", "Optic nerve", "Posterior"],
  ["vessels", "Vessels", "Posterior"], ["periphery", "Periphery", "Posterior"],
  ["pupils", "Pupils", "Other"], ["visual_fields", "Visual fields", "Other"],
];
type Code = { code: string; description: string; modifiers: string[] };
// sid / cat: the server's own item id (opaque) and category, set on items the server added; the screen never builds or parses those ids.
type Item = { kind: string; field: string | null; message: string; sid?: string; cat?: string };
type Alert = { id: string; severity: string; message: string; source: string };
type Note = {
  told?: string[]; ambient?: { session_id: string };
  sent_to_llm: string; model: string; draft_version: number | null; simulated: boolean; provisional?: boolean; findings: Record<string, string | null>; problems: string[]; total_charges: number;
  review: Item[]; alerts: Alert[]; evidence: { field: string; quote: string }[];
  orders: { kind: string; title: string; eye: string }[]; medications: { name: string; eye: string; sig: string; refill?: boolean }[]; follow_up: string | null;
  billing: { visit_code: Code; procedures: Code[]; diagnostics: Code[]; icd10_codes: { code: string; description: string; eye: string }[]; ncci_flags: string[] };
  treatments?: { code: string; eye: string; drug: string | null; lot?: string | null }[] | null; drugs_heard?: string[];
};
const BLOCKING = ["uncertain", "contradiction", "unsupported", "laterality"];
// The working copy the server holds (physician-draft) laid over an AI draft.
const withWorking = (n: Note, w: dr.Working): Note => ({ ...n, findings: { ...n.findings, ...w.content.findings }, billing: w.content.billing, orders: w.content.orders, medications: w.content.medications, follow_up: w.content.follow_up, treatments: w.content.treatments ?? n.treatments, told: w.content.told?.length ? w.content.told : n.told });
const itemId = (i: Item) => i.sid ?? `${i.kind}:${i.field ?? "-"}`;
const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
const empty = (v: unknown) => v == null || v === "";
// A tick (confirmation) is bound to the value it was made about: the value is remembered with the tick, and the tick stops counting
// the moment that value changes (changing 2+ NS to 4+ NS must not keep the confirmation of 2+ NS).
const scopeOf = (n: Note | null, k: string): string => {
  if (!n) return "";
  const it = n.review.find((i) => i.sid === k);   // an item the server named: its category says what it is about
  if (it?.cat === "alert") return warnedAbout(n, k);
  if (it?.cat === "medication") return JSON.stringify(n.medications);
  if (it?.cat === "order") return JSON.stringify(n.orders);
  if (it?.cat === "procedure") return JSON.stringify([n.billing.procedures, n.billing.diagnostics]);
  if (it?.cat === "follow_up") return n.follow_up ?? "";
  if (it?.cat === "finding" && it.field) return String(n.findings[it.field] ?? "");
  const field = k.split(":").slice(1).join(":");
  if (field in n.findings) return String(n.findings[field] ?? "");
  if (k.startsWith("cds:")) return warnedAbout(n, k);
  if (field.startsWith("medications") || k.startsWith("alert")) return JSON.stringify(n.medications);
  if (field.startsWith("orders")) return JSON.stringify(n.orders);
  if (field.startsWith("procedures")) return JSON.stringify(n.billing.procedures);
  if (field.startsWith("diagnostics")) return JSON.stringify(n.billing.diagnostics);
  if (field.startsWith("follow_up")) return n.follow_up ?? "";
  return "";
};
// What a server item is about, from the server's own category and field (ids stay opaque), as it reads on this screen right now. A confirmation
// stores it next to the fingerprint, so an edit on this screen cancels the confirmation at once, before the server has answered.
const scopeOfItem = (n: Note | null, it: dr.SItem): string => {
  if (!n) return "";
  if (it.category === "alert") return warnedAbout(n, it.item_id);
  if (it.category === "medication") return JSON.stringify(n.medications);
  if (it.category === "order") return JSON.stringify(n.orders);
  if (it.category === "procedure") return JSON.stringify([n.billing.procedures, n.billing.diagnostics]);
  if (it.category === "follow_up") return n.follow_up ?? "";
  if (it.category === "finding" && it.field) return String(n.findings[it.field] ?? "");
  return "";
};
const stamp = (n: Note | null, it: dr.SItem) => it.fingerprint + "\u0000" + scopeOfItem(n, it);   // what a confirmation is bound to
const IDLE_AFTER_MS = 15000;   // no touch/typing for this long while visible = idle, not active work

export default function Visit() {
  const [id, setId] = useState("");
  const [me, setMe] = useState<Role | null>(null);
  const [enc, setEnc] = useState<any>(null);
  const [transcript, setTranscript] = useState("");
  const [made, setMade] = useState("");   // the dictation the note on screen was made from
  const [note, setNote] = useState<Note | null>(null);
  const [ack, setAck] = useState<Record<string, string>>({});
  const [edits, setEdits] = useState(0);
  const [showAll, setShowAll] = useState(false);
  // The server's working-draft revision THIS screen has loaded and shown. It only moves when this screen saved, or when the physician chose to load or replace
  // the newer version. null = the server has no physician-draft routes (or this screen could not find out). Never adopted silently at sign time.
  const rev = useRef<number | null>(null), routes = useRef<"yes" | "no" | "unknown">("unknown"), noteRef = useRef<Note | null>(null);
  const [conflict, setConflictS] = useState<{ kind: "revision" | "source" | "older"; working: dr.Working | null; current: number | null } | null>(null);
  const conflictRef = useRef<typeof conflict>(null);
  const setConflict = (c: typeof conflict) => { conflictRef.current = c; setConflictS(c); };
  // What the server last said about THIS screen's content (server-written review: its own item ids and fingerprints). key = the content it reviewed.
  // A confirmation is the server's fingerprint of the item as the physician saw it; it counts only while the server still reports that same fingerprint.
  type Srv = { items: dr.SItem[]; assessmentMissing: boolean; key: string };
  const [srv, setSrvS] = useState<Srv | null>(null);
  const srvRef = useRef<Srv | null>(null);
  const setSrv = (v: Srv | null) => { srvRef.current = v; setSrvS(v); };
  const [mode, setModeS] = useState<"yes" | "no" | "unknown">("unknown");
  const setMode = (m: "yes" | "no" | "unknown") => { routes.current = m; setModeS(m); };
  const [syncErr, setSyncErr] = useState(""), [retry, setRetry] = useState(0);
  const lock = useRef<Promise<unknown>>(Promise.resolve()), pending = useRef<{ requestId: string; key: string; body: any } | null>(null), idRef = useRef("");
  const ownSaves = useRef(new Set<string>());   // the request ids of this screen's own saves
  const [rescued, setRescued] = useState<{ field: string; value: string }[]>([]);
  const [busy, setBusy] = useState("");
  const chartSeq = useRef(0), openNow = useRef(false);   // the visit is open and nothing is being sent
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [amend, setAmend] = useState("");
  // Telemetry (sent with the signature). active = touching/typing on this visible page; dictation = microphone on;
  // review = draft on screen; idle = visible, untouched; background = tab hidden. Latencies in ms.
  const tm = useRef({ active: 0, dictation: 0, review: 0, idle: 0, background: 0, manual: 0, lastInput: 0, openedAt: 0,
    contextMs: null as number | null, startAt: 0, startMs: null as number | null, partialMs: null as number | null,
    stopAt: 0, finalMs: null as number | null, structMs: null as number | null });
  const [secs, setSecs] = useState(0);
  const [prov, setProv] = useState<Note | null>(null);
  const base = useRef<Note | null>(null);   // the AI draft as it was made: what the physician corrected is measured against it
  const [next, setNext] = useState<any>(null);
  const [recSecs, setRecSecs] = useState(0);
  // Open recalls this visit completes: only what is ticked here is closed at Sign (the one booked for this visit is
  // pre-ticked); every other follow-up of the patient stays open.
  const [fulfil, setFulfil] = useState<Set<string> | null>(null);
  const fulfilRef = useRef<Set<string> | null>(null);

  // Keyboard navigation (J / K, search) waits while signing or structuring (lib/keys.ts).
  useEffect(() => { keys.setBusy(!!busy); return () => keys.setBusy(false); }, [busy]);
  useEffect(() => {
    setId(qs("id")); setMe(role()); tm.current.openedAt = tm.current.lastInput = performance.now();
    const touched = () => { tm.current.lastInput = performance.now(); };
    addEventListener("pointerdown", touched); addEventListener("keydown", touched);
    return () => { removeEventListener("pointerdown", touched); removeEventListener("keydown", touched); };
  }, []);
  // The working copy the server holds, laid over the AI draft the physician sees. The revision a screen works against is taken ONLY from a copy it
  // actually shows (or from its own save): a copy of an older AI draft is not applied, so it is shown as a conflict and its revision is NOT adopted.
  async function restore(d: any, e: any, force = false): Promise<Note | null> {
    const myId = idRef.current;
    let n: Note = { ...d.content, draft_version: d.version, sent_to_llm: d.content.sent_to_llm ?? "" }, conf: typeof conflict = null, review: dr.ServerReview | null = null;
    // The follow-ups this visit completes are the physician's decision and part of the working copy: an empty list is a decision too ("completes none"),
    // so the saved list replaces the appointment's default whenever a working copy is applied. The default stays only when nothing was saved.
    let savedFulfil: Set<string> | null = null;
    if (role() === "provider") {
      try {
        const b = await dr.getDraft(e.encounter_id ?? myId);
        if (idRef.current !== myId) return null;
        setMode("yes");
        if (b.working && !b.stale_source) {
          n = withWorking(n, b.working); rev.current = b.working.revision; review = b.review;
          if (Array.isArray(b.working.content.fulfilled_recalls)) savedFulfil = new Set(b.working.content.fulfilled_recalls);
        }
        else if (b.working) { rev.current = null; conf = { kind: "older", working: b.working, current: b.working.revision }; }
        else rev.current = 0;
      } catch (x) { rev.current = null; setMode(dr.toError(x).code === "unavailable" ? "no" : "unknown"); }
    }
    if (idRef.current !== myId || (noteRef.current && !force)) return null;   // another encounter, or something else filled the screen meanwhile
    const was = madeUnder(made, base.current, d.content); base.current = d.content;
    if (savedFulfil) { fulfilRef.current = savedFulfil; setFulfil(savedFulfil); }   // before the key below is computed, in the same tick as the note
    setTranscript((t) => carry(t, was, d.transcript ?? "")); setMade(d.transcript ?? ""); setNote(n); noteRef.current = n; pending.current = null;
    setSrv(review ? { items: review.items, assessmentMissing: review.assessment_missing, key: JSON.stringify(dr.contentOf(n as any, [...(fulfilRef.current ?? [])])) } : null);
    setConflict(conf);
    return n;
  }
  // Serialized save of THIS screen's content against the revision it loaded. The answer carries the server's own review (ids + fingerprints).
  // Never adopts a revision it has not shown: another writer gets a conflict, not an overwrite. A save with an unknown outcome is sent again as it was.
  const syncNow = (): Promise<"ok" | "conflict" | "off" | "failed"> => { const run = lock.current.then(doSync, doSync); lock.current = run.catch(() => {}); return run; };
  async function doSync(): Promise<"ok" | "conflict" | "off" | "failed"> {
    const myId = idRef.current;
    if (role() !== "provider" || routes.current === "no") return "off";
    if (conflictRef.current) return "conflict";
    try {
      for (let guard = 0; guard < 4; guard++) {
        const n = noteRef.current; if (!n) return "off";
        const key = JSON.stringify(dr.contentOf(n as any, [...(fulfilRef.current ?? [])]));
        if (rev.current == null && !pending.current) {   // never saw the server's copy (first look failed): look now; a copy found now was not shown, so it is a conflict
          const b = await dr.getDraft(myId);
          if (idRef.current !== myId) return "off";
          setMode("yes");
          if (b.working) { setConflict({ kind: "revision", working: b.working, current: b.working.revision }); return "conflict"; }
          rev.current = 0;
        }
        const a = pending.current ?? { requestId: dr.uuid(), key, body: { source_draft_version: n.draft_version!, expected_revision: rev.current ?? 0, request_id: "", content: dr.contentOf(n as any, [...(fulfilRef.current ?? [])]), review_decisions: [] } };
        a.body.request_id = a.requestId; pending.current = a; ownSaves.current.add(a.requestId);
        const saved = await dr.putDraft(myId, a.body).catch((x) => {
          const e = dr.toError(x);   // a save of this screen that nobody had heard about is no other window's change: go on from there
          if (e.code !== "revision_conflict" || !e.working || !ownSaves.current.has(e.working.request_id ?? "")) throw x;
          pending.current = null; rev.current = e.working.revision; return null;
        });
        if (!saved && idRef.current === myId) continue;
        if (!saved || idRef.current !== myId) return "off";
        pending.current = null; setSyncErr(""); setMode("yes");
        rev.current = saved.working!.revision;   // this screen wrote it, so this screen knows it
        setSrv({ items: saved.review?.items ?? [], assessmentMissing: !!saved.review?.assessment_missing, key: a.key });
        if (JSON.stringify(dr.contentOf((noteRef.current ?? n) as any, [...(fulfilRef.current ?? [])])) === a.key) return "ok";   // typed while saving: save again
      }
      return "ok";
    } catch (x) {
      if (idRef.current !== myId) return "off";
      const e = dr.toError(x);
      if (e.retryable) { setSyncErr(e.message); return "failed"; }   // outcome unknown: the same save (same request id) is sent again
      pending.current = null;
      if (e.code === "already_signed" && unsure.current) { settle("signed"); return "failed"; }   // by this screen's own lost signature
      if (e.code === "unavailable") { setMode("no"); rev.current = null; return "off"; }
      if (e.code === "revision_conflict" || e.code === "working_revision_stale") { setConflict({ kind: "revision", working: e.working ?? null, current: e.current_revision ?? e.working?.revision ?? null }); return "conflict"; }
      if (e.code === "source_draft_changed") { setConflict({ kind: "source", working: e.working ?? null, current: e.current_revision ?? e.working?.revision ?? null }); return "conflict"; }
      setSyncErr(e.message + (e.problems?.length ? " " + e.problems.join("; ") : "")); return "failed";
    }
  }
  const load = () => api(`/encounters/${id}`).then((e) => {
    tm.current.contextMs ??= Math.round(performance.now() - tm.current.openedAt);
    chartSeq.current++; setEnc(e); setMe(role());   // again: a new browser tab knows its role only after the first answer
    setFulfil((cur) => cur ?? new Set((e.context?.recalls ?? []).filter((r: any) => r.booked_for_this_visit).map((r: any) => r.recall_id)));
    // Reload: bring back the latest stored draft and its dictation, so nothing dictated is lost.
    const d = [...(e.notes ?? [])].reverse().find((n: any) => n.kind === "ai_draft");
    if (d && ["queued", "in-progress"].includes(e.status) && !noteRef.current) return restore(d, e);
  }).catch((x) => setMsg({ text: errText(x), cls: "bad" }));
  const [shown, setShown] = useState(false);       // what the server had for this visit is on the screen
  useEffect(() => void (id && load().then(() => setShown(true))), [id]);
  // the chart around the note can change while this page is open (an allergy added at the front desk): read again on coming back; the note is not touched
  const refreshChart = (background = false) => { const mine = ++chartSeq.current; return openNow.current ? api(`/encounters/${id}`, { background }).then((e) => { if (openNow.current && mine === chartSeq.current && e.encounter_id === idRef.current && ["queued", "in-progress"].includes(e.status)) setEnc((old: any) => newerChart(old, e, fulfilRef.current)); }).catch(() => {}) : undefined; };
  useReturn(() => void refreshChart());
  useEffect(() => { noteRef.current = note; }, [note]);
  useEffect(() => { idRef.current = id; }, [id]);
  const open = enc && ["queued", "in-progress"].includes(enc.status);
  openNow.current = !!open && !busy;
  // no assistant here, but what the doctor asked it to remember in the new screen is not forgotten, and signing ends it here too
  const kept = useKept(id, ASSISTANT_ENABLED && !!open && me === "provider" && enc.provider_id === claim("sub"));
  const words = useSpokenWords({ id, on: shown && !!open && me === "provider" && enc.provider_id === claim("sub"), text: transcript, made, version: note?.draft_version ?? 0, barred: !!recordingOf(note), notes: enc?.notes, loaded: enc?.words_revision, setText: setTranscript });

  const onCommit = useCallback((t: string) => {
    const c = tm.current;
    if (c.stopAt && c.finalMs == null) c.finalMs = Math.round(performance.now() - c.stopAt);   // stop -> final text
    setTranscript((s) => (s ? s + " " : "") + t);
  }, []);
  // Demo: the browser's own speech recognition when present (Chrome sends audio to Google: demo only).
  // Real app: on-device Whisper, audio never leaves the device. Both hooks always run (fixed hook order).
  const whisper = useDictation(onCommit);
  const browser = useBrowserSpeech(onCommit);
  const [useBrowser, setUseBrowser] = useState(false);
  useEffect(() => setUseBrowser(DEMO && hasBrowserSpeech()), []);
  const dict = useBrowser ? browser : whisper;
  const listening = dict.status === "listening", micOn = listening || dict.status === "loading";
  const wave = useWave(listening);

  useEffect(() => {
    const t = setInterval(() => {
      if (!open || me !== "provider") return;
      const c = tm.current;
      if (document.visibilityState !== "visible") c.background++;
      else if (listening) { c.dictation++; setRecSecs((s) => s + 1); }
      else if (performance.now() - c.lastInput < IDLE_AFTER_MS) setSecs(++c.active);
      else c.idle++;
      if (note) c.review++;
    }, 1000);
    return () => clearInterval(t);
  }, [open, me, listening, note]);
  // Dictation latencies: button -> microphone live, and microphone live -> first words on screen.
  useEffect(() => {
    const c = tm.current;
    if (listening && c.startAt && c.startMs == null) c.startMs = Math.round(performance.now() - c.startAt);
    if (dict.partial && c.startAt && c.partialMs == null) c.partialMs = Math.round(performance.now() - c.startAt);
  }, [listening, dict.partial]);
  const startStop = () => {
    if (micOn) { tm.current.stopAt = performance.now(); dict.stop(); return; }
    Object.assign(tm.current, { startAt: performance.now(), startMs: null, partialMs: null, stopAt: 0, finalMs: null });
    dict.start();
  };

  // Background structuring while the physician talks: a provisional preview, never stored and never signable.
  useEffect(() => {
    if (!open || me !== "provider" || note || transcript.trim().length < 25 || whisper.asks(transcript).length) return;   // not with an open question about the words
    const t = setTimeout(() => api<Note>(`/encounters/${id}/process?provisional=true`, { body: { transcript }, own: 60000 })
      .then((n) => setProv(n.provisional ? n : null)).catch(() => {}), 1500);
    return () => clearTimeout(t);
  }, [transcript, note, open, me]);

  // Pressed while dictating: stop, let the last words arrive, then make the note (when they cannot arrive, the page says so and the physician decides).
  const [finishing, setFinishing] = useState(false);
  useEffect(() => whisper.tell(chartOf(enc?.context)), [enc?.context]);   // eslint-disable-line react-hooks/exhaustive-deps
  // Words that are in no note yet and still need a decision (a passage without words, a name that may be a drug): first answered, then the note is made.
  const from = note && transcript.startsWith(made) ? made.length : 0, unclear = !recordingOf(note) && whisper.asks(transcript, from).length > 0, tx = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { if (!finishing || dict.pending) return; setFinishing(false); if (dict.status !== "error" && !unclear) void processNote(); }, [finishing, dict.pending, dict.status, transcript]);   // eslint-disable-line react-hooks/exhaustive-deps
  const makeNote = () => {
    const n = note && base.current ? dr.diffContent(dr.contentOf(note as any, []), dr.contentOf(base.current as any, [])).length : 0;
    if (n && mode !== "yes" && !confirm(`This makes a new draft and replaces your ${n} correction${n > 1 ? "s" : ""}. Go on?`)) return;
    if (dict.pending) { tm.current.stopAt = performance.now(); dict.stop(); setFinishing(true); } else void processNote();
  };
  async function processNote() {
    if (!transcript.trim() || recordingOf(note)) return;
    setBusy("Structuring the note...");
    const t0 = performance.now();
    await words.flush(3000);   // kept as they stand now: should this page end before the answer comes, no older wording comes back beside the note
    try {
      // What the physician changed in the note stays (backend/app/additions.py, keep): it is saved first, and the new note is made around that very copy
      const s = note ? await syncNow() : "off", keep = s === "ok" ? rev.current : null, was = note?.draft_version;
      if (s === "conflict" || s === "failed") { setMsg({ text: `No new note was made: ${s === "conflict" ? "a newer version of this note exists, from another window or from your last press." : "your corrections could not be saved."}`, cls: "bad" }); setBusy(""); return; }
      // The final draft: checked again against the full dictation and stored; only this one can be signed.
      const { kept: mine, ...n } = await api<Note & { kept?: dr.DraftBody }>(`/encounters/${id}/process`, { body: { transcript, known: words.known(), ...(keep && { working_revision: keep }) } });
      tm.current.structMs = Math.round(performance.now() - t0);
      const reads = (n as { transcript?: string }).transcript ?? transcript; delete (n as { transcript?: string }).transcript;      // instructions pressed at the visit assistant for the last note (backend/app/told.py)
      if (reads !== transcript) setTranscript((t) => (t.startsWith(transcript) ? reads + t.slice(transcript.length) : carry(t, transcript, reads)));
      base.current = n; setMade(reads);
      const now = mine?.working ? withWorking(n, mine.working) : n;      // the note as the physician has it, with the new words in it: saved already
      setNote(now); noteRef.current = now; setProv(null); if (!mine?.working) setAck({}); setMsg(mine && n.draft_version === was ? { text: "Nothing new was said. Your note stays as it is.", cls: "ok" } : null); setConflict(null); setRescued([]);
      // The new draft is saved by the normal autosave against the revision this screen already knows (never a freshly fetched one): if another window saved meanwhile, that is a conflict.
      pending.current = null; setSrv(null); if (mine?.working) rev.current = mine.working.revision;
      openNow.current = true; refreshChart();
    } catch (x) {
      const e = dr.toError(x); if (e.code === "revision_conflict") setConflict({ kind: "revision", working: e.working ?? null, current: e.current_revision ?? null });      // saved in another window meanwhile
      setMsg({ text: errText(x), cls: "bad" });
    }
    setBusy("");
  }

  const unsure = useRef(false), found = useRef(false), sent = useRef<dr.Content | null>(null);   // a signature went out and its answer was lost; what it held
  const screen = () => (noteRef.current ? dr.contentOf(noteRef.current as any, [...(fulfilRef.current ?? [])].sort()) : null);
  const settle = (s: "signed" | "cancelled" | "open" | "unknown") => {
    if (s !== "signed") { unsure.current = true; setMsg({ text: (s === "cancelled" ? "Not signed. " : "") + LOST[s], cls: "bad" }); return; }
    found.current = true; setMsg({ text: "Signed. " + signedText(sent.current, screen()), cls: "ok" }); setNote(null); setSrv(null); load();
  };
  async function sign() {
    if (!note) return;
    setBusy("Signing...");
    const told = new Set(kept.reminders.map((r) => r.item)); await kept.fresh(3000);      // one more, made in another window: it would end unseen
    if (kept.now().reminders.some((r) => !told.has(r.item))) { setMsg({ text: "Not signed yet: there is a reminder from another window, below. Press Review & Sign once more when you have seen it.", cls: "warn" }); setBusy(""); return; }
    if (unsure.current) { const s = await afterLostAnswer(id, 1); if (s !== "open") { settle(s); setBusy(""); return; } }
    // Exactly what the physician was looking at when pressing the button. The page is locked while signing; this is the second guard: if the content is
    // not exactly this when the request is about to go, nothing is sent (see below).
    const clickKey = JSON.stringify(dr.contentOf(note as any, [...(fulfil ?? [])]));
    try {
      await words.flush(4000);   // words that were just left out must be gone there too
      const c = tm.current;
      // Server protocol (physician-draft routes present): the server reviews the exact note and gives each item an id and a fingerprint of the value
      // it reviewed. A confirmation is that fingerprint as the physician saw it. At sign time the note is saved again and the server's CURRENT review is
      // compared with what was confirmed: a fingerprint that changed (for example a technician value edited after the confirmation) cancels that confirmation,
      // the item is shown open again, and nothing is sent. A fresh fingerprint is never attached to an old confirmation.
      // Without the routes (404) the older bare ids go, bound only to the on-screen value (nothing stricter exists there).
      let proto: { acknowledgements: { item_id: string; fingerprint: string }[]; working_revision: number } | null = null;
      let ticked: string[] = [];
      if (mode !== "no" && me === "provider") {
        const r0 = await syncNow();
        if (found.current) { setBusy(""); return; }   // the save itself found out that this visit is signed
        if (r0 === "conflict") { setMsg({ text: "Not signed: this visit was changed in another window or a newer draft exists. Your edits are still on this screen. Choose below how to continue.", cls: "bad" }); setBusy(""); return; }
        if (r0 === "failed") { setMsg({ text: "Not signed: this screen could not check the note with the server (" + (syncErr || "no answer") + "). Your edits are kept; try again.", cls: "bad" }); setBusy(""); return; }
        if (r0 === "ok") {
          const sv = srvRef.current!, blocking = sv.items.filter((i) => i.blocking);
          const changed = blocking.filter((i) => i.item_id in ack && ack[i.item_id] !== stamp(note, i));
          const open = blocking.filter((i) => ack[i.item_id] !== stamp(note, i));
          if (changed.length) setAck((a) => Object.fromEntries(Object.entries(a).filter(([k]) => !changed.some((i) => i.item_id === k))));
          if (open.length || sv.assessmentMissing) {
            setMsg({ text: "Not signed. " + (changed.length ? "What you confirmed has changed on the server (" + changed.map((i) => i.message).join("; ") + "): check the current value and confirm it again. " : "")
              + (open.length ? "Still to confirm: " + open.map((i) => i.message).join("; ") + ". " : "") + (sv.assessmentMissing ? "An assessment is required. " : "") + "Nothing was sent.", cls: "bad" });
            setBusy(""); return;
          }
          proto = { working_revision: rev.current!, acknowledgements: blocking.map((i) => ({ item_id: i.item_id, fingerprint: ack[i.item_id].split("\u0000")[0] })) };
        }
      }
      if (!proto) ticked = Object.keys(ack).filter((k) => ackList(k));
      // What was saved, reviewed and confirmed must be exactly what is signed: an edit that got in after the click is kept on screen (and saved by the
      // normal autosave) but never signed unseen; the physician reviews it and presses sign again.
      if (JSON.stringify(dr.contentOf((noteRef.current ?? note) as any, [...(fulfilRef.current ?? [])])) !== clickKey) {
        setMsg({ text: "Not signed: the note was changed after you pressed Review & Sign. Your change is kept. Check the note again and press Review & Sign once more. Nothing was sent.", cls: "bad" });
        setBusy(""); return;
      }
      sent.current = screen();
      const r = await api(`/encounters/${id}/sign`, { own: 60000, body: { draft_version: note.draft_version, ...(proto ?? { acknowledged: ticked }),
        findings: note.findings, billing: note.billing, orders: note.orders, medications: note.medications, follow_up: note.follow_up, treatments: sent.current!.treatments,
        fulfilled_recalls: [...(fulfil ?? [])], ...(note.told?.length && { told: note.told }),
        telemetry: { active_seconds: c.active, dictation_seconds: c.dictation, review_seconds: c.review, idle_seconds: c.idle,
          background_seconds: c.background, open_to_context_ms: c.contextMs, dictation_start_ms: c.startMs,
          partial_latency_ms: c.partialMs, final_transcript_ms: c.finalMs, structuring_ms: c.structMs, edits, manual_entries: c.manual } } });
      setMsg({ text: `Signed. Your active time on this visit: ${mmss(c.active)}. Claim ${r.claim_review.length ? "sent to billing review (" + r.claim_review.join("; ") + ")" : "queued for submission"}` +
        (r.recall_due ? `; follow-up due ${(r.recalls_due ?? [r.recall_due]).join(" and ")}.` : "."), cls: "ok" });
      setNote(null); setSrv(null); load();
      // Straight on to the next patient who is ready (no trip back to the list).
      nextReady(id).then(setNext).catch(() => {});
    } catch (x: any) {
      // Nothing is lost: the note, the edits and the ticks stay on screen. A structured refusal lists what the server still wants resolved.
      const e = dr.toError(x), lost = lostAnswer(x) ? await afterLostAnswer(id) : unsure.current && x?.status === 409 ? await afterLostAnswer(id, 1) : null;
      if (lost && (lostAnswer(x) || lost === "signed")) settle(lost);
      else if (x?.detail?.code === "words_elsewhere") words.refusedSign(x.detail.message, (text) => setMsg({ text, cls: "bad" }));
      else if (e.code === "review_required") {
        const stale = new Set((x?.detail?.review?.rejected_acknowledgements ?? []).map((a: any) => a.item_id));
        if (mode !== "no" && e.review?.items) {   // the server's own current review replaces what the screen knew; confirmations that no longer match are dropped
          const fresh: dr.SItem[] = e.review.items as any;
          setSrv({ items: fresh, assessmentMissing: false, key: srvRef.current?.key ?? "" });
          setAck((a) => Object.fromEntries(Object.entries(a).filter(([k]) => !stale.has(k) && fresh.some((i) => i.item_id === k && stamp(note, i) === a[k]))));
        } else {
          setAck((a) => Object.fromEntries(Object.entries(a).filter(([k]) => !stale.has(k))));
          // items the screen did not know about (e.g. found because the physician edited a value) get their own tick box
          setNote((n) => n && { ...n, review: [...n.review, ...(e.review?.items ?? []).filter((i: any) => i.blocking !== false && !n.review.some((r) => itemId(r) === i.item_id))
            .map((i: any) => ({ kind: i.kind, field: i.field, message: i.message, sid: i.item_id, cat: i.category }))] });
        }
        setMsg({ text: "Not signed. The server still needs you to resolve: " + ((e.review?.items ?? []).map((i: any) => i.message).join("; ") || (e.problems ?? []).join("; ")) + ". Your edits are kept; confirm each item again after checking its current value.", cls: "bad" });
      } else if (e.code === "revision_conflict" || e.code === "working_revision_stale" || e.code === "source_draft_changed") {
        // Nothing was signed and nothing was overwritten. The newer version is shown next to this screen's own entries; the physician chooses.
        setConflict({ kind: e.code === "source_draft_changed" ? "source" : "revision", working: e.working ?? null, current: e.current_revision ?? e.working?.revision ?? null });
        setMsg({ text: "Not signed: this visit was changed in another window or a newer draft exists. Your edits are still on this screen. Choose below how to continue.", cls: "bad" });
      } else setMsg({ text: errText(x), cls: "bad" });
    }
    setBusy("");
  }
  async function addAmendment() {
    try { await api(`/encounters/${id}/amend`, { body: { text: amend } }); setAmend(""); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    load();      // after a lost answer, too: it may be there
  }

  // Prescriptions or the drugs given today changed: re-run the allergy / drug-disease checks (same rules the server applies at Sign).
  const medKey = JSON.stringify(note && [note.medications, givenToday(note)]), chartKey = [...(enc?.context?.allergies ?? []), ...(enc?.context?.problems ?? [])].map((a: any) => a.allergy_id ?? a.problem_id).join();
  useEffect(() => {
    if (!note) return;
    let newest = true;   // the answer about an earlier list may come late, after the newer one
    const t = setTimeout(() => checkMeds(id, note)
      .then((stop) => newest && setNote((n) => n && { ...n, alerts: [...n.alerts.filter((a) => a.severity !== "stop"), ...stop] })).catch(() => {}), 400);
    return () => { newest = false; clearTimeout(t); };
  }, [medKey, chartKey]);
  // Editing never resolves a warning (the physician ticks it); clearing a finding drops that finding's own
  // unsupported / wrong-eye / hedged items, because it is no longer documented. Same rule as the server.
  const setField = (k: string, v: string) => { setEdits((n) => n + 1); setNote((n) => n && { ...n, findings: { ...n.findings, [k]: v || null } }); };
  const upd = (fn: (n: Note) => Note) => { setEdits((n) => n + 1); setNote((n) => n && fn(n)); };
  // A tick made about an older value counts as unticked: clicking confirms the CURRENT value.
  fulfilRef.current = fulfil;
  const contentKey = note ? JSON.stringify(dr.contentOf(note as any, [...(fulfil ?? [])])) : "";
  // "synced": the server has reviewed exactly what is on screen. Only then can an item be confirmed or the note signed (server mode).
  const synced = mode === "yes" && !!srv && srv.key === contentKey && !conflict;
  const toggle = (k: string) => {
    if (mode === "yes") {   // the confirmation IS the server's fingerprint of the item as shown now; no fingerprint (not synced) = nothing to confirm
      const it = srv?.items.find((i) => i.item_id === k);
      if (!it || !synced) return;
      setAck((a) => { const b = { ...a }; if (b[k] === stamp(note, it)) delete b[k]; else b[k] = stamp(note, it); return b; });
      return;
    }
    setAck((a) => { const b = { ...a }; if (k in b && b[k] === scopeOf(note, k)) delete b[k]; else b[k] = scopeOf(note, k); return b; });
  };
  // Autosave: the working copy follows the screen (debounced, serialized), so the server's review of what is shown is always on its way back.
  useEffect(() => {
    if (!note || !open || me !== "provider" || mode === "no" || conflict) return;
    if (srvRef.current?.key === contentKey && !pending.current) return;
    const t = setTimeout(() => { void syncNow(); }, pending.current ? 4000 : 900);
    return () => clearTimeout(t);
  }, [contentKey, conflict, mode, open, me, retry, !!note]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (syncErr && retry < 3) { const t = setTimeout(() => setRetry((r) => r + 1), 4000); return () => clearTimeout(t); } }, [syncErr, retry]);

  // ---- conflict choices (explicit; nothing here signs) ----
  const mineVsSaved = () => (conflict?.working && note ? dr.diffContent(dr.contentOf(note as any, [...(fulfil ?? [])]), conflict.working.content) : []);
  // Show the saved / newer version. This screen's own differing entries are kept in the list below, never merged in silently.
  // Confirmations stay only where the value they were made about is still what is on screen (ticks are bound to values).
  async function loadSaved() {
    const lost = mineVsSaved().filter((d) => d.mine).map((d) => ({ field: d.field, value: d.mine }));
    try {
      const e = await api<any>(`/encounters/${id}`);
      const d = [...(e.notes ?? [])].reverse().find((n: any) => n.kind === "ai_draft");
      if (!d) return;
      chartSeq.current++; setEnc(e); setEdits(0);
      const n = await restore(d, e, true);
      setConflict(null); setRescued(lost);
      setMsg({ text: n ? "The saved version is loaded. Confirm again anything that changed, then sign." : "Could not load the saved version.", cls: n ? "ok" : "bad" });
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  }
  // The physician looked at the difference and chose to replace the saved version with what is on this screen.
  const keepMine = () => { if (conflict?.current == null) return; rev.current = conflict.current; conflictRef.current = null; setConflict(null); setMsg(null);
    void syncNow().then((r) => { if (r === "ok") setMsg({ text: "This screen's version is now saved over the other one. Nothing was signed: press Review & Sign when you are ready.", cls: "ok" }); else if (r !== "conflict") setMsg({ text: "Not saved over the other version yet: the server did not take it. It stays on this screen and is saved as soon as that works.", cls: "bad" }); }); };

  // Words said or typed after the note was made are in no note yet: signing asks for a decision about them, and leaving the page asks first (like every
  // other unsaved word, an amendment still being typed, a running microphone and a signature on its way).
  const more = open && note && me === "provider" ? saidSince(transcript, made) : "", since = [...(more ? [{ message: "words dictated after this note was made" }] : []), ...(dict.pending && note ? [{ message: "the dictation is still running" }] : []),
    ...(note && words.other ? [{ message: "words dictated in another window are in no note yet (see the dictation)" }] : [])];
  const lose = useRef("");
  lose.current = busy === "Signing..." ? "The note is being signed. Leave anyway?" : amend.trim() ? "Your amendment is not saved yet. Leave and lose it?" : !open || me !== "provider" ? ""
    : dict.pending || (!words.saved && (more || (!note && transcript.trim()))) || (note && mode === "yes" && !synced) ? "Your latest words or edits are not saved yet. Leave and lose them?"
    : note && mode !== "yes" ? "This draft is not kept on the server. Leave this visit and lose it?" : "";
  useEffect(() => keys.askBeforeLeaving(() => lose.current), []);

  if (!enc) return <Shell><p className="muted">Loading...</p><Msg m={msg} /></Shell>;
  const f = enc.findings ?? {}, ctx = enc.context;
  const cleared = (i: Item) => i.kind !== "contradiction" && !!i.field && empty(note?.findings[i.field]) && !empty(base.current?.findings[i.field]);
  const ackList = (k: string) => mode === "yes" ? !!srv?.items.some((i) => i.item_id === k && stamp(note, i) === ack[k]) : k in ack && ack[k] === scopeOf(note, k);
  const live = (note?.review ?? []).filter((i) => (BLOCKING.includes(i.kind) || i.sid) && !cleared(i));
  const sBlocking = (srv?.items ?? []).filter((i) => i.blocking), sOpen = sBlocking.filter((i) => !ackList(i.item_id));
  const flagged = new Set(mode === "yes" ? sOpen.map((i) => i.field) : live.filter((i) => !ackList(itemId(i))).map((i) => i.field));
  const openItems = note && mode === "yes" ? [...sOpen, ...(srv?.assessmentMissing ? [{ message: "an assessment is required" }] : []), ...(synced ? [] : [{ message: "checking the note with the server" }]), ...since]
    : note ? [...live.filter((i) => !ackList(itemId(i))), ...note.alerts.filter((a) => a.severity === "stop" && !ackList(a.id)),
    ...(empty(note.findings.assessment_text?.trim()) ? [{ message: "an assessment is required" }] : []), ...since] : [];
  const evidence = (k: string) => note?.evidence.filter((e) => e.field === k).map((e) => e.quote).join(" | ");
  const rows = EXAM.filter(([k]) => showAll || note?.findings[`${k}_od`] || note?.findings[`${k}_os`] || flagged.has(`${k}_od`) || flagged.has(`${k}_os`));
  const signedNote = [...(enc.notes ?? [])].reverse().find((n: any) => n.kind === "signed");

  return (
    <Shell wide crumb={<><a href={link("/worklist")}>Today</a><span aria-hidden="true">›</span><b>{enc.last_name}, {enc.first_name}</b><span aria-hidden="true">›</span><span>Visit note</span></>}
      right={WORKSPACE_ENABLED ? <a className="btn" href={link(`/visit?id=${id}`)} data-testid="to-workspace">Use the new visit screen</a> : undefined}>
      {/* A. Patient header: identity, status, allergies, alerts, technician measurements */}
      <div className="card banner">
        <div className="row between">
          <div>
            <h1 style={{ margin: 0 }}>{enc.last_name}, {enc.first_name}</h1>
            <span className="muted">DOB {enc.dob} · ID {String(enc.patient_id).slice(0, 8)} · {enc.date_of_service} · {enc.chief_complaint ?? "no reason given"} </span>
            <span className={"pill " + (open ? (enc.intake_done_at ? "ok" : "warn") : "")}>{open ? (enc.intake_done_at ? "intake complete" : "intake not finished") : enc.status}</span> <LanguageChip p={enc} />
          </div>
          {open && me === "provider" && <div className={"timer " + (secs < 60 ? "ok" : "warn")} title="Your time on this visit (only while the page is visible)">{mmss(secs)}</div>}
        </div>
        {open && <UrgentLine enc={enc} provider={me === "provider"} refresh={refreshChart} />}
        {open && <OtherChart pid={enc.patient_id} rows={ctx.other_charts} mixed={ctx.mixed_up} />}
        <div className="row" style={{ marginTop: 8 }}>
          {ctx.allergies.length ? ctx.allergies.map((a: any) => <span key={a.allergy_id} className="chip bad">Allergy: {a.substance}</span>)
            : saidNone(ctx, "allergies") ? <span className="chip">No known allergies · asked {saidNone(ctx, "allergies").asked_on}</span>
            : <span className="chip warn">No allergies recorded</span>}
          {ctx.alerts.map((a: Alert) => <span key={a.id} className={"chip " + (a.severity === "info" ? "" : "warn")} title={a.source}>{a.message}</span>)}
        </div>
      </div>
      <div className="card">
        <div className="meas">
          {[["VA sc", "va_sc"], ["VA cc", "va_cc"], ["IOP", "iop"]].map(([label, k]) => (
            <div key={k}><span>{label} OD / OS</span><b>{f[`${k}_od`] ?? "–"} / {f[`${k}_os`] ?? "–"}</b></div>))}
          {(f.pupils_od || f.pupils_os) && <div><span>Pupils</span><b style={{ fontSize: 15 }}>{f.pupils_od ?? "–"} / {f.pupils_os ?? "–"}</b></div>}
          {!enc.intake_done_at && open && <div className="warn" style={{ alignSelf: "center" }}>Technician has not finished intake</div>}
        </div>
      </div>
      <Msg m={msg} />
      {kept.reminders.length > 0 && <div className="ws askchart" data-testid="kept-reminders"><Reminders a={{ ...kept, reminded: kept.done }} /></div>}
      {(ctx.next_time ?? []).length > 0 && <div className="ws askchart"><NextTime rows={ctx.next_time} visit={id} today={enc.date_of_service} provider={me === "provider"} off={!open} reload={refreshChart}
        change={(rows) => { chartSeq.current++; setEnc((old: any) => old && { ...old, context: { ...old.context, next_time: rows } }); void refreshChart(); }} /></div>}
      {conflict && (
        <div className="alert warn" role="alert" data-testid="classic-conflict">
          <b>{conflict.kind === "source" ? "A newer AI draft exists for this visit, made in another window or by your last press." : conflict.kind === "older" ? "A saved draft exists for an older AI version of this visit." : "A newer saved version of this visit exists."}</b> Nothing was signed and nothing of yours was overwritten.
          {mineVsSaved().length > 0 && <ul>{mineVsSaved().map((d) => <li key={d.field}><b>{d.field}</b>: this screen “{d.mine || "empty"}”, saved version “{d.theirs || "empty"}”</li>)}</ul>}
          <div className="row">
            {conflict.kind !== "older" && <button className="primary" onClick={loadSaved}>{conflict.kind === "source" ? "Load the newer AI draft" : "Load the saved version"}</button>}
            {conflict.kind !== "source" && conflict.current != null && <button onClick={keepMine}>Keep this screen and replace the saved version</button>}
          </div>
        </div>)}
      {rescued.length > 0 && (
        <div className="alert" data-testid="classic-rescued"><b>Your entries that the loaded version does not contain</b> (not applied; type them again if still needed):
          <ul>{rescued.map((r) => <li key={r.field}>{r.field}: {r.value}</li>)}</ul>
          <button className="link" onClick={() => setRescued([])}>Dismiss</button></div>)}
      {next && <div className="alert ok row between"><span>Next ready: <b>{next.last_name}, {next.first_name}</b> {next.chief_complaint ?? ""}</span>
        <button className="primary" onClick={() => leaveTo("/visit?id=" + next.encounter_id)}>Open next patient</button></div>}

      {finishing && note && <div className="alert warn" role="status">Your last words are still being written down; then the note is made. <button className="link" onClick={() => setFinishing(false)} data-testid="no-wait">Keep this note for now</button></div>}
      {/* While a signature is on its way the page is read-only (disabled fieldset): the note that is signed is the one that was reviewed.
          So it is while a new draft is being made (or waits for the last dictated words): it would replace what is typed into this one meanwhile. */}
      <fieldset className="split" disabled={!!busy || (finishing && !!note)} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
        {/* Prepared context: from the chart, each item with its source and date */}
        <aside className="card">
          <h3>Problems</h3>
          {ctx.problems.length ? ctx.problems.map((p: any) => <div key={p.problem_id} className="item">{p.description} {EYE(p.eye)} <span className="src">{p.code} · {day(p.recorded_at)}</span></div>) : <p className="muted">None recorded.</p>}
          <h3 style={{ marginTop: 12 }}>Medications</h3>
          {ctx.medications.length ? ctx.medications.map((m: any) => <div key={m.med_id} className="item">{m.name} {EYE(m.eye)} {m.sig} <span className="src">{m.source} · {day(m.recorded_at)}</span><UseWords m={m} /></div>) : <p className="muted">None recorded.</p>}
          <h3 style={{ marginTop: 12 }}>Treatments</h3>
          <TreatmentHistory rows={ctx.treatments} visit={enc} />
          <h3 style={{ marginTop: 12 }}>Previous visits</h3>
          {ctx.previous.length ? ctx.previous.map((p: any) => (
            <div key={p.encounter_id} className="item"><b>{day(p.date_of_service)}</b> <span className="src">{p.provider}</span>
              <div>{p.assessment_text}</div>{p.plan_text && <div className="muted">Plan: {p.plan_text}</div>}{(p.amendments ?? []).map((a: any) => <div key={a.at}><b>Amended {day(a.at)}:</b> {a.text}</div>)}
              {(p.iop_od != null || p.iop_os != null) && <div className="muted">IOP {p.iop_od ?? "–"} / {p.iop_os ?? "–"}</div>}</div>)) : <p className="muted">First visit here.</p>}
          {ctx.open_tasks.length > 0 && <><h3 style={{ marginTop: 12 }}>Open items</h3>
            {ctx.open_tasks.map((t: any) => <div key={t.task_id} className="item">{t.title} <span className="src">{t.role} · {day(t.created_at)}</span></div>)}</>}
          {ctx.recalls.length > 0 && <><h3 style={{ marginTop: 12 }}>Follow-ups due</h3>
            {ctx.recalls.map((r: any) => <div key={r.recall_id} className="item">{r.reason || "follow-up"} <span className="src">due {day(r.due_on)} · {r.status}</span>
              {open && me === "provider" && <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={!!fulfil?.has(r.recall_id)}
                onChange={() => setFulfil((f) => { const g = new Set(f ?? []); g.has(r.recall_id) ? g.delete(r.recall_id) : g.add(r.recall_id); return g; })} />
                Completed by this visit</label>}</div>)}</>}
          <div style={{ marginTop: 12 }}><ImagingPanel pid={enc.patient_id} encounterId={enc.encounter_id} compact
            canUpload={me === "provider" || me === "technician"} canRemove={me === "provider" || me === "admin"} /></div>
          <h3 style={{ marginTop: 12 }}>Insurance</h3>
          {ctx.eligibility ? <div className="item">{ctx.eligibility.active ? "Active" : "Not active"} · {ctx.eligibility.plan_name} <span className="src">checked {day(ctx.eligibility.checked_at)}</span></div> : <p className="muted">Not checked.</p>}
          <p><a className="btn" href={link(`/patient?id=${enc.patient_id}`)}>Full chart</a></p>
        </aside>

        <div>
          {/* B. Dictation */}
          {open && me === "provider" && (
            <section className="card">
              <div className="row">
                <button className={"big " + (listening ? "rec" : "primary")} onClick={startStop}>
                  {micOn ? "Pause" : transcript ? "Resume dictation" : "Start dictation"}
                </button>
                {listening && <><span className="dot" aria-label="recording" /><canvas ref={wave} className="wave" width={160} height={40} /></>}
                <span className="timer" style={{ fontSize: 16 }}>{mmss(recSecs)}</span>
                <span style={{ flex: 1 }} />
                <button className="big" onClick={makeNote} disabled={!transcript.trim() || !!busy || finishing || unclear || !!recordingOf(note)} title={unclear ? "First answer the questions under the text" : undefined}>{note ? "Re-structure" : "Done: structure note"}</button>
              </div>
              <p className="muted">{useBrowser ? "Demo: your browser's speech recognition (Chrome sends audio to Google; demo patients only)." : "Speech is transcribed on this device; only de-identified text goes to the structuring service."}</p>
              {dict.status === "error" && <p className="bad" role="alert">Dictation stopped: {dict.error || "microphone not available"}. Press the button to try again, or type below.</p>}
              <SpeechLoading dict={dict} />
              {!dict.fetching && dict.pending && dict.status === "idle" && <p className="small" role="status">Writing down your last words…</p>}
              {recordingOf(note) && <p className="muted">This note was made from the recorded conversation. Correct it and add to it in the note itself.</p>}
              <textarea ref={tx} readOnly={!!recordingOf(note)} value={transcript} onChange={(e) => { if (!listening) tm.current.manual++; setTranscript(e.target.value); }} aria-label="Dictation"
                placeholder="Speak naturally, e.g. Lids OU normal. Lens OS 2+ NS. Macula OD drusen. Assessment: cataract OS. Plan: continue latanoprost OU qHS, return 6 months." />
              {more && !busy && <div className="alert warn" role="status" data-testid="more">{changedSince(transcript, made) ? <><b>The dictation was changed after this note was made{reworded(transcript, made) ? ":" : "."}</b>{reworded(transcript, made) && ` “${reworded(transcript, made)}”`}</> : <><b>Not in this note yet:</b> “{more}”</>} {recordingOf(note) ? "This note was made from the recorded conversation: write into it what belongs there, then" : "Press Re-structure to make the note again, or"} <button className="link" onClick={() => setTranscript(made)} data-testid="more-out">{changedSince(transcript, made) ? "keep the note as it is" : "leave these words out"}</button></div>}
              <WordsKept words={words} off={!!busy} />
              {!useBrowser && whisper.noisy && <p className="bad" role="status">Only noise is heard, no voice. If you are speaking, come closer to the microphone.</p>}
              {!useBrowser && whisper.silent && <p role="status" data-testid="speech-silent">Nothing heard yet. If you are speaking, check that the microphone is not muted and that the browser uses the right one.</p>}
              {dict.partial && <p className="partial">{dict.partial}</p>}
              {!recordingOf(note) && <Heard dict={whisper} text={transcript} from={from} note={note} setText={setTranscript} box={() => tx.current} off={!!busy} />}
              {busy && <p className="muted">{busy}</p>}
              {prov && !note && (
                <div className="alert" aria-live="polite">
                  <b>Provisional</b> <span className="muted">(preview while you talk; not saved, cannot be signed. Press Done to make the draft.)</span>
                  <div>{Object.entries(prov.findings).filter(([, v]) => !empty(v)).map(([k, v]) => <span key={k} className="chip">{k.replace(/_/g, " ")}: {v}</span>)}</div>
                  {prov.review.filter((i) => BLOCKING.includes(i.kind)).length > 0 && <div className="warn">{prov.review.filter((i) => BLOCKING.includes(i.kind)).length} item(s) will need your review</div>}
                </div>)}
            </section>
          )}

          {/* C/D. Structured draft, review items, codes */}
          {note && open && (
            <section className="card">
              <div className="row between"><h2>Draft note <span className="muted">v{note.draft_version}</span></h2>
                <span className={"pill " + (note.simulated ? "warn" : "")} title="What produced this draft">{note.simulated ? "Simulated draft: keyword parser, not AI" : note.model}</span></div>
              {mode === "yes" ? (
                <>
                  {!srv && !conflict && <p className="muted">Checking the note with the server...</p>}
                  {syncErr && <p className="bad" role="alert">Could not check the note with the server: {syncErr} <button className="link" onClick={() => { setRetry(0); void syncNow(); }}>Try again</button></p>}
                  {(srv?.items ?? []).map((i) => {
                    const acked = ackList(i.item_id);
                    return (
                      <div key={i.item_id} className={"alert " + (i.blocking && !acked ? "warn" : "ok")} data-item={i.item_id}>
                        <label className="row" style={{ color: "var(--ink)", fontSize: 15 }}>
                          {i.blocking && <input type="checkbox" style={{ width: 24, minHeight: 24 }} checked={acked} disabled={!synced} onChange={() => toggle(i.item_id)} />}
                          <span style={{ flex: 1 }}><b>{i.kind}</b>: {i.message}</span>
                        </label>
                        {!acked && dropDiagnosis(note, i) && <button data-testid="drop-dx" onClick={() => upd((n) => dropDiagnosis(n, i)?.note ?? n)}>Remove {dropDiagnosis(note, i)!.code}</button>}
                      </div>);
                  })}
                </>
              ) : [...note.review, ...note.alerts.map((a) => ({ kind: a.severity === "stop" ? "alert" : "info", field: a.id, message: a.message }))].map((i) => {
                const k = (i as Item).sid ?? (i.kind === "alert" || i.kind === "info" ? i.field! : itemId(i as Item));
                const blocking = ((BLOCKING.includes(i.kind) || !!(i as Item).sid) && !cleared(i as Item)) || i.kind === "alert";
                return (
                  <div key={k} className={"alert " + (blocking && !ackList(k) ? "warn" : "ok")}>
                    <label className="row" style={{ color: "var(--ink)", fontSize: 15 }}>
                      {blocking && <input type="checkbox" style={{ width: 24, minHeight: 24 }} checked={ackList(k)} onChange={() => toggle(k)} />}
                      <span style={{ flex: 1 }}><b>{i.kind}</b>: {i.message}</span>
                    </label>
                  </div>);
              })}
              <table>
                <thead><tr><th /><th>OD (right)</th><th>OS (left)</th></tr></thead>
                <tbody>
                  {rows.map(([k, label, seg], n) => (
                    <tr key={k}>
                      <td>{(n === 0 || rows[n - 1][2] !== seg) && <div className="src" style={{ margin: 0 }}>{seg}</div>}{label}</td>
                      {["od", "os"].map((e) => {
                        const key = `${k}_${e}`, hot = flagged.has(key);
                        return <td key={e}><input value={note.findings[key] ?? ""} placeholder="not examined" title={evidence(key) ? "Dictated: " + evidence(key) : ""}
                          style={hot ? { borderColor: "var(--warn)", background: "var(--warn-bg)" } : undefined} aria-label={`${label} ${e.toUpperCase()}`}
                          onChange={(ev) => setField(key, ev.target.value)} /></td>;
                      })}
                    </tr>))}
                </tbody>
              </table>
              <button className="link" onClick={() => setShowAll(!showAll)}>{showAll ? "Show dictated fields only" : "Show all exam fields"}</button>
              {note.findings.eom && <p><b>Motility:</b> {note.findings.eom}</p>}
              <div className="grid" style={{ marginTop: 8 }}>
                {(showAll || note.findings.test_results || note.review.some((i: any) => i.code === "test_results")) && <label>Tests<textarea value={note.findings.test_results ?? ""} onChange={(e) => setField("test_results", e.target.value)} /></label>}
                <label>Assessment<textarea value={note.findings.assessment_text ?? ""} onChange={(e) => setField("assessment_text", e.target.value)} /></label>
                <label>Plan<textarea value={note.findings.plan_text ?? ""} onChange={(e) => setField("plan_text", e.target.value)} /></label>
              </div>

              <DoneToday note={note as any} upd={upd as any} editable={busy === ""} past={ctx.treatments} />
              <h3 style={{ marginTop: 14 }}>Prepared from the plan (created when you sign)</h3>
              {note.medications.map((m, i) => (
                <div key={"m" + i} className="row item">
                  <span className="chip">{m.refill ? "Refill" : "Rx"}</span>
                  <input style={{ flex: 2 }} value={m.name} aria-label="Medication" onChange={(e) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, name: e.target.value, refill: undefined } : x) }))} />
                  <select style={{ width: 90 }} value={m.eye} aria-label="Eye" onChange={(e) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, eye: e.target.value, refill: undefined } : x) }))}>
                    {["OD", "OS", "OU", "NA"].map((x) => <option key={x}>{x}</option>)}</select>
                  <input style={{ flex: 2 }} value={m.sig} aria-label="Directions" onChange={(e) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, sig: e.target.value, refill: undefined } : x) }))} />
                  <button className="link" onClick={() => upd((n) => ({ ...n, medications: n.medications.filter((_, j) => j !== i) }))}>Remove</button>
                </div>))}
              {note.orders.map((o, i) => (
                <div key={"o" + i} className="row item"><span className="chip">{o.kind}</span><span style={{ flex: 1 }}>{o.title}</span>{EYE(o.eye)}
                  <button className="link" onClick={() => upd((n) => ({ ...n, orders: n.orders.filter((_, j) => j !== i) }))}>Remove</button></div>))}
              <div className="row item"><span className="chip">Follow-up</span>
                <input style={{ flex: 1 }} value={note.follow_up ?? ""} placeholder="e.g. return 6 weeks" aria-label="Follow-up"
                  onChange={(e) => upd((n) => ({ ...n, follow_up: e.target.value || null }))} /></div>

              <h3 style={{ marginTop: 14 }}>Codes (suggested; checked by the coding rules)</h3>
              <table><tbody>
                <tr><td><b>{note.billing.visit_code.code}</b></td><td>{note.billing.visit_code.description}</td><td>visit</td><td /></tr>
                {note.billing.procedures.map((p, i) => (
                  <tr key={"p" + i}><td><b>{p.code}</b></td><td>{p.description}</td>
                    <td><select value={p.modifiers[0] ?? ""} aria-label="Laterality" onChange={(e) => upd((n) => editProcedure(n as any, i, e.target.value ? [e.target.value] : []) as any)}>
                      <option value="">no modifier</option><option value="RT">-RT</option><option value="LT">-LT</option><option value="50">-50</option></select></td>
                    <td><button className="link" onClick={() => upd((n) => editProcedure(n as any, i, null) as any)}>Remove</button></td></tr>))}
                {note.billing.diagnostics.map((d, i) => (
                  <tr key={"d" + i}><td><b>{d.code}</b></td><td>{d.description}</td><td>imaging</td>
                    <td><button className="link" onClick={() => upd((n) => ({ ...n, billing: { ...n.billing, diagnostics: n.billing.diagnostics.filter((_, j) => j !== i) } }))}>Remove</button></td></tr>))}
                {note.billing.icd10_codes.map((d, i) => (
                  <tr key={"x" + i}><td><b>{d.code}</b></td><td>{d.description}</td><td>ICD-10 {d.eye}</td>
                    <td><button className="link" onClick={() => upd((n) => ({ ...n, billing: { ...n.billing, icd10_codes: n.billing.icd10_codes.filter((_, j) => j !== i) } }))}>Remove</button></td></tr>))}
              </tbody></table>
              {note.billing.ncci_flags.map((x) => <p key={x} className="warn">NCCI: {x} (the claim will go to billing review)</p>)}
              {note.problems.map((p) => <p key={p} className="bad">Fix before signing: {p}</p>)}
              <details><summary className="muted">What was sent for structuring (de-identified)</summary><pre>{note.sent_to_llm}</pre></details>
            </section>
          )}

          {/* Signed: the locked version, amendments, what happened next */}
          {enc.status === "cancelled" && <CancelledView enc={enc} />}
          {open && me === "provider" && <CancelVisit id={id} unsaved={!!lose.current} busy={!!busy || dict.pending} />}
          {!open && enc.status !== "cancelled" && (
            <section className="card">
              <h2>Signed note {signedNote && <span className="muted">version {signedNote.version} · {new Date(signedNote.created_at).toLocaleString()}</span>}</h2>
              <table><tbody>
                {[...MEASURED, ...EXAM].map(([k, label]) => ((f[`${k}_od`] ?? "") !== "" || (f[`${k}_os`] ?? "") !== "") && (
                  <tr key={k}><td>{label}</td><td>{f[`${k}_od`] ?? ""}</td><td>{f[`${k}_os`] ?? ""}</td></tr>))}
              </tbody></table>
              {f.test_results && <p><b>Tests:</b> {f.test_results}</p>}
              {f.assessment_text && <p><b>Assessment:</b> {f.assessment_text}</p>}
              {f.plan_text && <p><b>Plan:</b> {f.plan_text}</p>}
              <SignedTreatments list={signedNote?.content?.treatments} rows={ctx.treatments} encounterId={id} />
              {signedNote?.content?.medications?.map((m: any, i: number) => <div key={i} className="item">{m.refill ? "Refill" : "Rx"}: {m.name} {EYE(m.eye)} {m.sig}</div>)}
              {signedNote?.content?.orders?.map((o: any, i: number) => <div key={i} className="item">Order: {o.title}</div>)}
              {(enc.notes ?? []).filter((n: any) => n.kind === "amendment").map((n: any) => (
                <div key={n.note_id} className="alert warn"><b>Amendment v{n.version}</b> {new Date(n.created_at).toLocaleString()}: {n.content.text}</div>))}
              {signedNote?.transcript && <details><summary className="muted">Original dictation</summary><pre>{signedNote.transcript}</pre></details>}
              {me === "provider" && <div className="row" style={{ marginTop: 10 }}>
                <input style={{ flex: 1 }} value={amend} onChange={(e) => setAmend(e.target.value)} placeholder="Add an amendment (the signed version stays; the patient gets these words on paper)" aria-label="Amendment" />
                <button onClick={addAmendment} disabled={!amend.trim()}>Add amendment</button></div>}
            </section>
          )}
        </div>
      </fieldset>

      {note && open && (
        <div className="signbar">
          <span className={openItems.length ? "warn" : "ok"}>{more ? "You dictated more after this note was made: decide above" : openItems.length ? `${openItems.length} item${openItems.length > 1 ? "s" : ""} to resolve (tick each one you have checked)` : note.problems.length ? note.problems[0] : "Ready to sign"}{kept.reminders.length > 0 && <b className="warn" data-testid="sign-reminders"> · {kept.reminders.length === 1 ? "1 reminder above, it ends" : `${kept.reminders.length} reminders above, they end`} when you sign</b>}</span>
          <button className="primary big" onClick={sign} disabled={!!busy || openItems.length > 0 || !!conflict}>Review &amp; Sign</button>
        </div>
      )}
    </Shell>
  );
}
