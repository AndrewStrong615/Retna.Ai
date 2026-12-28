"use client";
// Persistent action bar. It shows the ONE readiness answer (lib/encounter/readiness.ts) that the review panel shows too: what is unsaved,
// what is left before signing and how to get to it. "Ready to sign" appears only when nothing known blocks signing; the server still
// re-checks at Sign and its refusal is always shown. It never shows a save or a signature the server has not confirmed.
// The sign dialog asks what only the physician can answer (which drug was injected, what leaves the medication list), one line and one press each, and
// takes the reads of today's scans with one press (ScanHint), and says what signing will DO: diagnoses and every code billed, treatments done, prescriptions, orders, follow-up. The assessment and plan are
// the physician's own words on the page behind it: one press away, not repeated.
import { Fragment, useEffect, useRef, useState } from "react";
import { Modal } from "./Modal";
import { dialogOpen, noRepeat, setBusy } from "@/lib/keys";
import { MenuItem } from "./Menu";
import { OtherChart } from "../JoinCharts";
import { doneToday, drugsOpen, warnsOf } from "@/lib/encounter/treatments";
import { claimCodes, type Write } from "@/lib/encounter/model";
import { DrugQuestion, setTreatment } from "@/components/Treatments";
import { EyeB } from "./Header";
import { ScanHint, useUnread } from "./ScanHint";
import { chosenReads, readsSaving, scansHere, unknownScans } from "@/components/ScanReads";
import { dateWords, dueWords } from "@/lib/time";
import "./signing.css";
import { medList, type Fact, type MedList, type PaperChoice } from "@/lib/encounter/adapter";
import { PaperRows } from "@/components/encounter/Papers";
import { FactLine, LEAVING, REMINDERS } from "./Assistant";
import type { Reminder } from "@/lib/assistant/useKept";
import { GlassesQuestion, REFRACTION, RefractionCode } from "./Glasses";
import type { useEncounter } from "@/lib/encounter/useEncounter";

type E = ReturnType<typeof useEncounter>;

// Kept for callers that only need the sentence; it is the readiness headline whenever signing is not possible.
export function reasonBlocked(w: E): string | null { return w.readiness.ready ? null : w.readiness.headline; }

export function SaveState({ w }: { w: E }) {
  if (w.mode !== "on") return w.dirty ? <b className="warn" data-testid="unsaved">Not saved on the server: your edits stay on this screen until you sign.</b> : <span className="muted" data-testid="save-state">No unsaved edits.</span>;
  if (!w.note) return <span className="muted" data-testid="save-state">Nothing to save yet.</span>;
  const t = w.savedAt ? new Date(w.savedAt).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";
  if (w.status === "none") return <span data-testid="save-state" data-s="none" role="status">Not saved yet</span>;
  if (w.status === "saving") return <span className="muted" data-testid="save-state" data-s="saving" role="status">Saving…</span>;
  if (w.status === "modified") return <span className="warn" data-testid="save-state" data-s="modified" role="status">Unsaved changes</span>;
  if (w.status === "failed") return <b className="bad" data-testid="save-state" data-s="failed" role="alert">{w.syncError?.retryable ? "The server has not confirmed your last changes yet. Trying again by itself." : `Not saved. ${w.syncError?.message ?? ""}`} {w.syncError?.retryable && <button onClick={w.retrySave} data-testid="retry-save">Retry now</button>}</b>;
  if (w.status === "conflict") return <b className="warn" data-testid="save-state" data-s="conflict">Not saved: a newer version exists</b>;
  if (w.dirty && w.words.trouble) return <b className="warn" data-testid="unsaved" role="status">The note is saved, your last dictated words are not.</b>;
  // one line for "saved": the time today, the date too when the working draft was saved on another day (a resumed draft)
  const sameDay = w.savedAt && new Date(w.savedAt).toDateString() === new Date().toDateString();
  const when = w.savedAt && !sameDay ? new Date(w.savedAt).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : t;
  return <span data-testid="resume-line" title="The working draft is kept on the server. It is not a signed note."><span className="ok" data-testid="save-state" data-s="saved" role="status">Saved{when ? ` at ${when}` : ""}</span></span>;
}

