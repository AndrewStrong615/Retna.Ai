"use client";
// When and with whom: the two fields every booking uses (schedule, follow-ups), with the first free time of that doctor filled in until
// someone types one, inside the clinic's opening hours (lib/hours.ts), and one line that says who already has that time and what is
// unusual about it. A warning, never a refusal: clinics do put two patients in one place, and see an emergency on a Sunday.
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { closedDay, nextOpen, oddTime, opening, places, returnDay, visitMinutes, type Hours } from "@/lib/hours";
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
 *  goes to the nearest open one the doctor can accept (`limit`: the last day this visit can wait). */
export function BookingTime({ slot, set, providers, besides, roll, due, limit, autoFocus }: { slot: Slot; set: (x: Partial<Slot>) => void; providers: Doctor[]; besides?: string; roll?: boolean; due?: string; limit?: string | null; autoFocus?: boolean }) {
  const [day, setDay] = useState<{ day: string; rows: any[]; failed?: boolean } | null>(null);
  const [h, setH] = useState<Hours & { failed?: boolean } | null>(null);
  const date = slot.at.slice(0, 10), rows = (day?.day === date ? day.rows : []).filter((a) => a.appointment_id !== besides);
  const known = !!h && day?.day === date && !day.failed, failed = day?.day === date && !!day.failed;
  useEffect(() => void api<Hours>("/clinic/hours").then(setH).catch(() => setH({ hours: null, closures: [], failed: true })), []);
  useEffect(() => {
    if (!/^20\d\d-/.test(date)) return;   // a year still being typed
    let gone = false;
    api<any[]>(`/appointments?day=${date}`).then((r) => { if (!gone) setDay({ day: date, rows: r }); }).catch(() => { if (!gone) setDay({ day: date, rows: [], failed: true }); });
    return () => { gone = true; };
  }, [date]);
  const [from] = useState(date);   // where the search for a free time began: it gives up after three weeks of full days, never on a closed one, then the hint says who has the time
  const [asked, setAsked] = useState(0);
  useEffect(() => {
    if (slot.auto !== "looking" || !h || !slot.provider) return;
    const best = due ? returnDay(h, due, from, slot.provider, limit) : date;
    if (best !== date) return set({ at: `${best}T${opening(h, best)}` });
    if (h.failed && besides) return set({ at: "", auto: undefined });   // moved because of a closed day, and nobody knows which days are open: a person chooses
    if (failed) {      // the form works without the list of the day, and says so; never on a closed day all the same
      if (!roll || !closedDay(h, date, slot.provider, true) || asked >= 25) return set({ auto: undefined });
      const to = nextOpen(h, date, slot.provider); setAsked(asked + 1); return set({ at: `${to}T${opening(h, to)}` });
    }
    if (!known) return;
    const worked = !h.hours && rows.some((a) => a.provider_id === slot.provider), closed = !!closedDay(h, date, slot.provider, worked);
    const free = closed && roll ? undefined : places(h, date, slot.provider, closed || worked).find((t) => new Date(t).getTime() > Date.now() && !taken(h, rows, t, slot.provider).length);
    if (!free && roll && asked < (closed ? 25 : 21)) { const to = nextOpen(h, date, slot.provider, asked < 21); setAsked(asked + 1); return set({ at: `${to}T${opening(h, to)}` }); }
    set({ at: free ?? `${date}T${opening(h, date)}`, auto: "ours" });
  }, [slot.auto, slot.provider, slot.at, day, h]);
  const d = new Date(slot.at), same = known ? taken(h, rows, slot.at, slot.provider) : [];
  const over = canBook({ ...slot, provider: "-", auto: undefined }) ? d.getTime() < Date.now() - 20 * 6e4 && "This time has passed." : !!slot.at && !/^[01]/.test(slot.at) && slot.at.slice(0, 10) < ymd(new Date()) && "This day is over: choose another.";
  const n = rows.filter((a) => a.provider_id === slot.provider && !GONE.includes(a.status)).length;
  const odd = h && slot.provider && !isNaN(d.getTime()) ? oddTime(h, slot.at, slot.provider) : "", start = due && due > from ? due : from;
  return <>
    <label className="when">When<input type="datetime-local" autoFocus={autoFocus} required value={slot.at} min={`${ymd(new Date())}T00:00`} max="2099-12-31T23:59" onChange={(e) => set({ at: e.target.value, auto: undefined })} /></label>
    <label>Provider<select value={slot.provider} required onChange={(e) => { setAsked(0); set({ provider: e.target.value, ...(slot.auto && { at: `${from}T09:00`, auto: "looking" }) }); }}>
      {!providers.some((p) => p.user_id === slot.provider) && <option value="">Choose a doctor</option>}
      {providers.map((p) => <option key={p.user_id} value={p.user_id}>{p.full_name}</option>)}</select></label>
    {slot.provider && (h?.failed || !isNaN(d.getTime())) && <p className={"sm booked-then " + (same.length || over || failed || odd || h?.failed ? "warn" : "muted")} role="status" data-testid="booked-then" style={{ flexBasis: "100%", margin: 0 }}>
      {slot.auto === "looking" ? "Looking for the first free time…" : <>
        {slot.auto === "ours" && h && date !== start && (due ? `${dayWords(`${start}T12:00`)}: ${closedDay(h, start, slot.provider)} ` : `First free time after ${dayWords(`${from}T12:00`)}${closedDay(h, from, slot.provider) ? `. ${closedDay(h, from, slot.provider)}` : " (no free time)."} `)}
        {known && `${d.toLocaleDateString([], { weekday: "long" })}, ${n === 0 ? "nothing else booked" : `${n} already booked`} with this provider.`}
        {failed && "Could not check who already has this time."}
        {same.length > 0 && ` ${same.map((a) => `${a.first_name} ${a.last_name} has ${clock(a.starts_at)}`).join(", ")}.`}{over && ` ${over}`}{odd && <b> {odd}</b>}{h?.failed && " Could not check the opening hours."}</>}</p>}
  </>;
}

/** Said after booking, by the server's word: someone else can have taken the time, or a day away been entered, while this was being typed. */
export const alsoThen = (r: { also_then?: any[]; unusual?: string | null } | null) => (r?.unusual ? ` ${r.unusual}` : "") + (r?.also_then?.length ? ` That time is shared: ${r.also_then.map((a) => `${a.first_name} ${a.last_name} has ${clock(a.starts_at)}`).join(", ")} with the same doctor.` : "");
