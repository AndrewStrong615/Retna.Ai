// Billing / signing readiness on the REAL stack (flag-on build, server working drafts): permanent regressions for the defect an independent
// reviewer reproduced twice ("Nothing flagged" + "Ready to sign" + "Fix before signing: at least one ICD-10 diagnosis is needed to bill",
// Review & sign enabled, the server refusing with 422 and the screen still saying "Ready to sign" afterwards).
//   NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_REBUILD=1 E2E_SCRIPTS=encounter_readiness_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const fs = require('fs');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-encounter';
const PASSWORD = 'demo-password-1234';
fs.mkdirSync(SHOTS, { recursive: true });
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const sql = (q) => JSON.parse(execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', `SELECT coalesce(json_agg(t), '[]') FROM (${q}) t`], { encoding: 'utf8' }));
const secrets = {}, users = {};
function own(seeded) {
  if (!users[seeded]) {
    const email = `rd-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text();
  if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}
async function uiLogin(browser) {
  const email = own('provider@demo.example');
  const ctx = await browser.newContext({ viewport: { width: 1568, height: 1003 } });
  const page = await ctx.newPage();
  page.errs = []; page.on('pageerror', (e) => page.errs.push(e.message));
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
  await page.click('button:has-text("Sign in")');
  await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
  page.on('dialog', (d) => d.accept());
  return page;
}
const DRY_AMD = 'Lids OU normal. Lens OU 1+ NS. Macula OU drusen with RPE changes. Assessment: dry age-related macular degeneration OU, stable. Plan: AREDS2 vitamins, Amsler grid daily, return 6 months.';
const ROUTINE = 'Lids OU normal. Lens OU 1+ NS. Assessment: cataract OU. Plan: return 1 year.';
const status = (id) => sql(`SELECT status, (SELECT count(*) FROM billing_claims c WHERE c.encounter_id = e.encounter_id) AS claims, (SELECT count(*) FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind = 'signed') AS signed_notes FROM encounters e WHERE encounter_id = ${lit(id)}`)[0];
const signedCodes = (id) => JSON.stringify(sql(`SELECT content->'billing'->'icd10_codes' AS c FROM notes WHERE encounter_id = ${lit(id)} AND kind = 'signed'`)[0]?.c ?? null);

(async () => {
  const browser = await chromium.launch();
  const prov = await apiLogin('provider@demo.example'), desk = await apiLogin('frontdesk@demo.example'), tech = await apiLogin('technician@demo.example');
  const P = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Ruth', last_name: 'Ready' + crypto.randomBytes(3).toString('hex'), dob: '1949-07-07' } });
  await api(`/patients/${P.patient_id}/problems`, { token: tech, body: { description: 'Nonexudative AMD, bilateral, intermediate dry stage', code: 'H35.3132', eye: 'OU' } });
  const mkE = async (c) => { const e = (await api('/encounters', { token: prov, body: { patient_id: P.patient_id, chief_complaint: c } })).encounter_id;
    await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body: { va_sc_od: '20/30', va_sc_os: '20/40', iop_od: 15, iop_os: 16 } }); await api(`/encounters/${e}/intake-done`, { method: 'POST', token: tech }); return e; };
  const page = await uiLogin(browser);
  const signPosts = []; page.on('request', (r) => { if (r.method() === 'POST' && /\/api\/encounters\/[^/]+\/sign$/.test(r.url())) signPosts.push(r.url()); });
  const open = async (id) => { await page.goto(`${WEB}/visit?id=${id}`); await page.waitForSelector('[data-testid=workspace]'); };
  const saved = () => page.waitForSelector('[data-testid=save-state][data-s=saved]', { timeout: 20000 });
  const structure = async (t) => { await page.fill('#tx', t); await page.click('[data-testid=structure]'); await page.waitForSelector('[data-testid=review]'); await saved(); await page.waitForTimeout(600); };
  // the whole page's text at once, so contradictory messages cannot hide in different reads
  const screen = () => page.evaluate(() => ({ text: document.querySelector('[data-testid=workspace]').innerText, ready: !!document.querySelector('[data-testid=ready]'),
    signDisabled: document.querySelector('[data-testid=review-sign]')?.disabled === true, reason: document.querySelector('[data-testid=blocked-reason]')?.textContent ?? '',
    title: document.querySelector('[data-testid=review-title]')?.textContent ?? '', reqs: [...document.querySelectorAll('[data-testid=requirement]')].map((e) => e.getAttribute('data-fix')) }));
  const notReady = (s) => !s.ready && s.signDisabled && !/Ready to sign/.test(s.text) && !/Nothing flagged/.test(s.text);
  const ready = () => page.waitForSelector('[data-testid=ready]', { timeout: 20000 }).catch(async (e) => { throw new Error('not ready to sign: ' + (await page.innerText('[data-testid=review]').catch(() => '')) + '\n' + e.message); });
  // the simulated scribe files no medicine for "AREDS2 vitamins", so the review asks about it (coverage.py): the physician answers, once
  const leaveOut = async () => { const i = page.locator('[data-testid=review-item][data-open=true]'); check(await i.count() === 1 && /AREDS2 vitamins/.test(await i.innerText()), 'the vitamins the draft lost are asked about, and nothing else');
    await i.locator('[data-testid=confirm-item]').click(); await page.waitForSelector('[data-testid=review-item][data-open=true]', { state: 'detached' }); };
  const signNow = async () => { await page.click('[data-testid=review-sign]'); await page.click('[data-testid=confirm-sign]'); await page.waitForSelector('[data-testid=signed-banner]', { timeout: 20000 }); };

  // ---- Scenario 1: dry AMD, the parser extracted the assessment but coded no diagnosis ----------------------------------------
  const E1 = await mkE('dry AMD follow-up'); await open(E1); await structure(DRY_AMD);
  let s = await screen();
  check(notReady(s), `S1 dry AMD: NOT ready; no "Ready to sign" or "Nothing flagged" anywhere on screen; Review & sign disabled (title "${s.title}")`);
  check(/billing requirement/.test(s.reason) && s.reqs.includes('add_diagnosis'), `S1: the action bar names the billing requirement ("${s.reason}") and the panel offers the fix`);
  check(!/is needed to bill/.test(s.text) && /Add at least one ICD-10 diagnosis/.test(s.text), 'S1: one clear instruction, not the raw server message next to "Ready"');
  check(await page.$eval('#extras', (d) => d.open) && await page.locator('[data-testid=no-dx]').count() === 1, 'S1: the codes section opened by itself and says no diagnosis code is there');
  await page.screenshot({ path: `${SHOTS}/readiness_1_dry_amd_blocked.png` });
  check(signPosts.length === 0, 'S1: no signature request was sent while a known blocker existed');
  const savedDx = (E) => (sql(`SELECT content->'billing'->'icd10_codes' AS c FROM physician_drafts WHERE encounter_id = ${lit(E)} ORDER BY revision DESC LIMIT 1`)[0]?.c ?? []).length;
  check(await page.locator('[data-testid=requirement] [data-testid=pick-dx]').count() === 0 && /dry age-related macular degeneration/.test(await page.innerText('[data-testid=today-assessment]')),
    'S1: no problem-list code is put forward as the fix; today\'s assessment is quoted next to the requirement');
  check(savedDx(E1) === 0, 'S1: nothing was added to the saved draft without the physician');
  await page.click('[data-testid=requirement] [data-testid=history-open]');
  check(/recorded at earlier visits, not today's assessment/.test(await page.innerText('[data-testid=requirement] .history')) && /recorded \d{4}-\d{2}-\d{2}/.test(await page.innerText('[data-testid=requirement] [data-testid=pick-dx]')),
    'S1: problem-list codes are labelled as history, each with the date it was recorded');
  await page.locator('[data-testid=requirement] [data-testid=pick-dx]').first().click(); await page.waitForTimeout(700);
  check(notReady(await screen()) && savedDx(E1) === 0 && await page.locator('[data-testid=history-confirm]').isVisible(), 'S1: choosing a problem-list code adds NOTHING yet: a second, deliberate step is asked ("only if today\'s assessment supports it")');
  await page.click('[data-testid=confirm-history-dx]'); await saved();
  await leaveOut();
  await ready(); s = await screen();
  check(s.ready && !s.signDisabled && s.reqs.length === 0, 'S1: after confirming H35.3132 applies today the requirement is gone and it is ready to sign (re-evaluated after the edit)');
  await page.screenshot({ path: `${SHOTS}/readiness_2_dry_amd_fixed.png` });
  await page.click('[data-testid=review-sign]');
  check(/H35\.3132/.test(await page.innerText('[data-testid=sum-dx]')) && await page.locator('[data-testid=sum-dx-history]').count() === 1, 'S1: the sign summary says this diagnosis was added from the problem list');
  await page.click('[data-testid=confirm-sign]'); await page.waitForSelector('[data-testid=signed-banner]', { timeout: 20000 });
  check(status(E1).status === 'signed' && status(E1).signed_notes == 1 && /H35\.3132/.test(signedCodes(E1)), 'S1: signed once, with the code the physician chose');

  // ---- Scenario 1b: same, the physician types a code instead ------------------------------------------------------------------
  const E1b = await mkE('dry AMD typed'); await open(E1b); await structure(DRY_AMD);
  await page.click('[data-testid=add-dx-open]');
  check(await page.waitForFunction(() => document.activeElement?.id === 'add-dx-code', null, { timeout: 3000 }).then(() => true).catch(() => false), 'S1b: "Enter a code" puts the cursor in the code box');
  await page.keyboard.type('h35.3131'); await page.fill('[data-testid=add-dx-desc]', 'Nonexudative AMD, bilateral, early dry stage');
  await page.click('[data-testid=add-dx]'); await saved(); await leaveOut(); await ready();
  check((await screen()).ready, 'S1b: a typed code (format checked, upper-cased) clears the requirement');
  await signNow(); check(/H35\.3131/.test(signedCodes(E1b)), 'S1b: signed with the typed code');

  // ---- Scenario 2: a valid routine encounter; the physician removes the last diagnosis code ----------------------------------
  const E2 = await mkE('routine'); await open(E2); await structure(ROUTINE);
  await ready(); check((await screen()).ready, 'S2 routine: ready to sign before any edit');
  await page.click('#extras > summary'); await page.click('[data-testid=remove-dx]'); await saved(); await page.waitForTimeout(500);
  s = await screen();
  check(notReady(s) && s.reqs.includes('add_diagnosis'), `S2: removing the last code makes it NOT ready at once ("${s.reason}")`);
  check(await page.locator('[data-testid=restore-dx]').count() === 1 && /H25\.13/.test(await page.innerText('[data-testid=restore-dx]')), 'S2: the fix offers to restore the draft\'s own code (H25.13)');
  await page.screenshot({ path: `${SHOTS}/readiness_3_removed_code_blocked.png` });
  const before2 = signPosts.length;
  await page.click('[data-testid=review-sign]', { force: true, timeout: 2000 }).catch(() => {});
  check(signPosts.length === before2 && await page.locator('[data-testid=sign-dialog]').count() === 0, 'S2: the disabled button cannot open the sign dialog or send a signature');
  await page.click('[data-testid=restore-dx]'); await saved(); await ready();
  check((await screen()).ready, 'S2: restoring the code makes it ready again');
  await signNow(); check(/H25\.13/.test(signedCodes(E2)) && status(E2).claims == 1, 'S2: signed with the restored code, one claim');

  // ---- Scenario 3: the server refuses for a reason the browser cannot know; never "Ready" again until something changes ---------
  const E3 = await mkE('server refusal'); await open(E3); await structure(ROUTINE); await ready();
  await page.route(/\/api\/encounters\/[^/]+\/sign$/, (r) => r.fulfill({ status: 422, contentType: 'application/json', body: JSON.stringify({ detail: { problems: ['visit code 92014 is not an eye (920xx) or E/M (992xx) code in coding-test'] } }) }), { times: 1 });
  await page.click('[data-testid=review-sign]'); await page.click('[data-testid=confirm-sign]'); await page.waitForSelector('[data-testid=sign-rejected]');
  await page.waitForTimeout(800); s = await screen();
  check(notReady(s) && /server problem/.test(s.reason) && /not an eye/.test(await page.innerText('[data-testid=sign-rejected]')), `S3: after a 422 the screen shows the server's reason and is NOT ready ("${s.reason}")`);
  check(status(E3).status !== 'signed', 'S3: still unsigned');
  await page.screenshot({ path: `${SHOTS}/readiness_4_server_refused.png` });
  await page.fill('#f-plan_text', 'return 1 year, dilated exam'); await page.locator('#f-plan_text').blur(); await saved(); await page.waitForTimeout(800);
  s = await screen();
  check(notReady(s) && /server problem/.test(s.reason), `S3 (review round 2): an UNRELATED edit does not clear the refusal; still NOT ready ("${s.reason}")`);
  check(/edited the note since/.test(await page.innerText('[data-testid=review]')) || await page.locator('[data-testid=recheck]').count() === 1, 'S3: the screen offers the deliberate re-check');
  await page.click('[data-testid=recheck]'); await ready();
  check(await page.locator('[data-testid=recheck-item]').count() === 1, 'S3: after the explicit re-check the refusal is listed as "checked again when you sign"');
  await signNow(); check(status(E3).status === 'signed', 'S3: the corrected draft signs (the server decided)');

  // ---- Scenario 4: refused, nothing to change in the note: an explicit "check again" -------------------------------------------
  const E4 = await mkE('refusal recheck'); await open(E4); await structure(ROUTINE); await ready();
  await page.route(/\/api\/encounters\/[^/]+\/sign$/, (r) => r.fulfill({ status: 422, contentType: 'application/json', body: JSON.stringify({ detail: { problems: ['recall 123 is not an open recall of this patient'] } }) }), { times: 1 });
  await page.click('[data-testid=review-sign]'); await page.click('[data-testid=confirm-sign]'); await page.waitForSelector('[data-testid=sign-rejected]');
  check(notReady(await screen()) && await page.locator('[data-testid=recheck]').count() === 1, 'S4: refused; a deliberate "check again when I sign" is offered');
  await page.click('[data-testid=recheck]'); await ready();
  await signNow(); check(status(E4).status === 'signed' && status(E4).signed_notes == 1, 'S4: signed once after the explicit re-check');

  // ---- Scenario 5: a missing assessment is a clinical requirement, told apart from billing ---------------------------------------
  const E5 = await mkE('no assessment'); await open(E5); await structure('Lids OU normal. Lens OU 1+ NS. Plan: return 1 year.');
  s = await screen();
  check(notReady(s), `S5: no assessment and no code: NOT ready ("${s.reason}")`);
  check(/billing requirement/.test(s.reason) || /review item|clinical/.test(s.reason), 'S5: the headline names the kinds of work left');
  await page.screenshot({ path: `${SHOTS}/readiness_5_no_assessment.png` });

  // ---- Scenario 6 (review round 2): two lines of the same procedure, one with a side and one without ----------------------------
  // The server's message names only the code. A valid 67028-RT line must not hide the invalid 67028 line.
  const INJ = 'Lids OU normal. Macula OU wet AMD with fluid. Assessment: wet age-related macular degeneration OU. Eylea injection OD. Eylea injection OS. Plan: return 4 weeks.';
  const E6 = await mkE('two injections'); await open(E6); await structure(INJ); await page.waitForTimeout(800);
  const items6 = await page.locator('[data-testid=review-item][data-open=true] .msg').allInnerTexts();
  for (let k = 0; k < 4 && await page.locator('[data-testid=review-item][data-open=true] [data-testid=confirm-item]').count(); k++) { await page.locator('[data-testid=review-item][data-open=true] [data-testid=confirm-item]').first().click(); await saved(); await page.waitForTimeout(700); }
  console.log('   (S6: the physician confirmed the draft\'s review items: ' + items6.join(' | ') + ')');
  await ready();
  await page.click('#extras > summary').catch(() => {}); await page.waitForSelector('#proc-side-1');
  check(await page.locator('[id^=proc-side-]').count() === 2, 'S6: the draft has two 67028 lines (OD and OS)');
  await page.selectOption('#proc-side-1', ''); await page.locator('#proc-side-1').blur(); await saved(); await page.waitForTimeout(600);
  // the browser does not know 67028 is lateral until the server says so: the server (final authority) refuses the signature
  await page.click('[data-testid=review-sign]'); await page.click('[data-testid=confirm-sign]'); await page.waitForSelector('[data-testid=sign-rejected]', { timeout: 20000 });
  await page.waitForTimeout(600); s = await screen();
  check(status(E6).status !== 'signed' && /67028 needs exactly one of/.test(await page.innerText('[data-testid=sign-rejected]')), 'S6: the server refused: 67028 needs exactly one side');
  check(notReady(s) && s.reqs.includes('modifier') && /line 2 of 2/.test(s.text), `S6: NOT ready although line 1 (67028-RT) is valid; the requirement names line 2 of 2 ("${s.reason}")`);
  await page.screenshot({ path: `${SHOTS}/readiness_6_duplicate_procedure_blocked.png` });
  await page.selectOption('#proc-side-0', 'LT'); await page.locator('#proc-side-0').blur(); await saved(); await page.waitForTimeout(600);
  check(notReady(await screen()), 'S6: editing the OTHER (valid) line does not clear it');
  await page.selectOption('#proc-side-0', 'RT'); await saved();
  await page.click('[data-testid=requirement][data-fix=modifier] [data-testid=open-codes]');
  check(await page.waitForFunction(() => document.activeElement?.id === 'proc-side-1', null, { timeout: 3000 }).then(() => true).catch(() => false), 'S6: "Choose the side" puts the cursor on line 2\'s side');
  await page.selectOption('#proc-side-1', 'LT'); await page.locator('#proc-side-1').blur(); await saved(); await page.waitForTimeout(1200);
  check(!(await screen()).ready && await page.locator('[data-testid=review-item][data-open=true]').count() >= 1, 'S6: the server re-opens its review of the changed procedure lines (the physician confirms them again)');
  for (let k = 0; k < 4 && await page.locator('[data-testid=review-item][data-open=true] [data-testid=confirm-item]').count(); k++) { await page.locator('[data-testid=review-item][data-open=true] [data-testid=confirm-item]').first().click(); await saved(); await page.waitForTimeout(700); }
  await ready();
  await signNow();
  const procs6 = sql(`SELECT content->'billing'->'procedures' AS p FROM notes WHERE encounter_id = ${lit(E6)} AND kind = 'signed'`)[0]?.p ?? [];
  check(status(E6).status === 'signed' && status(E6).signed_notes == 1 && JSON.stringify(procs6.map((x) => x.modifiers)) === '[["RT"],["LT"]]', 'S6: signed once with 67028-RT and 67028-LT');

  // ---- Scenario 7 (review round 2): today's assessment is cataract; the problem list holds an unrelated glaucoma code ------------
  await api(`/patients/${P.patient_id}/problems`, { token: tech, body: { description: 'Primary open-angle glaucoma', code: 'H40.1131', eye: 'OU' } });
  const E7 = await mkE('cataract, glaucoma history'); await open(E7); await structure(ROUTINE); await ready();
  await page.click('#extras > summary').catch(() => {}); await page.click('[data-testid=remove-dx]'); await saved(); await page.waitForTimeout(600);
  s = await screen();
  check(notReady(s) && /cataract OU/.test(await page.innerText('[data-testid=today-assessment]')), 'S7: no code: NOT ready, and the requirement quotes today\'s assessment (cataract OU)');
  const prim = await page.locator('[data-testid=requirement] button.primary').allInnerTexts();
  check(prim.length === 1 && /Restore H25\.13/.test(prim[0]) && /today's draft/.test(prim[0]) && !prim.some((t) => /H40/.test(t)), `S7: the one prominent fix is today's own draft code, labelled with its origin (${JSON.stringify(prim)})`);
  check(await page.locator('[data-testid=requirement] [data-testid=pick-dx]').count() === 0 && !/H40\.1131/.test(await page.innerText('[data-testid=requirement]')), 'S7: the historical glaucoma code is not offered as a fix until the physician asks for the problem list');
  await page.click('[data-testid=requirement] [data-testid=history-open]');
  const gl = page.locator('[data-testid=requirement] [data-testid=pick-dx]', { hasText: 'H40.1131' });
  await gl.click(); await page.waitForTimeout(600);
  await page.locator('[data-testid=requirement]').first().scrollIntoViewIfNeeded(); await page.screenshot({ path: `${SHOTS}/readiness_7_history_confirm_step.png` });
  check(notReady(await screen()) && savedDx(E7) === 0, 'S7: clicking the glaucoma code alone adds nothing and the note stays NOT ready');
  await page.click('[data-testid=cancel-history-dx]'); await page.waitForTimeout(400);
  check(notReady(await screen()) && savedDx(E7) === 0, 'S7: cancelling leaves no code behind');
  await page.click('[data-testid=restore-dx]'); await saved(); await ready();
  await page.click('[data-testid=review-sign]');
  check(/H25\.13/.test(await page.innerText('[data-testid=sum-dx]')) && await page.locator('[data-testid=sum-dx-history]').count() === 0, 'S7: restored from today\'s draft: the summary shows no problem-list origin');
  await page.keyboard.press('Escape');

  // ---- Scenario 8: the note changes elsewhere while the sign confirmation is open -----------------------------------------------
  const before8 = (await api(`/encounters/${E7}/physician-draft`, { token: prov })).working;
  await page.click('[data-testid=review-sign]'); await page.waitForSelector('[data-testid=confirm-sign]');
  await api(`/encounters/${E7}/physician-draft`, { method: 'PUT', token: prov, body: { source_draft_version: before8.source_draft_version, expected_revision: before8.revision, request_id: crypto.randomUUID(),
    content: { ...before8.content, findings: { ...before8.content.findings, plan_text: 'changed in another window' } }, review_decisions: before8.review_decisions.map(({ item_id, decision, fingerprint }) => ({ item_id, decision, fingerprint })) } });
  await page.click('[data-testid=confirm-sign]'); await page.waitForTimeout(2500);
  s = await screen();
  check(status(E7).status !== 'signed' && status(E7).signed_notes == 0 && !s.ready, `S8: a newer version saved elsewhere while the dialog was open: nothing signed, NOT ready ("${s.reason}")`);

  // ---- Scenario 9 (review round 3): a missing assessment with otherwise VALID billing can never be "Ready" ---------------------------------
  // (the earlier missing-assessment test had no code either, so the billing blocker hid a second defect: the assessment blocker was dropped
  //  from both inputs of readinessOf whenever the server sent its "required" item together with assessment_missing)
  const surfaces = async (tag, wantReady) => {   // every place that says "ready" or "not ready", read at once
    const x = await page.evaluate(() => ({ ready: !!document.querySelector('[data-testid=ready]'), reason: document.querySelector('[data-testid=blocked-reason]')?.textContent ?? '',
      title: document.querySelector('[data-testid=review-title]')?.textContent ?? '', signDisabled: document.querySelector('[data-testid=review-sign]')?.disabled === true,
      text: document.querySelector('[data-testid=workspace]').innerText, reqs: document.querySelectorAll('[data-testid=requirement],[data-testid=review-item][data-open=true]').length }));
    if (wantReady) check(x.ready && !x.signDisabled && !/to resolve|Needs you|Before signing/.test(x.reason + x.title), `${tag}: ready on every surface (action bar, title, button)`);
    else check(!x.ready && x.signDisabled && !/Ready to sign/.test(x.text) && !/Nothing flagged/.test(x.text) && /to resolve before signing/.test(x.reason) && x.reqs >= 1 && !/^Review complete|Nothing flagged/.test(x.title),
      `${tag}: NOT ready on every surface: action bar "${x.reason}", title "${x.title}", Review & sign disabled, no "Ready to sign" anywhere`);
    return x;
  };
  const dialogRefused = async (tag) => { const n0 = signPosts.length; await page.click('[data-testid=review-sign]', { force: true, timeout: 1500 }).catch(() => {});
    check(signPosts.length === n0 && await page.locator('[data-testid=sign-dialog]').count() === 0, `${tag}: the disabled Review & sign opens no dialog and sends nothing`); };
  const E9 = await mkE('assessment removed'); await open(E9); await structure(ROUTINE); await ready();
  await surfaces('S9 valid draft', true);
  check(await page.locator('#f-assessment_text').inputValue() === 'cataract OU', 'S9: the draft has an assessment and the valid code H25.13');
  await page.fill('#f-assessment_text', ''); await page.locator('#f-assessment_text').blur(); await saved(); await page.waitForTimeout(900);
  const rv9 = (await api(`/encounters/${E9}/physician-draft`, { token: prov })).review;
  check(rv9.assessment_missing === true && rv9.open_items.some((i) => i.kind === 'required' && i.field === 'assessment_text'), 'S9: the REAL server review reports assessment_missing AND the required item together (the reviewer\'s case)');
  check(await page.locator('#extras [data-testid=remove-dx]').count() + await page.locator('[data-testid=no-dx]').count() >= 0 && !/is needed to bill|Add at least one ICD-10/.test(await page.innerText('[data-testid=workspace]')), 'S9: billing is valid (no billing requirement is shown): only the assessment is missing');
  let x9 = await surfaces('S9 assessment removed, billing valid', false);
  check(/Write assessment/.test(await page.innerText('[data-testid=review]')) && /1 item to resolve before signing\./.test(x9.reason), `S9: one blocker, with a "Write assessment" action ("${x9.reason}")`);
  await dialogRefused('S9');
  await page.click('[data-testid=fix-assessment]');
  check(await page.evaluate(() => document.activeElement?.id) === 'f-assessment_text', 'S9: "Write assessment" puts the cursor in the assessment field');
  await page.fill('#f-assessment_text', '  \n  '); await page.locator('#f-assessment_text').blur(); await saved(); await page.waitForTimeout(900);
  await surfaces('S9 whitespace-only assessment', false);
  await page.fill('#f-assessment_text', 'cataract OU'); await page.locator('#f-assessment_text').blur(); await saved(); await ready();
  await surfaces('S9 assessment restored', true);
  await signNow(); check(status(E9).status === 'signed' && status(E9).signed_notes == 1, 'S9: signed once after the assessment was written back');

  // ---- Scenario 10: synthetic server reviews through the REAL component (what the independent reviewer did), incl. delays ----------------
  const E10 = await mkE('synthetic reviews'); await open(E10); await structure(ROUTINE); await ready();
  let mutate = null, hold = null;
  await page.route(/\/api\/encounters\/[^/]+\/physician-draft$/, async (route) => {
    if (hold && route.request().method() === 'PUT') await hold;
    const r = await route.fetch(); const body = await r.json(); if (mutate && body.review) mutate(body.review); await route.fulfill({ response: r, json: body }); });
  const REQ = { item_id: 'required:assessment_text', kind: 'required', field: 'assessment_text', message: 'an assessment is required before signing', blocking: true, fingerprint: 'x', actions: [], category: 'finding' };
  // a: the flag WITHOUT any item while the text looks filled (the server is the authority on what it last reviewed)
  mutate = (rv) => { rv.assessment_missing = true; rv.open_items = rv.open_items.filter((i) => i.field !== 'assessment_text'); };
  await page.fill('#f-plan_text', 'return 1 year, dilated'); await page.locator('#f-plan_text').blur(); await saved(); await page.waitForTimeout(900);
  await surfaces('S10a flag without an item', false);
  check(/Write an assessment|Write assessment/.test(await page.innerText('[data-testid=review]')), 'S10a: a clinical requirement with a "Write assessment" action is shown');
  // b: flag AND the required item together, text really empty (the reviewer\'s exact response)
  mutate = null;
  await page.fill('#f-assessment_text', ''); await page.locator('#f-assessment_text').blur(); await saved(); await page.waitForTimeout(900);
  await surfaces('S10b flag + required item, text empty', false);
  // c: delayed server review after the correction: not ready while it is awaited, ready only when the current review arrives
  let release; hold = new Promise((r) => { release = r; });
  await page.fill('#f-assessment_text', 'cataract OU'); await page.locator('#f-assessment_text').blur(); await page.waitForTimeout(1800);
  let r10 = await page.evaluate(() => ({ ready: !!document.querySelector('[data-testid=ready]'), reason: document.querySelector('[data-testid=blocked-reason]')?.textContent ?? '', signDisabled: document.querySelector('[data-testid=review-sign]')?.disabled === true }));
  check(!r10.ready && r10.signDisabled, `S10c: the correction is typed but the server has not re-reviewed it: NOT ready ("${r10.reason}")`);
  release(); hold = null; await saved(); await ready(); await surfaces('S10c after the current review arrived', true);
  // d: a required assessment arrives while the sign dialog is open (another window removed it): nothing can be signed
  await page.click('[data-testid=review-sign]'); await page.waitForSelector('[data-testid=confirm-sign]');
  const w10 = (await api(`/encounters/${E10}/physician-draft`, { token: prov })).working;
  await api(`/encounters/${E10}/physician-draft`, { method: 'PUT', token: prov, body: { source_draft_version: w10.source_draft_version, expected_revision: w10.revision, request_id: crypto.randomUUID(),
    content: { ...w10.content, findings: { ...w10.content.findings, assessment_text: '' } }, review_decisions: w10.review_decisions.map(({ item_id, decision, fingerprint }) => ({ item_id, decision, fingerprint })) } });
  const n10 = signPosts.length; await page.click('[data-testid=confirm-sign]'); await page.waitForTimeout(2500);
  check(status(E10).status !== 'signed' && status(E10).signed_notes == 0, 'S10d: assessment removed elsewhere while the dialog was open: nothing signed');
  check(!(await page.evaluate(() => !!document.querySelector('[data-testid=ready]'))), 'S10d: and the screen does not say "Ready to sign"');
  await page.unroute(/\/api\/encounters\/[^/]+\/physician-draft$/);

  check(page.errs.length === 0, 'no page errors (' + page.errs.join('; ') + ')');
  await browser.close();
  console.log(`ALL OK (readiness real, ${count} checks)`);
})().catch((e) => { console.error(e); process.exit(1); });