// Moves focus to the first thing left before signing (the review item's button, the field, or the codes).
function goToFirst(w: E) {
  const b = w.readiness.blockers.find((x) => x.group !== "state");
  if (!b) return;
  const el = b.fix === "identity" ? document.querySelector<HTMLElement>("[data-testid=identity-banner] button:not([disabled])")
    : b.fix === "conversation" ? document.querySelector<HTMLElement>("[data-testid=ambient] button.primary:not([disabled])")
    : b.group === "review" ? document.querySelector<HTMLElement>("[data-testid=review-item][data-open=true] button:not([disabled])")
    : document.querySelector<HTMLElement>(`[data-testid=requirement][data-fix="${b.fix}"] button:not([disabled])`) ?? document.getElementById("before-signing");
  el?.scrollIntoView({ block: "center" }); el?.focus();
}

// "Save & exit": shown at the right end of the top bar (beside the save state), not in the dark sign bar.
export function SaveExit({ w }: { w: E }) {
  if (!w.open) return null;
  return <MenuItem disabled={w.mode !== "on" || !w.note || !!w.conflict || w.sign.status === "submitting" || !w.provider} onClick={() => w.saveAndExit()} data-testid="save-exit"
    title={w.mode === "on" ? "" : "The server cannot keep a draft yet. Sign, or leave and unsaved edits are lost (you will be asked)."}>Save and leave</MenuItem>;
}

// One coloured dot per thing left before signing: amber = review questions, blue = billing, red = clinical or server problems.
const DOT: Record<string, string> = { review: "", billing: "b", clinical: "r", server: "r" };
// review questions coloured like their card: a mismatch with the technician red, a safety alert blue, the rest amber
const KIND_DOT: Record<string, string> = { contradiction: "r", alert: "b", allergy: "b" };
const MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);

// Signing must be its own deliberate act. A held key auto-repeats (keydown with e.repeat) and a button acts on Enter at
// keydown, so a held Enter on "Review & sign" used to open the dialog and then press its focused Sign button.
// The rules are about the KEY PRESS, never about time, so the same keys always do the same thing (PR 83 review round 3:
// a 400 ms "Sign disabled" delay made Tab skip Sign early and reach it later, so Tab, Tab, Enter signed or cancelled
// depending on timing):
//  - the dialog opens with focus on itself (Modal.tsx); Sign is always the first Tab stop, Back to note the second;
//  - Enter acts at keydown: a repeated keydown (held key) never presses Review & sign, Sign or Back to note;
//  - Space acts at keyup: Sign accepts it only if that Space was pressed down on Sign itself (not carried over);
//  - Ctrl/Cmd/Alt+Enter never confirms; a second click of a double click / double tap (detail > 1) never confirms;
//  - at most one signature per dialog (and useEncounter.doSign refuses while one is in flight).
type MedAnswer = "all" | "OD" | "OS" | "stays";
const MED_ANSWERS: [MedAnswer, string][] = [["all", "Take it off the list"], ["OD", "Stop OD, OS goes on"], ["OS", "Stop OS, OD goes on"], ["stays", "It stays"]];
type Due = { ids: string[]; reason: string; say: string };
/** Not ticked, and due by now (one line for each reason, with every date) or within two weeks (a line of its own). */
function dueNow(w: E): Due[] {
  const ctx = w.enc.context, day = w.enc.date_of_service, last = new Date(+new Date(day + "T12:00:00Z") + 14 * 86400000).toISOString().slice(0, 10), out = new Map<string, Due>();
  for (const r of ctx?.recalls ?? []) { const on = String(r.due_on).slice(0, 10), reason = r.reason || "follow-up", key = on <= day ? reason : r.recall_id, at = out.get(key);
    if (r.status !== "due" || on > last || w.fulfil?.has(r.recall_id)) continue;
    if (at) { at.ids.push(r.recall_id); at.say += ` and ${dateWords(on)}`; } else out.set(key, { ids: [r.recall_id], reason, say: dueWords(r, ctx.alerts).say }); }
  return [...out.values()];
}

