// Unit checks of the signing-readiness rules (lib/encounter/readiness.ts), no browser, no server:
//   node e2e/readiness_unit.mjs        (Node 22.18+ strips the TypeScript types by itself)
// The two scenarios an independent reviewer reproduced are here as permanent regressions, plus the rules that keep a corrected
// draft from being held back by a stale message.
import { dueWords } from '../lib/time.ts';
import { readFileSync } from 'node:fs';
import { askedSide, LATERAL, readinessOf, billingRequirements, serverProblemReqs, snapshotOf, RECHECK, reviewInputs } from '../lib/encounter/readiness.ts';
import { doneToday, drugsOpen, drugOffers, drugSaid } from '../lib/encounter/treatments.ts';
import { carry, changedSince, claimCodes, madeUnder, reworded, saidSince, stands } from '../lib/encounter/model.ts';

let n = 0;
const check = (ok, msg) => { if (!ok) { console.error('FAILED: ' + msg); process.exit(1); } n++; console.log('ok  ' + msg); };
// Which visit screen a build opens (lib/encounter/flag.ts): the new one unless the build asks for the old one.
for (const [set, want] of [[undefined, true], ['', true], ['1', true], ['0', false]]) {
  if (set === undefined) delete process.env.NEXT_PUBLIC_ENCOUNTER_WORKSPACE; else process.env.NEXT_PUBLIC_ENCOUNTER_WORKSPACE = set;
  check((await import(`../lib/encounter/flag.ts?${set}`)).WORKSPACE_ENABLED === want, `visit screen of a build with the variable ${set === undefined ? 'unset' : `"${set}"`}: ${want ? 'new' : 'old'}`);
}
const billing = (icd = [{ code: 'H25.13', description: 'Age-related nuclear cataract, bilateral', eye: 'OU' }], procedures = []) =>
  ({ visit_code: { code: '92014', description: 'Eye exam, established', modifiers: [] }, procedures, diagnostics: [], icd10_codes: icd, ncci_flags: [] });
const note = (b = billing(), problems = [], assessment = 'cataract OU') => ({ sent_to_llm: '', model: 'mock', draft_version: 1, simulated: true, findings: { assessment_text: assessment, plan_text: 'return 1 year' },
  problems, total_charges: 0, review: [], alerts: [], evidence: [], orders: [], medications: [], follow_up: 'return 1 year', billing: b });
const base = (n, extra = {}) => ({ note: n, provider: true, open: true, generating: false, checking: false, conflict: false, stale: false, submitting: false, saveBlocked: null,
  openReview: [], assessmentMissing: false, serverProblems: [], fulfilled: [], ...extra });
const draftProblems = (n) => n.problems.map((t) => ({ text: t, scope: 'billing', snapshot: snapshotOf(n, 'billing'), from: 'draft' }));
const NO_DX = 'at least one ICD-10 diagnosis is needed to bill (dictate an assessment)';

