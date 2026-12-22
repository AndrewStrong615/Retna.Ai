"use client";
// The physician encounter workspace: one screen for context, measurements, dictation, the draft and signing.
// Three columns on a desktop; on a tablet the centre stays and the rest move into panels. All server decisions stay on
// the server (review items, laterality, coding, signing); this file only arranges what it returns.
import { useCallback, useEffect, useRef, useState } from "react";
import { go, link } from "@/lib/api";
import { useDictation } from "@/lib/useDictation";
import { useEncounter } from "@/lib/encounter/useEncounter";
import { Shell } from "@/components/Shell";
import { Header, Facts } from "./Header";
import { Context } from "./Context";
import { NoteColumn, NoteReview } from "./Note";
import { Dictation, phaseOf } from "./Dictation";
import { EncounterImaging } from "./Imaging";
import { ActionBar, SaveState, SaveExit } from "./Actions";
import { SignedView } from "./Signed";
import { CancelVisit, CancelledView } from "@/components/CancelVisit";
import { leaveAgreed, setLeaveGuard } from "@/lib/keys";
import { useAmbient } from "@/lib/ambient/useAmbient";
import { AMBIENT_ENABLED } from "@/lib/encounter/flag";
import { AmbientPanel, IdentityBanner, ConversationEvidence } from "./Ambient";
import "./encounter.css";

function useMedia(q: string) {
  const [m, setM] = useState(false);
  useEffect(() => { const l = window.matchMedia(q), f = () => setM(l.matches); f(); l.addEventListener("change", f); return () => l.removeEventListener("change", f); }, [q]);
  return m;
}

export function EncounterWorkspace({ id }: { id: string }) {
  // key=id: opening another encounter starts a fresh instance, so nothing of the previous patient can remain on screen
  return <Inner key={id} id={id} />;
}

function ConflictBanner({ w }: { w: ReturnType<typeof useEncounter> }) {
  const c = w.conflict!, diff = w.mineVsTheirs(c.working);
  const text = c.kind === "signed" ? "This visit was signed or cancelled in another window. Your unsaved edits here were not saved."
    : c.kind === "source" ? "A newer AI draft replaced the one you were editing. Your edits were not saved to it."
    : c.kind === "stale_sign" ? "Nothing was signed: a newer saved version exists than the one on this screen."
    : c.kind === "remote" ? "This visit was changed in another window."
    : "A newer saved version exists (another window or session saved first). Nothing was overwritten.";
  return (
    <div className="banner2 warn" role="alert" data-testid="conflict"><span><b>{text}</b>
      {diff.length > 0 && <ul style={{ margin: "4px 0 0" }}>{diff.slice(0, 8).map((d) => <li key={d.field}>{d.field.replace(/_/g, " ")}: yours “{d.mine || "empty"}” · saved “{d.theirs || "empty"}”</li>)}</ul>}</span>
      <button onClick={() => w.loadServerVersion()} data-testid="load-theirs">{c.kind === "signed" ? "Reload visit" : "Load the saved version"}</button>
      {(c.kind === "revision" || c.kind === "remote" || c.kind === "stale_sign") && w.provider && <button onClick={w.overwriteServer} data-testid="keep-mine">Keep mine and save it as the new version</button>}
    </div>);
}

