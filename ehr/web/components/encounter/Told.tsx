"use client";
// What the doctor told the assistant about the patient (lib/assistant/useFacts.ts): an allergy or a disease. It counts in the drug checks from the moment it was told; only the lists
// of the chart wait for a press, and each line says exactly what that press enters.
import type { Helper } from "./Assistant";
import { listOf } from "@/lib/assistant/useFacts";

export function Told({ a, off }: { a: Helper; off: boolean }) {
  const f = a.told; if (!f.list.length) return null;
  const once = (go: () => unknown) => (e: React.MouseEvent) => { if (e.detail < 2) void go(); };
  return <ul className="asst facts" aria-label="Told to the assistant" aria-live="polite">{f.list.map((t) => { const what = t.rows.map((r) => r.label).join(", "), list = listOf(t.rows); return <li key={t.id} data-testid="told">
    <span className="say">{t.entered.length ? <>On the {list} now: <b>{what}</b></> : t.rows.length ? <><b>{list === "allergy list" ? "Allergy: " : ""}{what}</b> {t.loose ? `Not on the ${list}. Is this new?` : `Not on the ${list} yet. It counts in today’s drug checks.`}</>
      : <><b>“{t.say}”</b> It counts in today’s drug checks. No list was changed.</>}{t.err && <span className="err" role="alert"> {t.err}</span>}</span>
    <span className="acts">{t.entered.length ? <button className="mini" onClick={once(() => f.undo(t.id))} disabled={off || t.busy} data-testid="told-undo">Undo</button>
      : t.rows.length > 0 && <button className="mini" onClick={once(() => f.enter(t.id))} disabled={off || t.busy} data-testid="told-enter">Put on the {list}</button>}
      {!t.entered.length && f.canTake(t) ? <button className="mini" onClick={once(() => f.takeBack(t.id))} disabled={off || t.busy} data-testid="told-back">Take back</button>
        : <button className="mini" onClick={once(() => f.close(t.id))} disabled={t.busy} data-testid="told-close">{t.loose && !t.entered.length ? "No" : "Close"}</button>}</span></li>; })}</ul>;
}
