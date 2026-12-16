"use client";
// The physician's one screen: prepared context (left), measurements and alerts (header), dictation,
// the structured draft with every uncertain item flagged, and Review & Sign. Nothing is saved to the
// chart until Sign; the server re-checks every open item, so the browser cannot skip one.
// While the physician talks, a provisional draft is built in the background (never stored, never signable);
// "Done" makes the real draft. Timing is measured here (active input, dictation, review, idle, background)
// and sent with the signature; no PHI in it.
import { useCallback, useEffect, useRef, useState } from "react";
import * as dr from "@/lib/encounter/drafts";
import { api, DEMO, errText, go, link, qs, role, type Role } from "@/lib/api";
import { useDictation } from "@/lib/useDictation";
import { hasBrowserSpeech, useBrowserSpeech } from "@/lib/useBrowserSpeech";
import { useWave } from "@/lib/useWave";
import { day, EYE, Msg, Shell } from "@/components/Shell";
import { ImagingPanel } from "@/components/Imaging";

const EXAM: [string, string, string][] = [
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
  sent_to_llm: string; model: string; draft_version: number | null; simulated: boolean; provisional?: boolean; findings: Record<string, string | null>; problems: string[]; total_charges: number;
  review: Item[]; alerts: Alert[]; evidence: { field: string; quote: string }[];
  orders: { kind: string; title: string; eye: string }[]; medications: { name: string; eye: string; sig: string }[]; follow_up: string | null;
  billing: { visit_code: Code; procedures: Code[]; diagnostics: Code[]; icd10_codes: { code: string; description: string; eye: string }[]; ncci_flags: string[] };
};
const BLOCKING = ["uncertain", "contradiction", "unsupported", "laterality"];
// The working copy the server holds (physician-draft) laid over an AI draft.
const withWorking = (n: Note, w: dr.Working): Note => ({ ...n, findings: { ...n.findings, ...w.content.findings }, billing: w.content.billing, orders: w.content.orders, medications: w.content.medications, follow_up: w.content.follow_up });
const itemId = (i: Item) => i.sid ?? `${i.kind}:${i.field ?? "-"}`;
const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
const empty = (v: unknown) => v == null || v === "";
// A tick (confirmation) is bound to the value it was made about: the value is remembered with the tick, and the tick stops counting
// the moment that value changes (changing 2+ NS to 4+ NS must not keep the confirmation of 2+ NS).
const scopeOf = (n: Note | null, k: string): string => {
  if (!n) return "";
  const it = n.review.find((i) => i.sid === k);   // an item the server named: its category says what it is about
  if (it?.cat === "medication" || it?.cat === "alert") return JSON.stringify(n.medications);
  if (it?.cat === "order") return JSON.stringify(n.orders);
  if (it?.cat === "procedure") return JSON.stringify([n.billing.procedures, n.billing.diagnostics]);
  if (it?.cat === "follow_up") return n.follow_up ?? "";
  if (it?.cat === "finding" && it.field) return String(n.findings[it.field] ?? "");
  const field = k.split(":").slice(1).join(":");
  if (field in n.findings) return String(n.findings[field] ?? "");
  if (field.startsWith("medications") || k.startsWith("cds:") || k.startsWith("alert")) return JSON.stringify(n.medications);
  if (field.startsWith("orders")) return JSON.stringify(n.orders);
  if (field.startsWith("procedures")) return JSON.stringify(n.billing.procedures);
  if (field.startsWith("diagnostics")) return JSON.stringify(n.billing.diagnostics);
  if (field.startsWith("follow_up")) return n.follow_up ?? "";
  return "";
};
const IDLE_AFTER_MS = 15000;   // no touch/typing for this long while visible = idle, not active work

