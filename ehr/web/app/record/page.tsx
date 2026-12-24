"use client";
// A copy of the record for the patient (backend/app/record_copy.py). It writes itself; whoever stands with the patient picks a file or paper, hands it over and
// writes down to whom. Nothing is sent from here, and nothing medical is shown: the page to print goes to the printer only.
// The answer arrives while it is written, so it says at its end how it went: "record-copy:<id>", or "record-copy-failed:<why>". Anything else was cut off on the way.
import { useEffect, useRef, useState } from "react";
import { api, detailText, errText, link, token } from "@/lib/api";
import { day, Msg, Shell } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";
import "./record.css";

const WHO: Record<string, string> = { patient: "The patient", representative: "Somebody acting for the patient", doctor: "Another doctor", other: "Somebody else" };
const HINT: Record<string, string> = {
  representative: "Look first at the paper that says they may act for the patient, and at their ID.",
  doctor: "",
  other: "Only with the patient's written permission." };
const HOW = ["in person", "mailed", "faxed", "sent another way"];
const at = (s: string) => new Date(s).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
const full = (s: string) => new Date(s.slice(0, 10) + "T12:00:00").toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric" });
const person = (s: any) => `${s.first_name} ${s.last_name}`;

export default function RecordPage() {
  const [s, setS] = useState<any>(null);
  const [since, setSince] = useState<string | null>(null);      // null: the whole record
  const [who, setWho] = useState("patient"), [name, setName] = useState("");
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState("");   // why the page or its list could not be loaded
  const [giving, setGiving] = useState(""), [to, setTo] = useState(""), [how, setHow] = useState("in person");
  const id = useRef(""), asked = useRef(0), first = useRef(""), paper = useRef<HTMLDivElement>(null), timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  // the page stays for the printer for three minutes (an iPad says "printing is over" too early), then it is gone from this screen's memory
  const wipe = () => { clearTimeout(timer.current); paper.current?.replaceChildren(); paper.current?.classList.remove("ready"); };
  const load = async () => {
    const n = ++asked.current, x = await api(`/patients/${id.current}/record-copies`);
    if (n === asked.current) { id.current = x.patient_id; setS(x); setLost(""); }      // not a late answer to an earlier question; a chart that was joined answers as the one it went to
    return x;
  };
  const refresh = () => load().catch((x) => { setLost(errText(x)); return null; });
  useEffect(() => {
    id.current = new URLSearchParams(location.search).get("id") ?? "";
    void refresh();
    window.addEventListener("pagehide", wipe);      // also when the browser keeps the page for its Back button
    return () => { window.removeEventListener("pagehide", wipe); wipe(); };
  }, []);
  const make = async (form: "file" | "paper") => {
    if (busy) return;
    setBusy(form); setMsg(null); wipe();
    try {
      await load();      // also renews an access token that has run out, which this plain fetch cannot
      const r = await fetch(`/api/patients/${id.current}/record-copies`, { method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "aetheris", Authorization: `Bearer ${token()}` },
        body: JSON.stringify({ form, since, asked_by: who, asked_name: who === "patient" ? null : name }) });
      if (!r.ok) throw new Error(detailText((await r.json().catch(() => null))?.detail ?? "The copy could not be made. Try again."));
      const got = await r.blob(), end = await got.slice(-1000).text();
      const made = end.match(/record-copy:([0-9a-f-]{36})(?:-->)?$/)?.[1];
      if (!made) throw new Error(end.match(/record-copy-failed:([^]*)$/)?.[1] ?? "The copy did not arrive whole, so do not use it. Try again.");
      if (form === "file") {
        const url = URL.createObjectURL(got);
        Object.assign(document.createElement("a"), { href: url, download: "copy-of-record.zip" }).click();
        setTimeout(() => URL.revokeObjectURL(url), 60000);
      } else {
        const box = paper.current!;
        box.innerHTML = await got.text();      // written by our own server, every value in it escaped there
        await Promise.all([...box.querySelectorAll("img")].map((i) => i.decode().catch(() => {})));
        box.classList.add("ready"); timer.current = setTimeout(wipe, 180000);
        window.print();
      }
      const x = await refresh(), c = x?.copies.find((k: any) => k.copy_id === made)?.contents ?? {};
      // a name typed for the copy before this one stays, also one typed while this one was made: that copy may already be in somebody's hands
      const t = typed.current, open = t.giving && (t.to !== first.current || t.how !== "in person");
      if (!open) offer(made, who === "patient" ? person(x ?? s) : name);
      const bad = c.missing ? `${c.missing === 1 ? "One picture" : `${c.missing} pictures`} could not be read and ${c.missing === 1 ? "is" : "are"} missing in this copy. The copy says so. Tell the administrator. ` : "";
      const warn = (form === "paper" && c.reports ? `${c.reports === 1 ? "One document or picture" : `${c.reports} documents or pictures`} cannot be printed with this page. Give the patient the file too. ` : "")
        + (c.slips ? `${c.slips === 1 ? "One medicine that was taken off the list as a mistake is" : `${c.slips} medicines that were taken off the list as mistakes are`} not in it. ` : "");
      setMsg({ cls: bad ? "bad" : warn ? "warn" : "ok", text: bad + warn + (form === "file" ? "The file is in this computer's downloads. Put it on what the patient takes along, then delete it here." : "The print window was opened. If nothing was printed, press Print again.") });
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    setBusy("");
  };
  const typed = useRef({ giving, to, how });
  typed.current = { giving, to, how };
  const early = since !== null && since < "1900";      // no day yet, or a year that is still being typed
  // opens the line under one copy, with the name of who asked for it
  const offer = (copy: string, to: string) => { first.current = to; setGiving(copy); setTo(to); setHow("in person"); };
  const give = async (copy: string) => {
    if (busy) return;
    setBusy("give"); setMsg(null);
    try { await api(`/record-copies/${copy}/given`, { body: { to, how } }); setGiving(""); setMsg({ text: "Written down.", cls: "ok" }); wipe(); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    await refresh();
    setBusy("");
  };
  const again = <TryAgain what={s ? "The list of copies could not be refreshed." : "The page could not be loaded."} err={lost} again={refresh} />;
  if (!s) return <Shell crumb={<b>Copy of the record</b>}>{!lost && <p className="muted">Loading...</p>}{again}</Shell>;
  const unnamed = who !== "patient" && name.trim().length < 2;
  return (
    <Shell crumb={<><a href={link(`/patient?id=${s.patient_id}`)}>{s.last_name}, {s.first_name}</a><span aria-hidden="true">›</span><b>Copy of the record</b></>}>
      <div className="noprint record">
        <h1>Copy of the record of {person(s)}</h1>
        <p className="muted">Born {full(s.dob)}. The copy writes itself from what is signed. This app sends nothing: you hand it over.</p>
        {s.tell.length > 0 && <div className="callout" data-testid="tell"><b>Before you make it</b><ul>{s.tell.map((t: string) => <li key={t}>{t}</li>)}</ul></div>}
        <form className="box" onSubmit={(e) => e.preventDefault()}>
          <fieldset><legend>What</legend>
            <label className="pick"><input type="radio" name="what" checked={since === null} onChange={() => setSince(null)} /> The whole record</label>
            <label className="pick"><input type="radio" name="what" checked={since !== null} onChange={() => setSince("")} /> From a day on</label>
            {since !== null && <input type="date" aria-label="From this day on" value={since} min="1900-01-01" max={s.today} onChange={(e) => setSince(e.target.value)} />}</fieldset>
          <div className="who"><label>Who asked for it<select value={who} onChange={(e) => setWho(e.target.value)}>{Object.entries(WHO).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            {who !== "patient" && <label>Their name<input value={name} maxLength={200} onChange={(e) => setName(e.target.value)} /></label>}</div>
          {HINT[who] && <p className="warn">{HINT[who]}</p>}
          <div className="acts"><button type="button" className="primary" disabled={!!busy || unnamed || early} onClick={() => void make("file")}>{busy === "file" ? "Making the file..." : "Save as a file"}</button>
            <button type="button" disabled={!!busy || unnamed || early} onClick={() => void make("paper")}>{busy === "paper" ? "Making the pages..." : "Print"}</button></div>
          <p className="muted sm">The file holds the page and every picture as it was taken. It has no password: do not e-mail it.</p>
        </form>
        <Msg m={msg} />{again}
        {s.copies.length > 0 && <div className="box" data-testid="copies"><h3>Copies made</h3>{s.copies.map((c: any) => <div key={c.copy_id} className="copy" data-testid="copy">
          <div><b>{full(day(c.made_at))}, {at(c.made_at)}</b> · {c.form === "file" ? "file" : "paper"}, {c.since ? `from ${full(c.since)} on` : "whole record"} · asked for by {c.asked_by === "patient" ? "the patient" : c.asked_name} · made by {c.made_by_name}</div>
          {c.given_at ? <div className="muted">Given to {c.given_to}, {c.given_how}, on {full(day(c.given_at))} by {c.given_by_name}</div>
            : giving === c.copy_id ? <form className="who" onSubmit={(e) => { e.preventDefault(); void give(c.copy_id); }}>
              <label>Given to<input autoFocus required minLength={2} maxLength={200} value={to} onChange={(e) => setTo(e.target.value)} /></label>
              <label>How<select value={how} onChange={(e) => setHow(e.target.value)}>{HOW.map((x) => <option key={x}>{x}</option>)}</select></label>
              <button className="primary" disabled={!!busy || to.trim().length < 2}>Given</button></form>
            : <div className="row"><span className="muted">Not handed over yet.</span> <button className="mini" disabled={!!busy} onClick={() => offer(c.copy_id, c.asked_by === "patient" ? person(s) : c.asked_name)}>Write down who got it</button></div>}
        </div>)}</div>}
      </div>
      <p className="paperonly">Nothing was printed. Press the Print button on the page.</p>
      <div ref={paper} className="recordpaper" />
    </Shell>
  );
}
