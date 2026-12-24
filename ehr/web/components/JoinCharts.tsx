"use client";
// Two charts of one person (backend/app/join_charts.py): the quiet line until somebody joins them, and on a chart that took another one in, what it was and the way back.
import { useState } from "react";
import { api, DEMO, errText, link, role } from "@/lib/api";
import { born } from "@/lib/people";
import { dateWords } from "@/lib/time";
import { CONTACT } from "./PatientDetails";
import { EYE, Msg } from "./Shell";

export const mayJoin = () => !DEMO && ["frontdesk", "admin"].includes(role() ?? "");
export const SEX: Record<string, string> = { M: "male", F: "female", U: "not recorded" };

/** What no check of this chart knows: said in one line, with the other chart one press away. */
export function OtherChart({ pid, rows }: { pid: string; rows?: any[] }) {
  return <>{(rows ?? []).map((o) => <div key={o.patient_id} className="alert warn" data-testid="other-chart">
    <b>There is another chart with {o.same ? "this name and birthday" : `nearly this name and birthday: ${o.first_name} ${o.last_name}, born ${born(o.dob)}`}.</b>{" "}
    {o.allergies.length || o.medications.length ? <>It says: {o.allergies.length > 0 && <b>allergy to {o.allergies.map((a: any) => a.substance + (a.reaction ? ` (${a.reaction})` : "")).join(", ")}</b>}{o.allergies.length > 0 && o.medications.length > 0 && "; "}
      {o.medications.length > 0 && <>takes {o.medications.map((m: any, i: number) => <span key={i}>{i > 0 && ", "}{m.name}{m.eye && m.eye !== "NA" && <> {EYE(m.eye)}</>}{m.sig ? ` ${m.sig}` : ""}</span>)}</>}. Drugs are not checked against it here.</> : "No allergies or medicines on it."}{" "}
    {mayJoin() ? <a className="btn mini" href={link(`/join?a=${pid}&b=${o.patient_id}`)}>Compare and join</a>
      : <><a className="btn mini" href={link(`/patient?id=${o.patient_id}`)} target="_blank" rel="noreferrer">Look at it</a> <span className="muted">The front desk can join the two.</span></>}</div>)}</>;
}

/** The charts that were joined into this one: who, when, why, what they said differently; and the way back for the front desk. */
export function Joined({ p, reload }: { p: any; reload: () => void }) {
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null), [busy, setBusy] = useState(false);
  const rows: any[] = p.joins ?? [];
  const same = (a: unknown, b: unknown) => String(a ?? "").trim().toLowerCase() === String(b ?? "").trim().toLowerCase();
  async function separate(j: any) {
    const reason = prompt(`Separate the two charts again? The visits, allergies, medicines, images and claims that came with ${j.first_name} ${j.last_name}, born ${born(j.dob)}, go back to that chart. What was added since stays here, unless it belongs to one of those visits. Why are they two people?`);
    if (!reason) return;
    setBusy(true); setMsg(null);
    try {
      const r = await api<any>(`/chart-joins/${j.join_id}/separate`, { body: { reason } });
      setMsg({ text: `Separated. A technician is asked to go through both lists with the patients.${r.stayed.length ? ` On this chart stayed, from the time they were joined: ${r.stayed.join(" and ")}.` : ""}`, cls: r.stayed.length ? "warn" : "ok" });
      reload();
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    setBusy(false);
  }
  if (!rows.length && !msg) return null;
  return <div data-testid="joined" className="muted sm" style={{ margin: "0 0 12px" }}>
    {rows.map((j) => { const said = [...((j.sex ?? "U") !== "U" && !same(j.sex, p.sex ?? "U") ? [`sex ${SEX[j.sex]}`] : []), ...CONTACT.filter(([k]) => j.details[k] && !same(j.details[k], p[k])).map(([k, l]) => `${l.toLowerCase()} ${j.details[k]}`)], was = CONTACT.filter(([k]) => j.filled[k]?.[0]).map(([k, l]) => `${l.toLowerCase()} ${j.filled[k][0]}`);
      return <div key={j.join_id}>Joined on {dateWords(j.joined_at)} with the chart of {j.first_name} {j.last_name}, born {born(j.dob)} <span>({j.reason}; by {j.joined_by_name})</span>.{said.length > 0 && ` That chart said: ${said.join(", ")}.`}{was.length > 0 && ` Before that, this one said: ${was.join(", ")}.`}
        {mayJoin() && j.last && <> <button className="mini" disabled={busy} onClick={() => void separate(j)}>Separate again</button></>}</div>; })}
    <Msg m={msg} /></div>;
}
