// "Which eye?" "Both eyes.": the note's open questions answered in words, without a browser. Fixed cards as they stand on the page, then random cards whose truth is known:
// never a button whose words were not said, never the other eye's. node --experimental-transform-types e2e/answers_unit.mjs
import { find, nextQuestion, parse, step, takesBack } from '../lib/assistant/answers.ts';
let n = 0, bad = 0; const eq = (a, b, msg) => { n++; if (JSON.stringify(a) !== JSON.stringify(b)) { bad++; if (bad < 40) console.error(`FAILED ${msg}: ${JSON.stringify(a)} instead of ${JSON.stringify(b)}`); } };
const EYES = ['OD', 'OS', 'OU'], SAY = { OD: 'right eye', OS: 'left eye', OU: 'both eyes' };
const btn = (id, label, off = false) => ({ id, label, off }), grp = (name = '', on = null, can = EYES) => ({ name, on, can });
const card = (x) => ({ id: 'c', kind: 'uncertain', title: '', buttons: [], groups: [], parts: [], rest: false, doubt: false, ...x });

/** The page in small: what a pick or a press changes. Returns the buttons pressed and the eyes picked, in order. */
function play(cards, words, asked = 'c', named = true) {      // named = false: dictated
  cards = structuredClone(cards); const f = find(cards, words, asked, !named); if (!f || typeof f === 'string') return { found: f, did: [] };
  const c = cards.find((x) => x.id === f.card.id), did = []; let got = false;
  for (let i = 0; i < 6; i++) {
    const s = f.press ? { press: c.buttons.findIndex((b) => b.label === f.press) } : step(c, f.said, f.line, got);
    if (s === null || typeof s === 'string') return { found: f, card: c, did, end: s };
    if ('pick' in s) { c.groups[s.pick].on = s.eye; got = true; did.push(`${c.groups[s.pick].name}=${s.eye}`); c.chosen?.(c); refresh(c); continue; }
    const b = c.buttons[s.press]; did.push(b.label); if (b.off) did.push('PRESSED WHILE OFF');
    if (b.id === 'write-it') { c.form = 1; c.groups = [grp()]; c.buttons = [btn('write-rx-file', 'Prescribe timolol: choose the eye', true), btn('', 'Cancel')]; refresh(c); got = false; continue; }
    return { found: f, card: c, did, end: 'pressed' };
  }
  return { found: f, card: c, did, end: 'loop' };
}
/** The labels that follow the eye that was picked, as Note.tsx writes them. */
function refresh(c) {
  const eye = c.groups.length === 1 ? c.groups[0].on : null;
  for (const b of c.buttons) {
    if (b.id === 'write-rx-file') Object.assign(b, eye ? { label: `Prescribe timolol, ${SAY[eye]}: twice a day`, off: false } : { off: true });
    if (b.id === 'add-dictated' && c.drug && b.label.startsWith('Prescribe')) Object.assign(b, eye ? { label: `Prescribe ${c.drug}, ${SAY[eye]}: twice a day`, off: false } : { label: `Prescribe ${c.drug}: choose the eye first`, off: true });
    if (b.id === 'file-lines') { const k = c.parts.length - c.groups.filter((g) => !g.on).length; Object.assign(b, { label: k ? `Put ${k === 1 ? '1 line' : `${k} lines`} in the exam` : 'Choose the eye first', off: !k }); }
  }
}
const did = (cards, words, want, msg = words, ...more) => eq(play([].concat(cards), words, ...more).did, want, msg);

