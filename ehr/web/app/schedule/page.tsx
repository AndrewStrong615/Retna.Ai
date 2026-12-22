"use client";
// Front desk: the day's appointments, book (find or register the patient), check in.
// Check-in runs the insurance check and opens the visit for the technician in one step.
import { useEffect, useRef, useState } from "react";
import { clock } from "@/lib/time";
import { api, errText, link } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";
import { usd } from "@/components/Account";
import { TOLD } from "@/components/FollowUps";
import { LanguageChip } from "@/components/Language";
import { PatientPicker, type Patient } from "@/components/PatientPicker";

const local = (d = new Date()) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString();

export default function Schedule() {
  const [date, setDate] = useState(local().slice(0, 10));
  const [got, setGot] = useState<{ day: string; rows: any[] }>({ day: "", rows: [] });
  const rows = got.day === date ? got.rows : [];   // never one day's list under another date
  const [providers, setProviders] = useState<{ user_id: string; full_name: string }[]>([]);
  const [booking, setBooking] = useState<{ p: Patient; at: string; provider: string; reason: string; move?: string } | null>(null);   // move: the appointment that gets another time
  const [second, setSecond] = useState<any[] | null>(null);   // the patient's other bookings that day: asked before a second one
  const [adding, setAdding] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [seen, setSeen] = useState<{ a: any; by: string } | null>(null);   // the doctor signed a visit today before this check-in: which visit is it?
  const asked = useRef(0);   // the newest request wins: a late answer never shows one day's rows under another date
  const shownDay = useRef(date); shownDay.current = date;   // the day on screen now, not the one when a button was pressed
  const load = (n = ++asked.current, day = shownDay.current, background = false) => api(`/appointments?day=${day}`, { background }).then((r) => { if (n === asked.current) setGot({ day, rows: r }); })
    .catch((x) => { if (n === asked.current && !background) setMsg({ text: errText(x), cls: "bad" }); });
  useEffect(() => {
    void load();
    const t = setInterval(() => void load(asked.current, shownDay.current, true), 20000);   // shows who the doctor is finished with
    return () => clearInterval(t);
  }, [date]);
  useEffect(() => void api("/providers").then(setProviders).catch(() => {}), []);

  async function book(anyway = false) {
    const b = booking!, starts_at = new Date(b.at).toISOString(), provider_id = b.provider || (b.move ? undefined : providers[0]?.user_id);
    try {
      const r: any = b.move ? await api(`/appointments/${b.move}/move`, { body: { starts_at, provider_id } })
        : await api("/appointments" + (anyway ? "?confirm_second=true" : ""), { body: { patient_id: b.p.patient_id, provider_id, starts_at, reason: b.reason || undefined } });
      setMsg({ text: `${b.move ? "Moved" : "Booked"} ${b.p.last_name}, ${b.p.first_name}: ${new Date(b.at).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })} ${clock(starts_at)}.${r.late ? TOLD : ""}`, cls: "ok" });
      close(); setDate(b.at.slice(0, 10)); load();
    } catch (x: any) {
      if (x.detail?.already_booked) { setMsg(null); setSecond(x.detail.already_booked); } else setMsg({ text: errText(x), cls: "bad" });
    }
  }
  const close = () => { setBooking(null); setAdding(false); setSecond(null); };
  const change = (b: typeof booking) => { setBooking(b); setSecond(null); };
  const move = (a: any) => { setMsg(null); setAdding(true); change({ p: a, at: local(new Date(a.starts_at)).slice(0, 16), provider: providers.some((p) => p.user_id === a.provider_id) ? a.provider_id : "" /* left the clinic: choose */, reason: a.reason ?? "", move: a.appointment_id }); };
  async function checkIn(a: any, was?: boolean) {
    setSeen(null);
    try {
      const r = await api(`/appointments/${a.appointment_id}/check-in${was === undefined ? "" : `?seen=${was}`}`, { method: "POST" });
      const e = r.eligibility, to = r.joined ? `The visit was already ${r.encounter.status === "signed" || r.encounter.status === "billed" ? "seen and signed" : "open"}; this appointment now belongs to it.` : "Sent to the technician.";
      setMsg(!e ? { text: `${a.last_name} checked in, but the insurance could not be checked: it is on the task list. ${to}`, cls: "warn" }
        : e.active ? { text: `${a.last_name} checked in. Insurance active (${e.plan_name}), copay $${Number(e.copay ?? 0).toFixed(2)}. ${to}`, cls: "ok" }
        : { text: `${a.last_name} checked in, but insurance is NOT active: ${e.detail}. ${to} Collect payment details.`, cls: "warn" });
      load();
    } catch (x: any) { if (x.detail?.seen_by) { setMsg(null); setSeen({ a, by: x.detail.seen_by }); } else { if (x.detail?.doctor_left) move(a); setMsg({ text: errText(x), cls: "bad" }); } }
  }
  async function mark(a: any, status: string) {
    try { await api(`/appointments/${a.appointment_id}/status`, { body: { status } }); load(); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  }

  const shift = (d: number) => { const x = new Date(date + "T12:00:00"); x.setDate(x.getDate() + d); setDate(local(x).slice(0, 10)); };
  const dayName = new Date(date + "T12:00:00").toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
  const notActive = rows.filter((a) => a.insurance_active === false);
  const seenBy = (a: any) => a.status === "checked-in" && ["signed", "billed"].includes(a.visit_status);
  const left = (a: any) => { if (confirm(`Did ${a.first_name} ${a.last_name} leave without being seen? They go to the follow-ups to book. If anything was measured, the doctor still has the visit to finish or cancel.`)) mark(a, "left"); };
  const ST: Record<string, string> = { "checked-in": "ok", scheduled: "", "no-show": "bad", cancelled: "", left: "bad" };
  return (
    <Shell crumb={<b>Schedule</b>} right={<><button className="mini" onClick={() => shift(-1)} aria-label="Previous day">‹</button>
      <input type="date" value={date} onChange={(e) => setDate(e.target.value)} className="datechip" aria-label="Day" />
      <button className="mini" onClick={() => shift(1)} aria-label="Next day">›</button></>}>
      <div className="ph"><div><h1>Schedule</h1><div className="sub">{dayName} · {rows.length} appointment{rows.length === 1 ? "" : "s"} · {rows.filter((a) => a.status === "checked-in").length} arrived</div></div>
        <div className="r"><button className="primary" onClick={() => (adding ? close() : setAdding(true))}>{adding ? "Close" : "+ Book appointment"}</button></div></div>
      <Msg m={msg} />
      {seen && <div className="callout" role="alert" style={{ marginBottom: 14 }}><b>{seen.by} has already seen {seen.a.first_name} {seen.a.last_name} today and signed the visit.</b>
        <div>Was that this appointment ({clock(seen.a.starts_at)}{seen.a.reason ? `, ${seen.a.reason}` : ""})?</div>
        <div className="row" style={{ marginTop: 10, gap: 8 }}><button className="mini" onClick={() => checkIn(seen.a, true)}>Yes, already seen</button>
          <button className="mini" onClick={() => checkIn(seen.a, false)}>No, here for another visit</button><button className="link" onClick={() => setSeen(null)}>Cancel</button></div></div>}
      {adding && (
        <div className="card">
          {!booking ? <PatientPicker action="Book" onPick={(p) => change({ p, at: local().slice(0, 16), provider: providers[0]?.user_id ?? "", reason: "" })} /> : (
            <>
              <h2>{booking.move && "Move: "}{booking.p.last_name}, {booking.p.first_name} <LanguageChip p={booking.p} ask /></h2>
              <div className="grid">
                <label>When<input type="datetime-local" value={booking.at} onChange={(e) => change({ ...booking, at: e.target.value })} /></label>
                <label>Provider<select value={booking.provider} onChange={(e) => change({ ...booking, provider: e.target.value })}>
                  {booking.move && !booking.provider && <option value="">Choose a doctor</option>}
                  {providers.map((p) => <option key={p.user_id} value={p.user_id}>{p.full_name}</option>)}</select></label>
                <label>Reason<input value={booking.reason} disabled={!!booking.move} onChange={(e) => change({ ...booking, reason: e.target.value })} placeholder="e.g. glaucoma follow-up" /></label>
              </div>
              {second && <div className="callout" role="alert" style={{ marginTop: 14 }}><b>Already booked that day:</b>
                {second.map((s) => <div key={s.appointment_id}>{clock(s.starts_at)} with {s.provider}{s.reason ? `, ${s.reason}` : ""}</div>)}
                <button className="mini" style={{ marginTop: 10 }} onClick={() => book(true)}>Book a second appointment</button></div>}
              <p /><div className="row"><button className="primary" onClick={() => book()} disabled={!booking.at || (!!booking.move && !booking.provider)}>{booking.move ? "Move" : "Book"}</button><button onClick={() => (booking.move ? close() : change(null))}>{booking.move ? "Cancel" : "Back"}</button></div>
            </>
          )}
        </div>
      )}
      <table>
        <thead><tr><th>Time</th><th>Patient</th><th>Reason</th><th>Insurance</th><th>Status</th><th /></tr></thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.appointment_id} className={a.status === "scheduled" && a === rows.find((x) => x.status === "scheduled") ? "sel" : ""}>
              <td className="mono muted">{clock(a.starts_at)}</td>
              <td><a className="nmlink" href={link(`/patient?id=${a.patient_id}`)}>{a.last_name}, {a.first_name}</a> <LanguageChip p={a} /></td>
              <td className="muted">{a.reason}</td>
              <td>{a.insurance_active == null ? <span className="pill">checked at check-in</span> : a.insurance_active ? <span className="pill ok">active{Number(a.copay) > 0 && `, copay ${usd(a.copay)}`}</span> : <span className="pill bad">not active</span>}
                {Number(a.balance) > 0 && <> <a className="pill warn" href={link(`/patient?id=${a.patient_id}`)}>owes {usd(a.balance)}</a></>}</td>
              <td>{seenBy(a) ? <span className="pill ok">seen, ready for checkout</span> : <span className={"pill " + (ST[a.status] ?? "warn")}>{a.status}</span>}</td>
              {/* someone who comes on another day is moved to today first, then checked in */}
              <td style={{ textAlign: "right" }}>{a.status === "scheduled" ? <span className="row" style={{ justifyContent: "flex-end", gap: 6 }}>
                {a.days_away === 0 && <button className="primary mini" onClick={() => checkIn(a)}>Check in</button>}
                {a.days_away >= 0 && <button className="mini" onClick={() => move(a)}>Move</button>}
                {a.days_away <= 0 && <button className="mini" onClick={() => mark(a, "no-show")}>No-show</button>}
                <button className="mini" onClick={() => mark(a, "cancelled")}>Cancel</button></span> : a.status === "checked-in" && !seenBy(a) && !a.note_started ? <button className="mini" onClick={() => left(a)}>Left</button> : a.status === "left" && a.days_away === 0 ? <button className="mini" onClick={() => mark(a, "checked-in")}>Still here</button> : <span className="muted">⋯</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {got.day === date && rows.length === 0 && <p className="muted" style={{ padding: "12px 10px" }}>No appointments on this day.</p>}
      {notActive.map((a) => <div key={a.appointment_id} className="callout r" style={{ marginTop: 18 }}><b>{a.last_name}, {a.first_name}:</b> insurance came back not active at check-in. Ask for a new card or self-pay before the doctor sees them.</div>)}
    </Shell>
  );
}
