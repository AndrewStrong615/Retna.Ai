// Unit checks of the small lines in the eye cards (lib/encounter/trend.ts), no browser, no server:
//   node --experimental-transform-types e2e/trend_unit.mjs
import { height, trends, under } from '../lib/encounter/trend.ts';

let n = 0;
const check = (ok, msg) => { if (!ok) { console.error('FAILED: ' + msg); process.exit(1); } n++; console.log('ok  ' + msg); };
const v = (date, more = {}) => ({ encounter_id: date, date_of_service: date, ...more });
const run = (past, now, k = 'iop_od', treated = []) => trends([k], [...past].reverse(), v('2026-12-22', now), () => treated);
const line = (...a) => run(...a)?.lines[a[2] ?? 'iop_od'];
const near = (a, b) => Math.abs(a - b) < 1e-6;
const od = (...xs) => xs.map(([d, iop_od, more]) => v(d, { iop_od, ...more }));

{ const l = line(od(['2026-06-22', 17], ['2026-09-22', 20]), { iop_od: 24 }), p = l.runs[0];
  check(p.map((x) => x.v).join() === '17,20,24' && p[0].y > p[1].y && p[1].y > p[2].y && p[2].now && !p[1].now, '17, 20, 24 is one line that goes up and ends at this visit');
  check(p[0].x === 0 && near(p[2].x, 1) && p[1].x > 0.5 && p[1].x < 0.51, 'visits stand where their dates are');
  check(l.first.v === '17' && l.far.length === 0, 'the first value is named, nothing lies outside the numbers shown'); }
check(run(od(['2026-09-22', 20]), { iop_od: 24 }) === null, 'two values are no line');
check(run(od(['2026-03-22', null], ['2026-06-22', ''], ['2026-09-22', 20]), { iop_od: 24 }) === null, 'a visit without the measurement is no value');
{ const l = line(od(['2026-01-22', 15], ['2026-04-22', null], ['2026-07-22', 16], ['2026-10-22', 17]), { iop_od: 16 });
  check(l.runs.length === 2 && l.runs[0].length === 1 && l.runs[1].length === 3 && l.all[1].v === null, 'not measured is a gap: the line is not joined over it, and it is said'); }
check(line(od(['2026-01-22', 0], ['2026-04-22', 16]), { iop_od: 16 }).runs[0].length === 3, 'a measured zero is a value');
{ const l = line(od(['2026-06-22', 16], ['2026-09-22', 16]), { iop_od: 17 }), p = l.runs[0];
  check(near(p[1].y - p[2].y, 0.1), '+1 mmHg takes a tenth of the height, never all of it'); }
{ const l = line(od(['2026-03-22', 16], ['2026-06-22', 38], ['2026-09-22', 18]), { iop_od: 17 }); check(l.far.map((p) => p.v).join() === '38', 'a peak in between gets its number'); }
{ const l = line(od(['2026-03-22', 16], ['2026-06-22', 4], ['2026-09-22', 18]), { iop_od: 17 }); check(l.far.map((p) => p.v).join() === '4' && l.far[0].y > l.first.y, 'so does a pressure that was far too low'); }
check(line(od(['2026-03-22', 16], ['2026-06-22', 20], ['2026-09-22', 18]), { iop_od: 17 }).far.length === 0, 'two mmHg beyond the others is not worth a number');
{ const l = line(od(['2026-01-22', 16], ['2026-04-22', 30], ['2026-07-22', 18]), {}); check(!l.runs.flat().some((p) => p.now) && l.runs.flat().at(-1).x < 0.7 && l.last.v === '18' && l.far[0].v === '30', 'not measured today: the line stops before today and the last value is named'); }
{ const l = line(od(['2024-12-20', 16], ['2026-12-01', 17], ['2026-12-02', 38]), { iop_od: 18 }), x = l.runs[0].map((p) => p.x);
  check(x[2] - x[1] > 0.07 && x[1] > 0.7, 'one day after surgery stays a point of its own beside a two-year gap'); }
{ const same = [v('2026-06-22', { iop_od: 16, encounter_id: 'a' }), v('2026-06-22', { iop_od: 30, encounter_id: 'b' })];
  check(line(same, { iop_od: 18 }).runs[0].map((p) => p.v).join() === '16,30,18', 'two visits on one day are two points, in their order'); }
check(line(od(['2026-06-22', 17], ['2026-09-22', 20, { amended: true }]), { iop_od: 24 }).runs[0][1].amended, 'a visit whose note was amended is marked');
{ const l = line(od(['2025-12-22', 16], ['2026-03-22', 61], ['2026-04-22', 2], ['2026-06-22', 17], ['2026-09-22', 17]), { iop_od: 17 }); check(l.far.map((p) => p.v).join() === '61,2', 'the highest and the lowest are both named'); }
{ const l = line(od(['2026-01-22', 16], ['2026-02-22', 48], ['2026-03-22', null], ['2026-06-22', null], ['2026-09-22', null]), { iop_od: 17 }); check(l.far.length === 0 && under(['iop_od'], od(['2026-02-22', 48], ['2026-03-22', null])).row.iop_od === 48, 'the last value, however old, stands under the number ("from 48") and needs no second label'); }
{ const l = line(od(['2026-06-22', 16], ['2026-09-22', 48]), { iop_od: 17 }); check(l.far.length === 0 && l.last === null, 'and not twice when it does stand there'); }
// treatments
{ const l = line(od(['2026-03-22', null, { iop_os: 1 }], ['2026-06-22', 16], ['2026-09-22', 16]), { iop_od: 17 }, 'iop_od', [{ done_on: '2026-04-01', encounter_id: null }]); check(l.marks.length === 0, 'no mark where this eye has no line yet'); }
{ const past = od(['2026-06-22', 17], ['2026-08-22', 20]), t = (done_on, encounter_id = null) => ({ done_on, encounter_id });
  const m = line(past, { iop_od: 24 }, 'iop_od', [t('2026-08-22', '2026-08-22'), t('2026-08-22'), t('2026-07-22'), t('2020-01-01'), t('2026-11-01')]).marks, x = line(past, { iop_od: 24 }).runs[0][1].x;
  check(m.length === 3 && near(m[0], x) && m[1] > 0 && m[1] < x && m[2] > x && m[2] < 1, 'a treatment stands at its visit or between two; the same day once; one before the line is left out'); }
