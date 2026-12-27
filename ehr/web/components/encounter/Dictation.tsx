"use client";
// Documentation input: the existing on-device dictation (Whisper in a worker; audio never leaves the device) and the path to the
// draft. Large while there is no draft (it is the next step); once a draft exists the transcript shrinks to two lines and grows
// when focused, so the draft, not the dictation, has the space. Manual typing always works. A state is named only while something
// is happening or went wrong; the elements keep their places in the page, so the text box is never rebuilt under the physician.
import { useEffect, useRef, useState } from "react";
import { ReadyDictations } from "@/components/Demo";
import { Heard, SpeechLoading } from "@/components/Heard";
import { DEMO } from "@/lib/api";
import { mmss } from "@/lib/encounter/model";
import { Differs, Svg, MIC, STOP, type Helper } from "./Assistant";
import { WordsKept } from "./WordsKept";
import { chartOf } from "@/lib/speech/open";
import type { useEncounter } from "@/lib/encounter/useEncounter";
import type { useDictation } from "@/lib/useDictation";

type E = ReturnType<typeof useEncounter>;
export type Dict = ReturnType<typeof useDictation>;
export type Phase = "ready" | "loading" | "recording" | "paused" | "finalizing" | "processing" | "failed" | "draft" | "review";

export function phaseOf(w: E, dict: Dict): Phase {
  if (w.gen.status === "processing") return "processing";
  if (w.gen.status === "failed") return "failed";
  if (dict.status === "loading") return "loading";
  if (dict.status === "listening") return "recording";
  if (dict.pending) return "finalizing";   // stopped, the last words are still being written down
  if (w.note) return w.openCount ? "review" : "draft";
  return w.transcript.trim() ? "paused" : "ready";
}
export const PHASE_TEXT: Record<Phase, string> = { ready: "Ready", loading: "Loading speech", recording: "Recording", paused: "Paused", finalizing: "Writing down your last words", processing: "Processing",
  failed: "Failed", draft: "Draft ready", review: "Awaiting review" };
const TELL: Phase[] = ["loading", "recording", "finalizing", "processing", "failed"];   // the others are plain from the buttons

/** The one microphone button. Beside the assistant it stands in the assistant's line (Assistant.tsx), otherwise in the dictation card. */
export function MicButton({ w, dict, phase, onStop, onStart, secs, first, plain }: { w: E; dict: Dict; phase: Phase; onStop: () => void; onStart: () => void; secs?: number; first?: string; plain?: boolean }) {
  const listening = dict.status === "listening", live = listening || dict.status === "loading", words = !!w.transcript.trim(), inLine = secs !== undefined;
  return <button type="button" className={(listening ? "rec" : w.note || words && !inLine || plain ? "" : "primary") + (inLine ? " micb" : "")} onClick={live ? onStop : onStart} disabled={phase === "processing" || w.sign.status === "submitting"} data-testid="dict-toggle">
    {inLine && !plain && <Svg d={live ? STOP : MIC} />}{live ? "Stop" : first ?? (inLine ? w.note ? "Add more" : words ? "Go on" : "Start" : w.note ? "Dictate more" : words ? "Resume dictation" : "Start dictation")}{inLine && listening && <span className="secs">{mmss(secs)}</span>}</button>;
}

