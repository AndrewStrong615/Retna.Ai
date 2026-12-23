"use client";
// The front desk's follow-up list: every return visit a signed plan asked for, and every missed or cancelled
// appointment, until it is booked, or closed with a reason. The server decides what is on it (GET /recalls).
import { useEffect, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { clock } from "@/lib/time";
import { Msg } from "@/components/Shell";
import { LanguageChip } from "@/components/Language";
import { alsoThen, BookingTime, canBook, ymd, type Doctor, type Slot } from "@/components/BookingTime";

const when = (s: string) => `${new Date(s).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" })} ${clock(s)}`;
const LAST: Record<string, string> = { "no-show": "Missed", cancelled: "Cancelled", "checked-in": "Seen, follow-up left open,", left: "Left without being seen" };

export const TOLD = " It is later than the doctor asked, so the physicians were told.";
const LABEL: Record<string, string> = { "no-show": "No-show", cancelled: "Cancelled", left: "Left without being seen" };

export function FollowUps() {
  const [rows, setRows] = useState<any[] | null>(null);
  const [past, setPast] = useState<any[]>([]);
  const [providers, setProviders] = useState<Doctor[]>([]);
  const [open, setOpen] = useState<Slot & { id: string; how: "book" | "close"; reason: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const load = () => Promise.all([api("/recalls"), api("/appointments?unresolved=true")]).then(([r, a]) => { setRows(r); setPast(a); });
  useEffect(() => {
    load().catch((x) => setMsg({ text: errText(x), cls: "bad" }));
    api("/providers").then(setProviders).catch((x) => setMsg({ text: `The list of doctors did not load: ${errText(x)}`, cls: "bad" }));
  }, []);
  // One request at a time; the list is read again afterwards, also when the server refused (someone else was faster).
  const act = async (path: string, body: any, ok: string) => {
    if (busy) return;
    setBusy(true);
    try { const x = await api(path, { body }); setMsg({ text: ok + (x?.late ? TOLD : "") + alsoThen(x), cls: x?.also_then?.length ? "warn" : "ok" }); setOpen(null); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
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
    setOpen({ id: r.recall_id, how, at: `${day}T09:00`, provider, reason: "", auto: "looking" });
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
              <button className="mini" disabled={busy} onClick={() => start(r, "close")}>Close…</button>
              <button className="primary mini" disabled={busy} onClick={() => start(r, "book")}>Book</button>
            </div>
            {open?.id === r.recall_id && <form style={{ flexBasis: "100%" }} className="row" onSubmit={(e) => { e.preventDefault(); open!.how === "book"
              ? act(`/recalls/${r.recall_id}/schedule`, { starts_at: new Date(open!.at).toISOString(), provider_id: open!.provider || undefined }, `Booked ${name(r)}, ${when(open!.at)}.`)
              : act(`/recalls/${r.recall_id}/close`, { reason: open!.reason }, `${name(r)}: follow-up closed.` + (r.encounter_id ? " The physicians were told." : "")); }}>
              {open!.how === "book" ? <>
                <BookingTime autoFocus slot={open!} set={(x) => setOpen((o) => o && { ...o, ...x })} providers={providers} />
                {late(r, open!.at) && <p className="sm warn" role="status" style={{ flexBasis: "100%", margin: 0 }}>The doctor wanted this visit by {r.due_on}. If no earlier day is possible, book it: the physicians will be told.</p>}
                <button className="primary mini" disabled={busy || !canBook(open!)}>Book it</button></> : <>
                <label style={{ flex: 1 }}>Why is no visit needed?<input autoFocus required minLength={3} maxLength={300} value={open!.reason} placeholder="e.g. moved away, declined" onChange={(e) => setOpen({ ...open!, reason: e.target.value })} /></label>
                <button className="primary mini" disabled={busy}>Close follow-up</button></>}
              <button type="button" className="mini" disabled={busy} onClick={() => setOpen(null)}>Back</button>
            </form>}
          </div>))}
      </div>
    </section>
  );
}