const inj = card({ id: 'i', title: 'Intravitreal injection', doubt: true, buttons: [btn('add-dictated', 'Intravitreal injection done today, right eye'), btn('add-dictated', 'To be done: order, right eye'), btn('confirm-item', 'Leave it out'), btn('edit-item', 'Edit below')] });
const tim = card({ id: 't', title: 'Timolol', doubt: true, buttons: [btn('write-it', 'Write the prescription'), btn('confirm-item', 'Keep as plan text only')] });
const lids = card({ id: 'x', title: 'Exam: said, not in the note yet', parts: ['Lids 1+ blepharitis'], groups: [grp('Lids 1+ blepharitis')], rest: true, buttons: [btn('file-lines', 'Choose the eye first', true), btn('edit-item', 'Write it yourself'), btn('confirm-item', 'Leave it out')] });
const all = [inj, tim, lids];
// ---- the three questions of one visit
did(all, 'done today', ['Intravitreal injection done today, right eye'], undefined, 'i'); did(all, 'Yes, it was done today, right eye.', ['Intravitreal injection done today, right eye'], undefined, 'i');
did(all, 'done today, left eye', [], 'the button is about the other eye', 'i'); did(all, 'to be done', ['To be done: order, right eye'], undefined, 'i'); did(all, 'leave it out', ['Leave it out'], undefined, 'i');
did(all, 'yes', [], 'two buttons may be meant', 'i'); did(all, 'right eye', [], 'an eye says not which of the two', 'i'); did(all, 'both eyes', ['Write the prescription', '=OU'], 'the form is open, and waits for a yes', 't');
did(all, 'prescribe timolol, both eyes', ['Write the prescription', '=OU', 'Prescribe timolol, both eyes: twice a day'], undefined, 't'); did(all, 'Timolol is for both eyes.', ['Write the prescription', '=OU'], 'named while another one is asked', 'i');
did(all, 'keep it as plan text', ['Keep as plan text only'], undefined, 't'); did(all, 'leave it out', [], 'that card has no such button', 't'); did(all, 'both eyes', ['Lids 1+ blepharitis=OU', 'Put 1 line in the exam'], undefined, 'x');
did(all, 'the lids are both eyes', ['Lids 1+ blepharitis=OU', 'Put 1 line in the exam'], undefined, 'x'); did(all, 'Timolol is for both eyes.', [], 'dictated: only the question that is asked', 'i', false);
// ---- other cards
const flop = card({ id: 'm', title: 'Flubbox', drug: 'flubbox', groups: [grp()], buttons: [btn('add-dictated', 'Prescribe flubbox: choose the eye first', true), btn('add-dictated', 'Add to plan text only'), btn('confirm-item', 'Leave it out')] });
did(flop, 'left eye', ['=OS', 'Prescribe flubbox, left eye: twice a day'], undefined, 'm'); did(flop, 'prescribe it', [], 'no eye yet', 'm'); did(flop, 'yes', [], undefined, 'm'); did(flop, 'plan text only', ['Add to plan text only'], undefined, 'm');
const pickOne = card({ title: 'Follow up', kind: 'contradiction', buttons: [btn('use-new', 'Use “3 months”'), btn('confirm-item', 'Keep “4 weeks”')] });
did(pickOne, 'use the new one', ['Use “3 months”']); did(pickOne, 'three months', ['Use “3 months”']); did(pickOne, '4 weeks', ['Keep “4 weeks”']); did(pickOne, 'yes', []); did(pickOne, 'keep it', ['Keep “4 weeks”']); did(pickOne, '5 weeks', []);
const plan = card({ title: 'In the plan, but nobody is told', parts: ['CT orbits', 'Genetic testing'], buttons: [btn('make-tasks', 'Make all 2 tasks'), btn('confirm-item', 'Nobody needs to be told')] });
did(plan, 'make all tasks', ['Make all 2 tasks']); did(plan, 'yes', ['Make all 2 tasks']); did(plan, 'nobody needs to be told', ['Nobody needs to be told']); did(plan, 'make a task', []); did(plan, 'nobody needs to be told about the ct orbits', [], 'the button is about both lines');
const two = card({ id: 'e', title: 'Exam: said, not in the note yet', parts: ['Cornea scar', 'Lens cataract'], groups: [grp('Cornea scar'), grp('Lens cataract')], buttons: [btn('file-lines', 'Choose the eye first', true), btn('confirm-item', 'Leave it out')] });
did(two, 'left eye', [], 'which of the two?', 'e'); did(two, 'the cornea is the left eye', ['Cornea scar=OS'], 'one line has its eye, the other is still asked', 'e'); did(two, 'leave out the cataract', [], 'that would leave out both', 'e');
for (const kind of ['alert', 'allergy']) for (const t of ['yes', 'keep it', 'seen, keep it', 'confirm', 'leave it out', 'right eye', 'timolol: keep it']) did(card({ kind, title: 'Timolol', groups: [grp()], buttons: [btn('confirm-item', 'Seen, keep it'), btn('drop-dx', 'Remove it'), btn('confirm-item', 'Leave it out')] }), t, [], `a warning is never answered in words: ${t}`);
did(card({ ...tim, id: 'c', form: 2, groups: [grp(), grp()], buttons: [btn('write-rx-file', 'Prescribe both', true)] }), 'both eyes', [], 'a form of two drugs'); did(card({ title: 'Acetazolamide', doubt: true, buttons: [btn('file-lines', 'Put 1 line in the note'), btn('confirm-item', 'Leave it out')] }), 'yes', [], 'something was said against it');
did([{ ...tim, id: 'a' }, { ...tim, id: 'b' }], 'timolol is for both eyes', [], 'two cards of that name', 'c'); did(card({ title: 'Diagnosis', buttons: [btn('open-codes', 'Open codes'), btn('edit-item', 'Edit below')] }), 'yes', []); did(card({ title: 'Diagnosis', buttons: [btn('open-codes', 'Open codes')] }), 'open codes', []);
// ---- what a reviewer pressed by mistake
const side = card({ id: 's', kind: 'laterality', title: 'OCT macula, left eye', buttons: [btn('confirm-item', 'Confirm as dictated'), btn('edit-item', 'Edit below')] }), referral = card({ id: 'r', title: 'Referral', order: true, buttons: [btn('add-dictated', 'Add to note'), btn('confirm-item', 'Leave it out')] }), claim = card({ id: 'b', title: 'Test done today', buttons: [btn('bill-test', 'Add 92250 to the claim'), btn('confirm-item', 'Not on the claim')] });
for (const t of ["That's right.", 'confirm', 'as dictated', 'correct', 'yes', 'right eye']) did(side, t, [], `check the eye: ${t}`, 's'); did(side, 'confirm as dictated', ['Confirm as dictated'], undefined, 's');
did([flop, { ...flop, id: 'm2', title: 'Kormadex', drug: 'kormadex' }], 'prescribe both', [], 'both drugs, or both eyes?', 'm'); did([flop, { ...flop, id: 'm2', title: 'Kormadex', drug: 'kormadex' }], 'both', [], 'both drugs, or both eyes?', 'm'); did(flop, 'both', ['=OU', 'Prescribe flubbox, both eyes: twice a day'], 'the only one: both eyes', 'm');
for (const t of ['prescribe both', 'leave out both of them']) eq(find([flop, tim], t, 'm'), 'two', t);
for (const t of ['done today, left eye', 'order it for the left eye', 'left eye, leave it out']) did(flop, t, [], `no such button, so no eye is chosen: ${t}`, 'm'); for (const t of ['okay, right', 'Yes, right.', 'yeah right', 'well, right']) did(flop, t, [], `no eye: ${t}`, 'm');
for (const t of ['right', 'the right one', 'on the right', 'it is on the right', 'just the right eye', 'right eye only', 'only the right eye']) did(flop, t, ['=OD', 'Prescribe flubbox, right eye: twice a day'], undefined, 'm'); did(flop, 'bilateral', ['=OU', 'Prescribe flubbox, both eyes: twice a day'], undefined, 'm');
did(referral, 'order it', ['Add to note'], undefined, 'r'); did(claim, 'add it', ['Add 92250 to the claim'], undefined, 'b'); did(claim, 'add it to the exam', [], undefined, 'b'); did(inj, "it's been done today", ['Intravitreal injection done today, right eye'], undefined, 'i'); did(inj, 'I gave it today', ['Intravitreal injection done today, right eye'], undefined, 'i');
eq(find([flop], 'no', 'm'), 'none', 'no: which button?'); eq(find([tim], 'order timolol', 't'), null, 'a named thing without such a button is an instruction like before'); eq(find([side], 'leave out the oct', 's'), 'none', 'leave out: no such button');
eq(play([{ ...tim, id: 't', form: 1, groups: [grp('', 'OD')], buttons: [btn('write-rx-file', 'Prescribe timolol, right eye: x'), btn('', 'Cancel')] }], 'right eye', 't').end, 'ask', 'the form has that eye already');
// dictated: the whole wording, with "eye"; an eye never prescribes by itself; nothing that is said to a patient
for (const t of ['Right.', 'The left.', 'Both.', 'On the right.', 'Bilateral.', 'Yes.', 'Go ahead.', 'Do it.', "That's right.", 'Yes, right eye.', 'Okay, left eye.', 'Right eye:', 'Left eye,', 'Both eyes...', 'Right eye\u2026', 'Right side.', 'No.']) for (const c of [flop, two, lids, inj, referral, claim]) did(c, t, [], `dictated: ${t}`, c.id, false);
{ const r = play([flop], 'Left eye.', 'm', false); eq([r.did, r.end], [['=OS'], 'ask'], 'a dictated eye is chosen, not prescribed'); } did({ ...flop, groups: [grp('', 'OS')], buttons: [btn('add-dictated', 'Prescribe flubbox, left eye: twice a day'), btn('confirm-item', 'Leave it out')] }, 'Prescribe it.', ['Prescribe flubbox, left eye: twice a day'], undefined, 'm', false);
did(lids, 'Both eyes.', ['Lids 1+ blepharitis=OU', 'Put 1 line in the exam'], 'dictated', 'x', false); did(inj, 'Done today, right eye.', ['Intravitreal injection done today, right eye'], 'dictated', 'i', false); did(inj, 'Leave it out.', ['Leave it out'], 'dictated', 'i', false);
// a value or a finding by itself is typed as an answer, never dictated; a combination is not one of its drugs; a form that lacks its directions still takes the eye
for (const t of ['3 months.', 'Three months.', '4 weeks.']) did(pickOne, t, [], `dictated value: ${t}`, pickOne.id, false); did(pickOne, 'Use three months.', ['Use “3 months”'], 'dictated, the whole button', pickOne.id, false);
{ const combo = card({ id: 'dt', title: 'Dorzolamide-timolol', doubt: true, buttons: [btn('write-it', 'Write the prescription'), btn('confirm-item', 'Keep as plan text only')] }); for (const t of ['prescribe timolol, right eye', 'timolol is for both eyes', 'keep timolol as plan text']) did(combo, t, [], `another drug: ${t}`, 'dt'); did(combo, 'dorzolamide-timolol is for both eyes', ['Write the prescription', '=OU'], undefined, 'dt'); did(combo, 'keep the dorzolamide timolol as plan text', ['Keep as plan text only'], undefined, 'dt'); }
{ const form = { ...tim, id: 't', form: 1, groups: [grp()], buttons: [btn('write-rx-file', 'Prescribe: choose the eye first', true), btn('', 'Cancel')] }; eq(step(form, { eye: 'OU', act: 'prescribe' }), { pick: 0, eye: 'OU' }, 'the eye is taken'); eq(step(form, { act: 'prescribe' }), 'eye', 'which eye?'); eq(step({ ...form, groups: [grp('', 'OU')], buttons: [btn('write-rx-file', 'Prescribe: write the directions first', true)] }, { act: 'prescribe' }, -1, true), null, 'no directions, no press'); }
for (const t of ['undo', 'Undo that.', 'take that back', 'undo my last answer']) eq(takesBack(t), true, t); for (const t of ['undo the bandage', 'take it back to the pharmacy', 'take it out']) eq(takesBack(t), false, t);
// ---- no answer at all: these words go where they always went
for (const t of ['Left eye?', 'no', 'maybe', 'not the left eye', 'left eye only for now', 'right eye hurts', 'corneal ulcer left eye', 'cornea clear both eyes', 'stop timolol both eyes', 'yes and order an OCT', 'done today but not the left eye', 'leave it out for now and call her', 'she uses both eyes', 'right, left eye', 'no, left eye', 'sign it', 'sign the note', 'yes sign', 'yes yes maybe', 'leave it'])
  eq(parse(t), null, `no answer: ${t}`);