export function ActionBar({ w, mic, joined, facts, reminders, medsLeft, onOpenNext, onWrite }: { w: E; /** its own way to the microphone: not where the one button stands in sight anyway */ mic: boolean; /** the assistant's line stands there: before there is a note this bar has nothing to add */ joined: boolean; reminders: Reminder[]; /** "Not needed" pressed on what the patient takes (useTakes.ts) */ medsLeft: string[]; facts: (ms: number, others: Promise<unknown>) => Promise<Fact[]>; onOpenNext: () => void; onWrite: (x: Write) => void }) {
  const [dlg, setDlgState] = useState(false);
  // Injections without a drug when the dialog opened: they stay in the questions after the answer, so a wrong press can be put right there.
  const [drugAsks, setDrugAsks] = useState<number[]>([]), [answered, setAnswered] = useState(false), [words, setWords] = useState(false);
  // Follow-ups that are due and that this visit does not complete yet, as they were when the dialog opened: one press says that today was it.
  const [due, setDue] = useState<Due[]>([]);
  const [differs, setDiffers] = useState<Fact[]>([]), [told, setTold] = useState<Reminder[]>([]), asked = useRef(reminders); asked.current = reminders;      // from the assistant, about the note as it is now: they come with the list, and nothing moves afterwards
  const unread = useUnread(w.enc?.encounter_id);     // also redraws while reads are being saved
  // The medication list after signing, asked of the server each time the dialog opens; the answers are the physician's, never filled in.
  const [ml, setMl] = useState<MedList | null>(null), [mlErr, setMlErr] = useState(false), [ans, setAns] = useState<Record<string, MedAnswer>>({}), [settled, setSettled] = useState(false), [lettersOn, setLettersOn] = useState<string[]>([]), [papersOn, setPapersOn] = useState<Record<string, PaperChoice>>({}), [glassesOn, setGlassesOn] = useState<boolean | null>(null);
  useEffect(() => {
    setMl(null); setMlErr(false); setAns({}); setSettled(false); setGlassesOn(null); setDiffers([]); setTold([]);
    if (!dlg || !w.note || !w.enc) return;
    let on = true;
    // Signing waits for the list, not for a server that does not answer. A list that comes later is not shown any more: nothing may move under a finger.
    const slow = setTimeout(() => { if (on) { on = false; setTold(asked.current); setMlErr(true); } }, 5000);
    // The scans come at the same moment: a window opened right after the note was made said "Nothing was said about this scan", because the words were still on their way.
    // Asked when the list is here, not at opening: opening reads the chart again, which can fetch the words anew.
    const id = w.enc.encounter_id, until = performance.now() + 4000, list = medList(id, w.note, w.enc.provider_id), off = facts(1500, list);
    const at = (then: () => void) => Promise.all([off, scansHere(id, Math.max(0, until - performance.now()))]).then(([d]) => { clearTimeout(slow); if (on) { setDiffers(d); setTold(asked.current); then(); } });
    list.then((x) => at(() => { setLettersOn((x.letters ?? []).filter((l) => !l.off).map((l) => l.key)); setPapersOn(Object.fromEntries((x.papers ?? []).filter((p) => !p.off).map((p) => [p.key, { key: p.key }]))); setMl(x); }), () => at(() => setMlErr(true)));
    return () => { on = false; clearTimeout(slow); };
  }, [dlg]);   // eslint-disable-line react-hooks/exhaustive-deps
  const unasked = (l: MedList) => (l.check ?? []).filter((x) => !medsLeft.includes(x.id));      // what he takes, said and pressed nowhere (Takes.tsx)
  const signNow = () => {
    if (sent.current) return;   // one signature per dialog
    // the visit in the address bar, on screen and in this dialog must be the same one, or nothing is signed
    if (new URLSearchParams(location.search).get("id") !== w.enc.encounter_id) { setDlg(false); w.setNotice("This window now shows another visit. Nothing was signed."); return; }
    sent.current = true; setDlg(false); w.doSign(ml ? { shown: ml.shown, unclear_settled: settled, answers: [...ml.questions, ...(ml.unclear.length ? ml.others : [])].filter((q) => q.med_id in ans).map((q) => {
      const a = ans[q.med_id]; return { med_id: q.med_id, stop: a !== "stays", eye: a === "OD" || a === "OS" ? a : null }; }) } : undefined, ml?.letters && { shown: ml.letters.map((l) => l.key), on: lettersOn }, ml?.glasses ? { od: ml.glasses.od, os: ml.glasses.os, on: glassesOn } : undefined, ml?.papers && { shown: ml.papers.map((p) => p.key), on: Object.values(papersOn) }, medsLeft);
  };
  // Sign pressed before the list was here: it signs if there is nothing to ask and the list has nothing to show, else the physician sees it first and presses again.
  const pressed = useRef(false);
  useEffect(() => {
    if (dlg && ml && pressed.current && canSign && !submitting && !drugAsks.length && !due.length && !told.length && !unread && !unknownScans.has(w.enc.encounter_id) && !(ml.changes.length + ml.questions.length + ml.same.length + (ml.refills?.length ?? 0) + ml.unclear.length + (ml.not_prescribed?.length ?? 0) + unasked(ml).length) && !ml.glasses && !ml.cannotBe?.length && !differs.some((f) => f.kind !== "leaving") && !ml.letters?.some((l) => l.off || l.why !== "note") && !ml.papers?.some((p) => p.off || p.need || p.blocked || p.why !== "note")) signNow();   // the question about glasses, a return visit that cannot be, or a letter the note does not ask for, and a paper without its days or eye, is seen first
    pressed.current = false;
  }, [ml, mlErr, dlg]);   // eslint-disable-line react-hooks/exhaustive-deps
  // pressed again, an answer is taken back
  const medButtons = (q: { med_id: string; eye: string }, stays: boolean) => MED_ANSWERS.filter(([a]) => a === "stays" ? stays : q.eye === "OU" || a === "all").map(([a, t]) =>
    <button key={a} aria-pressed={ans[q.med_id] === a}
      onClick={(e) => { if (e.detail < 2) setAns(({ [q.med_id]: was, ...rest }) => (was === a ? rest : { ...rest, [q.med_id]: a })); }}>{t}</button>);
  // Words chosen for scans in this window are saved first; when one of them cannot be saved, nothing is signed and `why` says so. The press is over as soon
  // as the window is closed or anything in it is pressed or typed: it was a signature under what stood there then.
  const press = useRef(0), waiting = useRef(false), signLatest = useRef(() => {}), [why, setWhy] = useState("");
  const signPressed = async () => {
    if (!chosenReads.n) { signNow(); return; }
    const now = ++press.current, still = () => press.current === now;
    waiting.current = true; setWhy("");
    const no = await chosenReads.save(still);
    if (!still()) return;
    waiting.current = false;
    if (no) setWhy(no); else signLatest.current();
  };
  // A list that came late brings buttons to where something else stood: a click or tap already on its way must not land on them.
  const shownAt = useRef(0), openFrom = useRef(0);
  useEffect(() => { if ((ml || mlErr) && performance.now() - shownAt.current > 300) openFrom.current = performance.now() + 700; }, [ml, mlErr]);
  const touched = (e: { type: string; detail?: unknown; target: EventTarget; stopPropagation: () => void; preventDefault: () => void }) => {
    if (e.type === "click" && e.detail && performance.now() < openFrom.current && !(e.target as Element).closest("[data-testid=sign-back]")) { e.stopPropagation(); e.preventDefault(); return; }
    if (waiting.current) { waiting.current = false; press.current++;
      setTimeout(() => setWhy("Not signed: something was changed after Sign was pressed. Press Sign again.")); }   // later: drawing the window again before the field has taken the letter would lose the letter
  };
  const sent = useRef(false), spaceOnSign = useRef(false);
  const setDlg = (v: boolean) => { press.current++; waiting.current = false; setWhy(""); openFrom.current = 0; if (v) { shownAt.current = performance.now(); sent.current = false; spaceOnSign.current = false; setDrugAsks(w.note ? drugsOpen(doneToday(w.note)) : []); setAnswered(false); setWords(false); setDue(v && w.note ? dueNow(w) : []); } setDlgState(v); };
  const r = w.readiness, submitting = w.sign.status === "submitting";
  // A drug or a follow-up answered here is being saved: Sign may be pressed meanwhile. doSign saves first and signs only what the server has reviewed (useEncounter).
  const savingAnswer = answered && w.checking && !submitting && ["modified", "saving"].includes(w.status) && r.blockers.every((b) => b.group === "state" || w.rows.some((x) => "review:" + x.id === b.id && x.state === "checking"));   // a confirmed item is "checking" during any save
  const canSign = (r.ready || savingAnswer) && !readsSaving();
  const wanted = useRef<{ id?: string; at: number; by: Event } | null>(null);
  signLatest.current = () => { if (dlg && canSign && (ml || mlErr)) signNow(); };
  // Ctrl+Enter (Cmd+Enter on a Mac) opens the sign summary, only when signing is possible (the same rule as the button).
  useEffect(() => {
    // Inside an open dialog (this one or another) it does nothing: Enter on the dialog's own Sign button is the confirmation.
    const on = (e: KeyboardEvent) => {
      if (e.key !== "Enter" || !(e.metaKey || e.ctrlKey) || e.altKey || e.isComposing) return;
      if (dialogOpen() || submitting || e.repeat) { e.preventDefault(); return; }
      if (w.open && r.ready) { e.preventDefault(); setDlg(true); void w.refreshChart(); }
      else if (w.open && r.blockers.length && r.blockers.every((b) => b.group === "state")) { e.preventDefault(); wanted.current = { id: w.enc?.encounter_id, at: Date.now(), by: e }; }
    };
    // Nothing is open but a save or check of a moment (it comes and goes with every answer): the press is kept for it and never lost. Anything else pressed meanwhile ends it.
    const other = (e: Event) => { if (e !== wanted.current?.by && !(e as KeyboardEvent).repeat && !["Control", "Meta"].includes((e as KeyboardEvent).key)) wanted.current = null; };
    window.addEventListener("keydown", on); window.addEventListener("keydown", other); window.addEventListener("pointerdown", other);
    return () => { window.removeEventListener("keydown", on); window.removeEventListener("keydown", other); window.removeEventListener("pointerdown", other); };
  }, [w.open, r.ready, r.blockers, submitting, w.note, w.enc?.encounter_id]);
  useEffect(() => {
    const p = wanted.current; if (!p || !r.ready) return;
    wanted.current = null; if (p.id === w.enc?.encounter_id && Date.now() - p.at < 4000 && !dialogOpen() && !submitting) { setDlg(true); void w.refreshChart(); }
  }, [r.ready]);
  // while a signature is on its way, navigation shortcuts wait (lib/keys.ts)
  useEffect(() => { setBusy(submitting); return () => setBusy(false); }, [submitting]);
  if (!w.enc) return null;
  const signed = !w.open, n = w.note;
  const work = r.blockers.filter((b) => b.group !== "state").length;
  const rows = n ? doneToday(n) : [], drugs = drugAsks.filter((i) => rows[i]);
  // The questions appear all at once, with the answer about the list: if they came one after the other, a press meant for a drug could stop a medication.
  const asks = !ml && !mlErr ? 0 : drugs.length + (ml ? ml.questions.length + (ml.unclear.length ? 1 : 0) + (ml.glasses ? 1 : 0) : 0);
  const left = drugs.filter((i) => !rows[i].drug).length + (ml ? ml.questions.filter((q) => !(q.med_id in ans)).length + (ml.unclear.length && !settled ? 1 : 0) + (ml.glasses && glassesOn === null ? 1 : 0) : 0);
  // The sentences that name a drug stand above its buttons: a drug may be named because it was stopped, or for the other eye.
  const quotes = (n?.drug_quotes ?? []).map((q) => q.text);
  // A drug pressed above is checked at once: what is wrong with it is said here, not only that something is (backend/app/drug_check.py).
  const warnings = w.rows.filter((x) => x.kind === "alert" && x.state === "open"), aboveToo = warnings.every((x) => drugs.some((i) => warnsOf(x.id, rows[i].drug)));
  const isDone = (d: Due) => d.ids.every((x) => w.fulfil?.has(x));
  const fu = (w.enc.context?.recalls ?? []).filter((x: any) => w.fulfil?.has(x.recall_id));
  const [one, rest] = r.headline.split(/(?<=to resolve before signing)(?=:)/);   // one row: which kinds they are is said by the dots beside it, and read aloud
  return (
    <div className={"actions" + (joined && w.open && !n && !mic ? " none" : "")} role="region" aria-label="Encounter actions" data-testid="actions">
      <div className="why2" aria-live="polite">
        {signed ? <b className="ok" data-testid="action-signed">Signed. This record is read-only.</b>
          : <>{w.provider && mic && <button className="mic" onClick={() => { const t = document.querySelector<HTMLButtonElement>("[data-testid=amb-pause],[data-testid=amb-resume],[data-testid=amb-start],[data-testid=dict-toggle]"); t?.scrollIntoView({ block: "center" }); t?.click(); }}
                aria-label="Start or stop dictation" title="Start or stop dictation" data-testid="dock-mic" />}
            {work > 0 && <span className="dots" aria-hidden="true">{r.blockers.filter((b) => b.group !== "state").slice(0, 6).map((b, i) => <i key={i} className={b.group === "review" ? KIND_DOT[w.rows.find((x) => "review:" + x.id === b.id)?.kind ?? ""] ?? "" : DOT[b.group] ?? "r"} />)}</span>}
            {!r.ready && <span className={work ? "warn" : ""} data-testid="blocked-reason">{one}{rest && <span className="sr">{rest}</span>}</span>}
            {r.ready && <span className="ok" data-testid="ready">Ready to sign.</span>}
            {work > 0 && <button className="link go" onClick={() => goToFirst(w)} data-testid="next-blocker">Go to first</button>}
            {n && <><span className="g" aria-hidden="true">·</span><span className="g codes" title="Codes on the claim">{[...claimCodes(n.billing), ...n.billing.icd10_codes.map((d) => d.code)].filter(Boolean).join(" · ")}{!r.blockers.some((b) => b.group === "billing") && " ✓"}</span></>}</>}
      </div>
      {/* one button at a time: while something is open, the way to it; then Sign */}
      {!signed && <>
        <button className={"primary" + (work > 0 && !submitting ? " later" : "")} disabled={!r.ready || submitting} onClick={() => { setDlg(true); void w.refreshChart(); }} onKeyDown={noRepeat} data-testid="review-sign" aria-describedby={r.ready ? undefined : "sign-why"}>{submitting ? "Signing…" : "Review & sign"}<span className="kbd" aria-hidden="true">{MAC ? "⌘↵" : "Ctrl ↵"}</span></button>
        {!r.ready && <span id="sign-why" className="sr">{r.headline}</span>}
      </>}
      {signed && w.next && <button className="primary" onClick={onOpenNext}>Open next patient</button>}
      {dlg && n && (
        <Modal label="Review and sign" onClose={() => setDlg(false)} testId="sign-dialog" narrow attrs={{ "data-encounter": w.enc.encounter_id, "data-patient": w.enc.patient_id }}>
          <div onClickCapture={touched} onInputCapture={touched}>
          <h2>Sign this note?</h2>
          <p className="muted small" style={{ marginTop: 2 }}>{w.enc.last_name}, {w.enc.first_name} · DOB {w.enc.dob} · visit {w.enc.date_of_service}</p>
          {(asks > 0 || (ml || mlErr) && due.length > 0) && <section className="asks" aria-label="Questions before signing" data-testid="sign-asks" data-tablast onKeyDown={noRepeat}>
            {drugs.length > 0 && quotes.length > 0 && <p className="heard" data-testid="drug-quotes">Said at this visit: {quotes.map((q, i) => <q key={i}>{q}</q>)}</p>}
            {drugs.map((i) => <DrugQuestion key={`d${i}`} row={rows[i]} quotes={n.drug_quotes} heard={n.drugs_heard} past={w.enc.context?.treatments} onDrug={(drug) => { setAnswered(true); w.upd((x) => setTreatment(x, i, { drug })); }} onDone={w.flush} />)}
            {ml?.questions.map((q) => <div key={q.med_id} className="ask" role="group" aria-label={`${q.label}: does it stay on the list?`} data-testid="med-question">
              <span className="q"><b>{q.label}</b> <span className="why">{q.why}</span></span>
              <span className="answers">{medButtons(q, true)}</span></div>)}
            {ml && ml.unclear.length > 0 && <div role="group" aria-label="Which medication does the plan stop?" data-testid="med-unclear" className="ask">
              <span className="q"><b>Which medication is meant?</b> <span className="why">{ml.unclear.map((x) => `“${x}”`).join(" ")}</span></span>
              {ml.others.map((q) => <div key={q.med_id} className="row"><span>{q.label}</span><span className="answers">{medButtons(q, false)}</span></div>)}
              <span className="answers"><button aria-pressed={settled} onClick={(e) => { if (e.detail < 2) setSettled(!settled); }}>{ml.others.some((q) => q.med_id in ans) ? "That is all it means" : "None on this list"}</button></span></div>}
            {ml?.glasses && <GlassesQuestion offer={ml.glasses} on={glassesOn} setOn={setGlassesOn} />}
            {due.map((d) => <div key={d.ids[0]} className="ask" role="group" aria-label={`Follow-up due: ${d.reason}`} data-testid="due-question">
              <span className="q"><b>Follow-up due: {d.reason}</b> <span className="why">{d.say}. Unless it was done today, the front desk books it.</span></span>
              <span className="answers"><button aria-pressed={isDone(d)} data-testid="due-done" onClick={(e) => { if (e.detail > 1) return; setAnswered(true); const g = new Set(w.fulfil ?? []), off = isDone(d); for (const x of d.ids) off ? g.delete(x) : g.add(x); w.setFulfil(g); w.flush(); }}>Done at this visit</button></span></div>)}
            {asks > 0 && <p className="muted small" data-testid="asks-left">{!left ? "All answered." : `${left === asks ? "No answer" : `${left} without an answer`}: staff will ask you later.`}</p>}
          </section>}
          {(ml || mlErr) && <ScanHint encounterId={w.enc.encounter_id} onGo={() => setDlg(false)} />}
          <dl className="signsum">
            {told.length > 0 && <><dt>{REMINDERS}</dt><dd data-testid="sum-reminders">{told.map((r) => <div key={r.item}><b>{r.text}</b></div>)}</dd></>}
            {([["Differs from the chart", "sum-facts", differs.filter((f) => f.kind !== "leaving")], [LEAVING, "sum-leaving", differs.filter((f) => f.kind === "leaving")]] as const).map(([title, id, all]) => all.length > 0 && <Fragment key={id}><dt>{title}</dt><dd data-testid={id}>{all.map((f) => <div key={f.id}><FactLine f={f} /></div>)}</dd></Fragment>)}
            <dt>Diagnoses</dt><dd data-testid="sum-dx">{n.billing.icd10_codes.length ? n.billing.icd10_codes.map((d) => <div key={d.code}><b className="code">{d.code}</b> {d.description} {d.eye && d.eye !== "NA" && <EyeB eye={d.eye} />}{w.fromHistory.includes(d.code) && <span className="warn small" data-testid="sum-dx-history"> · added by you from the problem list</span>}</div>) : <span className="bad">none</span>}</dd>
            {rows.length > (asks ? drugs.length : 0) && <><dt>Done today</dt><dd data-testid="sum-done">{rows.map((t, i) => !(asks && drugs.includes(i)) && <div key={i}>{t.name} {t.eye !== "NA" && <EyeB eye={t.eye} />} {t.drug && <b>{t.drug}</b>}</div>)}</dd></>}
            {(n.medications.length > 0 || mlErr || ml && ml.changes.length + ml.same.length + (ml.refills?.length ?? 0) + (ml.not_prescribed?.length ?? 0) + unasked(ml).length > 0) && <><dt>Medications</dt><dd data-testid="sum-meds">
              {!ml && n.medications.map((m, i) => <div key={i}>{m.name} {m.eye !== "NA" && <EyeB eye={m.eye} />} {m.sig}</div>)}
              {mlErr && <span className="warn">The medication list could not be checked. The prescriptions are added to it; staff will be asked about lines they may replace, about anything the plan stops and about what was said that the patient takes.</span>}
              {ml?.changes.map((c, i) => <div key={i}>{c.from ? <><s>{c.from}</s> → <b>{c.to}</b></> : <>New: <b>{c.to}</b></>}</div>)}
              {ml?.refills?.map((x) => <div key={x} data-testid="med-refill">Refill: <b>{x}</b></div>)}
              {ml && ml.same.length > 0 && <div className="muted" data-testid="med-same">Already on the list, nothing sent to the pharmacy: {ml.same.map((x, i) => <span key={i}>{i > 0 && "; "}{ml.questions.some((q) => q.label === x && ans[q.med_id] === "all") ? <s>{x}</s> : x}</span>)}</div>}
              {ml?.not_prescribed?.map((x, i, all) => <div key={i} data-testid="not-prescribed" data-tablast>In the plan, not prescribed: {all.some((y, j) => j !== i && y.words === x.words) && <b>{x.name} </b>}“{x.words}” <button className="link" onClick={() => { setDlg(false); onWrite(x); }} aria-label={`Write the prescription for ${x.name}: ${x.words}`}>Write it</button></div>)}
              {ml && unasked(ml).length > 0 && <div data-testid="meds-check">Said about what the patient takes, the list not changed; the technician is asked to check it: {[...new Set(unasked(ml).map((x) => `“${x.said}”`))].join(" ")}</div>}
            </dd></>}
            {n.orders.length > 0 && <><dt>Orders</dt><dd>{n.orders.map((o, i) => <div key={i}>{o.title} {o.eye && o.eye !== "NA" && <EyeB eye={o.eye} />}</div>)}</dd></>}
            <dt>Follow-up</dt><dd>{n.follow_up || <span className="muted">none set</span>}{ml?.cannotBe?.map((x) => <div key={x} className="warn" data-testid="sum-away">{x}</div>)}{fu.length > 0 && <div className="muted small">Completes: {fu.map((x: any) => x.reason || "follow-up").join(", ")}</div>}</dd>
            {!!ml?.letters?.length && <><dt>Letter</dt><dd data-testid="sum-letters" data-tablast>{ml.letters.map((l) => { const on = lettersOn.includes(l.key), who = `To ${l.label}${l.name && l.name !== l.label ? ` (${l.name})` : ""}`; return <div key={l.key}>{on ? who : <s>{who}</s>}{" "}
              <span className="muted small">· {on ? l.why === "new" ? "new referring doctor, the front desk prints it" : "the front desk prints it" : l.key === "other letter" ? <>this app writes to doctors only{l.said && <>: <q>{l.said}</q></>}</> : l.off && l.why === "dictation" ? "dictated, but not in this note" : l.off ? <>not written: <q>{l.said}</q></> : "will not be written"}</span>{" "}
              {l.key !== "other letter" && <button className="link" aria-label={`${on ? "Take off" : "Write"} the letter to ${l.label}`} onKeyDown={noRepeat} onClick={(e) => { if (e.detail < 2) setLettersOn(on ? lettersOn.filter((k) => k !== l.key) : [...lettersOn, l.key]); }}>{on ? "Take it off" : "Write it"}</button>}</div>; })}</dd></>}
            {!!ml?.papers?.length && <PaperRows papers={ml.papers} day={w.enc.date_of_service} on={papersOn} set={setPapersOn} />}
            {(n.findings.refraction_od || n.findings.refraction_os || ml?.glasses || mlErr && (w.enc.findings?.refraction_od || w.enc.findings?.refraction_os)) && <><dt>Refraction</dt><dd data-testid="sum-glasses" data-tablast>
              <RefractionCode billed={n.billing.diagnostics.some((d) => d.code === REFRACTION.code)} onBill={(add) => { setAnswered(true); w.upd((x) => ({ ...x, billing: { ...x.billing, diagnostics: [...x.billing.diagnostics.filter((d) => d.code !== REFRACTION.code), ...(add ? [REFRACTION] : [])] } })); w.flush(); }} />
              {mlErr && <div className="warn">The question about a glasses prescription could not be asked, so none is written. You can write one on the signed note.</div>}</dd></>}
            <dt>Codes</dt><dd data-testid="sum-codes"><b className="code">{claimCodes(n.billing).join(" · ")}</b></dd>
          </dl>
          <div className="again" data-tablast><button className="link" aria-expanded={words} onClick={() => setWords(!words)} data-testid="sum-words">{words ? "Hide" : "Show"} assessment and plan</button>
            {words && <><p><b>Assessment:</b> {n.findings.assessment_text}</p><p><b>Plan:</b> {n.findings.plan_text || "none"}</p></>}</div>
          {r.recheck.length > 0 && <p className="muted small">The server will re-check {r.recheck.length} earlier problem{r.recheck.length > 1 ? "s" : ""}.</p>}
          <div className="signfoot">
          <div className="othercharts"><OtherChart pid={w.enc.patient_id} rows={w.enc.context?.other_charts} mixed={w.enc.context?.mixed_up} short /></div>
          {!canSign && !submitting && !readsSaving() && <p className="warn" role="status" data-testid="dialog-blocked">{warnings.length > 0 ? <><b>Drug warning.</b> {warnings.map((x) => x.message).join(". ")}. {asks > 0 && aboveToo ? "Choose another drug above, or go back to the note to keep it." : "Go back to the note to decide."}</> : <>Cannot sign yet: {r.headline}</>}{w.status === "failed" && <> {w.syncError?.message} <button className="link" onClick={() => w.flush()}>Try again</button></>}</p>}
          {why && <p className="warn" role="alert" data-testid="not-signed">{why}</p>}
          {/* Sign comes first in the Tab order (Tab, then Enter); row-reverse keeps it on the right */}
          <div className="row signrow">
            <button className="primary" disabled={submitting || !canSign}
              onKeyDown={(e) => { if (e.key === " " && !e.repeat) spaceOnSign.current = true; if (e.key === "Enter" && (e.ctrlKey || e.metaKey || e.altKey)) e.preventDefault(); else noRepeat(e); }}
              onKeyUp={(e) => { if (e.key === " ") { if (!spaceOnSign.current) e.preventDefault(); spaceOnSign.current = false; } }}
              onBlur={() => { spaceOnSign.current = false; }}
              onClick={(e) => {
              if (e.detail > 1) return;   // never the 2nd click of a double click
              if (document.activeElement instanceof HTMLInputElement) document.activeElement.blur();   // a drug name still being typed counts (an iPad leaves the field focused at a tap)
              if (ml || mlErr) void signPressed(); else pressed.current = true;
            }} data-testid="confirm-sign" aria-disabled={!(ml || mlErr)}>{ml || mlErr ? chosenReads.n ? `Sign and save ${chosenReads.n} read${chosenReads.n > 1 ? "s" : ""}` : <>Sign {w.enc.first_name}&rsquo;s note</> : "Checking the chart…"}</button>
            <button onClick={() => setDlg(false)} onKeyDown={noRepeat} data-testid="sign-back">Back to note</button>
            <span className="muted small kbdhint" style={{ marginRight: "auto" }}>Tab to Sign, then Enter</span></div>
          </div>
          </div>
        </Modal>)}
    </div>
  );
}
