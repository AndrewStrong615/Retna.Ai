// One eye over the years without a browser (lib/encounter/overTime.ts): the drawing is true to scale, says every value, and the table holds all of it.
//   node --experimental-transform-types e2e/over_time_unit.mjs
import { arrange, dropName, pressures, table, todays, withVisit } from '../lib/encounter/overTime.ts';

let n = 0;
const check = (ok, msg) => { if (!ok) { console.error('FAILED: ' + msg); process.exit(1); } n++; console.log('ok  ' + msg); };
const near = (a, b) => Math.abs(a - b) < 1e-3;
const visit = (on, iop, more = {}) => ({ on, visit: on, iop, va_cc: null, va_sc: null, corrected: false, ...more });
const row = (since, until = null, more = {}) => ({ since, until, sig: 'twice daily', why: null, known: true, ...more }), drop = (name, since, until = null, more = {}) => ({ name, kind: 'pressure', since, until, why: null, lines: [row(since, until)], known: true, no_eye: false, tablet: false, before: null, then: [], ...more });
const eye = (o = {}) => ({ visits: [], drops: [], given: [], targets: [], ...o });
// at the real sizes of the page (318 and 245 px wide): no two numbers over each other, and each one nearest to its own point
const clear = (pts, W = 318, H = 170) => [W, 245].every((W) => { const b = pts.filter((p) => p.label).map((p) => { const w = p.v.length * 6.2; return { p, w, x: p.x * W + (p.x < 0.04 ? 12 + w / 2 : 0), y: p.y * H + (p.label === 'above' ? -14 : 14) }; });
  return b.every((a, i) => b.every((c, k) => k <= i || Math.abs(a.x - c.x) >= (a.w + c.w) / 2 || Math.abs(a.y - c.y) >= 12) && pts.every((q) => q === a.p || Math.hypot(q.x * W - a.x, q.y * H - a.y) > Math.hypot(a.p.x * W - a.x, a.p.y * H - a.y) - 1)); });
const T = '2026-12-25', shot = (on, days = null) => ({ on, name: 'Intravitreal injection', drug: 'faricimab', no_eye: false, days });

