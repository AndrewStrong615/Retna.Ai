// Real-stack check: "Refill all drops" and "same plan as last time" (backend/app/same_again.py, components/encounter/SameAgain.tsx).
//  1. the words are one question with rows; nothing is in the note, and it cannot be signed;
//  2. a row can be taken out; one press files exactly the ticked ones, the button says how many;
//  3. the signing window names the refills, signing makes one technician task each, the medication list stays as it is;
//  4. the next visit, "same plan as last time": the tests and the return visit of that note, with the whole old plan beside them;
//  5. a doubt ("actually ...") ticks nothing and highlights no answer; a line stopped since is never offered. Desktop, then an upright iPad.
// Synthetic patients only. Run: E2E_REBUILD=1 E2E_SCRIPTS=same_again_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen, pressSign, windowReady } = require('./visit');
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
  const visit = async (pid) => (await api('/encounters', { token: prov, body: { patient_id: pid } })).encounter_id;
  const browser = await chromium.launch();
  let page;
  try {
    for (const [name, viewport] of [['desktop', { width: 1366, height: 900 }], ['ipad', { width: 820, height: 1180 }]]) {
      console.log('--- ' + name);
      const pid = (await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Rosa', last_name: 'Again' + crypto.randomBytes(3).toString('hex'), dob: '1956-03-09', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' } })).patient_id;
      for (const m of [['Latanoprost 0.005%', 'OU', 'at bedtime'], ['Timolol 0.5%', 'OD', 'twice a day'], ['Metformin 500 mg', 'NA', 'twice a day']]) await api(`/patients/${pid}/medications`, { token: prov, body: { name: m[0], eye: m[1], sig: m[2] } });
      const ctx = await browser.newContext({ viewport, hasTouch: name === 'ipad', deviceScaleFactor: 2, locale: 'en-US' });
      page = await ctx.newPage(); const errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
      await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
      await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
      const t = (id) => page.getByTestId(id), card = page.locator('[data-testid=review-item]', { has: page.getByTestId('same-again') }), rows = card.locator('[data-testid=again-rows] li'), file = card.getByTestId('file-again');
      const flat = async (at) => (await at.innerText()).replace(/\s+/g, ' '), shot = (n) => page.screenshot({ path: `${SHOTS}/same_again_${n}_${name}.png`, fullPage: name === 'ipad' });
      const ready = () => page.waitForFunction(() => { const b = document.querySelector('[data-testid=same-again]')?.closest('[data-testid=review-item]')?.querySelector('[data-testid=confirm-item]'); return b && !b.disabled; });
      const say = async (id, plan) => {
        await page.goto(`${WEB}/visit?id=${id}`); check(await visitScreen(page) === 'workspace', 'the new visit screen'); await page.waitForSelector('#tx');
        await page.fill('#tx', 'Assessment: primary open angle glaucoma both eyes, moderate stage. Plan: ' + plan); await t('structure').click(); await t('note').waitFor(); await card.waitFor(); await ready();
      };
      const code = async () => { const first = t('dx-offer').first(); if (await t('dx-card').or(page.locator('[data-fix=add_diagnosis]')).count()) { await first.waitFor(); if (await first.getAttribute('aria-pressed') !== 'true') await first.click(); } };
      const signIt = async () => {
        await code();
        for (let i = 0; i < 6; i++) { await page.waitForTimeout(1500); const open = page.locator('[data-testid=review-item][data-open=true]'); if (!await open.count()) break; console.log('    asked too: ' + (await flat(open.first())).slice(0, 160)); await open.first().getByTestId('confirm-item').click(); }
        await page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; }); await t('review-sign').click(); await windowReady(page);
      };
      const refills = () => psql(`SELECT string_agg(title, ' | ' ORDER BY title) FROM tasks WHERE patient_id = '${pid}' AND kind = 'rx' AND status = 'open' AND title LIKE 'Refill%'`);
      const list = () => psql(`SELECT count(*), string_agg(status, ',') FROM medications WHERE patient_id = '${pid}'`), before = list();

      // ---- 1. said, shown, not filed
      const A = await visit(pid); await say(A, 'Refill all of her drops for a year. Order OCT optic nerve both eyes at the next visit. Return in 4 months.');
      check(await rows.count() === 3 && /Refill Latanoprost 0\.005% OU at bedtime/.test(await flat(card)) && /Refill Timolol 0\.5% OD twice a day/.test(await flat(card)), 'the drops of the list stand there as rows');
      check(!await rows.filter({ hasText: 'Metformin' }).locator('input').isChecked() && /not an eye drop/.test(await flat(rows.filter({ hasText: 'Metformin' }))), 'the tablet is there, not ticked, with the reason');
      check(await t('review-sign').count() === 0 || await t('review-sign').isDisabled(), 'it cannot be signed before that is answered');
      check(!/Refill Latanoprost/.test(psql(`SELECT coalesce(string_agg(content::text, ''), '') FROM physician_drafts WHERE encounter_id = '${A}'`)), 'nothing is in the note'); await shot('refills');
      check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'nothing runs off the page');
      // ---- 2. a row out and in again; the button says what it files
      check(await file.innerText() === 'Put 2 refills in the note', 'the button names what it files');
      const tim = rows.filter({ hasText: 'Timolol' }).locator('input'); await tim.click(); check(await file.innerText() === 'Put 1 refill in the note', 'a row can be taken out');
      await tim.click(); await file.click(); await page.waitForFunction(() => !document.querySelector('[data-testid=again-rows]'));
      check(await page.locator('.chip', { hasText: 'Refill' }).count() === 2, 'one press put both into the note');
      // ---- 3. the window, the tasks, the list
      await signIt(); check(await t('med-refill').count() === 2 && /Refill: Latanoprost 0\.005% OU at bedtime/.test((await t('med-refill').allInnerTexts()).join(' ')), 'the signing window names each refill'); await shot('window');
      await pressSign(page); await t('signed-note').waitFor();
      check(/latanoprost.*\|.*timolol/i.test(refills()) && refills().split('|').length === 2, 'one task for the technician per refill: ' + refills());
      check(/for a year/.test(psql(`SELECT detail FROM tasks WHERE patient_id = '${pid}' AND kind = 'rx' LIMIT 1`)), 'with the dictated words');
      check(list() === before, 'the medication list is what it was');
      // ---- 4. the next visit: the same plan
      psql(`UPDATE medications SET status = 'stopped', stopped_at = now() WHERE patient_id = '${pid}' AND name LIKE 'Timolol%'`);
      const B = await visit(pid); await say(B, 'Same plan as last time.');
      check(/Order OCT optic nerve/.test(await flat(card)) && !/Order Order/.test(await flat(card)) && /Return in 4 months/.test(await flat(rows.last())) && !/Refill Timolol/.test(await flat(card)), 'the tests and the return visit of the last note; the drop that was stopped since is no row');
      check(/Refill all of her drops for a year\. Order OCT optic nerve both eyes at the next visit\. Return in 4 months/.test(await flat(t('last-plan'))), 'the whole last plan stands beside them'); await shot('plan');
      await file.click(); await page.waitForFunction(() => !document.querySelector('[data-testid=again-rows]')); await signIt(); await pressSign(page); await t('signed-note').waitFor();
      check(psql(`SELECT count(*) FROM recalls WHERE encounter_id = '${B}'`) === '1' && psql(`SELECT count(*) FROM tasks WHERE encounter_id = '${B}' AND title LIKE '%OCT%'`) === '1', 'signed: one return visit, one test');
      // ---- 5. a doubt
      const C = await visit(pid); await say(C, 'Refill all drops. Actually, hold off on that. Return in 4 months.');
      check(await rows.locator('input:checked').count() === 0 && await file.isDisabled() && await card.locator('button.primary').count() === 0 && /hold off on that/.test(await flat(t('again-also'))), 'a correction ticks nothing, stands beside the rows, and no answer is highlighted');
      await shot('doubt'); await card.getByTestId('confirm-item').click(); await signIt(); check(await t('med-refill').count() === 0, 'left out: no refill'); await pressSign(page); await t('signed-note').waitFor();
      check(!errs.length, 'no page errors ' + errs.join(' | '));
      await ctx.close();
    }
    console.log('PASS same_again_real');
  } catch (e) { await page?.screenshot({ path: `${SHOTS}/same_again_failure.png`, fullPage: true }).catch(() => {}); throw e; }
  finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
