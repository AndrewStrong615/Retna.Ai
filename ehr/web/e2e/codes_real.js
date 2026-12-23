// Real-stack check of the diagnosis box, the visit code and a missed procedure (components/encounter/Codes.tsx, backend/app/diagnosis_search.py).
//  1. a note without a diagnosis: the match for today's assessment stands ready, ONE press and no typing makes it ready to sign; nothing is filed before that press;
//  2. another press gives it back; words, the start of a code, and a code with its own name can be typed; Enter takes a code only when there is no doubt;
//  3. a code list that cannot be reached says so, and works again after "Try again";
//  4. vision and pressure do not stand twice, no grey database lines; the visit code is a choice; a missed procedure asks for its eye, choosing alone adds nothing;
//  5. all of it is in the signed note and on the claim, held for the biller. Desktop, then an upright iPad.
// Synthetic patients only. Run: E2E_REBUILD=1 E2E_SCRIPTS=codes_real.js bash e2e/real_stack.sh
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
  const visit = async () => {
    const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Cody', last_name: 'Coded' + crypto.randomBytes(3).toString('hex'), dob: '1956-03-09', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' } });
    const e = (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id;
    await api(`/encounters/${e}/findings`, { method: 'PUT', token: prov, body: { va_cc_od: '20/25', va_cc_os: '20/40', iop_od: 14, iop_os: 15 } });
    return e;
  };
  const SAY = 'Vitreous OS Weiss ring. Macula OU flat. Assessment: Acute posterior vitreous detachment left eye without retinal tear. Plan: return 6 weeks.';
  const browser = await chromium.launch(); let page;
  try {
    for (const [name, viewport] of [['desktop', { width: 1366, height: 900 }], ['ipad', { width: 820, height: 1180 }]]) {
      console.log('--- ' + name);
      const ctx = await browser.newContext({ viewport, hasTouch: name === 'ipad' }); page = await ctx.newPage(); const errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
      await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
      await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
      const E = await visit(); await page.goto(`${WEB}/visit?id=${E}`); check(await visitScreen(page) === 'workspace', 'the new visit screen');
      const t = (id) => page.getByTestId(id), card = page.locator('.dxcard'), offer = (code) => card.locator(`[data-code="${code}"]`), search = card.getByTestId('dx-search'), sign = t('review-sign');
      const chosen = async () => (await page.locator('#extras .sumv').innerText());
      const signable = () => page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; });
      await page.fill('#tx', SAY); await t('structure').click(); await offer('H43.812').waitFor();
      check(/^\+/.test((await offer('H43.812').innerText()).trim()) && !/H43/.test(await chosen()) && await sign.isDisabled(), '1. the match stands ready and nothing is filed: the visit cannot be signed yet');
      check(await card.locator('.dxrow').first().getAttribute('data-code') === 'H43.812' && /Acute posterior vitreous detachment/.test(await t('today-assessment').innerText()), "1. the first row is the code for today's assessment");
      check(!await page.locator('#extras').evaluate((d) => d.open), '1. the codes section stays closed: one place to pick, not two');
      check(!/vitreous_os|Note:/.test(await t('review').innerText()), '4. no database words in the review');
      check(!/pressure|Vision|mmHg/i.test(await t('exam').innerText()), '4. vision and pressure do not stand a second time in the exam');
      check(/20\/40/.test(await page.locator('[data-testid=workspace], main').first().innerText()), '4. they do stand on the eye cards');
      if (process.env.E2E_SHOTS) await page.screenshot({ path: `${SHOTS}/codes_${name}_1_ready.png`, fullPage: false });
      await offer('H43.812').dblclick(); await signable();
      check(await offer('H43.812').getAttribute('aria-pressed') === 'true' && /H43\.812/.test(await chosen()), '1. ONE press and nothing typed: the code is on the note, eye included, and it can be signed (a double click is one press)');
      await offer('H43.812').click(); await page.waitForFunction(() => document.querySelector('[data-testid=review-sign]').disabled);
      check(!/H43/.test(await chosen()), '2. another press gives it back');
      await search.fill('dry eye'); await offer('H04.122').waitFor();
      check(!await offer('H04.121').count(), "2. typed words look for the eye of today's assessment");
      await search.fill('dry eye both'); await offer('H04.123').waitFor(); await search.fill('H25.1'); await offer('H25.13').waitFor(); await search.press('Enter'); await page.waitForTimeout(400);
      check(!/H25/.test(await chosen()), '2. Enter with several codes in the list takes none');
      await search.fill('h25.12'); await search.press('Enter');
      await page.waitForFunction(() => /H25\.12/.test(document.querySelector('#extras .sumv').textContent)); check(true, '2. Enter takes the code that was typed in full, also when the list has not answered yet');
      await search.fill('H99.9'); await card.getByText('Not in the list of eye codes').waitFor(); await search.fill('H99.9 Invented thinning, left eye'); await offer('H99.9').click();
      check(/OS/.test(await offer('H99.9').innerText()) && /H99\.9/.test(await chosen()), '2. a code that is not on the list is taken with the name typed after it');
      await offer('H99.9').click();
      await search.fill('pseudophakia right eye'); await offer('Z96.1').click(); await search.fill('Z96.1'); await search.press('Enter'); await page.waitForTimeout(700);
      await search.fill('pseudophakia right eye'); await page.waitForTimeout(700); check(await offer('Z96.1').getAttribute('aria-pressed') === 'true', '2. the bare code and Enter leave the eye that is on the note'); await offer('Z96.1').click();
      await page.route('**/api/diagnosis-codes', (r) => r.abort()); await search.fill('chalazion'); await card.getByText('could not be reached').waitFor();
      await search.fill('H99.8 Other thinning, right eye'); await card.getByText('could not be reached').waitFor(); await offer('H99.8').click(); check(/H99\.8/.test(await chosen()), '3. meanwhile a code can be typed with its name'); await offer('H99.8').click(); await search.fill('chalazion'); await card.getByText('could not be reached').waitFor();
      await page.unroute('**/api/diagnosis-codes'); await card.getByText('Try again').click(); await offer('H00.14').waitFor(); check(true, '3. a list that cannot be reached says so and comes back');
      await search.fill(''); await offer('H43.812').click(); await t('dx-close').click(); check(await card.count() === 0, '1. "Done" puts the card away');
      await page.locator('#extras > summary').click(); await t('visit-code').selectOption('92014'); await t('add-service-code').selectOption('66821');
      check(!/66821/.test(await chosen()), '4. a procedure waits for its eye'); await t('add-service-LT').click();
      await t('add-service-code').selectOption('66821'); check(await t('add-service-LT').isDisabled() && await t('add-service-50').isDisabled() && await t('add-service-RT').isEnabled(), '4. the same side cannot be billed twice');
      await t('add-service-code').focus(); await t('add-service-code').selectOption('92134'); await page.waitForTimeout(300); check(!/92134/.test(await chosen()), '4. choosing a test does not bill it (the arrow keys walk through the list)'); await t('add-service-test').click(); check(await t('add-service-code').evaluate((e) => e === document.activeElement), '4. the keyboard stays at the list'); await page.waitForFunction(() => /66821-LT.*92134/.test(document.querySelector('#extras .sumv').textContent)); check(!await t('add-service-LT').count(), '4. a test needs no eye');
      if (process.env.E2E_SHOTS) { await page.locator('#extras').scrollIntoViewIfNeeded(); await page.screenshot({ path: `${SHOTS}/codes_${name}_2_section.png` }); }
      for (let i = 0; i < 8 && await sign.isDisabled(); i++) { await page.locator('[data-testid=review-item][data-open=true] [data-testid=confirm-item]').first().click({ timeout: 4000 }).catch(() => {}); await page.waitForTimeout(700); }
      await signable(); await sign.click(); check(/92014/.test(await page.locator('[role=dialog]').innerText()), '5. the signing window lists the codes'); await t('confirm-sign').click(); await t('signed-banner').waitFor();
      const [status, cpt, icd] = psql(`SELECT clearinghouse_status, (SELECT string_agg(x->>'code' || coalesce('-' || (x->'modifiers'->>0), ''), ' ' ORDER BY x->>'code') FROM jsonb_array_elements(cpt_codes) x), (SELECT string_agg(x->>'code', ' ' ORDER BY x->>'code') FROM jsonb_array_elements(icd10_codes) x) FROM billing_claims WHERE encounter_id = '${E}'`).split('|');
      check(status === 'review' && cpt === '66821-LT 92014 92134' && icd === 'H25.12 H43.812', `5. the claim holds what was picked and waits for the biller: ${status} ${cpt} ${icd}`);
      check(/20\/40/.test(await page.locator('[data-testid=signed-note], main').first().innerText()), '5. vision still stands in the signed note');
      check(!errs.length, 'no page error ' + errs.join(' | ')); await ctx.close();
    }
  } catch (e) { if (page) await page.screenshot({ path: '/tmp/codes_fail.png', fullPage: true }).catch(() => {}); console.error(e.message.slice(0, 1500)); process.exitCode = 1; } finally { await browser.close(); }
})();
