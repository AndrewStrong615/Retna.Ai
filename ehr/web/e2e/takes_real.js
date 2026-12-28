// Real-stack check of "what the patient really takes" (backend/app/told_meds.py, lib/encounter/useTakes.ts, components/encounter/Takes.tsx), built with NEXT_PUBLIC_ASSISTANT=1:
//  1. dictated, the assistant OFF: one row per thing that is not so on the list, each button files exactly its row, with "Undo"; a relative, a plan and a question bring none;
//  2. told to the assistant: the words count at once, nothing waits for the signature, "Take back" takes them out again; "what is he taking?" names what was said today;
//  3. not pressed: the signing window says so in one line, and signing makes ONE technician task; "Not needed" is no task; the patient's words stand on the line at the next visit.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=takes_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { assistant, micOff, pressSign } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `tk-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const psql = (q) => execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
async function api(path, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + path, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${path} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const desk = await apiLogin('frontdesk@demo.example'), tech = await apiLogin('technician@demo.example'), prov = await apiLogin('provider@demo.example'), PROV = own('provider@demo.example');
  const last = 'Takes' + crypto.randomBytes(3).toString('hex'), P = (await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Otto', last_name: last, dob: '1951-05-19', sex: 'M' } })).patient_id;
  await api(`/patients/${P}/problems`, { token: prov, body: { code: 'H40.1131', description: 'Primary open-angle glaucoma, bilateral, mild stage', eye: 'OU' } });
  for (const [name, eye, sig] of [['Latanoprost 0.005%', 'OU', 'at bedtime'], ['Timolol 0.5%', 'OU', 'twice a day']]) await api(`/patients/${P}/medications`, { token: tech, body: { name, eye, sig } });
  const visit = async () => { const E = (await api('/encounters', { token: prov, body: { patient_id: P } })).encounter_id; await api(`/encounters/${E}/findings`, { token: tech, method: 'PUT', body: { va_cc_od: '20/25', va_cc_os: '20/30', iop_od: 17, iop_os: 18 } }); return E; };
  const list = () => psql(`SELECT coalesce(string_agg(concat_ws(' ', name, eye, sig, status, use_kind, use_words, stopped_reason), ' | ' ORDER BY recorded_at, name), '') FROM medications WHERE patient_id = '${P}'`);
  const E = await visit(), browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] }), ctx = await browser.newContext({ viewport: { width: 1360, height: 1000 }, permissions: ['microphone'] }), page = await ctx.newPage();
  page.setDefaultTimeout(12000); const errs = []; page.on('pageerror', (e) => errs.push(e.message)); fs.mkdirSync(SHOTS, { recursive: true });
  const t = (id) => page.getByTestId(id), box = page.locator('#tx'), rows = t('takes-row'), done = t('takes-done'), flat = async (l) => (await l.allInnerTexts()).join(' / ').replace(/\s+/g, ' ').trim(), row = (re) => rows.filter({ hasText: re });
  const until = async (ok, what) => { for (let i = 0; i < 90; i++) { if (await ok()) return; await page.waitForTimeout(100); } throw new Error(`FAILED (waited): ${what} · rows: ${await flat(rows)} · done: ${await flat(done)} · list: ${list()}`); };
  const shot = (n) => page.screenshot({ path: `${SHOTS}/${n}.png` });
  const tell = async (s) => { await t('ask-box').fill(s); await t('ask-box').press('Enter'); await page.waitForTimeout(900); };
  try {
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));

    // ---- 1. dictated, the assistant off
    await page.goto(`${WEB}/visit?id=${E}`); await t('dictation').waitFor();
    await box.fill('His father takes warfarin. If the pressure is high he should use brimonidine. Does he take aspirin? He was on Plaquenil last year.'); await page.waitForTimeout(3000); check(await rows.count() === 0, 'a relative, a plan, a question and last year bring no row');
    await box.fill('He stopped the latanoprost himself two months ago because it burned. He takes tamsulosin and metoprolol. He uses timolol only in the right eye.');
    await until(async () => await rows.count() === 4, 'four rows'); const said = await flat(rows); await shot('takes-rows');
    check(/Latanoprost 0\.005%, both eyes: on the list\. Said: “He stopped the latanoprost himself two months ago because it burned”/.test(said) && /Tamsulosin: not on the list\./.test(said) && /Metoprolol: not on the list\./.test(said) && /Timolol 0\.5%, both eyes: the list says both eyes\./.test(said), 'each row says what stands on the list and what was said: ' + said);
    check(await row(/Latanoprost/).getByRole('button').count() === 3 && await t('sign-asks').count() === 0, 'take off, keep, not needed');
    await row(/Tamsulosin/).getByTestId('takes-add').click(); await until(() => /Tamsulosin NA active/i.test(list()), 'tamsulosin on the list'); await until(async () => /On the list now: Tamsulosin/.test(await flat(done)), 'and the row says so'); check((list().match(/tamsulosin/gi) ?? []).length === 1, 'pressed once, entered once');
    await done.getByTestId('takes-undo').click(); await until(() => /Tamsulosin NA stopped Entered by mistake/i.test(list()), 'undo takes it off with its reason'); await until(async () => await row(/Tamsulosin/).count() === 1, 'and the row is back');
    await row(/Latanoprost/).getByTestId('takes-not-using').click(); await until(() => /Latanoprost 0\.005% OU at bedtime active not using He stopped the latanoprost himself/.test(list()), 'the words stand on the line, which stays'); check(psql(`SELECT count(*) FROM tasks WHERE patient_id = '${P}'`) === '0', 'and nobody is told to cancel anything');
    await done.filter({ hasText: 'Latanoprost' }).getByTestId('takes-undo').click(); await until(() => /Latanoprost 0\.005% OU at bedtime active(?! not)/.test(list()), 'undo takes the words off again');
    await until(async () => await row(/Latanoprost/).count() === 1, 'the row is back'); await row(/Latanoprost/).getByTestId('takes-not-using').click(); await until(() => /active not using/.test(list()), 'pressed again');
    await row(/Timolol/).getByTestId('takes-differently').click(); await until(() => /Timolol 0\.5% OU twice a day active differently He uses timolol only in the right eye/.test(list()), 'used differently: on the line, nothing else changes');
    await page.getByText(/Not used now, said/).first().waitFor(); check(true, 'the words stand where the list stands on this page'); await shot('takes-done');

    // ---- 2. told to the assistant
    await assistant(page, 'screen'); await micOff(page).catch(() => {}); const before = await box.inputValue();
    await tell('he takes warfarin'); await row(/Warfarin/).waitFor(); check((await box.inputValue()).includes('He takes warfarin.') && await t('ready').count() === 0 && await t('told').count() === 0, 'told: it counts at once, and nothing waits for the signature');
    await tell('what is he taking?'); check(/Said today, not on the list yet: “He takes warfarin”/.test(await flat(t('answer-today'))), 'the answer names what was said today: ' + await flat(t('answer-today'))); await page.keyboard.press('Escape');
    await row(/Warfarin/).getByTestId('takes-back').click(); await until(async () => await row(/Warfarin/).count() === 0 && (await box.inputValue()).trim() === before.trim(), 'taken back: the words are gone');
    await tell('take metoprolol off his list'); await until(async () => /The medication list says so already\. Nothing was changed\./.test(await flat(t('assistant'))), 'it is not on the list'); check(await t('ready').count() === 0 && !/warfarin/i.test(await flat(t('answer-today'))), 'an instruction for the list is no search, and what was taken back is not said any more');
    for (const s of ['she lives alone', 'he had cataract surgery left eye last year in Florida', 'he cannot put drops in']) await tell(s);
    check(await t('ready').count() === 1 && /She lives alone\. He had cataract surgery left eye last year in Florida\. He cannot put drops in\. Add to your words/.test(await flat(t('ready'))), 'told in a row: ONE line, one press: ' + await flat(t('ready'))); await shot('takes-one-line'); await tell('he is pregnant'); check(((await page.locator('main').innerText()).match(/he is pregnant/gi) ?? []).length === 1, 'told while a line is open: it stands there once'); await t('ready-away').click();

    // ---- 3. the signature
    await until(async () => await row(/Tamsulosin/).count() === 1 && await row(/Metoprolol/).count() === 1, 'two are left'); await row(/Metoprolol/).getByTestId('takes-no').click(); check(await row(/Metoprolol/).count() === 0, 'not needed: the row is gone');
    await box.fill(`${await box.inputValue()} Cornea clear both eyes. Assessment: dry eye both eyes. Plan: observe. Return in 4 months.`); await t('structure').click(); await t('note').waitFor(); await page.locator('[data-testid=save-state][data-s=saved]').waitFor(); await until(async () => await row(/Tamsulosin/).count() === 1 && await rows.count() === 1, 'with a note the open row stays, the one put away does not come back');
    await page.getByRole('button', { name: /H04\.123/ }).first().click(); await t('review-sign').click(); await t('meds-check').waitFor(); const line = await flat(t('meds-check')); check(/He takes tamsulosin and metoprolol/.test(line) && !/latanoprost|timolol/.test(line), 'the window says what the technician is asked: ' + line); await shot('takes-sign');
    await pressSign(page); await until(() => psql(`SELECT status FROM encounters WHERE encounter_id = '${E}'`) !== 'in-progress', 'signed');
    const tasks = psql(`SELECT count(*), max(detail) FROM tasks WHERE patient_id = '${P}' AND title = 'Check the medication list with the patient'`); check(/^1\|/.test(tasks) && /tamsulosin/i.test(tasks) && !/Metoprolol: not/i.test(tasks), 'ONE technician task: ' + tasks.replace(/\n/g, ' '));
    const N = await visit(); await page.goto(`${WEB}/visit?id=${N}`); await t('dictation').waitFor(); await page.getByText(/Not used now, said .*He stopped the latanoprost himself/).first().waitFor(); await page.getByText(/Used differently, said .*only in the right eye/).first().waitFor(); check(true, 'at the next visit his words stand on the lines');
    if (!await t('ask-box').isVisible().catch(() => false)) await assistant(page, 'screen'); await tell('is he on latanoprost?'); await page.waitForTimeout(1200); check(/stopped the latanoprost himself/i.test(await flat(t('assistant'))), 'and the answer says so: ' + (await flat(t('assistant'))).slice(0, 400)); await shot('takes-next-visit');
    await tell('he uses latanoprost again at bedtime both eyes'); await t('takes-again').click(); await until(() => /Latanoprost 0\.005% OU at bedtime active(?! not)/.test(list()), 'he uses it again: the words are off the line');
    check(errs.length === 0, 'no page errors ' + errs.join(' | '));
    console.log('what the patient really takes: all checks passed');
  } catch (e) { await page.screenshot({ path: '/tmp/takes-failed.png', fullPage: true }).catch(() => {}); console.error('rows:', await flat(rows).catch(() => ''), '\nready:', await flat(t('ready')).catch(() => ''), '\ntext:', await box.inputValue().catch(() => ''), '\nlist:', list()); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
