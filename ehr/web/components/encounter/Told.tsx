"use client";
// What the doctor told the assistant about the patient (lib/assistant/useFacts.ts): an allergy or a disease. It counts in the drug checks from the moment it was told; only the lists
// of the chart wait for a press, and each line says exactly what that press enters.
import type { Helper } from "./Assistant";
import { guess, listOf } from "@/lib/assistant/useFacts";
import type { FactRow } from "@/lib/encounter/adapter";

export function Told({ a, off }: { a: Helper; off: boolean }) {
  const f = a.told; if (!f.list.length && !f.listed.length) return null;
  const once = (go: () => unknown) => (e: React.MouseEvent) => { if (e.detail < 2) void go(); };
  const name = (r: FactRow) => (r.list === "allergies" ? `Allergy: ${r.label}${r.written ? ` (written ${r.written})` : ""}` : r.label), names = (rows: FactRow[]) => rows.map(name).join(", ");
  return <ul className="asst facts" aria-label="Told to the assistant" aria-live="polite">{f.list.map((t) => { const done = t.entered.map((e) => e.row), rows = t.rows.filter((r) => !guess(r)), guesses = t.rows.filter(guess); return <li key={t.id} data-testid="told">
    <span className="say">{done.length > 0 && <>On the {listOf(done)} now: <b>{done.map((r) => r.label).join(", ")}</b>. </>}{rows.length > 0 && <><b>{names(rows)}</b> {`Not on the ${listOf(rows)}${t.loose ? ". Is this new?" : " yet."}`} </>}
      {guesses.length > 0 && <><b>“{t.say}”</b> Which drug was meant? </>}
      {!t.rows.length && !done.length && <><b>“{t.say}”</b> No list was changed. </>}{!t.loose && t.reads.length > 0 && !done.length && `Today’s drug checks look for: ${t.reads.join(", ")}.`}{t.unread.length > 0 && ` They cannot read ${t.unread.map((x) => `“${x}”`).join(", ")}: nothing is compared with it.`}{t.err && <span className="err" role="alert"> {t.err}</span>}</span>
    <span className="acts">{rows.length > 0 && <button className="mini" onClick={once(() => f.enter(t.id))} disabled={off || t.busy} data-testid="told-enter">Put on the {listOf(rows)}</button>}
      {guesses.map((r) => <button key={r.label} className="mini" onClick={once(() => f.enter(t.id, r))} disabled={off || t.busy} data-testid="told-meant">{r.label}: put on the {listOf([r])}</button>)}
      {done.length > 0 && <button className="mini" onClick={once(() => f.undo(t.id))} disabled={off || t.busy} data-testid="told-undo">Undo</button>}
      {!done.length && f.canTake(t) ? <button className="mini" onClick={once(() => f.takeBack(t.id))} disabled={off || t.busy} data-testid="told-back">Take back</button>
        : <button className="mini" onClick={once(() => f.close(t.id))} disabled={t.busy} data-testid="told-close">{t.loose && !done.length ? "No" : "Close"}</button>}</span></li>; })}
    {f.listed.map((e) => <li key={e.id} data-testid="told-listed"><span className="say"><b>{e.label}</b> On the {e.list === "allergies" ? "allergy" : "problem"} list, so every prescription is checked against it.{e.err && <span className="err" role="alert"> {e.err}</span>}</span>
      <span className="acts"><button className="mini" onClick={once(() => f.strike(e))} disabled={off || e.busy} data-testid="listed-mistake">Take off: it was a mistake</button>
        {e.list === "problems" && <button className="mini" onClick={once(() => f.strike(e, "resolved"))} disabled={off || e.busy}>It is resolved</button>}
        <button className="mini" onClick={once(() => f.leave(e.id))} disabled={e.busy}>Leave it</button></span></li>)}</ul>;
}
