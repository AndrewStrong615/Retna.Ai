"use client";
// The physician's chart: the medical story first (allergies, medications, problems, numbers per eye, the last visit and its plan, treatments, what is open), then one
// row per visit with what was done and seen there. Rare buttons wait behind one "Edit" per box; billing, insurance and closed items are folded in `children`.
import { useRef, useState } from "react";
import { DEMO, link } from "@/lib/api";
import { born } from "@/lib/people";
import { ageOf, clock, dateWords } from "@/lib/time";
import { daysBetween, EYE_WORDS, span, what, type Given } from "@/lib/encounter/treatments";
import { CallHistory, DoctorCalls } from "./Calls";
import { ChartLists } from "./ChartLists";
import { AskChart } from "./encounter/AskChart";
import { FollowUps, LastVisit } from "./encounter/Context";
import { notPrinted, rxLine } from "./encounter/Glasses";
import { EyeB, Measurements } from "./encounter/Header";
import { ImagingPanel, KINDS } from "./Imaging";
import { LanguageChip } from "./Language";
import { DoneAt, TreatmentHistory, TreatmentsBox } from "./Treatments";
import { EYE } from "./Shell";
import { NextTime } from "./encounter/NextTime";
import "./encounter/encounter.css";

const NUMBERS: [string, string][] = [["va_sc", "Vision sc"], ["va_cc", "Vision cc"], ["iop", "Pressure"]];
// money is not the physician's: these stand in the last fold (app/patient/page.tsx), everything else that is open with the medical story
export const deskWork = (t: any) => t.role === "biller" || t.kind === "insurance";
export const ScanName = ({ i }: { i: any }) => <><a href={link(`/imaging?id=${i.study_id}`)}>{KINDS[i.kind] ?? i.kind}</a> {EYE(i.eye === "unknown" ? "eye unknown" : i.eye)}{i.kind === "outside_report" && i.description ? ` ${i.description}` : ""}</>;
const unread = (i: any) => !i.read_outdated_at && !i.interpretation && !i.no_images_reason && !i.no_images_left;
export const ScanState = ({ i }: { i: any }) => i.read_outdated_at ? <span className="chip bad">read out of date: re-review needed</span>
  : i.interpretation ? <>· read{i.read_after_signing ? ` after signing, ${new Date(i.reviewed_at).toLocaleDateString()}` : ""}: {i.interpretation}</>
    : i.no_images_reason ? <span className="chip">no images left: closed without a read</span> : i.no_images_left ? <span className="chip">no images left, never read</span> : <span className="chip warn">not read</span>;
// what nobody has read stands on one line with one mark, every other scan on its own with its read
// `taken`: the scan's own day where it is not the day of its row (an old scan brought along is not today's finding)
const Scans = ({ list, taken }: { list: any[]; taken?: (i: any) => string | false }) => { const open = list.filter(unread), name = (i: any) => { const d = taken?.(i); return <><ScanName i={i} />{d ? <b> taken {dateWords(d)}</b> : !i.study_at && !i.study_local && i.kind !== "outside_report" && <span className="muted"> date not recorded</span>}</>; }; return <>
  {list.filter((i) => !unread(i)).map((i) => <div key={i.study_id}>{name(i)} <ScanState i={i} /></div>)}
  {open.length > 0 && <div>{open.map((i, n) => <span key={i.study_id}>{n > 0 && ", "}{name(i)}</span>)} <ScanState i={open[0]} /></div>}</>; };

// A box to read, and its buttons behind one "Edit" (first in the page order: Tab goes on into what it opened)
function Editable({ name, children }: { name: string; children: (edit: boolean) => React.ReactNode }) {
  const [on, setOn] = useState(false), box = useRef<HTMLDivElement>(null), typed = useRef(false);
  const done = () => {
    if (box.current!.querySelector("[aria-busy=true]")) { if (confirm("Still being saved: it is not known yet whether that worked. Close it anyway?")) setOn(false); return; }   // closed, a failure would not be seen
    if (!typed.current || ![...box.current!.querySelectorAll("input")].some((i) => i.value.trim()) || confirm("What you typed here is not saved. Close it anyway?")) setOn(false);
  };
  return <div className="editable" ref={box} onInput={() => { typed.current = true; }}>
    <button className="link" aria-label={`${on ? "Done editing" : "Edit"} ${name}`} onClick={on ? done : () => { typed.current = false; setOn(true); }}>{on ? "Done" : "Edit"}</button><div key={String(on)}>{children(on)}</div></div>;
}

