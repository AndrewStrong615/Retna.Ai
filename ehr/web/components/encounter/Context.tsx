"use client";
// Left column: what the physician needs from the chart, each item with its source and date. Not the whole record:
// the full chart is one link away. Follow-ups due can be ticked as completed by this visit (only what is ticked is closed at Sign).
import { day, EYE } from "@/components/Shell";
import { link } from "@/lib/api";
import { EyeB } from "./Header";

export function Context({ enc, open, provider, editable, fulfil, setFulfil, confirmLeave }: { enc: any; open: boolean; provider: boolean; editable: boolean; fulfil: Set<string> | null; setFulfil: (f: Set<string>) => void; confirmLeave: () => boolean }) {
  const ctx = enc.context, last = ctx.previous[0];
  return (
    <aside className="card ctx" aria-label="Patient context" data-testid="context">
      <h3>Last visit</h3>
      {last ? <div className="item"><b>{day(last.date_of_service)}</b> <span className="src">{last.provider}</span>
        <div>{last.assessment_text || <span className="muted">No assessment on file.</span>}</div>
        {last.plan_text && <div className="muted">Plan: {last.plan_text}</div>}</div> : <p className="muted">First visit here.</p>}
      <div className="sec"><h3>Problems</h3>
        {ctx.problems.length ? ctx.problems.map((p: any) => <div key={p.problem_id} className="item">{p.description} {p.eye && p.eye !== "NA" && <EyeB eye={p.eye} />} <span className="src">{p.code} · {day(p.recorded_at)}</span></div>) : <p className="muted">None recorded.</p>}</div>
      <div className="sec"><h3>Medications</h3>
        {ctx.medications.length ? ctx.medications.map((m: any) => <div key={m.med_id} className="item">{m.name} {EYE(m.eye)} {m.sig} <span className="src">{m.source} · {day(m.recorded_at)}</span></div>) : <p className="muted">None recorded.</p>}</div>
      {ctx.open_tasks.length > 0 && <div className="sec"><h3>Open items</h3>
        {ctx.open_tasks.map((t: any) => <div key={t.task_id} className="item">{t.title} <span className="src">{t.role} · {day(t.created_at)}</span></div>)}</div>}
      {ctx.recalls.length > 0 && <div className="sec"><h3>Follow-ups due</h3>
        {ctx.recalls.map((r: any) => <div key={r.recall_id} className="item">{r.reason || "follow-up"} <span className="src">due {day(r.due_on)} · {r.status}</span>
          {open && provider && <label className="row" style={{ gap: 6, color: "inherit", fontSize: 14 }}><input type="checkbox" style={{ width: 22, minHeight: 22 }} disabled={!editable} checked={!!fulfil?.has(r.recall_id)}
            onChange={() => { const g = new Set(fulfil ?? []); g.has(r.recall_id) ? g.delete(r.recall_id) : g.add(r.recall_id); setFulfil(g); }} /> Completed by this visit</label>}</div>)}</div>}
      <div className="sec"><h3>Insurance</h3>
        {ctx.eligibility ? <div className="item">{ctx.eligibility.active ? "Active" : "Not active"} · {ctx.eligibility.plan_name} <span className="src">checked {day(ctx.eligibility.checked_at)}</span></div> : <p className="muted">Not checked.</p>}</div>
      <details className="sec"><summary>More: earlier visits</summary>
        {ctx.previous.slice(1).map((p: any) => <div key={p.encounter_id} className="item"><b>{day(p.date_of_service)}</b> <span className="src">{p.provider}</span><div>{p.assessment_text}</div></div>)}
        {ctx.previous.length < 2 && <p className="muted">No other signed visits.</p>}
      </details>
      <p style={{ marginBottom: 0 }}><a href={link(`/patient?id=${enc.patient_id}`)} onClick={(e) => { if (!confirmLeave()) e.preventDefault(); }}>Open full chart</a></p>
    </aside>
  );
}
