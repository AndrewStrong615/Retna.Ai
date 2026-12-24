"use client";
// When and with whom: the two fields every booking uses (schedule, follow-ups), with the first free time of that doctor filled in until
// someone types one, inside the clinic's opening hours (lib/hours.ts), and one line that says who already has that time and what is
// unusual about it. A warning, never a refusal: clinics do put two patients in one place, and see an emergency on a Sunday.
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { days, holiday, nextOpen, notFilled, oddTime, offers, opening, places, plusDays, returnDay, visitMinutes, type Hours, type Offer } from "@/lib/hours";
import { clock } from "@/lib/time";

// at: YYYY-MM-DDTHH:MM here. auto: the time is not typed: "looking" for a free one (nothing can be booked yet), or found and still "ours"
export type Slot = { at: string; provider: string; auto?: "looking" | "ours" };
export type Doctor = { user_id: string; full_name: string };
export const ymd = (d: Date) => d.toLocaleDateString("en-CA");   // YYYY-MM-DD, local
const GONE = ["cancelled", "no-show", "left"];

const taken = (h: Hours, rows: any[], at: string, provider: string) => rows.filter((a) => a.provider_id === provider && !GONE.includes(a.status)
  && Math.abs(new Date(a.starts_at).getTime() - new Date(at).getTime()) < visitMinutes(h, provider) * 6e4);

