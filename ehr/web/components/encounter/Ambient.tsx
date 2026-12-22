"use client";
// Ambient (conversation) capture in the physician workspace (NEXT_PUBLIC_AMBIENT=1, on top of the workspace flag).
// Three pieces, all fed by lib/ambient/useAmbient.ts:
//  - AmbientPanel: consent, microphone status, pause / resume / stop, a one-line documentation progress, failures.
//  - IdentityBanner: a questioned patient identity, prominent, resolved only by the server's explicit physician action.
//  - ConversationEvidence: what the conversation said, discrepancies first, every fact with its quoted source.
// Text is short on purpose; targets are large (44 px on touch). Nothing here decides anything clinical.
import { useState } from "react";
import { Modal } from "./Modal";
import { mmss } from "@/lib/encounter/model";
import { SECTIONS, speakerWord, type ConsentBy, type ConsentMethod, type Fact, type IdentityHold, type SectionName } from "@/lib/ambient/contract";
import type { Ambient } from "@/lib/ambient/useAmbient";

const SIM = <span className="amb-sim" data-testid="amb-simulated" title="Made by a test or rule-based stand-in, not by AI and not from a real clinical service.">Simulated test data</span>;
const at = (ms: number | null | undefined) => (ms == null ? "" : mmss(Math.max(0, Math.floor(ms / 1000))));

