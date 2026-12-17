// Billing / signing readiness on the REAL stack (flag-on build, server working drafts): permanent regressions for the defect an independent
// reviewer reproduced twice ("Nothing flagged" + "Ready to sign" + "Fix before signing: at least one ICD-10 diagnosis is needed to bill",
// Review & sign enabled, the server refusing with 422 and the screen still saying "Ready to sign" afterwards).
//   NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_DRAFT_API=1 E2E_REBUILD=1 E2E_SCRIPTS=encounter_readiness_real.js bash e2e/real_stack.sh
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
  const ready = () => page.waitForSelector('[data-testid=ready]', { timeout: 20000 });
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
  check(await page.locator('[data-testid=pick-dx]').first().isVisible(), 'S1: a code from the chart problem list is offered (one explicit click, nothing inserted by itself)');
  check(JSON.parse(JSON.stringify(sql(`SELECT content->'billing'->'icd10_codes' AS c FROM physician_drafts WHERE encounter_id = ${lit(E1)}`)[0]?.c ?? [])).length === 0, 'S1: nothing was added to the saved draft without the physician');
  await page.locator('[data-testid=requirement] [data-testid=pick-dx]').first().click(); await saved();
  await ready(); s = await screen();
  check(s.ready && !s.signDisabled && s.reqs.length === 0, 'S1: after choosing H35.3132 the requirement is gone and it is ready to sign (re-evaluated after the edit)');
  await page.screenshot({ path: `${SHOTS}/readiness_2_dry_amd_fixed.png` });
  await signNow();
  check(status(E1).status === 'signed' && status(E1).signed_notes == 1 && /H35\.3132/.test(signedCodes(E1)), 'S1: signed once, with the code the physician chose');

  // ---- Scenario 1b: same, the physician types a code instead ------------------------------------------------------------------
  const E1b = await mkE('dry AMD typed'); await open(E1b); await structure(DRY_AMD);
  await page.click('[data-testid=add-dx-open]');
  check(await page.waitForFunction(() => document.activeElement?.id === 'add-dx-code', null, { timeout: 3000 }).then(() => true).catch(() => false), 'S1b: "Enter a code" puts the cursor in the code box');
  await page.keyboard.type('h35.3131'); await page.fill('[data-testid=add-dx-desc]', 'Nonexudative AMD, bilateral, early dry stage');
  await page.click('[data-testid=add-dx]'); await saved(); await ready();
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
  await page.fill('#f-plan_text', 'return 1 year, dilated exam'); await page.locator('#f-plan_text').blur(); await saved(); await ready();
  s = await screen();
  check(s.ready && await page.locator('[data-testid=recheck-item]').count() === 1, 'S3: after an edit the refusal is listed as "checked again when you sign" and no longer blocks a corrected draft');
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

  check(page.errs.length === 0, 'no page errors (' + page.errs.join('; ') + ')');
  await browser.close();
  console.log(`ALL OK (readiness real, ${count} checks)`);
})().catch((e) => { console.error(e); process.exit(1); });
