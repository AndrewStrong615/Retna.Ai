// Unit checks of the physician's "Overdue with the staff" rows (lib/late.ts), no browser, no server:
//   node e2e/late_unit.mjs        (Node 22.18+ strips the TypeScript types by itself)
import { byPatient, sameWords } from '../lib/late.ts';

const check = (ok, msg) => { if (!ok) { console.error('FAILED: ' + msg); process.exit(1); } console.log('ok  ' + msg); };
const recall = (patient_id, due_on, title = 'Return visit not booked: wet AMD') => ({ recall_id: patient_id + due_on, patient_id, kind: 'recall', title, eye: null, role: 'frontdesk', urgent: false, due_on, detail: '214' });
const rows = [recall('a', '2026-07-08'), recall('b', '2026-08-01'), recall('a', '2026-08-19'), { ...recall('a', null, 'Visual field at next visit'), kind: 'order' }];
const people = byPatient(rows);
check(people.length === 2 && people[0].length === 3, 'one row per patient, in the order the list came');
const said = sameWords(people[0]);
check(said.length === 2 && said[0].map((t) => t.due_on).join() === '2026-07-08,2026-08-19', 'the same words once, with every date');
check(sameWords([rows[0], { ...rows[0], urgent: true }]).length === 2, 'an urgent one is never folded into one that is not');
check(people.flatMap(sameWords).flat().length === rows.length, 'nothing is dropped');
