"use client";
// "Refill all drops", "same plan as last time": what one press puts into the note, row by row (backend/app/same_again.py). Nothing here files anything by itself.
import { dateWords } from "@/lib/time";
import type { Again } from "@/lib/encounter/model";
import { withDays } from "./Unchanged";

export function SameAgain({ v, said, ticked, tick, disabled }: { v: Again; said: string[]; ticked: boolean[]; tick: (i: number) => void; disabled: boolean }) {
  return <><div className="msg" data-testid="same-again">You said: {said.map((q) => `“${q.replace(/^plan(?: is)?[:,]? */i, "")}”`).join(" and ")}</div>
    <div className="small">{v.rows.length ? "Nothing is in the note before you press." : v.none}</div>
    {v.rows.length > 0 && <ul className="xlines ticks" data-testid="again-rows">{v.rows.map((r, i) => <li key={r.label}><label>
      <input type="checkbox" checked={ticked[i]} disabled={disabled} onChange={() => tick(i)} /><span className="what">{r.label}{r.why && <span className="muted small"> · {withDays(r.why)}</span>}</span></label></li>)}</ul>}
    {v.out.length > 0 && <div className="small" data-testid="again-out">Not offered: {v.out.map((o, i) => <div key={i}><b>{o.label}</b> <span className="muted">{withDays(o.why)}</span></div>)}</div>}
    {v.also.length > 0 && <div className="small" data-testid="again-also"><b>Also said: </b>{v.also.map((q) => `“${q}”`).join(" · ")}</div>}
    {v.last && <div className="small lastplan" data-testid="last-plan">Plan of <b>{dateWords(v.last.on)}</b>, {v.last.provider}: {v.last.plan ? `“${v.last.plan}”` : "none written"}
      {v.last.follow_up && !v.last.plan.includes(v.last.follow_up) && <> Follow-up: “{v.last.follow_up}”</>}
      {v.last.amended.map((a) => <div key={a} className="warn"><b>Corrected later:</b> {a}</div>)}</div>}</>;
}
