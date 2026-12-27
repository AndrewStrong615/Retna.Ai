"use client";
// A note for work or school, or the facts for the insurer, written from the signed note (backend/app/papers.py). The front desk prints it and says how it went; nothing is sent from
// here. Days or an eye that nobody said are written down here, after asking the physician. Once it has gone the page shows the paper as it went.
import { useEffect, useState } from "react";
import { api, errText, link, role } from "@/lib/api";
import { addDays } from "@/lib/encounter/papers";
import { askBeforeLeaving } from "@/lib/keys";
import { day, Msg, Shell } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";
import "../letter/letter.css";
import "./paper.css";

const full = (s: string) => new Date(s.slice(0, 10) + "T12:00:00").toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric" });
const short = (s: string) => new Date(s.slice(0, 10) + "T12:00:00").toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric" });
const HOW: Record<string, string> = { "given to the patient": "Given to the patient", mailed: "Mailed", faxed: "Faxed", "sent another way": "Another way" };

export default function PaperPage() {
  const [id, setId] = useState("");
  const [p, setP] = useState<any>(null);
  const [printed, setPrinted] = useState(false), [stale, setStale] = useState(false), [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState("");   // why it could not be loaded
  const load = async (i: string) => { try { setP(await api(`/papers/${i}`)); setLost(""); } catch (x) { setLost(errText(x)); } };
  useEffect(() => { const i = new URLSearchParams(location.search).get("id") ?? ""; setId(i); void load(i); }, []);
  const open = p && !p.given_at && p.task_status === "open";
  useEffect(() => askBeforeLeaving(() => open && printed ? "Nobody has written down yet how this paper went out, so it stays on the task list. Leave anyway?" : ""), [open, printed]);
  const save = async (path: string, body: unknown, done: string) => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try { await api(`/papers/${id}/${path}`, { body }); setPrinted(false); setStale(false); setMsg({ text: done, cls: "ok" }); await load(id); }
    catch (x: any) { setMsg({ text: errText(x), cls: "bad" }); if (x?.status === 409) { setPrinted(false); setStale(true); await load(id); } }
    setBusy(false);
  };
  const again = <TryAgain what={p ? "This page could not be refreshed." : "The paper could not be loaded."} err={lost} again={() => load(id)} />;
  if (!p) return <Shell crumb={<b>Paper</b>}>{!lost && <p className="muted">Loading...</p>}{again}</Shell>;
  const c = p.content, back = role() === "provider" ? `/visit?id=${p.encounter_id}` : "/tasks", asked = p.kind === "work" ? !p.days : !p.eye;
  return (
    <Shell crumb={<><a href={link(back)}>{role() === "provider" ? "Visit" : "Tasks"}</a><span aria-hidden="true">›</span><b>{p.label}</b></>}>
      <div className="noprint">
        <h1>{p.corrects ? "Corrected: " : ""}{p.label}</h1>
        <Msg m={msg} />{again}
        {p.given_at ? <p data-testid="paper-state"><b>{HOW[p.how]}</b> on {full(day(p.given_at))}, noted by {p.given_by_name}. This is the paper as it went. <button className="mini" onClick={() => window.print()}>Print a copy</button></p>
          : !open ? <p data-testid="paper-state">Not given. {p.resolution}</p> : <>
          {p.ask && <p className="warn" data-testid="ask-first"><b>Ask the physician first.</b> {p.task_detail}</p>}
          {p.said && !p.task_detail?.includes(p.said) && <p className="muted">The note says: <q>{p.said}</q></p>}
          {(p.ask || asked) && <Told p={p} busy={busy} save={(b) => void save("told", b, "Written down. Now print it.")} />}
          {p.blocked && <p className="warn" data-testid="blocked">{p.blocked}</p>}
          {c && !p.ask && <><div className="row letteracts" role="group" aria-label="Print, then say how it went">
            <button className="primary" disabled={busy} onClick={() => { setPrinted(true); setStale(false); window.print(); }}>Print</button>
            <span className="muted">{stale ? "print it again, then say how it went out:" : "then say how it went out:"}</span>
            {Object.entries(HOW).map(([k, t]) => <button key={k} disabled={busy || stale} onClick={() => void save("given", { how: k, version: c.version }, "Written down. The task is closed.")}>{t}</button>)}
          </div></>}
          {c?.missing?.length > 0 && <div className="warn" data-testid="missing"><b>Not in the record</b> (this list is not printed):<ul>{c.missing.map((x: string) => <li key={x}>{x}</li>)}</ul></div>}
          <p className="muted small">{p.kind === "insurer" && "Fill in the insurer's own form from it. "}Nothing is sent from here. Not needed any more? Close it on the <a href={link("/tasks")}>Tasks page</a> with the reason.</p></>}
      </div>
      {c && (c.kind === "work" ? <WorkNote c={c} p={p} /> : <Sheet c={c} p={p} />)}
    </Shell>
  );
}

