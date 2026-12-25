"use client";
// A clinic brings its patients along from its old system (backend/app/bring_over.py, migration 056). The administrator chooses CSV files; the server says how it understood every column,
// what it cannot read, and who may be here already. Nothing is stored before "Bring in", and then exactly what stands here (`state`). The page holds the files, the server keeps nothing of them.
import { useEffect, useRef, useState } from "react";
import { api, errText } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { dateWords } from "@/lib/time";
import { Modal } from "@/components/encounter/Modal";
import { Msg, Shell } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";
import "./bring.css";

type Sent = { name: string; data: string; kind?: string; columns?: Record<number, string>; dates?: string; names?: string; heads?: string };
type Asked = { payers: Record<string, string>; doctors: Record<string, string | null>; answers: Record<string, string>; words: Record<string, string> };
type Notice = { text: string; cls: string } | null;
const NONE: Asked = { payers: {}, doctors: {}, answers: {}, words: {} };
const KIND: Record<string, string> = { patients: "Patients", appointments: "Bookings", allergies: "Allergies", medications: "Medicines", problems: "Diagnoses" };
// What a word of the old system's status can mean, by what stands in the file: [the question, "on", "over"].
const WORD: Record<string, [string, string, string]> = {
  patients: ["Patients marked", "Bring them in", "Leave them behind"], appointments: ["Bookings marked", "The booking stands", "It was called off, or is over"],
  medications: ["Medicines marked", "Still taken", "Stopped"], allergies: ["Allergies marked", "Still true", "Not any more"], problems: ["Diagnoses marked", "Still there", "Over, or never true"], reasons: ["Bookings with the words", "The booking stands", "It was cancelled"], numbers: ["Is this one number?", "Yes, the same number", "No, two different ones"], times: ["Bookings with", "In the afternoon", "Leave them behind"],
};
const THINGS: [string, string, string][] = [["patients", "new patient", "new patients"], ["appointments", "booking", "bookings"], ["allergies", "allergy", "allergies"], ["medications", "medicine", "medicines"], ["problems", "diagnosis", "diagnoses"], ["matched", "patient matched to the chart here", "patients matched to their charts here"]];
const n = (x: number, one: string, many: string) => `${x.toLocaleString("en-US")} ${x === 1 ? one : many}`;
const list = (made: Record<string, number>) => THINGS.filter(([k]) => made[k]).map(([k, one, many]) => n(made[k], one, many)).join(", ");
const when = (t: string) => `${dateWords(t)}, ${new Date(t).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;

async function base64(f: File): Promise<string> {
  return new Promise((done, no) => { const r = new FileReader(); r.onload = () => done(String(r.result).replace(/^[^,]*,/, "").replace(/^data:$/, "")); r.onerror = () => no(new Error(`${f.name} cannot be read.`)); r.readAsDataURL(f); });
}
function save(name: string, text: string) {
  const a = document.createElement("a"), url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  a.href = url; a.download = name.replace(/\.[^.]*$/, "") + " - left behind.csv"; a.click(); setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

// Files of many megabytes take their time, on the way and on the server, so they are not sent again by themselves (lib/api.ts, `own`). Nothing can come in twice: `state` is
// good for one import only, and after a lost answer the files are simply read once more.
const PATIENCE = 120000;

export default function Bring() {
  const [files, setFiles] = useState<Sent[]>([]), [said, setSaid] = useState<Asked>(NONE);
  const [x, setX] = useState<any>(null);                              // how the server understood exactly these files and answers; null while it reads
  const [busy, setBusy] = useState(""), [msg, setMsg] = useState<Notice>(null), [err, setErr] = useState("");
  const [past, setPast] = useState<any[] | null>(null), [lost, setLost] = useState("");
  const [back, setBack] = useState<any>(null);
  const [typed, setTyped] = useState<Record<string, string>>({});       // payer IDs that stand in the boxes
  const [given, setGiven] = useState<Record<string, string>>({});       // the answers about persons, in words
  const turn = useRef(0), moved = useRef(0);
  useEffect(() => { moved.current = Date.now(); }, [x]);
  const history = () => api<any[]>("/bring-over").then((r) => { setPast(r); setLost(""); return r; }).catch((e) => { setLost(errText(e)); return null; });
  useEffect(() => void history(), []);
  useEffect(() => askBeforeLeaving(() => (files.length ? "These files are not brought in yet. Leave anyway?" : "")), [files]);

  async function look(f: Sent[], a: Asked): Promise<any> {              // what the server understood, or nothing
    const mine = ++turn.current;                                      // only the answer to the newest question counts
    setFiles(f); setSaid(a); setErr("");
    if (!Object.keys(a.answers).length) setGiven({});
    if (!f.length) { setX(null); setBusy(""); setTyped({}); return; }
    setBusy("look");
    let r: any = null;
    try { r = await api<any>("/bring-over/look", { body: { files: f, ...a }, own: PATIENCE }); if (mine === turn.current) setX(r); }
    catch (e) { if (mine === turn.current) { setX(null); setErr(errText(e)); } }
    if (mine === turn.current) setBusy("");
    return r;
  }
  // The next patient slides under the finger when one is answered: a second press of a double click must not answer for them.
  const answer = (key: string, to: string, words: string) => { if (Date.now() - moved.current < 700) return; setGiven({ ...given, [key]: words }); void look(files, { ...said, answers: { ...said.answers, [key]: to } }); };
  const waiting = x ? x.payers.filter((q: any) => typed[q.name] !== undefined && typed[q.name].trim() !== q.payer_id) : [];
  const usePayers = () => look(files, { ...said, payers: { ...said.payers, ...typed } });
  async function choose(chosen: FileList | null) {
    if (!chosen?.length) return;
    const same = [...chosen].filter((f) => files.some((g) => g.name === f.name)).map((f) => f.name);
    setMsg(same.length ? { text: `${same.join(", ")}: took the place of the file with the same name.`, cls: "ok" } : null);
    try {
      const more = await Promise.all([...chosen].map(async (f) => ({ name: f.name, data: await base64(f) })));
      await look([...files.filter((f) => !more.some((m) => m.name === f.name)), ...more], files.length ? { ...said, answers: {} } : NONE);      // a file chosen again takes the place of the old one
    } catch (e) { setErr(errText(e)); }
  }
  const change = (i: number, c: Partial<Sent>) => look(files.map((f, j) => (j === i ? { ...f, ...c } : f)), { ...said, answers: {} });      // rows may mean other people now: asked again
  const without = (i: number) => look(files.filter((_, j) => j !== i), { ...said, answers: {} });

  async function bring() {
    if (waiting.length) { if (await usePayers()) setErr("The payer IDs you typed are used now. Look once more, then press again."); return; }
    turn.current++; setBusy("bring"); setErr("");
    try {
      const r = await api<any>("/bring-over", { body: { files, ...said, state: x.state }, own: PATIENCE });
      setMsg({ text: `Brought in: ${list(r.made)}.${r.left ? ` ${n(r.left, "row stays", "rows stay")} behind or came without a detail: the files below.` : ""}`, cls: "ok" });
      setBehind(x.files.filter((f: any) => f.leftovers).map((f: any) => ({ name: f.name, left: f.left, text: f.leftovers })));
      setFiles([]); setSaid(NONE); setGiven({}); setTyped({}); setX(null); void history();
    } catch (e: any) {
      if (e.detail?.code === "changed") {      // also the second of two presses, or of two administrators
        setX(e.detail.look); void history();
        setErr(Object.values(e.detail.look.made).some(Boolean) ? e.detail.message : "These files were brought in already, perhaps by another window: see the list below. Nothing came in twice.");
      }
      else if (!e.status || e.status >= 500) {                        // no answer: it may have worked. Looking again tells, and pressing twice changes nothing.
        await history();
        if (await look(files, said)) setErr("The server did not answer in time. The files were read once more: if they show nothing new, everything arrived and stands in the list below. If they do, press again; nothing comes in twice.");
      } else setErr(errText(e));
    }
    setBusy("");
  }
  const [behind, setBehind] = useState<{ name: string; left: number; text: string }[]>([]);
  const nothing = x && !Object.values(x.made).some(Boolean);
  const open = x ? x.payers.filter((p: any) => !p.payer_id).length + x.doctors.filter((d: any) => !d.provider_id).length + x.words.filter((w: any) => !w.is).length + x.asking : 0;

  return (
    <Shell crumb={<b>Bring patients</b>}>
      <div className="bring">
        <div className="ph"><div><h1>Bring patients from an old system</h1>
          <div className="sub">Let the old system write CSV files: one with the patients and, if it can, one each for bookings, allergies, medicines and diagnoses. You see everything before it is stored.</div></div></div>
        <Msg m={msg} />
        {behind.length > 0 && <div className="callout" data-testid="behind"><b>Rows that stayed behind: correct them in a spreadsheet and choose the file here again. What a patient who came in is missing, such as an insurer, is typed on their chart.</b>
          <div className="row" style={{ marginTop: 8 }}>{behind.map((b) => <button key={b.name} onClick={() => save(b.name, b.text)}>{b.name}: {n(b.left, "row", "rows")}</button>)}</div></div>}
        <label className="drop" data-testid="drop" onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); if (!busy) void choose(e.dataTransfer.files); }}>
          <b>{files.length ? "Add or replace a file" : "Choose the files"}</b><span className="muted">or drop them here. Files with the patients&apos; numbers belong together.</span>
          <input type="file" multiple accept=".csv,.txt,.tsv,text/csv" disabled={!!busy} onChange={(e) => { void choose(e.target.files); e.target.value = ""; }} /></label>
        {busy && <p className="muted" role="status" data-testid="busy">{busy === "look" ? "Reading the files…" : "Bringing them in… Large files take up to half a minute."}</p>}
        {err && <p className="bad" role="alert">{err} {files.length > 0 && !x && !busy && <button className="mini" onClick={() => void look(files, said)}>Try again</button>}</p>}

        {x && <fieldset disabled={!!busy} className={busy ? "wait" : ""}>
          {x.files.map((f: any, i: number) => <OneFile key={f.name + i} f={f} sent={files[i] ?? {}} change={(c) => change(i, c)} without={() => without(i)} />)}
          {x.payers.length > 0 && <Payers rows={x.payers} typed={typed} setTyped={setTyped} changed={waiting.length > 0} say={() => void usePayers()} />}
          {x.doctors.length > 0 && <div className="card" data-testid="doctors"><h2>Who are these doctors here?</h2>
            {x.doctors.map((d: any) => <label key={d.name} className="line"><span><b>{d.name || "No doctor in the file"}</b> <span className="muted">{n(d.n, "booking", "bookings")}</span></span>
              <select value={d.provider_id ?? ""} onChange={(e) => look(files, { ...said, doctors: { ...said.doctors, [d.name]: e.target.value || null } })}>
                <option value="">Nobody: these bookings stay behind</option>{x.providers.map((p: any) => <option key={p.user_id} value={p.user_id}>{p.full_name}</option>)}</select></label>)}</div>}
          {x.words.length > 0 && <div className="card" data-testid="words"><h2>What do these words of the old system mean?</h2>
            {x.words.map((w: any) => <label key={w.key} className="line"><span>{WORD[w.topic][0]} <b>{w.topic === "times" || w.topic === "numbers" ? w.word : `“${w.word}”`}</b> <span className="muted">{n(w.n, "row", "rows")}</span></span>
              <select value={w.is ?? ""} onChange={(e) => { const { [w.key]: _, ...rest } = said.words; void look(files, { ...said, words: e.target.value ? { ...rest, [w.key]: e.target.value } : rest }); }}>
                <option value="">Please say</option><option value="on">{WORD[w.topic][1]}</option><option value="over">{WORD[w.topic][2]}</option></select></label>)}</div>}
          {(x.asking > 0 || Object.keys(said.answers).length > 0) && <div className="card" data-testid="same">
            <h2>{x.asking ? `${n(x.asking, "patient", "patients")} may be here already` : "Patients who may be here already: all answered"}</h2>
            <p className="muted">Without an answer they stay behind, with everything that belongs to them. {x.asking > x.ask.length && `The first ${x.ask.length} are shown.`}</p>
            {x.ask.map((a: any) => <div key={a.key} className="ask"><div><b>{a.name}</b>, born {dateWords(a.dob)}{a.phone && `, ${a.phone}`} <span className="muted">row {a.row} of {a.file}</span></div>
              {a.charts.map((c: any) => <button key={c.patient_id} onClick={() => answer(a.key, c.patient_id, `${a.name} is ${c.name}, born ${dateWords(c.dob)}`)}>Same person as {c.name}, born {dateWords(c.dob)}{c.phone && `, ${c.phone}`} <span className="muted">{c.why}</span></button>)}
              <button onClick={() => answer(a.key, "new", `${a.name}, born ${dateWords(a.dob)}, gets a new chart`)}>Another person: make a new chart</button></div>)}
            {Object.keys(given).length > 0 && <details data-testid="given"><summary>Your answers ({Object.keys(given).length})</summary><ul>{Object.entries(given).map(([k, t]) => <li key={k}>{t}</li>)}</ul></details>}
            {Object.keys(said.answers).length > 0 && <p><button className="mini" onClick={() => look(files, { ...said, answers: {} })}>Ask me again ({Object.keys(said.answers).length} answered)</button></p>}</div>}
          <div className="card sum" data-testid="sum">
            <h2>{nothing ? "Nothing new in these files" : `This brings in ${list(x.made)}`}</h2>
            {x.onto > 0 && <p>{n(x.onto, "patient", "patients")} who {x.onto === 1 ? "has" : "have"} a chart here already {x.onto === 1 ? "gets" : "get"} new entries.</p>}
            {!nothing && <p className="muted">Do these numbers fit what the old system says? Allergies, medicines and diagnoses count in every drug check at once and are marked &quot;old system&quot;. A technician still goes through them with the patient at the first visit.</p>}
            {x.urgent.length > 0 && <div className="callout r" data-testid="urgent"><b>{n(x.urgent.length, "booking sounds", "bookings sound")} urgent and also {x.urgent.length === 1 ? "goes" : "go"} to the doctors&apos; call list:</b>
              <ul>{x.urgent.slice(0, 10).map((u: any, i: number) => <li key={i}>{u.patient}, {u.at}: &ldquo;{u.reason}&rdquo;</li>)}</ul></div>}
            {x.closed > 0 && <p>{n(x.closed, "booking is", "bookings are")} outside the opening hours. They come in all the same{" "}and those on closed days are listed on the Schedule.</p>}
            {open > 0 && !nothing && <p className="warn">{n(open, "question above is", "questions above are")} not answered. What hangs on {open === 1 ? "it" : "them"} stays behind.</p>}
            <div className="row"><button className="primary" disabled={!!busy || nothing} onClick={() => void bring()} data-testid="bring">{busy === "bring" ? "Bringing in…" : "Bring in"}</button>
              <span className="muted">It can be taken back as long as nobody has worked on these charts.</span></div>
          </div></fieldset>}

        <TryAgain what="Could not load the earlier imports." err={lost} again={history} />
        {past && past.length > 0 && <><h2 className="earlier">Brought in so far</h2><div className="qlist" data-testid="past">{past.map((b) => <div key={b.bring_id} className="li" style={{ flexWrap: "wrap" }}>
          <div style={{ flex: "1 1 300px", minWidth: 0 }}><b>{list(b.made)}</b><div className="m">{when(b.brought_at)}, {b.brought_by}: {b.files.map((f: any) => f.name).join(", ")}</div>
            {b.undone_at && <div className="m">Taken back {when(b.undone_at)}, {b.undone_by}: {b.undone_reason}{b.kept ? `. ${n(b.kept, "chart", "charts")} stayed.` : ""}</div>}</div>
          <div className="r">{b.undone_at ? <span className="pill">taken back</span> : <button disabled={!!busy} onClick={() => { setMsg(null); setBack(b); }}>Take back</button>}</div></div>)}</div></>}
      </div>
      {back && <TakeBack b={back} onClose={() => { setBack(null); void history(); }} onDone={(kept) => { setBack(null); setMsg({ text: `Taken back.${kept ? ` ${n(kept, "chart", "charts")} stayed.` : ""}`, cls: "ok" }); void history(); if (files.length) void look(files, said); }} />}
    </Shell>
  );
}

function OneFile({ f, sent, change, without }: { f: any; sent: Partial<Sent>; change: (c: Partial<Sent>) => void; without: () => void }) {
  const empty = f.columns.filter((c: any) => !c.field && !c.ours && c.filled), theirs = empty.filter((c: any) => c.behind), grave = empty.filter((c: any) => c.grave && !c.behind), unused = empty.filter((c: any) => !c.grave && !c.behind), c = f.count, two = f.dates.example?.split("/").map(Number);
  const day = (m: number, d: number) => `${["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"][m - 1]} ${d}`;
  return (
    <div className="card" data-testid="file">
      <div className="top"><h2>{f.name}</h2>
        <select aria-label={`What stands in ${f.name}`} value={f.kind ?? ""} onChange={(e) => change({ kind: e.target.value || undefined, columns: undefined })}>{!f.kind && <option value="">What stands in it?</option>}{Object.entries(KIND).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <button className="mini" onClick={without}>Remove</button></div>
      {f.stop ? <p className="bad" role="alert" data-testid="stop">{f.stop}</p>
        : <p data-testid="counts">{n(f.rows, "row", "rows")}: <b>{c.new.toLocaleString("en-US")} new</b>{c.here > 0 && `, ${c.here.toLocaleString("en-US")} here already`}{c.skip > 0 && `, ${c.skip.toLocaleString("en-US")} left out`}{c.ask > 0 && `, ${c.ask.toLocaleString("en-US")} waiting for your answer`}{c.bad > 0 && <>, <b className="bad">{n(c.bad, "stays behind", "stay behind")}</b></>}.</p>}
      {f.says.map((s: string) => <p key={s} className="warn">{s}</p>)}
      {f.heads.ask && f.kind && <label className="line" data-testid="heads"><span>What is the first row of this file?</span>
        <select value={f.heads.none ? "no" : "yes"} onChange={(e) => change({ heads: e.target.value, columns: undefined })}><option value="yes">A heading</option><option value="no">Already the first entry, there is no heading</option></select></label>}
      {two && f.dates.order && !f.dates.mixed && !sent.dates && <p className="muted" data-testid="order">Dates are read {f.dates.order === "dmy" ? "day" : "month"} first: {f.dates.example} is {f.dates.order === "dmy" ? day(two[1], two[0]) : day(two[0], two[1])}.</p>}
      {two && (!f.dates.order || f.dates.mixed || sent.dates) && <label className="line" data-testid="dates"><span>{f.dates.mixed ? "This file writes its dates in two ways. " : ""}What is {f.dates.example}?</span>
        <select value={sent.dates ?? ""} onChange={(e) => change({ dates: e.target.value || undefined })}><option value="">Please say</option><option value="mdy">{day(two[0], two[1])} (month first)</option><option value="dmy">{day(two[1], two[0])} (day first)</option></select></label>}
      {(f.names_unclear || sent.names) && <label className="line" data-testid="names"><span>Which is the last name, in a cell without a comma?</span>
        <select value={sent.names ?? ""} onChange={(e) => change({ names: e.target.value || undefined })}><option value="">Please say</option><option value="first_last">The last word (Anna Meyer)</option><option value="last_first">The first word (Meyer Anna)</option></select></label>}
      {f.first.length > 0 && <div className="first" data-testid="first">{f.first.map((r: any) => <dl key={r.row}><dt className="muted">Row {r.row}, as it is understood</dt>{r.as.map(([k, v]: [string, string], i: number) => <div key={i}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>)}</div>}
      {theirs.map((u: any) => <p key={u.head + u.behind} className="warn" data-testid="theirs">Whose is &ldquo;{u.head}&rdquo;? It stands behind &ldquo;{u.behind}&rdquo;, so it is not used. If it is the patient&apos;s own, say so under &ldquo;What each column is&rdquo;.</p>)}
      {grave.length > 0 && <p className="warn" data-testid="grave">Look at {grave.length === 1 ? "this column" : "these columns"}: not used, though the heading sounds important: {grave.map((u: any) => `${u.head} (${n(u.filled, "row", "rows")}, such as “${u.example.slice(0, 40)}”)`).join(", ")}.</p>}
      {unused.length > 0 && <p data-testid="unused">Not brought in, no place for {unused.length === 1 ? "it" : "them"} here: {unused.map((u: any) => `${u.head} (${n(u.filled, "row", "rows")})`).join(", ")}.</p>}
      {f.columns.length > 0 && <details open={!!f.stop && !!f.kind || undefined}><summary>What each column is ({f.columns.length})</summary>
        <div className="cols">{f.columns.map((k: any, i: number) => k.ours ? null : <label key={i} className="line"><span><b>{k.head}</b> <span className="muted">{k.example && `“${k.example.slice(0, 40)}”`}</span></span>
          <select value={k.field} onChange={(e) => change({ columns: { ...sent.columns, [i]: e.target.value } })}><option value="">Not needed</option>{f.fields.map(([v, label]: [string, string]) => <option key={v} value={v}>{label}</option>)}</select></label>)}</div></details>}
      {f.bad.length > 0 && <details open={f.bad.length < 6 || undefined} data-testid="bad"><summary>Rows that stay behind ({c.bad})</summary><ul>{f.bad.map((b: any) => <li key={b.row}>Row {b.row}: {b.why}</li>)}</ul>{c.bad > f.bad.length && <p className="muted">The first {f.bad.length}. All of them stand in the file below.</p>}</details>}
      {f.waiting.length > 0 && <details open data-testid="waiting"><summary>Waiting for your answer below ({c.ask})</summary><ul>{f.waiting.map((s: any) => <li key={s.why}>{n(s.n, "row", "rows")}: {s.why}</li>)}</ul></details>}
      {f.skipped.length > 0 && <details open data-testid="skipped"><summary>Left out, and here already ({c.skip + c.here})</summary><ul>{f.skipped.map((s: any) => <li key={s.why}>{n(s.n, "row", "rows")}: {s.why}</li>)}</ul></details>}
      {f.notes.length > 0 && <details data-testid="notes"><summary>Something to know about these rows ({f.with_notes})</summary><ul>{f.notes.map((b: any) => <li key={b.row}>Row {b.row}: {b.why}</li>)}</ul></details>}
      {f.leftovers && <p><button onClick={() => save(f.name, f.leftovers)} data-testid="left">Download {f.left === 1 ? "this row" : `these ${f.left.toLocaleString("en-US")} rows`} with the reasons</button></p>}
    </div>);
}

// An insurer's name is not what a claim needs: one payer ID typed here goes to all its patients.
function Payers({ rows, typed, setTyped, changed, say }: { rows: any[]; typed: Record<string, string>; setTyped: (t: Record<string, string>) => void; changed: boolean; say: () => void }) {
  return (
    <form className="card" data-testid="payers" onSubmit={(e) => { e.preventDefault(); say(); }}><h2>Payer IDs of these insurers</h2>
      <p className="muted">Claims go to a payer ID, and the file only has names. An insurer without one is not brought in: its patients come without insurance, and they stand in the file to correct.</p>
      {rows.map((r) => <label key={r.name} className="line"><span><b>{r.name}</b> <span className="muted">{n(r.n, "patient", "patients")}</span></span>
        <input maxLength={80} value={typed[r.name] ?? r.payer_id} onChange={(e) => setTyped({ ...typed, [r.name]: e.target.value })} placeholder="Payer ID" /></label>)}
      <button disabled={!changed}>Use these payer IDs</button></form>);
}

function TakeBack({ b, onClose, onDone }: { b: any; onClose: () => void; onDone: (kept: number) => void }) {
  const [reason, setReason] = useState(""), [busy, setBusy] = useState(false), [err, setErr] = useState(""), [stay, setStay] = useState<any>(null);
  const told = useRef(0);
  async function press(e: React.FormEvent) {
    e.preventDefault();
    if (busy || Date.now() - told.current < 700) return;                // Enter pressed twice must not answer a warning nobody has read
    setBusy(true); setErr("");
    try { onDone((await api<any>(`/bring-over/${b.bring_id}/take-back`, { body: { reason, keep: stay?.keep ?? [] } })).kept); return; }
    catch (x: any) { if (x.detail?.code === "worked_on") { setStay(x.detail); told.current = Date.now(); } else setErr(!x.status || x.status >= 500 ? "The server did not answer. Close this window: the list says whether it was taken back." : errText(x)); }
    setBusy(false);
  }
  return (
    <Modal label="Take this import back" narrow testId="take-back" onClose={() => !busy && onClose()}>
      <form onSubmit={press} style={{ display: "grid", gap: 12 }}>
        <h2>Take this import back</h2>
        <p style={{ margin: 0 }}>{list(b.made)} of {when(b.brought_at)} are removed again. Charts that were here before stay.</p>
        {stay && <div className="callout" data-testid="worked-on"><b>{stay.message} {stay.keep.length === 1 ? "It stays as it is, with everything on it." : "They stay as they are, with everything on them."}</b>
          <ul>{stay.some.map((p: any) => <li key={p.patient_id}>{p.name}, born {dateWords(p.dob)}</li>)}</ul>{stay.keep.length > stay.some.length && <p className="muted" style={{ margin: 0 }}>and {stay.keep.length - stay.some.length} more</p>}</div>}
        <label>Why<input data-autofocus required minLength={3} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="wrong file" /></label>
        {err && <p className="bad" role="alert" style={{ margin: 0 }}>{err}</p>}
        <div className="row"><button className="primary" disabled={busy}>{busy ? "Taking back…" : stay ? "Take back all the others" : "Take back"}</button><button type="button" onClick={onClose} disabled={busy}>Cancel</button></div>
      </form></Modal>);
}
