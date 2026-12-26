// Real-stack check of the visit assistant at the door (components/encounter/Recap.tsx, backend/app/recap.py), built with NEXT_PUBLIC_ASSISTANT=1:
//  1. off: nothing is looked up. On: what is different since the last visit stands above it, dated;
//  2. a corrected measurement takes its line away; no answer from the server is said, with one button; nothing found = no box;
//  3. a drug that needs a yearly test with none on file (backend/app/watching.py) is one line of its own;
//  4. it is gone once there is a note, and none of it is in the note.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=recap_real.js bash e2e/real_stack.sh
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
    const email = `rc-${crypto.randomBytes(3).toString('hex')}-${seeded}`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded), r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example'), PROV = own('provider@demo.example');
  const person = async (first) => (await api('/patients?confirm_new=true', { token: prov, body: { first_name: first, last_name: 'Recap' + crypto.randomBytes(3).toString('hex'), dob: '1951-06-03' } })).patient_id;
  const past = new Date(Date.now() - 45 * 864e5).toISOString().slice(0, 10), day = new Date(past).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
  const visit = async (pid, body, on) => { const e = (await api('/encounters', { token: prov, body: { patient_id: pid, ...(on && { date_of_service: on }) } })).encounter_id; await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body }); return e; };
  const sign = async (e, transcript) => { const n = await api(`/encounters/${e}/process`, { token: prov, body: { transcript } }); await api(`/encounters/${e}/sign`, { token: prov, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) }); };
  const P = await person('Rita'), Q = await person('Quinn'), IF = 'If the pressure is above 24 next visit, start timolol.';
  await sign(await visit(P, { iop_od: 16, iop_os: 15 }, past), `Lens OD 3+ nuclear sclerosis. Assessment: cataract OD. Plan: observe. ${IF}`);
  await sign(await visit(Q, { iop_od: 16, iop_os: 15 }, past), 'Lens OD 3+ nuclear sclerosis. Assessment: cataract OD. Plan: observe.');
  await api(`/patients/${P}/allergies`, { token: tech, body: { substance: 'sulfa', reaction: 'hives' } });
  await api(`/patients/${P}/medications`, { token: tech, body: { name: 'Pred Forte', sig: 'four times a day', eye: 'OD' } });
  const E = await visit(P, { iop_od: 29, iop_os: 15 }), F = await visit(Q, { iop_od: 17, iop_os: 15 });
  const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: 'UTC' })).newPage(), errs = [], asked = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('request', (r) => { if (/\/recap$/.test(r.url())) asked.push(r.url()); }); page.on('dialog', (d) => d.accept());
  const shot = async (name) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${name}.png` }); } };
  const box = page.getByTestId('recap'), lines = () => page.getByTestId('recap-line').allInnerTexts(), open = async (e) => { await page.goto(`${WEB}/visit?id=${e}`); await page.getByTestId('dictation').waitFor(); };
  try {
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    await open(E); await page.waitForTimeout(1200); check(!asked.length && !(await box.count()), 'off: nothing is looked up');
    await assistant(page, 'screen'); await box.waitFor();
    const l = await lines(); console.log('    ' + l.join('\n    '));
    check(l.length === 2 && l[0].startsWith(`OD Pressure 29, was 16 on ${day}`) && /On the chart: Pred Forte \(steroid\) added to the list today/.test(l[0]) && l[1] === 'Added to the allergies: sulfa (today)', 'on: the pressure with what the chart holds since, and what was added, each once and with its day');
    check(await page.evaluate(() => document.querySelector('[data-testid=recap]').getBoundingClientRect().bottom <= document.querySelector('.last').getBoundingClientRect().top), 'it stands above the last visit'); await shot('recap');
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); await box.scrollIntoViewIfNeeded(); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `fits a screen ${w} wide`); await shot('recap-' + w); }
    await page.setViewportSize({ width: 1440, height: 1000 });

    // the technician measured again: the old line does not stay
    await api(`/encounters/${E}/findings?confirm=true`, { method: 'PUT', token: tech, body: { iop_od: 17 } });
    await page.waitForTimeout(5200);      // lib/useReturn.ts: not more often than every five seconds
    let slow = 0; await page.route('**/recap', async (r) => { slow++; await new Promise((f) => setTimeout(f, 4000)); await r.continue(); });
    await page.evaluate(() => { dispatchEvent(new Event('blur')); dispatchEvent(new Event('focus')); document.dispatchEvent(new Event('visibilitychange')); });
    await page.getByText('17', { exact: true }).first().waitFor(); await page.waitForTimeout(400);
    check(!(await page.locator('[data-kind=pressure]').count()), 'measured again: the line about the old number goes at once'); await page.getByTestId('recap-line').first().waitFor(); check(slow === 1, 'and the rest comes with the new answer'); await page.unroute('**/recap');
    await box.waitFor(); check(!(await page.locator('[data-kind=pressure]').count()) && (await lines()).length === 2 && (await lines()).some((x) => x.startsWith('Added to the medication list: Pred Forte')), 'measured again and normal: its lines are gone');

    // over the years: a drug that needs a yearly test, and none on file; gone when a scan of that kind was stored
    const day2 = new Date(Date.now() - 2300 * 864e5), H = await visit(Q, { iop_od: 17 }), watch = page.locator('[data-kind=watch]');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO medications (clinic_id, patient_id, name, sig, erx_status, source, recorded_at) SELECT clinic_id, patient_id, 'Plaquenil 200 mg', 'twice a day', 'n/a', 'patient', '${day2.toISOString()}' FROM patients WHERE patient_id = '${Q}'`]);
    await open(H); await watch.waitFor(); const years = day2.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' });
    check((await watch.innerText()) === `Plaquenil 200 mg on the medication list at least since ${years}. Stored scans, exams and billed tests here: no OCT of the macula or visual field` && /Over the years/.test(await box.innerText()), 'over the years: what the list and the images hold, with its day'); await shot('recap-years');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `UPDATE medications SET status = 'stopped', stopped_at = now(), stopped_reason = 'x' WHERE patient_id = '${Q}'`]);
    await page.reload(); await page.getByTestId('dictation').waitFor(); await page.waitForTimeout(1200); check(!(await watch.count()), 'the drug was stopped: no line'); await open(E); await page.getByTestId('recap-line').first().waitFor();

    // no answer
    await page.route('**/recap', (r) => r.abort()); await page.reload(); const again = box.getByRole('button', { name: 'Try again' }); await again.waitFor({ timeout: 40000 });
    check((await lines()).length === 0 && /could not be looked up/.test(await box.innerText()), 'no answer: said so, nothing else'); await page.unroute('**/recap'); await again.click(); await page.getByTestId('recap-line').first().waitFor(); check(true, 'Try again brings it');

    // the note
    await page.locator('#tx').fill('Cornea clear both eyes. Lens OD 3+ nuclear sclerosis. Assessment: cataract OD. Plan: observe.'); await page.getByTestId('structure').click(); await page.locator('[data-stage=note]').waitFor();
    check(!(await box.count()), 'with a note it is gone'); const note = JSON.stringify((await api(`/encounters/${E}`, { token: prov })).notes); check(!/sulfa|Added to/.test(note), 'and none of it is in the note');

    // a colleague who opens the visit is told nothing, and sees no error
    const G = await visit(P, { iop_od: 29 }), n = asked.length; execFileSync('psql', [OWNER, '-q', '-c', `ALTER TABLE encounters DISABLE TRIGGER USER; UPDATE encounters SET provider_id = (SELECT user_id FROM users WHERE email = 'provider@demo.example') WHERE encounter_id = '${G}'; ALTER TABLE encounters ENABLE TRIGGER USER`]);
    await open(G); await page.waitForTimeout(1200); check(asked.length === n && !(await box.count()), "somebody else's visit: nothing is looked up, no error");
    await open(F); await page.waitForResponse((r) => /\/recap$/.test(r.url())).catch(() => {}); await page.waitForTimeout(400); check(!(await box.count()), 'nothing found: no box');
    check(!errs.length, 'no page errors ' + errs.join());
    console.log('ALL PASSED');
  } catch (e) { await shot('recap-failed'); console.log(await page.locator('body').innerText().catch(() => '')); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
