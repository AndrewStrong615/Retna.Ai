// Today's exam beside the last one, without a browser (lib/encounter/examBeside.ts): every box that differs is found, and "the same words" is said of the same words only.
//   node --experimental-transform-types e2e/exam_beside_unit.mjs
import { readFileSync } from 'node:fs';
import { besideLine, compare, differLine, joined, notCompared, ofLastExam, oneDay, plain, takenOver, BOXES } from '../lib/encounter/examBeside.ts';
import { heard } from '../lib/assistant/press.ts';
import { asksIn, freely, questions } from '../lib/assistant/ask.ts';

let n = 0;
const check = (ok, msg) => { if (!ok) { console.error('FAILED: ' + msg); process.exit(1); } n++; };
const eq = (a, b, msg) => check(JSON.stringify(a) === JSON.stringify(b), `${msg}: ${JSON.stringify(a)} instead of ${JSON.stringify(b)}`);
const keys = (rows) => rows.map((r) => r.key), day = (d) => d;
const last = (findings, more = {}) => ofLastExam({ on: '2026-11-08', findings, since: {}, amended: [], ...more });

// ---- the patient of the audit
{ const then = last({ macula_od: 'dry', macula_os: 'drusen', lens_od: '2+ nuclear sclerosis', lens_os: 'PCIOL centered', cornea_od: 'clear', cornea_os: 'clear', periphery_od: 'flat' });
  const b = compare(then, { macula_od: 'trace subretinal fluid', macula_os: 'Drusen.', lens_od: '2+ nuclear sclerosis', lens_os: 'pseudophakic', cornea_od: 'Clear', cornea_os: 'clear', optic_nerve_od: '0.7' }, {});
  eq(keys(b.differ), ['lens_os', 'macula_od'], 'other words'); eq(keys(b.same), ['cornea_od', 'cornea_os', 'lens_od', 'macula_os'], 'the same words'); eq(keys(b.before), ['periphery_od'], 'only then'); eq(keys(b.today), ['optic_nerve_od'], 'only today');
  eq(differLine(then, b, day), '2 findings read differently than on 2026-11-08', 'the closed line'); eq(differLine(last({ macula_od: 'dry' }), compare(last({ macula_od: 'dry' }), { macula_od: 'wet' }, {}), day), '1 finding reads differently than on 2026-11-08', 'one');
  const fixed = last({ macula_od: 'dry' }, { amended: ['Macula was OS.', 'Visit of 2026-07-30: it was the lens'] }); eq(fixed.amended, [{ on: '2026-11-08', text: 'Macula was OS.' }, { on: '2026-07-30', text: 'it was the lens' }], 'whose correction');
  eq(differLine(fixed, compare(fixed, { macula_od: 'wet' }, {}), day), '1 finding reads differently than on 2026-11-08, in a note that was corrected later', 'a corrected note is named'); }
// ---- spelling only
for (const [a, b] of [['Clear.', 'clear'], ['  deep  and quiet ', 'Deep and quiet;'], ['1+ cell', '1+  cell.']]) check(plain(a) === plain(b), `the same words: ${a} / ${b}`);
for (const [a, b] of [['1+ cell', '1- cell'], ['1+', '1'], ['trace', 'trace+'], ['0.6', '0.65'], ['PCIOL', 'pseudophakic'], ['no fluid', 'fluid'], ['flat', 'flat?'], ['clear', 'clear, dry'], ['-', '+']]) check(plain(a) !== plain(b), `not the same: ${a} / ${b}`);
// ---- the technician's words of today
{ const then = last({ pupils_od: 'PERRL', pupils_os: 'PERRL', eom: 'full' });
  let b = compare(then, { pupils_od: null }, { pupils_od: 'PERRL', pupils_os: 'trace APD', eom: 'Full' }); eq([keys(b.same), keys(b.differ)], [['pupils_od', 'eom'], ['pupils_os']], 'the technician wrote them');
  b = compare(then, { pupils_od: 'PERRL' }, { pupils_od: 'trace APD' }); eq(compare(then, {}, { eom: 'full' }).same[0].now, { text: 'full', alone: true }, 'words of the technician alone are named as such'); eq([b.same, b.differ[0].now], [[], { text: 'PERRL', tech: 'trace APD' }], 'two words of today are never "the same"'); }
