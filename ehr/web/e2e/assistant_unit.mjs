// The assistant beside the doctor without a browser: what counts as a question, what is answered (and what is only shown), and how its own voice is told from
// the doctor's. node --experimental-transform-types e2e/assistant_unit.mjs
import { readFileSync } from 'node:fs';
import { acuity, agoClips, answer, dateClips, heardSoFar } from '../lib/assistant/answer.ts';
import { endsAsking, eyeAlone, hangs, passed, questions, read, unclear, valueFirst, without } from '../lib/assistant/ask.ts';
import { judge, norm, own } from '../lib/assistant/own.ts';
import { scansFor } from '../lib/assistant/records.ts';
const CLIPS = JSON.parse(readFileSync(new URL('../lib/assistant/clips.json', import.meta.url)));
let n = 0, bad = 0; const eq = (a, b, msg) => { n++; if (JSON.stringify(a) !== JSON.stringify(b)) { bad++; console.error(`FAILED ${msg}: ${JSON.stringify(a)} instead of ${JSON.stringify(b)}`); } };

// ---- a question
const asks = (t, what, eye = null) => { const q = questions(t); eq(q.map((x) => [x.what, x.eye]), [[what, eye]], t); };
for (const [t, w, e] of [
  ['Chart, last pressure right eye?', 'pressure', 'OD'], ['Chart last pressure, right eye.', 'pressure', 'OD'], ['Char, what was the last pressure in the right eye?', 'pressure', 'OD'], ['Charred, last pressure, rate I.', 'pressure', 'OD'],
  ['Hey chart, last IOP OS?', 'pressure', 'OS'], ['Chart, pressures?', 'pressure'], ['Chart. Last pressure. Right eye.', 'pressure', 'OD'], ['chart, what is the eye pressure in both eyes', 'pressure', 'OU'],
  ['Chart, highest pressure left eye?', 'highest', 'OS'], ['Chart, what was the highest pressure?', 'highest'], ['Chart, Tmax?', 'highest'], ['Chart, target pressure?', 'target'], ["Chart, what's the target pressure right eye?", 'target', 'OD'], ['Chart, last vision?', 'vision'],
  ['Chart, visual acuity left eye?', 'vision', 'OS'], ['Chart, last injection left eye?', 'injection', 'OS'], ['Chart, when was the last injection in the left eye?', 'injection', 'OS'], ['Chart, corneal thickness?', 'thickness'], ['Chart, pachymetry right eye?', 'thickness', 'OD'],
  ['Chart, any allergies?', 'allergies'], ['Chart, what is the patient allergic to?', 'allergies'], ['Chart, medications?', 'medicines'], ['Chart, show me the medication list.', 'medicines'], ['Chart, what drops?', null],
  ['Chart, what is missing?', 'missing'], ["Chart, what's still missing?", 'missing'], ['Chart, what is left?', 'missing'], ['Chart, repeat.', 'repeat'], ['Chart, say that again.', 'repeat'], ['Chart, close.', 'close'], ['Chart, close it.', 'close'],
  ['Chart, open the last OCT, left eye.', 'oct', 'OS'], ['Chart, show me the last OCT of the right eye.', 'oct', 'OD'], ['Chart, pull up the last visual field.', 'field'], ['Chart, open the fundus photo right eye.', 'photo', 'OD'], ['Chart, open the last visit.', 'visit'],
  ['Chart, show me the last note.', 'visit'], ['Chart, what was the last plan?', 'visit'], ['Chart, show the last exam.', 'exam'], ['Chart, show treatments.', 'treatments'], ['Chart, open the outside report.', 'report'],
  ['Chart, last pressure? Right eye.', 'pressure', 'OD'], ['Chart, last pressure. Both eyes.', 'pressure', 'OU'], ['Lens clear both eyes. Chart, last pressure right eye?', 'pressure', 'OD'], ['lens clear both eyes, chart, last pressure right eye?', 'pressure', 'OD'],
]) if (w) asks(t, w, e ?? null);
// what is said to a colleague, dictated or not understood is no question, and stays word for word
for (const t of ['Chart reviewed.', 'Chart, pressure 18 right eye.', 'Chart shows a pressure of 22.', 'Charts were reviewed with the patient.', 'I looked at the chart, last pressure right eye was 18.', 'Chart, last pressure right eye. 18.', 'Chart, last pressure right eye, 18.',
  'Chart, last pressure right eye was fine.', 'The eye chart, right eye 20/40.', 'Eye chart. 20/40 right eye.', 'Chart, right eye left eye pressure?', 'Chart, stop timolol.', 'Chart, stop the injection.', 'Chart, allergies to sulfa.', 'Chart, allergic to penicillin.', 'Chart, medications: timolol.', 'Chart, injection given today left eye.',
  'Chart, vision worse left eye.', 'Chart, no allergies.', 'Chart, exam normal.', 'Chart, retina right eye?', 'Chart.', 'Pressure right eye?', 'Chart, plan surgery.', 'Chart, last visit in March.', 'Chart, close the punctum.', 'Chart, close follow up.', 'Chart, repeat the visual field.', 'Chart, repeat OCT left eye.', 'Chart, field loss left eye.',
  'Uncharted, last pressure?', 'Chart, left eye.', 'Chart, open angle glaucoma.', 'Chart, open globe.', 'Chart, treatment stopped.', 'Chart, last injection left eye, Avastin.', 'Chart, pictures taken today.',
  // a review of 2026-12-25: words said behind it, a heading, a list of papers, "right" and "left" that are no eyes
  'Right eye. Lids normal. Chart, last pressure? Left eye. Cornea ulcer.', 'Chart, last pressure? Left eye. Cornea ulcer.', 'Chart, last pressure. Right eye 18, left eye 20.', 'Chart, last pressure right eye. High teens.', 'Chart, last pressure right eye. It was 18.', 'Chart, last vision right eye. HM.',
  'Reviewed: chart, allergies. Sulfa. Penicillin.', 'Chart, current medications. Latanoprost at bedtime both eyes.', 'Chart, OCT right eye. Fluid.', 'Chart, visual field left eye. Superior defect.', 'Chart, injection left eye. Done without complication.', 'Chart, assessment. Cataract both eyes.', 'Chart, plan. Return in 6 months.',
  'Reviewed old records, chart, medications.', 'Reviewed old records, chart, images.', 'Reviewed old records, chart, last visit.', 'Old records requested, chart missing.', 'Chart open.', 'Lid burn right eye, charred left.', 'A/C deep, chart, quiet.', 'Chart, last pressure right eye? Sorry, left eye.', 'Chart, last pressure right eye? Left eye?',
  'Chart, last pressure O.D. O.S.?', 'Chart, is that the right OCT?', 'Chart, are there injections left?', 'Chart, any drops left?'])
  { eq(questions(t).length, 0, 'no question: ' + t); }
{ const t = 'Cornea clear OD. Chart, last pressure right eye?', q = questions(t); eq(without(t, q), 'Cornea clear OD.', 'the question is taken out, nothing else'); }
eq(endsAsking('Cornea clear OD. Chart, last pressure right eye? Lens 2+ NS OD.'), false, 'words follow'); eq(passed('Cornea clear OD. Chart, last pressure right eye? Lens 2+ NS OD.')?.words, 'Chart, last pressure right eye?', 'and it can still be answered by a press'); eq(passed('Lens clear. Chart, last pressure right eye?'), null, 'a question');
eq(without('Cornea clear OD, chart, last pressure right eye?', questions('Cornea clear OD, chart, last pressure right eye?')), 'Cornea clear OD', 'no comma is left behind');
eq(without('Chart, last vision? Chart, last pressure?', questions('Chart, last vision? Chart, last pressure?')), '', 'two questions');
eq(endsAsking('Lens clear. Chart, last pressure right eye?'), true, 'ends with a question');
eq(unclear('Lens clear. Chart, what is the meaning of this?'), 'Chart, what is the meaning of this?', 'not understood is told');
eq(unclear('Chart, last pressure right eye?'), null, 'understood'); eq(unclear('Chart reviewed. Lens clear.'), null, 'no question at all');
eq(read(''), null, 'nothing');
for (const t of ['Chart, is she allergic to sulfa?', 'Chart, any drops left?', 'Chart, blood pressure?', 'Lens clear. Chart, how is she?']) eq(!!unclear(t), true, 'told: ' + t);
{ const h = (before, t) => hangs(before, t, questions(t)[0]); for (const b of ["I reviewed the patient's", 'Reviewed the outside.', 'She brought her old', 'I looked at the']) eq(h(b, 'chart, medications.'), true, 'a sentence that goes on: ' + b); for (const b of ['', 'Lens clear both eyes.', 'Lens clear both eyes', 'Vessels normal [words missing 10:11:12]']) eq(h(b, 'chart, medications.'), false, 'none: ' + b); eq(h('I reviewed the', 'Lens clear. Chart, medications?'), false, 'a sentence of its own'); }
for (const t of ['18 today.', '18.', 'Right eye 18, left eye 20.', 'High teens.', 'Around 18.', 'It was 18.', 'Today 18', 'Left eye 20.', 'HM.', '20/40 with correction.', '18 on November 3rd.', 'Eighteen.', 'It is 18 in the right eye.', 'Count fingers.']) eq(valueFirst(t), true, 'a value: ' + t);
for (const t of ['2+ cell left eye.', '3 plus nuclear sclerosis.', 'Cornea clear.', 'Right eye. Cornea clear.', 'Return in 6 months.', '1 week follow up.', 'Right eye cornea clear 18.', '4 clock hours of synechiae.', 'Today she sees better.']) eq(valueFirst(t), false, 'no bare value: ' + t);
eq(eyeAlone('Left eye.'), 'Left eye.', 'an eye alone'); eq(eyeAlone('OD'), 'OD', 'an eye alone'); eq(eyeAlone('Left eye cornea clear.'), null, 'a finding'); eq(eyeAlone('Left.'), null, 'no eye');