export function AmbientPanel({ a, onDictate }: { a: Ambient; onDictate: () => void }) {
  const [other, setOther] = useState(false), [by, setBy] = useState<ConsentBy>("patient"), [method, setMethod] = useState<ConsentMethod>("verbal");
  const [end, setEnd] = useState<null | "discard" | "withdraw">(null);
  const p = a.phase;
  const live = p === "recording", paused = p === "paused";
  const status = { recording: `Recording ${mmss(a.secs)}`, paused: "Paused · microphone off", opening: "Opening the microphone…", pausing: "Pausing…", stopping: "Stopping…", finalizing: "Making the draft…",
    stopped: "Recording stopped", idle: "Not recording", interrupted: "Recording interrupted", elsewhere: "Recording in another window", discarded: "Recording discarded", withdrawn: "Consent withdrawn", checking: "", off: "" }[p];
  const toCheck = a.issues.filter((i) => i.blocking).length + a.openHolds.length;
  return (
    <section className={"sec amb amb-" + p} aria-label="Conversation recording" data-testid="ambient" data-phase={p}>
      <div className="amb-head">
        <span className="amb-status" role="status" aria-live="polite" data-testid="amb-status">
          <span className={"amb-dot" + (live ? " live" : paused ? " paused" : "")} aria-hidden="true" />
          {status}
        </span>
        {(live || paused) && <span className={"amb-mic" + (live ? " on" : "")} data-testid="amb-mic" aria-label={live ? "Microphone on" : "Microphone off"}>
          <span className="amb-level" style={{ ["--lvl" as any]: live ? a.level : 0 }} aria-hidden="true" />{live ? "Mic on" : "Mic off"}</span>}
        {a.simulated && SIM}
      </div>

      {p === "idle" && <div className="amb-consent" data-testid="amb-consent">
        <p className="amb-lead">Ask the patient before recording.</p>
        <p className="muted small">Audio stays on this device. Only the transcript text is sent.</p>
        {!other ? <>
          <button className="primary big" onClick={() => a.begin({ given_by: "patient", method: "verbal" })} data-testid="amb-start">Patient agreed · Record</button>
          <button className="link" onClick={() => setOther(true)} data-testid="amb-other-consent">Someone else consented, or written consent</button>
        </> : <div className="amb-other">
          <div role="radiogroup" aria-label="Who consented" className="seg">{(["patient", "guardian", "representative"] as ConsentBy[]).map((x) => <button key={x} role="radio" aria-checked={by === x} className={by === x ? "on" : ""} onClick={() => setBy(x)}>{x[0].toUpperCase() + x.slice(1)}</button>)}</div>
          <div role="radiogroup" aria-label="How" className="seg">{(["verbal", "written", "electronic"] as ConsentMethod[]).map((x) => <button key={x} role="radio" aria-checked={method === x} className={method === x ? "on" : ""} onClick={() => setMethod(x)}>{x[0].toUpperCase() + x.slice(1)}</button>)}</div>
          <button className="primary big" onClick={() => a.begin({ given_by: by, method })} data-testid="amb-start-other">{by[0].toUpperCase() + by.slice(1)} agreed ({method}) · Record</button>
          <button className="link" onClick={() => setOther(false)}>Back</button>
        </div>}
      </div>}

      {(live || paused || p === "pausing") && <>
        {a.kind === "http" && <div role="radiogroup" aria-label="Who is speaking now" className="seg small-seg" data-testid="amb-speaker">
          <span className="muted small">Speaking:</span>
          {([["physician", "Me"], ["patient", "Patient"], ["interpreter", "Interpreter"], ["unknown", "Not labelled"]] as const).map(([v, t]) => <button key={v} role="radio" aria-checked={a.speaker === v} className={a.speaker === v ? "on" : ""} onClick={() => a.setSpeaker(v)}>{t}</button>)}
        </div>}
        <p className="amb-progress muted small" data-testid="amb-progress" aria-live="off">
          {a.draft ? <>Documenting · {a.factCount} fact{a.factCount === 1 ? "" : "s"}{toCheck ? <> · <b className="warn">{toCheck} to check</b></> : ""}</> : "Listening…"}
          {a.offline && <> · <b className="warn" data-testid="amb-offline">Offline: {a.unsent} waiting, sent when back online</b></>}
        </p>
        <div className="amb-ctl">
          {live ? <button className="big" onClick={a.pause} data-testid="amb-pause">Pause</button> : <button className="big" onClick={a.resume} disabled={p === "pausing"} data-testid="amb-resume">Resume</button>}
          <button className="primary big" onClick={a.stop} disabled={p === "pausing"} data-testid="amb-stop">Stop · make draft</button>
        </div>
      </>}

      {(p === "opening" || p === "stopping" || p === "finalizing") && <p className="muted small" data-testid="amb-busy">{p === "finalizing" ? "Turning the conversation into a draft note…" : "One moment…"}</p>}

      {p === "interrupted" && <div data-testid="amb-interrupted">
        <p className="small">This visit's recording was interrupted (the page was reloaded or closed). Anything said since then was not recorded.</p>
        <div className="amb-ctl"><button className="big" onClick={a.resume} data-testid="amb-resume">Resume recording</button><button className="primary big" onClick={a.stop} data-testid="amb-stop">Stop · make draft</button></div>
      </div>}

      {p === "elsewhere" && <p className="small" data-testid="amb-elsewhere">Another window of this visit is recording. This window shows the result when it stops.</p>}

      {p === "stopped" && <div data-testid="amb-stopped">
        {a.confirmReplace ? <div className="banner2 warn" role="alertdialog" aria-label="Make a new draft?" data-testid="amb-confirm-replace">
          <span>A new draft from the conversation replaces this note's draft. <b>Values you typed are kept;</b> confirmations must be made again.</span>
          <button className="primary" onClick={() => a.finalize(true)} data-testid="amb-replace">Make new draft</button><button onClick={() => a.setConfirmReplace(false)}>Keep my note</button></div>
        : a.fromThis && !a.changedSince ? <p className="small ok" data-testid="amb-drafted">Draft made from the conversation.</p>
        : <button className="primary big" onClick={() => a.finalize()} data-testid="amb-finalize">{a.changedSince ? "Update draft" : "Make draft"}</button>}
      </div>}

      {(p === "discarded" || p === "withdrawn") && <p className="small" data-testid="amb-ended">{p === "withdrawn" ? "The patient withdrew consent. " : ""}The recording and its transcript were erased{p === "withdrawn" ? "" : " from the server"}.</p>}

      {a.failure && <div className="banner2 bad" role="alert" data-testid="amb-failure" data-kind={a.failure.kind}><span>{a.failure.message}</span>
        {a.failure.action && <button className="primary" onClick={a.retry} data-testid="amb-retry">{{ retry_mic: "Try again", retry_send: "Retry", sign_in: "Sign in", retry_finalize: "Try again", reload: "Load saved version", resume: "Resume" }[a.failure.action]}</button>}
        <button onClick={a.dismiss} aria-label="Dismiss">✕</button></div>}

      <div className="amb-foot">
        {(p === "idle" || p === "discarded" || p === "withdrawn" || p === "stopped") && <button className="link" onClick={onDictate} data-testid="amb-dictate">Dictate or type instead</button>}
        {(p === "discarded" || p === "withdrawn") && <button className="link" onClick={() => location.reload()}>Record again</button>}
        {(live || paused || p === "stopped" || p === "interrupted") && <>
          <button className="link danger" onClick={() => setEnd("discard")} data-testid="amb-discard">Discard recording</button>
          <button className="link danger" onClick={() => setEnd("withdraw")} data-testid="amb-withdraw">Patient withdrew consent</button></>}
      </div>
      {end && <Modal label={end === "discard" ? "Discard the recording?" : "Record withdrawal of consent?"} onClose={() => setEnd(null)} testId="amb-end-dialog" narrow>
        <h2>{end === "discard" ? "Discard the recording?" : "Patient withdrew consent?"}</h2>
        <p className="small">The transcript is erased at once{a.fromThis ? ", and the draft made from it is erased too (it can no longer be signed)" : ""}. This cannot be undone.</p>
        <div className="row" style={{ flexDirection: "row-reverse", justifyContent: "flex-start", gap: 8 }}>
          <button className="rec" onClick={() => { const e = end; setEnd(null); e === "discard" ? a.discard() : a.withdraw(); }} data-testid="amb-end-confirm">{end === "discard" ? "Discard" : "Record withdrawal"}</button>
          <button onClick={() => setEnd(null)} data-autofocus>Cancel</button></div>
      </Modal>}
    </section>
  );
}

