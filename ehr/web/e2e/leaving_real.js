// Real-stack check of what is still open before the patient leaves (backend/app/before_leaving.py, Differs in components/encounter/Assistant.tsx), built with NEXT_PUBLIC_ASSISTANT=1:
//  1. nothing before there is a note; with a note the lines stand under the dictation, "Seen" puts one away, and it is not spoken about;
//  2. they stand in the signing window too, hold nothing up, and go when the thing is done, also when no word of the note changes;
//  3. switched off, there is none, and nothing of it is in the signed note.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=leaving_real.js bash e2e/real_stack.sh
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
    const email = `lv-${crypto.randomBytes(3).toString('hex')}-${seeded}`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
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
  const prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example'), PROV = own('provider@demo.example');
  const P = (await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Nora', last_name: 'Leaves' + crypto.randomBytes(3).toString('hex'), dob: '1951-06-03' } })).patient_id;
  const past = new Date(Date.now() - 45 * 864e5).toISOString().slice(0, 10);
  const visit = async (body, on) => { const e = (await api('/encounters', { token: prov, body: { patient_id: P, ...(on && { date_of_service: on }) } })).encounter_id; await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body }); return e; };
  const letter = (await api(`/patients/${P}/imaging`, { token: tech, body: { kind: 'outside_report', eye: 'NA', description: 'Letter from the neurologist' } })).study_id;
  await api(`/imaging/${letter}/instances`, { token: tech, raw: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64') });
  const old = await visit({ iop_od: 16, iop_os: 15 }, past), n = await api(`/encounters/${old}/process`, { token: prov, body: { transcript: 'Lens OD 3+ nuclear sclerosis. Assessment: cataract OD. Plan: observe.' } });
  await api(`/encounters/${old}/sign`, { token: prov, body: { ...Object.fromEntries(['draft_version', 'findings', 'billing', 'medications', 'follow_up'].map((k) => [k, n[k]])), orders: [] } });
  await api(`/patients/${P}/problems`, { token: tech, body: { description: 'Primary open-angle glaucoma, bilateral, moderate stage', code: 'H40.1132', eye: 'OU' } });
  const E = await visit({ iop_od: 17, iop_os: 15, chief_complaint: 'new floaters for two days' });
  const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: 'UTC' })).newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
  const shot = async (name) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${name}.png` }); } };
  const line = page.getByTestId('leaving'), texts = () => line.evaluateAll((all) => all.map((x) => x.textContent));
  const until = async (n, msg) => { for (let i = 0; i < 60 && (await line.count()) !== n; i++) await page.waitForTimeout(100); check((await line.count()) === n, msg + ` (${n})`); };
  try {
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    await page.goto(`${WEB}/visit?id=${E}`); await page.getByTestId('dictation').waitFor(); await assistant(page, 'screen');
    const compared = page.waitForResponse((r) => /\/listen$/.test(r.url()));
    await page.locator('#tx').fill('Cornea clear both eyes. Lens OD 3+ nuclear sclerosis. Assessment: cataract OD. Plan: new glasses.'); await compared; await page.waitForTimeout(400);
    check(!(await line.count()), 'before there is a note: nothing'); await page.getByTestId('structure').click(); await page.locator('[data-stage=note]').waitFor();
    await until(3, 'with a note: what is still open'); const l = await texts(); console.log('    ' + l.join('\n    '));
    check(/new floaters for two days.*vitreous, macula, vessels and periphery are empty/.test(l[0]) && /^Letter from the neurologist: not read by a doctor yet/.test(l[1]) && /^Return visit: none can be booked/.test(l[2]), 'the floaters, the unread letter, the return visit'); await line.first().scrollIntoViewIfNeeded(); await shot('leaving');
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); await line.first().scrollIntoViewIfNeeded(); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `fits a screen ${w} wide`); await shot('leaving-' + w); }
    await page.setViewportSize({ width: 1440, height: 1000 });
    await line.nth(2).getByTestId('fact-seen').dblclick(); await until(2, '"Seen" pressed twice puts one away, not two');

    // the doctor's own reminders: below the dictation, not in the text or the note; a time of the clock is kept, and it says that nothing rings
    const mine = page.getByTestId('reminder'), text = await page.locator('#tx').inputValue(), tell = async (t, want) => { await assistantOpen(page); await page.getByTestId('ask-box').fill(t); await page.getByTestId('ask-box').press('Enter'); await page.getByTestId('answer').filter({ hasText: want }).waitFor(); };
    await tell('Remind me to look at the angle again, left eye', 'Reminder: “look at the angle again, left eye”'); await tell('remind me to give her samples before she goes', 'give her samples'); await tell('remind me to give her samples before she goes', 'give her samples');
    await tell('remind me in ten minutes to check the pressure', 'It does not ring at a time'); await page.getByTestId('reminder').last().getByTestId('reminder-done').click();
    check(await mine.count() === 2 && await page.locator('#tx').inputValue() === text, 'two reminders, each once: ' + (await mine.allInnerTexts()).join(' | ').replace(/\n+/g, ' '));
    await page.getByTestId('ask-close').click(); await mine.first().scrollIntoViewIfNeeded(); await shot('reminders'); await assistant(page, 'off'); check(await mine.count() === 2, 'turned off: a promise still stands'); await assistant(page, 'screen');
    // they are kept for the visit: leaving asks nothing, and they stand there again
    { const dictated = await page.locator('#tx').inputValue(); let asked = ''; const hear = (d) => { asked += d.message(); }; page.on('dialog', hear); await page.waitForTimeout(2500); await page.locator('a[href*="/patient"]').first().click(); await page.waitForURL(/\/patient/); await page.goBack(); await page.getByTestId('dictation').waitFor();
      await page.waitForFunction(() => document.querySelectorAll('[data-testid=reminder]').length === 2, null, { timeout: 8000 }); page.off('dialog', hear); check(!asked && /look at the angle again, left eye[^]*give her samples/.test((await mine.allInnerTexts()).join(' ')), 'left and came back: nothing was asked, both are there ' + asked); check(!dictated || await page.locator('#tx').inputValue() === dictated || !!(await page.getByTestId('note').count()), 'and the dictated words or the note'); }

    // the signing window: the same lines, and Sign is not held up by them
    const answer = async () => { for (let i = 0; i < 8 && await page.getByTestId('review-sign').isDisabled(); i++) { const b = page.locator('[data-testid^=review-item] button, [data-testid=review] button').filter({ hasText: /confirm|as filed|keep|leave/i }).first(); if (await b.count()) await b.click(); await page.waitForTimeout(500); } };
    await answer(); await page.getByTestId('review-sign').click(); await page.getByTestId('sum-leaving').waitFor(); const s = await page.getByTestId('sum-leaving').innerText();
    check(/floaters/.test(s) && /neurologist/.test(s) && !/Return visit/.test(s), 'in the signing window too, without the one that was seen'); check(/look at the angle again, left eye\s+give her samples/.test(await page.getByTestId('sum-reminders').innerText()), 'and the reminders'); check(!(await page.getByTestId('sum-facts').count()), 'and not as a difference from the chart'); await shot('leaving-sign');
    await page.keyboard.press('Escape'); await page.getByTestId('sum-leaving').waitFor({ state: 'detached' });

    await mine.first().getByTestId('reminder-done').dblclick(); check(await mine.count() === 1 && /samples/.test(await mine.innerText()), '"Done" pressed twice takes one away, not two'); await mine.getByTestId('reminder-done').click();
    // done meanwhile: the line goes
    await assistant(page, 'off'); await until(0, 'switched off: none'); await assistant(page, 'screen'); await until(2, 'on again: they are back');
    // somebody else reads the letter, no word of this note changes: the line goes from the signing window at once, and from the page when the doctor comes back to it
    await api(`/imaging/${letter}`, { method: 'PUT', token: prov, body: { interpretation: 'Read.', image_revision: (await api(`/imaging/${letter}`, { token: prov })).image_revision } });
    await answer(); await page.getByTestId('review-sign').click(); await page.getByTestId('confirm-sign').waitFor(); await page.waitForTimeout(2500); check(!/neurologist/.test(await page.getByTestId('sum-leaving').innerText()), 'read meanwhile: not in the signing window'); await page.keyboard.press('Escape');
    await until(1, 'and gone from the page'); await shot('leaving-gone');
    // (the page reads the chart again at most every 5 s) no answer for a while: what was only just true goes, and it is asked again when the doctor comes back, although no word has changed
    await page.waitForTimeout(5100); await page.route('**/api/encounters/*/listen', (r) => r.fulfill({ status: 503, body: '{}' })); await page.evaluate(() => window.dispatchEvent(new Event('focus'))); await until(0, 'no answer: nothing is claimed');
    await page.waitForTimeout(5100); await page.unroute('**/api/encounters/*/listen'); await page.evaluate(() => window.dispatchEvent(new Event('focus'))); await until(1, 'the server answers again: the line is back');
    // signed: what was not done yet still stands there, and goes with the visit
    await tell('remind me to give her the shield', 'give her the shield'); await page.getByTestId('ask-close').click(); await answer(); await page.getByTestId('review-sign').click(); await page.getByTestId('confirm-sign').click(); await page.getByTestId('signed-banner').waitFor(); check(/give her the shield/.test(await mine.innerText()), 'signed: the reminder still stands there'); await shot('reminders-signed');
    const note = JSON.stringify((await api(`/encounters/${E}`, { token: prov })).notes); check(!/angle again|samples|shield/.test(note), 'no reminder is in the note'); check(!/not read by a doctor|vessels and periphery are empty/.test(note), 'none of it is in the note'); check(!errs.length, 'no page errors ' + errs.join());
    console.log('ALL PASSED');
  } catch (e) { await shot('leaving-failed'); console.log((await page.locator('body').innerText().catch(() => '')).slice(0, 3000)); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