// vision
check(height('va_cc_od', '20/20') > height('va_cc_od', '20/20 -2') && height('va_cc_od', '20/20 -2') > height('va_cc_od', '20/25') && height('va_cc_od', '20/25 +2') > height('va_cc_od', '20/25'), 'letters missed or read beyond the line count');
{ const order = ['20/15', '20/20', '20/40', '20/200', '20/800', 'CF 3 FT', 'HM', 'LP', 'NLP'].map((x) => height('va_sc_os', x)); check(order.every((h, i) => h !== null && (!i || h < order[i - 1])), 'down to no light perception in the right order'); }
check([null, undefined, '', 'unable', '20/', '20/00', '20/000', '20/05', 'NI'].every((x) => height('va_sc_os', x) === null) && height('iop_od', 'soft') === null, 'what cannot be read as a value is never drawn as one');
{ const l = line([v('2026-06-22', { va_cc_od: '20/20' }), v('2026-09-22', { va_sc_od: '20/200' })], { va_cc_od: '20/20' }, 'va_cc_od'); check(l === undefined, 'vision with and without correction are never one line'); }
{ const both = { va_sc_od: '20/60', va_cc_od: '20/20' }, keys = ['va_sc_od', 'va_cc_od'], r = (more) => Object.keys(trends(keys, [v('2026-09-22', both), v('2026-06-22', { ...both, ...more })], v('2026-12-22', both), () => []).lines).join();
  check(r({}) === 'va_cc_od' && r({ va_cc_od: null }) === 'va_sc_od', 'vision has one line: with correction where there is one, otherwise without');
  const today = trends(keys, [v('2026-09-22', both), v('2026-06-22', both), v('2026-03-22', both)], v('2026-12-22', { va_sc_od: 'HM' }), () => []).lines;
  check(Object.keys(today).join() === 'va_sc_od' && today.va_sc_od.runs[0].at(-1).now, 'measured only without correction today: that is the line, or a loss of vision would look flat'); }
{ const past = [v('2026-01-22', { iop_od: 15 }), v('2026-06-22', { iop_od: 15, iop_os: 15 }), v('2026-09-22', { iop_od: 15, iop_os: 16 })].reverse();
  const r = trends(['iop_od', 'iop_os'], past, v('2026-12-22', { iop_od: 15, iop_os: 17 }), () => []); check(r.since === '2026-01-22' && r.lines.iop_os.first.x > 0.4 && r.lines.iop_od.first.x === 0, 'both eyes share one time axis'); }
{ const past = [v('2026-01-22', { va_sc_od: '20/20' }), v('2026-02-22', { va_sc_od: 'HM' }), v('2026-03-22', { va_sc_od: '20/00' })];
  const l = line(past, { va_sc_od: '20/25' }, 'va_sc_od'); check(l.far.map((p) => p.v).join() === 'HM' && l.all[2].v === '20/00', 'a slip under the number does not stand for the loss of vision before it'); }
// the other kind of vision
{ const cc = (d, x) => v(d, { va_cc_od: x }), past = [cc('2026-01-22', '20/25'), cc('2026-03-22', '20/25'), v('2026-05-22', { va_sc_od: 'HM', amended: true }), cc('2026-07-22', '20/25')], l = line(past, { va_cc_od: '20/25' }, 'va_cc_od');
  check(l.far.length === 1 && l.far[0].kind === 'sc' && l.far[0].v === 'HM' && l.far[0].amended && l.runs.length === 2 && l.all[2].v === 'sc HM', 'a visit measured only without correction is a gap that names what was found');
  check(line([...past.slice(0, 2), v('2026-05-22', { va_sc_od: '20/30' })], { va_cc_od: '20/25' }, 'va_cc_od').far.length === 0, 'and only when it was clearly worse');
  check(line([cc('2026-01-22', '20/20'), cc('2026-03-22', '20/100'), ...past.slice(2)], { va_cc_od: '20/25' }, 'va_cc_od').far.map((p) => p.v).join() === '20/100,HM', 'the lowest value of the line keeps its own number');
  check(line([cc('2026-01-22', 'HM'), cc('2026-03-22', '20/20'), v('2026-05-22', { va_sc_od: 'HM' }), cc('2026-07-22', '20/20')], { va_cc_od: '20/25' }, 'va_cc_od').far.map((p) => p.date + p.kind).join() === '2026-05-22sc', 'an old low point does not hide a new loss');
  const u = under(['va_sc_od', 'va_cc_od'], [...past].reverse().slice(1)); check(u.key === 'va_sc_od' && u.row.va_sc_od === 'HM', 'the last vision is the newest of either kind');
  check(under(['iop_od'], [...past].reverse()) === null, 'never measured: nothing'); }
console.log(`${n} checks passed`);