// ---- identity -------------------------------------------------------------------------------------------------------------------------
const REASONS = ["Checked name and date of birth with the patient", "Checked the patient's ID or wristband", "Confirmed with the technician who roomed the patient"];
export function IdentityBanner({ a, enc }: { a: Ambient; enc: any }) {
  const [ask, setAsk] = useState<null | { hold: IdentityHold; action: "confirm_right_patient" | "confirm_wrong_patient" }>(null);
  const [attest, setAttest] = useState(false), [reason, setReason] = useState(REASONS[0]), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const shown = a.holds.filter((h) => h.status !== "resolved");
  if (!shown.length) return null;
  const close = () => { setAsk(null); setAttest(false); setErr(""); };
  const send = async () => { if (!ask || !attest || busy) return; setBusy(true); const r = await a.resolveIdentity(ask.hold, ask.action, reason); setBusy(false); if (r.ok) close(); else setErr(r.message); };
  return (
    <section className="amb-identity" role="alert" aria-labelledby="idh-title" data-testid="identity-banner">
      <h2 id="idh-title">{shown.some((h) => h.status === "wrong_patient_confirmed") ? "Wrong patient confirmed: do not sign" : "Patient identity questioned · signing blocked"}</h2>
      <p className="small">Chart: <b>{enc.last_name}, {enc.first_name}</b> · DOB {enc.dob}</p>
      {shown.map((h) => <div key={h.id} className="idh" data-testid="identity-hold" data-status={h.status}>
        <p className="quote">“{h.warning_quote}”</p>
        {h.spoken_evidence.length > 0 && <p className="small muted" data-testid="identity-spoken">Said later (does not resolve it): {h.spoken_evidence.map((s) => `“${s}”`).join(" ")}</p>}
        {h.status === "open" ? <div className="amb-ctl">
          <button className="big" onClick={() => setAsk({ hold: h, action: "confirm_right_patient" })} data-testid="identity-right">This is the right patient…</button>
          <button className="big danger-outline" onClick={() => setAsk({ hold: h, action: "confirm_wrong_patient" })} data-testid="identity-wrong">Wrong patient…</button>
        </div> : <div className="amb-ctl"><span className="small">You confirmed this conversation is about another patient. Nothing from it can be signed in this chart.</span>
          <button className="rec big" onClick={a.discard} data-testid="identity-discard">Discard recording</button></div>}
      </div>)}
      {ask && <Modal label={ask.action === "confirm_right_patient" ? "Confirm the right patient" : "Confirm wrong patient"} onClose={close} testId="identity-dialog" narrow>
        <h2>{ask.action === "confirm_right_patient" ? "Confirm this is the right patient" : "Confirm this is the WRONG patient"}</h2>
        <p className="small">Chart: <b>{enc.last_name}, {enc.first_name}</b> · DOB {enc.dob} · MRN {enc.mrn ?? enc.patient_id?.slice(0, 8)}</p>
        <p className="small muted">{ask.action === "confirm_wrong_patient" ? "This is final. The conversation cannot be used in this chart." : "Spoken words never settle this. Check against the chart yourself."}</p>
        <fieldset className="amb-reasons"><legend className="small">How you checked</legend>
          {REASONS.map((r) => <label key={r} className="amb-radio"><input type="radio" name="idr" checked={reason === r} onChange={() => setReason(r)} /> {r}</label>)}</fieldset>
        <label className="amb-attest"><input type="checkbox" checked={attest} onChange={(e) => setAttest(e.target.checked)} data-testid="identity-attest" /> I checked this patient's identity against the chart.</label>
        {err && <p className="bad small" role="alert" data-testid="identity-error">{err}</p>}
        <div className="row" style={{ flexDirection: "row-reverse", justifyContent: "flex-start", gap: 8 }}>
          <button className={ask.action === "confirm_wrong_patient" ? "rec" : "primary"} disabled={!attest || busy} onClick={send} data-testid="identity-confirm">{busy ? "Recording…" : ask.action === "confirm_right_patient" ? "Confirm right patient" : "Confirm wrong patient"}</button>
          <button onClick={close} data-autofocus>Cancel</button></div>
      </Modal>}
    </section>
  );
}