// ---- an answer
const say = (a) => a.say.map((c) => { if (!CLIPS[c]) { bad++; console.error('no such clip: ' + c); return '??'; } return CLIPS[c].text; }).join(' ');
const visit = (day, f, amended = false) => ({ encounter_id: day, date_of_service: day, amended, ...f });
const base = (o = {}, ctx = {}) => ({ encounter_id: 'now', date_of_service: '2026-12-22', findings: {}, ...o, context: { trend: [visit('2026-11-03', { iop_od: 18, iop_os: 16, va_cc_od: '20/25 -2', va_sc_os: 'CF 3 FT' }), visit('2025-06-21', { iop_od: 20, iop_os: 21 })], treatments: [], allergies: [], medications: [], previous: [], asked: {}, pressure: null, ...ctx } });
const all = { assessment: true, plan: true, back: true }, ask = (what, eye, enc, heard = all) => answer({ what, eye }, enc, heard, (d) => d);
const said = (what, eye, enc, want, msg, heard) => eq(say(ask(what, eye, enc, heard)), want, msg);
said('pressure', 'OD', base(), 'Pressure. Right eye. eighteen on November third', 'the last signed one, with eye and date');
said('pressure', null, base({ findings: { iop_od: 17, iop_os: 15 } }), 'Pressure. Right eye. seventeen today. eighteen on November third Left eye. fifteen today. sixteen on November third', 'no eye said: both, each by its name');
said('pressure', 'OD', base({}, { trend: [visit('2025-06-21', { iop_od: 20 })] }), 'Pressure. Right eye. twenty on June twenty-first twenty twenty-five', 'another year is said');
said('pressure', 'OD', base({}, { trend: [visit('2026-11-03', { iop_od: 18 }, true)] }), 'Pressure. Right eye. Please look at the screen.', 'a corrected note is not read out');
said('pressure', 'OD', base({ findings: { iop_od: 17 } }, { trend: [visit('2026-11-03', { iop_od: 18 }, true)] }), 'Pressure. Right eye. Please look at the screen.', 'nor half of it');
said('pressure', 'OD', base({}, { trend: [] }), 'Pressure. Right eye. Nothing on file.', 'nothing');
said('pressure', 'OD', base({ findings: { iop_od: 17.5 } }, { trend: [] }), 'Pressure. Right eye. Please look at the screen.', 'a decimal');
said('pressure', 'OD', base({ findings: { iop_od: 17 } }), 'Pressure. Right eye. Please look at the screen.', "today's note says something else than the technician", { ...all, noted: { iop_od: 27 } });
said('pressure', 'OD', base({}, { mixed_up: { task_id: 1 } }), 'Please look at the screen.', 'a chart two people shared');
said('pressure', 'OD', base({}, { newer_visit: '2026-12-23' }), 'Please look at the screen.', 'an older visit');
said('vision', 'OD', base(), 'Vision. Right eye. twenty twenty-five minus two with correction on November third', 'letters missed, and how it was measured');
said('vision', 'OS', base(), 'Vision. Left eye. Please look at the screen.', 'counting fingers is not said in front of the patient');
const goal = (o = {}) => ({ OD: { target: { mmhg: 16, on: '2026-05-02', by: 'x' }, highest: { mmhg: 31, on: '2024-02-10', amended: false } }, OS: { target: null, highest: { mmhg: 24, on: '2024-02-10', amended: true } }, words: [], tests: [], ...o });
said('target', 'OD', base({}, { pressure: goal() }), 'Target. Right eye. sixteen on May second', 'target'); said('target', 'OS', base({}, { pressure: goal() }), 'Target. Left eye. Nothing on file.', 'no target');
said('target', 'OD', base({}, { pressure: goal({ words: [{ said: 'Target now 12.', on: '2026-11-03' }] }) }), 'Target. Right eye. Please look at the screen.', 'newer words about the target');
said('target', 'OD', base(), 'Nothing on file.', 'no glaucoma'); said('target', 'OS', base({}, { pressure: goal({ words: [{ said: 'Target 14 OS.', on: '2026-11-03' }] }) }), 'Target. Left eye. Please look at the screen.', 'a target only in the words of a note');
said('highest', 'OD', base(), 'Please look at the screen.', 'no glaucoma: only the visits on the page are known'); eq(ask('highest', 'OD', base({ findings: { iop_od: 34 } }, { trend: [visit('2025-01-01', { iop_od: 38 })] })).lines[0], 'Right eye: 38 on 2025-01-01', 'and shown');
said('highest', 'OD', base({ findings: { iop_od: 14 } }, { pressure: goal() }), 'Highest. Right eye. Please look at the screen.', "a higher one in today's note", { ...all, noted: { iop_od: 44 } });
said('pressure', 'OD', base({}, { trend: Array.from({ length: 8 }, (_, i) => visit(`2026-0${i + 1}-01`, { va_cc_od: '20/20' })) }), 'Pressure. Right eye. Please look at the screen.', 'not at the last 8 visits: there may be an older one');
said('pressure', 'OD', base({}, { trend: [visit('2005-06-21', { iop_od: 20 })] }), 'Pressure. Right eye. Please look at the screen.', '2005 is not said'); said('pressure', 'OD', base({}, { other_charts: [{ patient_id: 'x' }] }), 'Please look at the screen.', 'a second chart');
 said('highest', 'OD', base({}, { pressure: goal() }), 'Highest. Right eye. thirty-one on February tenth twenty twenty-four', 'highest');
