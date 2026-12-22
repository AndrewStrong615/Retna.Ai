// Unit checks of what stands in the read box of a scan (lib/encounter/scans.ts), no browser, no server:
//   node e2e/scans_unit.mjs        (Node 22.18+ strips the TypeScript types by itself)
import { offer, inOrder, lastTime, quick } from '../lib/encounter/scans.ts';

let n = 0;
const check = (ok, msg) => { if (!ok) { console.error('FAILED: ' + msg); process.exit(1); } n++; console.log('ok  ' + msg); };
const exam = (text, more = {}) => ({ field: 'macula_os', label: 'Macula', text, drafted: text, held: false, ...more });
const scan = (more = {}) => ({ study_id: 's', kind: 'oct_macula', eye: 'OS', said: [], maybe: [], exam: [exam('trace fluid')], pick: null, ...more });
const said = scan({ said: ['Left eye trace fluid'], pick: 'said' });

check(offer(said).text === 'Left eye trace fluid', 'words said about this scan stand in the box');
check(offer(said, { macula_os: 'trace fluid' }).text === 'Left eye trace fluid', 'also while the note is open and the finding is unchanged');
{ const o = offer(said, { macula_os: 'dry' });
  check(o.text === '' && /was changed after dictating/.test(o.note) && o.chips.length === 2, 'the finding was corrected in the note: nothing is filled in, both wordings are buttons'); }
{ const o = offer(scan({ kind: 'visual_field', said: ['OS full'], pick: 'said', exam: [exam('full', { field: 'visual_fields_os', label: 'Visual fields', held: true })] }), { visual_fields_os: 'nasal step' });
  check(o.text === '', 'a corrected visual field finding holds the dictated field words back too'); }
check(offer(scan({ kind: 'visual_field', exam: [exam('full', { label: 'Visual fields', held: true })] })).chips.length === 0, 'the test at the chair is never offered as the read of the machine test');
{ const o = offer(scan()); check(o.text === '' && o.chips[0].text === 'Macula: trace fluid', 'an exam finding is only a button: the exam may be flat where the scan shows fluid'); }
check(offer(scan({ exam: [exam('trace fluid', { held: true })] })).chips.length === 0, 'a finding the review still asks about is not offered');
check(offer(scan({ maybe: ['OCT macula stable'] })).text === '' && offer(scan({ maybe: ['OCT macula stable'] })).chips[0].text === 'OCT macula stable', 'words that could not be placed are a button only');
// the signing window's button "Use my exam findings": what it would choose
{ const q = (w, live) => quick(w, offer(w, live))?.text ?? null, two = [exam('dry'), exam('attached', { field: 'periphery_os', label: 'Periphery' })];
  check(q(said) === null, 'a scan whose words stand there needs no exam finding');
  check(q(scan({ silent: true })) === 'Macula: trace fluid' && q(scan()) === null, 'only the one exam finding of a scan nobody said anything about');
  check(q(scan({ silent: true, eye: 'OU' })) === null, 'a finding of one eye is never the read of a scan of both');
  check(q(scan({ silent: true, exam: two })) === null && q(scan({ silent: true, exam: [two[0], { ...two[1], held: true }] })) === null, 'two findings, or a second one still in question: a press of its own');
  check(q(scan({ silent: true, exam: [exam('trace fluid', { held: true })] })) === null && q(scan({ silent: true, exam: [exam(null, { drafted: null })] })) === null, 'a finding in question, or none: nothing');
  check(q(scan({ silent: true, maybe: ['OCT macula stable'] })) === null && q(said, { macula_os: 'dry' }) === null, 'unsure words, or words corrected since: nothing'); }
check(/^You said/.test(offer(said).from) && /visit's physician said/.test(offer(said, undefined, false).from), "covering for someone: the words are called theirs, not yours");
check(inOrder([{ kind: 'oct_macula', eye: 'OD' }, { kind: 'fundus_photo', eye: 'OS' }, { kind: 'oct_macula', eye: 'OS' }], ['OS']).map((x) => x.kind + x.eye).join() === 'oct_maculaOS,fundus_photoOS,oct_maculaOD', 'the treated eye first, the OCT of the macula before the photo');
// the picture beside today's: the last one of the same eye, never one that may be the other eye
{ const pic = (laterality) => ({ status: 'stored', laterality }), st = (study_id, date, eyes, more = {}) => ({ study_id, kind: 'oct_macula', encounter_id: null, study_at: date && date + 'T10:00:00Z', study_local: null, created_at: '2026-12-22T09:00:00Z', instances: eyes.map(pic), ...more });
  const today = st('t', '2026-12-22', ['OS'], { encounter_id: 'e' }), last = (all, eye = 'OS', t = today) => { const x = lastTime([t, ...all], t, eye, '2026-12-22'); return x && x.s.study_id + x.imgs.map((i) => i.laterality); };
  check(last([st('a', '2026-03-01', ['OS']), st('b', '2026-06-01', ['OS']), st('c', '2026-09-01', ['OD'])]) === 'bOS', 'the last one of the same eye');
  check(last([st('a', '2026-03-01', ['OD', 'OS'])]) === 'aOS' && last([st('a', '2026-03-01', ['OU'])]) === 'aOU', 'an earlier study of both eyes counts: its picture of this eye, or one picture that shows both');
  check(last([st('a', '2026-03-01', ['OD']), st('b', '2026-03-01', ['OS'])], 'OU') === 'aOD,OS', 'today both eyes in one, last time one study for each eye');
  check(last([st('a', '2026-06-01', ['OS']), st('b', null, ['OS'])]) === 'aOS' && last([st('b', null, ['OS'], { created_at: '2026-12-20T09:00:00Z' })]) === 'bOS', 'a scan without a date never stands before a dated one');
  check(last([st('a', '2026-06-01', ['OS'])], 'OS', { ...today, study_at: '2020-01-01T10:00:00Z' }) === 'aOS', "a wrong clock on today's camera does not hide the last scan");
  check(last([st('a', '2026-06-01', ['NA'])], 'NA') === null, 'the eye is not recorded: nothing stands beside it'); }
console.log(`\n${n} checks passed`);
