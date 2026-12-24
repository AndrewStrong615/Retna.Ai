// Unit checks of the opening hours (lib/hours.ts), no browser, no server: the same cases as backend/tests/test_hours.py, plus the places of a day.
//   node --experimental-transform-types e2e/hours_unit.mjs
import { readFileSync } from 'node:fs';
import { cannotBe, nextOpen, oddTime, offers, places, returnDay } from '../lib/hours.ts';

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
console.log(`PASS hours_unit (${n} checks)`);