function Inner({ id }: { id: string }) {
  const w = useEncounter(id);
  const dict = useDictation(w.onCommit);
  // Ambient conversation capture (flag + server capability). Its blockers join the ONE readiness answer, listed first.
  const amb = useAmbient({ enabled: AMBIENT_ENABLED, encounterId: id, open: w.open, provider: w.provider, note: w.note, edits: w.edits, finalizeBasis: w.finalizeBasis, structure: w.structure, reloadLatest: w.reloadLatest, loadDraft: () => w.load() });
  const blockKey = JSON.stringify(amb.blockers);
  useEffect(() => { w.setExternal(amb.blockers); }, [blockKey]);   // eslint-disable-line react-hooks/exhaustive-deps
  const [dictateInstead, setDictateInstead] = useState(false);
  const ambientOn = amb.phase !== "off" && amb.phase !== "checking" && w.open && w.provider && !dictateInstead;
  const [stopping, setStopping] = useState(false), [finishing, setFinishing] = useState(false);
  const [recSecs, setRecSecs] = useState(0);
  // the sticky side columns start below the sticky header, whatever its height on this screen
  const wsRef = useRef<HTMLDivElement>(null);
  useEffect(() => { const ws = wsRef.current, h = ws?.querySelector<HTMLElement>(".head"); if (!ws || !h) return;
    const ro = new ResizeObserver(() => ws.style.setProperty("--headh", (getComputedStyle(h).position === "sticky" ? h.offsetHeight : 0) + "px")); ro.observe(h); return () => ro.disconnect(); });
  const [sheet, setSheet] = useState<null | "context" | "side">(null);
  const mid = useMedia("(min-width: 1100px)");
  const listening = dict.status === "listening";
  const { tm, setListening } = w;

  useEffect(() => { setListening(listening); if (listening) { const c = tm.current; if (c.startAt && c.startMs == null) c.startMs = Math.round(performance.now() - c.startAt); const t = setInterval(() => setRecSecs((s) => s + 1), 1000); return () => clearInterval(t); } }, [listening]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const c = tm.current; if (dict.partial && c.startAt && c.partialMs == null) c.partialMs = Math.round(performance.now() - c.startAt); if (!dict.partial) setStopping(false); }, [dict.partial]);   // eslint-disable-line react-hooks/exhaustive-deps
  const start = () => { Object.assign(tm.current, { startAt: performance.now(), startMs: null, partialMs: null, stopAt: 0, finalMs: null }); setStopping(false); dict.start(); };
  const stop = () => { tm.current.stopAt = performance.now(); setStopping(true); dict.stop(); };
  // "Finish" while recording: stop, let the last words arrive (the timer restarts at every new text), then structure.
  const finish = () => { stop(); setFinishing(true); };
  useEffect(() => {
    if (!finishing || listening) return;
    const t = setTimeout(() => { setFinishing(false); w.structure(); }, dict.partial ? 1500 : 700);
    return () => clearTimeout(t);
  }, [finishing, listening, dict.partial, w.transcript, w.structure]);   // eslint-disable-line react-hooks/exhaustive-deps

  // Unsaved work is never dropped silently: the browser asks before the page is left (reload, link, close).
  useEffect(() => {
    if (!w.dirty) return;
    const f = (e: BeforeUnloadEvent) => { if (leaveAgreed()) return; e.preventDefault(); e.returnValue = ""; };
    addEventListener("beforeunload", f); return () => removeEventListener("beforeunload", f);
  }, [w.dirty]);
  const confirmLeave = useCallback(() => !w.dirty || confirm(w.mode === "on" ? "Your latest edits are not saved yet. Leave and lose them?" : "You have edits that are not saved on the server. Leave and lose them?"), [w.dirty, w.mode]);
  // keyboard navigation (J / K, search results) asks the same question before leaving this visit
  useEffect(() => { setLeaveGuard(confirmLeave); return () => setLeaveGuard(null); }, [confirmLeave]);

  if (!w.enc) return <Shell wide><div className="ws">{w.loadError ? <div className="banner2 bad" role="alert" data-testid="load-error"><span>{w.loadError}</span><button onClick={() => w.load()}>Try again</button></div> : <p className="muted">Loading…</p>}</div></Shell>;
  const { enc } = w, phase = phaseOf(w, dict, stopping);
  // Layout (2026-12-18 redesign, "Focus + Paper"): the note is a sheet of paper (patient, the four key numbers, exam, plan, codes);
  // beside it, the margin holds what needs the physician (review notes), then the dictation, the patient context and imaging.
  const ctx = <Context enc={enc} open={w.open} provider={w.provider} editable={w.editable} fulfil={w.fulfil} setFulfil={w.setFulfil} confirmLeave={confirmLeave} />;
  const dictation = ambientOn ? <AmbientPanel a={amb} onDictate={() => setDictateInstead(true)} />
    : <>{dictateInstead && amb.phase !== "off" && <p className="small"><button className="link" onClick={() => setDictateInstead(false)} data-testid="amb-back">Back to conversation recording</button></p>}
      <Dictation w={w} dict={dict} phase={phase} onStop={stop} onStart={start} onFinish={finish} recSecs={recSecs} /></>;
  const evidence = amb.phase !== "off" && w.open ? <ConversationEvidence a={amb} /> : null;
  const facts = <Facts enc={enc} draft={w.note ? { version: w.note.draft_version ?? 1, words: w.transcript.split(/\s+/).filter(Boolean).length, from: amb.fromThis ? "the conversation" : undefined } : null} />;
  const margin = <aside className="margin" aria-label="Review and dictation">{ambientOn && dictation}{w.open && <NoteReview w={w} />}{evidence}{facts}{!ambientOn && dictation}
    <section className="sec ctxbox"><h2 className="lbl">Patient context</h2>{ctx}</section>
    <EncounterImaging patientId={enc.patient_id} encounterId={enc.encounter_id} note={w.note} editable={w.editable} /></aside>;
  const center = (
    <div className="col-note">
      {w.open && amb.phase !== "off" && <IdentityBanner a={amb} enc={enc} />}
      {w.notice && <div className="banner2 warn" role="status" data-testid="sync-notice"><span>{w.notice}</span><button onClick={() => w.setNotice("")}>Dismiss</button></div>}
      {w.conflict && w.open && <ConflictBanner w={w} />}
      {w.staleSource && w.open && <div className="banner2 warn" role="status" data-testid="stale-source"><span><b>An earlier saved draft exists for an older AI version.</b> It was not applied to this newer draft. {w.staleSource.mine.length ? "It differed in: " + w.staleSource.mine.map((d) => `${d.field.replace(/_/g, " ")} (“${d.mine || "empty"}”)`).join("; ") + "." : ""}</span></div>}
      {w.sign.status === "signed" && <div className="banner2 ok" role="status" data-testid="signed-banner"><span><b>Signed.</b> {w.sign.claim} Your active time on this visit: {Math.floor(w.secs / 60)}:{String(w.secs % 60).padStart(2, "0")}.</span>
        {w.next && <button className="primary" onClick={() => go("/visit?id=" + w.next.encounter_id)}>Open next: {w.next.last_name}</button>}</div>}
      {w.sign.status === "rejected" && !w.note && <div className="banner2 bad" role="alert" data-testid="sign-rejected"><span><b>The server did not sign this note.</b><ul style={{ margin: "4px 0 0" }}>{w.sign.problems?.map((p) => <li key={p}>{p}</li>)}</ul></span></div>}
      {w.sign.status === "stale" && <div className="banner2 warn" role="alert" data-testid="sign-stale"><span><b>This draft is no longer the latest.</b> {w.sign.message} Your corrections are not merged: loading the latest draft lists them so you can re-enter them.</span><button className="primary" onClick={w.reloadLatest} data-testid="load-latest">Load latest draft</button></div>}
      {w.sign.status === "failed" && <div className="banner2 bad" role="alert" data-testid="sign-failed"><span>{w.sign.code !== "open" && <b>Not signed.</b>} {w.sign.message}</span></div>}
      {w.sign.status === "unknown" && <div className="banner2 bad" role="alert" data-testid="sign-unknown"><span><b>Signed or not? The answer was lost.</b> {w.sign.message}</span></div>}
      {w.rescued.length > 0 && <div className="banner2 warn" role="status" data-testid="rescued"><span><b>Your earlier entries were not applied to the newer draft.</b> Re-enter them if still right: {w.rescued.map((r) => `${r.field.replace(/_/g, " ")}: “${r.value ?? "(removed)"}”`).join("; ")}.</span><button onClick={() => w.setRescued([])}>Dismiss</button></div>}
      {!enc.intake_done_at && w.open && <div className="banner2 warn" role="status" data-testid="intake-banner"><span><b>Technician intake is not finished.</b> The measurements above are blank on purpose, not normal. Ask for them, or dictate them yourself.</span></div>}
      {w.open ? <>{!w.note && w.provider && <section className="sec empty-draft"><h2>Draft</h2><p className="muted" style={{ margin: 0 }}>{phase === "processing" ? "Structuring the dictation…" : ambientOn ? "Talk with the patient. When you stop the recording, the draft appears here with anything you need to check." : "Dictate or type, then press “Finish: structure note”. The draft appears here with anything you need to confirm."}</p></section>}
        <NoteColumn w={w} />
        {w.provider && <CancelVisit id={id} unsaved={w.dirty || (!w.note && !!w.transcript.trim())} busy={listening || w.gen.status === "processing" || w.sign.status === "submitting"} />}</> : enc.status === "cancelled" ? <CancelledView enc={enc} /> : <SignedView w={w} />}
    </div>);
  return (
    <Shell wide right={w.open ? <>{w.note?.draft_version != null && <span>Draft v{w.note.draft_version} ·</span>}<SaveState w={w} /><SaveExit w={w} /></> : undefined} crumb={<><a href={link("/worklist")}>Today</a><span aria-hidden="true">›</span><b>{enc.last_name}, {enc.first_name}</b><span aria-hidden="true">›</span><span>Visit note</span></>}>
      <div className="ws" ref={wsRef} data-testid="workspace" data-encounter={enc.encounter_id} data-patient={enc.patient_id}>
        {mid ? <div className="paperlay"><div className="paper"><Header enc={enc} open={w.open} secs={w.secs} provider={w.provider} />{center}</div>{margin}</div>
          : <>{/* one column (tablet portrait, 200% zoom): dictation comes first only until there is a draft; then the review and exam lead */}
            <div className="drawer-bar"><button onClick={() => setSheet("context")} data-testid="open-context">Patient context</button><button onClick={() => setSheet("side")} data-testid="open-side">Imaging</button>
              <span style={{ flex: 1 }} /><a href={link(`/visit?id=${id}&view=classic`)} onClick={(e) => { if (!confirmLeave()) e.preventDefault(); }}>Classic view</a></div>
            <div className="paper"><Header enc={enc} open={w.open} secs={w.secs} provider={w.provider} />
              {w.open && (!w.note || ambientOn) && dictation}{w.open && <NoteReview w={w} />}{evidence}{facts}{center}{w.open && w.note && !ambientOn && dictation}</div></>}
        {mid && <p className="muted small classic"><a href={link(`/visit?id=${id}&view=classic`)} onClick={(e) => { if (!confirmLeave()) e.preventDefault(); }}>Open the classic visit screen</a></p>}
        {sheet && <div className={"sheet" + (!mid ? " bottom" : "")} role="dialog" aria-modal="true" aria-label={sheet === "context" ? "Patient context" : "Imaging"} onKeyDown={(e) => e.key === "Escape" && setSheet(null)}>
          <div><button onClick={() => setSheet(null)} autoFocus style={{ marginBottom: 8 }}>Close</button>{sheet === "context" ? ctx : <EncounterImaging patientId={enc.patient_id} encounterId={enc.encounter_id} note={w.note} editable={w.editable} />}</div></div>}
        <ActionBar w={w} onOpenNext={() => go("/visit?id=" + w.next.encounter_id)} />
      </div>
    </Shell>
  );
}
