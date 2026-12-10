"use client";
// Front desk: the day's appointments, book (find or register the patient), check in.
// Check-in runs the insurance check and opens the visit for the technician in one step.
import { useEffect, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";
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

  return (
    <Shell title="Schedule">
      <Msg m={msg} />
      <div className="row" style={{ marginBottom: 12 }}>
        <input type="date" value={date} onChange={(e) => setDate(e.target.value)} style={{ width: 200 }} aria-label="Day" />
        <button className="primary" onClick={() => setAdding(!adding)}>{adding ? "Close" : "Book appointment"}</button>
      </div>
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
      <div className="card">
        <table>
          <thead><tr><th>Time</th><th>Patient</th><th>Reason</th><th>Insurance</th><th>Status</th><th /></tr></thead>
          <tbody>
            {rows.map((a) => (
              <tr key={a.appointment_id}>
                <td>{new Date(a.starts_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</td>
                <td><a href={link(`/patient?id=${a.patient_id}`)}>{a.last_name}, {a.first_name}</a></td>
                <td>{a.reason}</td>
                <td>{a.insurance_active == null ? <span className="muted">checked at check-in</span> : a.insurance_active ? <span className="chip ok">active</span> : <span className="chip bad">not active</span>}</td>
                <td><span className={"pill " + (a.status === "checked-in" ? "ok" : a.status === "scheduled" ? "" : "warn")}>{a.status}</span></td>
                <td className="row">{a.status === "scheduled" && <>
                  <button className="primary" onClick={() => checkIn(a)}>Check in</button>
                  <button className="link" onClick={() => mark(a, "no-show")}>No-show</button>
                  <button className="link" onClick={() => mark(a, "cancelled")}>Cancel</button></>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <p className="muted">No appointments on this day.</p>}
      </div>
    </Shell>
  );
}
