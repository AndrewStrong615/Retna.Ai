"use client";
// The physician encounter workspace: one screen for context, measurements, dictation, the draft and signing.
// The middle of the page always holds what the physician reads next: before there is a note the last visit, the treatments and the
// scans, then the note with the scans under it. Beside it (below it on an upright tablet) the dictation, then what needs an answer.
// Nothing is behind a drawer. All server decisions stay on the server (review items, laterality, coding, signing); this file only arranges what it returns.
import { useCallback, useEffect, useRef, useState } from "react";
import { go, link } from "@/lib/api";
import { useDictation } from "@/lib/useDictation";
import { useEncounter } from "@/lib/encounter/useEncounter";
import { Shell } from "@/components/Shell";
import { Header } from "./Header";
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
  const [stopping, setStopping] = useState(false), [finishing, setFinishing] = useState(false);
  // Ambient conversation capture (flag + server capability). Its blockers join the ONE readiness answer, listed first.
  const amb = useAmbient({ enabled: AMBIENT_ENABLED, encounterId: id, open: w.open, provider: w.provider, note: w.note, edits: w.edits, finalizeBasis: w.finalizeBasis, structure: w.structure, reloadLatest: w.reloadLatest, loadDraft: () => w.load() });
  const blockKey = JSON.stringify(amb.blockers);
  const listening = dict.status === "listening";
  const talking = listening || (stopping && !!dict.partial && dict.status !== "error");      // words may still arrive
  useEffect(() => { w.setExternal([...amb.blockers, ...(talking && w.note ? [{ id: "state:dictating", group: "state" as const, fix: "none" as const, message: "You are dictating. Stop, then sign." }] : [])]); }, [blockKey, talking, !!w.note]);   // eslint-disable-line react-hooks/exhaustive-deps
  const [dictateInstead, setDictateInstead] = useState(false);
  const ambientOn = amb.phase !== "off" && amb.phase !== "checking" && w.open && w.provider && !dictateInstead;
  const [recSecs, setRecSecs] = useState(0);
  const mid = useMedia("(min-width: 1100px)");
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

  // Unsaved work is never dropped silently: the browser asks before the page is left (reload, link, close), also while a signature is on its way.
  const signing = w.sign.status === "submitting", unsaved = w.dirty || talking || signing;
  useEffect(() => {
    if (!unsaved) return;
    const f = (e: BeforeUnloadEvent) => { if (leaveAgreed()) return; e.preventDefault(); e.returnValue = ""; };
    addEventListener("beforeunload", f); return () => removeEventListener("beforeunload", f);
  }, [unsaved]);
  const confirmLeave = useCallback(() => !unsaved || confirm(signing ? "The note is being signed. Leave anyway?" : w.mode === "on" || !w.note ? "Your latest words or edits are not saved yet. Leave and lose them?" : "You have edits that are not saved on the server. Leave and lose them?"), [unsaved, signing, w.mode, !!w.note]);
  // keyboard navigation (J / K, search results) asks the same question before leaving this visit
  useEffect(() => { setLeaveGuard(confirmLeave); return () => setLeaveGuard(null); }, [confirmLeave]);

  // the note was made from the conversation: the text of it as it is here then. The server joins its sentences a little differently, so the two are
  // not compared; editing it in the dictation box, or a newer note, ends that.
  const conv = useRef<{ note: number; text: string } | null>(null);
  if (w.note?.draft_version && conv.current?.note !== w.note.draft_version) conv.current = amb.fromThis ? { note: w.note.draft_version, text: w.transcript } : null;
  if (!w.enc) return <Shell wide><div className="ws">{w.loadError ? <div className="banner2 bad" role="alert" data-testid="load-error"><span>{w.loadError}</span><button onClick={() => w.load()}>Try again</button></div> : <p className="muted">Loading…</p>}</div></Shell>;
  const { enc } = w, phase = phaseOf(w, dict, stopping);
  // Layout: the page is a sheet of paper (patient, today's measurements, then `center`); beside it the margin with the dictation, the
  // questions about the draft and, once the middle belongs to the note, what came before. Everything is on the page exactly once.
  const draft = w.open && !!w.note, before = <Context enc={enc} wide={!draft} recalls={!draft} confirmLeave={confirmLeave} />;
  // why nothing that was said may stand as the read of a scan right now (components/ScanReads.tsx notCurrent)
  const scanWait = listening || dict.partial || finishing || w.gen.status === "processing" ? "What you say about these scans appears here once the note is made."
    : !ambientOn || ["idle", "discarded", "withdrawn"].includes(amb.phase) ? "" : amb.openHolds.length ? "The conversation may be about another patient, so its words are not used here."
    : amb.phase !== "stopped" || (amb.fromThis ? amb.changedSince : (amb.session?.transcript_revision ?? 0) > 0) ? "What was said in the conversation appears here once the note is made from it." : "";
  const dictation = ambientOn ? <AmbientPanel a={amb} onDictate={() => setDictateInstead(true)} />
    : <>{dictateInstead && amb.phase !== "off" && <p className="small"><button className="link" onClick={() => setDictateInstead(false)} data-testid="amb-back">Back to conversation recording</button></p>}
      <Dictation w={w} dict={dict} phase={phase} onStop={stop} onStart={start} onFinish={finish} recSecs={recSecs} /></>;
  const side = w.open && (w.provider || draft);   // nobody else dictates or answers questions: the page takes the whole width
  const evidence = amb.phase !== "off" && w.open ? <ConversationEvidence a={amb} /> : null;
  const footer =
      <footer className="quiet">{w.open && w.provider && <CancelVisit id={id} unsaved={w.dirty || (!w.note && !!w.transcript.trim())} busy={listening || w.gen.status === "processing" || w.sign.status === "submitting"} />}
        <a href={link(`/visit?id=${id}&view=classic`)} onClick={(e) => { if (!confirmLeave()) e.preventDefault(); }}>Use the old visit screen</a></footer>;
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
      {phase === "processing" && !w.note && <p className="making" role="status" data-testid="making">Making the note from your dictation…</p>}
      {!w.open && (enc.status === "cancelled" ? <CancelledView enc={enc} /> : <SignedView w={w} />)}
      {!draft && enc.status !== "cancelled" && w.open && before}
      {w.open && <NoteColumn w={w} />}
      {/* always the same place in the tree, so making the note or signing it never loads the scans again */}
      <EncounterImaging key="scans" patientId={enc.patient_id} encounterId={enc.encounter_id} note={w.note} editable={w.editable} transcript={conv.current?.text === w.transcript ? null : w.transcript} wait={scanWait} again={`${w.enc.notes?.length}|${amb.openHolds.length}|${amb.phase === "discarded"}`} />
      {(draft ? !mid : !w.open) && before}
    </div>);
  return (
    <Shell wide right={draft ? <><SaveState w={w} /><SaveExit w={w} /></>
      : w.open && w.dirty ? <span className="warn" role="status" data-testid="unsaved">Not saved on the server until you make the note.</span> : undefined} crumb={<><a href={link("/worklist")}>Today</a><span aria-hidden="true">›</span><b>{enc.last_name}, {enc.first_name}</b></>}>
      <div className="ws" data-testid="workspace" data-encounter={enc.encounter_id} data-patient={enc.patient_id} data-stage={!w.open ? "closed" : draft ? "note" : "before"}>
        {/* One tree for both widths, so turning the tablet never rebuilds the header, the note or the scans (the dictation and the questions move, their words are kept). In one column (upright tablet,
            200% zoom) the dictation comes first only until there is a draft; then the review and the exam lead. */}
        <div className={mid ? "paperlay" + (side ? "" : " closed") : "onecol"}>
          <div className="paper"><Header enc={enc} open={w.open} secs={w.secs} provider={w.provider} />
            {!mid && w.open && (!w.note || ambientOn) && dictation}{!mid && w.open && <NoteReview w={w} />}{!mid && evidence}
            {center}
            {!mid && w.open && w.note && !ambientOn && dictation}{footer}</div>
          {mid && side && <aside className="margin" aria-label="Dictation and review">{dictation}<NoteReview w={w} />{evidence}{draft && <section className="sec ctxbox">{before}</section>}</aside>}
        </div>
        <ActionBar w={w} onOpenNext={() => go("/visit?id=" + w.next.encounter_id)} />
      </div>
    </Shell>
  );
}