said('highest', 'OD', base({ findings: { iop_od: 34 } }, { pressure: goal() }), 'Highest. Right eye. thirty-four today.', 'today is higher'); said('highest', 'OS', base({}, { pressure: goal() }), 'Highest. Left eye. Please look at the screen.', 'highest from a corrected note');
const shot = (eye, on, drug, o = {}) => ({ treatment_id: eye + on + drug, code: '67028', name: 'Intravitreal injection', eye, drug, done_on: on, encounter_id: on, ...o });
said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-11-10', 'aflibercept 2 mg (Eylea)'), shot('OS', '2026-10-01', 'bevacizumab (Avastin)')] }), 'Last injection. Left eye. Eylea. November tenth six weeks ago.', 'the last one of that eye');
said('injection', 'OD', base({}, { treatments: [shot('OS', '2026-11-10', 'faricimab (Vabysmo)')] }), 'Last injection. Right eye. Nothing on file.', 'the other eye had one');
said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-11-10', 'aflibercept-abzv')] }), 'Last injection. Left eye. Please look at the screen.', 'a drug the voice does not know');
said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-11-10', null)] }), 'Last injection. Left eye. Please look at the screen.', 'no drug recorded');
said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-11-10', 'aflibercept 8 mg (Eylea HD)')] }), 'Last injection. Left eye. Eylea, H D. November tenth six weeks ago.', 'another strength is another drug');
said('injection', 'OD', base({}, { treatments: [shot('OD', '2026-11-10', 'faricimab'), shot('NA', '2026-12-01', 'faricimab')] }), 'Last injection. Right eye. Please look at the screen.', 'a later one whose eye nobody recorded');
said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-11-25', 'faricimab')] }), 'Last injection. Left eye. faricimab. November twenty-fifth', '27 days are not three weeks'); eq(ask('injection', 'OS', base({}, { treatments: [shot('OS', '2026-11-25', 'faricimab')] })).lines, ['Left eye: faricimab, 2026-11-25 (3 weeks 6 days before this visit)'], 'to the day on the screen');
said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-11-10', null, { name: 'Avastin OS', code: null })] }), 'Last injection. Left eye. Please look at the screen.', 'typed in under a name of its own'); said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-12-01', null, { name: 'IVT Eylea', code: null }), shot('OS', '2026-11-10', 'faricimab')] }), 'Last injection. Left eye. Please look at the screen.', 'and later than the last known one');
said('allergies', null, base({}, { allergies: [{ substance: 'Sulfa' }] }), 'Please look at the screen.', 'allergies are shown'); said('allergies', null, base(), 'Please look at the screen.', 'an empty list is not "none"');
said('allergies', null, base({}, { asked: { allergies: { known_none: true, asked_on: '2026-12-22' } } }), 'Please look at the screen.', 'asked, and none: shown with its day, never said'); eq(ask('allergies', null, base({}, { asked: { allergies: { known_none: true, asked_on: '2023-12-22' } } })).lines, ['No known allergies, asked 2023-12-22'], 'with its day'); said('allergies', null, base({}, { asked: { allergies: { known_none: true, asked_on: '2026-12-22' } } }), 'Please look at the screen.', 'an allergy was spoken of today', { ...all, allergy: true });
said('thickness', null, base({}, { pressure: goal({ tests: [{ said: 'Pachymetry 520 right, 515 left.', on: '2026-05-02' }] }) }), 'Please look at the screen.', 'thickness is only shown');
said('visit', null, base({}, { previous: [{ date_of_service: '2026-11-03' }] }), 'It is on the screen.', 'last visit'); said('visit', null, base(), 'Nothing on file.', 'no visit');
said('missing', null, base(), 'Not heard yet. Plan. Return visit.', 'what is missing', { assessment: true, plan: false, back: false }); said('missing', null, base(), 'Please look at the screen.', 'never said that all is there');
{ const h = heardSoFar('Lens clear. Assessment: cataract. Plan: observe.'); eq([h.assessment, h.plan, h.back], [true, true, false], 'heard so far'); eq(heardSoFar('Return in 6 months.').back, true, 'return'); }
for (const t of ['Here for glaucoma follow up. No plan to change insurance. Impression tonometry not done.', 'Diagnosis of diabetes in 2010. Artificial tears needed. Insurance plan changed.']) { const h = heardSoFar(t); eq([h.assessment, h.plan, h.back], [false, false, false], 'mentions are no headings: ' + t); }
for (const t of ['RTC 6 months', 'See in six months.', 'Come back in a week.']) eq(heardSoFar(t).back, true, t);
{ const h = heardSoFar('Assessment, cataract. Plan, observe.', { findings: {}, follow_up: '' }); eq([h.assessment, h.plan], [false, false], 'a note with empty boxes'); }
for (const t of ['Patient gets hives from penicillin', 'Anaphylaxis to Keflex last year', 'Cannot take sulfa, rash', 'Reaction to sulfa', "She can't tolerate brimonidine"]) eq(heardSoFar(t).allergy, true, t); eq(heardSoFar('Pupils reactive.').allergy, false, 'pupils');
eq(acuity('20/20'), ['n20', 'n20'], 'acuity'); for (const v of ['HM', 'LP', '20/23', 'CF', '20/40+2', null, '']) eq(acuity(v), null, 'not said: ' + v);
eq(dateClips('2025-01-01', '2026-01-01'), ['m1', 'd1', 'n20', 'n25'], 'year'); eq(agoClips(1), ['n1', 'day_ago'], 'one day'); eq(agoClips(200), [], 'only what is exact');
for (let d = 0; d < 800; d++) for (const c of agoClips(d)) if (!CLIPS[c]) eq(c, 'a clip', 'days ago ' + d);
for (let v = 0; v < 100; v++) if (CLIPS['n' + v]?.text === undefined) eq(v, 'a clip', 'number');

