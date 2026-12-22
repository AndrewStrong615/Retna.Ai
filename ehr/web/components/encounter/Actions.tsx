"use client";
// Persistent action bar. It shows the ONE readiness answer (lib/encounter/readiness.ts) that the review panel shows too: what is unsaved,
// what is left before signing and how to get to it. "Ready to sign" appears only when nothing known blocks signing; the server still
// re-checks at Sign and its refusal is always shown. It never shows a save or a signature the server has not confirmed.
// The sign dialog summarizes the material content being signed: diagnoses, assessment, plan, orders, prescriptions, follow-up.
import { useEffect, useRef, useState } from "react";
import { Modal } from "./Modal";
import { dialogOpen, setBusy } from "@/lib/keys";
import { doneToday, NEEDS_DRUG } from "@/lib/encounter/treatments";
import { EyeB } from "./Header";
import { medList, type MedList } from "@/lib/encounter/adapter";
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
  if (w.status === "failed") return <b className="bad" data-testid="save-state" data-s="failed" role="alert">Not saved. {w.syncError?.message} {w.syncError?.retryable && <button onClick={w.retrySave} data-testid="retry-save">Retry now</button>}</b>;
  if (w.status === "conflict") return <b className="warn" data-testid="save-state" data-s="conflict">Not saved: a newer version exists</b>;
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
  return <button className="mini" disabled={w.mode !== "on" || !w.note || !!w.conflict || w.sign.status === "submitting" || !w.provider} onClick={() => w.saveAndExit()} data-testid="save-exit"
    title={w.mode === "on" ? "" : "The server cannot keep a draft yet. Sign, or leave and unsaved edits are lost (you will be asked)."}>{w.status === "saving" ? "Saving…" : "Save & exit"}</button>;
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
const noRepeat = (e: React.KeyboardEvent) => { if (e.repeat && (e.key === "Enter" || e.key === " ")) e.preventDefault(); };

