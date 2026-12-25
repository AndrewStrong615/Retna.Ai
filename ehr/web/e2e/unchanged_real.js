// Real-stack check: the patient who comes back unchanged (backend/app/unchanged.py).
//  1. the last signed exam opens on the visit page;
//  2. "exam unchanged ... except ..." offers its findings with their day; nothing is filed before the press; what was said today wins;
//  3. one press files them into empty fields, and each says since when;
//  4. "same drops": the drops of the medication list, one press into the plan; the problem list's code with its stage stands first;
//  5. the signed note keeps the origin; 6. a chain keeps the first day, and without the words nothing is offered. Desktop, then an upright iPad.
// Synthetic patients only. Run: E2E_REBUILD=1 E2E_SCRIPTS=unchanged_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen, pressSign } = require('./visit');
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
  const ago = (days) => new Date(Date.now() - days * 864e5).toISOString().slice(0, 10), words = (d) => { const x = new Date(d + 'T12:00:00'); return x.toLocaleDateString('en-US', { month: 'short', day: 'numeric', ...(x.getFullYear() !== new Date().getFullYear() && { year: 'numeric' }) }); };
  const patient = async () => (await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Una', last_name: 'Same' + crypto.randomBytes(3).toString('hex'), dob: '1956-03-09', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' } })).patient_id;
  const visit = async (pid, days) => (await api('/encounters', { token: prov, body: { patient_id: pid, ...(days ? { date_of_service: ago(days) } : {}) } })).encounter_id;
  const signedThen = async (pid, days, transcript, change = {}) => {
    const id = await visit(pid, days), n = await api(`/encounters/${id}/process`, { token: prov, body: { transcript } });
    await api(`/encounters/${id}/sign`, { token: prov, body: { ...Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])), findings: { ...n.findings, ...change }, billing: { ...n.billing, icd10_codes: [{ code: 'H40.1132', description: 'Primary open-angle glaucoma, bilateral, moderate stage', eye: 'OU' }] } } });
    return id;
  };
  const EXAM = { cornea_od: 'clear', cornea_os: 'clear', anterior_chamber_od: 'deep and quiet', anterior_chamber_os: 'deep and quiet', iris_od: 'flat', iris_os: 'flat', lens_od: '2+ nuclear sclerosis', lens_os: '1+ nuclear sclerosis', vitreous_od: 'clear', vitreous_os: 'clear',
    optic_nerve_od: 'cup to disc 0.7', optic_nerve_os: 'cup to disc 0.6', macula_od: 'flat', macula_os: 'flat', vessels_od: 'normal', vessels_os: 'normal', periphery_od: 'attached', periphery_os: 'lattice at 6 o\u2019clock' };
  const browser = await chromium.launch();
  let page;
  try {
    for (const [name, viewport] of [['desktop', { width: 1366, height: 900 }], ['ipad', { width: 820, height: 1180 }]]) {
      console.log('--- ' + name);
      const pid = await patient();
      await signedThen(pid, 150, 'Cornea clear both eyes. Assessment: primary open angle glaucoma both eyes, moderate stage. Plan: return in 4 months.', EXAM);
      for (const m of [['Latanoprost', 'OU', 'at bedtime'], ['Timolol 0.5%', 'OU', 'twice a day'], ['Metformin 500 mg', 'NA', 'twice a day']]) await api(`/patients/${pid}/medications`, { token: prov, body: { name: m[0], eye: m[1], sig: m[2] } });
      const E = await visit(pid), DAY = words(ago(150));
      const ctx = await browser.newContext({ viewport, hasTouch: name === 'ipad', deviceScaleFactor: 2, locale: 'en-US' });
      page = await ctx.newPage(); const errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
      await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
      await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
      const t = (id) => page.getByTestId(id), field = (k) => page.locator('#f-' + k), val = async (k) => await field(k).count() ? field(k).inputValue() : '';
      const card = page.locator('[data-testid=review-item]', { hasText: 'You said' }), row = (s) => card.locator(`li[data-structure=${s}]`), file = card.getByTestId('file-lines');
      const steady = () => page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-item][data-open=true] [data-testid=confirm-item]'); return b && !b.disabled; });
      const shot = (n) => page.screenshot({ path: `${SHOTS}/unchanged_${n}_${name}.png`, fullPage: name === 'ipad' });
      await page.goto(`${WEB}/visit?id=${E}`); check(await visitScreen(page) === 'workspace', 'the new visit screen'); await page.waitForSelector('#tx');

      // ---- 1. the last exam can be read before anything is said
      const last = t('last-exam'); check(await last.getAttribute('open') === null && (await last.locator('summary').innerText()).includes(DAY), 'the last exam is one press away, with its day');
      await last.locator('summary').click(); check(/Optic nerve\s*cup to disc 0\.7\s*cup to disc 0\.6/.test((await last.innerText()).replace(/\s+/g, ' ')), 'it opens on this page, eye by eye'); await shot('last');
      await last.locator('summary').click();
      // ---- 2. said, offered, not filed
      await page.fill('#tx', 'Exam unchanged from last visit except cup to disc right eye now 0.8. Assessment: primary open angle glaucoma both eyes, stable. Plan: continue same drops. Return in 4 months.');
      await t('structure').click(); await t('note').waitFor(); await card.waitFor(); await steady();
      check((await card.innerText()).includes(DAY) && await val('macula_od') === '' && await val('cornea_od') === '' && await t('review-sign').isDisabled(), 'the last exam is offered with its day; nothing is in the note, and it cannot be signed');
      check(/OD 0\.8|OD.*0\.8 · today/.test((await row('optic_nerve').first().innerText()).replace(/\s+/g, ' ')), 'what was said today stands on top, marked as today');
      check(!/0\.7/.test((await card.locator('.xlines').innerText())), 'the old cup of that eye is no line'); await shot('card');
      check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'nothing runs off the page');
      // ---- 3. one press
      const n = +(await file.innerText()).match(/\d+/)[0], shown = await card.locator('.xlines li').count(); check(n === shown, `the button counts its lines (${n})`);
      await file.click(); await page.waitForFunction(() => document.querySelector('#f-macula_od')?.value); await page.waitForFunction(() => document.querySelector('[data-testid=since-macula_od]'));
      check(await val('macula_od') === 'flat' && await val('periphery_os') === EXAM.periphery_os && await val('lens_od') === EXAM.lens_od && /0\.8/.test(await val('optic_nerve_od')) && await val('optic_nerve_os') === EXAM.optic_nerve_os, 'one press filed the last exam and today\u2019s change, each in its own eye');
      check((await t('since-macula_od').innerText()).includes(DAY) && await t('since-optic_nerve_od').count() === 0, 'what was taken over says since when; what was seen today does not');
      check(await card.count() === 0 || await card.getAttribute('data-open') === 'false', 'the question is answered');
      await field('macula_os').fill('flat, new drusen'); await field('macula_os').blur(); await page.waitForFunction(() => !document.querySelector('[data-testid=since-macula_os]'));
      check(true, 'a finding the physician changes is theirs, of today');
      // ---- 4. the drops, and the code with its stage
      check(/Latanoprost.*bedtime/.test(await t('same-drops').innerText()) && !/Metformin/.test(await t('same-drops').innerText()), '"same drops": the drops on the list, no tablets');
      await t('same-drops').getByRole('button').click(); check(/continue same drops \((?=.*Latanoprost both eyes at bedtime)(?=.*Timolol 0\.5% both eyes twice a day)[^)]*\)\. Return/i.test(await val('plan_text')) && await t('same-drops').count() === 0, 'one press writes them where the words stand');
      await shot('filed');
      const first = t('dx-offer').first(); await first.waitFor(); check(await first.getAttribute('data-code') === 'H40.1132' && /on the problem list/.test(await first.innerText()), 'the code of the problem list, with its stage, stands first');
      if (await first.getAttribute('aria-pressed') !== 'true') await first.click();
      for (let i = 0; i < 6; i++) { await page.waitForTimeout(1800); const open = page.locator('[data-testid=review-item][data-open=true]'); if (!await open.count()) break; console.log('    asked too: ' + (await open.first().innerText()).replace(/\s+/g, ' ').slice(0, 160)); await open.first().getByTestId('confirm-item').click(); }
      // ---- 5. signed
      await page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; }); await t('review-sign').click(); await pressSign(page); await t('signed-note').waitFor();
      const f = JSON.parse(psql(`SELECT row_to_json(f) FROM clinical_findings f WHERE encounter_id = '${E}'`)), c = JSON.parse(psql(`SELECT content FROM notes WHERE encounter_id = '${E}' AND kind = 'signed'`));
      check(f.macula_od === 'flat' && f.macula_os === 'flat, new drusen' && /0\.8/.test(f.optic_nerve_od), 'signed as it stood');
      check(c.unchanged.macula_od === ago(150) && !c.unchanged.macula_os && !c.unchanged.optic_nerve_od, 'the signed note keeps where each finding came from');
      await t('signed-note').getByText('unchanged since ' + DAY).first().waitFor().catch(() => {});      // the signed screen stands first, its note is read right after
      check((await t('signed-note').innerText()).includes('unchanged since ' + DAY), 'and says so'); await shot('signed');
      // ---- 6. the next visit: the day is still the one when it was really seen; and without the words nothing is offered
      const N = await visit(pid); await page.goto(`${WEB}/visit?id=${N}`); await page.waitForSelector('#tx');
      check((await (await last.locator('summary').click(), last).innerText()).includes('unchanged since ' + DAY), 'the last exam says since when');
      await page.fill('#tx', 'Cornea clear both eyes. Assessment: primary open angle glaucoma both eyes, stable. Plan: return in 4 months.'); await t('structure').click(); await t('note').waitFor(); await page.waitForTimeout(2500);
      check(await card.count() === 0 && await t('same-drops').count() === 0, 'nothing said about "unchanged": nothing offered');
      check(!errs.length, 'no page errors ' + errs.join(' | '));
      await ctx.close();
    }
    console.log('PASS unchanged_real');
  } catch (e) { await page?.screenshot({ path: `${SHOTS}/unchanged_failure.png`, fullPage: true }).catch(() => {}); throw e; }
  finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