// The dictation box after the note was made (model.ts): what is in no note yet is never dropped, what was erased never comes back.
{ const A = 'Lens OU 1+ NS.', B = 'Cornea clear OU.', eq = (got, want, msg) => check(got === want, `${msg} ("${got.replace(/\n/g, '|')}")`);
  for (const [note, kept] of [['Lens clear OU. No CME OD.', 'CME OD.'], ['Plan: stop timolol OS. Return 1 year.', 'timolol OS.'], ['No CME OD, watch', 'CME OD']])
    { check(!stands(note, kept) && !stands(note, kept, true), `"${kept}" does not stand in "${note}"`); eq(carry(kept, '', note), note + '\n' + kept, 'so it is not dropped beside that note'); }
  check(stands('Lens clear OU. CME OD. Return.', 'CME OD.') && !stands('Lens clear OU. CME OD. Return.', 'CME OD.', true) && stands('Lens clear OU. CME OD.', 'CME OD.', true) && stands('CME OD resolved.', 'CME OD'), 'whole sentences do stand there');
  eq(saidSince(A + ' Start timolol.', A), 'Start timolol.', 'words added after the note'); eq(saidSince(A + '\n ', A), '', 'spaces are not words');
  check(!changedSince(A + ' Start timolol.', A) && changedSince('Lens OD 1+ NS.', A) && !changedSince(A, A) && !changedSince(A, ''), 'added to, or itself changed');
  eq(reworded('Lens OU 2+ NS. Start prednisolone OD hourly.', A), '2+ NS. Start prednisolone OD hourly.', 'changed and added to: everything that is new is named');
  eq(reworded('Lens OD 1+ NS.', A), 'OD', 'one word changed'); eq(reworded('Lens 1+ NS.', A), '', 'one word taken out: nothing new'); eq(reworded('a a a', 'a a'), 'a', 'a repeated word');
  const R = (id) => ({ ambient: { session_id: id } });
  eq(madeUnder(A, null, R('r1')), '', 'a conversation replaces a dictated note'); eq(madeUnder(A, R('r1'), R('r2')), A, 'another recording: the words of the first one do not stay');
  eq(madeUnder(A, R('r1'), R('r1')), A, 'the same recording again'); eq(madeUnder(A, R('r1'), {}), A, 'the recording was erased'); eq(madeUnder(A, null, {}), A, 'dictation after dictation');
  eq(carry(A, '', B), B + '\n' + A, 'a conversation replaces a dictated note: its dictation stays');
  eq(carry(A, A, B), B, 'nothing added: the box follows the note'); eq(carry(A + ' Start timolol.', A, B), B + '\nStart timolol.', 'a note made elsewhere: the added words stay');
  eq(carry('Start timolol.', '', B), B + '\nStart timolol.', 'typed before any note was loaded'); eq(carry(A + ' Start timolol.', A, A + ' Start timolol.'), A + ' Start timolol.', 'the new note already holds them: not twice');
  eq(carry('Lens OD 1+ NS.', A, A), 'Lens OD 1+ NS.', 'the same dictation on the server: a changed box stays'); eq(carry('Lens OD 1+ NS.', A, B), B + '\nLens OD 1+ NS.', 'changed here and a new note there: both');
  eq(carry(A, A, ''), '', 'erased on the server (consent withdrawn): gone here too'); eq(carry(A + ' Start timolol.', A, ''), 'Start timolol.', 'only the words added to it stay');
  eq(carry('Lens OD 1+ NS.', A, ''), '', 'an edited copy of an erased conversation does not come back'); eq(carry('Start timolol.', '', ''), 'Start timolol.', 'no note anywhere: what was typed stays');
}
// Scenario 1: dry AMD. The parser extracted the assessment but coded no diagnosis; /process reported the problem.
{ const n = note(billing([]), [NO_DX], 'dry age-related macular degeneration OU, stable');
  const r = readinessOf(base(n, { serverProblems: draftProblems(n) }));
  check(!r.ready, 'S1 dry AMD without a code: NOT ready to sign');
  check(r.blockers.length === 1 && r.blockers[0].group === 'billing' && r.blockers[0].fix === 'add_diagnosis', 'S1: exactly one blocker, a billing requirement with the "add a diagnosis" fix (the server text is not shown twice)');
  check(/billing requirement/.test(r.headline) && !/Ready/.test(r.headline), `S1: the headline names the billing requirement ("${r.headline}")`);
  const fixed = { ...n, billing: billing([{ code: 'H35.3132', description: 'Nonexudative AMD, bilateral, intermediate dry stage', eye: 'OU' }]) };
  const r2 = readinessOf(base(fixed, { serverProblems: draftProblems(n) }));
  check(r2.ready && r2.blockers.length === 0 && r2.recheck.length === 0, 'S1: after the physician adds a code the stale draft message no longer blocks: ready');
}
// Scenario 2: a valid routine draft; the physician removes the last diagnosis code.
{ const n = note();
  check(readinessOf(base(n, { serverProblems: draftProblems(n) })).ready, 'S2 routine draft with a code: ready');
  const removed = { ...n, billing: billing([]) };
  const r = readinessOf(base(removed, { serverProblems: draftProblems(n) }));
  check(!r.ready && r.counts.billing === 1 && r.blockers[0].fix === 'add_diagnosis', 'S2: removing the last code makes it NOT ready, with the add-a-diagnosis fix');
  const back = { ...removed, billing: billing() };
  check(readinessOf(base(back)).ready, 'S2: putting a code back makes it ready again (re-evaluated after every edit)');
}
// A refused signature (server 422) blocks, and keeps blocking after UNRELATED edits (review round 2): only the physician's
// deliberate "check again when I sign" (snapshot RECHECK) or a fresh server answer moves it out of the way.
{ const n = note(); const fulfilled = ['r1'];
  const sp = [{ text: 'visit code 99999 is not an eye (920xx) or E/M (992xx) code in demo-2026', scope: 'content', snapshot: snapshotOf(n, 'content', fulfilled), from: 'sign' }];
  const r = readinessOf(base(n, { serverProblems: sp, fulfilled }));
  check(!r.ready && r.counts.server === 1, 'refused signature: still NOT ready afterwards (the old screen went back to "Ready to sign")');
  const edited = { ...n, findings: { ...n.findings, plan_text: 'return 6 months' } };
  const r2 = readinessOf(base(edited, { serverProblems: sp, fulfilled }));
  check(!r2.ready && r2.counts.server === 1 && /edited the note since/.test(r2.blockers[0].message), 'an unrelated edit after the refusal does NOT clear it (it says the note changed and how to re-check)');
  check(!readinessOf(base(n, { serverProblems: sp, fulfilled: [] })).ready, 'changing the follow-up choice does not clear it either');
  const r3 = readinessOf(base(edited, { serverProblems: sp.map((p) => ({ ...p, snapshot: RECHECK })), fulfilled }));
  check(r3.ready && r3.recheck.length === 1, 'after the explicit "check again when I sign" it is listed for the server, and no longer blocks a corrected draft');
}
// Key order from the server does not matter (canonical snapshot).
{ const n = note(billing([]), [NO_DX, 'something only the server knows']);
  const reordered = { ...n, billing: Object.fromEntries(Object.entries(n.billing).reverse()) };
  const r = readinessOf(base(reordered, { serverProblems: draftProblems(n) }));
  check(r.counts.billing === 2 && r.recheck.length === 0, 'a server problem stays blocking when the same codes arrive with keys in another order');
  const edited = { ...reordered, billing: { ...reordered.billing, icd10_codes: [{ code: 'H25.13', description: 'x', eye: 'OU' }] } };
  check(readinessOf(base(edited, { serverProblems: draftProblems(n) })).counts.billing === 1, 'an unknown draft problem still blocks after a billing edit (only the covered one is re-derived)');
}
// Laterality modifier: re-checked locally, on EVERY line with the code (review round 2: duplicate procedure lines).
{ const SIDE = (c) => `procedure ${c} needs exactly one of -RT / -LT / -50`;
  const inj = (mods) => ({ code: '67028', description: 'Intravitreal injection', modifiers: mods });
  const sp = (n, texts) => texts.map((t) => ({ text: t, scope: 'billing', snapshot: snapshotOf(n, 'billing'), from: 'sign' }));
  const R = (procs, texts = [SIDE('67028')]) => { const n = note(billing(undefined, procs)); return readinessOf(base(n, { serverProblems: sp(n, texts) })); };
  const p = [{ code: '92134', description: 'OCT retina', modifiers: [] }];
  const n = note(billing(undefined, p), ['procedure 92134 needs exactly one of -RT / -LT / -50']);
  check(readinessOf(base(n, { serverProblems: draftProblems(n) })).counts.billing === 1, 'missing laterality modifier blocks');
  const fixed = { ...n, billing: billing(undefined, [{ ...p[0], modifiers: ['RT'] }]) };
  check(readinessOf(base(fixed, { serverProblems: draftProblems(n) })).ready, 'choosing -RT clears it at once');
  // the reviewer's reproduction: 67028-RT + 67028 with no modifier, server says 67028 needs a side
  let r = R([inj(['RT']), inj([])]);
  check(!r.ready && r.blockers.length === 1 && r.blockers[0].id === 'billing:side:67028:2' && /line 2 of 2/.test(r.blockers[0].message) && r.headline !== 'Ready to sign.', `duplicate 67028 (RT + none): NOT ready, the second line blocks ("${r.blockers[0]?.message}")`);
  r = R([inj([]), inj(['RT'])]);
  check(!r.ready && r.blockers.length === 1 && r.blockers[0].id === 'billing:side:67028:1', 'reordered (none + RT): still NOT ready, the first line blocks');
  r = R([inj([]), inj([])]);
  check(r.blockers.length === 2, 'two lines without a side: two blockers from ONE identical server message');
  r = R([inj(['RT', 'LT']), inj(['LT'])]);
  check(!r.ready && r.blockers.length === 1 && /-RT -LT/.test(r.blockers[0].message), 'conflicting modifiers (RT and LT on one line) block');
  r = R([inj(['RT', 'RT'])]);
  check(r.ready, 'RT twice is one side, as scribe.check counts it (a set)');
  check(R([inj(['RT']), inj(['LT'])]).ready, 'both eyes, one side each: ready');
  check(R([inj(['50'])]).ready, '-50 alone: ready');
  check(R([inj(['RT', '50'])]).blockers.length === 1, 'RT and 50 together: blocks');
  check(R([inj(['RT'])]).ready, 'the invalid line removed: ready');
  check(!R([inj(['RT']), inj([])], [SIDE('67028'), SIDE('67028')]).ready && R([inj(['RT']), inj([])], [SIDE('67028'), SIDE('67028')]).blockers.length === 1, 'the same server message twice: still exactly the invalid lines');
  // removed then restored: the rule is about the code, so a line that comes back without a side blocks again
  const n0 = note(billing(undefined, [inj(['RT'])])), probs = sp(n0, [SIDE('67028')]);
  check(readinessOf(base(n0, { serverProblems: probs })).ready, 'only a valid line left: ready');
  check(!readinessOf(base(note(billing(undefined, [inj(['RT']), inj([])])), { serverProblems: probs })).ready, 'a line without a side added back later: NOT ready again (snapshot does not matter for this rule)');
  check(!readinessOf(base(note(billing(undefined, [inj(['RT']), inj([])])), { serverProblems: probs.map((q) => ({ ...q, snapshot: RECHECK })) })).ready, '"check again when I sign" never hides a side problem the screen can see');
  check(R([inj([]), { code: '92014', description: 'x', modifiers: [] }]).blockers.length === 1, 'other codes are not touched by the 67028 rule');
  check(R([inj([]), { code: '67210', description: 'laser', modifiers: [] }], [SIDE('67028'), SIDE('67210')]).blockers.length === 2, 'two different lateral codes, each checked');
}
// Format rules mirrored from scribe.check.
check(billingRequirements(billing([{ code: 'cataract', description: 'x', eye: 'OU' }])).some((r) => r.id.startsWith('billing:icd_format')), 'a non ICD-10 code is a billing requirement');
check(billingRequirements(billing(Array.from({ length: 13 }, (_, i) => ({ code: `H25.1${i % 10}`, description: 'x', eye: 'OU' })))).some((r) => r.id === 'billing:icd_count'), 'more than 12 diagnoses is a billing requirement');
// Review items, clinical requirements and states keep their order and wording.
{ const n = note();
  const r = readinessOf(base(n, { openReview: [{ id: 'uncertain:lens_os', kind: 'uncertain', field: 'lens_os', message: 'hedged' }] }));
  check(!r.ready && r.headline === '1 item to resolve before signing.', `one review item keeps the existing sentence ("${r.headline}")`);
  const r2 = readinessOf(base(note(billing([]), [], ''), { assessmentMissing: true }));
  check(r2.counts.clinical === 1 && r2.counts.billing === 1 && /2 items to resolve before signing: 1 clinical requirement, 1 billing requirement/.test(r2.headline), `clinical and billing are told apart ("${r2.headline}")`);
  check(readinessOf(base(n, { checking: true })).headline.startsWith('Checking'), 'while the latest edit is being checked: not ready, says so');
  check(readinessOf(base(null)).headline.includes('press “Make the note”'), 'no draft: says what to do');
  check(!readinessOf(base(n, { submitting: true })).ready, 'never "ready" while a signature is on its way');
  check(!readinessOf(base(n, { provider: false })).ready, 'only the provider can sign');
}
// Unknown server texts are never dropped silently.
{ const n = note(); const r = serverProblemReqs(n, [{ text: 'a brand new rule', scope: 'billing', snapshot: snapshotOf(n, 'billing'), from: 'draft' }]);
  check(r.blockers.length === 1 && r.blockers[0].message === 'a brand new rule', 'an unknown server problem blocks (it is never dropped as a duplicate)'); }

