"use client";
// The question of the note that is asked right now, below its own buttons, so that nothing above a finger moves: what the last answer did, with "Undo", and that this one can be answered in words.
import type { useAnswers } from "@/lib/assistant/useAnswers";
export type Answers = ReturnType<typeof useAnswers>;

export function AskedLine({ a, open }: { a: Answers; open: number }) {
  const putBack = (words: string) => <> <button className="link" onClick={() => a.undo(true)} data-testid="answer-text" title="It was dictated, not an answer">Put “{words.trim()}” in the text</button></>;
  return <div className="askedline small" role="status" data-testid="asked">
    {a.done && <span data-testid="answered">✓ <b>{a.done.label}</b> <button className="link" onClick={() => a.undo()} data-testid="answer-undo">Undo</button>
      {a.done.heard && putBack(a.done.heard.words)}</span>}
    {a.say ? <span data-testid="asked-say">{a.say}{a.half && putBack(a.half.words)}</span> : a.asked && <span className="muted">{a.done ? "Now this one: " : ""}{a.spoken ? "say or type" : "type"} the answer, or press{open > 1 ? ` (${open} open)` : ""}.</span>}
  </div>;
}
