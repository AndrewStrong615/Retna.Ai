"use client";
// The page a patient takes home, written from the signed note (backend/app/summary.py). Nobody types anything here: whoever stands with the patient
// reads what is still missing (the yellow box, not on the paper) and presses Print. What was printed is kept, so a later correction can be told to the patient.
import { useEffect, useRef, useState } from "react";
import { api, errText, link, role } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";
import "./summary.css";
import { TryAgain } from "@/components/TryAgain";

const STATUS: Record<string, string> = { "Ask us": "ASK US", "Read this": "READ THIS", Stop: "STOP" };

function List({ title, lines }: { title: string; lines: (string | null | undefined)[] }) {
  const some = lines.filter(Boolean);
  return some.length ? <section><h2>{title}</h2><ul>{some.map((x, i) => <li key={i}>{x}</li>)}</ul></section> : null;
}

export default function SummaryPage() {
  const [s, setS] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState("");   // why it could not be loaded
  const id = useRef(""), version = useRef(""), paper = useRef<HTMLElement>(null);
  // only a page that was just written down as printed comes out of the printer (see summary.css): from the browser's own menu it would be the page as it was when it was opened
  // for three minutes: the browser says "printing is over" (afterprint) too early on an iPad, and sometimes never
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const ready = (on: boolean) => { clearTimeout(timer.current); paper.current?.classList.toggle("ready", on); if (on) timer.current = setTimeout(() => ready(false), 180000); };
  const load = async () => {
    try { const x = await api(`/encounters/${id.current}/summary`); if (x.content.version !== version.current) ready(false); version.current = x.content.version; setS(x); setLost(""); }
    catch (x) { setLost(errText(x)); }
  };
  // what the patient gets is written down before the paper comes out; a page that has changed meanwhile is not printed
  const keep = async () => {
    try { await api(`/encounters/${id.current}/summary/printed`, { body: { version: version.current } }); return true; }
    catch (x: any) { setMsg({ text: errText(x), cls: "bad" }); if (x?.status === 409) await load(); return false; }
  };
  useEffect(() => {
    id.current = new URLSearchParams(location.search).get("id") ?? ""; void load();
    return () => clearTimeout(timer.current);
  }, []);
  const print = async () => {
    if (busy) return;
    setBusy(true); setMsg(null);
    if (await keep()) { ready(true); window.print(); await load(); }
    setBusy(false);
  };
  const again = <TryAgain what={s ? "This page could not be refreshed." : "The page could not be loaded."} err={lost} again={load} />;
  if (!s) return <Shell crumb={<b>Take-home page</b>}>{!lost && <p className="muted">Loading...</p>}{again}</Shell>;
  const c = s.content, desk = role() === "frontdesk";
  return (
    <Shell crumb={<><a href={link(desk ? "/schedule" : `/patient?id=${s.patient_id}`)}>{desk ? "Schedule" : "Patient"}</a><span aria-hidden="true">›</span><b>Take-home page</b></>}>
      <div className="noprint">
        <h1>Take-home page for {c.patient}</h1>
        <Msg m={msg} />{again}
        {s.printed?.out_of_date && <p className="warn" data-testid="out-of-date"><b>The page printed on {s.printed.on} is out of date.</b> Tell the patient what is different and give them this one.</p>}
        {s.tell.length > 0 && <div className="callout" data-testid="tell"><b>Before the patient leaves</b><ul>{s.tell.map((t: string) => <li key={t}>{t}</li>)}</ul>{c.glasses?.state === "newer" && <a href={link(`/summary?id=${c.glasses.visit}`)} className="btn" data-testid="newer-glasses">Open the page with the newer glasses prescription</a>}</div>}
        <div className="row summaryacts"><button className="primary" disabled={busy} onClick={() => void print()}>Print</button>
          <span className="muted" data-testid="printed">{s.printed ? `Last printed on ${s.printed.on} by ${s.printed.by}.` : "Written from the signed note. Not printed yet."}</span></div>
      </div>
      <p className="paperonly">Nothing was printed. Press the Print button on the page: it checks that the page is still right.</p>
      <article ref={paper} className="summary" aria-label="The take-home page" data-testid="summary">
        <header><div><b>{c.clinic}</b>{c.address && <div>{c.address}</div>}</div>{c.phone && <b className="phone">{c.phone}</b>}</header>
        <h1>Your eye visit on {c.visit}</h1>
        <p className="who">{c.patient}, born {c.dob}. Seen by {c.physician}.{c.interpreter && <> <b>Interpreter needed: {c.interpreter}.</b></>}</p>
        {c.glasses?.state === "withdrawn" && <section className="fix" data-testid="rx-withdrawn"><h2>Your glasses prescription was withdrawn</h2><p>If you have a copy of the one from this visit, do not use it, and no glasses numbers anywhere else on this page. Ask us about a new one.</p></section>}
        {c.glasses?.moved && c.glasses.state !== "withdrawn" && <section className="fix" data-testid="rx-moved"><h2>Your glasses prescription was changed after your visit</h2><p>{c.glasses.state ? "Glasses numbers in your doctor's words on this page do not count any more." : "Only the prescription on its own sheet counts. Glasses numbers in your doctor's words on this page do not count any more."}</p></section>}
        {c.corrections.length > 0 && <section className="fix" data-testid="fix"><h2>Corrected after your visit</h2>{c.corrections.map((x: any, i: number) => <p key={i}>{x.day}: {x.text}</p>)}
          <p>Where this is different from the rest of the page, this counts.</p></section>}
        {c.plan && <section data-testid="plan"><h2>What your doctor wrote</h2><p className="plan">{c.plan}</p></section>}
        <section><h2>Your medicines</h2>
          {c.newer_visit ? <p><b>Your medicines may have changed since.</b> Follow the page of your visit on {c.newer_visit}.</p> : <>
            {c.plan && c.medicines.length > 0 && <p>This is the list on your chart. Your doctor&apos;s words above count more: if the list says something else, ask us before you leave.</p>}
            {c.medicines.length > 0 ? <table data-testid="medicines"><thead><tr><th>Medicine</th><th>Which eye</th><th>How to use it</th><th>Today</th></tr></thead>
              <tbody>{c.medicines.map((m: any, i: number) => <tr key={i} className={m.status === "Stop" ? "stop" : ""}><td><b>{m.name}</b></td><td>{m.eye}</td>
                <td>{m.status === "Stop" ? <b>Do not use it any more</b> : m.how}{m.corrected && <div className="was"><b>Read the correction above first.</b></div>}{m.was && <div className="was">{m.was}</div>}</td><td className="st">{STATUS[m.status] ?? m.status}</td></tr>)}</tbody></table>
              : <p>No medicine is listed for this visit. If your doctor spoke of one, ask us before you leave.</p>}
            {c.also_named.length > 0 && <p><b>Your doctor&apos;s plan also speaks of {c.also_named.join(", ")}. Ask us before you leave whether to use it, and how.</b></p>}
            {c.more_in_plan.length > 0 && <p><b>Your doctor&apos;s plan also says: {c.more_in_plan.join(" ")}</b> If you are not sure which medicine that is, ask us before you leave.</p>}
            {c.which_stops && <p><b>One of your medicines is stopped. Ask us which one before you leave.</b></p>}
            {c.other_medicines.length > 0 && <p>Also on your list, not changed by us: {c.other_medicines.join(", ")}.</p>}</>}
        </section>
        <List title="Done at this visit" lines={c.done.map((d: any) => d.name + (d.drug ? `: ${d.drug}` : ""))} />
        <List title="Diagnosis" lines={c.diagnoses} />
        <List title="Your next visit" lines={[c.follow_up && `Your doctor wrote: ${c.follow_up}`, ...c.visits, ...c.to_book]} />
        <List title="Tests and referrals still to come" lines={c.orders} />
        <section className="call"><h2>Questions, or something gets worse</h2><p>{c.phone ? <>Call {c.clinic}: <b>{c.phone}</b></> : <>Contact {c.clinic}.</>}</p></section>
        <footer>Written from the visit note signed by {c.physician}.{/\bO[DSU]\b/.test(JSON.stringify([c.medicines, c.plan, c.corrections, c.follow_up, c.orders])) && " OD = right eye, OS = left eye, OU = both eyes."}</footer>
        {c.glasses && !c.glasses.state && <section className="rx" data-testid="rx-sheet">
          <header><div><b>{c.clinic}</b>{c.address && <div>{c.address}</div>}</div>{c.phone && <b className="phone">{c.phone}</b>}</header>
          <h1>Prescription for eyeglasses</h1>
          <p className="who">{c.patient}, born {c.dob}. Eyes examined on {c.visit}. <b>Good until {c.glasses.until}.</b>{c.glasses.written && <> Written on {c.glasses.written}{c.glasses.replaces && "; it replaces any older copy"}.</>}</p>
          <table><thead><tr>{["", "Sphere", "Cylinder", "Axis", "Prism", "Add"].map((x) => <th key={x}>{x}</th>)}</tr></thead>
            <tbody>{c.glasses.eyes.map((r: string[]) => <tr key={r[0]}>{r.map((x, i) => <td key={i}>{i ? x || <span className="was">none</span> : <b>{x}</b>}</td>)}</tr>)}</tbody></table>
          {c.glasses.notes && <p>{c.glasses.notes}</p>}
          <p>Prescribed and signed electronically by {c.physician}.</p>
          <p>This prescription is yours. You can have your glasses made wherever you like. It is not for contact lenses.</p>
          <div className="slip" data-testid="rx-slip"><b>For the clinic&apos;s file. Keep it for three years.</b>
            <p>I was given a copy of my eyeglass prescription after my eye exam on {c.visit}.</p>
            <p>{c.patient}, born {c.dob}</p>
            <div className="lines"><span>Patient&apos;s signature</span><span>Date</span></div></div>
        </section>}
      </article>
    </Shell>
  );
}