{ const a = arrange(eye({ visits: [visit('2024-12-25', '28'), visit('2025-12-25', '18')] }), 'iop', visit(T, '22'), T);
  check(near(a.points[0].x, 0) && near(a.points[1].x, 0.5) && near(a.points[2].x, 1), 'a visit stands where its day is'); check(a.points[0].y < a.points[2].y && a.points[2].y < a.points[1].y, 'higher is higher'); check(a.points[2].now && !a.points[1].now, 'today is marked');
  check(a.points.every((p) => p.y >= 0 && p.y <= 1) && a.grid.every((g) => g.y >= -1e-9 && g.y <= 1 + 1e-9), 'nothing leaves the drawing'); check(a.years.map((y) => y.y).join() === '2025,2026', 'the years are named'); }
{ const a = arrange(eye({ visits: [visit('2025-01-01', '58'), visit('2025-02-01', '4')] }), 'iop', null, T); check(a.points[0].y >= 0 && a.points[1].y <= 1, 'also 58 and 4'); }
{ const a = arrange(eye({ visits: [visit('2025-06-01', 'soft'), visit('2025-07-01', '14')] }), 'iop', null, T); check(a.points.length === 1 && a.out[0].v === 'soft', 'a pressure in words has no place on the drawing, and that is said'); check(table(eye({ visits: [visit('2025-06-01', 'soft')] }), null)[0].iop === 'soft', 'but it stands in the table'); }
{ const d = eye({ visits: [visit('2025-06-01', '20')], drops: [drop('timolol', '2023-12-25', '2025-06-25'), drop('latanoprost', '2025-06-25')], given: [shot('2026-06-25'), shot('2026-08-06', 42)], targets: [{ on: '2025-06-25', mmhg: 18 }, { on: '2026-06-25', mmhg: null }] }), a = arrange(d, 'iop', null, T);
  check(a.from === '2023-12-25' && near(a.lanes[0].x, 0) && near(a.lanes[0].to, 0.4995) && near(a.lanes[1].to, 1), 'a drop begins and ends on its days, or goes on until today'); check(a.steps.length === 1 && a.steps[0].mmhg === 18 && near(a.steps[0].to, a.given[0].at[0].x), 'a target ends when it was taken away');
  check(a.given.length === 1 && a.given[0].name === 'faricimab' && a.given[0].kind === 'Intravitreal injection' && a.given[0].at.length === 2, 'injections of one drug are one line');
  const v = arrange(d, 'va', null, T); check(v.lanes.length === 0 && v.steps.length === 0 && v.given.length === 1, 'pressure drops do not stand below the vision');
  const rows = table(d, visit(T, '17')); check(rows.map((r) => r.on).join() === '2026-12-25,2026-08-06,2026-06-25,2025-06-25,2025-06-01,2023-12-25', 'the newest day first, every day once'); check(rows[0].now && rows[1].what[0] === 'Intravitreal injection: faricimab, 42 days after the one before', 'days between injections');
  check(rows[3].what.join('; ') === 'Off the list: timolol; On the list: latanoprost, twice daily; Target pressure set: 18', 'all that happened on one day'); }
{ const va = [visit('2025-01-01', null, { va_cc: '20/40', va_sc: '20/80' }), visit('2025-06-01', null, { va_cc: 'CF 3 FT' }), visit('2026-01-01', null, { va_sc: '20/60' })], a = arrange(eye({ visits: va }), 'va', null, T);
  check(a.kind === 'va_cc' && a.points.map((p) => p.v).join() === '20/40,CF 3 FT' && a.out.map((x) => x.v).join() === '20/60 sc' && a.points[0].y < a.points[1].y, 'with and without correction are never one line; better is higher'); check(table(eye({ visits: va }), null)[2].va.join() === '20/40 cc,20/80 sc', 'the table has both'); }
{ const m = (iop, on = '2025-01-01', corrected = false) => ({ iop, on, corrected }), day = (d) => d;
  check(pressures(drop('x', '2025-01-01', null, { before: m('24'), then: [m('18'), m('17')] }), day) === '24 that day, then 18, 17', 'the pressures beside a drop'); check(pressures(drop('x', '2025-03-01', null, { before: m('24') }), day) === '24 before (2025-01-01), not measured since', 'none since');
  check(pressures(drop('x', '2025-01-01', null, { then: [m('15'), m('15'), m('16'), m('44'), m('41'), m('14'), m('19', '2025-09-01', true)] }), day) === 'measured since: 7 times between 14 and 44, the last 19*', 'a long row names its lowest and highest, a corrected note is marked');
  check(pressures(drop('x', '2025-01-01', '2025-02-01'), day) === 'not measured while it was listed', 'no "again" without a first one'); }
