"use client";
// What the assistant was told to do (lib/assistant/doing.ts), one line each, in the words of what the press files (backend/app/told.py). Nothing happens without the press. With a note its
// row goes into it at once (words for the next visit are kept on the patient); before one the sentence waits in the dictated text. What the server is not sure of is read like a dictated sentence. A dictated one asks only for its eye.
import { EYES, type Side } from "@/lib/assistant/doing";
import { plain } from "@/lib/assistant/next";
import type { Helper } from "./Assistant";

export function Ready({ a, made, off, add }: { a: Helper; made: boolean; off: boolean; add: () => void }) {
  if (!a.prepared.length) return null;
  const press = (id: number, eye?: Side) => (e: React.MouseEvent) => { if (e.detail < 2) void a.accept(id, eye).then((said) => said && add()); };      // the second click of a double click must not press the next line
  return <ul className="asst facts" aria-label="Ready to add" aria-live="polite">{a.prepared.map((d) => <li key={d.id} data-testid="ready">
    <span className="say"><b data-testid="ready-files">{d.files ?? d.say}</b>{d.eye === "ask" && " Which eye?"}{d.next && d.typed && !plain(d.next) && <span className="src"> Only kept: nothing of it is ordered or noted today.</span>}{d.tip && <span className="src"> {d.tip}</span>}</span>
    <span className="acts">{d.eye === "ask" ? (Object.keys(EYES) as Side[]).map((eye) => <button key={eye} className="mini" onClick={press(d.id, eye)} disabled={off || d.busy} aria-label={EYES[eye]}>{{ OD: "Right", OS: "Left", OU: "Both" }[eye]}</button>)
      : <button className="mini" onClick={press(d.id)} disabled={off || d.busy} data-testid="ready-add">{d.next ? "Keep for the next visit" : made ? "Add to the note" : "Add to your words"}</button>}
      {d.typed && d.drug && d.eye === "ask" && <button className="mini" onClick={press(d.id)} disabled={off || d.busy}>No eye</button>}
      <button className="mini" onClick={(e) => { if (e.detail < 2) void a.putAway(d.id); }} disabled={d.busy} data-testid="ready-away">{d.next ? "Don’t keep" : d.typed ? "Don’t add" : "No eye"}</button></span></li>)}</ul>;
}
