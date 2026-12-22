// Real-stack check, on both visit screens (e2e/visit.js): what a physician said, typed or should know is never lost in silence.
//  1. words dictated after the note was made: shown as "not in this note yet", signing waits for a decision (make the note again, or leave them out);
//  2. leaving the page asks first while such words, or an amendment, are not saved;
//  3. a visit that is not today's says its day; a correction to an OLDER visit is on the page without a press.
// Synthetic patient only. Run: NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1|0 E2E_REBUILD=1 E2E_SCRIPTS=visit_words_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `nc-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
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
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), PROV = own('provider@demo.example');
  const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Wanda', last_name: 'Words' + crypto.randomBytes(3).toString('hex'), dob: '1956-03-09', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' } });
  const visit = async () => (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id;
  const signed = async (daysAgo, transcript) => {   // an earlier visit, dated back
    const e = await visit(), n = await api(`/encounters/${e}/process`, { token: prov, body: { transcript } });
    psql(`UPDATE encounters SET date_of_service = current_date - ${daysAgo} WHERE encounter_id = '${e}'`);
    await api(`/encounters/${e}/sign`, { token: prov, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) });
    return e;
  };
  const older = await signed(200, 'Lens OS 2+ NS. Assessment: cataract OS. Plan: return 6 months.');
  await api(`/encounters/${older}/amend`, { token: prov, body: { text: 'CORRECTION: the cataract is in the RIGHT eye' } });
  await signed(100, 'Lens OD 1+ NS. Assessment: cataract OD. Plan: return 3 months.');
  const E = await visit();

  const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage(), errs = [];
  page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message));
  let leave = true; const asked = []; page.on('dialog', (d) => { asked.push(d.type()); return leave ? d.accept() : d.dismiss(); });
  try {
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    const open = async (id) => { await page.goto(`${WEB}/visit?id=${id}`); return await visitScreen(page) === 'workspace'; };
    const isNew = await open(E);
    const box = page.locator(isNew ? '#tx' : 'textarea[aria-label="Dictation"]'), make = page.locator(isNew ? '[data-testid=structure]' : 'button:has-text("tructure")');
    const sign = page.locator(isNew ? '[data-testid=review-sign]' : 'button:has-text("Review & Sign")'), more = page.locator(isNew ? '[data-testid=requirement][data-fix=dictation]' : '[data-testid=more]'), out = page.getByTestId('more-out');
    const today = () => page.locator('a:visible', { hasText: /^Today$/ }).last();      // an ordinary link off the page
    const signable = () => page.waitForFunction((n) => { const b = n ? document.querySelector('[data-testid=review-sign]') : [...document.querySelectorAll('button')].find((x) => /Review & Sign/.test(x.textContent)); return b && !b.disabled; }, isNew);

    // ---- 3. before anything is said
    const text = await page.innerText('body');
    check(/CORRECTION: the cataract is in the RIGHT eye/.test(text), 'a correction to the visit before last is on the page without a press');
    if (isNew) {
      check(await page.getByTestId('visit-day').count() === 0, "today's visit does not repeat its date");
      await page.click('summary:has-text("Earlier visits")');
      check(/return 6 months/.test(await page.innerText('[data-testid=context]')), 'and an earlier visit shows its plan');
    }

    // ---- 1. words after the note
    const FIRST = 'Lens OU 1+ NS. Assessment: cataract OU. Plan: return 1 year.';
    await box.fill(FIRST); await make.click(); await page.waitForSelector(isNew ? '[data-testid=note]' : 'text=Draft note');
    await signable(); check(await more.count() === 0, 'a note of everything that was said: nothing is asked');
    await box.fill(FIRST + '\n '); await signable(); check(await more.count() === 0, 'spaces are not words');
    await box.fill(FIRST + ' Start timolol OS twice daily.');
    await more.waitFor();
    check(/Start timolol OS twice daily/.test(await more.innerText()) && !/cataract OU/.test(await more.innerText()) && await sign.isDisabled(), 'said after the note was made: shown, and the note cannot be signed over it');
    await page.screenshot({ path: `${SHOTS}/words_${isNew ? 'new' : 'old'}.png`, fullPage: true });
    // ---- 2. leaving with them
    leave = false; asked.length = 0; await today().click().catch(() => {}); await page.waitForTimeout(300);
    check(asked.length === 1 && /visit/.test(page.url()) && /timolol/.test(await box.inputValue()), 'leaving the page asks once, and staying keeps the words');
    leave = true;
    await out.click(); await signable();
    check(await box.inputValue() === FIRST && await more.count() === 0, '"Leave these words out": the box holds what the note was made from, and it can be signed');
    await box.fill(FIRST + ' Start timolol OS twice daily.'); await more.waitFor();
    await (isNew ? page.getByTestId('more-again') : make).click();
    await more.waitFor({ state: 'detached' });
    await page.waitForFunction(() => [...document.querySelectorAll('input, textarea')].some((x) => x.id !== 'tx' && x.getAttribute('aria-label') !== 'Dictation' && /timolol/i.test(x.value)) || /timolol/i.test(document.querySelector('[data-testid=note]')?.textContent ?? ''));
    check(true, 'made again: the timolol is in the note');
    // the page loaded again: the box holds the dictation of the note, nothing is asked
    await page.waitForTimeout(2500); await open(E); await page.waitForSelector(isNew ? '[data-testid=note]' : 'text=Draft note');
    check(await more.count() === 0 && /timolol/.test(await box.inputValue()), 'opened again: the dictation is there and nothing is asked');

    // ---- a picture that is still on its way is not "no imaging"
    if (isNew) {
      await api(`/patients/${p.patient_id}/imaging`, { token: prov, body: { kind: 'oct_macula', eye: 'OD', encounter_id: E } });
      await open(E); await page.getByText('No picture has arrived yet.').waitFor();
      check(!/No imaging studies on file/.test(await page.innerText('[data-testid=imaging]')), 'a scan without a picture yet is shown as such');
    }

    // ---- 3. a visit of another day, open and signed; 2. a typed amendment
    psql(`UPDATE encounters SET date_of_service = current_date - 3 WHERE encounter_id = '${E}'`);
    const say = (d) => new Date(psql(`SELECT date_of_service FROM encounters WHERE encounter_id = '${d}'`) + 'T12:00:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
    for (const [id, what] of [[E, 'an unsigned visit'], [older, 'a signed visit']]) {
      await open(id);
      if (isNew) check((await page.getByTestId('visit-day').innerText()).includes(say(id)), `${what} of another day says which day`);
    }
    await page.fill('input[aria-label="Amendment"]', 'half an amendment');
    leave = false; asked.length = 0; await today().click().catch(() => {}); await page.waitForTimeout(300);
    check(asked.length === 1 && await page.inputValue('input[aria-label="Amendment"]') === 'half an amendment', 'an amendment that is still being typed: leaving asks first');
    leave = true;
    check(!errs.length, 'no page errors ' + errs.join(' | '));
    console.log('PASS visit_words_real');
  } catch (e) { await page.screenshot({ path: `${SHOTS}/visit_words_failure.png`, fullPage: true }).catch(() => {}); throw e; }
  finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