check(dropName(drop('prednisone 20 mg', T, null, { kind: 'steroid', tablet: true })) === 'prednisone 20 mg (steroid tablet)' && dropName(drop('latanoprost', T, null, { no_eye: true })) === 'latanoprost, no eye named', 'names');
check(todays({ iop_od: '', va_cc_os: '20/20' }, null, 'OD', T, 'v') === null && todays({ iop_od: 21 }, null, 'OD', T, 'v').iop === '21' && todays(null, null, 'OS', T, 'v') === null, "today's numbers");
{ const calm = eye({ visits: [visit('2026-06-25', '15')] }), wild = eye({ visits: [visit('2024-12-25', '44')] }), a = arrange(calm, 'iop', null, T, { data: wild, now: null }), b = arrange(wild, 'iop', null, T, { data: calm, now: null });
  check(JSON.stringify(a.grid) === JSON.stringify(b.grid) && a.from === b.from, 'both eyes side by side have one scale'); }
{ const d = eye({ drops: [drop('Pred Forte', '2026-12-01', null, { before: { on: '2026-09-12', iop: '16', corrected: false } }), drop('timolol', '2026-01-01', '2026-06-01'), drop('brought', T)] }), a = arrange(d, 'iop', visit(T, '28'), T);
  check(pressures(a.lanes[0].d, (x) => x) === '16 before (2026-09-12), then 28' && a.lanes[1].d.then.length === 0 && a.lanes[2].d.before.iop === '28' && d.drops[0].then.length === 0, "today's pressure stands beside what is on the list today"); }
{ const a = arrange(eye(), 'iop', null, T); check(a.points.length === 0 && a.grid.length > 1 && table(eye(), null).length === 0, 'an empty eye'); }
{ // two visits a week apart in ten years: the later number is written, both points stay
  const a = arrange(eye({ visits: [visit('2016-12-25', '20'), visit('2026-12-18', '30')] }), 'iop', visit(T, '21'), T); check(a.points.length === 3 && a.points[2].label && a.points[1].label, 'two heights: both numbers'); const c = arrange(eye({ visits: [visit('2016-12-25', '20'), visit('2026-12-18', '22')] }), 'iop', visit(T, '21'), T); check(c.points[2].label && c.points[0].label && clear(c.points), 'numbers do not lie on each other'); }
{ const d = drop('Pred Forte', '2025-01-10', T, { before: { on: '2025-01-10', iop: '24', corrected: false } }), day = (x) => x;
  check(pressures(arrange(eye({ drops: [d] }), 'iop', visit(T, '28'), T).lanes[0].d, day) === '24 that day, then 28', 'taken off today: the pressure of today was measured while it was listed'); check(pressures({ ...d, until: '2025-02-01' }, day) === '24 that day, not measured again while it was listed', 'later pressures are not denied'); }
{ const d = drop('timolol', '2025-01-10', null, { lines: [row('2025-01-10', '2025-09-10', { sig: 'once a day', why: 'asthma attack' }), row('2025-09-10')] }), t = table(eye({ drops: [d] }), null);
  check(t.map((x) => x.what.join('; ')).join(' | ') === 'Off the list: timolol, once a day (asthma attack); On the list: timolol, twice daily | On the list: timolol, once a day', 'what happened inside one bar stands in the table'); }
{ const n = todays({ iop_od: 28 }, { iop_od: '18' }, 'OD', T, 'v'), d = eye({ visits: [visit('2025-12-25', '20')] }); check(arrange(d, 'iop', n, T).points[1].v === '18' && table(d, n)[0].iop === "18 in the note, 28 at the intake", "the doctor's own number of today wins, both are named"); }
{ const d = eye({ visits: [visit('2026-12-10', '20'), visit('2026-12-23', '40')], drops: [drop('timolol', '2026-12-01')] }), n = visit('2026-12-20', '22'), a = arrange(d, 'iop', n, T);      // an open visit, and a newer one that is signed already
  check(a.points.map((p) => p.v).join() === '20,22,40' && a.points.every((p, i) => !i || p.x > a.points[i - 1].x) && pressures(withVisit({ ...drop('timolol', '2026-12-01'), then: [{ on: '2026-12-10', iop: '20' }, { on: '2026-12-23', iop: '40' }] }, n), (x) => x) === 'measured since: 20, 22, 40', 'an older visit that is still open stands in its place'); }
{ const d = drop('timolol', '2026-12-22', null, { before: { on: '2026-09-12', iop: '16', corrected: false } }); check(pressures(withVisit(d, visit('2026-12-20', '31')), (x) => x) === '31 before (2026-12-20), not measured since', 'the open visit is the one before'); }
{ const a = arrange(eye({ visits: [visit('2026-01-01', '20')], targets: [{ on: '2026-01-01', mmhg: 15 }, { on: '2026-05-01', mmhg: null }] }), 'iop', visit(T, '18'), T); check(a.gone === '2026-05-01' && a.top.v === '20', 'a target that was taken away is named so, and the highest pressure'); }
{ const g = (on, name) => ({ on, name, drug: 'triamcinolone (Kenalog)', no_eye: false, days: null }), a = arrange(eye({ given: [g('2025-05-01', 'Intravitreal injection'), g('2026-02-01', 'Sub-Tenon injection')] }), 'iop', null, T); check(a.given.length === 2, 'one drug given in two ways is two lines'); }
{ const v = Array.from({ length: 6 }, (_, i) => visit(`2026-0${i + 1}-01`, '16')), a = arrange(eye({ visits: [...v, visit('2026-12-10', '52')] }), 'iop', visit(T, '18'), T); check(a.points.find((p) => p.v === '52').label && a.points.at(-1).label && a.top.v === '52', 'the highest one has its number, also right beside today');
  const t = table(eye({ drops: [drop('timolol', '2026-01-01', null, { lines: [row('2026-01-01'), row('2026-01-01')] })] }), null); check(t[0].what[0] === 'On the list: timolol, twice daily (2 times)', 'the same line twice is said twice'); }
{ // the reviewer's drawings: no number over another one, none nearer to another point
  for (const [k, vs] of [['iop', [['2026-02-01', '16'], ['2026-04-01', '17'], ['2026-06-01', '33'], ['2026-06-15', '28'], ['2026-12-01', '14']]], ['va', [['2026-01-01', '20/40'], ['2026-06-01', '20/20'], ['2026-06-22', '20/30'], ['2026-12-01', '20/50 -2']]], ['iop', [['2026-06-01', '13'], ['2026-06-02', '11'], ['2026-12-01', '16']]]])
    check(clear(arrange(eye({ visits: vs.map(([on, v]) => visit(on, k === 'iop' ? v : null, { va_cc: k === 'va' ? v : null })) }), k, null, T).points), 'numbers apart: ' + vs.map((x) => x[1]).join(', ')); }
