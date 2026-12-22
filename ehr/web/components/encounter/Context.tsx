"use client";
// What came before this visit: the last visit and its plan, treatments per eye, and what is still open. Before there is a note it stands in
// the middle of the page (`wide`), because that is what the physician reads at the door; with a note it moves beside it.
// Problems, medications and allergies are in the header, once. The whole record is one link away.
import { EYE } from "@/components/Shell";
import { link } from "@/lib/api";
import { dateWords, dueWords } from "@/lib/time";
import { byEye, daysBetween, span } from "@/lib/encounter/treatments";
import { TreatmentHistory } from "@/components/Treatments";
import { EyeB } from "./Header";

export function Context({ enc, wide, recalls, confirmLeave }: { enc: any; wide?: boolean; recalls: boolean; confirmLeave: () => boolean }) {
  const ctx = enc.context, last = ctx.previous[0], f = enc.findings ?? {};
  const treated = byEye(ctx.treatments, enc).length > 0, stopped: any[] = ctx.stopped_medications ?? [];
  const ago = last && daysBetween(last.date_of_service, enc.date_of_service);
  // the last pressure stands beside today's in the header; only when today's was not measured is it needed here
  const then = last && ["od", "os"].some((e) => last[`iop_${e}`] != null && (f[`iop_${e}`] ?? "") === "");
  // one line per reason with its dates: the same follow-up missed twice reads as one thing
  const due = new Map<string, Map<string, boolean>>();
  for (const r of ctx.recalls) { const why = r.reason || "Follow-up", d = dueWords(r, ctx.alerts); due.set(why, (due.get(why) ?? new Map()).set(d.say, d.late)); }
  const tasks = ctx.open_tasks.filter((t: any) => t.role !== "biller");   // claims are the biller's work, nothing to decide in the room
  return (
    <section className={"ctx" + (wide ? " wide" : "")} aria-label="Before this visit" data-testid="context">
      {last && <section aria-labelledby="ctx-last" className="last"><h3 id="ctx-last">Last visit<span className="when">{dateWords(last.date_of_service)} · {ago ? `${span(ago)} ago` : "earlier today"}</span></h3>
        <p className="as">{last.assessment_text || <span className="muted">No assessment on file.</span>}</p>
        {last.plan_text && <p><b>Plan</b> {last.plan_text}</p>}
        {(last.amendments ?? []).map((a: any) => <p key={a.at} data-testid="ctx-amended"><b>Amended {dateWords(a.at)}:</b> {a.text}</p>)}
        {then && <p>Pressure then: <EyeB eye="OD" /> {last.iop_od ?? "–"} <EyeB eye="OS" /> {last.iop_os ?? "–"} mmHg</p>}
        <p className="src">{last.provider}</p>
      </section>}
      {treated && <section aria-labelledby="ctx-tr" data-testid="ctx-treatments"><h3 id="ctx-tr">Treatments</h3><TreatmentHistory rows={ctx.treatments} visit={enc} /></section>}
      {/* once there is a note, "completed by this visit" sits next to its follow-up field (Note.tsx) */}
      {recalls && ctx.recalls.length > 0 && <section aria-labelledby="ctx-fu" className="line"><h3 id="ctx-fu">Follow-ups</h3>
        {[...due].map(([why, days]) => <div key={why} className="item">{why} {[...days].map(([say, late]) => <b key={say} className={late ? "late" : undefined}>{say}</b>)}</div>)}
      </section>}
      {tasks.length > 0 && <section aria-labelledby="ctx-open" className="line"><h3 id="ctx-open">Still open</h3>
        {tasks.map((t: any) => <div key={t.task_id} className="item">{t.title} <span className="src">{t.role} · since {dateWords(t.created_at)}</span></div>)}
      </section>}
      {stopped.length > 0 && <section aria-labelledby="ctx-off" className="line"><h3 id="ctx-off">Stopped medications</h3>
        {stopped.map((m: any) => <div key={m.med_id} className="item" data-testid="ctx-stopped"><s>{m.name}</s> {EYE(m.eye)} stopped {dateWords(m.stopped_at)} <span className="src">{[m.stopped_reason, m.stopped_by_name].filter(Boolean).join(" · ")}</span></div>)}
      </section>}
      <div className="rest">
        {!last && <span className="muted">No signed visit before this one.</span>}
        {/* a correction is never behind a press: without it this visit repeats the error */}
        {ctx.previous.slice(1).flatMap((p: any) => (p.amendments ?? []).map((a: any) => <p key={p.encounter_id + a.at} data-testid="ctx-amended"><b>Visit of {dateWords(p.date_of_service)}, amended {dateWords(a.at)}:</b> {a.text}</p>))}
        {ctx.previous.length > 1 && <details><summary>Earlier visits</summary>
          {ctx.previous.slice(1).map((p: any) => <div key={p.encounter_id} className="item"><b>{dateWords(p.date_of_service)}</b> {p.assessment_text} <span className="src">{p.provider}</span>
            {p.plan_text && <div><b>Plan</b> {p.plan_text}</div>}
            {(p.iop_od != null || p.iop_os != null) && <div>Pressure: <EyeB eye="OD" /> {p.iop_od ?? "–"} <EyeB eye="OS" /> {p.iop_os ?? "–"} mmHg</div>}</div>)}</details>}
        <a href={link(`/patient?id=${enc.patient_id}`)} onClick={(e) => { if (!confirmLeave()) e.preventDefault(); }}>Open full chart</a></div>
    </section>
  );
}