/** Nothing is booked on a day that is over, at half a date, or before the first free time is known. */
export const canBook = (s: Slot) => !!s.provider && s.auto !== "looking" && /^20\d\d-\d\d-\d\dT\d\d:\d\d/.test(s.at) && s.at.slice(0, 10) >= ymd(new Date());
/** The day as it is told after booking; the year only when it is another one. */
export const dayWords = (at: string) => { const d = new Date(at); return d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric", ...(d.getFullYear() !== new Date().getFullYear() && { year: "numeric" }) }); };

/** besides: the appointment that is being moved. roll: a full or closed day goes on to the next one; a follow-up (`due`) stays on the day it is due, or
 *  goes to the nearest open one the doctor can accept (`limit`: the last day this visit can wait). A follow-up that is moved has only a limit: the day it was
 *  booked for is the one that was wanted. Nothing past the limit is filled in while an earlier day can be offered: then a person chooses (`offered`). */
export function BookingTime({ slot, set, providers, besides, roll, due, limit, autoFocus }: { slot: Slot; set: (x: Partial<Slot>) => void; providers: Doctor[]; besides?: string; roll?: boolean; due?: string; limit?: string | null; autoFocus?: boolean }) {
  const [day, setDay] = useState<{ day: string; rows: any[]; failed?: boolean } | null>(null);
  const [h, setH] = useState<Hours & { failed?: boolean } | null>(null);
  const date = slot.at.slice(0, 10), rows = (day?.day === date ? day.rows : []).filter((a) => a.appointment_id !== besides);
  const known = !!h && day?.day === date && !day.failed, failed = day?.day === date && !!day.failed;
  const [from] = useState(date);   // where the search for a free time began: it gives up after three weeks of full days, never on a closed one, then the hint says who has the time
  const tomorrow = plusDays(ymd(new Date()), 1), want = due ?? (limit ? from : undefined), first = due || from < tomorrow ? from : tomorrow, onward = roll && !want;
  const [offered, setOffered] = useState<Offer[]>([]), [chosen, setChosen] = useState<Offer | null>(null);
  useEffect(() => void api<Hours>("/clinic/hours").then(setH).catch(() => setH({ hours: null, closures: [], failed: true })), []);
  useEffect(() => {
    if (!/^20\d\d-/.test(date)) return;   // a year still being typed
    let gone = false;
    api<any[]>(`/appointments?day=${date}`).then((r) => { if (!gone) setDay({ day: date, rows: r }); }).catch(() => { if (!gone) setDay({ day: date, rows: [], failed: true }); });
    return () => { gone = true; };
  }, [date]);
  const [asked, setAsked] = useState(0);
  useEffect(() => {
    if (slot.auto !== "looking" || !h || !slot.provider) return;
    const best = chosen?.day ?? (want ? returnDay(h, want, first, slot.provider, limit) : date);
    if (want && limit && !chosen && best > limit && !h.failed) {
      if (!providers.length) return;      // who else could see the patient is not known yet
      const found = offers(h, want, first, slot.provider, providers.map((p) => p.user_id), limit);
      if (found.length) { setOffered(found); return set({ at: "", auto: "ours" }); }
    }
    if (best !== date) return set({ at: `${best}T${opening(h, best)}` });
    if (h.failed && besides) return set({ at: "", auto: undefined });   // moved because of a closed day, and nobody knows which days are open: a person chooses
    if (failed) {      // the form works without the list of the day, and says so; never on a closed day all the same
      if (!onward || !notFilled(h, date, slot.provider, true) || asked >= 25) return set({ auto: undefined });
      const to = nextOpen(h, date, slot.provider); setAsked(asked + 1); return set({ at: `${to}T${opening(h, to)}` });
    }
    if (!known) return;
    const worked = !h.hours && rows.some((a) => a.provider_id === slot.provider), closed = !!notFilled(h, date, slot.provider, worked);
    const free = closed && onward ? undefined : places(h, date, slot.provider, closed || worked).find((t) => new Date(t).getTime() > Date.now() && !taken(h, rows, t, slot.provider).length);
    if (!free && onward && asked < (closed ? 25 : 21)) { const to = nextOpen(h, date, slot.provider, asked < 21); setAsked(asked + 1); return set({ at: `${to}T${opening(h, to)}` }); }
    set({ at: free ?? `${date}T${opening(h, date)}`, auto: "ours" });
  }, [slot.auto, slot.provider, slot.at, day, h, chosen, providers]);
  const d = new Date(slot.at), same = known ? taken(h, rows, slot.at, slot.provider) : [];
  const over = canBook({ ...slot, provider: "-", auto: undefined }) ? d.getTime() < Date.now() - 20 * 6e4 && "This time has passed." : !!slot.at && !/^[01]/.test(slot.at) && slot.at.slice(0, 10) < ymd(new Date()) && "This day is over: choose another.";
  const n = rows.filter((a) => a.provider_id === slot.provider && !GONE.includes(a.status)).length;
  const odd = h && slot.provider && !isNaN(d.getTime()) ? oddTime(h, slot.at, slot.provider) : "", start = want && want > from ? want : from;
  const late = !!limit && !isNaN(d.getTime()) && date > limit && !(besides && date === from), who = (id: string) => providers.find((p) => p.user_id === id)?.full_name ?? "this doctor";
  return <>
    <label className="when">When<input type="datetime-local" autoFocus={autoFocus} required value={slot.at} min={`${ymd(new Date())}T00:00`} max="2099-12-31T23:59" onChange={(e) => set({ at: e.target.value, auto: undefined })} /></label>
    <label>Provider<select value={slot.provider} required onChange={(e) => { setAsked(0); setOffered([]); setChosen(null); set({ provider: e.target.value, ...(slot.auto && { at: `${from}T09:00`, auto: "looking" }) }); }}>
      {!providers.some((p) => p.user_id === slot.provider) && <option value="">Choose a doctor</option>}
      {providers.map((p) => <option key={p.user_id} value={p.user_id}>{p.full_name}</option>)}</select></label>
    {offered.length > 0 && h && <div role="group" aria-label="Which day?" data-testid="offers" className="offers">
      <p className="sm warn" role="status">{dayWords(`${start}T12:00`)}: {notFilled(h, start, offered.at(-1)!.provider)} {who(offered.at(-1)!.provider)} has no day in time.</p>
      {offered.map((o) => { const n = days(want!, o.day), off = holiday(h, o.day);
        return <button key={o.day + o.provider} type="button" aria-pressed={chosen === o && !!slot.auto} onClick={() => { setAsked(0); setChosen(o); set({ provider: o.provider, at: `${o.day}T09:00`, auto: "looking" }); }}>
          {dayWords(`${o.day}T12:00`)} with {who(o.provider)} <span className="muted">· {o.day <= limit! ? "in time" : `${n} day${n === 1 ? "" : "s"} late`}{off && `. ${off} Ask first.`}</span></button>; })}</div>}
    {slot.provider && (h?.failed || !isNaN(d.getTime())) && <p className={"sm booked-then " + (same.length || over || failed || odd || h?.failed ? "warn" : "muted")} role="status" data-testid="booked-then" style={{ flexBasis: "100%", margin: 0 }}>
      {slot.auto === "looking" ? providers.length ? "Looking for the first free time…" : "Waiting for the list of doctors…" : <>
        {slot.auto === "ours" && h && date !== start && !offered.length && (want ? `${dayWords(`${start}T12:00`)}: ${notFilled(h, start, slot.provider)} ` : `First free time after ${dayWords(`${from}T12:00`)}${notFilled(h, from, slot.provider) ? `. ${notFilled(h, from, slot.provider)}` : " (no free time)."} `)}
        {known && `${d.toLocaleDateString([], { weekday: "long" })}, ${n === 0 ? "nothing else booked" : `${n} already booked`} with this provider.`}
        {failed && "Could not check who already has this time."}
        {same.length > 0 && ` ${same.map((a) => `${a.first_name} ${a.last_name} has ${clock(a.starts_at)}`).join(", ")}.`}{over && ` ${over}`}{odd && <b> {odd}</b>}{h?.failed && " Could not check the opening hours."}</>}</p>}
    {late && <p className="sm warn booked-then" role="status" style={{ flexBasis: "100%", margin: 0 }}>The doctor wanted this visit by {dayWords(`${due ?? limit}T12:00`)}. If no earlier day is possible, book it: the physicians will be told.</p>}
  </>;
}

/** Said after booking, by the server's word: someone else can have taken the time, or a day away been entered, while this was being typed. */
export const alsoThen = (r: { also_then?: any[]; unusual?: string | null } | null) => (r?.unusual ? ` ${r.unusual}` : "") + (r?.also_then?.length ? ` That time is shared: ${r.also_then.map((a) => `${a.first_name} ${a.last_name} has ${clock(a.starts_at)}`).join(", ")} with the same doctor.` : "");
