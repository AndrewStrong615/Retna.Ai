"use client";
// When and with whom: the two fields every booking uses (schedule, follow-ups), with the first free time of that doctor filled in until
// someone types one, and one line that says who already has that time. A warning, never a refusal: clinics do put two patients in one place.
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { clock } from "@/lib/time";

export type Slot = { at: string; provider: string; auto?: boolean };   // at: YYYY-MM-DDTHH:MM here; auto: the time is still ours, not typed
export type Doctor = { user_id: string; full_name: string };
export const ymd = (d: Date) => d.toLocaleDateString("en-CA");   // YYYY-MM-DD, local
const GONE = ["cancelled", "no-show", "left"];
const weekend = (day: string) => [0, 6].includes(new Date(`${day}T12:00`).getDay());
const next = (day: string) => { const d = new Date(`${day}T12:00`); d.setDate(d.getDate() + 1); return ymd(d); };

const taken = (rows: any[], at: string, provider: string) => rows.filter((a) => a.provider_id === provider && !GONE.includes(a.status)
  && Math.abs(new Date(a.starts_at).getTime() - new Date(at).getTime()) < 20 * 6e4);
// shortcut: 20-minute steps from 9:00 to 16:40; use the clinic's real hours and visit lengths once it can enter them
const freeTime = (rows: any[], day: string, provider: string) => Array.from({ length: 24 }, (_, i) => `${day}T${String(9 + Math.floor(i / 3)).padStart(2, "0")}:${String((i % 3) * 20).padStart(2, "0")}`)
  .find((t) => new Date(t).getTime() > Date.now() && !taken(rows, t, provider).length);

/** besides: the appointment that is being moved. roll: a full day (or an empty weekend) goes on to the next one; a follow-up stays on the day it is due. */
export function BookingTime({ slot, set, providers, besides, roll, autoFocus }: { slot: Slot; set: (x: Partial<Slot>) => void; providers: Doctor[]; besides?: string; roll?: boolean; autoFocus?: boolean }) {
  const [day, setDay] = useState<{ day: string; rows: any[] } | null>(null);
  const date = slot.at.slice(0, 10), rows = (day?.day === date ? day.rows : []).filter((a) => a.appointment_id !== besides);
  const known = day?.day === date;
  useEffect(() => {
    if (!/^20\d\d-/.test(date)) return;   // a year still being typed
    let gone = false;
    api<any[]>(`/appointments?day=${date}`).then((r) => { if (!gone) setDay({ day: date, rows: r }); }).catch(() => {});   // without the list the form works, only without the hint
    return () => { gone = true; };
  }, [date]);
  const [from] = useState(date);   // where the search for a free time began: it gives up after three weeks, then the hint says who has the time
  useEffect(() => {
    if (!slot.auto || !known || !slot.provider) return;
    const closed = roll && weekend(date) && !rows.some((a) => a.provider_id === slot.provider), free = closed ? undefined : freeTime(rows, date, slot.provider);
    const at = free ?? (roll && new Date(`${date}T12:00`).getTime() - new Date(`${from}T12:00`).getTime() < 21 * 864e5 ? `${next(date)}T09:00` : `${date}T09:00`);
    if (at !== slot.at) set({ at });
  }, [slot.auto, slot.provider, slot.at, day]);
  const d = new Date(slot.at), same = known ? taken(rows, slot.at, slot.provider) : [];
  const n = rows.filter((a) => a.provider_id === slot.provider && !GONE.includes(a.status)).length;
  return <>
    <label className="when">When<input type="datetime-local" autoFocus={autoFocus} required value={slot.at} min={`${ymd(new Date())}T00:00`} onChange={(e) => set({ at: e.target.value, auto: false })} /></label>
    <label>Provider<select value={slot.provider} required onChange={(e) => set({ provider: e.target.value, ...(slot.auto && { at: `${from}T09:00` }) })}>
      {!providers.some((p) => p.user_id === slot.provider) && <option value="">Choose a doctor</option>}
      {providers.map((p) => <option key={p.user_id} value={p.user_id}>{p.full_name}</option>)}</select></label>
    {known && slot.provider && !isNaN(d.getTime()) && <p className={"sm booked-then " + (same.length || weekend(date) ? "warn" : "muted")} role="status" data-testid="booked-then" style={{ flexBasis: "100%", margin: 0 }}>
      {d.toLocaleDateString([], { weekday: "long" })}, {n === 0 ? "nothing else booked" : `${n} already booked`} with this provider.
      {same.length > 0 && ` ${same.map((a) => `${a.first_name} ${a.last_name} has ${clock(a.starts_at)}`).join(", ")}.`}</p>}
  </>;
}

/** Said after booking, by the server's word: someone else can have taken the time while this was being typed. */
export const alsoThen = (r: { also_then?: any[] } | null) => (r?.also_then?.length ? ` That time is shared: ${r.also_then.map((a) => `${a.first_name} ${a.last_name} has ${clock(a.starts_at)}`).join(", ")} with the same doctor.` : "");