/** What the physician answered: for which days, or for which eye. */
function Told({ p, busy, save }: { p: any; busy: boolean; save: (b: unknown) => void }) {
  const d = p.date_of_service.slice(0, 10), [a, setA] = useState(p.starts?.slice(0, 10) ?? d), [b, setB] = useState(p.ends?.slice(0, 10) ?? ""), [limits, setLimits] = useState(true);
  const say = (x: object) => save({ ...x, limits });
  if (p.kind === "insurer") return <div className="paperpick" role="group" aria-label="The physician said: which eye"><span>The physician said:</span>
    {[["OD", "Right eye"], ["OS", "Left eye"], ["OU", "Both eyes"]].map(([k, t]) => <button key={k} disabled={busy} onClick={() => save({ eye: k })}>{t}</button>)}</div>;
  return <div className="paperpick" role="group" aria-label="The physician said: which days"><span>The physician said:</span>
    <button disabled={busy} onClick={() => say({ days: "visit only" })}>Only that they were here</button>
    <label>Excused from <input type="date" value={a} min={addDays(d, -14)} max={addDays(d, 100)} onChange={(e) => setA(e.target.value)} /></label>
    <label>to <input type="date" value={b} min={a} max={addDays(d, 100)} onChange={(e) => setB(e.target.value)} /></label>
    <button disabled={busy || !a || !b || b < a} onClick={() => say({ days: "dates", starts: a, ends: b })}>Write these days</button>
    {p.limits.length > 0 && <label><input type="checkbox" checked={limits} onChange={(e) => setLimits(e.target.checked)} /> with the limits: {p.limits.join("; ")}</label>}</div>;
}

const Head = ({ c, p }: { c: any; p: any }) => <><header><b>{c.clinic}</b>{c.clinic_address && <div>{c.clinic_address}</div>}</header><p>{full(c.date)}</p>
  {p.corrects && <p><b>Corrected. This replaces our paper of {full(p.corrects_given_on)}.</b></p>}</>;

function WorkNote({ c, p }: { c: any; p: any }) {
  return <article className="letter" aria-label="The paper" data-testid="paper"><Head c={c} p={p} />
    <p>To whom it may concern</p>
    {c.lines.map((x: string, i: number) => <p key={i}>{x}</p>)}
    <footer><p className="signline">{c.physician}<br />{c.clinic}</p></footer></article>;
}

const Rows = ({ title, head, rows }: { title: string; head: string[]; rows: (string | null)[][] }) => rows.length ? <section><h2>{title}</h2>
  <table><thead><tr>{head.map((x) => <th key={x}>{x}</th>)}</tr></thead><tbody>{rows.map((r, i) => <tr key={i}>{r.map((x, j) => <td key={j}>{x}</td>)}</tr>)}</tbody></table></section> : null;

function Sheet({ c, p }: { c: any; p: any }) {
  const star = c.eyes.some((e: any) => e.measured.some((m: any) => m.corrected));
  return <article className="letter" aria-label="The paper" data-testid="paper"><Head c={c} p={p} />
    <h1>Facts from the record about {c.drug}{c.eye ? `, ${c.eye}` : ""}</h1>
    <p>Patient: {c.patient}, born {full(c.dob)}<br />Insurer: {c.insurer ?? "not on file"}, member number {c.member ?? "not on file"}<br />Physician: {c.physician}, NPI {c.npi ?? "not on file"}<br />Visit of {full(c.visit)}. As the record stood on {full(c.as_of)}.</p>
    {c.eyes.map((e: any) => <div key={e.eye}><h2 className="eyehead">{e.eye[0].toUpperCase() + e.eye.slice(1)}</h2>
      <Rows title="Diagnoses in signed notes" head={["Code", "Diagnosis", "First and last visit with it"]} rows={e.diagnoses.map((d: any) => [d.code, d.name, d.first === d.last ? short(d.first) : `${short(d.first)} to ${short(d.last)}, ${d.visits} visits`])} />
      <Rows title="Vision and pressure" head={["Day", "Vision with correction", "Without", "Pressure"]} rows={e.measured.map((m: any) => [short(m.day) + (m.corrected ? "*" : ""), m.cc, m.sc, m.iop])} />
      <Rows title="Treatments given" head={["Day", "Treatment"]} rows={e.treatments.map((t: any) => [short(t.day), t.text])} />
      <Rows title={c.purpose ? `Other ${c.purpose}, and those of the same kind on the medication list` : `${c.drug} on the medication list`} head={["From", "To", "What", "Reason written for stopping"]}
        rows={e.tried.map((t: any) => [t.first_known ? short(t.first) : `before ${short(t.first)}`, t.last ? short(t.last) : "still listed", t.text, t.why])} />
      <Rows title="What the signed notes say about how it went" head={["Visit", "In the words of the note"]} rows={e.said.map((s: any) => [short(s.day), `“${s.text}”${s.no_eye ? " (names no eye)" : ""}`])} />
      <Rows title="Reads of scans" head={["Day", "Scan", "In the words of the read"]} rows={e.reads.map((r: any) => [short(r.day), r.what, `“${r.text}”`])} /></div>)}
    {c.corrections.length > 0 && <Rows title="Corrections written to signed notes" head={["Visit", "Written", "Correction"]} rows={c.corrections.map((x: any) => [short(x.day), short(x.written), x.text])} />}
    {star && <p className="fine">* the note of that day was corrected later: see the corrections.</p>}
    <footer><p className="fine">Taken from the clinic&apos;s own record. It states what is on file and draws no conclusion. Confidential medical information for the insurer named above. If it reached you by mistake, please tell the clinic and destroy it.</p></footer></article>;
}
