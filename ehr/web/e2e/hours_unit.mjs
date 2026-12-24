// Unit checks of the opening hours (lib/hours.ts), no browser, no server: the same cases as backend/tests/test_hours.py, plus the places of a day.
//   node --experimental-transform-types e2e/hours_unit.mjs
import { readFileSync } from 'node:fs';
import { cannotBe, days, dayWith, nextOpen, oddTime, offers, places, plusDays, returnDay } from '../lib/hours.ts';

const { clinics, odd, places: spots, returns, offers: choices, cannot } = JSON.parse(readFileSync(new URL('../../backend/tests/hours_cases.json', import.meta.url)));
let n = 0;
const is = (what, got, want) => { if (JSON.stringify(got) !== JSON.stringify(want)) { console.error(`FAILED: ${what} -> ${JSON.stringify(got)}, wanted ${JSON.stringify(want)}`); process.exit(1); } n++; };
for (const [c, at, who, want] of odd) is(`${c} ${at} ${who}`, oddTime(clinics[c], at, who), want);
for (const [c, day, who, count, first, last] of spots) { const p = places(clinics[c], day, who); is(`places ${c} ${day} ${who}`, [p.length, p[0]?.slice(11) ?? null, p.at(-1)?.slice(11) ?? null], [count, first, last]); for (const at of p) is(`place ${at}`, oddTime(clinics[c], at, who), ''); }
for (const [c, due, first, who, limit, want] of returns) is(`return ${c} ${due} from ${first} ${who}`, returnDay(clinics[c], due, first, who, limit), want);
for (const [c, due, first, who, limit, want] of choices) is(`offers ${c} ${due} from ${first} ${who}`, offers(clinics[c], due, first, who, ['D1', 'D2', 'D3'], limit).map((x) => [x.day, x.provider]), want);
for (const [c, due, limit, today, who, want] of cannot) is(`signing ${c} ${due} ${who}`, cannotBe(clinics[c], due, limit, today, who, [{ user_id: 'D1', full_name: 'Dr. One' }, { user_id: 'D2', full_name: 'Dr. Two' }]), want);
is('an emergency on a closed day still gets a time', places(clinics.none, '2026-12-26', 'D1', true)[0], '2026-12-26T09:00');
is('nobody works for a year: the search ends', nextOpen({ hours: null, closures: [{ closure_id: 'z', provider_id: null, from_day: '2026-01-01', to_day: '2030-12-31' }] }, '2026-12-21', 'D1'), '2026-12-22');
is('no hours entered: the search also looks at the weekend, somebody may be booked on it', nextOpen(clinics.none, '2026-12-25', 'D1', true), '2026-12-26');
is('but never at a day that is entered as closed', nextOpen(clinics.long, '2026-12-17', 'D1', true), '2026-12-29');
is('two absences in a row, more than a year', nextOpen({ hours: null, closures: [{ closure_id: 'p', provider_id: 'D1', from_day: '2026-12-22', to_day: '2027-12-21' }, { closure_id: 'q', provider_id: 'D1', from_day: '2027-12-22', to_day: '2028-06-01' }] }, '2026-12-21', 'D1'), '2028-06-02');
const gone = { hours: { days: Array(7).fill(['08:00', '17:00']), lunch: null, minutes: {} }, closures: [{ closure_id: 'r', provider_id: null, from_day: '2026-12-29', to_day: '2026-12-30' }, { closure_id: 's', provider_id: 'D1', from_day: '2026-12-31', to_day: '2027-01-13' }] };
is('booked for the last day in time and moved: the early days are counted from the day it was due', returnDay(gone, '2026-12-31', '2026-12-25', 'D1', '2027-01-01', '2027-01-01'), '2026-12-28');
const mondays = { ...clinics.none, full: (d) => d === '2026-12-21' };
is('no limit, the day is full: the free day after it, not the Friday before', dayWith(mondays, '2026-12-21', '2026-12-15', 'D1', null), { day: '2026-12-22', provider: 'D1' });
is('no limit, full for months: the day itself, called full', dayWith({ ...mondays, full: (d) => d < '2027-03-01' }, '2026-12-21', '2026-12-15', 'D1', null), { day: '2026-12-21', provider: 'D1', full: true });
// Random clinics, doctors who are full on some days, follow-ups and moved ones, against a second account of who is there when: what is filled in or offered is
// a day somebody works, a free day in time is never missed, and nothing is called late or full that is not.
let seed = 7; const rnd = () => (seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff, upTo = (a, b) => a + Math.floor(rnd() * (b - a + 1));
const seen = { free: 0, late: 0, full: 0, other: 0, 'other full': 0, holiday: 0 };
for (let i = 0; i < 12000; i++) {
  const today = plusDays('2026-12-01', upTo(0, 60)), first = plusDays(today, 1), docs = ['D1', 'D2', 'D3'].slice(0, upTo(1, 3)), me = 'D1', iv = [1, 1, 2, 7, 14, 28, 90][upTo(0, 6)];
  const h = { hours: rnd() < 0.3 ? null : { days: [0, 1, 2, 3, 4, 5, 6].map((w) => (w === 2 || (w % 6 ? rnd() < 0.9 : rnd() < 0.15) ? ['09:00', '17:00'] : null)), lunch: null, minutes: {} }, closures: [], holidays: ['2026-12-25', '2027-01-01', '2027-01-18'].map((day) => ({ day, name: 'Holiday' })) };
  for (let k = upTo(0, 5); k--;) { const from_day = plusDays(today, upTo(-3, 45)), who = rnd() < 0.25 ? null : docs[upTo(0, docs.length - 1)]; h.closures.push({ closure_id: `x${k}`, provider_id: who, provider: who, from_day, to_day: plusDays(from_day, who ? upTo(0, 25) : upTo(0, 3)) }); }
  const packed = new Set(Array.from({ length: [0, 0, 60, 300][upTo(0, 3)] }, () => `${plusDays(today, upTo(0, 60))} ${docs[upTo(0, docs.length - 1)]}`)), full = (d, p) => packed.has(`${d} ${p}`), busy = { ...h, full };
  const open = (d, p, anyHoliday) => { const w = new Date(`${d}T12:00Z`).getUTCDay(); return (h.hours ? !!h.hours.days[w] : w % 6 > 0) && !h.closures.some((c) => (!c.provider_id || c.provider_id === p) && c.from_day <= d && d <= c.to_day) && (anyHoliday || !h.holidays.some((x) => x.day === d)); };
  const due = plusDays(rnd() < 0.25 ? plusDays(today, -upTo(1, 60)) : today, iv), limit = plusDays(due, Math.min(30, Math.floor(iv / 4))), booked = plusDays(due, upTo(-2, 9)), wanted = rnd() < 0.4 && booked >= today && booked <= limit ? booked : due;
  const start = wanted < first ? (wanted !== due ? wanted : first) : first, soonest = plusDays(due, -Math.max(3, days(due, limit))), early = soonest > start ? soonest : start;
  const inTime = (p, ok) => { for (let d = early; d <= limit; d = plusDays(d, 1)) if (open(d, p) && ok(d, p)) return true; return false; }, free = (d, p) => !full(d, p), other = docs.slice(1);
  const own = dayWith(busy, due, start, me, limit, wanted), list = offers(busy, due, start, me, docs, limit, wanted), late = own.day > limit, at = JSON.stringify({ i, today, due, limit, wanted, own, list });
  const must = (ok, why) => { if (!ok) { console.error(`FAILED: random clinic, ${why}: ${at}`); process.exit(1); } };
  must(own.day >= start && open(own.day, me), 'a day nobody works is filled in');
  must(!inTime(me, free) || (!late && !own.full), 'a free day in time was missed'); must(!own.full || (!late && full(own.day, me)), 'called full and is not'); must(!late || !inTime(me, () => true), 'late, but the doctor is there in time');
  for (const x of list) must(x.day >= start && open(x.day, x.provider, x === list[0]) && !!x.full === full(x.day, x.provider), `offered: ${x.day}`);
  if (!late && !own.full) { must(!list.length, 'offered although in time'); seen.free++; continue; }
  const could = other.some((p) => inTime(p, free)); seen[late ? 'late' : 'full']++;
  must(!list.length || (JSON.stringify(list.at(-1)) === JSON.stringify(own)), 'the own doctor is not the last line');
  if (could) { must(list[0].day <= limit && !list[0].full && list[0].provider !== me, 'another doctor in time was missed'); seen.other++; }
  else if (late && other.some((p) => inTime(p, () => true))) { must(list[0].day <= limit && list.some((x) => x.full), 'another doctor, full but there in time, was missed'); seen['other full']++; }
  if (list.some((x) => !open(x.day, x.provider))) seen.holiday++;
  if (wanted === due && start === first) must(!cannotBe(h, due, limit, today, me, docs.map((user_id) => ({ user_id, full_name: user_id }))) === (returnDay(h, due, first, me, limit) <= limit || returnDay(h, due, first, me, limit) <= first), 'the signing window is silent, or speaks for nothing');
}
for (const [k, v] of Object.entries(seen)) is(`random clinics with "${k}"`, v > 50, true);
console.log(`PASS hours_unit (${n} checks)`);
