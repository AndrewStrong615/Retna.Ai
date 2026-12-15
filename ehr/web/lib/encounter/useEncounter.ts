"use client";
// All state and server calls of one encounter in the workspace. One instance per encounter id (the workspace is
// mounted with key=id), and every async answer is checked before it is used:
//  - `alive`: the screen still shows this encounter (a late answer for a patient you left changes nothing);
//  - the answer's own encounter_id must equal the requested id (never trust that the server answered for what was asked);
//  - `genSeq`: only the NEWEST structuring request may fill the draft (an older, slower answer is dropped);
//  - `signing`: one signature request at a time (a double click sends one);
//  - while a draft is being structured the draft is locked, so an answer can never overwrite a correction typed meanwhile.
// "Signed" appears only after the server's 200 for /sign. Nothing is written to browser storage.
import { useCallback, useEffect, useRef, useState } from "react";
import { errText, role, type Role } from "@/lib/api";
import * as srv from "./adapter";
import { BLOCKING, isEmpty, itemId, type Findings, type Item, type Note } from "./model";

export type Gen = { status: "idle" | "processing" | "failed"; error?: string; retryable?: boolean };
export type SignState = { status: "idle" | "submitting" | "rejected" | "stale" | "failed" | "signed"; problems?: string[]; message?: string; claim?: string };
const IDLE_AFTER_MS = 15000;

