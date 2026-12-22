"use client";
// Left rail: what the physician needs from the chart for THIS visit, each item with its source and date, without boxes inside boxes.
// Not the whole record: the full chart is one link away. Follow-ups due can be ticked as completed by this visit (only what is ticked is
// closed at Sign). "None recorded" means nobody has asked; "None: patient asked <date>" is the patient saying so.
import { day, EYE } from "@/components/Shell";
import { saidNone } from "@/components/ChartLists";
import { link } from "@/lib/api";
import { DoneAt, TreatmentHistory } from "@/components/Treatments";
import { EyeB } from "./Header";

export function Context({ enc, open, provider, editable, fulfil, setFulfil, confirmLeave }: { enc: any; open: boolean; provider: boolean; editable: boolean; fulfil: Set<string> | null; setFulfil: (f: Set<string>) => void; confirmLeave: () => boolean }) {
  const ctx = enc.context, last = ctx.previous[0];
  return (
    <aside className="ctx" aria-label="Patient context" data-testid="context">
      <section aria-labelledby="ctx-last"><h3 id="ctx-last">Last visit</h3>
        {last ? <div className="item"><div className="when">{day(last.date_of_service)} <span className="src">{last.provider}</span></div>
          <div>{last.assessment_text || <span className="muted">No assessment on file.</span>}</div>
          {last.plan_text && <div className="muted">Plan: {last.plan_text}</div>}
          <DoneAt rows={ctx.treatments} encounterId={last.encounter_id} />
          {(last.amendments ?? []).map((a: any) => <div key={a.at} data-testid="ctx-amended"><b>Amended {day(a.at)}:</b> {a.text}</div>)}
          {(last.iop_od != null || last.iop_os != null) && <div className="src">IOP then: <EyeB eye="OD" /> {last.iop_od ?? "–"} <EyeB eye="OS" /> {last.iop_os ?? "–"} mmHg</div>}</div>
          : <p className="muted">First visit here.</p>}
      </section>
      <section aria-labelledby="ctx-tr" data-testid="ctx-treatments"><h3 id="ctx-tr">Treatments</h3><TreatmentHistory rows={ctx.treatments} visit={enc} /></section>
      <section aria-labelledby="ctx-pr"><h3 id="ctx-pr">Problems <span className="n">{ctx.problems.length || ""}</span></h3>
        {ctx.problems.length ? ctx.problems.map((p: any) => <div key={p.problem_id} className="item">{p.description} {p.eye && p.eye !== "NA" && <EyeB eye={p.eye} />}<div className="src">{p.code ?? "no code"} · {day(p.recorded_at)}</div></div>) : <p className="muted">None recorded.</p>}
      </section>
      <section aria-labelledby="ctx-med"><h3 id="ctx-med">Medications <span className="n">{ctx.medications.length || ""}</span></h3>
        {ctx.medications.length ? ctx.medications.map((m: any) => <div key={m.med_id} className="item">{m.name} {EYE(m.eye)} <span className="muted">{m.sig}</span><div className="src">{m.source} · {day(m.recorded_at)}</div></div>)
          : <p className="muted">{saidNone(ctx, "medications") ? `None: patient asked ${saidNone(ctx, "medications").asked_on}.` : "None recorded."}</p>}
        {(ctx.stopped_medications ?? []).map((m: any) => <div key={m.med_id} className="item" data-testid="ctx-stopped"><s>{m.name}</s> {EYE(m.eye)} <b>stopped {day(m.stopped_at)}</b><div className="src">{[m.stopped_reason, m.stopped_by_name].filter(Boolean).join(" · ")}</div></div>)}
      </section>
      {/* while the provider documents, "completed by this visit" sits next to the follow-up field in the note (Note.tsx), once */}
      {ctx.recalls.length > 0 && !(open && provider) && <section aria-labelledby="ctx-fu"><h3 id="ctx-fu">Follow-ups due</h3>
        {ctx.recalls.map((r: any) => <div key={r.recall_id} className="item">{r.reason || "follow-up"} <div className="src">due {day(r.due_on)} · {r.status}</div></div>)}
      </section>}
      {ctx.open_tasks.length > 0 && <section aria-labelledby="ctx-open"><h3 id="ctx-open">Open items</h3>
        {ctx.open_tasks.map((t: any) => <div key={t.task_id} className="item">{t.title} <div className="src">{t.role} · {day(t.created_at)}</div></div>)}
      </section>}
      <section aria-labelledby="ctx-ins"><h3 id="ctx-ins">Insurance</h3>
        {ctx.eligibility ? <div className="item">{ctx.eligibility.active ? "Active" : <b className="bad">Not active</b>} · {ctx.eligibility.plan_name} <div className="src">checked {day(ctx.eligibility.checked_at)}</div></div> : <p className="muted">Not checked.</p>}
      </section>
      <details><summary>More: earlier visits</summary>
        {ctx.previous.slice(1).map((p: any) => <div key={p.encounter_id} className="item"><div className="when">{day(p.date_of_service)} <span className="src">{p.provider}</span></div><div>{p.assessment_text}</div></div>)}
        {ctx.previous.length < 2 && <p className="muted">No other signed visits.</p>}
      </details>
      <p className="chartlink"><a href={link(`/patient?id=${enc.patient_id}`)} onClick={(e) => { if (!confirmLeave()) e.preventDefault(); }}>Open full chart</a></p>
    </aside>
  );
}
