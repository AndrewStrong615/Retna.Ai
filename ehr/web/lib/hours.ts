// When the clinic is open and when a doctor is away: the same rules as backend/app/hours.py (backend/tests/hours_cases.json holds both to them).
// Days are "YYYY-MM-DD", times "HH:MM", a moment "YYYY-MM-DDTHH:MM" on the clinic's clock.
export type Closure = { closure_id: string; provider_id: string | null; provider?: string | null; from_day: string; to_day: string; label?: string | null };
export type Entered = { days: ([string, string] | null)[]; lunch?: [string, string] | null; minutes?: Record<string, number> };   // days: Sunday first
export type Hours = { time_zone?: string; hours: Entered | null; closures: Closure[]; holidays?: { day: string; name: string }[];
  now?: string; full?: (day: string, provider: string) => boolean };   // known only to a form that looks for a free time: no place before now, none on a day that is full

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const open: [string, string] = ["09:00", "17:00"];
export const USUAL: Entered = { days: [null, open, open, open, open, open, null], lunch: null, minutes: {} };   // nobody has entered the hours yet

export const plusDays = (day: string, n: number) => { const d = new Date(`${day}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const weekday = (day: string) => new Date(`${day}T12:00:00Z`).getUTCDay();
const mins = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
const time = (m: number) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const clock = (t: string) => `${mins(t) < 60 || mins(t) >= 780 ? Math.abs(Math.floor(mins(t) / 60) - 12) : Math.floor(mins(t) / 60)}:${t.slice(3)} ${mins(t) < 720 ? "AM" : "PM"}`;

export const visitMinutes = (h: Hours, provider: string) => h.hours?.minutes?.[provider] ?? 20;
/** Bookings that hold no place any more. */
export const GONE = ["cancelled", "no-show", "left"];
/** Who already has that time with this doctor. */
export const taken = (h: Hours, rows: any[], at: string, provider: string) => rows.filter((a) => a.provider_id === provider && !GONE.includes(a.status)
  && Math.abs(new Date(a.starts_at).getTime() - new Date(at).getTime()) < visitMinutes(h, provider) * 6e4);
const GUESS = "This is outside Monday to Friday, 9 to 5 (no opening hours are entered yet).";
const shut = (h: Hours, day: string) => h.closures.filter((x) => x.from_day <= day && day <= x.to_day);
/** The clinic's own closed days, in one sentence; "" when it is open. */
export const clinicClosed = (h: Hours, day: string) => {
  const c = shut(h, day).filter((x) => !x.provider_id), label = c.find((x) => x.label)?.label;
  return c.length ? `The clinic is closed that day${label ? ` (${label})` : ""}.` : "";
};
export const doctorAway = (h: Hours, day: string, provider: string) => { const c = shut(h, day).find((x) => x.provider_id === provider); return c ? `${c.provider} is away that day.` : ""; };
/** Why nobody is seen by this doctor on that day; "" when they are. worked: a weekend on which somebody is booked is a working day while no hours are entered. */
export const closedDay = (h: Hours, day: string, provider: string, worked = false) => {
  const clinic = clinicClosed(h, day), open = (h.hours ?? USUAL).days[weekday(day)];
  return [clinic, doctorAway(h, day, provider), !clinic && !open && (h.hours ? `The clinic is closed on ${DAYS[weekday(day)]}s.` : !worked && GUESS)].filter(Boolean).join(" ");
};
/** A US holiday on which nobody has said whether the clinic is open; "" on any other day. */
export const holiday = (h: Hours, day: string) => (h.holidays ?? []).filter((x) => x.day === day).map((x) => `This is ${x.name}, and the clinic is not marked as closed.`).join(" ");
/** Why this day is never filled in by itself; "" when it can be. A person can still choose it. */
export const notFilled = (h: Hours, day: string, provider: string, worked = false) => [closedDay(h, day, provider, worked), holiday(h, day)].filter(Boolean).join(" ");
/** What is unusual about this time; "" when nothing is. A warning, never a refusal. */
export const oddTime = (h: Hours, at: string, provider: string) => {
  const day = at.slice(0, 10), t = at.slice(11, 16), e = h.hours ?? USUAL, span = e.days[weekday(day)], end = mins(t) + visitMinutes(h, provider), clinic = clinicClosed(h, day);
  const why = !span ? (h.hours ? `The clinic is closed on ${DAYS[weekday(day)]}s.` : GUESS)
    : t < span[0] || t >= span[1] ? (h.hours ? `The clinic is open ${clock(span[0])} to ${clock(span[1])} that day.` : GUESS)
    : e.lunch && t < e.lunch[1] && end > mins(e.lunch[0]) ? `Lunch is ${clock(e.lunch[0])} to ${clock(e.lunch[1])}.`
    : h.hours && end > mins(span[1]) ? `The visit would end after the clinic closes at ${clock(span[1])}.` : "";
  return [clinic, doctorAway(h, day, provider), ...(clinic ? [] : [holiday(h, day), why])].filter(Boolean).join(" ");
};
/** When the clinic opens that day: where a form starts when there is nothing better. */
export const opening = (h: Hours, day: string) => (h.hours ?? USUAL).days[weekday(day)]?.[0] ?? "09:00";
/** The places of that day, one after the other, the lunch break left out; none on a closed day or an unmarked holiday unless `anyway` (somebody works there all the same). */
export const places = (h: Hours, day: string, provider: string, anyway = false): string[] => {
  const e = h.hours ?? USUAL, span = e.days[weekday(day)] ?? (anyway ? open : null), step = visitMinutes(h, provider), out: string[] = [];
  if (!span || (!anyway && notFilled(h, day, provider)) || h.full?.(day, provider)) return out;
  const lunch = e.lunch && [mins(e.lunch[0]), mins(e.lunch[1])];
  for (let m = mins(span[0]); m + step <= mins(span[1]); m += step) {
    if (lunch && m < lunch[1] && m + step > lunch[0]) { m = lunch[1] - step; continue; }
    if (!h.now || `${day}T${time(m)}` > h.now) out.push(`${day}T${time(m)}`);
  }
  return out;
};
/** The next day after this one on which the doctor sees patients. weekends: also a weekend while no hours are entered (somebody may be booked on it). */
export const nextOpen = (h: Hours, day: string, provider: string, weekends = false) => {
  for (let n = 1; n <= 1100; n++) { const d = plusDays(day, n); if (!notFilled(h, d, provider, weekends) && places(h, d, provider, weekends).length) return d; }
  return plusDays(day, 1);
};
export const days = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / 864e5);
/** The day for a return visit that is due, never before `first`: that day, else the nearest open one, as long as the doctor can wait that long (`limit`: the last
 *  day, at a week's return two days late). Before it: at most as many days early as it may be late, or three (a long weekend). When nothing fits it is late, and the form says so.
 *  wanted: the day it was booked for, when that is moved: the nearest one to it, back to the day it was due. */
export const returnDay = (h: Hours, due: string, first: string, provider: string, limit?: string | null, wanted = due) => {
  const day = wanted > first ? wanted : first;
  const soon = !!limit && (!!h.hours || !!clinicClosed(h, day) || !!doctorAway(h, day, provider) || !!holiday(h, day)) || !!h.full?.(day, provider);      // a weekend of a clinic without hours: the Friday before, as ever
  const most = days(due, day) + Math.max(3, limit ? days(due, limit) : 0), last = limit ?? plusDays(day, 30), after = nextOpen(h, day, provider);
  for (let n = 0; n <= most && plusDays(day, -n) >= first; n++)
    if (places(h, plusDays(day, -n), provider).length) return soon && after <= last && days(day, after) < n ? after : plusDays(day, -n);
  return after;
};

export type Offer = { day: string; provider: string; full?: boolean };
/** The day with this doctor (returnDay). full: they are here in time, but have no free place left then. */
export const dayWith = (h: Hours, due: string, first: string, provider: string, limit?: string | null, wanted?: string): Offer => {
  const day = returnDay(h, due, first, provider, limit, wanted);
  const last = limit ?? plusDays(due > first ? due : first, 30);      // nobody said how long it can wait: after a month of full days, the day itself
  if (!h.full || day <= last) return { day, provider };
  const there = returnDay({ ...h, full: undefined }, due, first, provider, limit, wanted);
  return there <= last ? { day: there, provider, full: true } : { day, provider };
};
/** The doctor has no free place before the visit is too late (`limit`), but there is an earlier one: a holiday if the clinic is open then, another doctor, and
 *  last what this doctor has. A person chooses; nothing is filled in. [] when there is nothing to choose. */
export const offers = (h: Hours, due: string, first: string, provider: string, providers: string[], limit?: string | null, wanted = due): Offer[] => {
  const own = dayWith(h, due, first, provider, limit, wanted);
  if (!limit || (own.day <= limit && !own.full)) return [];
  const rank = (x: Offer) => (x.day <= limit ? Math.abs(days(wanted, x.day)) + (x.full ? 5e3 : 0) : 1e4 + days(due, x.day));      // in time and nearest to the day that was wanted, in time but full, else the earliest
  const best = (known: Hours, who: string[], than: number) => who.map((p) => dayWith(known, due, first, p, limit, wanted)).filter((x) => rank(x) < than).sort((a, b) => rank(a) - rank(b))[0];
  const other = best(h, providers.filter((p) => p !== provider), Math.min(rank(own), own.full ? 5e3 : Infinity));
  const maybe = own.full || (other && other.day <= limit) ? undefined : best({ ...h, holidays: [] }, [provider, ...providers.filter((p) => p !== provider)], rank(other ?? own));
  return other || maybe ? [maybe, other, own].filter((x) => !!x) : [];
};

const date = (day: string) => new Date(`${day}T12:00:00Z`).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
/** For the physician who is about to sign, while the patient is still there: this return visit cannot be in time with them, why, and who is here when. "" when it can. */
export const cannotBe = (h: Hours, due: string, limit: string, today: string, me: string, doctors: { user_id: string; full_name: string }[]) => {
  const first = plusDays(today, 1), day = due > first ? due : first, own = returnDay(h, due, first, me, limit);
  if (own <= limit || own <= first) return "";
  const clinic = shut(h, day).find((x) => !x.provider_id), away = !!doctorAway(h, day, me), name = (h.holidays ?? []).find((x) => x.day === day)?.name;
  const why = [clinic && `the clinic is closed${clinic.label ? ` (${clinic.label})` : ""}`, !clinic && name && `it is ${name}, not marked as closed`,
    !clinic && !(h.hours ?? USUAL).days[weekday(day)] && (h.hours ? `the clinic is closed on ${DAYS[weekday(day)]}s` : `it is a ${DAYS[weekday(day)]}`), away && "you are away"].filter(Boolean).join(" and ");
  const other = offers(h, due, first, me, doctors.map((d) => d.user_id), limit).find((x) => x.provider !== me && !holiday(h, x.day));
  return `${day === first ? "Tomorrow" : date(day)}: ${why || "you see nobody"}. You are here again on ${date(own)}${other ? `, ${doctors.find((d) => d.user_id === other.provider)!.full_name} on ${date(other.day)}` : ""}.`;
};
