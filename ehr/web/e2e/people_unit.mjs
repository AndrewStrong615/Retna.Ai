// Unit checks of how a search becomes the start of a new patient's form (lib/people.ts), no browser, no server:
//   node --experimental-transform-types e2e/people_unit.mjs
import { startForm } from '../lib/people.ts';

let n = 0;
const is = (typed, first, last, dob = '', phone = '') => {
  const f = startForm(typed), got = [f.first_name, f.last_name, f.dob, f.phone].join('|'), want = [first, last, dob, phone].join('|');
  if (got !== want) { console.error(`FAILED: "${typed}" -> ${got}, wanted ${want}`); process.exit(1); }
  n++;
};
is('grace okafor', 'Grace', 'Okafor'); is('Okafor, Grace Ann', 'Grace Ann', 'Okafor'); is('Okafor', '', 'Okafor'); is('Mrs. Okafor', '', 'Okafor'); is('王小明', '', '王小明');
is('Robert Tabbert Jr.', 'Robert', 'Tabbert Jr.'); is('Tabbert, Robert Jr.', 'Robert', 'Tabbert Jr.'); is('Robert Tabbert, Jr.', 'Robert', 'Tabbert Jr.'); is('Tabbert Jr., Robert', 'Robert', 'Tabbert Jr.'); is('Tabbert Jr', '', 'Tabbert Jr');
is('Max Born', 'Max', 'Born'); is('Born, Max 1/22/1960', 'Max', 'Born', '1960-01-22'); is('Smith, Ivan', 'Ivan', 'Smith'); is('May Okafor', 'May', 'Okafor'); is('Mary June', 'Mary', 'June');
for (const day of ['1/22/1960', '01-22-1960', '1960-01-22', '1960/1/22', '22/1/1960', '01221960', '1 22 1960', '1/22/60', 'Jan 22 1960', 'January 22nd, 1960', '22 Jan 1960', 'born 1/22/1960', 'DOB: 1/22/1960', 'born Jan 22, 1960'])
  is(`Grace Okafor ${day}`, 'Grace', 'Okafor', '1960-01-22');
is('Grace Okafor 214-555-0112 ext 12', 'Grace', 'Okafor', '', '214-555-0112'); is('469 555 1960', '', '', '', '469 555 1960'); is('(214) 55 1960', '', '', '', '(214) 55 1960');
is('Grace Okafor 1/22/12', 'Grace', 'Okafor'); is('Grace Okafor 2/30/1960', 'Grace', 'Okafor');   // 1912 or 2012, and a day that does not exist: left to be typed
console.log(`PASS people_unit (${n} checks)`);