// ---- evidence -------------------------------------------------------------------------------------------------------------------------
const SECTION_WORDS: Partial<Record<SectionName, string>> = { chief_complaint: "Reason for visit", history_of_present_illness: "History", ocular_history: "Eye history", medical_history: "Medical history",
  pertinent_positives: "Symptoms", pertinent_negatives: "Denied", medications: "Medications", allergies: "Allergies", examination: "Exam", measurements: "Measurements", imaging_interpretation: "Imaging",
  assessment: "Assessment", plan: "Plan", proposed_orders: "Orders", proposed_prescriptions: "Prescriptions", follow_up: "Follow-up", patient_instructions: "Instructions" };
const SOURCE: Record<string, string> = { physician_statement: "You", patient_reported: "Patient", technician_reported: "Technician", nurse_reported: "Nurse", family_reported: "Family", interpreter_reported: "Interpreter", other_reported: "Other", unattributed: "Not labelled" };

function Quote({ f }: { f: Fact }) {
  return <li className={"amb-fact" + (f.status !== "active" ? " off" : "")} data-testid="amb-fact" data-status={f.status}>
    <details><summary><span>{f.text}</span>{f.eye && <span className={"eye " + f.eye.toLowerCase()}>{f.eye}</span>}<span className="amb-src">{SOURCE[f.source] ?? f.source}</span>
      {f.status !== "active" && <span className="warn small"> · {f.status}</span>}{f.certainty === "uncertain" && <span className="warn small"> · unsure</span>}</summary>
      {f.evidence.map((e, i) => <blockquote key={i} data-testid="amb-quote">“{e.quote}” <cite>{speakerWord(e.speaker)} · {at(e.start_ms)}</cite></blockquote>)}
    </details></li>;
}

export function ConversationEvidence({ a }: { a: Ambient }) {
  const d = a.draft;
  if (!d) return null;
  const byId = new Map(d.facts.map((f) => [f.id, f]));
  const others = (d.sections.reported_for_confirmation ?? []).map((id) => byId.get(id)).filter(Boolean) as Fact[];
  const blocking = a.issues.filter((i) => i.blocking), soft = a.issues.filter((i) => !i.blocking);
  return (
    <section className="sec amb-evidence" aria-labelledby="amb-ev-h" data-testid="amb-evidence">
      <div className="sechead"><h2 id="amb-ev-h">From the conversation</h2>{d.processing.simulated && SIM}</div>
      {blocking.length > 0 && <><h3>Check first</h3><ul className="amb-issues">{blocking.map((i) => <li key={i.id} className="need" data-testid="amb-issue" data-kind={i.kind}>
        <b>{{ contradiction: "Mismatch", laterality: "Check eye", uncertain: "Unclear", unsupported_fact: "Not supported", transcript_revision: "Transcript changed", physician_entered_kept: "Your entry kept", attribution: "Who said it?" }[i.kind as string] ?? "Check"}</b> {i.message}
        {(i.evidence ?? []).slice(0, 2).map((e, k) => <blockquote key={k}>“{e.quote}” <cite>{speakerWord(e.speaker)} · {at(e.start_ms)}</cite></blockquote>)}</li>)}</ul></>}
      {others.length > 0 && <><h3>Said by others · not in the note unless you say it</h3><ul className="amb-facts">{others.map((f) => <Quote key={f.id} f={f} />)}</ul></>}
      {soft.length > 0 && <details className="amb-soft"><summary className="small">{soft.length} note{soft.length > 1 ? "s" : ""} for you</summary><ul className="amb-issues">{soft.map((i) => <li key={i.id} data-testid="amb-issue" data-kind={i.kind}>{i.message}</li>)}</ul></details>}
      <details className="amb-all" data-testid="amb-sources"><summary className="small">Sources for every fact ({d.facts.length})</summary>
        {SECTIONS.filter((s) => s !== "reported_for_confirmation" && (d.sections[s]?.length ?? 0) > 0).map((s) => <div key={s}><h3>{SECTION_WORDS[s] ?? s}</h3>
          <ul className="amb-facts">{d.sections[s]!.map((id) => byId.get(id)).filter(Boolean).map((f) => <Quote key={f!.id} f={f!} />)}</ul></div>)}
      </details>
    </section>
  );
}
