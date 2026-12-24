// Real-stack check: dictated test results (backend/app/test_results.py) from the dictation to the next visit.
//  1. nothing is written into the note by itself: one question holds every result, word for word; one whose eye was not said asks for it;
//  2. one press files the lines, with the eye that was picked; when something was said against a result it stands beside it and no answer is highlighted;
//  3. a test done today is offered for the claim, one press adds it, neither button is highlighted; "Not on the claim" adds nothing;
//  4. the signed note shows the results, and the next visit shows corneal thickness and the angle beside the target pressure. Desktop, then an upright iPad.
// Synthetic patients only. Run: NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_REBUILD=1 E2E_SCRIPTS=test_results_real.js bash e2e/real_stack.sh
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
  const visit = async (pid) => {
    pid ??= (await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Tess', last_name: 'Tests' + crypto.randomBytes(3).toString('hex'), dob: '1956-03-09', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' } })).patient_id;
    return [(await api('/encounters', { token: prov, body: { patient_id: pid } })).encounter_id, pid];
  };
  const SAID = 'Cornea clear both eyes. Pachymetry today 510 right, 515 left. Gonioscopy open to scleral spur both eyes. Schirmer 4. Topography done today, regular both eyes. Assessment: primary open-angle glaucoma both eyes. Plan: return in six months.';
  const ALL = 'Pachymetry today 510 right, 515 left. Gonioscopy open to scleral spur both eyes. Schirmer 4, left eye. Topography done today, regular both eyes.';
  const browser = await chromium.launch();
  let page;
  try {
    for (const [name, viewport] of [['desktop', { width: 1366, height: 900 }], ['ipad', { width: 820, height: 1180 }]]) {
      console.log('--- ' + name);
      const ctx = await browser.newContext({ viewport, hasTouch: name === 'ipad', deviceScaleFactor: 2 });
      page = await ctx.newPage(); const errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
      await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
      await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
      const [E, pid] = await visit(), t = (id) => page.getByTestId(id), tests = page.locator('#f-test_results');
      const open = async (id) => { await page.goto(`${WEB}/visit?id=${id}`); check(await visitScreen(page) === 'workspace', 'the new visit screen'); await page.waitForSelector('#tx'); };
      const items = (text) => page.locator('[data-testid=review-item][data-open=true]', { hasText: text });
      const steady = () => page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-item][data-open=true] [data-testid=confirm-item]'); return !b || !b.disabled; });
      const shot = (n) => page.screenshot({ path: `${SHOTS}/tests_${n}_${name}.png`, fullPage: true });
      const draft = await api(`/encounters/${E}/process`, { token: prov, body: { transcript: SAID } });
      check(!draft.findings.test_results, 'nothing is written into the draft by itself');
      await open(E); await t('note').waitFor(); const card = items('Test result: said, not in the note yet'), file = card.getByTestId('file-lines'); await card.waitFor(); await steady();

      // ---- 1. the note and the question
      check(/Pachymetry today 510 right, 515 left[^]*Gonioscopy open[^]*Schirmer 4[^]*Topography/.test(await card.innerText()) && await items('Test result').count() === 1, 'one question holds every result');
      check(/3 lines/.test(await file.innerText()) && await card.locator('.acts.even').count() === 0, 'the one without an eye waits for it');
      check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'nothing runs off the page');
      await shot('before');
      // ---- 2. one press
      await card.getByRole('button', { name: 'Left', exact: true }).click(); await file.click();
      await card.waitFor({ state: 'detached' });
      check(await tests.inputValue() === ALL, 'one press files all four word for word, with the eye that was picked');
      // ---- 3. the claim
      const offer = t('bill-test'); await offer.first().waitFor(); await steady();
      check(await offer.count() === 2 && await page.locator('.acts.even').count() === 2 && await page.locator('[data-testid=bill-test].primary').count() === 0, 'two tests of today are offered, no answer is highlighted');
      await items('(92025)').getByTestId('bill-test').click(); await items('(92025)').waitFor({ state: 'detached' }); await steady();
      await items('(76514)').getByRole('button', { name: 'Not on the claim' }).click(); await items('(76514)').waitFor({ state: 'detached' });
      await page.waitForFunction(() => !document.querySelector('[data-testid=bill-test]'));
      await shot('after');
      // ---- 4. signed, and the next visit
      const body = async () => (await api(`/encounters/${E}`, { token: prov }));
      if (await t('requirement').count()) { await t('requirement').locator('button').filter({ hasText: 'H40' }).first().click(); }
      await page.waitForFunction(() => !document.querySelector('[data-testid=review-sign]').disabled); await t('review-sign').click();
      await page.getByRole('dialog').getByRole('button', { name: /^Sign/ }).click(); await t('signed-note').waitFor();
      check(/Tests: Pachymetry today 510 right, 515 left\..*Schirmer 4, left eye\..*Topography/.test((await t('signed-tests').innerText()).replace(/\s+/g, ' ')), 'the signed note shows the results');
      const codes = await t('signed-codes').innerText(); check(/92025/.test(codes) && !/76514/.test(codes), 'the claim holds the test that was added, not the other one');
      check((await body()).findings.test_results === ALL, 'and the chart holds them');
      const [E2] = await visit(pid); await open(E2); const kept = t('kept-tests'); await kept.waitFor();
      check(/Pachymetry today 510 right, 515 left/.test(await kept.innerText()) && /Gonioscopy open/.test(await kept.innerText()) && !/Topography|Schirmer/.test(await kept.innerText()), 'the next visit shows corneal thickness and the angle, and only those');
      await shot('next');
      // ---- 5. something was said against a result
      await api(`/encounters/${E2}/process`, { token: prov, body: { transcript: 'Cornea clear both eyes. Pachymetry 520 right, 525 left. Assessment: primary open-angle glaucoma both eyes. Plan: return in six months. The technician mixed the eyes up.' } });
      await open(E2); await card.waitFor(); await steady();
      check(/also said/i.test(await card.innerText()) && /The technician mixed the eyes up/.test(await card.innerText()) && await card.locator('button.primary').count() === 0 && await card.locator('.acts.even').count() === 1, 'the doubt stands beside the result, no answer is highlighted');
      await shot('doubt');
      check(errs.length === 0, 'no script errors' + errs.join('; ')); await ctx.close();
    }
    console.log('ALL OK');
  } catch (e) { if (page) await page.screenshot({ path: `${SHOTS}/tests_failed.png`, fullPage: true }).catch(() => {}); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