/** `panel`: it is a part of the assistant (one microphone, one place): no button and no heading of its own, and what the chart says otherwise stands below the assistant's line. */
export function Dictation({ w, dict, phase, onStop, onStart, onFinish, onAdd, onSkip, recSecs, helper, panel }: { w: E; dict: Dict; phase: Phase; onStop: () => void; onStart: () => void; onFinish: () => void; /** the new words into the note as it stands: nothing in it changes */ onAdd?: () => void; onSkip?: () => void; recSecs: number; helper: Helper; panel?: boolean }) {
  const [confirm, setConfirm] = useState(false);
  const busy = phase === "processing", signing = w.sign.status === "submitting";   // what is said or typed during a signature would be in no note
  const listening = dict.status === "listening", loading = dict.status === "loading", live = listening || loading;   // the microphone is on while the model loads
  const compact = !!w.note && !listening && !busy && w.gen.status !== "failed";
  const box = useRef<HTMLTextAreaElement>(null);
  // in the assistant's panel the box keeps its height, so that nothing under it moves while somebody speaks: it shows the newest words
  useEffect(() => { const b = box.current; if (panel && live && b?.value && b !== document.activeElement) b.scrollTop = b.scrollHeight; }, [panel, live, w.transcript]);
  useEffect(() => { if (compact && box.current && box.current !== document.activeElement) box.current.scrollTop = 0; }, [compact]);   // its two lines show how it begins
  useEffect(() => dict.tell(chartOf(w.enc?.context)), [w.enc?.context]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!w.open || !w.provider) return null;
  // Words that are in no note yet and still need a decision (a passage without words, a name that may be a drug): first answered, then the note is made.
  const from = w.note && w.transcript.startsWith(w.made) ? w.made.length : 0, unclear = !w.fromRecording && dict.asks(w.transcript, from).length > 0;
  const run = () => { if (unclear && !dict.pending) { setConfirm(false); return; } if (w.note && w.corrections > 0 && !confirm) { setConfirm(true); return; } setConfirm(false); if (dict.pending) onFinish(); else w.structure(); };
  // Making the note anew replaces it, so once there is a note its button waits until somebody has gone to the dictated words (new words are added in the review instead).
  // From then on the box also keeps its larger size: if it shrank when the cursor left it, everything below would jump away under the press that made it leave.
  const [at, setAt] = useState<string | null>(null), anew = !w.note || at === w.made || confirm || busy || !w.transcript.startsWith(w.made), went = () => setAt(w.made);
  const lost = !!w.gen.unknown, safe = !!onAdd && w.canAdd && w.saidMore && !w.correcting, changed = w.changes.slice(0, 6).join("; ") + (w.changes.length > 6 ? `; and ${w.changes.length - 6} more` : "") || "something";
  const words = w.transcript.trim() ? w.transcript.trim().split(/\s+/).length : 0;
  const state = <span className={"rec-state" + (TELL.includes(phase) ? "" : " sr")} role="status" aria-live="polite"><span className={"dot" + (phase === "recording" ? " live" : "")} /> <span data-testid="phase">{PHASE_TEXT[phase]}</span>{phase === "recording" && !panel && ` ${mmss(recSecs)}`}</span>;
  const make = !w.fromRecording && anew && (words > 0 || listening || w.note) && <button className={w.note ? "" : "primary"} onClick={run} disabled={!words || busy || signing || !!onSkip || unclear} title={unclear ? "First answer the questions under the text" : undefined} data-testid="structure">
    {busy ? "Making the note…" : w.note ? "Make the note again" : "Make the note"}</button>;
  return (
    <section className={"dict" + (compact ? " compact" : "") + (panel ? " joined" : "") + (at === w.made ? " went" : "") + (panel && !live && !words && !dict.pending ? " slim" : "")} aria-label="Dictation" data-testid="dictation" data-phase={phase}>
      {!panel && <><div className="dhead">
        <h2>{compact ? "Dictated" : "Dictate"}{compact && <span className="muted"> · {words} words</span>}</h2>{state}
      </div>
      <div className="dctl"><MicButton w={w} dict={dict} phase={phase} onStop={onStop} onStart={onStart} />{make}</div></>}
      {confirm && <div className="banner2 warn" role="alertdialog" aria-label="Make the note again?"><span data-testid="your-changes">{w.stay ? <>You changed: <b>{changed}</b>. A new note keeps {w.corrections > 1 ? "these" : "this"}, and asks you where the new words say something else. What you confirmed is asked again.</>
          : <>This makes a new draft and <b>replaces what you changed: {changed}</b>. Confirmations are cleared too.</>}</span>
        {safe && <button className="primary" onClick={() => { setConfirm(false); onAdd?.(); }} disabled={unclear && !dict.pending} data-testid="confirm-add">Add to the note</button>}
        <button className={safe ? "" : "primary"} onClick={run} disabled={unclear && !dict.pending} data-testid="confirm-restructure">Make the note again</button><button onClick={() => setConfirm(false)}>Keep this note</button></div>}
      {w.gen.status === "failed" && <div className="banner2 bad" role="alert" data-testid="gen-failed"><span><b>{lost ? "The note has not come back." : "The draft could not be made."}</b> {w.gen.error} Your dictation is kept{lost ? "" : "; nothing was saved"}.</span>
        {w.gen.retryable !== false && <button className="primary" onClick={run} disabled={unclear}>Try again</button>}</div>}
      {w.fromRecording && <p className="muted small" data-testid="from-recording">This note was made from the conversation. Correct it and add to it in the note itself; what you dictate now is kept here until it is in the note.</p>}
      {onSkip && <p className="small">Waiting for your last words. <button className="link" onClick={onSkip} data-testid="no-wait">Keep this note for now</button></p>}
      {dict.status === "error" && <p className="bad" role="alert">Dictation stopped: {dict.error || "microphone not available"}. Start again, or type below.</p>}
      {!panel && <SpeechLoading dict={dict} />}
      <label htmlFor="tx" className="sr">Dictation text</label>
      <div className={panel ? "wordrow" : undefined}><textarea id="tx" ref={box} className="tx" value={w.transcript} readOnly={w.fromRecording || busy} disabled={signing} onFocus={went} onChange={(e) => { went(); w.setText(e.target.value); }}
        placeholder={panel ? !live ? "Your words appear here, or type." : helper.mode === "off" ? "What you say is written here." : "What you say is written here. A question like “What was her last pressure?” is answered instead." : "Speak or type, for example: Lids OU normal. Lens OS 2+ NS. Macula OD drusen. Assessment: cataract OS. Plan: continue latanoprost OU qHS, return 6 months."} />
        {panel && <div className="wside">{state}{make}</div>}</div>
      {panel && <SpeechLoading dict={dict} />}
      <WordsKept words={w.words} off={busy || signing} />
      {DEMO && !w.note && !words && !live && <ReadyDictations onPick={w.setText} patient={w.enc?.patient_id} />}
      {dict.noisy && <p className="bad" role="status">Only noise is heard, no voice. If you are speaking, come closer to the microphone.</p>}
      {dict.silent && <p role="status" data-testid="speech-silent">Nothing heard yet. If you are speaking, check that the microphone is not muted and that the browser uses the right one.</p>}
      {(dict.partial || (panel && live && !dict.fetching)) && <p className="partial" aria-live="off">{dict.partial}</p>}
      {!w.fromRecording && <Heard dict={dict} text={w.transcript} from={from} note={w.note} setText={w.setText} box={() => box.current} off={busy || signing} />}
      {!panel && helper.can && !w.fromRecording && <Differs a={helper} exam={w.enc?.context?.last_exam?.on} />}
      {!compact && !(panel && helper.mode !== "off") && <p className="muted small">Audio stays on this device. Names and dates are removed before the note is made.</p>}
    </section>
  );
}
