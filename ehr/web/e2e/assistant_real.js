// Real-stack check that TALKS to the assistant (lib/assistant): the visit page as built with NEXT_PUBLIC_ASSISTANT=1, the real speech model, and a microphone that
// hears two things: the doctor (recordings of a computer voice, e2e/speech/ask_*.ogg) and, when a loudspeaker stands beside it, the assistant's own sound.
//  1. off until this device switches it on; a question is answered right, on the screen and aloud, within a few seconds, and is not in the dictated text;
//  2. a record opens and closes by voice while the dictation goes on; 3. what the doctor says over the answer is never lost: written, or marked with its sound;
//  4. an eye named after the question, and words said right after the answer, are in the text; on a tablet the record stands under the dictation, not over it;
//  5. with a loudspeaker beside the microphone (no echo cancelling at all) not one word of the answer gets into the text, and the voice goes silent for the visit.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=assistant_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const { assistant, assistantOpen } = require('./visit');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const CLIPS = Object.fromEntries(['pressure', 'oct', 'close', 'over', 'after', 'both', 'left'].map((n) => [n, fs.readFileSync(`${__dirname}/speech/ask_${n}.ogg`).toString('base64')]));
// The room: one microphone; `__say(name)` = the doctor speaks. Everything the PAGE plays is noted, and heard by the microphone as loud as `__echo` says.
const ROOM = (clips) => {
  window.__echo = 0; window.__played = [];
  let ctx, out, room;
  const open = () => { if (ctx) return; ctx = new AudioContext(); out = ctx.createMediaStreamDestination(); room = ctx.createGain(); room.connect(out);
    const n = ctx.createBufferSource(), b = ctx.createBuffer(1, ctx.sampleRate * 2, ctx.sampleRate), x = b.getChannelData(0); for (let i = 0; i < x.length; i++) x[i] = (Math.random() - 0.5) * 0.0012; n.buffer = b; n.loop = true; n.connect(out); play.call(n); };
  const play = AudioBufferSourceNode.prototype.start;
  AudioBufferSourceNode.prototype.start = function (when = 0, offset = 0, secs) {
    if (this.context !== ctx) {
      const wait = Math.max(0, when - this.context.currentTime); window.__played.push({ at: performance.now() + wait * 1000, secs });
      if (window.__echo && ctx) { const e = ctx.createBufferSource(), g = ctx.createGain(); g.gain.value = window.__echo; e.buffer = this.buffer; e.connect(g).connect(out); play.call(e, ctx.currentTime + wait + 0.06, offset, secs); }
    }
    return play.apply(this, arguments);
  };
  navigator.mediaDevices.getUserMedia = async () => { open(); return new MediaStream(out.stream.getAudioTracks().map((t) => t.clone())); };
  window.__say = async (name) => { open(); const s = ctx.createBufferSource(); s.buffer = await ctx.decodeAudioData(Uint8Array.from(atob(clips[name]), (c) => c.charCodeAt(0)).buffer); s.connect(room);
    const end = new Promise((done) => { s.onended = () => done(performance.now()); }); play.call(s); return end; };
};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `as-${crypto.randomBytes(3).toString('hex')}-${seeded}`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
async function api(p, { method, body, token, raw } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body || raw ? 'POST' : 'GET'), headers: { 'content-type': raw ? 'image/png' : 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: raw ?? (body ? JSON.stringify(body) : undefined) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded), r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}
const picture = (seed) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0,'.'); from tests.test_imaging import png; sys.stdout.buffer.write(png(${seed}, 320))`], { cwd: require('path').join(__dirname, '..', '..', 'backend') });

(async () => {
  const prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example'), PROV = own('provider@demo.example');
  const p = await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Asta', last_name: 'Asks' + crypto.randomBytes(3).toString('hex'), dob: '1950-05-02' } });
  const past = new Date(Date.now() - 45 * 864e5).toISOString().slice(0, 10);
  const old = (await api('/encounters', { token: prov, body: { patient_id: p.patient_id, date_of_service: past } })).encounter_id;
  await api(`/encounters/${old}/findings`, { method: 'PUT', token: tech, body: { iop_od: 18, iop_os: 23 } });
  const n = await api(`/encounters/${old}/process`, { token: prov, body: { transcript: 'Cornea clear OU. Assessment: dry eye OU. Plan: tears.' } });
  await api(`/encounters/${old}/sign`, { token: prov, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) });
  for (const [eye, seed] of [['OD', 7], ['OS', 8]]) { const s = await api(`/patients/${p.patient_id}/imaging`, { token: tech, body: { kind: 'oct_macula', eye, study_at: past + 'T15:00:00Z' } }); await api(`/imaging/${s.study_id}/instances?eye=${eye}`, { token: tech, raw: picture(seed) }); }
  const E = (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id;
  await api(`/encounters/${E}/findings`, { method: 'PUT', token: tech, body: { iop_od: 17, iop_os: 21 } });
  const browser = await chromium.launch({ proxy: { server: 'http://127.0.0.1:9', bypass: 'localhost' }, args: ['--autoplay-policy=no-user-gesture-required'] });
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, permissions: ['microphone'], timezoneId: 'UTC' })).newPage(), errs = [], writes = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('request', (r) => { if (r.method() !== 'GET' && !/\/auth\//.test(r.url())) writes.push(r.method() + ' ' + new URL(r.url()).pathname); });
  const shot = async (name) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${name}.png` }); } };
  const text = () => page.locator('#tx').inputValue(), answers = () => page.getByTestId('answer').allInnerTexts();
  const played = () => page.evaluate(() => window.__played.length), silence = (ms) => page.waitForTimeout(ms);
  const asked = async (clip, want, msg) => {      // speaks a clip; the answer, and how long it took from the end of the question
    const count = () => { const b = document.querySelector('[data-testid=asked-before] summary'); return (b ? Number(/\d+/.exec(b.textContent)[0]) : 0) + (document.querySelector('[data-testid=answer]') ? 1 : 0); };      // the same question gives the same words: a new answer, not the one before
    const had = await played(), old = await page.evaluate(count), end = await page.evaluate((c) => window.__say(c), clip);
    await page.waitForFunction(`(${count})() > ${old} && [...document.querySelectorAll('[data-testid=answer]')].some((e) => new RegExp(${JSON.stringify(want)}).test(e.textContent))`, null, { timeout: 30000 }).catch(async () => { throw new Error(`FAILED: ${msg}. Answers: ${(await answers()).join(' | ')} Text: ${await text()}`); });
    const seen = await page.evaluate((e) => performance.now() - e, end); return { seen, spoken: await page.evaluate(([h, e]) => (window.__played[h] ? window.__played[h].at - e : null), [had, end]) };
  };
  // An answer that comes more than six seconds after the question is not said aloud (useDictation.ts): on a busy machine it is asked again, and the silence must have had that reason.
  const aloud = async (clip, want, msg) => {
    for (let i = 1; ; i++) {
      const r = await asked(clip, want, msg); if (r.spoken !== null) return r;
      check(r.seen > 5000 && i < 6, `${msg}: not aloud, because the answer came late, ${(r.seen / 1000).toFixed(1)} s after the question`); await silence(1500);
    }
  };
  try {
    await page.addInitScript(ROOM, CLIPS);
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    const visit = async () => { await page.goto(`${WEB}/visit?id=${E}`); await page.getByTestId('dictation').waitFor(); };
    await visit();
    const mic = page.getByTestId('dict-toggle'), mode = () => page.getByTestId('assistant').getAttribute('data-mode');
    check(await mode() === 'off', 'it is off until somebody switches it on on this device');
    const listening = () => page.waitForFunction(() => document.querySelector('[data-testid=dictation]').dataset.phase === 'recording', null, { timeout: 90000 });
    const stopped = async () => { await mic.click(); await page.waitForFunction(() => !/recording|finalizing|loading/.test(document.querySelector('[data-testid=dictation]').dataset.phase), null, { timeout: 60000 }); await page.waitForTimeout(500); };

    await assistant(page, 'aloud');
    // an answer that comes more than 6 s after the question stays silent on purpose (useDictation.ts): on a machine that slow the question is asked anew, and it must be said aloud once
    let t; for (let tries = 1; ; tries++) {
      await mic.click(); await listening(); await silence(1200); t = await asked('pressure', 'Right eye: 17 today, 18 on', 'the last pressure is answered'); await silence(500);
      if (t.spoken != null || t.seen < 5500 || tries === 3) break;
      console.log(`    slow machine: answered after ${(t.seen / 1000).toFixed(1)} s, too late to be said aloud. Once more.`); await stopped(); await page.fill('#tx', ''); await visit();
    }
    console.log(`    answer on the screen after ${(t.seen / 1000).toFixed(1)} s, voice after ${t.spoken == null ? 'never' : (t.spoken / 1000).toFixed(1) + ' s'}`); await shot('assistant_answer');
    check(t.spoken != null, 'and said aloud'); check(t.spoken < (process.env.CI ? 8000 : 4000), 'soon after the question');
    await page.waitForFunction(() => /lens clear/i.test(document.querySelector('#tx').value), null, { timeout: 30000 });     // its passage may be heard a second time; the answer does not wait for that
    check(/lens clear/i.test(await text()) && !/chart|pressure/i.test(await text()), 'the finding said before it is in the text, the question is not: ' + await text());
    // the doctor speaks while the voice speaks: a mark with its sound, never silence
    await page.evaluate(() => window.__say('over')); await page.waitForFunction(() => /words missing|cornea/i.test(document.querySelector('#tx').value), null, { timeout: 30000 });
    check(!/november|eighteen|seventeen/i.test(await text()), 'words said over the answer are written or marked: ' + await text());
    await silence(2500);
    // a record, by voice, while the dictation goes on
    t = await asked('oct', 'OCT macula, right eye', 'the scan is found'); await page.locator('[data-testid=record-sheet] img').first().waitFor(); await silence(300); await shot('assistant_record');
    check(await page.locator('[data-testid=record-sheet] img').count() === 1, 'only the eye that was asked for');
    await page.getByTestId('show-patient').click(); await page.locator('[data-testid=for-patient] img').waitFor(); await silence(300); await shot('for_patient_scan');
    { const f = await page.getByTestId('for-patient').innerText(); check(/^Right eye\s+Scan of the retina, /.test(f) && !/read:|identity|OCT/i.test(f), 'the scan turned to the patient, without the read: ' + f.replace(/\s+/g, ' ')); } await page.getByTestId('pt-back').click();
    await silence(3500); await page.evaluate(() => window.__say('after')); await page.waitForFunction(() => /macula/i.test(document.querySelector('#tx').value), null, { timeout: 30000 }); check(true, 'dictation goes on beside the open record');
    await silence(1500); await page.evaluate(() => window.__say('close')); await page.waitForFunction(() => !document.querySelector('[data-testid=record-sheet]'), null, { timeout: 30000 }); check(true, 'and closes it');
    await stopped(); let now = await text(); check(!/chart|show me|close/i.test(now), 'no question in the text: ' + now);
    await assistantOpen(page); await page.getByTestId('not-asked').first().click(); check(/char/i.test(await text()), 'what was no question goes back into the text');
    check(!writes.some((x) => !/listen$|spoken-words|links$|telemetry|scan|check-meds|medication-list|\/draft/.test(x)), 'it wrote nothing: ' + [...new Set(writes)].join(', '));

    // an eye on its own after a question about both: it may be the heading of the next finding, so it stays; what is said right after the voice is written, not marked
    page.on('dialog', (d) => d.accept()); await visit(); await page.waitForFunction(() => /macula/i.test(document.querySelector('#tx').value), null, { timeout: 15000 }); await page.fill('#tx', '');   // the words of before had been kept
    await page.setViewportSize({ width: 820, height: 1180 }); await mic.click(); await listening(); await silence(1200);
    await asked('both', 'Left eye: 21 today, 23 on', 'both eyes are answered');
    await page.waitForFunction(() => { const l = window.__played.at(-1); return l && performance.now() > l.at + l.secs * 1000 + 350; }); await page.evaluate(() => window.__say('left')); await silence(1700); await page.evaluate(() => window.__say('after'));
    await page.waitForFunction(() => /macula/i.test(document.querySelector('#tx').value), null, { timeout: 30000 }); check(/left eye.*macula/is.test(await text()) && !/missing|chart/i.test(await text()), 'the eye said after the answer is in the text, and what follows it: ' + await text());
    await silence(1500); await asked('oct', 'OCT macula, right eye', 'a record on a tablet'); await page.locator('[data-testid=record-sheet] img').first().waitFor(); await silence(300); await shot('assistant_tablet');
    const [a, b] = await page.evaluate(() => ['dictation', 'record-sheet'].map((t) => { const r = document.querySelector(`[data-testid=${t}]`).getBoundingClientRect(); return { top: r.top, bottom: r.bottom }; })); check(b.top >= 0 && b.top < 500 && a.bottom > 0, 'the record stands where it is seen, however far the page is scrolled'); check(await page.evaluate(() => { const r = document.querySelector('[data-testid=dict-toggle]').getBoundingClientRect(); return !!document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2).closest('[data-testid=dict-toggle]'); }), 'and the microphone can still be pressed');
    await page.focus('#tx'); await page.keyboard.press('Escape'); check(await page.getByTestId('record-sheet').count() === 0, 'Escape closes it, wherever the cursor is'); await stopped(); await page.setViewportSize({ width: 1440, height: 1000 });

    // a loudspeaker right beside the microphone
    await visit(); await page.waitForFunction(() => /macula/i.test(document.querySelector('#tx').value), null, { timeout: 15000 }); await page.fill('#tx', '');
    await page.evaluate(() => { window.__echo = 0.8; });
    check(await mode() === 'aloud', 'the choice is kept on this device');
    await mic.click(); await listening(); await silence(1200);
    await aloud('pressure', 'Right eye: 17 today, 18 on', 'answered again');
    await page.getByTestId('assistant-note').waitFor({ timeout: 40000 });
    now = await text(); check(!/today|18|17|november|december|october|right eye/i.test(now.replace(/\[.*?\]/g, '')), 'its own voice is not in the text: ' + now); check((now.match(/words missing/g) ?? []).length === 1, 'as nobody can tell whether the doctor spoke, too, the sound is kept once');
    const had = await played(); await silence(1000); await asked('pressure', 'Right eye: 17 today, 18 on', 'still answered on the screen'); await silence(6000);
    check(await played() === had, 'but the voice stays silent for the rest of the visit'); await stopped();
    now = await text(); check(!/char|today|18|17|november|october/i.test(now.replace(/\[.*?\]/g, '')), 'and nothing of it is in the text at the end: ' + now);
    check(!errs.length, 'no page error ' + errs.join('; '));
  } catch (e) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: SHOTS + '/assistant_failed.png' }).catch(() => {}); console.log(await page.locator('.dict').innerText().catch(() => ''), await text().catch(() => '')); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e.message); process.exit(1); });