export function ActionBar({ w, onOpenNext }: { w: E; onOpenNext: () => void }) {
  const [dlg, setDlgState] = useState(false);
  // The medication list after signing, asked of the server each time the dialog opens; the answers are the physician's, never filled in.
  const [ml, setMl] = useState<MedList | null>(null), [mlErr, setMlErr] = useState(false), [ans, setAns] = useState<Record<string, MedAnswer>>({}), [settled, setSettled] = useState(false);
  useEffect(() => {
    setMl(null); setMlErr(false); setAns({}); setSettled(false);
    if (!dlg || !w.note || !w.enc) return;
    let on = true;
    const slow = setTimeout(() => on && setMlErr(true), 5000);   // signing waits for the list, not for a server that does not answer
    medList(w.enc.encounter_id, w.note).then((x) => { if (on) { setMl(x); setMlErr(false); } }).catch(() => on && setMlErr(true)).finally(() => clearTimeout(slow));
    return () => { on = false; clearTimeout(slow); };
  }, [dlg]);   // eslint-disable-line react-hooks/exhaustive-deps
  const signNow = () => {
    if (sent.current) return;   // one signature per dialog
    // the visit in the address bar, on screen and in this dialog must be the same one, or nothing is signed
    if (new URLSearchParams(location.search).get("id") !== w.enc.encounter_id) { setDlg(false); w.setNotice("This window now shows another visit. Nothing was signed."); return; }
    sent.current = true; setDlg(false); w.doSign(ml ? { shown: ml.shown, unclear_settled: settled, answers: [...ml.questions, ...(ml.unclear.length ? ml.others : [])].filter((q) => q.med_id in ans).map((q) => {
      const a = ans[q.med_id]; return { med_id: q.med_id, stop: a !== "stays", eye: a === "OD" || a === "OS" ? a : null }; }) } : undefined);
  };
  // Sign pressed before the list was here: it signs if the list has nothing to show, else the physician sees it first and presses again.
  const pressed = useRef(false);
  useEffect(() => {
    if (dlg && ml && pressed.current && r.ready && !submitting && !(ml.changes.length + ml.questions.length + ml.same.length + ml.unclear.length)) signNow();
    pressed.current = false;
  }, [ml, mlErr, dlg]);   // eslint-disable-line react-hooks/exhaustive-deps
  // pressed again, an answer is taken back
  const medButtons = (q: { med_id: string; eye: string }, stays: boolean) => MED_ANSWERS.filter(([a]) => a === "stays" ? stays : q.eye === "OU" || a === "all").map(([a, t]) =>
    <button key={a} className="mini" aria-pressed={ans[q.med_id] === a} style={ans[q.med_id] === a ? { outline: "2px solid currentColor" } : undefined}
      onClick={() => setAns(({ [q.med_id]: was, ...rest }) => (was === a ? rest : { ...rest, [q.med_id]: a }))}>{ans[q.med_id] === a ? "✓ " : ""}{t}</button>);
  const sent = useRef(false), spaceOnSign = useRef(false);
  const setDlg = (v: boolean) => { if (v) { sent.current = false; spaceOnSign.current = false; } setDlgState(v); };
  const r = w.readiness, submitting = w.sign.status === "submitting";
  // Ctrl+Enter (Cmd+Enter on a Mac) opens the sign summary, only when signing is possible (the same rule as the button).
  useEffect(() => {
    // Inside an open dialog (this one or another) it does nothing: Enter on the dialog's own Sign button is the confirmation.
    const on = (e: KeyboardEvent) => {
      if (e.key !== "Enter" || !(e.metaKey || e.ctrlKey) || e.altKey || e.isComposing) return;
      if (dialogOpen() || submitting || e.repeat) { e.preventDefault(); return; }
      if (w.open && r.ready) { e.preventDefault(); setDlg(true); void w.refreshChart(); }
    };
    window.addEventListener("keydown", on); return () => window.removeEventListener("keydown", on);
  }, [w.open, r.ready, submitting]);
  // while a signature is on its way, navigation shortcuts wait (lib/keys.ts)
  useEffect(() => { setBusy(submitting); return () => setBusy(false); }, [submitting]);
  if (!w.enc) return null;
  const signed = !w.open, n = w.note;
  const work = r.blockers.filter((b) => b.group !== "state").length;
  const fu = (w.enc.context?.recalls ?? []).filter((x: any) => w.fulfil?.has(x.recall_id));
  return (
    <div className="actions" role="region" aria-label="Encounter actions" data-testid="actions">
      <div className="why2" aria-live="polite">
        {signed ? <b className="ok" data-testid="action-signed">Signed. This record is read-only.</b>
          : <>{w.provider && <button className="mic" onClick={() => { const t = document.querySelector<HTMLButtonElement>("[data-testid=amb-pause],[data-testid=amb-resume],[data-testid=amb-start],[data-testid=dict-toggle]"); t?.scrollIntoView({ block: "center" }); t?.click(); }}
                aria-label="Start or stop dictation" title="Start or stop dictation" data-testid="dock-mic" />}
            {work > 0 && <span className="dots" aria-hidden="true">{r.blockers.filter((b) => b.group !== "state").slice(0, 6).map((b, i) => <i key={i} className={b.group === "review" ? KIND_DOT[w.rows.find((x) => "review:" + x.id === b.id)?.kind ?? ""] ?? "" : DOT[b.group] ?? "r"} />)}</span>}
            {!r.ready && <span className={work ? "warn" : ""} data-testid="blocked-reason">{r.headline}</span>}
            {r.ready && <span className="ok" data-testid="ready">Ready to sign.</span>}
            {work > 0 && <button className="link" onClick={() => goToFirst(w)} data-testid="next-blocker">Go to first</button>}
            {n && <><span className="g" aria-hidden="true">·</span><span className="g codes" title="Visit code and diagnoses on the claim">{[n.billing.visit_code.code, ...n.billing.icd10_codes.map((d) => d.code)].filter(Boolean).join(" · ")}{!r.blockers.some((b) => b.group === "billing") && " ✓"}</span></>}</>}
      </div>
      {!signed && <>
        <button className="primary" disabled={!r.ready || submitting} onClick={() => { setDlg(true); void w.refreshChart(); }} onKeyDown={noRepeat} data-testid="review-sign" aria-describedby={r.ready ? undefined : "sign-why"}>{submitting ? "Signing…" : "Review & sign"}<span className="kbd" aria-hidden="true">{MAC ? "⌘↵" : "Ctrl ↵"}</span></button>
        {!r.ready && <span id="sign-why" className="sr">{r.headline}</span>}
      </>}
      {signed && w.next && <button className="primary" onClick={onOpenNext}>Open next patient</button>}
      {dlg && n && (
        <Modal label="Review and sign" onClose={() => setDlg(false)} testId="sign-dialog" narrow attrs={{ "data-encounter": w.enc.encounter_id, "data-patient": w.enc.patient_id }}>
          <h2>Sign this note?</h2>
          <p className="muted small" style={{ marginTop: 2 }}>{w.enc.last_name}, {w.enc.first_name} · DOB {w.enc.dob} · visit {w.enc.date_of_service}</p>
          <dl className="signsum">
            <dt>Diagnoses</dt><dd data-testid="sum-dx">{n.billing.icd10_codes.length ? n.billing.icd10_codes.map((d) => <div key={d.code}><b className="code">{d.code}</b> {d.description} {d.eye && d.eye !== "NA" && <EyeB eye={d.eye} />}{w.fromHistory.includes(d.code) && <span className="warn small" data-testid="sum-dx-history"> · added by you from the problem list</span>}</div>) : <span className="bad">none</span>}</dd>
            <dt>Assessment</dt><dd>{n.findings.assessment_text || <span className="bad">none</span>}</dd>
            {n.findings.plan_text && <><dt>Plan</dt><dd>{n.findings.plan_text}</dd></>}
            {n.medications.length > 0 && <><dt>Prescriptions</dt><dd>{n.medications.map((m, i) => <div key={i}>{m.name} {m.eye !== "NA" && <EyeB eye={m.eye} />} {m.sig}</div>)}</dd></>}
            {(mlErr || ml && ml.changes.length + ml.questions.length + ml.same.length + ml.unclear.length > 0) && <><dt>Medication list</dt><dd data-testid="sum-meds" data-tablast>
              {mlErr && <span className="warn">Could not be checked. The prescriptions are added to the list; staff will be asked about lines they may replace and about anything the plan stops.</span>}
              {ml?.changes.map((c, i) => <div key={i}>{c.from ? <><s>{c.from}</s> → <b>{c.to}</b></> : <>New: <b>{c.to}</b></>}</div>)}
              {ml && ml.same.length > 0 && <div className="muted small" data-testid="med-same">Goes on as it is on the list, nothing is sent to the pharmacy: {ml.same.join("; ")}</div>}
              {ml?.questions.map((q) => <div key={q.med_id} role="group" aria-label={`${q.label}: does it stay on the list?`} data-testid="med-question" style={{ marginTop: 4 }}>
                <b>{q.label}</b> is on the list. <span className="muted small">{q.why}</span>
                <div className="row">{medButtons(q, true)}{!(q.med_id in ans) && <span className="muted small">No answer: staff will ask you.</span>}</div></div>)}
              {ml && ml.unclear.length > 0 && <div role="group" aria-label="Which medication does the plan stop?" data-testid="med-unclear" style={{ marginTop: 6 }}>
                <b>Which medication is meant?</b> <span className="muted small">{ml.unclear.map((x) => `“${x}”`).join(" ")}</span>
                {ml.others.map((q) => <div key={q.med_id} className="row"><span>{q.label}</span>{medButtons(q, false)}</div>)}
                <div className="row"><button className="mini" aria-pressed={settled} style={settled ? { outline: "2px solid currentColor" } : undefined} onClick={() => setSettled(!settled)}>{settled ? "✓ " : ""}{ml.others.some((q) => q.med_id in ans) ? "That is all it means" : "None on this list"}</button>
                  {!settled && <span className="muted small">No answer: staff will ask you.</span>}</div></div>}
            </dd></>}
            {n.orders.length > 0 && <><dt>Orders</dt><dd>{n.orders.map((o, i) => <div key={i}>{o.title} {o.eye && o.eye !== "NA" && <EyeB eye={o.eye} />}</div>)}</dd></>}
            {doneToday(n).length > 0 && <><dt>Done today</dt><dd data-testid="sum-done">{doneToday(n).map((t, i) => <div key={i}>{t.name} {t.eye !== "NA" && <EyeB eye={t.eye} />} {t.drug ? <b>{t.drug}</b> : NEEDS_DRUG.includes(t.code) && <span className="warn">drug not said: a technician will be asked</span>}</div>)}</dd></>}
            <dt>Follow-up</dt><dd>{n.follow_up || <span className="muted">none set</span>}{fu.length > 0 && <div className="muted small">Completes: {fu.map((x: any) => x.reason || "follow-up").join(", ")}</div>}</dd>
            <dt>Visit code</dt><dd><b className="code">{n.billing.visit_code.code}</b>{n.billing.procedures.length > 0 && <> · {n.billing.procedures.map((p) => p.code + (p.modifiers.length ? "-" + p.modifiers.join("-") : "")).join(", ")}</>}</dd>
          </dl>
          <p className="muted small">{w.rows.filter((x) => x.state === "confirmed").length} flagged item(s) confirmed by you · {w.edits} correction{w.edits === 1 ? "" : "s"}.
            {r.recheck.length > 0 && ` The server will re-check ${r.recheck.length} earlier problem${r.recheck.length > 1 ? "s" : ""}.`} The server checks the note again; if anything is still open it will refuse and tell you.</p>
          {!r.ready && !submitting && <p className="warn" role="status" data-testid="dialog-blocked">Cannot sign yet: {r.headline}</p>}
          {/* Sign comes first in the Tab order (Tab, then Enter); row-reverse keeps it on the right */}
          <div className="row" style={{ justifyContent: "flex-start", flexDirection: "row-reverse" }}>
            <button className="primary" disabled={submitting || !r.ready}
              onKeyDown={(e) => { if (e.key === " " && !e.repeat) spaceOnSign.current = true; if (e.key === "Enter" && (e.ctrlKey || e.metaKey || e.altKey)) e.preventDefault(); else noRepeat(e); }}
              onKeyUp={(e) => { if (e.key === " ") { if (!spaceOnSign.current) e.preventDefault(); spaceOnSign.current = false; } }}
              onBlur={() => { spaceOnSign.current = false; }}
              onClick={(e) => {
              if (e.detail > 1) return;   // never the 2nd click of a double click
              if (ml || mlErr) signNow(); else pressed.current = true;
            }} data-testid="confirm-sign" aria-disabled={!(ml || mlErr)}>{ml || mlErr ? <>Sign {w.enc.first_name}&rsquo;s note</> : "Checking the medication list…"}</button>
            <button onClick={() => setDlg(false)} onKeyDown={noRepeat}>Back to note</button>
            <span className="muted small kbdhint" style={{ marginRight: "auto" }}>Tab to Sign, then Enter</span></div>
        </Modal>)}
    </div>
  );
}