export default function Visit() {
  const [id, setId] = useState("");
  const [me, setMe] = useState<Role | null>(null);
  const [enc, setEnc] = useState<any>(null);
  const [transcript, setTranscript] = useState("");
  const [note, setNote] = useState<Note | null>(null);
  const [ack, setAck] = useState<Record<string, string>>({});
  const [edits, setEdits] = useState(0);
  const [showAll, setShowAll] = useState(false);
  // The server's working-draft revision THIS screen has loaded and shown. It only moves when this screen saved, or when the physician chose to load or replace
  // the newer version. null = the server has no physician-draft routes (or this screen could not find out). Never adopted silently at sign time.
  const rev = useRef<number | null>(null), routes = useRef<"yes" | "no" | "unknown">("unknown"), noteRef = useRef<Note | null>(null);
  const [conflict, setConflict] = useState<{ kind: "revision" | "source"; working: dr.Working | null; current: number | null } | null>(null);
  const [rescued, setRescued] = useState<{ field: string; value: string }[]>([]);
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [amend, setAmend] = useState("");
  // Telemetry (sent with the signature). active = touching/typing on this visible page; dictation = microphone on;
  // review = draft on screen; idle = visible, untouched; background = tab hidden. Latencies in ms.
  const tm = useRef({ active: 0, dictation: 0, review: 0, idle: 0, background: 0, manual: 0, lastInput: 0, openedAt: 0,
    contextMs: null as number | null, startAt: 0, startMs: null as number | null, partialMs: null as number | null,
    stopAt: 0, finalMs: null as number | null, structMs: null as number | null });
  const [secs, setSecs] = useState(0);
  const [prov, setProv] = useState<Note | null>(null);
  const draftFindings = useRef<Record<string, string | null>>({});
  const [next, setNext] = useState<any>(null);
  const [recSecs, setRecSecs] = useState(0);
  // Open recalls this visit completes: only what is ticked here is closed at Sign (the one booked for this visit is
  // pre-ticked); every other follow-up of the patient stays open.
  const [fulfil, setFulfil] = useState<Set<string> | null>(null);

  useEffect(() => {
    setId(qs("id")); setMe(role()); tm.current.openedAt = tm.current.lastInput = performance.now();
    const touched = () => { tm.current.lastInput = performance.now(); };
    addEventListener("pointerdown", touched); addEventListener("keydown", touched);
    return () => { removeEventListener("pointerdown", touched); removeEventListener("keydown", touched); };
  }, []);
  // Learn which working-draft revision a screen is showing. A working copy of the CURRENT AI draft is laid over it (so a colleague's saved edits are
  // what the physician sees); a copy of an older AI draft is not applied (the physician is told). Returns the note to show.
  async function restore(d: any, e: any, force = false): Promise<Note | null> {
    let n: Note = { ...d.content, draft_version: d.version, sent_to_llm: d.content.sent_to_llm ?? "" }, told = "";
    if (role() === "provider") {
      try {
        const b = await dr.getDraft(e.encounter_id ?? id);
        routes.current = "yes"; rev.current = b.working?.revision ?? 0;
        if (b.working && !b.stale_source) n = withWorking(n, b.working);
        else if (b.working) told = "A saved draft for an older AI version exists; it was not applied to this newer draft.";
      } catch (x) { if (dr.toError(x).code === "unavailable") { routes.current = "no"; rev.current = null; } else { routes.current = "unknown"; rev.current = null; } }
    }
    if (noteRef.current && !force) return null;   // something else filled the screen meanwhile
    draftFindings.current = d.content.findings;
    setTranscript((t) => t || d.transcript || ""); setNote(n); noteRef.current = n;
    if (told) setMsg({ text: told, cls: "bad" });
    return n;
  }
  const load = () => api(`/encounters/${id}`).then((e) => {
    tm.current.contextMs ??= Math.round(performance.now() - tm.current.openedAt);
    setEnc(e);
    setFulfil((cur) => cur ?? new Set((e.context?.recalls ?? []).filter((r: any) => r.booked_for_this_visit).map((r: any) => r.recall_id)));
    // Reload: bring back the latest stored draft and its dictation, so nothing dictated is lost.
    const d = [...(e.notes ?? [])].reverse().find((n: any) => n.kind === "ai_draft");
    if (d && ["queued", "in-progress"].includes(e.status) && !noteRef.current) void restore(d, e);
  }).catch((x) => setMsg({ text: errText(x), cls: "bad" }));
  useEffect(() => void (id && load()), [id]);
  useEffect(() => { noteRef.current = note; }, [note]);
  const open = enc && ["queued", "in-progress"].includes(enc.status);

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
  const listening = dict.status === "listening";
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
    if (listening) { tm.current.stopAt = performance.now(); dict.stop(); return; }
    Object.assign(tm.current, { startAt: performance.now(), startMs: null, partialMs: null, stopAt: 0, finalMs: null });
    dict.start();
  };

  // Background structuring while the physician talks: a provisional preview, never stored and never signable.
  useEffect(() => {
    if (!open || me !== "provider" || note || transcript.trim().length < 25) return;
    const t = setTimeout(() => api<Note>(`/encounters/${id}/process?provisional=true`, { body: { transcript } })
      .then((n) => setProv(n.provisional ? n : null)).catch(() => {}), 1500);
    return () => clearTimeout(t);
  }, [transcript, note, open, me]);

  async function processNote() {
    if (listening || dict.status === "loading") { tm.current.stopAt = performance.now(); dict.stop(); }
    if (!transcript.trim()) return;
    setBusy("Structuring the note...");
    const t0 = performance.now();
    try {
      // The final draft: checked again against the full dictation and stored; only this one can be signed.
      const n = await api<Note>(`/encounters/${id}/process`, { body: { transcript } });
      tm.current.structMs = Math.round(performance.now() - t0);
      draftFindings.current = { ...n.findings };
      setNote(n); noteRef.current = n; setProv(null); setAck({}); setMsg(null); setConflict(null); setRescued([]);
      if (role() === "provider") await dr.getDraft(id).then((b) => { routes.current = "yes"; rev.current = b.working?.revision ?? 0; })
        .catch((x) => { const un = dr.toError(x).code === "unavailable"; routes.current = un ? "no" : "unknown"; rev.current = null; });
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    setBusy("");
  }

  async function sign() {
    if (!note) return;
    setBusy("Signing...");
    try {
      const c = tm.current;
      // Only ticks whose value is still the value that was ticked count. Server protocol (physician-draft routes present): the server
      // reviews the exact note and returns each item with its own fingerprint; confirmations go as {item_id, fingerprint} with the
      // working revision, never as bare ids. A server without those routes gets the older bare ids (nothing stricter exists there).
      const ticked = Object.keys(ack).filter((k) => ackList(k));
      let proto: { acknowledgements: { item_id: string; fingerprint: string }[]; working_revision: number } | null = null;
      // Save what is on THIS screen against the revision THIS screen loaded. The newest revision is never fetched and adopted here: if someone else
      // saved since, the server answers revision_conflict and the physician decides (see the conflict panel).
      if (routes.current === "unknown") {   // the first look failed: find out now, but a saved copy found now was never shown, so it is a conflict
        try { const b = await dr.getDraft(id); routes.current = "yes"; rev.current = 0;
          if (b.working) { setConflict({ kind: "revision", working: b.working, current: b.working.revision }); setMsg({ text: "Not signed: a saved version of this visit exists that this screen has not shown. Nothing of yours was overwritten.", cls: "bad" }); setBusy(""); return; }
        } catch (x) { if (dr.toError(x).code !== "unavailable") throw x; routes.current = "no"; }
      }
      if (routes.current === "yes" && rev.current != null) {
        const content = dr.contentOf(note as any, [...(fulfil ?? [])]);
        const saved = await dr.putDraft(id, { source_draft_version: note.draft_version!, expected_revision: rev.current, request_id: dr.uuid(), content, review_decisions: [] });
        rev.current = saved.working!.revision;   // this screen wrote it, so this screen knows it
        const items = new Map((saved.review?.items ?? []).map((i) => [i.item_id, i.fingerprint]));
        proto = { working_revision: saved.working!.revision, acknowledgements: ticked.filter((k) => items.has(k)).map((k) => ({ item_id: k, fingerprint: items.get(k)! })) };
      }
      const r = await api(`/encounters/${id}/sign`, { body: { draft_version: note.draft_version, ...(proto ?? { acknowledged: ticked }),
        findings: note.findings, billing: note.billing, orders: note.orders, medications: note.medications, follow_up: note.follow_up,
        fulfilled_recalls: [...(fulfil ?? [])],
        telemetry: { active_seconds: c.active, dictation_seconds: c.dictation, review_seconds: c.review, idle_seconds: c.idle,
          background_seconds: c.background, open_to_context_ms: c.contextMs, dictation_start_ms: c.startMs,
          partial_latency_ms: c.partialMs, final_transcript_ms: c.finalMs, structuring_ms: c.structMs, edits, manual_entries: c.manual } } });
      setMsg({ text: `Signed. Your active time on this visit: ${mmss(c.active)}. Claim ${r.claim_review.length ? "sent to billing review (" + r.claim_review.join("; ") + ")" : "queued for submission"}` +
        (r.recall_due ? `; follow-up due ${r.recall_due}.` : "."), cls: "ok" });
      setNote(null); load();
      // Straight on to the next patient who is ready (no trip back to the list).
      api<any[]>("/encounters").then((rs) => setNext(rs.find((e) => e.encounter_id !== id && e.intake_done_at && !["signed", "billed"].includes(e.status)) ?? null)).catch(() => {});
    } catch (x: any) {
      // Nothing is lost: the note, the edits and the ticks stay on screen. A structured refusal lists what the server still wants resolved.
      const e = dr.toError(x);
      if (e.code === "review_required") {
        const stale = new Set((x?.detail?.review?.rejected_acknowledgements ?? []).map((a: any) => a.item_id));
        setAck((a) => Object.fromEntries(Object.entries(a).filter(([k]) => !stale.has(k))));
        // items the screen did not know about (e.g. found because the physician edited a value) get their own tick box
        setNote((n) => n && { ...n, review: [...n.review, ...(e.review?.items ?? []).filter((i: any) => i.blocking !== false && !n.review.some((r) => itemId(r) === i.item_id))
          .map((i: any) => ({ kind: i.kind, field: i.field, message: i.message, sid: i.item_id, cat: i.category }))] });
        setMsg({ text: "Not signed. The server still needs you to resolve: " + ((e.review?.items ?? []).map((i: any) => i.message).join("; ") || (e.problems ?? []).join("; ")) + ". Your edits are kept; tick each item again after checking it.", cls: "bad" });
      } else if (e.code === "revision_conflict" || e.code === "working_revision_stale" || e.code === "source_draft_changed") {
        // Nothing was signed and nothing was overwritten. The newer version is shown next to this screen's own entries; the physician chooses.
        setConflict({ kind: e.code === "source_draft_changed" ? "source" : "revision", working: e.working ?? null, current: e.current_revision ?? e.working?.revision ?? null });
        setMsg({ text: "Not signed: this visit was changed in another window or a newer draft exists. Your edits are still on this screen. Choose below how to continue.", cls: "bad" });
      } else setMsg({ text: errText(x), cls: "bad" });
    }
    setBusy("");
  }
  async function addAmendment() {
    try { await api(`/encounters/${id}/amend`, { body: { text: amend } }); setAmend(""); load(); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  }

  // Medication drafts changed: re-run the allergy / drug-disease checks (same rules the server applies at Sign).
  const medKey = JSON.stringify(note?.medications ?? null);
  useEffect(() => {
    if (!note) return;
    const t = setTimeout(() => api<Alert[]>(`/encounters/${id}/check-meds`, { body: { medications: note.medications } })
      .then((stop) => setNote((n) => n && { ...n, alerts: [...n.alerts.filter((a) => a.severity !== "stop"), ...stop] })).catch(() => {}), 400);
    return () => clearTimeout(t);
  }, [medKey]);
  // Editing never resolves a warning (the physician ticks it); clearing a finding drops that finding's own
  // unsupported / wrong-eye / hedged items, because it is no longer documented. Same rule as the server.
  const setField = (k: string, v: string) => { setEdits((n) => n + 1); setNote((n) => n && { ...n, findings: { ...n.findings, [k]: v || null } }); };
  const upd = (fn: (n: Note) => Note) => { setEdits((n) => n + 1); setNote((n) => n && fn(n)); };
  // A tick made about an older value counts as unticked: clicking confirms the CURRENT value.
  const toggle = (k: string) => setAck((a) => { const b = { ...a }; if (k in b && b[k] === scopeOf(note, k)) delete b[k]; else b[k] = scopeOf(note, k); return b; });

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
      setEnc(e); setEdits(0);
      const n = await restore(d, e, true);
      setConflict(null); setRescued(lost);
      setMsg({ text: n ? "The saved version is loaded. Confirm again anything that changed, then sign." : "Could not load the saved version.", cls: n ? "ok" : "bad" });
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  }
  // The physician looked at the difference and chose to replace the saved version with what is on this screen.
  const keepMine = () => { if (conflict?.current == null) return; rev.current = conflict.current; setConflict(null); setMsg({ text: "This screen's version will replace the saved one when you press Review & Sign again. Nothing was signed.", cls: "ok" }); };

  if (!enc) return <Shell><p className="muted">Loading...</p><Msg m={msg} /></Shell>;
  const f = enc.findings ?? {}, ctx = enc.context;
  const cleared = (i: Item) => i.kind !== "contradiction" && !!i.field && empty(note?.findings[i.field]) && !empty(draftFindings.current[i.field]);
  const ackList = (k: string) => k in ack && ack[k] === scopeOf(note, k);
  const live = (note?.review ?? []).filter((i) => (BLOCKING.includes(i.kind) || i.sid) && !cleared(i));
  const flagged = new Set(live.filter((i) => !ackList(itemId(i))).map((i) => i.field));
  const openItems = note ? [...live.filter((i) => !ackList(itemId(i))), ...note.alerts.filter((a) => a.severity === "stop" && !ackList(a.id)),
    ...(empty(note.findings.assessment_text?.trim()) ? [{ message: "an assessment is required" }] : [])] : [];
  const evidence = (k: string) => note?.evidence.filter((e) => e.field === k).map((e) => e.quote).join(" | ");
  const rows = EXAM.filter(([k]) => showAll || note?.findings[`${k}_od`] || note?.findings[`${k}_os`] || flagged.has(`${k}_od`) || flagged.has(`${k}_os`));
  const signedNote = [...(enc.notes ?? [])].reverse().find((n: any) => n.kind === "signed");

  return (
    <Shell wide>
      {/* A. Patient header: identity, status, allergies, alerts, technician measurements */}
      <div className="card banner">
        <div className="row between">
          <div>
            <h1 style={{ margin: 0 }}>{enc.last_name}, {enc.first_name}</h1>
            <span className="muted">DOB {enc.dob} · ID {String(enc.patient_id).slice(0, 8)} · {enc.date_of_service} · {enc.chief_complaint ?? "no reason given"} </span>
            <span className={"pill " + (open ? (enc.intake_done_at ? "ok" : "warn") : "")}>{open ? (enc.intake_done_at ? "intake complete" : "intake not finished") : enc.status}</span>
          </div>
          {open && me === "provider" && <div className={"timer " + (secs < 60 ? "ok" : "warn")} title="Your time on this visit (only while the page is visible)">{mmss(secs)}</div>}
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          {ctx.allergies.length ? ctx.allergies.map((a: any) => <span key={a.allergy_id} className="chip bad">Allergy: {a.substance}</span>)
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
      {conflict && (
        <div className="alert warn" role="alert" data-testid="classic-conflict">
          <b>{conflict.kind === "source" ? "A newer AI draft exists for this visit." : "A newer saved version of this visit exists."}</b> Nothing was signed and nothing of yours was overwritten.
          {mineVsSaved().length > 0 && <ul>{mineVsSaved().map((d) => <li key={d.field}><b>{d.field}</b>: this screen “{d.mine || "empty"}”, saved version “{d.theirs || "empty"}”</li>)}</ul>}
          <div className="row">
            <button className="primary" onClick={loadSaved}>{conflict.kind === "source" ? "Load the newer AI draft" : "Load the saved version"}</button>
            {conflict.kind === "revision" && conflict.current != null && <button onClick={keepMine}>Keep this screen and replace the saved version</button>}
          </div>
        </div>)}
      {rescued.length > 0 && (
        <div className="alert" data-testid="classic-rescued"><b>Your entries that the loaded version does not contain</b> (not applied; type them again if still needed):
          <ul>{rescued.map((r) => <li key={r.field}>{r.field}: {r.value}</li>)}</ul>
          <button className="link" onClick={() => setRescued([])}>Dismiss</button></div>)}
      {next && <div className="alert ok row between"><span>Next ready: <b>{next.last_name}, {next.first_name}</b> {next.chief_complaint ?? ""}</span>
        <button className="primary" onClick={() => go("/visit?id=" + next.encounter_id)}>Open next patient</button></div>}

      <div className="split">
        {/* Prepared context: from the chart, each item with its source and date */}
        <aside className="card">
          <h3>Problems</h3>
          {ctx.problems.length ? ctx.problems.map((p: any) => <div key={p.problem_id} className="item">{p.description} {EYE(p.eye)} <span className="src">{p.code} · {day(p.recorded_at)}</span></div>) : <p className="muted">None recorded.</p>}
          <h3 style={{ marginTop: 12 }}>Medications</h3>
          {ctx.medications.length ? ctx.medications.map((m: any) => <div key={m.med_id} className="item">{m.name} {EYE(m.eye)} {m.sig} <span className="src">{m.source} · {day(m.recorded_at)}</span></div>) : <p className="muted">None recorded.</p>}
          <h3 style={{ marginTop: 12 }}>Previous visits</h3>
          {ctx.previous.length ? ctx.previous.map((p: any) => (
            <div key={p.encounter_id} className="item"><b>{day(p.date_of_service)}</b> <span className="src">{p.provider}</span>
              <div>{p.assessment_text}</div>{p.plan_text && <div className="muted">Plan: {p.plan_text}</div>}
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
          <p><a href={link(`/patient?id=${enc.patient_id}`)}>Full chart</a></p>
        </aside>

        <div>
          {/* B. Dictation */}
          {open && me === "provider" && (
            <section className="card">
              <div className="row">
                <button className={"big " + (listening ? "rec" : "primary")} onClick={startStop} disabled={dict.status === "loading"}>
                  {listening ? "Pause" : dict.status === "loading" ? `Loading speech ${dict.progress}%` : transcript ? "Resume dictation" : "Start dictation"}
                </button>
                {listening && <><span className="dot" aria-label="recording" /><canvas ref={wave} className="wave" width={160} height={40} /></>}
                <span className="timer" style={{ fontSize: 16 }}>{mmss(recSecs)}</span>
                <span style={{ flex: 1 }} />
                <button className="big" onClick={processNote} disabled={!transcript.trim() || !!busy}>{note ? "Re-structure" : "Done: structure note"}</button>
              </div>
              <p className="muted">{useBrowser ? "Demo: your browser's speech recognition (Chrome sends audio to Google; demo patients only)." : "Speech is transcribed on this device; only de-identified text goes to the structuring service."}</p>
              {dict.status === "error" && <p className="bad" role="alert">Dictation stopped: {dict.error || "microphone not available"}. Press the button to try again, or type below.</p>}
              {dict.status === "loading" && <p className="muted">First use downloads the speech model (~80 MB), then it is cached. Keep talking; audio is kept while it loads.</p>}
              <textarea value={transcript} onChange={(e) => { if (!listening) tm.current.manual++; setTranscript(e.target.value); }} aria-label="Dictation"
                placeholder="Speak naturally, e.g. Lids OU normal. Lens OS 2+ NS. Macula OD drusen. Assessment: cataract OS. Plan: continue latanoprost OU qHS, return 6 months." />
              {dict.partial && <p className="partial">{dict.partial}</p>}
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
              {[...note.review, ...note.alerts.map((a) => ({ kind: a.severity === "stop" ? "alert" : "info", field: a.id, message: a.message }))].map((i) => {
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
                <label>Assessment<textarea value={note.findings.assessment_text ?? ""} onChange={(e) => setField("assessment_text", e.target.value)} /></label>
                <label>Plan<textarea value={note.findings.plan_text ?? ""} onChange={(e) => setField("plan_text", e.target.value)} /></label>
              </div>

              <h3 style={{ marginTop: 14 }}>Prepared from the plan (created when you sign)</h3>
              {note.medications.map((m, i) => (
                <div key={"m" + i} className="row item">
                  <span className="chip">Rx</span>
                  <input style={{ flex: 2 }} value={m.name} aria-label="Medication" onChange={(e) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, name: e.target.value } : x) }))} />
                  <select style={{ width: 90 }} value={m.eye} aria-label="Eye" onChange={(e) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, eye: e.target.value } : x) }))}>
                    {["OD", "OS", "OU", "NA"].map((x) => <option key={x}>{x}</option>)}</select>
                  <input style={{ flex: 2 }} value={m.sig} aria-label="Directions" onChange={(e) => upd((n) => ({ ...n, medications: n.medications.map((x, j) => j === i ? { ...x, sig: e.target.value } : x) }))} />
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
                    <td><select value={p.modifiers[0] ?? ""} aria-label="Laterality" onChange={(e) => upd((n) => ({ ...n, billing: { ...n.billing, procedures: n.billing.procedures.map((x, j) => j === i ? { ...x, modifiers: e.target.value ? [e.target.value] : [] } : x) } }))}>
                      <option value="">no modifier</option><option value="RT">-RT</option><option value="LT">-LT</option><option value="50">-50</option></select></td>
                    <td><button className="link" onClick={() => upd((n) => ({ ...n, billing: { ...n.billing, procedures: n.billing.procedures.filter((_, j) => j !== i) } }))}>Remove</button></td></tr>))}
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
          {!open && (
            <section className="card">
              <h2>Signed note {signedNote && <span className="muted">version {signedNote.version} · {new Date(signedNote.created_at).toLocaleString()}</span>}</h2>
              <table><tbody>
                {EXAM.map(([k, label]) => (f[`${k}_od`] || f[`${k}_os`]) && (
                  <tr key={k}><td>{label}</td><td>{f[`${k}_od`] ?? ""}</td><td>{f[`${k}_os`] ?? ""}</td></tr>))}
              </tbody></table>
              {f.assessment_text && <p><b>Assessment:</b> {f.assessment_text}</p>}
              {f.plan_text && <p><b>Plan:</b> {f.plan_text}</p>}
              {signedNote?.content?.medications?.map((m: any, i: number) => <div key={i} className="item">Rx: {m.name} {EYE(m.eye)} {m.sig}</div>)}
              {signedNote?.content?.orders?.map((o: any, i: number) => <div key={i} className="item">Order: {o.title}</div>)}
              {(enc.notes ?? []).filter((n: any) => n.kind === "amendment").map((n: any) => (
                <div key={n.note_id} className="alert warn"><b>Amendment v{n.version}</b> {new Date(n.created_at).toLocaleString()}: {n.content.text}</div>))}
              {signedNote?.transcript && <details><summary className="muted">Original dictation</summary><pre>{signedNote.transcript}</pre></details>}
              {me === "provider" && <div className="row" style={{ marginTop: 10 }}>
                <input style={{ flex: 1 }} value={amend} onChange={(e) => setAmend(e.target.value)} placeholder="Add an amendment (the signed version stays as it is)" aria-label="Amendment" />
                <button onClick={addAmendment} disabled={!amend.trim()}>Add amendment</button></div>}
            </section>
          )}
        </div>
      </div>

      {note && open && (
        <div className="signbar">
          <span className={openItems.length ? "warn" : "ok"}>{openItems.length ? `${openItems.length} item${openItems.length > 1 ? "s" : ""} to resolve (tick each one you have checked)` : note.problems.length ? note.problems[0] : "Ready to sign"}</span>
          <button className="primary big" onClick={sign} disabled={!!busy || openItems.length > 0}>Review &amp; Sign</button>
        </div>
      )}
    </Shell>
  );
}
