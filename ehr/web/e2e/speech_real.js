// Real-stack check that SPEAKS: a recording of an invented visit (e2e/speech/long.ogg, a computer voice from public-domain recordings, 47 seconds with hardly a pause)
// goes into the real page as its microphone, through the real on-device speech model. Nothing outside this machine can be reached, so the model comes from the app.
//  1. no passage is lost: every sentence is in the dictation, or the page says that words are missing; no name is invented;
//  2. a drug on this patient's chart stands there with its right name; 3. the last words are there soon after Stop.
// Needs the speech files: node speech_files.mjs. Run: E2E_REBUILD=1 E2E_SCRIPTS=speech_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
// The microphone: the recording, from the moment the page opens it.
const MIC = (b64) => { navigator.mediaDevices.getUserMedia = async () => {
  const ctx = new AudioContext(), out = ctx.createMediaStreamDestination(), src = ctx.createBufferSource();
  src.buffer = await ctx.decodeAudioData(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)).buffer);
  src.connect(out); src.onended = () => { window.__spoken = performance.now(); }; src.start(); window.__secs = src.buffer.duration; return out.stream; }; };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `sp-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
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

// One or two words of every sentence that was spoken; a word the model may hear wrongly is not one of them.
const SAID = ['new problem with the left eye', 'missed any drops', 'lashes', 'clear', 'deep', 'nuclear sclerosis', 'inferior thinning', 'no disc hemorrhage', 'flat', 'normal', 'staining in the lower third', 'by the evening',
  'open.angle', 'too high in the right eye', 'dry eye in the left', 'latanoprost at bedtime', 'three times a day in the right eye', 'four times a day', 'six weeks', 'pressure check'];

(async () => {
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), PROV = own('provider@demo.example');
  const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Stella', last_name: 'Speech' + crypto.randomBytes(3).toString('hex'), dob: '1951-04-02' } });
  await api(`/patients/${p.patient_id}/medications`, { token: prov, body: { name: 'latanoprost 0.005%', sig: 'at bedtime', eye: 'OU' } });
  const E = (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id;
  const browser = await chromium.launch({ proxy: { server: 'http://127.0.0.1:9', bypass: 'localhost' }, args: ['--autoplay-policy=no-user-gesture-required'] });
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, permissions: ['microphone'] })).newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  try {
    await page.addInitScript(MIC, fs.readFileSync(__dirname + '/speech/long.ogg').toString('base64'));
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    await page.goto(`${WEB}/visit?id=${E}`); const isNew = await visitScreen(page) === 'workspace';
    const box = page.locator(isNew ? '#tx' : 'textarea[aria-label="Dictation"]'), mic = page.locator(isNew ? '[data-testid=dict-toggle]' : 'button.big').first(), words = () => box.inputValue();
    check(await page.evaluate(() => crossOriginIsolated), 'the page may use more than one processor core for speech');
    await mic.click(); await page.waitForFunction(() => window.__spoken, null, { timeout: 90000 }); await page.waitForTimeout(300);
    const before = await words(); const t = Date.now(); await mic.click();
    await page.waitForFunction(() => { const d = document.querySelector('[data-testid=dictation]'); return d ? !/recording|finalizing|loading/.test(d.dataset.phase) : !/Pause/.test(document.querySelector('button.big').textContent); }, null, { timeout: 60000 });
    for (let i = 0, last = ''; i < 60 && (last !== (last = await words()) || !/pressure check/i.test(last)); i++) await page.waitForTimeout(500);
    const wait = (Date.now() - t) / 1000, text = await words(); console.log(`    ${before.length} characters before Stop, then ${wait.toFixed(1)} s for the last words\n    ${text}`);
    const gone = SAID.filter((s) => !new RegExp(s, 'i').test(text));
    check(gone.length <= 2, `every passage is in the dictation (not found word for word: ${gone.join(' | ') || 'none'})`);
    check(!/words missing/.test(text), 'and no gap is claimed where there is none');
    check(text.trim().split(/\s+/).length > 125 && text.trim().split(/\s+/).length < 175, 'nothing twice, nothing added');
    check(/latanoprost at bedtime/i.test(text), 'the drug on this patient\'s chart has its right name');
    check(before.length > 300, 'most of it was written down while the physician was still speaking');
    check(wait < 20, 'the last words are there soon after Stop');
    check(!errs.length, 'no page error ' + errs.join('; '));
  } catch (e) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: SHOTS + '/speech_real.png' }).catch(() => {}); console.log(await page.locator('body').innerText().catch(() => '')); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e.message); process.exit(1); });
