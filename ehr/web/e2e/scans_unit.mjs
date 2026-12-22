// Unit checks of what stands in the read box of a scan (lib/encounter/scans.ts), no browser, no server:
//   node e2e/scans_unit.mjs        (Node 22.18+ strips the TypeScript types by itself)
import { offer, inOrder } from '../lib/encounter/scans.ts';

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
check(offer(scan({ pick: 'exam' })).text === 'Macula: trace fluid', 'a scan only said to be done: the finding of the same part and eye');
check(offer(scan({ pick: 'exam' }), { macula_os: '' }).text === '', 'the finding was emptied: so is the box');
check(offer(scan({ pick: 'exam', exam: [exam('trace fluid', { held: true })] })).text === '', 'a finding the review still asks about is not filled in');
check(offer(scan({ maybe: ['OCT macula stable'] })).text === '' && offer(scan({ maybe: ['OCT macula stable'] })).chips[0].text === 'OCT macula stable', 'words that could not be placed are a button only');
check(/^You said/.test(offer(said).from) && /visit's physician said/.test(offer(said, undefined, false).from), "covering for someone: the words are called theirs, not yours");
check(inOrder([{ kind: 'oct_macula', eye: 'OD' }, { kind: 'fundus_photo', eye: 'OS' }, { kind: 'oct_macula', eye: 'OS' }], ['OS']).map((x) => x.kind + x.eye).join() === 'oct_maculaOS,fundus_photoOS,oct_maculaOD', 'the treated eye first, the OCT of the macula before the photo');
console.log(`\n${n} checks passed`);
