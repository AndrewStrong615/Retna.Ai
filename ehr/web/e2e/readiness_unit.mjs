// Unit checks of the signing-readiness rules (lib/encounter/readiness.ts), no browser, no server:
//   node e2e/readiness_unit.mjs        (Node 22.18+ strips the TypeScript types by itself)
// The two scenarios an independent reviewer reproduced are here as permanent regressions, plus the rules that keep a corrected
// draft from being held back by a stale message.
import { readinessOf, billingRequirements, serverProblemReqs, snapshotOf } from '../lib/encounter/readiness.ts';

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
// A refused signature (server 422) blocks while the content is unchanged, and stops blocking once the physician edits.
{ const n = note(); const fulfilled = ['r1'];
  const sp = [{ text: 'visit code 99999 is not an eye (920xx) or E/M (992xx) code in demo-2026', scope: 'content', snapshot: snapshotOf(n, 'content', fulfilled), from: 'sign' }];
  const r = readinessOf(base(n, { serverProblems: sp, fulfilled }));
  check(!r.ready && r.counts.server === 1, 'refused signature: still NOT ready afterwards (the old screen went back to "Ready to sign")');
  const edited = { ...n, findings: { ...n.findings, plan_text: 'return 6 months' } };
  const r2 = readinessOf(base(edited, { serverProblems: sp, fulfilled }));
  check(r2.ready && r2.recheck.length === 1, 'after an edit the refusal is shown as "checked again when you sign", not a permanent block');
  const r3 = readinessOf(base(n, { serverProblems: sp, fulfilled: [] }));
  check(r3.ready, 'changing the follow-up choice also counts as a change to the content');
}
// Key order from the server does not matter (canonical snapshot).
{ const n = note(billing([]), [NO_DX, 'something only the server knows']);
  const reordered = { ...n, billing: Object.fromEntries(Object.entries(n.billing).reverse()) };
  const r = readinessOf(base(reordered, { serverProblems: draftProblems(n) }));
  check(r.counts.billing === 2 && r.recheck.length === 0, 'a server problem stays blocking when the same codes arrive with keys in another order');
}
// Laterality modifier: re-checked locally.
{ const p = [{ code: '92134', description: 'OCT retina', modifiers: [] }];
  const n = note(billing(undefined, p), ['procedure 92134 needs exactly one of -RT / -LT / -50']);
  check(readinessOf(base(n, { serverProblems: draftProblems(n) })).counts.billing === 1, 'missing laterality modifier blocks');
  const fixed = { ...n, billing: billing(undefined, [{ ...p[0], modifiers: ['RT'] }]) };
  check(readinessOf(base(fixed, { serverProblems: draftProblems(n) })).ready, 'choosing -RT clears it at once');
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