export function DoctorChart({ p, id, load, top, children }: { p: any; id: string; load: () => void; top: React.ReactNode; children: React.ReactNode }) {
  const [again, setAgain] = useState<any>(null);   // an answered call the doctor wants to answer anew
  const dayOf = (s: string | Date) => new Date(s).toLocaleDateString("en-CA"), today: string = p.today ?? dayOf(new Date());   // the clinic's day, not this computer's: a treatment of "tomorrow" is not shown (the demo has no clinic)
  const given: Given[] = p.treatments.filter((t: Given) => !t.removed_at);
  const amendments = (eid: string) => p.notes.filter((n: any) => n.kind === "amendment" && n.encounter_id === eid).sort((a: any, b: any) => a.version - b.version).map((n: any) => ({ at: n.created_at, text: `${n.content.text}${n.content.billing_codes ? ` (confirmed for billing: ${n.content.billing_codes.join(", ")})` : ""}` }));
  // signed visits, newest first: dated by the visit, not by when it was signed
  const signed: any[] = p.encounters.flatMap((e: any) => { const n = p.notes.find((x: any) => x.kind === "signed" && x.encounter_id === e.encounter_id);
    return n ? [{ ...n.content.findings, encounter_id: e.encounter_id, date_of_service: String(e.date_of_service).slice(0, 10), at: e.signed_at ?? n.created_at, amendments: amendments(e.encounter_id), amended: amendments(e.encounter_id).length > 0 }] : []; })
    .sort((a: any, b: any) => b.date_of_service.localeCompare(a.date_of_service) || String(b.at).localeCompare(String(a.at)));
  const last = signed[0], measured = signed.filter((v) => NUMBERS.some(([k]) => v[k + "_od"] != null || v[k + "_os"] != null)), now = measured[0];
  const tasks = p.tasks.filter((t: any) => t.status === "open" && !deskWork(t)), due = p.recalls.filter((r: any) => ["due", "scheduled"].includes(r.status));

  const ids = new Set(p.encounters.map((e: any) => e.encounter_id)), alone = (x: any) => !ids.has(x.encounter_id);
  const scanDay = (i: any) => (i.study_at ? dayOf(i.study_at) : String(i.study_local ?? dayOf(i.created_at)).slice(0, 10));
  const scans = new Map<string, any[]>();
  for (const i of p.imaging.filter(alone)) scans.set(scanDay(i), [...(scans.get(scanDay(i)) ?? []), i]);
  const visits = [...p.encounters].sort((a: any, b: any) => String(b.date_of_service).localeCompare(String(a.date_of_service)) || String(b.signed_at ?? "~").localeCompare(String(a.signed_at ?? "~")));   // not signed yet = newest
  let above: string | null = null;   // the assessment of the visit before: the same words again stand there too, only quieter
  const rows: { at: string; key: string; body: React.ReactNode; href?: string; say?: string }[] = [
    ...visits.map((e: any) => { const v = signed.find((x) => x.encounter_id === e.encounter_id), same = !!v?.assessment_text && v.assessment_text === above; if (v?.assessment_text) above = v.assessment_text;
      return { at: String(e.date_of_service).slice(0, 10), key: e.encounter_id, href: link(`/visit?id=${e.encounter_id}`), say: `Visit of ${dateWords(String(e.date_of_service).slice(0, 10))}: ${v?.assessment_text ?? e.chief_complaint ?? e.status}`, body: <>
        <div>{same ? <span className="muted">{v!.assessment_text}</span> : v?.assessment_text ? <b>{v.assessment_text}</b> : <>{e.chief_complaint ?? "Visit"}</>}{!["signed", "billed"].includes(e.status) && <> <span className="pill">{p.appointments.some((a: any) => a.encounter_id === e.encounter_id && a.status === "left") ? "patient left" : e.status}</span></>}</div>
        {v?.amendments.map((a: any) => <div key={a.at}><b>Amended {dateWords(a.at)}:</b> {a.text}</div>)}
        <DoneAt rows={given} encounterId={e.encounter_id} />
        <Scans list={p.imaging.filter((i: any) => i.encounter_id === e.encounter_id)} taken={(i) => scanDay(i) !== String(e.date_of_service).slice(0, 10) && scanDay(i)} />
        {p.prescriptions.filter((r: any) => r.encounter_id === e.encounter_id).map((r: any) => <div key={r.rx_id}>{r.kind === "contacts" ? "Contacts" : "Glasses"} Rx{r.withdrawn ? " withdrawn" : <>{r.kind === "glasses" && <> <EyeB eye="OD" /> {rxLine(r.od)} <EyeB eye="OS" /> {rxLine(r.os)}</>}, expires {dateWords(r.expires_on)}{notPrinted(r.standing) && <span className="warn">. {notPrinted(r.standing)}</span>}</>}</div>)}</> }; }),
    ...[...scans].map(([at, list]) => ({ at, key: "scans" + at, body: <><span className="muted">Without a visit</span><Scans list={list} /></> })),
    ...given.filter(alone).map((t) => ({ at: t.done_on, key: t.treatment_id, body: <>Done elsewhere: {what(t)} {EYE(t.eye)} {t.note && <span className="muted">{t.note}</span>}</> })),
    ...p.appointments.filter((a: any) => ["scheduled", "no-show"].includes(a.status)).map((a: any) => ({ at: dayOf(a.starts_at), key: a.appointment_id, body: <>Appointment{a.status === "scheduled" && ` ${clock(a.starts_at)}`}{a.reason && ` · ${a.reason}`} <span className={"pill" + (a.status === "no-show" ? " warn" : "")}>{a.status}</span></> })),
  ].sort((a, b) => b.at.localeCompare(a.at));

  return (
    <><div className="ws"><div className="paper dchart" data-testid="doctor-chart">
      <header className="head"><div className="who2"><span className="pav" aria-hidden="true">{p.first_name?.[0]}{p.last_name?.[0]}</span>
        <div className="whom"><div className="nmline"><h1>{p.first_name} {p.last_name}</h1><span className="meta">{[p.dob && `${ageOf(p.dob)} y`, p.sex && p.sex !== "U" && `sex ${p.sex}`, `DOB ${born(p.dob)}`, p.phone, `ID ${String(p.patient_id).slice(0, 8)}`].filter(Boolean).join(" · ")}</span></div></div></div>
        <LanguageChip p={p} ask /></header>
      {top}
      {p.calls && !DEMO && <DoctorCalls patient={id} answered={load} again={again} />}
      <AskChart patient={id} name={p.first_name} />
      {(p.next_time ?? []).length > 0 && <NextTime rows={p.next_time} visit={null} today={today} provider change={load} reload={load} />}
      <section className="known3" aria-label="Allergies, medications, problems"><Editable name="allergies, medications and problems">{(edit) => <ChartLists pid={id} lists={p} edit={edit} onChange={load} />}</Editable></section>
      {now ? <section aria-label="Measurements" data-testid="measurements">
        <Measurements chart edit={{ pid: id, done: load }} enc={{ findings: now, encounter_id: now.encounter_id, date_of_service: now.date_of_service, notes: now.amended ? [{ kind: "amendment" }] : [], context: { trend: measured.slice(1), treatments: given, pressure: p.pressure } }} />
        <details><summary>All numbers, {measured.length} visit{measured.length === 1 ? "" : "s"}</summary><div className="wide" tabIndex={0} role="region" aria-label="All numbers"><table data-testid="numbers"><thead>
          <tr><th rowSpan={2} scope="col">Visit</th>{["OD", "OS"].map((e) => <th key={e} colSpan={3} scope="colgroup">{EYE_WORDS[e]}</th>)}</tr>
          <tr>{["od", "os"].flatMap((e) => NUMBERS.map(([k, l]) => <th key={k + e} scope="col">{l}</th>))}</tr></thead>
          <tbody>{measured.map((v) => <tr key={v.encounter_id}><td>{dateWords(v.date_of_service)}{v.amended && " *"}</td>{["_od", "_os"].flatMap((e) => NUMBERS.map(([k]) => <td key={k + e}>{v[k + e] ?? <span className="muted">–</span>}</td>))}</tr>)}</tbody></table></div>
          {measured.some((v) => v.amended) && <p className="muted small">* This visit&apos;s note was amended after signing: the numbers are as signed, read the amendment below.</p>}</details>
      </section> : <p className="muted">No signed measurements yet.</p>}
      <section className="ctx wide" aria-label="Where things stand">
        {last && <LastVisit last={last} ago={daysBetween(last.date_of_service, today)} />}
        <section data-testid="ctx-treatments"><Editable name="treatments">{(edit) => edit ? <TreatmentsBox pid={id} rows={p.treatments} onChange={load} provider />
          : <><h3>Treatments</h3><TreatmentHistory rows={given} visit={{ encounter_id: "", date_of_service: today }} /></>}</Editable></section>
        {due.length > 0 && <FollowUps recalls={due} alerts={due.filter((r: any) => r.status === "due" && r.due_on < today).map((r: any) => ({ id: "cds:recall:" + r.recall_id }))} />}
        <CallHistory calls={p.calls} change={(c) => { setAgain({ ...c, first_name: p.first_name, last_name: p.last_name, language: p.language, needs_interpreter: p.needs_interpreter, mine: true }); scrollTo({ top: 0 }); }} />
        {tasks.length > 0 && <section className="line"><h3>Still open</h3>{tasks.map((t: any) => <div key={t.task_id} className="item">{t.urgent && <span className="pill bad">urgent</span>} {t.title}{t.due_on && ` · due ${dateWords(t.due_on)}`} <span className="src">{t.kind} · {t.role}</span>
          {t.detail && <div className="src" style={{ whiteSpace: "pre-line" }}>{t.detail}</div>}</div>)}</section>}
      </section>
      <section aria-label="Visits" className="visits" data-testid="visits"><h2>Visits</h2>
        {rows.length === 0 && <p className="muted">Nothing yet.</p>}
        {rows.map((r) => <div key={r.key} className="visit">{r.href ? <a href={r.href} aria-label={r.say}>{dateWords(r.at)}</a> : <span>{dateWords(r.at)}</span>}<div>{r.body}</div></div>)}</section>
    </div></div>
    <details className="fold" data-testid="fold-images"><summary>Images: show, compare, add or remove</summary><ImagingPanel pid={id} changed={load} canUpload canRemove /></details>
    {children}</>
  );
}
