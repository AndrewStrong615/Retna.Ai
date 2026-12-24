"use client";
// One letter to another doctor, written from the signed note (backend/app/letters.py). The front desk checks who it goes to, prints it and says how it
// went; nothing is sent from here. Once that is recorded the page shows the letter as it went.
import { useEffect, useRef, useState } from "react";
import { api, errText, go, link, role } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { day, Msg, Shell } from "@/components/Shell";
import "./letter.css";
import { TryAgain } from "@/components/TryAgain";

// with the year, always: paper is read later
const full = (s: string) => new Date(s.slice(0, 10) + "T12:00:00").toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric" });
const HOW = { mailed: "Mailed", faxed: "Faxed", "given to the patient": "Given to the patient", "sent another way": "Another way" };

export default function LetterPage() {
  const [id, setId] = useState("");
  const [l, setL] = useState<any>(null);
  const [name, setName] = useState(""), [contact, setContact] = useState("");
  const [printed, setPrinted] = useState(false), [stale, setStale] = useState(false), [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState("");   // why it could not be loaded
  const typed = useRef(false);
  const load = async (i: string) => {
    try { const x = await api(`/letters/${i}`); setL(x); setLost(""); if (!typed.current || x.sent_at) { typed.current = false; setName(x.to_name ?? ""); setContact(x.to_contact ?? ""); } }
    catch (x) { setLost(errText(x)); }
  };
  useEffect(() => { const i = new URLSearchParams(location.search).get("id") ?? ""; setId(i); void load(i); }, []);
  const open = l && !l.sent_at && l.task_status === "open";
  useEffect(() => askBeforeLeaving(() => open && (printed || typed.current) ? "Nobody has written down yet how this letter went out, so it stays on the task list. Leave anyway?" : ""), [open, printed]);
  const changed = () => { typed.current = true; if (printed) { setPrinted(false); setStale(true); } };      // the paper names somebody else now
  const sent = async (how: string) => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try {
      await api(`/letters/${id}/sent`, { body: { how, to_name: name, to_contact: contact || null, version: l.content.version } });
      typed.current = false; setPrinted(false); setMsg({ text: "Written down. The task is closed.", cls: "ok" }); await load(id);
    } catch (x: any) { setMsg({ text: errText(x), cls: "bad" }); if (x?.status === 409) { setPrinted(false); setStale(true); await load(id); } }
    setBusy(false);
  };
  const again = <TryAgain what={l ? "This page could not be refreshed." : "The letter could not be loaded."} err={lost} again={() => load(id)} />;
  if (!l) return <Shell crumb={<b>Letter</b>}>{!lost && <p className="muted">Loading...</p>}{again}</Shell>;
  const c = l.content, back = role() === "provider" ? `/visit?id=${l.encounter_id}` : "/tasks";
  return (
    <Shell crumb={<><a href={link(back)}>{role() === "provider" ? "Visit" : "Tasks"}</a><span aria-hidden="true">›</span><b>Letter to {l.label}</b></>}>
      <div className="noprint">
        <h1>{l.corrects ? "Corrected letter" : "Letter"} to {l.label}</h1>
        <Msg m={msg} />{again}
        {l.sent_at ? <p data-testid="letter-state"><b>{HOW[l.how as keyof typeof HOW]}</b> on {full(day(l.sent_at))}, noted by {l.sent_by_name}. This is the letter as it went. <button className="mini" onClick={() => window.print()}>Print a copy</button></p>
          : !open ? <p data-testid="letter-state">Not sent. {l.resolution}</p> : <>
          {c.corrected && <p className="warn" data-testid="corrected">The physician corrected this note on {full(c.corrected)}. A letter printed before that is out of date: print it again.</p>}
          {l.ask && <p className="warn" data-testid="ask-first"><b>Ask the physician first.</b> {l.task_detail}</p>}
          {l.said && <p className="muted">The note says: <q>{l.said}</q></p>}
          <div className="grid">
            <label>Doctor or office<input value={name} maxLength={200} onChange={(e) => { changed(); setName(e.target.value); }} placeholder="Ask the patient if it is not known" /></label>
            <label>Address or fax number<input value={contact} maxLength={300} onChange={(e) => { changed(); setContact(e.target.value); }} /></label>
          </div>
          <div className="row letteracts" role="group" aria-label="Print, then say how it went">
            <button className="primary" disabled={name.trim().length < 2} onClick={() => { setPrinted(true); setStale(false); window.print(); }}>Print</button>
            <span className="muted">{stale ? "print it again, then say how it went out:" : "then say how it went out:"}</span>
            {Object.entries(HOW).map(([k, t]) => <button key={k} disabled={busy || stale || name.trim().length < 2} onClick={() => void sent(k)}>{t}</button>)}
          </div>
          <p className="muted small">Nothing is sent from here. Cannot be sent? Close it on the <a href={link("/tasks")}>Tasks page</a> with the reason.</p></>}
      </div>
      <article className="letter" aria-label="The letter" data-testid="letter">
        <header><b>{c.clinic}</b>{c.clinic_address && <div>{c.clinic_address}</div>}</header>
        <p>{full(c.date)}</p>
        <p>{name || "______________________"}{contact && <><br />{contact}</>}</p>
        <p><b>Re: {c.patient}, born {full(c.dob)}. Eye visit of {full(c.visit)}</b></p>
        {l.corrects && <p><b>Corrected letter. It replaces our letter of {full(day(l.corrects_sent_on))}.</b></p>}
        {c.sections.map((s: any) => <section key={s.title}><h2>{s.title}</h2>{s.lines.map((x: string, i: number) => <p key={i}>{x}</p>)}</section>)}
        <footer><p>{c.physician}<br />{c.clinic}</p>
          <p className="fine">Written from the visit note signed by {c.physician} on {full(c.signed_on)}. {/\bO[DSU]\b/.test(JSON.stringify(c.sections)) && "OD = right eye, OS = left eye, OU = both eyes. "}Confidential medical information for the doctor named above. If it reached you by mistake, please tell the clinic and destroy it.</p></footer>
      </article>
    </Shell>
  );
}
