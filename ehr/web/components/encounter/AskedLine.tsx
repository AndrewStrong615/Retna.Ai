"use client";
// The question of the note that is asked right now, below its own buttons, so that nothing above a finger moves: what the last answer did, with "Undo", and that this one can be answered in words.
import type { useAnswers } from "@/lib/assistant/useAnswers";
export type Answers = ReturnType<typeof useAnswers>;

export function AskedLine({ a, open }: { a: Answers; open: number }) {
  return <div className="askedline small" role="status" data-testid="asked">
    {a.done && <span data-testid="answered">✓ <b>{a.done.label}</b> <button className="link" onClick={() => a.undo()} data-testid="answer-undo">Undo</button>
      {a.done.words && <> <button className="link" onClick={() => a.undo(true)} data-testid="answer-text" title="It was dictated, not an answer">Put “{a.done.words.trim()}” in the text</button></>}</span>}
    {a.say ? <span data-testid="asked-say">{a.say}</span> : a.asked && <span className="muted">{a.done ? "Now this one: " : ""}say or type the answer, or press{open > 1 ? ` (${open} open)` : ""}.</span>}
  </div>;
}