// ---- scans
const st = (id, kind, at, eyes, status = 'stored') => ({ study_id: id, kind, eye: 'OU', study_at: at, study_local: null, created_at: at, instances: eyes.map((e, i) => ({ instance_id: id + i, status, laterality: e })) });
const S = [st('a', 'oct_macula', '2026-01-01T10:00:00Z', ['OD', 'OS']), st('b', 'oct_macula', '2026-06-01T10:00:00Z', ['OD']), st('c', 'oct_macula', '2026-08-01T10:00:00Z', ['OD'], 'withdrawn'), st('d', 'fundus_photo', '2026-08-01T10:00:00Z', ['OS']), st('e', 'oct_nerve', '2026-03-01T10:00:00Z', ['NA'])];
eq(scansFor(S, 'oct', 'OD').map((x) => x.s.study_id + x.eye), ['bOD', 'aOD', 'eNA'], 'newest first, never a withdrawn one or the other eye; one without an eye under its own name'); eq(scansFor(S, 'oct', 'OS').map((x) => x.s.study_id + x.eye), ['aOS', 'eNA'], 'left'); eq(scansFor(S, 'field', null), [], 'none');
eq(scansFor([{ ...st('old', 'oct_macula', null, ['OD']), created_at: '2026-12-22T10:00:00Z' }, st('new', 'oct_macula', '2026-11-22T10:00:00Z', ['OD'])], 'oct', 'OD').map((x) => x.s.study_id), ['new', 'old'], 'one without a date is not the newest');