// ===== Review round 3: a missing assessment must ALWAYS block, with or without valid billing (reviewInputs = what the hook feeds readinessOf) =====
{ const REQ = { item_id: 'required:assessment_text', kind: 'required', field: 'assessment_text', message: 'an assessment is required before signing', blocking: true };
  const rev = (o = {}) => ({ open_items: [], assessment_missing: false, ...o });
  // the whole chain the hook runs, for one situation
  const screen = (n, { inSync = true, review = rev(), rows = [], extra = {} } = {}) => { const ri = reviewInputs(n, inSync, review, rows);
    const r = readinessOf(base(n, { openReview: ri.openReview, assessmentMissing: ri.assessmentMissing, ...extra })); return { ri, r }; };
  const none = (t) => note(billing(), [], t);            // valid billing (H25.13, visit code 92014)
  const noBill = (t) => note(billing([]), [], t);
  const blocksAssess = (x) => !x.r.ready && x.r.headline !== 'Ready to sign.' && x.r.blockers.some((b) => b.field === 'assessment_text');
  // 1 missing assessment + valid billing, server says missing AND sends the required item (the reviewer's exact response)
  let x = screen(none(''), { review: rev({ assessment_missing: true, open_items: [REQ] }) });
  check(blocksAssess(x) && x.r.counts.review === 1 && x.r.blockers.length === 1 && x.ri.openCount === 1, '3.1 missing assessment + valid billing + server required item: NOT ready, exactly one blocker, count 1');
  // 2 missing + missing billing
  x = screen(noBill(''), { review: rev({ assessment_missing: true, open_items: [REQ] }) });
  check(blocksAssess(x) && x.r.counts.billing === 1 && x.r.blockers.length === 2 && /2 items/.test(x.r.headline), '3.2 missing assessment + missing billing: both blockers, each once');
  // 3 whitespace-only (the server may still say fine: the browser looks at the text itself)
  x = screen(none('   \n\t '), { review: rev() });
  check(blocksAssess(x) && x.r.counts.clinical === 1, '3.3 whitespace-only assessment: NOT ready even if the server review says nothing is missing');
  // 4 valid assessment + missing billing
  x = screen(noBill('cataract OU'));
  check(!x.r.ready && x.r.counts.billing === 1 && !x.r.blockers.some((b) => b.field === 'assessment_text'), '3.4 valid assessment, no billing: blocked by billing only');
  // 5 valid + valid
  x = screen(none('cataract OU'));
  check(x.r.ready && x.r.headline === 'Ready to sign.' && x.ri.openCount === 0, '3.5 valid assessment + valid billing: ready');
  // 6 removed after a valid draft / 7 restored after removal
  x = screen(none(''), { review: rev({ assessment_missing: true, open_items: [REQ] }) });
  check(!x.r.ready, '3.6 assessment removed after a valid draft: NOT ready');
  x = screen(none('cataract OU'), { review: rev() });
  check(x.r.ready, '3.7 assessment restored and the server review current: ready again');
  // 8 flag AND item together: once, not twice; 9 flag without an item: the clinical requirement
  x = screen(none(''), { review: rev({ assessment_missing: true, open_items: [REQ] }) });
  check(x.r.blockers.filter((b) => b.field === 'assessment_text').length === 1, '3.8 flag + required item: represented exactly once');
  x = screen(none('cataract OU'), { review: rev({ assessment_missing: true }) });
  check(!x.r.ready && x.r.counts.clinical === 1 && x.ri.openCount === 1 && x.r.blockers.length === 1, '3.9 server flag without an item (text looks filled): NOT ready, one clinical requirement, count 1');
  // the same flag with the text really empty and no item
  x = screen(none(''), { review: rev({ assessment_missing: true }) });
  check(x.r.counts.clinical === 1 && x.r.blockers.length === 1 && x.ri.openCount === 1, '3.9b flag without an item, text empty: still exactly one requirement');
  // 10 the requirement appears while the sign dialog is open: readiness is recomputed from the same inputs, so the dialog's Sign (disabled unless ready) follows
  const before = screen(none('cataract OU'));  const during = screen(none('cataract OU'), { review: rev({ assessment_missing: true, open_items: [REQ] }) });
  check(before.r.ready && !during.r.ready && during.r.blockers[0].group === 'review', '3.10 a required assessment appearing later flips ready -> not ready (the dialog reads the same object)');
  // 11 several at once
  x = screen(note(billing([]), [], ''), { review: rev({ assessment_missing: true, open_items: [REQ, { kind: 'uncertain', field: 'lens_os', message: 'hedged' }] }), extra: { serverProblems: [{ text: 'a rule only the server knows', scope: 'billing', snapshot: 'x', from: 'draft' }] } });
  check(x.r.counts.review === 2 && x.r.counts.billing === 2 && x.r.blockers.length === 4 && x.ri.openCount === 2, '3.11 clinical + review + billing + server problem together: every one counted once');
  // 12 delayed server review after a correction: text now filled, the saved review is not current yet -> not ready (checking); then the current review clears it
  const filled = none('cataract OU');
  x = screen(filled, { inSync: false, rows: [{ id: 'required:assessment_text', kind: 'required', field: 'assessment_text', message: 'x', state: 'open' }], extra: { checking: true } });
  check(!x.r.ready && /Checking/.test(x.r.headline), '3.12a after the correction, before the server re-reviews: NOT ready ("checking your latest edit")');
  x = screen(filled, { inSync: true, review: rev({ assessment_missing: false, open_items: [] }) });
  check(x.r.ready, '3.12b the current server review confirms: the blocker is gone');
  // not in sync, local text empty, no rows: the browser alone still blocks
  x = screen(none(''), { inSync: false, review: null, rows: [], extra: { checking: true } });
  check(!x.r.ready && x.r.blockers.some((b) => b.field === 'assessment_text'), '3.13 not in sync and text empty: assessment still a blocker');
  // old behaviour pinned: both inputs used to drop the required item
  const ri = reviewInputs(none(''), true, rev({ assessment_missing: true, open_items: [REQ] }), []);
  check(ri.openReview.length === 1 && ri.openReview[0].field === 'assessment_text' && ri.assessmentMissing, '3.14 the required assessment item is kept in openReview (it used to be filtered out of both inputs)');
}
// The words of an open follow-up (lib/time.ts): missed, booked, today's visit; signed without ticking it = due again, never "this visit".
{ const r = (status, booked_for_this_visit) => ({ recall_id: 'r1', due_on: '2020-10-03', status, booked_for_this_visit }), missed = [{ id: 'cds:recall:r1' }];
  const w = (...a) => { const d = dueWords(...a); return [d.late, d.say.replace(/ [A-Z].*2020/, '')].join('|'); };
  check(w(r('due', false), missed) === 'true|was due' && w(r('due', true), missed) === 'true|was due', 'a missed follow-up says "was due", also after a visit that did not cover it');
  check(w(r('scheduled', true), []) === 'false|due, this visit' && w(r('scheduled', false), []) === 'false|due, booked' && w(r('due', false), []) === 'false|due', 'a booked one says so, one to come is only "due"'); }

