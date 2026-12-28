"use client";
// The longitudinal chart: demographics, allergies / medications / problems, and one timeline of everything
// that happened (appointments, visits with their signed note versions, imaging, prescriptions, claims).
import { UseWords } from "@/components/UseWords";
import { useEffect, useState } from "react";
import { api, DEMO, errText, go, link, qs, role } from "@/lib/api";
import { notPrinted } from "@/components/encounter/Glasses";
import { day, EYE, Msg, Shell } from "@/components/Shell";
import { Account } from "@/components/Account";
import { CallHistory, TakeCall, takesCalls } from "@/components/Calls";
import { ChartAccess } from "@/components/ChartAccess";
import { ChartLists, saidNone } from "@/components/ChartLists";
import { deskWork, DoctorChart, ScanName, ScanState } from "@/components/DoctorChart";
import { ImagingPanel } from "@/components/Imaging";
import { Joined, mayJoin, OtherChart } from "@/components/JoinCharts";
import { TreatmentsBox } from "@/components/Treatments";
import { TryAgain } from "@/components/TryAgain";
import { LanguageChip } from "@/components/Language";
import { born } from "@/lib/people";
import { SHOWN, words } from "@/components/Insurance";
import { Before, CONTACT, PatientDetails } from "@/components/PatientDetails";

type Ev = { at: string; kind: string; title: React.ReactNode; detail?: React.ReactNode };

