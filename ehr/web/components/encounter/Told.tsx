"use client";
// What the doctor told the assistant about the patient (lib/assistant/useFacts.ts): an allergy or a disease. It counts in the drug checks from the moment it was told; only the lists
// of the chart wait for a press, and each line says exactly what that press enters.
import type { Helper } from "./Assistant";
import { listOf } from "@/lib/assistant/useFacts";
import type { FactRow } from "@/lib/encounter/adapter";

export function Told({ a, off }: { a: Helper; off: boolean }) {
  const f = a.told; if (!f.list.length) return null;
  const once = (go: () => unknown) => (e: React.MouseEvent) => { if (e.detail < 2) void go(); };
  const names = (rows: FactRow[]) => rows.map((r) => (r.list === "allergies" ? `Allergy: ${r.label}` : r.label)).join(", ");
  return <ul className="asst facts" aria-label="Told to the assistant" aria-live="polite">{f.list.map((t) => { const done = t.entered.map((e) => e.row); return <li key={t.id} data-testid="told">
    <span className="say">{done.length > 0 && <>On the {listOf(done)} now: <b>{done.map((r) => r.label).join(", ")}</b>. </>}{t.rows.length > 0 && <><b>{names(t.rows)}</b> {`Not on the ${listOf(t.rows)}${t.loose ? ". Is this new?" : " yet."}`} </>}
      {!t.rows.length && !done.length && <><b>“{t.say}”</b> No list was changed. </>}{!t.loose && t.reads.length > 0 && !done.length && `Today’s drug checks look for: ${t.reads.join(", ")}.`}{t.err && <span className="err" role="alert"> {t.err}</span>}</span>
    <span className="acts">{t.rows.length > 0 && <button className="mini" onClick={once(() => f.enter(t.id))} disabled={off || t.busy} data-testid="told-enter">Put on the {listOf(t.rows)}</button>}
      {done.length > 0 && <button className="mini" onClick={once(() => f.undo(t.id))} disabled={off || t.busy} data-testid="told-undo">Undo</button>}
      {!done.length && f.canTake(t) ? <button className="mini" onClick={once(() => f.takeBack(t.id))} disabled={off || t.busy} data-testid="told-back">Take back</button>
        : <button className="mini" onClick={once(() => f.close(t.id))} disabled={t.busy} data-testid="told-close">{t.loose && !done.length ? "No" : "Close"}</button>}</span></li>; })}</ul>;
}
