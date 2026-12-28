"use client";
// Two charts of one person (backend/app/join_charts.py): the quiet line until somebody joins them, and on a chart that took another one in, what it was and the way back.
import { UseWords } from "@/components/UseWords";
import { useRef, useState } from "react";
import { api, DEMO, errText, link, role } from "@/lib/api";
import { born } from "@/lib/people";
import { dateWords } from "@/lib/time";
import { SHOWN, words } from "./Insurance";
import { CONTACT } from "./PatientDetails";
import { EYE, Msg } from "./Shell";

const ALL = [...CONTACT, ...SHOWN];
export const mayJoin = () => !DEMO && ["frontdesk", "admin"].includes(role() ?? "");
/** One fact in two columns: "Vietnamese, interpreter needed". */
export const speaks = (c: any): string => (c.language || c.needs_interpreter ? `${c.language ?? "language not asked"}, ${c.needs_interpreter ? "interpreter needed" : c.needs_interpreter === false ? "no interpreter" : "interpreter not asked"}` : "");
export const SEX: Record<string, string> = { M: "male", F: "female", U: "not recorded" };

/** What no check of this chart knows: said in one line, with the other chart one press away. `mixed`: this chart was joined with another person's by mistake, and nobody has gone through its lists since.
 *  `short`, in the signing window: no longer than a few lines, whatever there is to say; the whole of it stands on the page behind it. */
export function OtherChart({ pid, rows, mixed, short }: { pid: string; rows?: any[]; mixed?: string | null; short?: boolean }) {
  const eye = (r: any) => (r.eye && r.eye !== "NA" ? <> {EYE(r.eye)}</> : null);
  const list = (x: any[], one: (r: any) => React.ReactNode) => x.map((r, i) => <span key={i}>{i > 0 && ", "}{one(r)}</span>);
  return <>{mixed && <div className="alert warn" data-testid="mixed-up" style={{ whiteSpace: "pre-line" }}>{short ? mixed.split(" From that time,")[0].split("\n")[0] : mixed}{"\n"}<span className="muted">{short && mixed.includes("\n- ") && "What it can be about is listed on the page. "}This stands here until a technician has gone through the lists with the patient.</span></div>}
    {(rows ?? []).map((o) => { const says = [
      o.allergies.length > 0 && <b>allergy to {list(o.allergies, (a) => a.substance + (a.reaction ? ` (${a.reaction})` : ""))}</b>,
      o.mentioned?.length > 0 && <b>an allergy was mentioned there, not confirmed: {o.mentioned.join(", ")}</b>,
      o.problems?.length > 0 && <>problems {list(o.problems, (x) => <>{x.description}{eye(x)}</>)}</>,
      o.medications.length > 0 && <>takes {list(o.medications, (m) => <>{m.name}{eye(m)}{m.sig ? ` ${m.sig}` : ""}<UseWords m={m} /></>)}</>,
      o.stopped?.length > 0 && <>stopped {list(o.stopped, (m) => <>{m.name}{eye(m)} ({m.reason})</>)}</>,
      o.last_visit && !short && <>last signed visit {dateWords(o.last_visit)}</>].filter(Boolean);
      return <div key={o.patient_id} className="alert warn" data-testid="other-chart">
        <b>There is another chart {o.same ? "with this name and birthday" : `that can be this patient's: ${o.first_name} ${o.last_name}, born ${born(o.dob)}`}.</b>{" "}
        {says.length ? <>It says: {says.map((x, i) => <span key={i}>{i > 0 && "; "}{x}</span>)}.</> : o.problems ? "No allergies, problems or medicines on it." : "No allergies or medicines on it."} Drugs, vision and pressure are not checked against it here.{" "}
        {short ? null : mayJoin() ? <a className="btn mini" href={link(`/join?a=${pid}&b=${o.patient_id}`)}>Compare and join</a>
          : <><a className="btn mini" href={link(`/patient?id=${o.patient_id}`)} target="_blank" rel="noreferrer">Look at it</a> <span className="muted">The front desk can join the two.</span></>}</div>; })}</>;
}

