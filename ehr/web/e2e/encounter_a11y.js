// Accessibility check of the physician workspace (flag-on build) with axe-core (WCAG 2.1 A/AA rules) plus a keyboard walk:
//   AXE_PATH=/path/to/axe.min.js E2E_SCRIPTS=encounter_a11y.js bash e2e/real_stack.sh
// axe-core is not a project dependency: point AXE_PATH at a copy (npm i --prefix /tmp/axe axe-core). Without it the script says so and exits 0.
// It scans the draft-with-review state, the billing-blocked state and the sign dialog, and fails on any "serious" or "critical" violation.
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const fs = require('fs');
const { freshCode } = require('./totp');

const AXE = process.env.AXE_PATH || '/tmp/axe/node_modules/axe-core/axe.min.js';
if (!fs.existsSync(AXE)) { console.log('SKIPPED: axe-core not found at ' + AXE); process.exit(process.env.AXE_PATH ? 1 : 0); }   // asked for by path = it must be there
const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const OUT = process.env.E2E_A11Y_OUT || '/tmp/a11y.json';
const PASSWORD = 'demo-password-1234';
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const secrets = {}, users = {};
function own(seeded) {
  if (!users[seeded]) {
    const email = `ax-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) { const email = own(seeded); const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token; }

(async () => {
  const browser = await chromium.launch();
  const prov = await apiLogin('provider@demo.example'), desk = await apiLogin('frontdesk@demo.example'), tech = await apiLogin('technician@demo.example');
  const P = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Axe', last_name: 'Check' + crypto.randomBytes(2).toString('hex'), dob: '1955-05-05' } });
  await api(`/patients/${P.patient_id}/allergies`, { token: desk, body: { substance: 'sulfa', reaction: 'rash' } });
  const mkE = async () => { const e = (await api('/encounters', { token: prov, body: { patient_id: P.patient_id, chief_complaint: 'check' } })).encounter_id;
    await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body: { va_sc_od: '20/30', iop_od: 15, iop_os: 16 } }); await api(`/encounters/${e}/intake-done`, { method: 'POST', token: tech }); return e; };
  const email = own('provider@demo.example');
  const page = await (await browser.newContext({ viewport: { width: 1568, height: 1003 } })).newPage();
  await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")'); await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email])); await page.click('button:has-text("Sign in")');
  await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
  const scan = async (name, include = '.ws') => { await page.addScriptTag({ path: AXE });
    const r = await page.evaluate(async (inc) => (await window.axe.run({ include: [...document.querySelectorAll(inc)] }, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] } })).violations
      .map((v) => ({ id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.length, sample: v.nodes.slice(0, 3).map((n) => n.target.join(' ')) })), include);
    return { name, violations: r }; };
  const results = [];
  const E1 = await mkE(); await page.goto(`${WEB}/visit?id=${E1}`); await page.waitForSelector('[data-testid=workspace]');
  results.push(await scan('before dictation'));
  await page.fill('#tx', 'Lens OS possible 2+ NS. Macula OD drusen. Assessment: cataract OS. Plan: return 6 months.'); await page.click('[data-testid=structure]');
  await page.waitForSelector('[data-testid=review-item]'); await page.waitForTimeout(1500);
  results.push(await scan('draft with a review item'));
  const E2 = await mkE(); await page.goto(`${WEB}/visit?id=${E2}`); await page.waitForSelector('[data-testid=workspace]');
  await page.fill('#tx', 'Macula OU drusen. Assessment: dry AMD OU. Plan: return 6 months.'); await page.click('[data-testid=structure]');
  await page.waitForSelector('[data-testid=requirement]', { timeout: 20000 }); await page.waitForTimeout(1000);
  results.push(await scan('billing requirement'));
  await page.locator('[data-testid=dx-offer][data-code="H35.3130"]').waitFor(); results.push(await scan('diagnosis codes offered')); await page.focus('[data-testid=dx-search]'); await page.keyboard.type('H35.3131');
  await page.waitForFunction(() => { const b = document.querySelectorAll('[data-testid=dx-offer]'); return b.length === 1 && !b[0].disabled; }); await page.keyboard.press('Tab'); await page.keyboard.press('Enter');
  await page.waitForSelector('[data-testid=ready]', { timeout: 20000 }); await page.click('[data-testid=review-sign]'); await page.waitForSelector('[data-testid=sign-dialog]');
  await page.evaluate(() => Promise.all(document.getAnimations().filter((x) => x.effect.getComputedTiming().endTime !== Infinity).map((x) => x.finished.catch(() => null))));   // its colours are measured once it has faded in
  results.push(await scan('sign dialog', '[data-testid=sign-dialog]'));
  // keyboard: the sign dialog takes focus, Escape closes it and focus returns to the button that opened it
  const inDialog = await page.evaluate(() => !!document.activeElement?.closest('[data-testid=sign-dialog]'));
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  const back = await page.evaluate(() => document.activeElement?.getAttribute('data-testid'));
  // keyboard: Tab from the top reaches the review panel, the exam, the assessment and the Sign button without a mouse
  await page.evaluate(() => document.activeElement?.blur()); const seen = new Set();
  for (let i = 0; i < 160; i++) { await page.keyboard.press('Tab'); const id = await page.evaluate(() => { const a = document.activeElement; return a?.getAttribute('data-testid') || a?.id || ''; }); if (id) seen.add(id); }
  const keyboard = { dialogTakesFocus: inDialog, escapeReturnsTo: back, reached: ['f-assessment_text', 'f-plan_text', 'review-sign', 'remove-dx'].filter((x) => seen.has(x)) };
  const serious = results.flatMap((r) => r.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${r.name}: ${v.id} (${v.nodes}) ${v.help} ${v.sample.join(', ')}`));
  fs.writeFileSync(OUT, JSON.stringify({ results, keyboard }, null, 2));
  console.log(JSON.stringify({ results, keyboard }, null, 2));
  if (!inDialog || back !== 'review-sign') { console.error('FAILED: dialog focus handling'); process.exit(1); }
  if (serious.length) { console.error('FAILED: serious/critical accessibility violations:\n' + serious.join('\n')); process.exit(1); }
  console.log('ALL OK (accessibility: no serious or critical WCAG 2.1 AA violations in the scanned states)');
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
