// Real-stack check of the assistant that listens along (lib/assistant/useListening.ts, backend/app/listen.py), built with NEXT_PUBLIC_ASSISTANT=1:
//  1. off: nothing is compared. On: what differs from this patient's chart is one quiet line, with what is on file and its day; what fits says nothing;
//  2. the line goes when the words are corrected, or with "Seen", and does not come back while the sentence grows; no answer from the server says nothing;
//  3. it holds nothing up: it stands in the signing window too, and the visit is signed all the same; none of it is in the note;
//  4. aloud there is only "please look at the screen", once, and only while the microphone hears nobody.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=listen_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const { assistant, assistantOpen } = require('./visit');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
// The room: a microphone that hears a quiet room, or somebody talking while `__talks`; everything the page plays is counted.
const ROOM = () => {
  window.__played = 0; const play = AudioBufferSourceNode.prototype.start; let own;
  AudioBufferSourceNode.prototype.start = function (...a) { if (this.context !== own) window.__played++; return play.apply(this, a); };
  navigator.mediaDevices.getUserMedia = async () => {
    own = new AudioContext(); const out = own.createMediaStreamDestination(), n = own.createBufferSource(), b = own.createBuffer(1, own.sampleRate * 2, own.sampleRate), x = b.getChannelData(0), g = own.createGain();
    for (let i = 0; i < x.length; i++) x[i] = Math.random() - 0.5; n.buffer = b; n.loop = true; g.gain.value = 0.0012; n.connect(g).connect(out); n.start();
    const voice = own.createOscillator(), v = own.createGain(); voice.type = 'sawtooth'; voice.frequency.value = 160; v.gain.value = 0; voice.connect(v).connect(out); voice.start(); let k = 0; setInterval(() => { v.gain.value = window.__talks && k++ % 4 ? 0.3 : 0; }, 120);      // syllables, not one long tone
    return out.stream;
  };
};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `ln-${crypto.randomBytes(3).toString('hex')}-${seeded}`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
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
  const p = await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Lina', last_name: 'Listens' + crypto.randomBytes(3).toString('hex'), dob: '1951-06-03' } });
  const past = new Date(Date.now() - 45 * 864e5).toISOString().slice(0, 10);
  await api(`/patients/${p.patient_id}/allergies`, { token: tech, body: { substance: 'sulfa', reaction: 'hives' } });
  const old = (await api('/encounters', { token: prov, body: { patient_id: p.patient_id, date_of_service: past } })).encounter_id;
  await api(`/encounters/${old}/findings`, { method: 'PUT', token: tech, body: { iop_od: 24, iop_os: 15 } });
  const n = await api(`/encounters/${old}/process`, { token: prov, body: { transcript: 'Lens OD 3+ nuclear sclerosis. Lens OS clear, posterior chamber implant centered. Assessment: cataract OD. Plan: observe.' } });
  await api(`/encounters/${old}/sign`, { token: prov, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) });
  const E = (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id;
  await api(`/encounters/${E}/findings`, { method: 'PUT', token: tech, body: { iop_od: 20, iop_os: 14 } });
  const browser = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] });
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, permissions: ['microphone'], timezoneId: 'UTC' })).newPage(), errs = [], asked = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('request', (r) => { if (/\/listen$/.test(r.url())) asked.push(r.postDataJSON()); }); page.on('dialog', (d) => d.accept());
  const shot = async (name) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${name}.png` }); } };
  const facts = () => page.getByTestId('fact').allInnerTexts(), box = page.locator('#tx');
  // types, and waits until that text has been compared
  const said = async (words) => { const done = page.waitForResponse((r) => /\/listen$/.test(r.url()) && r.request().postDataJSON().transcript === words); await box.fill(words); await done; await page.waitForTimeout(150); return facts(); };
  try {
    await page.addInitScript(ROOM);
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    await page.goto(`${WEB}/visit?id=${E}`); await page.getByTestId('dictation').waitFor();
    const mode = () => page.getByTestId('assistant').getAttribute('data-mode');
    await box.fill('Last pressure was 12 in the right eye.'); await page.waitForTimeout(2500); check(!asked.length, 'off: nothing is compared');
    await assistant(page, 'screen'); await page.getByTestId('fact').waitFor();
    let f = await facts(); check(f.length === 1 && /Right eye, last pressure/.test(f[0]) && /12/.test(f[0]) && /On file: 24/.test(f[0]), 'what differs from the chart is one line: ' + f[0]); await shot('listen_line');
    check((await said('Last pressure was 24 in the right eye.')).length === 0, 'corrected: the line is gone');
    check((await said('Last pressure was 12 in the right eye. Sorry, 24.')).length === 0, 'corrected in the next words: no line');
    f = await said('Last pressure was 24 in the right eye. No known drug allergies.'); check(f.length === 1 && /sulfa \(hives\)/.test(f[0]), 'an allergy that was denied: ' + f[0]);
    await page.getByTestId('fact-seen').click(); check((await facts()).length === 0, '"Seen" puts it away');
    check((await said('Last pressure was 24 in the right eye. No known drug allergies. Lids normal.')).length === 0, 'and it stays away while the dictation goes on');
    f = await said('Last pressure was 11 in the right eye.'); check(f.length === 1, 'a line stands');
    await page.route('**/api/encounters/*/listen', (r) => r.abort()); await box.fill('Last pressure was 24 in the right eye. Lids normal.'); await page.waitForTimeout(2500);
    check((await facts()).length === 0 && !await page.getByText(/did not answer|Failed to fetch/).count(), 'corrected while the server does not answer: the old line goes all the same, without a word');
    await box.fill('Last pressure was 11 in the right eye. Lids normal.'); await page.waitForTimeout(2000); await page.unroute('**/api/encounters/*/listen');
    await page.getByTestId('fact').waitFor({ timeout: 9000 }); check(true, 'the server is back: it is compared without new words');

    // the text box stays where it is when a line comes, and a line is back when the words are
    await said('Lids normal.'); const top = async () => Math.round((await box.boundingBox()).y), was = await top();
    f = await said('Last pressure was 11 in the right eye. No known drug allergies. Lids normal.'); check(f.length === 1 && await top() === was, 'a line pushes nothing away');
    await page.route('**/api/encounters/*/listen', async (r) => { if (/Iris/.test(r.request().postData())) await new Promise((ok) => setTimeout(ok, 5500)); await r.continue().catch(() => {}); });
    await box.fill('Last pressure was 11 in the right eye. No known drug allergies. Lids normal. Iris normal.'); await page.waitForTimeout(5800); await box.fill('Last pressure was 11 in the right eye. No known drug allergies. Lids normal.');
    await page.getByTestId('fact').waitFor({ timeout: 9000 }); check(true, 'the words are as before a slow answer: the line stands again'); await page.unroute('**/api/encounters/*/listen');

    // the eyes exchanged: the lens that was clear has the cataract now
    const NOTE = 'Lens OD clear, posterior chamber implant centered. Lens OS 3+ nuclear sclerosis. Assessment: cataract OS. Plan: observe.';
    f = await said(NOTE); check(f.some((x) => /Right eye, lens/.test(x) && /On file/.test(x)), 'eyes that are the other way round: ' + f.join(' | ')); await shot('listen_eyes');
    await page.getByRole('button', { name: 'Show that exam' }).first().click(); check(/3\+ nuclear sclerosis/.test(await page.getByTestId('record-sheet').innerText()), 'the exam on file opens beside it'); await page.getByTestId('record-close').click();
    await page.click('button:has-text("Make the note")'); await page.getByTestId('review-sign').waitFor({ state: 'attached' }); await page.waitForTimeout(2500);
    f = await facts(); check(f.some((x) => /Right eye, lens/.test(x)), 'the line still stands beside the note'); check(asked.at(-1).findings, 'which is compared now');
    await page.waitForFunction(() => !document.querySelector('[data-testid=review-sign]').disabled, null, { timeout: 15000 }).catch(() => { throw new Error('FAILED: it holds the signature up'); });
    await page.getByTestId('review-sign').click(); await page.getByTestId('sum-facts').waitFor(); check(/Right eye, lens/.test(await page.getByTestId('sum-facts').innerText()), 'and in the signing window'); await shot('listen_signing');
    await page.getByTestId('sign-back').click();
    // corrected a moment before Sign: the window shows the lines of the note as it is now
    await page.fill('#f-lens_od', '3+ nuclear sclerosis'); await page.fill('#f-lens_os', 'posterior chamber implant centered'); await page.locator('#f-lens_os').blur();
    await page.getByTestId('review-sign').click(); await page.getByTestId('sum-codes').waitFor(); await page.waitForTimeout(2500);
    check(!await page.getByTestId('sum-facts').count() || !/Right eye, lens|Today: "3\+/.test(await page.getByTestId('sum-facts').innerText()), 'put right a moment before: the signing window does not show the old line');
    await page.getByTestId('sign-back').click(); await page.fill('#f-lens_od', 'clear, posterior chamber implant centered'); await page.fill('#f-lens_os', '3+ nuclear sclerosis'); await page.locator('#f-lens_os').blur();
    await page.getByTestId('fact').first().waitFor(); await page.waitForTimeout(2500);

    // aloud: one short sentence that says nothing about the patient, in a pause
    await page.reload(); await page.getByTestId('dictation').waitFor(); await assistant(page, 'aloud'); await page.waitForTimeout(3500); check(await page.evaluate(() => window.__played) === 0, 'with the microphone off it says nothing');
    await page.evaluate(() => { window.__talks = true; }); await page.getByTestId('dict-toggle').click(); await page.waitForFunction(() => document.querySelector('[data-testid=dictation]').dataset.phase === 'recording', null, { timeout: 90000 });
    await page.waitForTimeout(6000); check(await page.evaluate(() => window.__played) === 0, 'while somebody speaks it waits');
    await page.evaluate(() => { window.__talks = false; }); await page.waitForFunction(() => window.__played > 0, null, { timeout: 12000 }); const once = await page.evaluate(() => window.__played); await page.waitForTimeout(6000);
    check(await page.evaluate(() => window.__played) === once && once === 1, 'then it says "please look at the screen", once');
    // "Seen" is kept for the visit, across the reload; with another allergy on file since then the same words are news
    await page.fill('#f-assessment_text', 'Cataract OS. No known drug allergies.'); await page.locator('#f-assessment_text').blur(); await page.waitForTimeout(3000); check(!(await facts()).some((x) => /sulfa/.test(x)), 'the allergy line that was put away before the reload stays away');
    await page.fill('#f-assessment_text', 'Cataract OS'); await page.locator('#f-assessment_text').blur(); await api(`/patients/${p.patient_id}/allergies`, { token: tech, body: { substance: 'penicillin', reaction: 'rash' } }); await page.waitForTimeout(3000);
    await page.fill('#f-assessment_text', 'Cataract OS. No known drug allergies.'); await page.locator('#f-assessment_text').blur(); await page.waitForFunction(() => window.__played === 2, null, { timeout: 20000 }); check(true, 'a new line later is announced too');
    await page.fill('#f-assessment_text', 'Cataract OS'); await page.locator('#f-assessment_text').blur(); await page.waitForTimeout(2500); await page.getByTestId('dict-toggle').click();
    await page.waitForFunction(() => !/recording|finalizing|loading/.test(document.querySelector('[data-testid=dictation]').dataset.phase), null, { timeout: 60000 });

    // the pretend voice says no words: what the engine made of it is a mark ("words missing"), kept with the visit within two seconds, and rightly holds the signature. The doctor leaves it out
    await page.waitForTimeout(2500); await page.fill('#tx', ''); await page.waitForTimeout(2500); check(!await page.getByTestId('heard-missing').count(), 'what was heard of the pretend voice is left out');
    await page.goto(`${WEB}/visit?id=${E}`); await page.getByTestId('review-sign').waitFor({ state: 'attached' }); await page.waitForFunction(() => !document.querySelector('[data-testid=review-sign]').disabled, null, { timeout: 15000 });
    await page.getByTestId('review-sign').click(); await page.getByTestId('sum-codes').waitFor(); await page.waitForTimeout(1500); await page.getByRole('dialog').getByRole('button', { name: /^Sign/ }).click(); await page.getByTestId('signed-banner').waitFor({ timeout: 20000 });
    const note = JSON.stringify((await api(`/encounters/${E}`, { token: prov })).notes); check(!/On file|last pressure|Differs/i.test(note), 'signed all the same, and nothing of it is in the note');
    check(!errs.length, 'no page error ' + errs.join('; '));
  } catch (e) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: SHOTS + '/listen_failed.png' }).catch(() => {}); console.log(await page.locator('.dict').innerText().catch(() => '')); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e.message); process.exit(1); });
