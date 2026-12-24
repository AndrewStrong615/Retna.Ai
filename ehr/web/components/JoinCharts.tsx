"use client";
// Two charts of one person (backend/app/join_charts.py): the quiet line until somebody joins them, and on a chart that took another one in, what it was and the way back.
import { useState } from "react";
import { api, DEMO, errText, link, role } from "@/lib/api";
import { born } from "@/lib/people";
import { dateWords } from "@/lib/time";
import { CONTACT } from "./PatientDetails";
import { EYE, Msg } from "./Shell";

export const mayJoin = () => !DEMO && ["frontdesk", "admin"].includes(role() ?? "");
/** One fact in two columns: "Vietnamese, interpreter needed". */
export const speaks = (c: any): string => (c.language || c.needs_interpreter ? `${c.language ?? "language not asked"}, ${c.needs_interpreter ? "interpreter needed" : c.needs_interpreter === false ? "no interpreter" : "interpreter not asked"}` : "");
export const SEX: Record<string, string> = { M: "male", F: "female", U: "not recorded" };

/** What no check of this chart knows: said in one line, with the other chart one press away. `mixed`: this chart was joined with another person's by mistake, and nobody has gone through its lists since. */
export function OtherChart({ pid, rows, mixed }: { pid: string; rows?: any[]; mixed?: string | null }) {
  const eye = (r: any) => (r.eye && r.eye !== "NA" ? <> {EYE(r.eye)}</> : null);
  const list = (x: any[], one: (r: any) => React.ReactNode) => x.map((r, i) => <span key={i}>{i > 0 && ", "}{one(r)}</span>);
  return <>{mixed && <div className="alert warn" data-testid="mixed-up" style={{ whiteSpace: "pre-line" }}>{mixed}{"\n"}<span className="muted">This stands here until a technician closes the task.</span></div>}
    {(rows ?? []).map((o) => { const says = [
      o.allergies.length > 0 && <b>allergy to {list(o.allergies, (a) => a.substance + (a.reaction ? ` (${a.reaction})` : ""))}</b>,
      o.problems.length > 0 && <>problems {list(o.problems, (x) => <>{x.description}{eye(x)}</>)}</>,
      o.medications.length > 0 && <>takes {list(o.medications, (m) => <>{m.name}{eye(m)}{m.sig ? ` ${m.sig}` : ""}</>)}</>,
      o.last_visit && <>last signed visit {dateWords(o.last_visit)}</>].filter(Boolean);
      return <div key={o.patient_id} className="alert warn" data-testid="other-chart">
        <b>There is another chart {o.same ? "with this name and birthday" : `that can be this patient's: ${o.first_name} ${o.last_name}, born ${born(o.dob)}`}.</b>{" "}
        {says.length ? <>It says: {says.map((x, i) => <span key={i}>{i > 0 && "; "}{x}</span>)}.</> : "No allergies, problems, medicines or signed visits on it."} Drugs, vision and pressure are not checked against it here.{" "}
        {mayJoin() ? <a className="btn mini" href={link(`/join?a=${pid}&b=${o.patient_id}`)}>Compare and join</a>
          : <><a className="btn mini" href={link(`/patient?id=${o.patient_id}`)} target="_blank" rel="noreferrer">Look at it</a> <span className="muted">The front desk can join the two.</span></>}</div>; })}</>;
}

/** The charts that were joined into this one: who, when, why, what they said differently; and the way back for the front desk. */
export function Joined({ p, reload }: { p: any; reload: () => void }) {
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null), [busy, setBusy] = useState(false);
  const rows: any[] = p.joins ?? [];
  const same = (a: unknown, b: unknown) => String(a ?? "").trim().toLowerCase() === String(b ?? "").trim().toLowerCase();
  async function separate(j: any) {
    const reason = prompt(`Separate the two charts again? The visits, allergies, medicines, images and claims that came with ${j.first_name} ${j.last_name}, born ${born(j.dob)}, go back to that chart, with what was written at those visits. What else was added or taken off since is listed for you, a technician and the front desk: somebody has to ask both patients. Why are they two people?`);
    if (!reason) return;
    setBusy(true); setMsg(null);
    try {
      const r = await api<any>(`/chart-joins/${j.join_id}/separate`, { body: { reason } });
      setMsg({ text: `Separated. A technician is asked to go through both charts with the patients.${r.stayed.length ? `\nWritten while they were joined, for one of the two (also in the tasks):\n${r.stayed.map((t: string) => `- ${t}`).join("\n")}` : ""}`, cls: r.stayed.length ? "warn" : "ok" });
      reload();
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    setBusy(false);
  }
  if (!rows.length && !msg) return null;
  return <div data-testid="joined" className="muted sm" style={{ margin: "0 0 12px" }}>
    {rows.map((j) => { const said = [...((j.sex ?? "U") !== "U" && !same(j.sex, p.sex ?? "U") ? [`sex ${SEX[j.sex]}`] : []), ...CONTACT.filter(([k]) => j.details[k] && !same(j.details[k], p[k])).map(([k, l]) => `${l.toLowerCase()} ${j.details[k]}`)], was = CONTACT.filter(([k]) => j.filled[k]?.[0] && !same(j.filled[k][0], p[k])).map(([k, l]) => `${l.toLowerCase()} ${j.filled[k][0]}`);
      if (j.details.language && (!same(j.details.language, p.language) || (j.details.needs_interpreter ?? null) !== (p.needs_interpreter ?? null))) said.push(speaks(j.details));
      if (j.filled.language?.[0] && !same(j.filled.language[0], p.language)) was.push(speaks({ language: j.filled.language[0], needs_interpreter: j.filled.needs_interpreter?.[0] }));
      return <div key={j.join_id}>Joined on {dateWords(j.joined_at)} with the chart of {j.first_name} {j.last_name}, born {born(j.dob)} <span>({j.reason}; by {j.joined_by_name})</span>.{said.length > 0 && ` That chart said: ${said.join(", ")}.`}{was.length > 0 && ` Before that, this one said: ${was.join(", ")}.`}
        {mayJoin() && j.last && <> <button className="mini" disabled={busy} onClick={() => void separate(j)}>Separate again</button></>}</div>; })}
    <div style={{ whiteSpace: "pre-line" }}><Msg m={msg} /></div></div>;
}
