// When the clinic is open and when a doctor is away: the same rules as backend/app/hours.py (backend/tests/hours_cases.json holds both to them).
// Days are "YYYY-MM-DD", times "HH:MM", a moment "YYYY-MM-DDTHH:MM" on the clinic's clock.
export type Closure = { closure_id: string; provider_id: string | null; provider?: string | null; from_day: string; to_day: string; label?: string | null };
export type Entered = { days: ([string, string] | null)[]; lunch?: [string, string] | null; minutes?: Record<string, number> };   // days: Sunday first
export type Hours = { time_zone?: string; hours: Entered | null; closures: Closure[]; holidays?: { day: string; name: string }[] };

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const open: [string, string] = ["09:00", "17:00"];
export const USUAL: Entered = { days: [null, open, open, open, open, open, null], lunch: null, minutes: {} };   // nobody has entered the hours yet

export const plusDays = (day: string, n: number) => { const d = new Date(`${day}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const weekday = (day: string) => new Date(`${day}T12:00:00Z`).getUTCDay();
const mins = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
const time = (m: number) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const clock = (t: string) => `${mins(t) < 60 || mins(t) >= 780 ? Math.abs(Math.floor(mins(t) / 60) - 12) : Math.floor(mins(t) / 60)}:${t.slice(3)} ${mins(t) < 720 ? "AM" : "PM"}`;

export const visitMinutes = (h: Hours, provider: string) => h.hours?.minutes?.[provider] ?? 20;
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
/** What is unusual about this time; "" when nothing is. A warning, never a refusal. */
export const oddTime = (h: Hours, at: string, provider: string) => {
  const day = at.slice(0, 10), t = at.slice(11, 16), e = h.hours ?? USUAL, span = e.days[weekday(day)], end = mins(t) + visitMinutes(h, provider), clinic = clinicClosed(h, day);
  const why = !span ? (h.hours ? `The clinic is closed on ${DAYS[weekday(day)]}s.` : GUESS)
    : t < span[0] || t >= span[1] ? (h.hours ? `The clinic is open ${clock(span[0])} to ${clock(span[1])} that day.` : GUESS)
    : e.lunch && t < e.lunch[1] && end > mins(e.lunch[0]) ? `Lunch is ${clock(e.lunch[0])} to ${clock(e.lunch[1])}.`
    : h.hours && end > mins(span[1]) ? `The visit would end after the clinic closes at ${clock(span[1])}.` : "";
  return [clinic, doctorAway(h, day, provider), ...(clinic ? [] : [...(h.holidays ?? []).filter((x) => x.day === day).map((x) => `This is ${x.name}, and the clinic is not marked as closed.`), why])].filter(Boolean).join(" ");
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
/** The next day after this one on which the doctor sees patients. weekends: also a weekend while no hours are entered (somebody may be booked on it). */
export const nextOpen = (h: Hours, day: string, provider: string, weekends = false) => {
  for (let n = 1; n <= 1100; n++) { const d = plusDays(day, n); if (!closedDay(h, d, provider, weekends) && places(h, d, provider, weekends).length) return d; }
  return plusDays(day, 1);
};
/** The day for a return visit that is due, never before `first`: that day, else the nearest open one, as long as the doctor can wait that long (`limit`: the last
 *  day, at a week's return two days late). Before it: at most as many days early as it may be late, or three (a long weekend). When nothing fits it is late, and the form says so. */
export const returnDay = (h: Hours, due: string, first: string, provider: string, limit?: string | null) => {
  const day = due > first ? due : first, days = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / 864e5);
  const soon = !!limit && (!!h.hours || !!clinicClosed(h, day) || !!doctorAway(h, day, provider));      // a weekend of a clinic without hours: the Friday before, as ever
  const most = Math.max(3, limit ? days(due, limit) : 0), after = nextOpen(h, day, provider);
  for (let n = 0; n <= most && plusDays(day, -n) >= first; n++)
    if (places(h, plusDays(day, -n), provider).length) return soon && after <= limit && days(day, after) < n ? after : plusDays(day, -n);
  return after;
};