export function useEncounter(id: string) {
  const [me, setMe] = useState<Role | null>(null);
  const [enc, setEnc] = useState<any>(null);
  const [loadError, setLoadError] = useState("");
  const [transcript, setTranscript] = useState("");
  const [note, setNote] = useState<Note | null>(null);
  const [baseline, setBaseline] = useState<Findings>({});     // what the draft said when it arrived: edits are measured against it
  const [ack, setAck] = useState<Set<string>>(new Set());
  const [edits, setEdits] = useState(0);
  const [gen, setGen] = useState<Gen>({ status: "idle" });
  const [sign, setSign] = useState<SignState>({ status: "idle" });
  const [fulfil, setFulfil] = useState<Set<string> | null>(null);
  const [rescued, setRescued] = useState<{ field: string; value: string | null }[]>([]);
  const [next, setNext] = useState<any>(null);
  const [signedHere, setSignedHere] = useState(false);
  const alive = useRef(true), genSeq = useRef(0), signing = useRef(false);
  const noteRef = useRef(note); noteRef.current = note;
  const tm = useRef({ active: 0, dictation: 0, review: 0, idle: 0, background: 0, manual: 0, lastInput: 0, openedAt: 0, contextMs: null as number | null,
    structMs: null as number | null, startAt: 0, startMs: null as number | null, partialMs: null as number | null, stopAt: 0, finalMs: null as number | null });
  const [secs, setSecs] = useState(0);
  const listeningRef = useRef(false);

  useEffect(() => {
    alive.current = true; setMe(role()); tm.current.openedAt = tm.current.lastInput = performance.now();
    const touched = () => { tm.current.lastInput = performance.now(); };
    addEventListener("pointerdown", touched); addEventListener("keydown", touched);
    return () => { alive.current = false; removeEventListener("pointerdown", touched); removeEventListener("keydown", touched); };
  }, []);

  const load = useCallback(async (restoreDraft = true) => {
    try {
      const e = await srv.getEncounter(id);
      if (!alive.current) return;
      if (e.encounter_id !== id) throw new Error("The server answered for a different encounter. Nothing was shown.");
      tm.current.contextMs ??= Math.round(performance.now() - tm.current.openedAt);
      setEnc(e); setLoadError("");
      setFulfil((cur) => cur ?? new Set((e.context?.recalls ?? []).filter((r: any) => r.booked_for_this_visit).map((r: any) => r.recall_id)));
      const d = [...(e.notes ?? [])].reverse().find((n: any) => n.kind === "ai_draft");
      // Reopening a visit brings back the latest stored draft and its dictation: nothing dictated is lost.
      if (restoreDraft && d && ["queued", "in-progress"].includes(e.status))
        setNote((cur) => cur ?? (setBaseline({ ...d.content.findings }), setTranscript((t) => t || d.transcript || ""),
          { ...d.content, draft_version: d.version, sent_to_llm: d.content.sent_to_llm ?? "" }));
      return e;
    } catch (x) { if (alive.current) setLoadError(errText(x)); }
  }, [id]);
  useEffect(() => { if (id) load(); else setLoadError("No encounter selected."); }, [id, load]);
  const open = !!enc && !signedHere && ["queued", "in-progress"].includes(enc.status);
  const provider = me === "provider";

  // ---- timing (sent with the signature, no PHI) -------------------------------------------------------------------
  const setListening = (v: boolean) => { listeningRef.current = v; };
  useEffect(() => {
    const t = setInterval(() => {
      if (!open || !provider) return;
      const c = tm.current;
      if (document.visibilityState !== "visible") c.background++;
      else if (listeningRef.current) c.dictation++;
      else if (performance.now() - c.lastInput < IDLE_AFTER_MS) setSecs(++c.active);
      else c.idle++;
      if (noteRef.current) c.review++;
    }, 1000);
    return () => clearInterval(t);
  }, [open, provider]);

  const onCommit = useCallback((t: string) => {
    const c = tm.current;
    if (c.stopAt && c.finalMs == null) c.finalMs = Math.round(performance.now() - c.stopAt);
    setTranscript((s) => (s ? s + " " : "") + t);
  }, []);

  // ---- structuring ---------------------------------------------------------------------------------------------------
  const structure = useCallback(async () => {
    const text = transcript;
    if (!text.trim() || gen.status === "processing" || sign.status === "submitting") return;
    const mine = ++genSeq.current;
    setGen({ status: "processing" });
    const t0 = performance.now();
    try {
      const n = await srv.structure(id, text);
      if (!alive.current || mine !== genSeq.current) return;   // left the patient, or a newer request exists
      tm.current.structMs = Math.round(performance.now() - t0);
      setBaseline({ ...n.findings }); setNote(n); setAck(new Set()); setEdits(0); setRescued([]); setGen({ status: "idle" });
      setSign({ status: "idle" });
    } catch (x: any) {
      if (!alive.current || mine !== genSeq.current) return;
      const d = x?.detail;
      setGen({ status: "failed", error: errText(x), retryable: d?.retryable ?? true });   // the dictation stays; nothing was saved
    }
  }, [id, transcript, gen.status, sign.status]);

  // ---- editing (never resolves a warning: the physician confirms each one) -----------------------------------------
  const editable = open && provider && gen.status !== "processing" && sign.status !== "submitting";
  const setField = (k: string, v: string) => { if (!editable) return; setEdits((n) => n + 1); setNote((n) => n && { ...n, findings: { ...n.findings, [k]: v || null } }); };
  const upd = (fn: (n: Note) => Note) => { if (!editable) return; setEdits((n) => n + 1); setNote((n) => n && fn(n)); };
  const toggle = (k: string) => { if (editable) setAck((a) => { const b = new Set(a); b.has(k) ? b.delete(k) : b.add(k); return b; }); };
  const setText = (t: string, manual = true) => { if (manual) tm.current.manual++; setTranscript(t); };

  // Medication drafts changed: the same allergy / drug-disease checks the server applies at Sign.
  const medKey = JSON.stringify(note?.medications ?? null);
  useEffect(() => {
    if (!note || !open) return;
    const t = setTimeout(() => srv.checkMeds(id, note.medications)
      .then((stop) => alive.current && setNote((n) => n && { ...n, alerts: [...n.alerts.filter((a) => a.severity !== "stop"), ...stop] })).catch(() => {}), 400);
    return () => clearTimeout(t);
  }, [medKey]);   // eslint-disable-line react-hooks/exhaustive-deps

  // ---- derived review state (a mirror for the screen; the server re-derives everything at /sign) ------------------------
  const cleared = (i: Item) => i.kind !== "contradiction" && !!i.field && isEmpty(note?.findings[i.field]) && !isEmpty(baseline[i.field]);
  const live = (note?.review ?? []).filter((i) => BLOCKING.includes(i.kind) && !cleared(i));
  const openReview = live.filter((i) => !ack.has(itemId(i)));
  const openAlerts = (note?.alerts ?? []).filter((a) => a.severity === "stop" && !ack.has(a.id));
  const noAssessment = !!note && isEmpty(note.findings.assessment_text?.trim());
  const openCount = openReview.length + openAlerts.length + (noAssessment ? 1 : 0);
  const dirty = open && ((!!note && (edits > 0 || ack.size > 0)) || (!note && transcript.trim().length > 0));

  // ---- signing -------------------------------------------------------------------------------------------------------
  const doSign = useCallback(async () => {
    const n = noteRef.current;
    if (!n || signing.current || !open || openCount > 0) return;
    signing.current = true; setSign({ status: "submitting" });
    const c = tm.current;
    try {
      const r: any = await srv.sign(id, { draft_version: n.draft_version, acknowledged: [...ack], findings: n.findings, billing: n.billing,
        orders: n.orders, medications: n.medications, follow_up: n.follow_up, fulfilled_recalls: [...(fulfil ?? [])],
        telemetry: { active_seconds: c.active, dictation_seconds: c.dictation, review_seconds: c.review, idle_seconds: c.idle, background_seconds: c.background,
          open_to_context_ms: c.contextMs, dictation_start_ms: c.startMs, partial_latency_ms: c.partialMs, final_transcript_ms: c.finalMs,
          structuring_ms: c.structMs, edits, manual_entries: c.manual } });
      if (!alive.current) return;
      // Only now (the server's 200) is the visit signed.
      setSignedHere(true);
      setSign({ status: "signed", claim: `Claim ${r.claim_review?.length ? "sent to billing review (" + r.claim_review.join("; ") + ")" : "queued for submission"}` + (r.recall_due ? `; follow-up due ${r.recall_due}.` : ".") });
      setNote(null);
      load(false);
      srv.nextReady(id).then((x) => alive.current && setNext(x)).catch(() => {});
    } catch (x: any) {
      if (!alive.current) return;
      const d = x?.detail, problems: string[] | undefined = d?.problems;
      if (x?.status === 409 && /not the latest/.test(problems?.join(" ") ?? "")) setSign({ status: "stale", message: problems!.join("; ") });
      else if (x?.status === 409 || x?.status === 422) setSign({ status: "rejected", problems: problems ?? [errText(x)] });
      else setSign({ status: "failed", message: errText(x) });
    } finally { signing.current = false; }
  }, [id, open, openCount, ack, fulfil, edits, load]);

  // The server holds a newer draft than the one on screen: load it. The physician's own entries on this draft are NOT
  // merged and NOT applied; they are listed, so they can be re-entered if still right.
  const reloadLatest = useCallback(async () => {
    const mine = noteRef.current;
    const lost: { field: string; value: string | null }[] = mine ? Object.entries(mine.findings).filter(([k, v]) => (v ?? null) !== (baseline[k] ?? null)).map(([field, value]) => ({ field, value })) : [];
    const e = await load(false);
    if (!e || !alive.current) return;
    const d = [...(e.notes ?? [])].reverse().find((n: any) => n.kind === "ai_draft");
    if (d && ["queued", "in-progress"].includes(e.status)) {
      setBaseline({ ...d.content.findings }); setNote({ ...d.content, draft_version: d.version, sent_to_llm: d.content.sent_to_llm ?? "" });
      setAck(new Set()); setEdits(0); setRescued(lost); setSign({ status: "idle" });
    }
  }, [load, baseline]);

  const addAmendment = async (text: string) => { await srv.amend(id, text); await load(false); };
  return { me, provider, enc, loadError, open, secs, transcript, setText, onCommit, setListening, tm, note, baseline, ack, edits, gen, sign, fulfil, setFulfil,
    rescued, setRescued, next, editable, setField, upd, toggle, structure, doSign, reloadLatest, load, addAmendment, live, openReview, openAlerts, noAssessment, openCount, dirty, cleared };
}
