"use client";
// Front desk: the day's appointments, book (find or register the patient), check in.
// Check-in runs the insurance check and opens the visit for the technician in one step.
import { useEffect, useRef, useState } from "react";
import { clock } from "@/lib/time";
import { api, DEMO, errText, go, link, qs, role } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";
import { usd } from "@/components/Account";
import { alsoThen, BookingTime, canBook, dayWords, ymd, type Doctor, type Slot } from "@/components/BookingTime";
import { TOLD } from "@/components/FollowUps";
import { ToMove } from "@/components/ToMove";
import { clinicClosed, closedDay, doctorAway, type Hours } from "@/lib/hours";
import { LanguageChip } from "@/components/Language";
import { PatientPicker, type Patient } from "@/components/PatientPicker";
import { TryAgain } from "@/components/TryAgain";

const local = (d = new Date()) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString();

export default function Schedule() {
  const [date, setDate] = useState(local().slice(0, 10));
  const [got, setGot] = useState<{ day: string; rows: any[] }>({ day: "", rows: [] });
  const rows = got.day === date ? got.rows : [];   // never one day's list under another date
  const [providers, setProviders] = useState<Doctor[]>([]);
  const [doctor, setDoctor] = useState("");   // whose day is shown; "" = everybody's
  const [booking, setBooking] = useState<Slot & { p: Patient; reason: string; move?: string; call?: { task: string; said: string; today: boolean } } | null>(null);   // move: the appointment that gets another time; call: from the task "Call the patient: come today", which the booking ends
  const [second, setSecond] = useState<any[] | null>(null);   // the patient's other bookings that day: asked before a second one
  const [asking, setAsking] = useState<{ of: string; ask: boolean }>({ of: "", ask: false });   // may this reason of this patient (of) be a complaint nobody has a word for? The desk says so with one press
  const eye = useRef(false);   // what was pressed there
  const [adding, setAdding] = useState(false);
  const begun = useRef(false); begun.current = adding;   // a form is open: a call that loads slowly does not take its place
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState(""), [noDoctors, setNoDoctors] = useState("");   // why the day, or the list of doctors, could not be loaded
  const [seen, setSeen] = useState<{ a: any; by: string } | null>(null);   // the doctor signed a visit today before this check-in: which visit is it?
  const asked = useRef(0);   // the newest request wins: a late answer never shows one day's rows under another date
  const shownDay = useRef(date); shownDay.current = date;   // the day on screen now, not the one when a button was pressed
  const [hours, setHours] = useState<Hours | null>(null);
  const load = (n = ++asked.current, day = shownDay.current, background = false) => api(`/appointments?day=${day}`, { background }).then((r) => { if (n === asked.current) { setGot({ day, rows: r }); setLost(""); } })
    .catch((x) => { if (n === asked.current && !background) setLost(errText(x)); });
  useEffect(() => {
    setLost(""); void load();
    const t = setInterval(() => void load(asked.current, shownDay.current, true), 20000);   // shows who the doctor is finished with
    return () => clearInterval(t);
  }, [date]);
  useEffect(() => void api<Hours>("/clinic/hours", { background: true }).then(setHours).catch(() => {}), [got]);   // only for the words "closed" and "away" under the date
  const loadDoctors = () => api("/providers").then((x) => { setProviders(x); setNoDoctors(""); }).catch((x) => setNoDoctors(errText(x)));
  useEffect(() => void loadDoctors(), []);
  useEffect(() => setBooking((b) => (b && !b.provider ? { ...b, provider: own(b.p, !!b.move) } : b)), [providers, booking?.call?.task]);   // the list came after the patient was chosen, or a call opened the form

  useEffect(() => {   // "Book" on a doctor's "come today": patient, doctor, today and their words are filled in
    const id = qs("call"), task = qs("task");
    if (!id || !task) return;
    history.replaceState(null, "", link("/schedule"));   // reloaded later, the form of a call that is booked must not open again
    api<any[]>(`/calls?brief=true&call_id=${id}`).then(([c]) => {
      if (begun.current) return setMsg({ text: `The call of ${c?.last_name}, ${c?.first_name} was slow to open, and you have started something else. Press Book on the task again.`, cls: "bad" });
      if (!["today", "week"].includes(c?.answer)) return setMsg({ text: "The doctor's answer to this call has changed. Look at the tasks again.", cls: "bad" });
      const said = c.said.slice(0, 200).trim();
      setAdding(true);
      start({ ...c, provider_id: c.doctor_id ?? c.answered_by }, { reason: said, call: { task, said, today: c.answer === "today" } });
    }).catch((x) => setMsg({ text: `Could not open the call. ${errText(x)} Press Book on the task again.`, cls: "bad" }));
  }, []);
  const reason = booking?.reason.trim() ?? "", of = `${booking?.p.patient_id}|${reason}`, plain = !booking || !!booking.move || DEMO || role() === "provider" || reason.length < 2 || reason === booking.call?.said;   // nothing to ask about
  const check = () => api<{ ask: boolean }>(`/patients/${booking!.p.patient_id}/calls/check`, { body: { said: reason, booked: true }, background: true })
    .then((r) => r.ask, () => true).then((ask) => { setAsking({ of, ask }); return ask; });   // no answer: ask
  useEffect(() => { if (plain || asking.of === of) return; const t = setTimeout(() => void check(), 300); return () => clearTimeout(t); }, [of, plain]);
  const ask = !plain && asking.of === of && asking.ask;

  async function book(anyway = false, pressed?: boolean) {   // pressed: "Eye problem" or "Can wait"
    if (busy || !canBook(booking!)) return;
    if (pressed !== undefined) eye.current = pressed;
    else if (!anyway) { eye.current = false; if (!plain && asking.of !== of) { setBusy(true); const a = await check(); setBusy(false); if (a) return; } }
    const b = booking!, starts_at = new Date(b.at).toISOString(), provider_id = b.provider;
    setBusy(true);
    try {
      const r: any = b.move ? await api(`/appointments/${b.move}/move`, { body: { starts_at, provider_id } })
        : await api("/appointments" + (anyway ? "?confirm_second=true" : ""), { body: { patient_id: b.p.patient_id, provider_id, starts_at, reason: b.reason || undefined, ...(eye.current && { eye_problem: true }), ...(b.call && { call_task: b.call.task }) } });
      setMsg({ text: `${b.move ? "Moved" : "Booked"} ${b.p.last_name}, ${b.p.first_name}: ${dayWords(b.at)} ${clock(starts_at)}${providers.length > 1 ? ` with ${providers.find((x) => x.user_id === provider_id)?.full_name}` : ""}.${r.called ? " The doctors see it now: tell one yourself as well if nobody answers within a few minutes." : eye.current && !b.move ? " The doctors have these words already." : ""}${b.call ? " The task to call them is closed." : ""}${r.late ? TOLD : ""}${alsoThen(r)}`, cls: r.also_then?.length || r.unusual ? "warn" : "ok" });
      if (doctor && doctor !== provider_id) setDoctor(provider_id);   // the row just made is never hidden
      close(); setDate(b.at.slice(0, 10)); load();
    } catch (x: any) {
      if (x.detail?.already_booked) { setMsg(null); setSecond(x.detail.already_booked); } else setMsg({ text: errText(x), cls: "bad" });
    }
    setBusy(false);
  }
  // the doctor whose day is shown, else the patient's own, else the only one there is; one who has left the clinic is never filled in
  const own = (p: Patient, moving = false) => (moving ? [p.provider_id] : [doctor, p.provider_id, providers.length === 1 ? providers[0].user_id : ""]).find((x) => x && providers.some((d) => d.user_id === x)) ?? "";
  // the day on screen (today when it is over)
  const start = (p: Patient, more: Partial<NonNullable<typeof booking>> = {}) => { setMsg(null); change({ p, at: `${date > ymd(new Date()) ? date : ymd(new Date())}T09:00`, auto: "looking", reason: "", provider: own(p), ...more }); };
  const close = () => { setBooking(null); setAdding(false); setSecond(null); };
  const change = (b: typeof booking) => { setBooking(b); setSecond(null); };
  const edit = (x: Partial<NonNullable<typeof booking>>) => { setBooking((b) => b && { ...b, ...x }); setSecond(null); };
  // free: the day is closed or the doctor away, so the first free time after it is looked for
  const move = (a: any, free = false) => { setMsg(null); setAdding(true); const at = local(new Date(a.starts_at)).slice(0, 16); change({ p: a, at: free ? `${at.slice(0, 10)}T09:00` : at, ...(free && { auto: "looking" as const }), provider: own(a, true), reason: a.reason ?? "", move: a.appointment_id }); };
  async function checkIn(a: any, was?: boolean) {
    setSeen(null);
    try {
      const r = await api(`/appointments/${a.appointment_id}/check-in${was === undefined ? "" : `?seen=${was}`}`, { method: "POST" });
      const e = r.eligibility, to = r.joined ? `The visit was already ${r.encounter.status === "signed" || r.encounter.status === "billed" ? "seen and signed" : "open"}; this appointment now belongs to it.` : "Sent to the technician.";
      setMsg(!e ? { text: `${a.last_name} checked in, but the insurance could not be checked: it is on the task list. ${to}`, cls: "warn" }
        : e.active ? { text: `${a.last_name} checked in. Insurance active (${e.plan_name}), ${a.second_payer ? `no copay now: ${a.second_payer} is asked for it first` : `copay $${Number(e.copay ?? 0).toFixed(2)}`}. ${to}`, cls: "ok" }
        : { text: `${a.last_name} checked in, but insurance is NOT active: ${e.detail}. ${to} Collect payment details.`, cls: "warn" });
      load();
    } catch (x: any) { if (x.detail?.seen_by) { setMsg(null); setSeen({ a, by: x.detail.seen_by }); } else { if (x.detail?.doctor_left) move(a); setMsg({ text: errText(x), cls: "bad" }); load(); } }
  }
  async function mark(a: any, status: string) {
    try { await api(`/appointments/${a.appointment_id}/status`, { body: { status } }); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    load();
  }

  const shift = (d: number) => { const x = new Date(date + "T12:00:00"); x.setDate(x.getDate() + d); setDate(local(x).slice(0, 10)); };
  const dayName = !date ? "No day chosen" : new Date(date + "T12:00:00").toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
  // the clinic's doctors, and one who has left but still has patients that day
  const doctors = [...providers, ...rows.filter((a) => !providers.some((p) => p.user_id === a.provider_id)).map((a) => ({ user_id: a.provider_id, full_name: a.provider }))].filter((d, i, all) => all.findIndex((x) => x.user_id === d.user_id) === i);
  const shown = doctor ? rows.filter((a) => a.provider_id === doctor) : rows, several = doctors.length > 1;
  const shut = hours && date ? [clinicClosed(hours, date) || (hours.hours && closedDay(hours, date, "")), ...providers.filter((d) => !doctor || doctor === d.user_id).map((d) => doctorAway(hours, date, d.user_id))].filter(Boolean) : [];
  const notActive = rows.filter((a) => a.insurance_active === false);
  const seenBy = (a: any) => a.status === "checked-in" && ["signed", "billed"].includes(a.visit_status);
  const left = (a: any) => { if (confirm(`Did ${a.first_name} ${a.last_name} leave without being seen? They go to the follow-ups to book. If anything was measured, the doctor still has the visit to finish or cancel.`)) mark(a, "left"); };
  const ST: Record<string, string> = { "checked-in": "ok", scheduled: "", "no-show": "bad", cancelled: "", left: "bad" };
  return (
    <Shell crumb={<b>Schedule</b>} right={<><button className="mini" onClick={() => shift(-1)} aria-label="Previous day">‹</button>
      <input type="date" value={date} onChange={(e) => setDate(e.target.value)} className="datechip" aria-label="Day" />
      <button className="mini" onClick={() => shift(1)} aria-label="Next day">›</button></>}>
      <div className="ph"><div><h1>Schedule</h1><div className="sub">{dayName}{got.day === date && <> · {shown.length} appointment{shown.length === 1 ? "" : "s"}{shown.length < rows.length && ` of ${rows.length}`} · {shown.filter((a) => a.status === "checked-in").length} arrived</>}{shut.length > 0 && <b className="warn" data-testid="day-closed"> · {shut.join(" ")}</b>}</div></div>
        <div className="r row" style={{ flexWrap: "nowrap" }}>{(several || doctor) && <select aria-label="Doctor" value={doctor} onChange={(e) => setDoctor(e.target.value)}><option value="">All doctors</option>
          {doctors.map((d) => <option key={d.user_id} value={d.user_id}>{d.full_name}</option>)}{doctor && !doctors.some((d) => d.user_id === doctor) && <option value={doctor}>Nobody that day</option>}</select>}
          <button className="primary" disabled={busy} onClick={() => (adding ? close() : setAdding(true))}>{adding ? "Close" : "+ Book appointment"}</button></div></div>
      <Msg m={msg} />
      <TryAgain what="The appointments of this day could not be loaded." err={lost} again={() => load()} />
      <TryAgain what="The list of doctors did not load." err={noDoctors} again={loadDoctors} />
      <ToMove again={got} busy={busy || adding} onMove={(a) => move(a, true)} />
      {seen && <div className="callout" role="alert" style={{ marginBottom: 14 }}><b>{seen.by} has already seen {seen.a.first_name} {seen.a.last_name} today and signed the visit.</b>
        <div>Was that this appointment ({clock(seen.a.starts_at)}{seen.a.reason ? `, ${seen.a.reason}` : ""})?</div>
        <div className="row" style={{ marginTop: 10, gap: 8 }}><button className="mini" onClick={() => checkIn(seen.a, true)}>Yes, already seen</button>
          <button className="mini" onClick={() => checkIn(seen.a, false)}>No, here for another visit</button><button className="link" onClick={() => setSeen(null)}>Cancel</button></div></div>}
      {adding && (
        <div className="card">
          {!booking ? <PatientPicker action="Book" onPick={(p) => start(p)} /> : (
            <fieldset disabled={busy} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
              <h2>{booking.move && "Move: "}{booking.p.last_name}, {booking.p.first_name} <LanguageChip p={booking.p} ask /></h2>
              <div className="grid">
                <BookingTime key={booking.p.patient_id + (booking.move ?? "")} slot={booking} set={edit} providers={providers} besides={booking.move} due={booking.move ? booking.p.due_on : undefined} limit={booking.move ? booking.p.late_after : undefined} roll={!booking.call?.today} autoFocus />
                <label>Reason<input value={booking.reason} disabled={!!booking.move} onChange={(e) => edit({ reason: e.target.value })} placeholder="e.g. glaucoma follow-up" /></label>
              </div>
              {second && <div className="callout" role="alert" style={{ marginTop: 14 }}><b>Already booked that day:</b>
                {second.map((s) => <div key={s.appointment_id}>{clock(s.starts_at)} with {s.provider}{s.reason ? `, ${s.reason}` : ""}</div>)}
                <button className="mini" style={{ marginTop: 10 }} disabled={busy} onClick={() => book(true)}>Book a second appointment</button></div>}
              {ask ? <p>Is something wrong with the eye? Then the doctors see it now. If not, it is only booked.</p> : <p />}<div className="row">{ask ? <><button className="primary" disabled={!canBook(booking)} onClick={() => book(false, true)}>Eye problem: put it first</button><button disabled={!canBook(booking)} onClick={() => book(false, false)}>Can wait (refill, booking, papers)</button></>
                : <button className="primary" onClick={() => book()} disabled={!canBook(booking)}>{booking.move ? "Move" : "Book"}</button>}<button onClick={() => (booking.move ? close() : change(null))}>{booking.move ? "Cancel" : "Back"}</button></div>
            </fieldset>
          )}
        </div>
      )}
      <div style={{ overflowX: "auto" }}><table>
        <thead><tr><th>Time</th><th>Patient</th>{several && <th>Doctor</th>}<th>Reason</th><th>Insurance</th><th>Status</th><th /></tr></thead>
        <tbody>
          {shown.map((a) => (
            <tr key={a.appointment_id} className={a.status === "scheduled" && a === shown.find((x) => x.status === "scheduled") ? "sel" : ""}>
              <td className="mono muted">{clock(a.starts_at)}</td>
              <td><a className="nmlink" href={link(`/patient?id=${a.patient_id}`)}>{a.last_name}, {a.first_name}</a> <LanguageChip p={a} /></td>
              {several && <td className="muted">{a.provider}</td>}
              <td className="muted">{a.reason}</td>
              <td>{a.insurance_active == null ? <span className="pill">checked at check-in</span> : a.insurance_active ? <span className="pill ok">active{a.second_payer ? `, then ${a.second_payer}` : Number(a.copay) > 0 && `, copay ${usd(a.copay)}`}</span> : <span className="pill bad">not active</span>}
                {Number(a.balance) > 0 && <> <a className="pill warn" href={link(`/patient?id=${a.patient_id}`)}>owes {usd(a.balance)}</a></>}</td>
              <td>{seenBy(a) ? <span className="pill ok">seen, ready for checkout</span> : <span className={"pill " + (ST[a.status] ?? "warn")}>{a.status}</span>}</td>
              {/* someone who comes on another day is moved to today first, then checked in */}
              <td style={{ textAlign: "right" }}>{a.status === "scheduled" ? <span className="row" style={{ justifyContent: "flex-end", gap: 6 }}>
                {a.days_away === 0 && <button className="primary mini" onClick={() => checkIn(a)}>Check in</button>}
                {a.days_away >= 0 && <button className="mini" disabled={busy} onClick={() => move(a)}>Move</button>}
                {a.days_away <= 0 && <button className="mini" onClick={() => mark(a, "no-show")}>No-show</button>}
                <button className="mini" onClick={() => mark(a, "cancelled")}>Cancel</button></span> : a.status === "checked-in" && !seenBy(a) && !a.note_started ? <button className="mini" onClick={() => left(a)}>Left</button> : a.status === "left" && a.days_away === 0 ? <button className="mini" onClick={() => mark(a, "checked-in")}>Still here</button> : seenBy(a) && !DEMO ? <button className="mini" aria-label={`Print summary for ${a.first_name} ${a.last_name}`} onClick={() => go(`/summary?id=${a.encounter_id}`)}>Print summary</button> : <span className="muted">⋯</span>}</td>
            </tr>
          ))}
        </tbody>
      </table></div>
      {got.day === date && shown.length === 0 && <p className="muted" style={{ padding: "12px 10px" }}>No appointments on this day{rows.length > 0 && " with this doctor"}.</p>}
      {notActive.map((a) => <div key={a.appointment_id} className="callout r" style={{ marginTop: 18 }}><b>{a.last_name}, {a.first_name}:</b> insurance came back not active at check-in. Ask for a new card or self-pay before the doctor sees them.</div>)}
    </Shell>
  );
}
