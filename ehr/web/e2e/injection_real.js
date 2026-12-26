// Real-stack check of the assistant's look at the record before an injection ("Chart, injection check", or its button), built with NEXT_PUBLIC_ASSISTANT=1:
//  1. a sheet with the allergies, the last injection of each eye, today's pressure and the whole last plan; there is no button for a patient who never had one;
//  2. an injection in the eye that had one a short while ago is one quiet line, which goes when the eye is corrected; nothing is held up.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=injection_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const { assistant, assistantOpen } = require('./visit');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `ij-${crypto.randomBytes(3).toString('hex')}-${seeded}`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
async function api(p, { method, body, token, raw } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body || raw ? 'POST' : 'GET'), headers: { 'content-type': raw ? 'image/png' : 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: raw ?? (body && JSON.stringify(body)) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded), r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example'), PROV = own('provider@demo.example'), ago = (n) => new Date(Date.now() - n * 864e5).toISOString().slice(0, 10);
  const person = async (first) => (await api('/patients?confirm_new=true', { token: prov, body: { first_name: first, last_name: 'Needle' + crypto.randomBytes(3).toString('hex'), dob: '1944-06-03' } })).patient_id;
  const visit = async (P, body, on) => { const e = (await api('/encounters', { token: prov, body: { patient_id: P, ...(on && { date_of_service: on }) } })).encounter_id; await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body }); return e; };
  const P = await person('Irma'), old = await visit(P, { iop_od: 16, iop_os: 15 }, ago(13)), n = await api(`/encounters/${old}/process`, { token: prov, body: { transcript: 'Assessment: cataract OD. Plan: observe. Return in 2 weeks.' } });
  await api(`/encounters/${old}/sign`, { token: prov, body: { ...Object.fromEntries(['draft_version', 'findings', 'billing', 'medications', 'follow_up', 'orders'].map((k) => [k, n[k]])) } });
  await api(`/patients/${P}/allergies`, { token: tech, body: { substance: 'Povidone-iodine', reaction: 'rash' } });
  for (const [eye, days] of [['OS', 13], ['OD', 42]]) await api(`/patients/${P}/treatments`, { token: tech, body: { name: 'Intravitreal injection', eye, done_on: ago(days), drug: 'aflibercept (Eylea)' } });
  const E = await visit(P, { iop_od: 17, iop_os: 14 }), none = await visit(await person('Otto'), { iop_od: 17, iop_os: 14 });
  const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: 'UTC' })).newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
  const shot = async (name) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${name}.png` }); } };
  try {
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    await page.goto(`${WEB}/visit?id=${none}`); await page.getByTestId('dictation').waitFor(); await assistant(page, 'screen');
    await assistantOpen(page); check(!(await page.getByTestId('injection-check').count()), 'never had an injection: no button');
    await page.goto(`${WEB}/visit?id=${E}`); await assistantOpen(page); await page.getByTestId('injection-check').click();
    const sheet = page.getByTestId('record-sheet'), t = await sheet.innerText(); await shot('injection_check'); console.log('    ' + t.split('\n').slice(0, 14).join('\n    '));
    check(/Needle\w+, Irma/.test(t) && /Allergy: Povidone-iodine \(rash\)/.test(t) && /Right eye: aflibercept \(Eylea\).*6 weeks before/.test(t) && /Left eye: aflibercept \(Eylea\).*13 days before/.test(t), 'who, the allergy, and the last injection of each eye');
    check(/Pressure, right eye: 17 today/.test(t) && /cataract OD[^]*observe\. Return in 2 weeks/i.test(t), "today's pressure and the whole last plan");
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `fits a screen ${w} wide`); }
    await page.setViewportSize({ width: 1440, height: 1000 }); await page.getByTestId('record-close').click(); check(!(await sheet.count()), 'closed');

    // the other eye than the one whose turn it is
    await page.locator('#tx').fill('Assessment: wet AMD both eyes. Eylea injected OS today. Plan: return in 4 weeks.'); await page.getByTestId('structure').click(); await page.locator('[data-stage=note]').waitFor();
    const line = page.getByTestId('fact').filter({ hasText: 'injection' }); await line.waitFor(); const l = (await line.innerText()).replace(/\s+/g, ' '); await shot('injection_soon');
    check(/^Left eye, injection\. Today: one more\. On file: aflibercept \(Eylea\), 13 days before this visit/.test(l), 'the eye that had one 13 days ago: ' + l);
    check(!errs.length, 'no page errors ' + errs.join('; ')); console.log('ALL PASSED');
  } catch (e) { await shot('injection_failed'); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e.message); process.exit(1); });
