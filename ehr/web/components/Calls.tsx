"use client";
// A patient's phone call to the doctor and the answer back (backend app/calls.py, which decides everything: what goes first, whose patient, the drug check).
// TakeCall: the front desk's box on the patient's page. DoctorCalls: the doctor's cards, one press each, on Tasks and on the chart. WaitingCalls: the desk sees
// what nobody has answered yet. CallHistory: every call with its answers, on the chart.
import { useEffect, useRef, useState } from "react";
import { api, errText, link, role } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { clock, dateWords, minsSince, span } from "@/lib/time";
import { whenFree } from "@/lib/urgent";
import { LanguageChip } from "./Language";

type Med = { med_id: string; line: string; alerts: { severity: string; message: string }[] };
type Call = { call_id: string; patient_id: string; first_name: string; last_name: string; said: string; words: string[]; urgent: boolean; first: boolean; state: string; taken_at: string; taken_by_name: string; call_back: string | null; whose: string | null; mine: boolean;
  starts_at: string | null; booking: string | null; answer_id: string | null; answer: string | null; doctor: string | null; answered_at: string | null; answer_words: string | null; not_told: string | null;
  beside?: { visit: { date_of_service: string; doctor: string; assessment: string | null } | null; next: { starts_at: string; reason: string | null; doctor: string } | null; treatments: { name: string; drug: string | null; eye: string; ago: string }[]; medicines: Med[]; allergies: string[]; problems: string[] } };
// The sidebar has read the open calls again; whoever changed one asks it to look at once.
export const CALLS = "aetheris:calls";
export const callsChanged = () => dispatchEvent(new Event(CALLS));

export const ANSWER: Record<string, string> = { today: "come today", week: "come this week", refill: "refill ordered", line: "answered", callback: "will call the patient", spoke: "spoke with the patient", booked: "the booking is fine", mistake: "not this patient's call" };
const age = (s: string) => { const m = minsSince(s) ?? 0; return m < 1 ? "just now" : m < 48 * 60 ? `${span(m)} ago` : `${Math.floor(m / 1440)} days ago`; };
const at = (s: string) => `${dateWords(new Date(s).toLocaleDateString("en-CA"))}, ${clock(s)}`;
const Why = ({ c }: { c: { words: string[]; urgent: boolean } }) => <>{c.words.map((w) => <span key={w} className="chip bad">{w}</span>)}{c.urgent && !c.words.length && <span className="chip bad">put first by hand</span>}</>;

// ---------- taking a call ----------