// random charts: every measured value is on the drawing or in the table, everything in its frame
let seed = 7; const r = (k) => { seed = (seed * 48271) % 2147483647; return seed % k; }, dayAt = (k) => new Date(Date.UTC(2020, 0, 1 + k)).toISOString().slice(0, 10);
for (let i = 0; i < 400; i++) {
  const d = eye({ visits: [...new Set(Array.from({ length: r(20) }, () => r(2500)))].sort((a, b) => a - b).map((k) => visit(dayAt(k), r(6) ? String(3 + r(55)) : null, { va_cc: r(3) ? ['20/20', '20/50 -2', 'HM', 'NLP'][r(4)] : null })), drops: Array.from({ length: r(5) }, () => { const k = r(2000); return drop('d' + r(3), dayAt(k), r(2) ? dayAt(k + r(500)) : null); }), given: Array.from({ length: r(6) }, () => shot(dayAt(r(2500)))), targets: r(2) ? [{ on: dayAt(r(1000)), mmhg: 10 + r(15) }] : [] });
  const a = arrange(d, i % 2 ? 'va' : 'iop', null, T), rows = table(d, null), inside = (x) => x >= -1e-9 && x <= 1 + 1e-9;
  if (![...a.points.flatMap((p) => [p.x, p.y]), ...a.lanes.flatMap((l) => [l.x, l.to]), ...a.given.flatMap((g) => g.at.map((t) => t.x)), ...a.steps.flatMap((t) => [t.x, t.to, t.y]), ...a.years.map((y) => y.x)].every(inside)) check(false, 'something stands outside the drawing ' + i);
  if (!clear(a.points)) check(false, 'numbers over each other ' + i);
  if (a.lanes.some((l) => l.to < l.x) || rows.some((x, k) => k && x.on >= rows[k - 1].on)) check(false, 'order ' + i);
  if (rows.flatMap((x) => (x.iop ? [x.iop] : [])).length !== d.visits.filter((v) => v.iop).length || a.points.length + a.out.length !== d.visits.filter((v) => (i % 2 ? v.va_cc : v.iop)).length) check(false, 'a value was lost ' + i);
}
check(true, '400 random charts: nothing lost, nothing outside'); console.log(`ok: ${n} checks`);