/** A reason in words: asked again, with what was typed, until it says something. What was typed also stays when the server could not be reached. */
function askWhy(typed: { current: string }, question: string): string | null {
  for (let again = ""; ; again = "Please say it in a few words.\n\n") {
    const said = prompt(again + question, typed.current);
    if (said === null) return null;
    typed.current = said;
    if (said.trim().length >= 3) return said.trim();
  }
}

/** The charts that were joined into this one: who, when, why, what they said differently; and the way back for the front desk. Below them those that somebody has said are another person's. */
export function Joined({ p, reload }: { p: any; reload: () => void }) {
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null), [busy, setBusy] = useState(false);
  const rows: any[] = p.joins ?? [], typed = useRef("");
  const same = (a: unknown, b: unknown) => String(a ?? "").trim().toLowerCase() === String(b ?? "").trim().toLowerCase();
  async function separate(j: any) {
    const reason = askWhy(typed, `Separate the two charts again? The visits, allergies, medicines, images and claims that came with ${j.first_name} ${j.last_name}, born ${born(j.dob)}, go back to that chart, with what was written at those visits. What else was added or taken off since is listed for you, a technician and the front desk: somebody has to ask both patients. Why are they two people?`);
    if (!reason) return;
    setBusy(true); setMsg(null);
    try {
      const r = await api<any>(`/chart-joins/${j.join_id}/separate`, { body: { reason } });
      setMsg({ text: `Separated. A technician is asked to go through both charts with the patients.${r.stayed.length ? `\nWritten while they were joined, for one of the two (also in the tasks):\n${r.stayed.map((t: string) => `- ${t}`).join("\n")}` : ""}`, cls: r.stayed.length ? "warn" : "ok" });
      reload();
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    setBusy(false);
  }
  if (!rows.length && !p.said_apart?.length && !msg) return null;
  return <div data-testid="joined" className="muted sm" style={{ margin: "0 0 12px" }}>
    {rows.map((j) => { const said = [...((j.sex ?? "U") !== "U" && !same(j.sex, p.sex ?? "U") ? [`sex ${SEX[j.sex]}`] : []), ...ALL.filter(([k]) => j.details[k] && !same(words(j.details[k]), words(p[k]))).map(([k, l]) => `${l.toLowerCase()} ${words(j.details[k])}`)], was = ALL.filter(([k]) => j.filled[k]?.[0] && !same(words(j.filled[k][0]), words(p[k]))).map(([k, l]) => `${l.toLowerCase()} ${words(j.filled[k][0])}`);
      if (j.details.language && (!same(j.details.language, p.language) || (j.details.needs_interpreter ?? null) !== (p.needs_interpreter ?? null))) said.push(speaks(j.details));
      if (j.filled.language?.[0] && !same(j.filled.language[0], p.language)) was.push(speaks({ language: j.filled.language[0], needs_interpreter: j.filled.needs_interpreter?.[0] }));
      return <div key={j.join_id}>Joined on {dateWords(j.joined_at)} with the chart of {j.first_name} {j.last_name}, born {born(j.dob)} <span>({j.reason}; by {j.joined_by_name})</span>.{said.length > 0 && ` That chart said: ${said.join(", ")}.`}{was.length > 0 && ` Before that, this one said: ${was.join(", ")}.`}
        {mayJoin() && j.last && <> <button className="mini" disabled={busy} onClick={() => void separate(j)}>Separate again</button></>}</div>; })}
    {(p.said_apart ?? []).map((o: any) => <div key={o.patient_id} data-testid="said-apart">Not the same person as {o.first_name} {o.last_name}, born {born(o.dob)}: said by {o.by}, {dateWords(o.said_at)}.{mayJoin() && <> <a className="btn mini" href={link(`/join?a=${p.patient_id}&b=${o.patient_id}`)}>Compare again</a></>}</div>)}
    <div style={{ whiteSpace: "pre-line" }}><Msg m={msg} /></div></div>;
}