// ---- taken over
{ const exam = { on: '2026-11-08', findings: { lids_od: 'normal', lids_os: 'normal; dry' }, since: { lids_od: '2026-07-30' }, amended: [] }, note = { lids_od: 'normal', lids_os: 'normal', cornea_od: 'clear' };
  const taken = takenOver({ unchanged: { lids_od: '2026-07-30', lids_os: '2026-11-08', cornea_od: '2026-11-08', iris_od: '2026-11-08' } }, exam, note); eq(taken, { lids_od: '2026-07-30', lids_os: '2026-11-08' }, 'only what still stands there as it came');
  const b = compare(ofLastExam(exam), note, {}, taken); eq(b.same, [{ key: 'lids_od', label: 'Lids', eye: 'OD', was: { text: 'normal', on: '2026-11-08', since: '2026-07-30' }, now: { text: 'normal', since: '2026-07-30' } }], 'both sides say the day'); }
eq(joined(compare(last({ lids_od: 'normal', lids_os: 'normal', iris_od: 'flat', iris_os: 'round' }), {}, {}).before).map((r) => [r.label, r.eye]), [['Lids', 'OU'], ['Iris', 'OD'], ['Iris', 'OS']], 'both eyes in one entry only where they are equal');
eq(joined(compare(last({ lids_od: 'a', lids_os: 'a' }, { since: { lids_od: '2026-01-01' } }), {}, {}).before).length, 2, 'not with two days');
// ---- when nothing is compared
const enc = { encounter_id: 'e', findings: {}, context: {} };
eq(notCompared(enc, { lids_od: 'x' }), null, 'an open visit with a note'); check(/no note/.test(notCompared(enc, null)), 'no note yet'); check(/No visit is open/.test(notCompared({ ...enc, encounter_id: null }, null)), 'outside a visit');
for (const c of [{ mixed_up: true }, { other_charts: [1] }, { newer_visit: true }]) check(/not laid beside/.test(notCompared({ ...enc, context: c }, {}) ?? ''), `a doubtful chart: ${Object.keys(c)}`);
{ const nerve = { on: '2026-11-08', parts: ['optic_nerve'], eyes: [], amended: [], fields: { optic_nerve_od: { text: '0.6', on: '2025-03-27', since: null } } };
  eq(oneDay(nerve), '2025-03-27', 'its own day'); eq(besideLine(nerve, null, day), 'On the screen: today’s words beside those of 2025-03-27.', 'the line'); eq(keys(compare(nerve, { optic_nerve_od: '0.7', macula_od: 'dry' }, {}).differ), ['optic_nerve_od'], 'only what was asked for');
  eq(compare({ ...nerve, eyes: ['OS'] }, { optic_nerve_od: '0.7' }, {}).differ, [], 'and only that eye'); eq(besideLine({ ...nerve, fields: {} }, null, day), 'On the screen: no signed visit here describes that part of the exam.', 'nothing on file');
  eq(besideLine({ ...last({}), eyes: ['OS'] }, null, day), 'On the screen: the exam of 2026-11-08 describes nothing of the left eye.', 'an older one may');
  eq(besideLine(last({ lids_od: 'x' }), null, day), 'On the screen: today’s exam beside the one of 2026-11-08.', 'the whole exam'); }

