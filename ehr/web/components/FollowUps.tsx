"use client";
// The front desk's follow-up list: every return visit a signed plan asked for, and every missed or cancelled
// appointment, until it is booked, or closed with a reason. The server decides what is on it (GET /recalls).
import { useEffect, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { clock } from "@/lib/time";
import { Msg } from "@/components/Shell";
import { LanguageChip } from "@/components/Language";

const when = (s: string) => `${new Date(s).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" })} ${clock(s)}`;
const ymd = (d: Date) => d.toLocaleDateString("en-CA");   // YYYY-MM-DD, local
const LAST: Record<string, string> = { "no-show": "Missed", cancelled: "Cancelled", "checked-in": "Seen, follow-up left open,", left: "Left without being seen" };

export const TOLD = " It is later than the doctor asked, so the physicians were told.";
const taken = (rows: any[], at: string, provider: string) => rows.filter((a) => a.provider_id === provider && !["cancelled", "no-show"].includes(a.status)
  && Math.abs(new Date(a.starts_at).getTime() - new Date(at).getTime()) < 20 * 6e4);
// shortcut: 20-minute steps from 9:00 to 16:40; use the clinic's real hours and visit lengths once it can enter them
const freeTime = (rows: any[], day: string, provider: string) => {
  const times = Array.from({ length: 24 }, (_, i) => `${day}T${String(9 + Math.floor(i / 3)).padStart(2, "0")}:${String((i % 3) * 20).padStart(2, "0")}`);
  return times.find((t) => !taken(rows, t, provider).length) ?? times[0];
};
const LABEL: Record<string, string> = { "no-show": "No-show", cancelled: "Cancelled", left: "Left without being seen" };

export function FollowUps() {
  const [rows, setRows] = useState<any[] | null>(null);
  const [past, setPast] = useState<any[]>([]);
  const [providers, setProviders] = useState<{ user_id: string; full_name: string }[]>([]);
  const [open, setOpen] = useState<{ id: string; how: "book" | "close"; at: string; provider: string; reason: string; auto?: boolean } | null>(null);   // auto: the time is still ours, not typed
  const [booked, setBooked] = useState<{ day: string; rows: any[] } | null>(null);   // that day's appointments
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const load = () => Promise.all([api("/recalls"), api("/appointments?unresolved=true")]).then(([r, a]) => { setRows(r); setPast(a); });
  const date = open?.how === "book" ? open.at.slice(0, 10) : "";
  useEffect(() => {
    if (!/^20\d\d-/.test(date)) return;   // a year still being typed
    let gone = false;
    api(`/appointments?day=${date}`).then((x) => {
      if (gone) return;
      setBooked({ day: date, rows: x });
      setOpen((o) => (o?.auto && o.at.startsWith(date) ? { ...o, at: freeTime(x, date, o.provider) } : o));
    }).catch(() => {});   // without the list the form works as before, only without the hint
    return () => { gone = true; };
  }, [open?.id, date]);
  useEffect(() => {
    load().catch((x) => setMsg({ text: errText(x), cls: "bad" }));
    api("/providers").then(setProviders).catch(() => {});
  }, []);
  // One request at a time; the list is read again afterwards, also when the server refused (someone else was faster).
  const act = async (path: string, body: any, ok: string) => {
    if (busy) return;
    setBusy(true);
    try { const x = await api(path, { body }); setMsg({ text: ok + (x?.late ? TOLD : ""), cls: "ok" }); setOpen(null); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    await load().catch((x) => setMsg({ text: errText(x), cls: "bad" }));
    setBusy(false);
  };
  const start = (r: any, how: "book" | "close") => {
    const next = ymd(new Date(Date.now() + 864e5));
    let day = r.due_on > next ? r.due_on : next;
    const friday = new Date(`${day}T12:00`);
    friday.setDate(friday.getDate() - ({ 6: 1, 0: 2 }[friday.getDay()] ?? 0));   // due on a weekend: the Friday before, never later
    if (ymd(friday) >= next) day = ymd(friday);
    const provider = r.provider_id ?? providers[0]?.user_id ?? "";
    setOpen({ id: r.recall_id, how, at: booked?.day === day ? freeTime(booked!.rows, day, provider) : `${day}T09:00`, provider, reason: "", auto: true });
  };
  const today = ymd(new Date()), who = (r: any) => <a className="nmlink" href={link(`/patient?id=${r.patient_id}`)}>{r.last_name}, {r.first_name}</a>;
  const late = (r: any, at: string) => r.late_after && at.slice(0, 10) > r.late_after;   // later than the plan can wait: the server tells the physicians
  const name = (r: any) => `${r.last_name}, ${r.first_name}`;
  return (
    <section aria-labelledby="fu-h" data-testid="follow-ups" style={{ marginBottom: 26 }}>
      <h2 id="fu-h">Follow-ups to book</h2>
      <p className="muted sm">From signed plans and missed appointments. Each stays here until it is booked, or closed with a reason.</p>
      <Msg m={msg} />
      {past.length > 0 && <div className="qlist" style={{ marginBottom: 12 }} data-testid="unresolved">
        <div className="grp">What happened to these appointments? <em>{past.length}</em></div>
        {past.map((a) => <div key={a.appointment_id} className="li"><div style={{ flex: 1, minWidth: 0 }}><b>{who(a)}</b> <LanguageChip p={a} />
          <div className="m">{when(a.starts_at)} · {a.reason ?? "visit"} · {a.status === "scheduled" ? "never checked in" : "checked in, visit never signed"}</div></div>
          <div className="r">{a.note_started ? <span className="pill warn">the doctor must finish and sign the note</span>
            : (a.status === "scheduled" ? ["no-show", "cancelled"] : ["left"]).map((s) => <button key={s} className="mini" disabled={busy}
            onClick={() => act(`/appointments/${a.appointment_id}/status`, { status: s }, `${name(a)}: now in the follow-ups to book.`)}>{LABEL[s]}</button>)}</div></div>)}
      </div>}
      <div className="qlist">
        {rows?.length === 0 && <p className="empty">Every follow-up is booked.</p>}
        {rows === null && !msg && <p className="empty">Loading…</p>}
        {rows?.map((r) => (
          <div key={r.recall_id} className="li" style={{ flexWrap: "wrap" }}>
            <div style={{ flex: "1 1 260px", minWidth: 0 }}><b>{who(r)}</b> · {r.reason || "follow-up"} <LanguageChip p={r} />
              <div className="m">{r.phone ?? "no phone on file"}
                {r.last_status && ` · ${LAST[r.last_status] ?? r.last_status} ${when(r.last_starts_at)}`}
                {r.other_appointment_id && <> · already has {when(r.other_starts_at)} ({r.other_reason ?? "visit"}) <button className="link" disabled={busy}
                  onClick={() => act(`/recalls/${r.recall_id}/schedule`, { appointment_id: r.other_appointment_id }, `${name(r)}: that appointment now covers this follow-up.`)}>Use it for this</button>{late(r, ymd(new Date(r.other_starts_at))) && <span className="warn"> later than the doctor asked: the physicians will be told</span>}</>}</div></div>
            <div className="r">
              <span className={"pill " + (r.due_on < today ? "bad" : "")}>{r.due_on < today ? "overdue since" : "due"} {r.due_on}</span>
              <button className="mini" onClick={() => start(r, "close")}>Close…</button>
              <button className="primary mini" onClick={() => start(r, "book")}>Book</button>
            </div>
            {open?.id === r.recall_id && <form style={{ flexBasis: "100%" }} className="row" onSubmit={(e) => { e.preventDefault(); open!.how === "book"
              ? act(`/recalls/${r.recall_id}/schedule`, { starts_at: new Date(open!.at).toISOString(), provider_id: open!.provider || undefined }, `Booked ${name(r)}, ${when(open!.at)}.`)
              : act(`/recalls/${r.recall_id}/close`, { reason: open!.reason }, `${name(r)}: follow-up closed.` + (r.encounter_id ? " The physicians were told." : "")); }}>
              {open!.how === "book" ? <>
                <label>When<input type="datetime-local" autoFocus required value={open!.at} min={`${today}T00:00`} onChange={(e) => setOpen({ ...open!, at: e.target.value, auto: false })} /></label>
                <label>Provider<select value={open!.provider} onChange={(e) => setOpen({ ...open!, provider: e.target.value, ...(open!.auto && booked?.day === date && { at: freeTime(booked!.rows, date, e.target.value) }) })}>
                  {providers.map((p) => <option key={p.user_id} value={p.user_id}>{p.full_name}</option>)}</select></label>
                {booked?.day === date && open!.provider && <BookedThen rows={booked!.rows} at={open!.at} provider={open!.provider} />}
                {late(r, open!.at) && <p className="sm warn" role="status" style={{ flexBasis: "100%", margin: 0 }}>The doctor wanted this visit by {r.due_on}. If no earlier day is possible, book it: the physicians will be told.</p>}
                <button className="primary mini" disabled={busy}>Book it</button></> : <>
                <label style={{ flex: 1 }}>Why is no visit needed?<input autoFocus required minLength={3} maxLength={300} value={open!.reason} placeholder="e.g. moved away, declined" onChange={(e) => setOpen({ ...open!, reason: e.target.value })} /></label>
                <button className="primary mini" disabled={busy}>Close follow-up</button></>}
              <button type="button" className="mini" onClick={() => setOpen(null)}>Back</button>
            </form>}
          </div>))}
      </div>
    </section>
  );
}

// What that day already holds. A warning, never a refusal: clinics do put two patients in one place on purpose.
function BookedThen({ rows, at, provider }: { rows: any[]; at: string; provider: string }) {
  const d = new Date(at), same = taken(rows, at, provider);
  if (isNaN(d.getTime())) return null;
  const n = rows.filter((a) => a.provider_id === provider && !["cancelled", "no-show"].includes(a.status)).length;
  return <p className={"sm " + (same.length || [0, 6].includes(d.getDay()) ? "warn" : "muted")} role="status" data-testid="booked-then" style={{ flexBasis: "100%", margin: 0 }}>
    {d.toLocaleDateString([], { weekday: "long" })}, {n === 0 ? "nothing else booked" : `${n} already booked`} with this provider.
    {same.length > 0 && ` ${same.map((a) => `${a.first_name} ${a.last_name} has ${clock(a.starts_at)}`).join(", ")}.`}</p>;
}