export default function Chart() {
  const [id, setId] = useState("");
  const [p, setP] = useState<any>(null);
  const [edit, setEdit] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState("");   // why it could not be loaded
  useEffect(() => setId(qs("id")), []);
  const load = () => api(`/patients/${id}`).then((x) => { setP(x); setLost(""); }).catch((x) => { if (x.detail?.joined_into) return location.replace(link(`/patient?id=${x.detail.joined_into}`)); setLost(errText(x)); });   // an old number leads to the kept chart
  useEffect(() => void (id && load()), [id]);

  const again = <TryAgain what={p ? "The chart below may be out of date." : "The chart could not be loaded."} err={lost} again={load} />;
  if (!p) return <Shell>{!lost && <p className="muted">Loading...</p>}{again}</Shell>;

  // The front desk and billers get only their sections (CHART_SECTIONS in main.py): a missing one is left out, never shown as empty.
  const hidden = Object.entries({ notes: "notes", problems: "problems", treatments: "treatments", imaging: "imaging", allergies: "allergies", medications: "medications", claims: "claims",
    appointments: "appointments", recalls: "recalls", prescriptions: "glasses prescriptions" }).filter(([k]) => p[k] === undefined).map(([, label]) => label);
  const notesBy = (eid: string) => (p.notes ?? []).filter((n: any) => n.encounter_id === eid);
  // the page the patient takes home, for whoever may print it; the newest signed visit's has the medicines as they are now
  const signed = (e: any) => !DEMO && role() !== "biller" && ["signed", "billed"].includes(e.status);
  const last = p.encounters.filter(signed).sort((a: any, b: any) => `${b.date_of_service} ${b.signed_at}`.localeCompare(`${a.date_of_service} ${a.signed_at}`))[0];
  const ev: Ev[] = [
    ...(p.appointments ?? []).map((a: any) => ({ at: a.starts_at, kind: "appointment", title: <>Appointment · {a.reason ?? ""} <span className="pill">{a.status}</span></> })),
    ...p.encounters.map((e: any) => ({ at: e.signed_at ?? e.created_at, kind: "visit",
      title: <>{p.sections ? <>Visit {e.date_of_service}</> : <a href={link(`/visit?id=${e.encounter_id}`)}>Visit {e.date_of_service}</a>} <span className="pill">{e.status}</span>{signed(e) && <> <button className="mini" aria-label={`Print summary of the visit on ${e.date_of_service}`} onClick={() => go(`/summary?id=${e.encounter_id}`)}>Print summary</button></>}</>,
      detail: notesBy(e.encounter_id).map((n: any) => <div key={n.note_id} className="muted">{n.kind} v{n.version} · {new Date(n.created_at).toLocaleString()}
        {n.kind === "signed" && n.content.findings?.assessment_text ? ` · ${n.content.findings.assessment_text}` : ""}{n.kind === "amendment" ? ` · ${n.content.text}${n.content.billing_codes ? ` (confirmed for billing: ${n.content.billing_codes.join(", ")})` : ""}` : ""}</div>) })),
    ...(p.imaging ?? []).map((i: any) => ({ at: i.study_at ?? i.created_at, kind: "imaging", title: <><ScanName i={i} /> <ScanState i={i} /></> })),
    ...(p.prescriptions ?? []).map((r: any) => ({ at: r.created_at, kind: "glasses Rx", title: <>{r.kind} Rx{r.withdrawn ? " withdrawn" : `, expires ${r.expires_on}${notPrinted(r.standing) && ". " + notPrinted(r.standing)}`}</> })),
    ...(p.claims ?? []).map((c: any) => ({ at: c.created_at ?? "", kind: "claim", title: <>Claim ${c.total_charges} <span className="pill">{c.clearinghouse_status}</span> {c.denial_code ?? ""}{c.superseded_at ? " (replaced by a corrected claim)" : c.self_pay_amount != null ? " (billed to the patient)" : c.closed_at ? " (closed)" : ""}</> })),
  ].filter((x) => x.at).sort((a, b) => String(b.at).localeCompare(String(a.at)));

  // Measurements over time, from the signed notes, dated by the visit (a note can be signed days later). Not measured is a gap, never a zero.
  const F0 = ["iop_od", "iop_os", "va_sc_od", "va_cc_od", "va_sc_os", "va_cc_os"] as const;
  const measured = (p.notes ?? []).filter((n: any) => n.kind === "signed" && F0.some((k) => n.content?.findings?.[k] != null))
    .map((n: any) => ({ ...n.content.findings, id: n.note_id, at: String(p.encounters.find((e: any) => e.encounter_id === n.encounter_id)?.date_of_service ?? n.created_at),
      signed: String(n.created_at), amended: (p.notes ?? []).some((a: any) => a.kind === "amendment" && a.encounter_id === n.encounter_id) }))
    .sort((a: any, b: any) => a.at.localeCompare(b.at) || a.signed.localeCompare(b.signed));
  const num = (v: any) => (v == null || v === "" || isNaN(Number(v)) ? null : Number(v));
  const iop = measured.map((x: any) => ({ ...x, od: num(x.iop_od), os: num(x.iop_os) })).filter((x: any) => x.od != null || x.os != null);
  const vision = measured.filter((x: any) => F0.slice(2).some((k) => x[k] != null)).reverse();
  const age = p.dob ? Math.floor((Date.now() - new Date(p.dob).getTime()) / 3.15576e10) : null;
  const open = p.tasks.filter((t: any) => t.status === "open" && (role() !== "provider" || deskWork(t)));
  const asked = p.tasks.filter((t: any) => t.status !== "open" && t.resolution && ["order", "referral", "rx", "clinical", "letter", "call"].includes(t.kind));
  const ins = p.eligibility?.[0];
  const points = (k: "od" | "os") => iop.map((x: any, i: number) => ({ i, v: x[k] })).filter((q: any) => q.v != null)
    .map((q: any) => [10 + (580 * q.i) / Math.max(iop.length - 1, 1), 110 - (Math.min(Math.max(q.v, 5), 35) - 5) * 3.3]);
  // the physician sees what is open and due with the medical story (DoctorChart); the biller's items and what is over stay in the boxes
  const doctor = role() === "provider", recalls = (p.recalls ?? []).filter((r: any) => !doctor || !["due", "scheduled"].includes(r.status));
  const form = edit && <PatientDetails p={p} reload={load} close={() => setEdit(false)} done={(said) => { setMsg(said); load().finally(() => setEdit(false)); }} />;      // it closes with the new details on the page: opened again a moment earlier, it showed the old ones
  const both = <><OtherChart pid={id} rows={p.other_charts} mixed={p.mixed_up} /><Before p={p} /><Joined p={p} reload={load} /></>;
  const contact = <p className="muted" style={{ margin: "0 0 16px" }}>{[...CONTACT, ...SHOWN, ["language", "Language"]].filter(([k]) => p[k]).map(([k, l]) => `${l}: ${words(p[k])}`).join(" · ") || "No contact details yet."}</p>;
  const timeline = <div className="qlist">
          {ev.length === 0 && <p className="empty">Nothing yet.</p>}
          {ev.map((e, i) => <div key={i} className="li"><span className="tm" style={{ width: 84 }}>{day(e.at)}</span><div style={{ minWidth: 0 }}><b>{e.kind}</b> <span className="m">·</span> {e.title}{e.detail}</div></div>)}
        </div>;
  const boxes = <>
        {open.length > 0 && <div className="box"><h3>Open items</h3>
          {open.map((t: any) => <div key={t.task_id} className="kv2"><span>{t.kind}</span><span>{t.urgent && <span className="pill bad">urgent</span>} {t.title}{t.due_on ? ` · due ${t.due_on}` : ""}{t.detail && <span className="muted sm" style={{ display: "block", whiteSpace: "pre-line" }}>{t.detail}</span>}</span></div>)}</div>}
        {asked.length > 0 && <div className="box"><h3>Orders, referrals, letters and questions, closed</h3>
          {asked.map((t: any) => <div key={t.task_id} className="kv2"><span>{t.title}</span><span><span className={"pill " + (t.status === "done" ? "ok" : "warn")}>{t.kind === "referral" ? (t.status === "done" ? "report back" : "no report") : t.status === "done" ? "done" : "not done"} {day(t.done_at)}</span> {t.resolution}{t.detail && <span className="muted sm" style={{ display: "block", whiteSpace: "pre-line" }}>{t.detail}</span>}</span></div>)}</div>}
        {recalls.length > 0 && <div className="box"><h3>Recalls</h3>
          {recalls.map((r: any) => <div key={r.recall_id} className="kv2"><span>{r.reason}</span><span><span className={"pill " + (r.status === "due" ? "warn" : "")}>due {r.due_on} · {r.status === "due" ? "to book" : r.status}</span>{r.closed_reason && ` ${r.closed_reason}`}</span></div>)}</div>}
        {ins && <div className="box"><h3>Insurance</h3><div className="kv2"><span>{ins.plan_name ?? "Plan"}</span><span className={"pill " + (ins.active ? "ok" : "bad")}>{ins.active ? "active" : "not active"}</span></div>
          <div className="kv2"><span>Checked</span><span>{day(ins.checked_at ?? ins.created_at)}</span></div></div>}</>;
  return (
    <Shell wide crumb={<><a href={link("/patients")}>Patients</a><span aria-hidden="true">›</span><b>{p.last_name}, {p.first_name}</b></>}
      right={<>{!doctor && last && <button className="mini" onClick={() => go(`/summary?id=${last.encounter_id}`)}>Print last visit&apos;s summary</button>}{mayJoin() && <a className="btn mini" href={link(`/join?a=${id}`)}>Join with another chart</a>}{role() !== "biller" && !DEMO && <a className="btn mini" href={link(`/record?id=${id}`)}>Copy of the record</a>}{role() !== "biller" && !edit && <button className="mini" onClick={() => { setMsg(null); setEdit(true); }}>Edit details</button>}</>}>
      {doctor ? <DoctorChart p={p} id={id} load={load} top={<>{both}{form}<Msg m={msg} />{again}</>}>
        <details className="fold" data-testid="fold-rest"><summary>Closed orders and follow-ups, appointments, claims, insurance, contact</summary>{contact}<div className="boxes">{boxes}</div>{timeline}</details>
      </DoctorChart> : <div className="chartlay"><div style={{ minWidth: 0 }}>
        <div className="who2p"><span className="pav" aria-hidden="true">{p.first_name?.[0]}{p.last_name?.[0]}</span>
          <div><h1 className="nm">{p.last_name}, {p.first_name}</h1>
            <div className="meta">{age != null && `${age} y · `}sex {p.sex ?? "U"} · DOB {born(p.dob)}{p.phone ? ` · ${p.phone}` : ""} · ID {String(p.patient_id).slice(0, 8)}</div></div></div>
        <div className="tags">
          <LanguageChip p={p} ask />
          {(p.allergies ?? []).map((x: any) => <span key={x.allergy_id} className="chip bad">Allergy · {x.substance}{x.reaction ? ` (${x.reaction})` : ""}</span>)}
          {p.allergies?.length === 0 && (saidNone(p, "allergies") ? <span className="chip">No known allergies · asked {saidNone(p, "allergies").asked_on}</span> : <span className="chip warn">Allergies: none recorded</span>)}
          {(p.problems ?? []).filter((x: any) => x.status === "active").map((x: any) => <span key={x.problem_id} className="chip">{x.description}{x.eye && x.eye !== "NA" ? ` ${x.eye}` : ""}{x.code ? ` · ${x.code}` : ""}</span>)}
          {(p.medications ?? []).filter((x: any) => x.status === "active").map((x: any) => <span key={x.med_id} className="chip">{x.name}{x.eye && x.eye !== "NA" ? ` ${x.eye}` : ""}{x.sig ? ` ${x.sig}` : ""}<UseWords m={x} /></span>)}
        </div>
        {both}
        {p.calls && takesCalls() && !DEMO && <TakeCall pid={id} phone={p.phone} calls={p.calls} onSaved={load} />}
        {form || contact}
        <Msg m={msg} />{again}
        {hidden.length > 0 && <p className="muted" style={{ margin: "0 0 16px" }}>Your role does not see this patient&apos;s {hidden.join(", ")}.</p>}
        {p.notes && <div className="box" style={{ marginBottom: 16 }}><h3>Eye pressure over time <span className="r"><span className="od">OD</span> blue · <span className="os">OS</span> purple · line at 21</span></h3>
          {iop.length < 2 ? <p className="muted" style={{ margin: 0 }}>{iop.length ? `One signed pressure so far: OD ${iop[0].od ?? "not measured"} / OS ${iop[0].os ?? "not measured"} mmHg (${day(iop[0].at)}).` : "No signed pressures yet."} The trend appears after the second signed visit.</p> : <>
            <svg width="100%" height="120" viewBox="0 0 600 120" preserveAspectRatio="none" role="img" aria-label={`Eye pressure: ${iop.map((x: any) => `${day(x.at)} OD ${x.od ?? "not measured"} OS ${x.os ?? "not measured"}`).join("; ")}`}>
              <line x1="0" y1={110 - 16 * 3.3} x2="600" y2={110 - 16 * 3.3} stroke="#d36a4c" strokeDasharray="4 4" opacity=".6" />
              {([["od", "#3d6fc4"], ["os", "#8a54c9"]] as const).map(([k, color]) => <g key={k} stroke={color} data-testid={`iop-${k}`}>
                <polyline points={points(k).map((q: number[]) => q.join(",")).join(" ")} fill="none" strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
                {points(k).map((q: number[]) => <line key={q[0]} x1={q[0]} x2={q[0]} y1={q[1]} y2={q[1]} strokeWidth="8" strokeLinecap="round" vectorEffect="non-scaling-stroke" />)}</g>)}</svg>
            <div className="sm muted" style={{ display: "flex", justifyContent: "space-between" }}>{iop.map((x: any, i: number) => <span key={i}>{day(x.at)} · {x.od ?? "–"}/{x.os ?? "–"}{x.amended ? " *" : ""}</span>)}</div></>}
        </div>}
        {vision.length > 0 && <div className="box" style={{ marginBottom: 16 }} data-testid="vision"><h3>Vision over time</h3>
          <div style={{ overflowX: "auto" }}><table><thead><tr><th>Visit</th><th>OD without</th><th>OD corrected</th><th>OS without</th><th>OS corrected</th></tr></thead>
            <tbody>{vision.map((x: any) => <tr key={x.id}><td>{day(x.at)}{x.amended ? " *" : ""}</td>{F0.slice(2).map((k) => <td key={k}>{x[k] ?? <span className="muted">–</span>}</td>)}</tr>)}</tbody></table></div></div>}
        {[...iop, ...vision].some((x: any) => x.amended) && <p className="muted small">* This visit&apos;s note was amended after signing: the numbers are as signed, read the amendment in the timeline.</p>}
        <h2 style={{ margin: "4px 0 10px" }}>Timeline</h2>
        {timeline}
      </div>
      <aside className="chartside">
        {["frontdesk", "biller", "admin"].includes(role() ?? "") && <div className="box"><Account pid={id} copay={ins?.active && !p.second_payer_id && day(ins.checked_at) === day(new Date().toISOString()) ? ins.copay : null} /></div>}
        {p.calls?.some((c: any) => c.answers.length || c.state === "answered") && <div className="box"><CallHistory calls={p.calls} /></div>}
        {boxes}
        {p.allergies && <div className="box"><ChartLists pid={id} lists={p} canStop={!p.sections} onChange={load} /></div>}
        {p.treatments && <div className="box"><TreatmentsBox pid={id} rows={p.treatments} onChange={load} provider={false} /></div>}
        {p.imaging && <div className="box"><ImagingPanel pid={id} changed={load} canUpload={role() === "technician"} canRemove={role() === "admin"} /></div>}
        {role() === "admin" && <div className="box"><ChartAccess pid={id} /></div>}
      </aside></div>}
    </Shell>
  );
}
