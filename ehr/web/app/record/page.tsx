"use client";
// A copy of the record for the patient (backend/app/record_copy.py). It writes itself; whoever stands with the patient picks a file or paper, hands it over and
// writes down to whom. Nothing is sent from here, and nothing medical is shown: the page to print goes to the printer only.
import { useEffect, useRef, useState } from "react";
import { api, detailText, errText, link, token } from "@/lib/api";
import { day, Msg, Shell } from "@/components/Shell";
import "./record.css";

const WHO: Record<string, string> = { patient: "The patient", representative: "Somebody acting for the patient", doctor: "Another doctor", other: "Somebody else" };
const HINT: Record<string, string> = {
  representative: "Look first at the paper that says they may act for the patient, and at their ID.",
  doctor: "",
  other: "Only with the patient's written permission." };
const HOW = ["in person", "mailed", "faxed", "sent another way"];
const full = (s: string) => new Date(s.slice(0, 10) + "T12:00:00").toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric" });

export default function RecordPage() {
  const [s, setS] = useState<any>(null);
  const [since, setSince] = useState<string | null>(null);      // null: the whole record
  const [who, setWho] = useState("patient"), [name, setName] = useState("");
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [giving, setGiving] = useState(""), [to, setTo] = useState(""), [how, setHow] = useState("in person");
  const id = useRef(""), paper = useRef<HTMLDivElement>(null), timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  // the page stays for the printer for three minutes (an iPad says "printing is over" too early), then it is gone from this screen's memory
  const wipe = () => { clearTimeout(timer.current); paper.current?.replaceChildren(); paper.current?.classList.remove("ready"); };
  const load = async () => { const x = await api(`/patients/${id.current}/record-copies`); setS(x); return x; };
  useEffect(() => {
    id.current = new URLSearchParams(location.search).get("id") ?? "";
    load().catch((x) => setMsg({ text: errText(x), cls: "bad" }));
    return wipe;
  }, []);
  const make = async (form: "file" | "paper") => {
    if (busy) return;
    setBusy(form); setMsg(null); wipe();
    try {
      await load();      // also renews an access token that has run out, which this plain fetch cannot
      const r = await fetch(`/api/patients/${id.current}/record-copies`, { method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "aetheris", Authorization: `Bearer ${token()}` },
        body: JSON.stringify({ form, since, asked_by: who, asked_name: who === "patient" ? null : name }) });
      if (!r.ok) throw new Error(detailText((await r.json().catch(() => null))?.detail ?? "The copy could not be made. Try again."));
      const made = r.headers.get("X-Record-Copy") ?? "";
      if (form === "file") {
        const url = URL.createObjectURL(await r.blob());
        Object.assign(document.createElement("a"), { href: url, download: "copy-of-record.zip" }).click();
        setTimeout(() => URL.revokeObjectURL(url), 60000);
      } else {
        const box = paper.current!;
        box.innerHTML = await r.text();      // written by our own server, every value in it escaped there
        await Promise.all([...box.querySelectorAll("img")].map((i) => i.decode().catch(() => {})));
        box.classList.add("ready"); timer.current = setTimeout(wipe, 180000);
        window.print();
      }
      const x = await load(), c = x.copies.find((k: any) => k.copy_id === made)?.contents ?? {};
      setGiving(made); setTo(who === "patient" ? `${x.first_name} ${x.last_name}` : name); setHow("in person");
      setMsg(c.missing ? { cls: "bad", text: `${c.missing === 1 ? "One picture" : `${c.missing} pictures`} could not be read and ${c.missing === 1 ? "is" : "are"} missing in this copy. The copy says so. Tell the administrator.` }
        : form === "paper" && c.reports ? { cls: "warn", text: `${c.reports === 1 ? "One document" : `${c.reports} documents`} (PDF or scanner file) cannot be printed with this page. Give the patient the file too.` }
        : { cls: "ok", text: form === "file" ? "Saved in this computer's downloads. Put it on what the patient takes along, then delete it here." : "Sent to the printer." });
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    setBusy("");
  };
  const give = async (copy: string) => {
    if (busy) return;
    setBusy("give"); setMsg(null);
    try { await api(`/record-copies/${copy}/given`, { body: { to, how } }); setGiving(""); setMsg({ text: "Written down.", cls: "ok" }); wipe(); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    await load().catch(() => {});
    setBusy("");
  };
  if (!s) return <Shell crumb={<b>Copy of the record</b>}>{msg ? <Msg m={msg} /> : <p className="muted">Loading...</p>}</Shell>;
  const person = `${s.first_name} ${s.last_name}`, unnamed = who !== "patient" && name.trim().length < 2;
  return (
    <Shell crumb={<><a href={link(`/patient?id=${s.patient_id}`)}>{s.last_name}, {s.first_name}</a><span aria-hidden="true">›</span><b>Copy of the record</b></>}>
      <div className="noprint record">
        <h1>Copy of the record of {person}</h1>
        <p className="muted">Born {full(s.dob)}. The copy writes itself from what is signed. This app sends nothing: you hand it over.</p>
        {s.tell.length > 0 && <div className="callout" data-testid="tell"><b>Before you make it</b><ul>{s.tell.map((t: string) => <li key={t}>{t}</li>)}</ul></div>}
        <form className="box" onSubmit={(e) => e.preventDefault()}>
          <fieldset><legend>What</legend>
            <label className="pick"><input type="radio" name="what" checked={since === null} onChange={() => setSince(null)} /> The whole record</label>
            <label className="pick"><input type="radio" name="what" checked={since !== null} onChange={() => setSince("")} /> From a day on</label>
            {since !== null && <input type="date" aria-label="From this day on" value={since} max={s.today} onChange={(e) => setSince(e.target.value)} />}</fieldset>
          <div className="who"><label>Who asked for it<select value={who} onChange={(e) => setWho(e.target.value)}>{Object.entries(WHO).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            {who !== "patient" && <label>Their name<input value={name} maxLength={200} onChange={(e) => setName(e.target.value)} /></label>}</div>
          {HINT[who] && <p className="warn">{HINT[who]}</p>}
          <div className="acts"><button className="primary" disabled={!!busy || unnamed || since === ""} onClick={() => void make("file")}>{busy === "file" ? "Making the file..." : "Save as a file"}</button>
            <button disabled={!!busy || unnamed || since === ""} onClick={() => void make("paper")}>{busy === "paper" ? "Making the pages..." : "Print"}</button></div>
          <p className="muted sm">The file holds the page and every picture as it was taken. It has no password: do not e-mail it.</p>
        </form>
        <Msg m={msg} />
        {s.copies.length > 0 && <div className="box" data-testid="copies"><h3>Copies made</h3>{s.copies.map((c: any) => <div key={c.copy_id} className="copy" data-testid="copy">
          <div><b>{full(day(c.made_at))}</b> · {c.form === "file" ? "file" : "paper"}, {c.since ? `from ${full(c.since)} on` : "whole record"} · asked for by {c.asked_by === "patient" ? "the patient" : c.asked_name} · made by {c.made_by_name}</div>
          {c.given_at ? <div className="muted">Given to {c.given_to}, {c.given_how}, on {full(day(c.given_at))} by {c.given_by_name}</div>
            : giving === c.copy_id ? <form className="who" onSubmit={(e) => { e.preventDefault(); void give(c.copy_id); }}>
              <label>Given to<input autoFocus required minLength={2} maxLength={200} value={to} onChange={(e) => setTo(e.target.value)} /></label>
              <label>How<select value={how} onChange={(e) => setHow(e.target.value)}>{HOW.map((x) => <option key={x}>{x}</option>)}</select></label>
              <button className="primary" disabled={!!busy || to.trim().length < 2}>Given</button></form>
            : <div className="row"><span className="muted">Not handed over yet.</span> <button className="mini" disabled={!!busy} onClick={() => { setGiving(c.copy_id); setTo(c.asked_by === "patient" ? person : c.asked_name); setHow("in person"); }}>Write down who got it</button></div>}
        </div>)}</div>}
      </div>
      <p className="paperonly">Nothing was printed. Press the Print button on the page.</p>
      <div ref={paper} className="recordpaper" />
    </Shell>
  );
}