// The signing window: which drugs are asked for, what is offered, which codes are shown
{ const inj = (mods, desc = 'Intravitreal injection') => ({ code: '67028', description: desc, modifiers: mods }), { modifiers: _, ...exam } = billing().visit_code;
  const b = { ...billing(undefined, [inj(['50']), { code: '66984', description: 'Cataract surgery', modifiers: ['RT'] }]), diagnostics: [{ code: '92134', description: 'OCT', modifiers: [] }] };
  const rows = doneToday({ billing: b, treatments: [{ code: '67028', eye: 'OS', drug: 'aflibercept (Eylea)', lot: null }] });
  check(JSON.stringify(drugsOpen(rows)) === '[0]' && rows[0].eye === 'OD', 'only the injected eye without a drug is asked about, never a cataract operation');
  check(JSON.stringify(claimCodes(b)) === '["92014","67028-50","66984-RT","92134"]', 'every code billed is shown, scans included');
  check(JSON.stringify(claimCodes({ ...b, visit_code: { ...exam, code: '' }, procedures: [], diagnostics: [] })) === '[]', 'no code, nothing shown');
  const past = [{ eye: 'OS', drug: 'faricimab (Vabysmo)', name: 'Intravitreal injection', done_on: '2026-11-01' }, { eye: 'OD', drug: 'sulfur gas', name: 'Vitrectomy', done_on: '2026-10-01' }, { eye: 'OD', drug: 'bevacizumab (Avastin)', name: 'Intravitreal injection', done_on: '2026-09-01' }];
  check(JSON.stringify(drugOffers(rows[0], ['aflibercept (Eylea)'], past)) === JSON.stringify([{ drug: 'aflibercept (Eylea)' }, { drug: 'bevacizumab (Avastin)', last: '2026-09-01' }]), 'offered: what was dictated, then what THIS eye got last, with its date');
  check(drugOffers(rows[0], ['bevacizumab (Avastin)'], past).length === 1, 'the same drug is offered once');
  check(['', ' ', 'unknown', 'Not sure.', 'n/a', "don't know", '--', 'don’t know', 'Can’t recall', 'not given', 'unclear?', 'same'].every((v) => drugSaid(v) === null), '"not sure" is no answer: the drug stays asked about, as the server sees it');
  check(drugSaid(' Eylea ') === 'Eylea' && drugSaid('nonesuch') === 'nonesuch' && drugSaid('アイリーア') === 'アイリーア', 'any name is an answer, in any script');
  { const Q = (text, ...drugs) => ({ text, drugs: drugs.map(([drug, eyes, how]) => ({ drug, eyes, past: how === 'past', given: how === 'given' })) }), names = (eye, heard, q) => drugOffers({ ...rows[0], eye }, heard, [], q).map((o) => o.drug).join();
    const switched = [Q('Switched the right eye from Avastin to Vabysmo.', ['Avastin', ['OD'], 'past'], ['Vabysmo', ['OD']]), Q('Eylea given left eye today.', ['Eylea', ['OS']])], heard = ['Avastin', 'Vabysmo', 'Eylea'];
    check(names('OD', heard, switched) === 'Vabysmo,Eylea,Avastin' && names('OS', heard, switched) === 'Eylea,Vabysmo,Avastin', 'the drug that was stopped is never the first button, and the one for the other eye comes later; none is left out');
    check(names('OD', ['Lucentis', 'Eylea'], [Q('Known from Lucentis OD.', ['Lucentis', ['OD']]), Q('Injected Eylea OD.', ['Eylea', ['OD'], 'given'])]) === 'Eylea,Lucentis', 'the one that was given comes before one that was only named');
    check(names('OD', heard, []) === 'Avastin,Vabysmo,Eylea', 'without the sentences: in the order they were named'); }
  check(drugOffers(rows[0], undefined, undefined).length === 0, 'nothing known: nothing offered');
}
// A procedure without its side is never "Ready to sign", whether or not a server has said so before; the review's own card about it is not doubled.
{ const inj = (mods, code = '67028') => ({ code, description: 'x', modifiers: mods }), R = (procs, openReview = []) => readinessOf(base(note(billing(undefined, procs)), { openReview }));
  const server = JSON.parse(readFileSync(new URL('../../backend/app/coding_data/demo-2026.json', import.meta.url))).lateral_procedures;
  check(JSON.stringify([...LATERAL].sort()) === JSON.stringify([...server].sort()), 'the screen knows exactly the procedures that need a side on the server');
  for (const c of LATERAL) check(!R([inj([], c)]).ready && R([inj(['RT'], c)]).ready, `${c}: without a side not ready, with one ready`);
  check(R([inj([], '65855')]).blockers[0].field === 'procedure:0' && R([inj([], '92134')]).ready, 'the card knows the line; other codes need no side');
  const ask = { id: 'x', kind: 'laterality', field: 'procedures[67028-]', message: '67028 (an intravitreal injection) has no side; dictated for OS' };
  check(askedSide(ask.message) === '67028' && askedSide('67028-RT: dictated for OS') === null, 'which item asks for a side');
  const both = R([inj([])], [ask]); check(!both.ready && both.blockers.length === 1 && both.counts.review === 1, 'one card, not two, while the review asks for the same side');
  check(R([inj([]), inj([], '66821')], [ask]).blockers.length === 2, 'another procedure without a side keeps its own'); }
console.log(`ALL OK (readiness unit, ${n} checks)`);
