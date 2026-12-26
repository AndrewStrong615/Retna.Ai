"use client";
// What the assistant was told to do (lib/assistant/doing.ts), one line each. Nothing happens without the press, and the press only writes the sentence: into the dictated text,
// or, with a note, into the note the way of "Add to the note", so every check of a dictated sentence follows. A dictated one stands in the text already and asks only for its eye.
import { EYES, type Side } from "@/lib/assistant/doing";
import type { Helper } from "./Assistant";

export function Ready({ a, made, off, add }: { a: Helper; made: boolean; off: boolean; add: () => void }) {
  if (!a.prepared.length) return null;
  const press = (id: number, eye?: Side) => (e: React.MouseEvent) => { if (e.detail < 2 && a.accept(id, eye)) add(); };      // the second click of a double click must not press the next line
  return <ul className="asst facts" aria-label="Ready to add" aria-live="polite">{a.prepared.map((d) => <li key={d.id} data-testid="ready">
    <span className="say"><b>{d.say}</b>{d.eye === "ask" && " Which eye?"}</span>
    <span className="acts">{d.eye === "ask" ? (Object.keys(EYES) as Side[]).map((eye) => <button key={eye} className="mini" onClick={press(d.id, eye)} disabled={off} aria-label={EYES[eye]}>{{ OD: "Right", OS: "Left", OU: "Both" }[eye]}</button>)
      : <button className="mini" onClick={press(d.id)} disabled={off} data-testid="ready-add">{made ? "Add to the note" : "Add to your words"}</button>}
      {d.typed && d.drug && d.eye === "ask" && <button className="mini" onClick={press(d.id)} disabled={off}>No eye</button>}
      <button className="mini" onClick={(e) => { if (e.detail < 2) a.putAway(d.id); }} data-testid="ready-away">{d.typed ? "Don’t add" : "No eye"}</button></span></li>)}</ul>;
}