for (const t of ['next question', 'Next question.', 'go to the first question', 'ask me the next question', 'what is the next question?']) eq(nextQuestion(t), 'next', t);
for (const t of ['What is still open?', 'what is open', 'which questions are open?', "What's still open in the note?"]) eq(nextQuestion(t), 'open', t);
for (const t of ['What is still open for her?', 'what is overdue?', 'what is pending', 'the next question is about the lens', 'any questions?', 'what is missing?', 'is the angle open?', 'what is open angle glaucoma', 'questions answered']) eq(nextQuestion(t), null, t);

// ---- random cards and answers. What was said is known; a press must hold exactly that.
let seed = +(process.env.SEED ?? 1); const rnd = () => ((seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff), one = (a) => a[Math.floor(rnd() * a.length)], some = (p) => rnd() < p;
const DRUGS = ['timolol', 'dorzolamide', 'moxifloxacin'], LINES = ['Cornea scar', 'Lens cataract', 'Macula drusen', 'Lids blepharitis'], PROCS = ['Intravitreal injection', 'Laser iridotomy'], KINDS = {
  rx: (id) => { const d = one(DRUGS); return card({ id, title: d[0].toUpperCase() + d.slice(1), drug: d, groups: [grp()], buttons: [btn('add-dictated', `Prescribe ${d}: choose the eye first`, true), btn('add-dictated', 'Add to plan text only'), btn('confirm-item', 'Leave it out')] }); },
  sure: (id) => { const d = one(DRUGS), e = one(EYES); return card({ id, title: d[0].toUpperCase() + d.slice(1), buttons: [btn('add-dictated', `Prescribe ${d}, ${SAY[e]}: twice a day`), btn('add-dictated', 'Add to plan text only'), btn('confirm-item', 'Leave it out')] }); },
  proc: (id) => { const p = one(PROCS), e = one(EYES); return card({ id, title: p, doubt: true, buttons: [btn('add-dictated', `${p} done today, ${SAY[e]}`, some(0.1)), btn('add-dictated', `To be done: order, ${SAY[e]}`), btn('confirm-item', 'Leave it out')] }); },
  exam: (id) => { const parts = LINES.filter(() => some(0.4)); if (!parts.length) parts.push(one(LINES)); const c = card({ id, title: 'Exam: said, not in the note yet', parts, rest: some(0.3), groups: parts.map((x) => grp(x, some(0.3) ? one(EYES) : null, some(0.2) ? ['OD', 'OS'] : EYES)), buttons: [btn('file-lines', ''), btn('edit-item', 'Write it yourself'), btn('confirm-item', 'Leave it out')] }); refresh(c); return c; },
  value: (id) => card({ id, kind: 'contradiction', title: 'Follow up', buttons: [btn('use-new', 'Use “3 months”'), btn('keep-both', 'Keep both'), btn('confirm-item', 'Keep “4 weeks”')] }),
  alert: (id) => card({ id, kind: one(['alert', 'allergy']), title: one(DRUGS), groups: [grp()], buttons: [btn('confirm-item', 'Seen, keep it'), btn('add-dictated', 'Prescribe timolol, right eye: x')] }) };
const EYE_WORDS = { OD: ['right eye', 'the right eye', 'in the right eye', 'it is the right eye', 'OD'], OS: ['left eye', 'for the left eye', 'on the left', 'OS'], OU: ['both eyes', 'both', 'for both eyes', 'OU'] };
const ACT_WORDS = { leave: ['leave it out', 'skip it', 'leave that out'], done: ['done today', 'it was done today', 'already done today'], todo: ['to be done', 'order it'], prescribe: ['prescribe it', 'prescribe'], plan: ['plan text only', 'keep it as plan text', 'add it to the plan'], new: ['use the new one'], both: ['keep both'], add: ['put it in the exam', 'add it', 'add it to the note'] };
const MEANS = { leave: /^leave it out$/i, done: /done today, /i, todo: /^to be done/i, prescribe: /^prescribe /i, plan: /plan text only$/i, new: /^use /i, both: /^keep both$/i, add: /^put .* in the exam$/i };
let pressed = 0, picked = 0, silent = 0;
for (let i = 0; i < 60000; i++) {
  const cards = Array.from({ length: 1 + Math.floor(rnd() * 4) }, (_, k) => KINDS[one(Object.keys(KINDS))](`c${k}`)), asked = some(0.9) ? one(cards).id : null, named = some(0.7);
  const act = some(0.6) ? one(Object.keys(ACT_WORDS)) : null, eye = !act || some(0.3) ? one(EYES) : null, who = some(0.35) ? one([...DRUGS, ...PROCS.map((x) => x.toLowerCase()), 'cornea', 'lens', 'macula', 'drusen', 'cataract']) : null;
  const w = [act && one(ACT_WORDS[act]), eye && one(EYE_WORDS[eye])].filter(Boolean).join(some(0.5) ? ', ' : ' '), words = !who ? w : some(0.5) ? `${who} ${w}` : act ? w.replace(/\b(?:it|that)\b/, `the ${who}`) : `the ${who} is for the ${SAY[eye]}`.replace('the both', 'both'), names = who && words.includes(who);
  const r = play(cards, words, asked, named), say = JSON.stringify([words, asked, r.did, cards.map((c) => [c.id, c.title, c.parts])]); n++; const no = (why) => { bad++; if (bad < 40) console.error('RANDOM', why, say); };
  if (!r.did.length) { silent++; continue; }
  const c = r.card, picks = r.did.filter((x) => /=O[DSU]$/.test(x)), last = r.end === 'pressed' ? r.did.at(-1) : null, sides = [...(last ?? '').matchAll(/(right|left|both) eyes?/g)].map((m) => ({ right: 'OD', left: 'OS', both: 'OU' })[m[1]]);
  if (r.did.includes('PRESSED WHILE OFF')) no('pressed while off'); if (['alert', 'allergy'].includes(c.kind)) no('a warning'); if (r.end === 'loop') no('loop');
  if (picks.some((x) => x.slice(-2) !== eye)) no('an eye nobody said'); if (eye && sides.some((s) => s !== eye)) no("the other eye's button"); if (picks.length > 1) no('two lines, one eye');
  if (last && act && !MEANS[act].test(last)) no('another button than the words'); if (last && !act && !picks.length) no('an eye alone pressed something'); if (last && !act && !/^(?:prescribe |put )/i.test(last)) no('an eye alone may only file what waited for it');
  if (!named && last && /^prescribe/i.test(last) && !act) no('a dictated eye prescribed'); if (names ? !`${c.title} ${c.parts.join(' ')}`.toLowerCase().includes(who) : c.id !== asked) no('another card'); if (!named && c.id !== asked) no('dictated: only the question that is asked');
  if (names && picks.length && c.parts.length && !picks[0].toLowerCase().includes(who)) no('another line');
  if (last && names && act && c.parts.length > 1) no('a button about all lines for one that was named');
  last ? pressed++ : picked++;
}
eq(pressed > 5000 && picked > 200, true, `the random answers do something (${pressed} pressed, ${picked} chose an eye, ${silent} nothing)`);
console.log(bad ? `${bad} of ${n} FAILED` : `ok: ${n} checks of answers in words (${pressed} pressed, ${picked} chose an eye only)`); process.exit(bad ? 1 : 0);
