"use client";
// The administrator's box for when the clinic is open (backend/app/hours.py): opening hours, lunch, the length of a visit, closed days, doctors' days away.
import { useEffect, useRef, useState } from "react";
import { api, errText } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { USUAL, type Entered, type Hours } from "@/lib/hours";
import { dateWords } from "@/lib/time";
import { Msg } from "@/components/Shell";
import { ymd, type Doctor } from "@/components/BookingTime";
import { TryAgain } from "@/components/TryAgain";

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"], WEEK = [1, 2, 3, 4, 5, 6, 0];
type M = { text: string; cls: string } | null;
const booked = (n: number) => (n ? ` ${n} patient${n === 1 ? " is" : "s are"} booked then: the front desk sees ${n === 1 ? "this patient" : "them"} on the schedule, to move or to keep.` : "");
const NONE = { who: "", from: "", to: "", label: "" };

export function ClinicHours() {
  const [h, setH] = useState<Hours | null>(null);
  const [f, setF] = useState<Entered>(USUAL);
  const [docs, setDocs] = useState<Doctor[]>([]);
  const [off, setOff] = useState(NONE);
  const [ticked, setTicked] = useState<string[]>([]);
  const [m, setM] = useState<M>(null);         // about the hours
  const [mOff, setMOff] = useState<M>(null);   // about closed days
  const [busy, setBusy] = useState(false), [lost, setLost] = useState("");   // lost: why the hours could not be loaded
  const year = ymd(new Date(Date.now() + 365 * 864e5)), holidays = (h?.holidays ?? []).filter((d) => d.day <= year);   // those after it only keep a return visit off that day
  const chosen = holidays.filter((d) => ticked.includes(d.day));   // one that was entered meanwhile is no longer a holiday to tick
  const show = (x: Hours) => { setH(x); setF(x.hours ?? USUAL); };
  const load = () => Promise.all([api<Hours>("/clinic/hours"), api<Doctor[]>("/providers")]).then(([x, d]) => { show(x); setDocs(d); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const edited = !!h && JSON.stringify(f) !== JSON.stringify(h.hours ?? USUAL), half = !!(off.from || off.to || off.label || chosen.length);
  useEffect(() => askBeforeLeaving(() => edited ? "The opening hours are not saved yet. Leave without saving them?" : half ? "The closed days are not added yet. Leave without adding them?" : "") as () => void, [edited, half]);
  const typed = useRef<Record<number, [string, string]>>({});   // a day unticked by mistake gets its times back
  const day = (i: number, v: [string, string] | null) => { setM(null); if (!v && f.days[i]) typed.current[i] = f.days[i]!; setF({ ...f, days: f.days.map((d, k) => (k === i ? v : d)) }); };
  const lunch = (k: 0 | 1, v: string) => { setM(null); const l: [string, string] = [...(f.lunch ?? ["", ""])] as any; l[k] = v; setF({ ...f, lunch: l[0] || l[1] ? l : null }); };
  const length = (id: string, v: string) => { setM(null); const { [id]: _, ...rest } = f.minutes ?? {}; setF({ ...f, minutes: v === "" ? { ...rest, [id]: "" as any } : { ...rest, [id]: Number(v) } }); };

  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setM(null);
    try {
      const x: any = await api("/clinic/hours", { method: "PUT", body: { hours: f, was: h!.hours } });
      show(x); setM({ text: `Saved. Booking offers only these times.${booked(x.booked)}`, cls: "ok" });
    } catch (x) { setM({ text: errText(x), cls: "bad" }); }
    setBusy(false);
  };
  const change = async (path: string, body: any, said: (x: any) => string) => {      // closed days: hours being typed above stay as they are
    setBusy(true); setMOff(null);
    try { const x: any = await api(path, { body }); setH({ ...x, hours: h!.hours }); setMOff({ text: said(x), cls: "ok" }); return true; } catch (x) { setMOff({ text: errText(x), cls: "bad" }); return false; } finally { setBusy(false); }
  };
  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    if (await change("/clinic/closures", [{ from_day: off.from, to_day: off.to || off.from, provider_id: off.who || null, label: off.who ? null : off.label || null }], (x) => `Added.${booked(x.booked)}`)) setOff({ ...NONE, who: off.who });
  };
  const close = async () => { if (await change("/clinic/closures", chosen.map((d) => ({ from_day: d.day, label: d.name })), (x) => `Closed on ${chosen.length} holiday${chosen.length === 1 ? "" : "s"}.${booked(x.booked)}`)) setTicked([]); };
  const today = ymd(new Date()), at = (timeZone?: string) => [1, 7].map((m) => new Date(Date.UTC(new Date().getFullYear(), m, 1)).toLocaleString("en-US", { timeZone })).join(), zone = h?.time_zone && at(h.time_zone) !== at() && h.time_zone;   // February and August: summer time differs
  return (
    <section className="box" data-testid="clinic-hours" style={{ marginTop: 24, maxWidth: 560 }}>
      <h2>Opening hours</h2>
      {h && <><form onSubmit={save} data-testid="hours-form"><fieldset disabled={busy} style={{ border: 0, padding: 0, margin: 0, minWidth: 0, display: "grid", gap: 8 }}>
        <p className="muted sm" style={{ margin: 0 }}>{h.hours ? "Booking fills in the first free time inside these hours. Another time can still be booked." : "Nothing is entered yet: booking assumes Monday to Friday, 9 to 5."}</p>
        {zone && <p className="warn sm" style={{ margin: 0 }}>The clinic's clock is set to {zone}, this computer's to {Intl.DateTimeFormat().resolvedOptions().timeZone}. Bookings are checked against the clinic's clock: have it corrected on the server before you enter the hours.</p>}
        {WEEK.map((i) => { const d = f.days[i]; return <div key={i} className="row" style={{ gap: 10, minHeight: 36 }}>
          <label className="row" style={{ width: 130, gap: 8 }}><input type="checkbox" checked={!!d} onChange={(e) => day(i, e.target.checked ? typed.current[i] ?? h.hours?.days[i] ?? ["09:00", "17:00"] : null)} />{DAYS[i]}</label>
          {d ? <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><input type="time" required aria-label={`${DAYS[i]} from`} value={d[0]} onChange={(e) => day(i, [e.target.value, d[1]])} style={{ width: 130 }} /> to <input type="time" required aria-label={`${DAYS[i]} to`} value={d[1]} onChange={(e) => day(i, [d[0], e.target.value])} style={{ width: 130 }} /></span> : <span className="muted">closed</span>}</div>; })}
        <div className="row" style={{ gap: 10 }}><span style={{ width: 130 }}>Lunch</span><span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><input type="time" aria-label="Lunch from" required={!!f.lunch} value={f.lunch?.[0] ?? ""} onChange={(e) => lunch(0, e.target.value)} style={{ width: 130 }} /> to <input type="time" aria-label="Lunch to" required={!!f.lunch} value={f.lunch?.[1] ?? ""} onChange={(e) => lunch(1, e.target.value)} style={{ width: 130 }} /></span>
          {f.lunch ? <button type="button" className="mini" onClick={() => { setM(null); setF({ ...f, lunch: null }); }}>No lunch</button> : <span className="muted sm">empty: no break</span>}</div>
        {docs.map((d) => <div key={d.user_id} className="row" style={{ gap: 10 }}><span>A visit with {d.full_name} takes</span><span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><input type="number" required min={5} max={120} step={5} aria-label={`Minutes with ${d.full_name}`} value={f.minutes?.[d.user_id] ?? 20} onChange={(e) => length(d.user_id, e.target.value)} style={{ width: 80 }} /> minutes</span></div>)}
        <div><button className="primary mini" disabled={busy || (!edited && !!h.hours)}>Save hours</button></div>
        <Msg m={m} />
      </fieldset></form>
      <h3 style={{ marginTop: 22 }}>Closed days and days away</h3>
      {h.closures.length === 0 && <p className="muted sm">None entered.</p>}
      {h.closures.map((c) => <div key={c.closure_id} className="row" data-testid="closure" style={{ gap: 10, padding: "4px 0" }}><span style={{ flex: 1 }}>{dateWords(c.from_day)}{c.to_day !== c.from_day && ` to ${dateWords(c.to_day)}`} · <b>{c.provider_id ? `${c.provider} away` : c.label ?? "Clinic closed"}</b></span>
        <button className="mini" disabled={busy} aria-label={`Remove ${c.provider ?? c.label ?? "closed"} ${c.from_day}`} onClick={() => change(`/clinic/closures/${c.closure_id}/remove`, {}, () => "Removed.")}>Remove</button></div>)}
      <form onSubmit={add} data-testid="closure-form" className="grid" style={{ marginTop: 10, alignItems: "end" }}>
        <label>Who<select value={off.who} onChange={(e) => setOff({ ...off, who: e.target.value })}><option value="">The whole clinic</option>{docs.map((d) => <option key={d.user_id} value={d.user_id}>{d.full_name}</option>)}</select></label>
        <label>From<input type="date" required min={today} max="2099-12-31" value={off.from} onChange={(e) => setOff({ ...off, from: e.target.value })} /></label>
        <label>To (empty: one day)<input type="date" min={off.from || today} max="2099-12-31" value={off.to} onChange={(e) => setOff({ ...off, to: e.target.value })} /></label>
        {!off.who && <label>Called (optional)<input maxLength={60} value={off.label} placeholder="e.g. Christmas Eve" onChange={(e) => setOff({ ...off, label: e.target.value })} /></label>}
        <div><button className="primary mini" disabled={busy}>Add</button></div>
      </form>
      {!!holidays.length && <details open={!h.closures.some((c) => !c.provider_id)} style={{ marginTop: 14 }}><summary>US holidays of the next twelve months</summary>
        <p className="muted sm">Tick the ones on which your clinic is closed.</p>
        <div style={{ display: "grid", gap: 6 }}>{holidays.map((d) => <label key={d.day} className="row" style={{ gap: 8 }}><input type="checkbox" checked={ticked.includes(d.day)} onChange={(e) => setTicked(e.target.checked ? [...ticked, d.day] : ticked.filter((x) => x !== d.day))} />{d.name}, {dateWords(d.day)}</label>)}</div>
        <button type="button" className="primary mini" style={{ marginTop: 10 }} disabled={busy || !chosen.length} onClick={close}>Close on the ticked days</button></details>}
      <Msg m={mOff} /></>}
      <TryAgain what="The opening hours could not be loaded." err={lost} again={load} />
    </section>
  );
}
