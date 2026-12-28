"use client";
// The physician encounter workspace: one screen for context, measurements, dictation, the draft and signing.
// The middle of the page always holds what the physician reads next: before there is a note the last visit, the treatments and the
// scans, then the note with the scans under it. Beside it (below it on an upright tablet) the dictation, then what needs an answer.
// Nothing is behind a drawer. All server decisions stay on the server (review items, laterality, coding, signing); this file only arranges what it returns.
import { useEffect, useRef, useState } from "react";
import { claim, leaveTo, link } from "@/lib/api";
import { useDictation } from "@/lib/useDictation";
import { useEncounter } from "@/lib/encounter/useEncounter";
import { Shell } from "@/components/Shell";
import { Header } from "./Header";
import { Context } from "./Context";
import { NoteColumn, NoteReview } from "./Note";
import { useTakes } from "@/lib/encounter/useTakes";
import { useAssistant } from "@/lib/assistant/useAssistant";
import { AskChart } from "./AskChart";
import { Assistant, Reminders } from "./Assistant";
import { MyPlans } from "./MyPlans";
import { Ready } from "./Ready";
import { Told } from "./Told";
import { MovedAway, WrongChart } from "./WrongChart";
import { Corrections } from "./Corrections";
import { ForPatient } from "./ForPatient";
import { NextTime } from "./NextTime";
import { Recap } from "./Recap";
import { Dictation, MicButton, phaseOf } from "./Dictation";
import { EncounterImaging } from "./Imaging";
import { ActionBar, SaveState, SaveExit } from "./Actions";
import { SignedView } from "./Signed";
import { startWriting } from "./WriteRx";
import { Menu, MenuItem, MenuLink } from "./Menu";
import { CancelVisit, CancelledView } from "@/components/CancelVisit";
import { saidAll, type Writing } from "@/lib/encounter/model";
import { askBeforeLeaving } from "@/lib/keys";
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
  const takes = useTakes(w), helper = useAssistant(w, takes.heard), dict = useDictation(w.onCommit, helper.can ? helper.assist : undefined);
  const [cancelling, setCancelling] = useState(false);
  const [finishing, setFinishing] = useState<false | "make" | "add" | "auto" | "said">(false);   // what happens once the last words are written down
  // Ambient conversation capture (flag + server capability). Its blockers join the ONE readiness answer, listed first.
  const amb = useAmbient({ enabled: AMBIENT_ENABLED, encounterId: id, open: w.open, provider: w.provider, note: w.note, edits: w.corrections, finalizeBasis: w.finalizeBasis, structure: w.structure, reloadLatest: w.reloadLatest, loadDraft: () => w.load() });
  const blockKey = JSON.stringify(amb.blockers);
  const listening = dict.status === "listening", live = listening || dict.status === "loading";
  const [dictateInstead, setDictateInstead] = useState(false);
  // a running microphone keeps its panel (and its Stop button) on the page: the conversation panel only takes over when nothing is being dictated
  useEffect(() => { if (dict.pending) setDictateInstead(true); }, [dict.pending]);
  useEffect(() => { if ((w.words.back !== undefined || w.words.other) && ["idle", "stopped", "discarded", "withdrawn"].includes(amb.phase)) setDictateInstead(true); }, [w.words.back, !!w.words.other]);   // eslint-disable-line react-hooks/exhaustive-deps
  // (words that came back stand in the dictation box: it must be the one that is shown)
  const ambientOn = amb.phase !== "off" && amb.phase !== "checking" && w.open && w.provider && !dictateInstead && !dict.pending;
  const [recSecs, setRecSecs] = useState(0);
  const [form, setForm] = useState<{ draft: number | null; v: Writing } | null>(null);      // a prescription being written (WriteRx.tsx), asked for in the review or in the signing window
  const made = w.note?.draft_version ?? null, writing = w.note && w.editable && form?.draft === made ? form.v : null, setWriting = (v: Writing | null) => setForm(v && { draft: made, v });      // a newer note may say another eye: its own words are laid out again
  useEffect(() => { if (form && form.draft !== made) { setForm(null); w.setNotice("The prescription you were writing was closed, because the note has changed. Its words are asked about again."); } }, [made]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { w.setExternal([...amb.blockers, ...(w.whose.holds && w.note ? [{ id: "state:chart", group: "state" as const, fix: "none" as const, message: "Is this the right chart? The question stands over the dictated words." }] : []), ...(dict.pending && w.note ? [{ id: "state:dictating", group: "state" as const, fix: "none" as const, message: live ? "You are dictating. Stop, then sign." : "Your last words are still being written down." }] : []),
    ...(helper.prepared.length ? [{ id: "state:ready", group: "state" as const, fix: "none" as const, message: `Not decided yet: “${helper.prepared[0].say}”` }] : []),
    ...(helper.told.waits ? [{ id: "state:told", group: "state" as const, fix: "none" as const, message: `Being checked: “${helper.told.waits}”` }] : []),
    ...(helper.own.waits ? [{ id: "state:plan", group: "state" as const, fix: "none" as const, message: helper.own.waits }] : []),
    ...(writing ? [{ id: "state:writing", group: "state" as const, fix: "none" as const, message: "Prescribe or cancel the open prescription." }] : [])]); }, [blockKey, dict.pending, live, !!w.note, !!writing, helper.prepared[0]?.say, helper.own.waits, helper.told.waits, w.whose.holds]);   // eslint-disable-line react-hooks/exhaustive-deps
  const mid = useMedia("(min-width: 1100px)");
  const { tm, setListening } = w;

  useEffect(() => { setListening(listening); if (listening) { const c = tm.current; if (c.startAt && c.startMs == null) c.startMs = Math.round(performance.now() - c.startAt); const t = setInterval(() => setRecSecs((s) => s + 1), 1000); return () => clearInterval(t); } }, [listening]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const c = tm.current; if (dict.partial && c.startAt && c.partialMs == null) c.partialMs = Math.round(performance.now() - c.startAt); }, [dict.partial]);   // eslint-disable-line react-hooks/exhaustive-deps
  const begun = useRef({ text: "", typed: 0 });   // the box when the microphone went on, and how often it was typed into when it went off
  const hit = useRef(-1e9), once = () => { const t = performance.now(); if (t - hit.current < 450) return false; hit.current = t; return true; };      // a double click on the one button is one press
  const start = () => { begun.current.text = w.transcript; Object.assign(tm.current, { startAt: performance.now(), startMs: null, partialMs: null, stopAt: 0, finalMs: null }); setFinishing(false); dict.start(); };
  const stop = () => { tm.current.stopAt = performance.now(); dict.stop(); };
  // The first note makes itself after Stop (model.saidAll). Not when nothing new was heard, somebody stands in the text to correct it, or there is a recorded
  // conversation this would leave out; then the button is there, as always.
  const stopped = () => { stop(); begun.current.typed = tm.current.manual; if (!w.note && !w.fromRecording && (amb.phase === "off" || !amb.session?.transcript_revision)) setFinishing("auto"); };
  useEffect(() => { if (!w.open && live) dict.stop(); }, [w.open, live]);   // signed or cancelled elsewhere: nobody is dictating any more   // eslint-disable-line react-hooks/exhaustive-deps
  // "Finish" while recording: stop, let the last words arrive, then structure. When they cannot arrive, the panel says so and the physician decides.
  const finish = () => { stop(); setFinishing("make"); };
  // Words for a note that is there already: the same, then only they are added to it.
  const unclear = !w.fromRecording && dict.asks(w.transcript, w.note && w.transcript.startsWith(w.made) ? w.made.length : 0).length > 0;
  const addWords = () => { if (!dict.pending) return unclear ? undefined : void w.addWords(); stop(); setFinishing("add"); };
  useEffect(() => w.setHold(!!finishing), [finishing]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!finishing || dict.pending) return;
    setFinishing(false); if (finishing === "auto" && (w.note || w.transcript === begun.current.text || tm.current.manual !== begun.current.typed || document.activeElement?.id === "tx" || helper.prepared.length || helper.told.waits || !saidAll(w.transcript))) return;
    if ((dict.status !== "error" || finishing === "said") && !unclear) void (finishing === "add" || finishing === "said" ? w.addWords() : w.structure(undefined, undefined, finishing === "auto"));   // a question about the words themselves comes first. "said" = a ready line was pressed: nothing was being heard, so a microphone that failed before does not matter
  }, [finishing, dict.pending, dict.status, w.structure, w.addWords]);   // eslint-disable-line react-hooks/exhaustive-deps

  // Unsaved work is never dropped silently: every way off the page asks first (lib/keys.ts), also while a signature is on its way.
  const recording = ["opening", "recording", "pausing", "stopping"].includes(amb.phase) || amb.unsent > 0;
  const lose = useRef("");
  lose.current = w.whose.gone ? "" : w.sign.status === "submitting" ? "The note is being signed. Leave anyway?" : recording ? "The conversation is being recorded. Leave and stop the recording?" : writing ? "You are writing a prescription. Leave and lose it?" : !w.dirty && !dict.pending ? ""
    : w.mode === "on" || !w.note ? "Your latest words or edits are not saved yet. Leave and lose them?" : "You have edits that are not saved on the server. Leave and lose them?";
  useEffect(() => askBeforeLeaving(() => lose.current), []);

  // the note was made from the conversation: the text of it as it is here then. The server joins its sentences a little differently, so the two are
  // not compared; editing it in the dictation box, or a newer note, ends that.
  const conv = useRef<{ note: number; text: string } | null>(null);
  if (w.note?.draft_version && conv.current?.note !== w.note.draft_version) conv.current = amb.fromThis ? { note: w.note.draft_version, text: w.made } : null;
  if (!w.enc) return <Shell wide><div className="ws">{w.loadError ? <div className="banner2 bad" role="alert" data-testid="load-error"><span>{w.loadError}</span><button onClick={() => w.load()}>Try again</button></div> : <p className="muted">Loading…</p>}</div></Shell>;
  if (w.whose.gone) return <Shell wide><div className="ws"><MovedAway w={w} /></div></Shell>;
  const { enc } = w, phase = phaseOf(w, dict);
  // Layout: the page is a sheet of paper (patient, today's measurements, then `center`); beside it the margin with the dictation, the
  // questions about the draft and, once the middle belongs to the note, what came before. Everything is on the page exactly once.
  const draft = w.open && !!w.note, before = <Context enc={enc} wide={!draft} recalls={!draft} top={<><NextTime rows={enc.context.next_time} visit={id} today={enc.date_of_service} provider={w.provider} off={!w.open} change={(rows) => w.setNextTime(id, rows)} reload={w.refreshChart} />
    {!draft && helper.can && helper.mode !== "off" && enc.provider_id === claim("sub") && <Recap enc={enc} />}</>} />;
  // why nothing that was said may stand as the read of a scan right now (components/ScanReads.tsx notCurrent)
  const scanWait = dict.pending || !!finishing || w.gen.status === "processing" ? "What you say about these scans appears here once the note is made."
    : !ambientOn || ["idle", "discarded", "withdrawn"].includes(amb.phase) ? "" : amb.openHolds.length ? "The conversation may be about another patient, so its words are not used here."
    : amb.phase !== "stopped" || (amb.fromThis ? amb.changedSince : (amb.session?.transcript_revision ?? 0) > 0) ? "What was said in the conversation appears here once the note is made from it." : "";
  // the assistant and the dictation are one thing: one microphone, the words right below it (Assistant.tsx)
  const joined = helper.can && !ambientOn;
  // a correction of the note is one row beside the words it was said in (Corrections.tsx)
  const fixes = w.open && w.note && !ambientOn && <Corrections w={w} off={dict.pending ? live ? "You are dictating. Stop, then press." : "Your last words are still being written down." : phase === "processing" || w.sign.status === "submitting" || unclear} />;
  const dictation = ambientOn ? <AmbientPanel a={amb} onDictate={() => setDictateInstead(true)} />
    : <>{dictateInstead && amb.phase !== "off" && <p className="small"><button className="link" onClick={() => setDictateInstead(false)} disabled={dict.pending} data-testid="amb-back">Back to conversation recording</button></p>}
      <Dictation chart={<WrongChart w={w} live={dict.pending} stop={() => { setFinishing(false); if (live) stop(); }} on={(what) => what && setFinishing(what)} />} w={w} dict={dict} phase={phase} onStop={stopped} onStart={start} onFinish={finish} onSkip={finishing && w.note ? () => setFinishing(false) : undefined} recSecs={recSecs} helper={helper} takes={takes} panel={joined} />{!joined && fixes}</>;
  const side = w.open && (joined ? draft || amb.phase !== "off" : w.provider || draft);   // nobody else dictates or answers questions: the page takes the whole width
  const review = <NoteReview w={w} writing={writing} setWriting={setWriting} answers={helper.answers} add={{ go: addWords, live: dict.pending, unclear: unclear && !dict.pending, waiting: finishing === "add" || w.adding }} />;
  const evidence = amb.phase !== "off" && w.open ? <ConversationEvidence a={amb} /> : null;
  const waits = dict.pending || w.gen.status === "processing" || w.sign.status === "submitting";
  const menu = <Menu label="More for this visit" testId="visit-menu">
    <MenuLink href={link(`/patient?id=${enc.patient_id}`)}>Open full chart</MenuLink>
    {draft && <SaveExit w={w} />}
    {w.open && w.provider && <MenuItem onClick={() => setCancelling(true)} disabled={waits} hint="Opened by mistake, or the patient was not seen" data-testid="cancel-open">Cancel this visit</MenuItem>}
    <MenuLink href={link(`/visit?id=${id}&view=classic`)}>Use the old visit screen</MenuLink></Menu>;
  const center = (
    <div className="col-note">
      {w.open && amb.phase !== "off" && <IdentityBanner a={amb} enc={enc} />}
      {w.notice && <div className="banner2 warn" role="status" data-testid="sync-notice"><span>{w.notice}</span><button onClick={() => w.setNotice("")}>Dismiss</button></div>}
      {w.conflict && w.open && <ConflictBanner w={w} />}
      {w.staleSource && w.open && <div className="banner2 warn" role="status" data-testid="stale-source"><span><b>An earlier saved draft exists for an older AI version.</b> It was not applied to this newer draft. {w.staleSource.mine.length ? "It differed in: " + w.staleSource.mine.map((d) => `${d.field.replace(/_/g, " ")} (“${d.mine || "empty"}”)`).join("; ") + "." : ""}</span></div>}
      {w.sign.status === "signed" && <div className="banner2 ok" role="status" data-testid="signed-banner"><span><b>Signed.</b> {w.sign.claim} Your active time on this visit: {Math.floor(w.secs / 60)}:{String(w.secs % 60).padStart(2, "0")}.</span>
        {w.next && <button className="primary" onClick={() => leaveTo("/visit?id=" + w.next.encounter_id)}>Open next: {w.next.last_name}</button>}</div>}
      {!joined && <Reminders a={helper} />}
      {w.sign.status === "rejected" && !w.note && <div className="banner2 bad" role="alert" data-testid="sign-rejected"><span><b>The server did not sign this note.</b><ul style={{ margin: "4px 0 0" }}>{w.sign.problems?.map((p) => <li key={p}>{p}</li>)}</ul></span></div>}
      {w.sign.status === "stale" && <div className="banner2 warn" role="alert" data-testid="sign-stale"><span><b>This draft is no longer the latest.</b> {w.sign.message} Your corrections are not merged: loading the latest draft lists them so you can re-enter them.</span><button className="primary" onClick={w.reloadLatest} data-testid="load-latest">Load latest draft</button></div>}
      {w.sign.status === "failed" && <div className="banner2 bad" role="alert" data-testid="sign-failed"><span>{w.sign.code !== "open" && <b>Not signed.</b>} {w.sign.message}</span></div>}
      {w.sign.status === "unknown" && <div className="banner2 bad" role="alert" data-testid="sign-unknown"><span><b>Signed or not? The answer was lost.</b> {w.sign.message}</span></div>}
      {w.rescued.length > 0 && <div className="banner2 warn" role="status" data-testid="rescued"><span><b>Your earlier entries were not applied to the newer draft.</b> Re-enter them if still right: {w.rescued.map((r) => `${r.field.replace(/_/g, " ")}: “${r.value ?? "(removed)"}”`).join("; ")}.</span><button onClick={() => w.setRescued([])}>Dismiss</button></div>}
      {phase === "processing" && !w.note && <p className="making" role="status" data-testid="making">Making the note from your dictation…</p>}
      {!w.open && (enc.status === "cancelled" ? <CancelledView enc={enc} /> : <><AskChart patient={enc.patient_id} name={enc.first_name} /><SignedView w={w} /></>)}
      {!draft && enc.status !== "cancelled" && w.open && before}
      {w.open && <NoteColumn w={w} beside={helper.can && helper.mode !== "off"} />}
      {/* always the same place in the tree, so making the note or signing it never loads the scans again */}
      <EncounterImaging key="scans" patientId={enc.patient_id} encounterId={enc.encounter_id} note={w.note} editable={w.editable} open={w.open} transcript={conv.current?.text === w.transcript ? null : w.transcript} wait={scanWait} again={`${w.enc.notes?.length}|${amb.openHolds.length}|${amb.phase === "discarded"}`} />
      {(draft ? !mid : !w.open) && before}
    </div>);
  return (
    <Shell wide right={draft ? <SaveState w={w} />
      : w.open && w.dirty && w.words.trouble ? <span className="warn" role="status" data-testid="unsaved">Not saved on the server until you make the note.</span> : undefined} crumb={<><a href={link("/worklist")}>Today</a><span aria-hidden="true">›</span><b>{enc.last_name}, {enc.first_name}</b></>}>
      <div className="ws" data-testid="workspace" data-encounter={enc.encounter_id} data-patient={enc.patient_id} data-stage={!w.open ? "closed" : draft ? "note" : "before"}>
        {/* One tree for both widths, so turning the tablet never rebuilds the header, the note or the scans (the dictation and the questions move, their words are kept). In one column (upright tablet,
            200% zoom) the dictation comes first only until there is a draft; then the review and the exam lead. */}
        {joined && <Assistant a={helper} enc={enc} live={live} off={phase === "processing" || w.sign.status === "submitting"} mic={dict} beside={mid && side} made={!!w.note} words={dictation} start={start}
          ready={<><MyPlans own={helper.own} made={!!w.note} off={phase === "processing" || w.sign.status === "submitting"} /><Told a={helper} off={phase === "processing" || w.sign.status === "submitting"} /><Ready a={helper} made={!!w.note} off={phase === "processing" || w.sign.status === "submitting"} add={() => { if (w.note && !dict.pending) setFinishing("said"); }} />{fixes}</>} once={once}
          button={(first, plain) => <MicButton w={w} dict={dict} phase={phase} onStart={() => once() && start()} onStop={() => once() && stopped()} secs={recSecs} first={first} plain={plain} />} />}
        <div className={mid ? "paperlay" + (side ? "" : joined ? " open" : " closed") : "onecol"}>
          <div className="paper"><Header enc={enc} open={w.open} secs={w.secs} provider={w.provider} refresh={w.refreshChart} menu={menu} />
            {!mid && w.open && !joined && (!w.note || ambientOn) && dictation}{!mid && w.open && review}{!mid && evidence}
            {center}
            {!mid && w.open && w.note && !joined && !ambientOn && dictation}</div>
          {mid && side && <aside className="margin" aria-label={joined ? "Review" : "Dictation and review"}>{!joined && dictation}{review}{evidence}{draft && <section className="sec ctxbox">{before}</section>}</aside>}
        </div>
        {helper.shield && <div className="shield" />}{helper.facing && <ForPatient key={helper.facing.n} a={helper} enc={enc} f={helper.facing} />}
        {w.open && w.provider && <CancelVisit id={id} unsaved={w.dirty} busy={waits} shown={cancelling} onClose={() => setCancelling(false)} />}
        <ActionBar w={w} joined={joined} mic={!joined || (helper.mode === "off" && (live || !!w.note || !!w.transcript.trim()))} facts={helper.current} reminders={helper.reminders} medsLeft={takes.left} onWrite={(x) => setWriting(startWriting([x]))} onOpenNext={() => leaveTo("/visit?id=" + w.next.encounter_id)} />
      </div>
    </Shell>
  );
}
