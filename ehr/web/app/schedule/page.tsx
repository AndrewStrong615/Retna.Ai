"use client";
// Front desk: the day's appointments, book (find or register the patient), check in.
// Check-in runs the insurance check and opens the visit for the technician in one step.
import { useEffect, useState } from "react";
import { clock } from "@/lib/time";
import { api, errText, link } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";
import { usd } from "@/components/Account";
import { PatientPicker, type Patient } from "@/components/PatientPicker";

const local = (d = new Date()) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString();

export default function Schedule() {
  const [date, setDate] = useState(local().slice(0, 10));
  const [rows, setRows] = useState<any[]>([]);
  const [providers, setProviders] = useState<{ user_id: string; full_name: string }[]>([]);
  const [booking, setBooking] = useState<{ p: Patient; at: string; provider: string; reason: string } | null>(null);
  const [adding, setAdding] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const load = () => api(`/appointments?day=${date}`).then(setRows).catch((x) => setMsg({ text: errText(x), cls: "bad" }));
  useEffect(() => void load(), [date]);
  useEffect(() => void api("/providers").then(setProviders).catch(() => {}), []);

  async function book() {
    const b = booking!;
    try {
      await api("/appointments", { body: { patient_id: b.p.patient_id, provider_id: b.provider || providers[0]?.user_id,
        starts_at: new Date(b.at).toISOString(), reason: b.reason || undefined } });
      setMsg({ text: `Booked ${b.p.last_name}, ${b.p.first_name}`, cls: "ok" });
      setBooking(null); setAdding(false); setDate(b.at.slice(0, 10)); load();
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  }
  async function checkIn(a: any) {
    try {
      const r = await api(`/appointments/${a.appointment_id}/check-in`, { method: "POST" });
      const e = r.eligibility;
      setMsg(e.active ? { text: `${a.last_name} checked in. Insurance active (${e.plan_name}), copay $${Number(e.copay ?? 0).toFixed(2)}. Sent to the technician.`, cls: "ok" }
        : { text: `${a.last_name} checked in, but insurance is NOT active: ${e.detail}. Sent to the technician; collect payment details.`, cls: "warn" });
      load();
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  }
  async function mark(a: any, status: string) {
    try { await api(`/appointments/${a.appointment_id}/status`, { body: { status } }); load(); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  }

  const shift = (d: number) => { const x = new Date(date + "T12:00:00"); x.setDate(x.getDate() + d); setDate(local(x).slice(0, 10)); };
  const dayName = new Date(date + "T12:00:00").toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
  const notActive = rows.filter((a) => a.insurance_active === false);
  const ST: Record<string, string> = { "checked-in": "ok", scheduled: "", "no-show": "bad", cancelled: "", left: "bad" };
  return (
    <Shell crumb={<b>Schedule</b>} right={<><button className="mini" onClick={() => shift(-1)} aria-label="Previous day">‹</button>
      <input type="date" value={date} onChange={(e) => setDate(e.target.value)} className="datechip" aria-label="Day" />
      <button className="mini" onClick={() => shift(1)} aria-label="Next day">›</button></>}>
      <div className="ph"><div><h1>Schedule</h1><div className="sub">{dayName} · {rows.length} appointment{rows.length === 1 ? "" : "s"} · {rows.filter((a) => a.status === "checked-in").length} arrived</div></div>
        <div className="r"><button className="primary" onClick={() => setAdding(!adding)}>{adding ? "Close" : "+ Book appointment"}</button></div></div>
      <Msg m={msg} />
      {adding && (
        <div className="card">
          {!booking ? <PatientPicker action="Book" onPick={(p) => setBooking({ p, at: local().slice(0, 16), provider: providers[0]?.user_id ?? "", reason: "" })} /> : (
            <>
              <h2>{booking.p.last_name}, {booking.p.first_name}</h2>
              <div className="grid">
                <label>When<input type="datetime-local" value={booking.at} onChange={(e) => setBooking({ ...booking, at: e.target.value })} /></label>
                <label>Provider<select value={booking.provider} onChange={(e) => setBooking({ ...booking, provider: e.target.value })}>
                  {providers.map((p) => <option key={p.user_id} value={p.user_id}>{p.full_name}</option>)}</select></label>
                <label>Reason<input value={booking.reason} onChange={(e) => setBooking({ ...booking, reason: e.target.value })} placeholder="e.g. glaucoma follow-up" /></label>
              </div>
              <p /><div className="row"><button className="primary" onClick={book}>Book</button><button onClick={() => setBooking(null)}>Back</button></div>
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
              <td><a className="nmlink" href={link(`/patient?id=${a.patient_id}`)}>{a.last_name}, {a.first_name}</a></td>
              <td className="muted">{a.reason}</td>
              <td>{a.insurance_active == null ? <span className="pill">checked at check-in</span> : a.insurance_active ? <span className="pill ok">active{Number(a.copay) > 0 && `, copay ${usd(a.copay)}`}</span> : <span className="pill bad">not active</span>}
                {Number(a.balance) > 0 && <> <a className="pill warn" href={link(`/patient?id=${a.patient_id}`)}>owes {usd(a.balance)}</a></>}</td>
              <td><span className={"pill " + (ST[a.status] ?? "warn")}>{a.status}</span></td>
              <td style={{ textAlign: "right" }}>{a.status === "scheduled" ? <span className="row" style={{ justifyContent: "flex-end", gap: 6 }}>
                <button className="primary mini" onClick={() => checkIn(a)}>Check in</button>
                <button className="mini" onClick={() => mark(a, "no-show")}>No-show</button>
                <button className="mini" onClick={() => mark(a, "cancelled")}>Cancel</button></span> : <span className="muted">⋯</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && <p className="muted" style={{ padding: "12px 10px" }}>No appointments on this day.</p>}
      {notActive.map((a) => <div key={a.appointment_id} className="callout r" style={{ marginTop: 18 }}><b>{a.last_name}, {a.first_name}:</b> insurance came back not active at check-in. Ask for a new card or self-pay before the doctor sees them.</div>)}
    </Shell>
  );
}
