"use client";
// Corrections of the finished note, one row each: what stands there, what will stand there, and the plan's own sentence with it (lib/encounter/useCorrections.ts).
// The press makes exactly that change; "Undo" stands until the next one. Two things that fit are two buttons, and none of them is marked.
import type { useEncounter } from "@/lib/encounter/useEncounter";

const Change = ({ was, now }: { was: string; now: string | null }) => <><span className={now === null ? "gone" : "was"}>{was || "nothing"}</span>{now !== null && <> <span aria-label="becomes">→</span> <b>{now}</b></>}</>;

/** off: words are still being written down, or the note is being made or signed. */
export function Corrections({ w, off }: { w: ReturnType<typeof useEncounter>; off: string | boolean }) {
  const c = w.fixes, wait = !!off || c.busy || !c.current;
  if (!c.rows.length && !c.done && !c.error) return null;
  return <section className="asst fixes" aria-label="Corrections of the note" aria-live="polite" data-testid="corrections">
    {c.done && <p data-testid="corrected"><span>Changed: <b>{c.done.f.what}</b>. {<Change was={c.done.f.was} now={c.done.f.now} />}</span> <button className="mini" disabled={!!off || c.busy || !w.editable} onClick={(e) => { if (e.detail < 2) c.undo(); }} data-testid="correct-undo">Undo</button></p>}
    {c.rows.map((r) => <div key={`${r.typed}${r.say}`} data-testid="correction">
      <p className="muted small">“{r.say}”{r.fixes.length > 1 && " fits more than one entry. Which one?"}</p>
      <ul>{r.fixes.map((f, i) => <li key={i} data-testid="fix"><div className="say"><b data-testid="fix-what">{f.what}</b>: <Change was={f.was} now={f.now} />
        {f.plan && <div className="small" data-testid="fix-plan">In the plan: <Change was={f.plan.was} now={f.plan.now} />{f.plan.now === null && " comes out"}</div>}
        {f.notes.map((n) => <div key={n} className="small" data-testid="fix-note">{n}</div>)}</div>
        <span className="acts"><button className="mini" disabled={wait} title={typeof off === "string" ? off : undefined} onClick={(e) => { if (e.detail < 2) void c.press(r, f); }} data-testid="fix-press">{f.now === null ? "Take it out" : "Change it"}</button>
          {r.typed && i === r.fixes.length - 1 && <button className="mini" onClick={(e) => { if (e.detail < 2) c.away(r.say); }} data-testid="fix-away">Leave the note as it is</button>}</span></li>)}</ul></div>)}
    {typeof off === "string" && c.rows.length > 0 && <p className="muted small">{off}</p>}
    {c.error && <p className="warn" role="alert">{c.error}</p>}
  </section>;
}