// ---- its own voice
const A = 'Pressure. Right eye. eighteen on November third';
for (const h of ['Pressure, right eye, 18 on November 3rd.', 'Right eye. 18 on November 3.', 'Ride eye 18', 'write I. Eighteen.', 'November 3rd', '']) eq(own(A, h), true, 'the answer itself: ' + h);
for (const h of ['Right eye 18 on November 3rd. Lens clear.', 'left eye 18', 'Pressure right eye 19', 'cornea clear', 'right eye 18 no', 'eye right', 'Right eye 18 on November 3rd 18', 'Stop timolol.', 'right eye 81']) eq(own(A, h), false, 'somebody else: ' + h);
eq(own('Vision. Right eye. twenty twenty-five', '20 25'), true, 'digits run together'); eq(own('Last injection. Left eye. Eylea. November tenth six weeks ago.', 'Last injection left eye Eylea November 10th 6 weeks ago.'), true, 'injection');
eq(norm('twenty twenty-five'), ['2025'], 'numbers'); eq(own('Last injection. Left eye. Eylea, H D. October thirtieth', 'Last injection, left eye, ilea HD, October 30s.'), true, 'as the engine writes it');
{ const doctor = Array.from({ length: 500 }, (_, i) => (i % 3 ? 0.08 : 0.001)), low = doctor.map((x) => x * 0.1), full = 'Pressure. Right eye. 18 on November 3rd.';
  eq(judge(A, '', false, low, doctor), 'drop', 'nothing was heard'); eq(judge(A, '', false, doctor, doctor), 'keep', 'loud, and the engine has no words for it'); eq(judge(A, full, false, low, doctor), 'drop', 'a trace of the voice'); eq(judge(A, full, false, doctor, doctor), 'mute', 'as loud as a person: somebody may have spoken over it');
  eq(judge(A, 'Lens clear.', false, doctor, doctor), 'keep', 'the doctor'); eq(judge(A, 'Lens clear.', false, low, doctor), 'keep', 'the doctor, in a low voice'); eq(judge(A, 'right eye', true, low, doctor), 'keep', 'speech without words');
  const long = [...low, ...low], two = long.map((x, i) => (i > 300 && i < 340 ? 0.08 : x)); eq(judge(A, 'Right eye.', false, two, doctor), 'keep', 'two words of the answer said by the doctor over a long answer'); eq(judge(A, 'Right eye.', false, doctor, doctor), 'keep', 'and that does not turn the voice off');
  const then = [...low, ...doctor]; eq(judge(A, 'Lens clear both eyes.', false, then, doctor, low.length), 'write', 'said after a voice the microphone does not hear'); eq(judge(A, 'Right eye.', false, then, doctor, low.length), 'write', 'also words that the answer had'); eq(judge(A, 'Lens clear both eyes.', false, then, doctor, low.length + 40), 'keep', 'begun while it spoke'); eq(judge(A, 'Eighteen on November 3rd lens clear.', false, then, doctor, low.length), 'keep', 'an echo that comes late'); eq(judge(A, '', true, low, doctor), 'keep', 'speech without any word');
  eq(judge(A, full + ' Lens clear.', false, doctor, doctor), 'mute', 'both'); }
console.log(bad ? `${bad} of ${n} FAILED` : `ok: ${n} checks of the assistant's questions, answers and voice`); process.exit(bad ? 1 : 0);