export function TakeCall({ pid, phone, calls, onSaved }: { pid: string; phone: string | null; calls: any[]; onSaved: () => unknown }) {
  const [said, setSaid] = useState(""), [other, setOther] = useState(""), [first, setFirst] = useState(false);
  const [why, setWhy] = useState<string[]>([]), [busy, setBusy] = useState(false), [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const id = useRef(""), text = useRef(""); text.current = said;
  useEffect(() => askBeforeLeaving(() => (text.current.trim() ? "The patient's call is not sent to the doctor yet. Leave anyway?" : "")), []);
  useEffect(() => {
    if (!said.trim()) return setWhy([]);
    let on = true;
    const t = setTimeout(() => api<{ first: string[] }>(`/patients/${pid}/calls/check`, { body: { said }, background: true }).then((r) => { if (on) setWhy(r.first); }).catch(() => {}), 300);   // the server looks again when it is saved
    return () => { on = false; clearTimeout(t); };
  }, [said, pid]);
  const send = async () => {
    if (busy || said.trim().length < 3) return;
    setBusy(true);
    id.current ||= crypto.randomUUID();   // the same call until it is saved: sending again after a lost answer makes no second one
    try {
      const c = await api<Call>(`/patients/${pid}/calls`, { body: { call_id: id.current, said, phone: other.trim() || null, first } });
      id.current = ""; setSaid(""); setOther(""); setFirst(false); setWhy([]);
      setMsg(c.urgent ? { cls: "bad", text: "On top of the doctors' lists now. Tell a doctor yourself as well if nobody answers within a few minutes." } : { cls: "ok", text: "On the doctors' list. Their answer comes back as a task for the front desk." });
    } catch (x) { setMsg({ cls: "bad", text: `Not sent: ${errText(x)}` }); }
    setBusy(false); callsChanged(); await onSaved();
  };
  const waits = calls.filter((c) => c.state !== "answered");
  return (
    <section className="box takecall" aria-labelledby="tc-h" data-testid="take-call"><h3 id="tc-h">Patient called</h3>
      <form onSubmit={(e) => { e.preventDefault(); void send(); }}>
        <label>What do they say?<input value={said} maxLength={500} autoComplete="off" placeholder="e.g. right eye hurts since last night" disabled={busy} onChange={(e) => { setSaid(e.target.value); setMsg(null); id.current = ""; }} /></label>
        {why.length > 0 && <p className="tellnow" role="alert" data-testid="tell-now"><b>Tell the doctor now:</b> {why.join(", ")}</p>}
        <div className="row"><label className="num">Call back at<input type="tel" value={other} maxLength={40} autoComplete="off" placeholder={phone ?? "no number on the chart"} disabled={busy} onChange={(e) => { setOther(e.target.value); id.current = ""; }} /></label>
          {!why.length && <label className="row tick"><input type="checkbox" checked={first} disabled={busy} onChange={(e) => { setFirst(e.target.checked); id.current = ""; }} /> Sounds urgent: put it first</label>}
          <button className="primary" disabled={busy || said.trim().length < 3}>{busy ? "Sending…" : "Send to the doctor"}</button></div>
      </form>
      {msg && <p className={"msg " + msg.cls} role="status">{msg.text}</p>}
      {waits.map((c) => <Waiting key={c.call_id} c={c} done={onSaved} />)}
    </section>);
}

/** One open call as the staff see it: who has it and for how long. Written on the wrong chart, it can be taken off until a doctor has answered. */
function Waiting({ c, name, done }: { c: any; name?: React.ReactNode; done: () => unknown }) {
  const [why, setWhy] = useState<string | null>(null), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const off = async () => { setBusy(true); try { await api(`/calls/${c.call_id}/mistake`, { body: { reason: why } }); setWhy(null); setErr(""); callsChanged(); } catch (x) { setErr(errText(x)); } setBusy(false); await done(); };
  return <div className={"waitcall" + (c.first ? " first" : "")} data-testid="waiting-call">
    <div>{name && <>{name} · </>}“{c.said}” <Why c={c} /></div>
    <div className="m">{c.state === "told" ? <b>{c.doctor}: come today. The patient has not been told: it stands in the front desk&apos;s tasks.</b> : c.state === "callback" ? <>{c.doctor} will call the patient ({age(c.answered_at)})</> : <b>No doctor has answered yet</b>} · called {age(c.taken_at)}
      {!c.answer && why === null && <> <button className="link" onClick={() => setWhy("")}>Not this patient…</button></>}</div>
    {why !== null && <form className="row" onSubmit={(e) => { e.preventDefault(); void off(); }}><label style={{ flex: "1 1 200px" }}>Why does this call not belong here?<input autoFocus required minLength={3} maxLength={300} value={why} onChange={(e) => setWhy(e.target.value)} /></label>
      <button className="mini" disabled={busy}>Take it off</button><button type="button" className="mini" onClick={() => setWhy(null)}>Back</button></form>}
    {err && <p className="bad" role="alert">{err}</p>}
  </div>;
}

function useCalls(path: string) {
  const [rows, setRows] = useState<Call[] | null>(null), [err, setErr] = useState(""), moved = useRef(0), sent = useRef(0), ids = useRef<string | null>(null);
  const load = async (background = false) => {
    const n = ++sent.current;
    try {
      const got = await api<Call[]>(path, { background });
      if (n !== sent.current) return;
      whenFree(() => { if (n !== sent.current) return; setErr(""); setRows(got);
        const now = String(got.map((c) => c.call_id)); if (ids.current !== null && ids.current !== now) moved.current = Date.now(); ids.current = now; });
    } catch (x) { if (n === sent.current) setErr(errText(x)); }
  };
  useEffect(() => {
    void load();
    const t = setInterval(() => void load(true), 20000), back = () => { if (document.visibilityState === "visible") void load(true); };
    addEventListener("focus", back);
    return () => { sent.current++; clearInterval(t); removeEventListener("focus", back); };
  }, [path]);
  return { rows, err, load, moved };
}

/** The front desk's Tasks page: what no doctor has answered. */
export function WaitingCalls() {
  const { rows, err, load } = useCalls("/calls?brief=true");
  if (err) return <p className="bad" role="alert">Could not check for calls that wait for a doctor: {err}</p>;
  if (!rows?.length) return null;
  return <section aria-label="Calls that wait for a doctor" className="calls" style={{ marginBottom: 26 }}><h2>Calls that wait for a doctor</h2>
    {rows.map((c) => <Waiting key={c.call_id} c={c} done={load} name={<><a className="nmlink" href={link(`/patient?id=${c.patient_id}`)}>{c.last_name}, {c.first_name}</a> <LanguageChip p={c as any} /></>} />)}</section>;
}

// ---------- the doctor's answer ----------

export function DoctorCalls({ patient, answered }: { patient?: string; answered?: () => unknown }) {
  const { rows, err, load, moved } = useCalls("/calls" + (patient ? `?patient_id=${patient}` : ""));
  const [mine, setMine] = useState<Record<string, { c: Call; now: any }>>({});   // answered here: stays as one line with "Change", so that a slip of the finger can be put right
  const [note, setNote] = useState<{ id: string; text: string } | null>(null);   // why a press did nothing, when its card is gone (another doctor was faster)
  const text = useRef<Record<string, string>>({});
  useEffect(() => askBeforeLeaving(() => (Object.values(text.current).some((t) => t.trim()) ? "Your answer to a patient's call is not sent yet. Leave anyway?" : "")), []);
  if (err && !rows) return <p className="bad" role="alert">Could not check for patients&apos; calls: {err}</p>;
  const open = rows ?? [], gone = Object.values(mine).filter((x) => !open.some((c) => c.call_id === x.c.call_id));
  const lost = note && !open.some((c) => c.call_id === note.id) ? note.text : "";
  if (!open.length && !gone.length && !lost) return null;
  const card = (c: Call) => <Card key={c.call_id} c={c} chart={!!patient} moved={moved} typed={(t) => { text.current[c.call_id] = t; }} done={async (now, failed) => {
    setNote(failed ? { id: c.call_id, text: failed } : null);
    if (now) { setMine((m) => ({ ...m, [c.call_id]: { c, now } })); text.current[c.call_id] = ""; }
    callsChanged(); await load(); if (now) await answered?.();
  }} />;
  const [ours, others] = [open.filter((c) => c.first || c.mine), open.filter((c) => !c.first && !c.mine)];
  return (
    <section aria-label="Patients' calls" className="calls" data-testid="calls"><h2>{patient ? "The patient called" : "Patients' calls"}</h2>
      {err && <p className="bad" role="alert">Could not refresh the calls: {err}</p>}
      {lost && <p className="msg bad" role="alert">{lost}</p>}
      {gone.map((x) => <Answered key={x.c.call_id} c={x.c} now={x.now} change={() => setMine((m) => { const { [x.c.call_id]: _, ...rest } = m; return { ...rest, [x.c.call_id]: { ...x, now: { ...x.now, change: true } } }; })}>
        {x.now.change && card({ ...x.c, answer_id: x.now.answer_id, answer: x.now.answer, first: false, state: "answered" })}</Answered>)}
      {ours.map(card)}
      {others.length > 0 && <details open={!ours.length}><summary>{others.length} of other doctors&apos; patients</summary>{others.map(card)}</details>}
    </section>);
}

export const Answered = ({ c, now, change, children }: { c: any; now: any; change: () => void; children: React.ReactNode }) => children ? <>{children}</> :
  <div className="answered" role="status" data-testid="answered-call"><span>✓ <b>{c.last_name}, {c.first_name}</b>: {ANSWER[now.answer]}{now.answer_words ? `, “${now.answer_words}”` : ""}.{["spoke", "booked"].includes(now.answer) ? "" : " The front desk tells the patient."}</span> <button className="link" aria-label={`Change the answer for ${c.first_name} ${c.last_name}`} onClick={change}>Change</button></div>;

function Card({ c, chart, moved, typed, done }: { c: Call; chart: boolean; moved: React.RefObject<number>; typed: (t: string) => void; done: (now?: any, failed?: string) => Promise<void> }) {
  const [words, setWords] = useState(""), [pick, setPick] = useState<string[] | null>(null), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const b = c.beside, name = `${c.first_name} ${c.last_name}`, meds = b?.medicines ?? [], stops = (m: Med) => m.alerts.filter((a) => a.severity === "stop").map((a) => a.message);
  const chosen = meds.filter((m) => pick?.includes(m.med_id)), only = meds.length === 1 && !stops(meds[0]).length ? meds[0] : null;
  const send = async (answer: string, refill = chosen) => {
    if (busy) return;
    if (Date.now() - (moved.current ?? 0) < 700) return setErr("The list changed in this moment, so nothing was sent. Check the name and press again.");   // that press may have been meant for another patient
    setBusy(true); setErr("");
    try { await done(await api(`/calls/${c.call_id}/answer`, { body: { answer, words: words.trim() || null, was: c.answer_id, refills: refill.map((m) => ({ med_id: m.med_id, line: m.line, despite: stops(m) })) } })); }
    catch (x: any) { const m = x?.detail?.message ?? errText(x); setErr(m); setBusy(false); return done(undefined, `${name}: ${m}`); }   // answered by somebody else, or the chart has changed: the list is read again
    setBusy(false); setWords(""); setPick(null);   // "I will call": the card stays
  };
  const press = (answer: string, label: string, more: { off?: boolean; main?: boolean } = {}) => <button className={more.main ? "primary" : ""} disabled={busy || more.off} aria-label={`${label}: ${name}`} onClick={() => void send(answer)}>{label}</button>;
  return (
    <article className={"call" + (c.first ? " first" : "")} aria-label={`Call of ${name}`} data-testid="call">
      <header>{!chart && <a className="nmlink" href={link(`/patient?id=${c.patient_id}`)}>{c.last_name}, {c.first_name}</a>} <LanguageChip p={c as any} /> <span className="m">{c.call_back ? <a href={`tel:${c.call_back.replace(/[^\d+]/g, "")}`}>{c.call_back}</a> : "no number on the chart"}</span>
        <span className={"when" + (c.first ? " bad" : "")}>called {age(c.taken_at)}</span></header>
      <p className="said">“{c.said}”</p>
      <p className="whyrow"><Why c={c} />{c.starts_at && <span className="chip">{c.booking === "cancelled" ? "was booked for " : "booked for "}{at(c.starts_at)}{c.booking === "cancelled" ? ", cancelled" : ""}</span>}{!c.mine && c.whose && <span className="chip">{c.whose}&apos;s patient</span>}</p>
      {c.state === "told" && <p className="bad" role="alert"><b>{c.doctor} said &quot;come today&quot; {age(c.answered_at!)}, and nobody has told the patient yet.</b></p>}
      {c.state === "callback" && <p className={c.first ? "bad" : "m"}>{c.doctor} wanted to call {age(c.answered_at!)}{c.answer_words ? `: “${c.answer_words}”` : ""}</p>}
      {b && <dl className="beside">
        <div><dt>Last visit</dt><dd>{b.visit ? <>{dateWords(b.visit.date_of_service)}, {b.visit.doctor}{b.visit.assessment ? `: ${b.visit.assessment}` : ""}</> : "none signed here"}</dd></div>
        {b.treatments.length > 0 && <div><dt>Last treated</dt><dd>{b.treatments.map((t, n) => <span key={n}>{n > 0 && "; "}<b>{t.ago}</b>: {t.name}{t.drug ? `, ${t.drug}` : ""} {t.eye}</span>)}</dd></div>}
        <div><dt>Medicines</dt><dd>{meds.map((m) => m.line).join("; ") || "none on the list"}</dd></div>
        <div><dt>Allergies</dt><dd>{b.allergies.join(", ") || "none on the list"}</dd></div>
        {b.next && <div><dt>Next booking</dt><dd>{at(b.next.starts_at)}{b.next.reason ? `, ${b.next.reason}` : ""}</dd></div>}
      </dl>}
      <label className="line">A line for the patient, if you like<input value={words} maxLength={500} disabled={busy} autoComplete="off" onChange={(e) => { setWords(e.target.value); typed(e.target.value); }} /></label>
      {pick && <fieldset className="refill"><legend>Refill, exactly as listed</legend>{meds.map((m) => <div key={m.med_id}><label className="row"><input type="checkbox" checked={pick.includes(m.med_id)} onChange={(e) => setPick(e.target.checked ? [...pick, m.med_id] : pick.filter((x) => x !== m.med_id))} /> {m.line}</label>
        {m.alerts.map((a) => <p key={a.message} className={a.severity === "stop" ? "bad" : "m"}>{a.message}</p>)}</div>)}</fieldset>}
      <div className="acts">
        {press("today", "Come today")}{press("week", "Come this week")}
        {only && !pick ? <button disabled={busy} onClick={() => void send("refill", [only])}>Refill {only.line}</button>
          : meds.length > 0 && (pick ? press("refill", chosen.some((m) => stops(m).length) ? "Refill in spite of the warning" : "Order this refill", { off: !chosen.length }) : <button aria-label={`Refill…: ${name}`} disabled={busy} onClick={() => setPick([])}>Refill…</button>)}
        {words.trim() && press("line", "Send only this line")}
        {c.starts_at && ["scheduled", "checked-in"].includes(c.booking ?? "") && press("booked", "The booking is fine", { off: chosen.length > 0 })}
        {c.state !== "callback" && press("callback", "I will call", { off: chosen.length > 0 })}
        {["callback", "told"].includes(c.state) && press("spoke", "I have spoken with them")}
      </div>
      {err && <p className="bad" role="alert">{err}</p>}
    </article>);
}

// ---------- the chart ----------

export function CallHistory({ calls }: { calls: any[] }) {
  calls = (calls ?? []).filter((c) => c.answers.length || c.state === "answered");   // one that waits stands above already
  if (!calls.length) return null;
  const list = (some: any[]) => some.map((c) => <div key={c.call_id} className="pastcall"><span className="m">{at(c.taken_at)}</span> “{c.said}” <span className="m">{c.starts_at ? "reason of a booking by" : "taken by"} {c.taken_by_name}</span>
    {c.answers.map((a: any) => <div key={a.answer_id}>{a.answer === "mistake" ? <>Taken off by {a.doctor}: “{a.words}”</> : <><b>{a.doctor}: {ANSWER[a.answer]}</b>{a.words ? `, “${a.words}”` : ""}{a.refills.length > 0 && `. Refill: ${a.refills.map((r: any) => r.line).join("; ")}`}</>} <span className="m">{at(a.answered_at)}</span></div>)}
    {!c.answers.length && <div className="m">Seen at the visit it was booked for.</div>}
    {c.desk_said && <div className="m">Front desk: {c.desk_said}</div>}</div>);
  return <section data-testid="call-history"><h3>Phone calls</h3>{list(calls.slice(0, 3))}{calls.length > 3 && <details><summary>{calls.length - 3} earlier</summary>{list(calls.slice(3))}</details>}</section>;
}
export const takesCalls = () => ["frontdesk", "technician", "admin"].includes(role() ?? "");
