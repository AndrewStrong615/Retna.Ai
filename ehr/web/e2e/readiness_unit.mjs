// Unit checks of the signing-readiness rules (lib/encounter/readiness.ts), no browser, no server:
//   node e2e/readiness_unit.mjs        (Node 22.18+ strips the TypeScript types by itself)
// The two scenarios an independent reviewer reproduced are here as permanent regressions, plus the rules that keep a corrected
// draft from being held back by a stale message.
import { readinessOf, billingRequirements, serverProblemReqs, snapshotOf, RECHECK } from '../lib/encounter/readiness.ts';

let n = 0;
const check = (ok, msg) => { if (!ok) { console.error('FAILED: ' + msg); process.exit(1); } n++; console.log('ok  ' + msg); };
const billing = (icd = [{ code: 'H25.13', description: 'Age-related nuclear cataract, bilateral', eye: 'OU' }], procedures = []) =>
  ({ visit_code: { code: '92014', description: 'Eye exam, established', modifiers: [] }, procedures, diagnostics: [], icd10_codes: icd, ncci_flags: [] });
const note = (b = billing(), problems = [], assessment = 'cataract OU') => ({ sent_to_llm: '', model: 'mock', draft_version: 1, simulated: true, findings: { assessment_text: assessment, plan_text: 'return 1 year' },
  problems, total_charges: 0, review: [], alerts: [], evidence: [], orders: [], medications: [], follow_up: 'return 1 year', billing: b });
const base = (n, extra = {}) => ({ note: n, provider: true, open: true, generating: false, checking: false, conflict: false, stale: false, submitting: false, saveBlocked: null,
  openReview: [], assessmentMissing: false, serverProblems: [], fulfilled: [], ...extra });
const draftProblems = (n) => n.problems.map((t) => ({ text: t, scope: 'billing', snapshot: snapshotOf(n, 'billing'), from: 'draft' }));
const NO_DX = 'at least one ICD-10 diagnosis is needed to bill (dictate an assessment)';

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
  check(readinessOf(base(null)).headline.startsWith('Dictate and press Finish'), 'no draft: says what to do');
  check(!readinessOf(base(n, { submitting: true })).ready, 'never "ready" while a signature is on its way');
  check(!readinessOf(base(n, { provider: false })).ready, 'only the provider can sign');
}
// Unknown server texts are never dropped silently.
{ const n = note(); const r = serverProblemReqs(n, [{ text: 'a brand new rule', scope: 'billing', snapshot: snapshotOf(n, 'billing'), from: 'draft' }]);
  check(r.blockers.length === 1 && r.blockers[0].message === 'a brand new rule', 'an unknown server problem blocks (it is never dropped as a duplicate)'); }
console.log(`ALL OK (readiness unit, ${n} checks)`);
