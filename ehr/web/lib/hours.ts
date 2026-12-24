// When the clinic is open and when a doctor is away: the same rules as backend/app/hours.py (backend/tests/hours_cases.json holds both to them).
// Days are "YYYY-MM-DD", times "HH:MM", a moment "YYYY-MM-DDTHH:MM" on the clinic's clock.
export type Closure = { closure_id: string; provider_id: string | null; provider?: string | null; from_day: string; to_day: string; label?: string | null };
export type Entered = { days: ([string, string] | null)[]; lunch?: [string, string] | null; minutes?: Record<string, number> };   // days: Sunday first
export type Hours = { hours: Entered | null; closures: Closure[]; holidays?: { day: string; name: string }[] };

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const open: [string, string] = ["09:00", "17:00"];
export const USUAL: Entered = { days: [null, open, open, open, open, open, null], lunch: null, minutes: {} };   // nobody has entered the hours yet

export const plusDays = (day: string, n: number) => { const d = new Date(`${day}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const weekday = (day: string) => new Date(`${day}T12:00:00Z`).getUTCDay();
const mins = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
const time = (m: number) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const clock = (t: string) => `${mins(t) < 60 || mins(t) >= 780 ? Math.abs(Math.floor(mins(t) / 60) - 12) : Math.floor(mins(t) / 60)}:${t.slice(3)} ${mins(t) < 720 ? "AM" : "PM"}`;

export const visitMinutes = (h: Hours, provider: string) => h.hours?.minutes?.[provider] ?? 20;
const shut = (h: Hours, day: string, provider: string) => {
  const c = h.closures.filter((x) => x.from_day <= day && day <= x.to_day && (!x.provider_id || x.provider_id === provider));
  return c.find((x) => !x.provider_id) ?? c[0];      // the clinic's own closure says more than one doctor's
};
/** Why nobody is seen by this doctor on that day, in one sentence; "" when they are. */
export const closedDay = (h: Hours, day: string, provider: string) => {
  const c = shut(h, day, provider);
  if (c) return c.provider_id ? `${c.provider} is away that day.` : `The clinic is closed that day${c.label ? ` (${c.label})` : ""}.`;
  return (h.hours ?? USUAL).days[weekday(day)] ? "" : h.hours ? `The clinic is closed on ${DAYS[weekday(day)]}s.` : "This is outside Monday to Friday, 9 to 5 (no opening hours are entered yet).";
};
/** Why this time is unusual, in one sentence; "" when it is not. A warning, never a refusal. */
export const oddTime = (h: Hours, at: string, provider: string) => {
  const day = at.slice(0, 10), t = at.slice(11, 16), all = closedDay(h, day, provider), e = h.hours ?? USUAL, span = e.days[weekday(day)];
  if (all || !span) return all;
  const holiday = !h.hours && h.holidays?.find((x) => x.day === day);
  if (holiday) return `This is ${holiday.name} (no opening hours are entered yet).`;
  if (t < span[0] || t >= span[1]) return h.hours ? `The clinic is open ${clock(span[0])} to ${clock(span[1])} that day.` : "This is outside Monday to Friday, 9 to 5 (no opening hours are entered yet).";
  return e.lunch && t < e.lunch[1] && mins(t) + visitMinutes(h, provider) > mins(e.lunch[0]) ? `Lunch is ${clock(e.lunch[0])} to ${clock(e.lunch[1])}.` : "";
};
/** When the clinic opens that day: where a form starts when there is nothing better. */
export const opening = (h: Hours, day: string) => (h.hours ?? USUAL).days[weekday(day)]?.[0] ?? "09:00";
/** The places of that day, one after the other, the lunch break left out; none on a closed day unless `anyway` (somebody works there all the same). */
export const places = (h: Hours, day: string, provider: string, anyway = false): string[] => {
  const e = h.hours ?? USUAL, span = e.days[weekday(day)] ?? (anyway ? open : null), step = visitMinutes(h, provider), out: string[] = [];
  if (!span || (!anyway && closedDay(h, day, provider))) return out;
  const lunch = e.lunch && [mins(e.lunch[0]), mins(e.lunch[1])];
  for (let m = mins(span[0]); m + step <= mins(span[1]); m += step) {
    if (lunch && m < lunch[1] && m + step > lunch[0]) { m = lunch[1] - step; continue; }
    out.push(`${day}T${time(m)}`);
  }
  return out;
};
/** The next day after this one on which the doctor sees patients; the day itself plus one when there is none within a year. */
export const nextOpen = (h: Hours, day: string, provider: string) => {
  for (let n = 1; n <= 366; n++) if (!closedDay(h, plusDays(day, n), provider)) return plusDays(day, n);
  return plusDays(day, 1);
};
/** The day for a return visit that is due: that day, else the nearest open one before it (a week back at most, never before `first`), else the next one after it. */
export const returnDay = (h: Hours, due: string, first: string, provider: string) => {
  const day = due > first ? due : first;
  for (let n = 0; n <= 7 && plusDays(day, -n) >= first; n++) if (!closedDay(h, plusDays(day, -n), provider)) return plusDays(day, -n);
  return nextOpen(h, day, provider);
};