// ---- random pairs of exams against a second count: from the words up, not box by box
{ let seed = +(process.env.SEED ?? 7); const rnd = () => (seed = (seed * 48271) % 2147483647) / 2147483647, pick = (a) => a[Math.floor(rnd() * a.length)];
  const words = [null, '', '  ', 'clear', 'Clear.', 'clear ', '1+ cell', '1- cell', '1+  Cell', 'dry', 'trace fluid', 'PCIOL', 'pseudophakic', '0.6', '0.65'], same = (a, b) => a.trim().toLowerCase().split(/\s+/).join(' ').replace(/\.$/, '') === b.trim().toLowerCase().split(/\s+/).join(' ').replace(/\.$/, '');
  const all = ['lids', 'conjunctiva', 'cornea', 'anterior_chamber', 'iris', 'lens', 'vitreous', 'macula', 'optic_nerve', 'vessels', 'periphery', 'pupils', 'visual_fields'].flatMap((k) => [`${k}_od`, `${k}_os`]).concat('eom');
  eq([...BOXES.map((b) => b.key)].sort(), [...all].sort(), 'every box of the exam');
  const exam = () => Object.fromEntries(all.filter(() => rnd() < 0.7).map((k) => [k, pick(words)])), has = (x, k) => !!x[k]?.trim();
  for (let i = 0; i < 3000; i++) {
    const was = Object.fromEntries(Object.entries(exam()).filter(([, t]) => t?.trim())), note = exam(), tech = rnd() < 0.5 ? {} : { pupils_od: pick(words), pupils_os: pick(words), eom: pick(words), visual_fields_od: pick(words) };
    const b = compare(last(was), { ...note, refraction_od: '-1.00', iop_od: '14' }, tech), got = {}; for (const [k, rows] of Object.entries(b)) for (const r of rows) { check(!got[r.key], 'each box once'); got[r.key] = k; }
    for (const k of all) {
      const today = [note, tech].filter((x) => has(x, k)).map((x) => x[k]), want = !has(was, k) ? (today.length ? 'today' : undefined) : !today.length ? 'before' : today.every((t) => same(t, was[k])) ? 'same' : 'differ';
      check(got[k] === want, `${k}: ${got[k]} instead of ${want}: ${JSON.stringify([was[k], note[k], tech[k]])}`); }
    check(!!differLine(last(was), b, day) === all.some((k) => got[k] === 'differ'), 'the line stands only when words differ'); } }
// ---- the 38 whole visits, back with the same exam: no line
{ const visits = JSON.parse(readFileSync(new URL('../../backend/tests/whole_visits.json', import.meta.url)));
  for (const v of visits) { const f = Object.fromEntries(Object.entries(v.exam).flatMap(([k, [t]]) => /_o[ds]$|^eom$/.test(k) ? [[k, t]] : [[`${k}_od`, t], [`${k}_os`, t]]));
    const b = compare(last(f), f, {}); eq([differLine(last(f), b, day), b.before.length, b.today.length], [null, 0, 0], v.name); check(b.same.length > 0 || !Object.keys(f).some((k) => BOXES.some((x) => x.key === k)), `${v.name}: compared`); }
  check(visits.length === 38, 'all of them'); }
// ---- the wordings (backend/tests/exam_beside_wordings.json, read by the server's tests too)
{ const W = JSON.parse(readFileSync(new URL('../../backend/tests/exam_beside_wordings.json', import.meta.url))), own = [...W.whole, ...Object.values(W.parts).flat(), ...Object.values(W.groups).flat(), ...Object.values(W.eyes).flat(), ...Object.values(W.eye_itself).flat(), ...W.mine];
  for (const q of own) for (const live of [true, false]) { const h = heard(q, live); eq([h.asks.map((a) => [a.what, W.whole.includes(q) && a.ask === 'compare the exam with last time' ? null : a.ask ?? null]), h.rest], [[['free', null]], ''], `asked in its own words: ${q}`); }
  for (const q of W.visit) eq(heard(q, false).asks.map((a) => a.what), ['free'], `asked by a press: ${q}`);
  for (const q of W.taken) { const f = questions(q)[0] ?? freely(q); check(f?.what === 'free' && q.slice(0, f.start).trim() === (q.startsWith('Lens') ? 'Lens clear both eyes.' : ''), `taken out of the dictation: ${q}`); }
  for (const q of W.dictated) eq([questions(q).length, freely(q), asksIn(q).length], [0, null, 0], `stays in the text: ${q}`); }
console.log(`exam beside: ${n} checks`);
