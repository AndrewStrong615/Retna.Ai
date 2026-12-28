// Real-stack check of "Ask by voice" (lib/assistant/press.ts, lib/useDictation.ts), built with NEXT_PUBLIC_ASSISTANT=1, with the real speech model and recordings of a computer voice:
//  1. with the dictation off: a press, a question without "chart", a pause: answered on the screen and aloud, the microphone is closed again, nothing is dictated;
//  2. in the middle of a dictation: what was said before the press and after the pause is dictated, in order, the question is not; a finding said behind the question without a pause is;
//     The same without a press: a question that is simply asked in the dictation (ask.ts plainly);
//  3. never mind, silence, a microphone that is refused, Stop and Start dictation while a question is open: no dictated word is lost, and the page says what happened.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=ask_voice_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const { assistant, assistantOpen, inMenu, menuItems } = require('./visit');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const CLIPS = Object.fromEntries(['press', 'press_eye', 'press_on', 'press_heading', 'press_sorry', 'press_thanks', 'plain', 'plain_free', 'plain_room', 'plain_reply', 'cornea', 'after'].map((n) => [n, fs.readFileSync(`${__dirname}/speech/ask_${n}.ogg`).toString('base64')]));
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
    const email = `av-${crypto.randomBytes(3).toString('hex')}-${seeded}`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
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
  const P = (await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Wilma', last_name: 'Lookfor' + crypto.randomBytes(3).toString('hex'), dob: '1951-02-03' } })).patient_id;
  const visit = async (body, on) => { const e = (await api('/encounters', { token: prov, body: { patient_id: P, ...(on && { date_of_service: on }) } })).encounter_id; await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body }); return e; };
  const signed = async (e, transcript, extra = {}) => { const n = await api(`/encounters/${e}/process`, { token: prov, body: { transcript } }); await api(`/encounters/${e}/sign`, { token: prov, body: { ...Object.fromEntries(['draft_version', 'findings', 'billing', 'medications', 'follow_up', 'orders'].map((k) => [k, n[k]])), ...extra } }); };
  const first = await visit({ iop_od: 24, iop_os: 23 }, ago(200)); await signed(first, 'Assessment: cataract OU. Plan: observe. Return in 3 months.');
  const med = await api(`/patients/${P}/medications`, { token: tech, body: { name: 'timolol 0.5%', sig: '1 drop twice daily', eye: 'OU' } });
  await api(`/medications/${med.med_id}/stop`, { token: prov, body: { reason: 'burning' } });
  const second = await visit({ iop_od: 18, iop_os: 17 }, ago(60)); await signed(second, 'Assessment: cataract OU, timolol burned. Plan: stay off timolol. Return in 2 months.');
  await api(`/encounters/${second}/amend`, { token: prov, body: { text: 'Timolol burned in the LEFT eye only.' } });
  const E = await visit({ iop_od: 17, iop_os: 16 });
  const browser = await chromium.launch({ proxy: { server: 'http://127.0.0.1:9', bypass: 'localhost' }, args: ['--autoplay-policy=no-user-gesture-required'] });
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, permissions: ['microphone'], timezoneId: 'UTC' })).newPage(), errs = [], writes = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
  page.on('request', (r) => { if (r.method() !== 'GET' && !/\/auth\//.test(r.url())) writes.push(new URL(r.url()).pathname); });
  const shot = async (name) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${name}.png` }); } };
  try {
    await page.addInitScript(ROOM, CLIPS);
    await page.addInitScript(() => { const real = () => navigator.mediaDevices.getUserMedia, tracks = window.__tracks = []; let get = real(); navigator.mediaDevices.getUserMedia = async (...a) => { if (window.__denied) throw new DOMException('no', 'NotAllowedError'); const s = await get.apply(navigator.mediaDevices, a); tracks.push(...s.getTracks()); return s; }; });
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    await page.goto(`${WEB}/visit?id=${E}`); await page.getByTestId('dictation').waitFor(); await assistant(page, 'aloud');
    const button = { click: () => inMenu(page, 'assistant-menu', 'ask-voice') }, asking = () => page.getByTestId('assistant').getAttribute('data-asking'), mic = page.getByTestId('dict-toggle'), box = page.getByTestId('ask-box'), text = () => page.locator('#tx').inputValue(), wait = (ms) => page.waitForTimeout(ms), say = (c) => page.evaluate((c) => window.__say(c), c);
    const state = (s) => page.waitForFunction((s) => document.querySelector('[data-testid=assistant]').dataset.asking === s, s, { timeout: 90000 }), phase = () => page.getByTestId('dictation').getAttribute('data-phase'), open = () => page.evaluate(() => window.__tracks.filter((t) => t.readyState === 'live').length);
    const has = (re, ms = 40000) => page.waitForFunction((re) => new RegExp(re, 'i').test(document.querySelector('#tx').value), re, { timeout: ms }).catch(async () => { throw new Error(`FAILED: "${re}" is not in the text: ` + await text()); });
    const answered = async (re) => page.waitForFunction((re) => [...document.querySelectorAll('[data-testid=answer]')].some((e) => new RegExp(re).test(e.textContent)), re, { timeout: 40000 }).catch(async () => { throw new Error(`FAILED: no answer "${re}": ` + await page.getByTestId('assistant').innerText()); });
    const count = () => page.evaluate(() => window.__played.length);

    // 1. the dictation is off
    await button.click(); await state('hearing'); await wait(500); await shot('ask_voice_hearing'); check(await phase() === 'ready' && await open() === 1, 'the microphone is on, and nothing is being dictated');
    let end = await say('press_eye'); await answered('Right eye: 17 today, 18 on'); console.log(`    first answer ${((await page.evaluate((e) => performance.now() - e, end)) / 1000).toFixed(1)} s after the question (the speech model was loading)`);
    check(await open() === 0 && await text() === '' && await phase() === 'ready', 'answered without "chart"; the microphone is closed, nothing is dictated'); check(/pressure/i.test(await box.inputValue()), 'what was heard stands in the box: ' + await box.inputValue());
    await wait(1500); check(await count() > 0, 'and it was said aloud'); await wait(3500); await shot('ask_voice_answer');
    await page.keyboard.press('Escape'); await page.locator('h1, h2').first().click(); const had = await count(); await page.keyboard.press('a'); await state('hearing'); await wait(300); end = await say('press'); await page.waitForFunction(() => /Stopped on/.test(document.querySelector('[data-testid=found]')?.textContent), null, { timeout: 40000 });
    console.log(`    second answer after ${((await page.evaluate((e) => performance.now() - e, end)) / 1000).toFixed(1)} s`); check(true, 'the key A asks, too, and any question is looked up'); await wait(1500); check(await count() > had, 'aloud: on the screen');
    { const heard = await box.inputValue(), left = await text(); check(/^why was tim\w+( all)? stopped/i.test(heard) && left === '', 'the box has the new words: ' + JSON.stringify([heard, left])); }      // the engine writes the drug a little differently from run to run ("timololol", "timolol all"); that it was understood was checked above
    await box.focus(); await page.keyboard.type('any allergies'); check(await box.inputValue() === 'any allergies', 'typing replaces them'); await box.fill('');
    await assistantOpen(page); await page.getByTestId('not-asked').first().click(); check(/why was/i.test(await text()), 'what was no question goes into the text'); await page.fill('#tx', ''); await page.keyboard.press('Escape');

    await button.click(); await state('hearing'); await wait(300); await say('press_thanks'); await answered('^Left eye'); await wait(400); check(await text() === '' && await page.getByTestId('answer').count() > 0, '“thank you” closes nothing: ' + await box.inputValue()); await page.keyboard.press('Escape');

    // 2. in the middle of a dictation
    await mic.click(); await page.waitForFunction(() => document.querySelector('[data-testid=dictation]').dataset.phase === 'recording', null, { timeout: 90000 }); await wait(1200);
    await say('cornea'); await wait(150); await button.click(); await wait(500); check(await phase() === 'recording' && /not dictated/.test(await page.getByTestId('assistant').innerText()), 'the page says that this is not dictated');
    end = await say('press_eye'); await answered('Right eye: 17 today, 18 on'); console.log(`    during a dictation after ${((await page.evaluate((e) => performance.now() - e, end)) / 1000).toFixed(1)} s`);
    await wait(6000); await say('after'); await has('cornea[^]*macula'); check(!/pressure|17|18|november|december|october/i.test(await text()), 'before the press and after the answer: dictated, the question not: ' + await text());
    check(await phase() === 'recording', 'the dictation went on');
    // one microphone: a question said in the middle of the dictation, without a press and without "chart"
    await wait(1500); await page.fill('#tx', ''); await page.keyboard.press('Escape'); const asked0 = await page.getByTestId('answer').count(); check(asked0 === 0, 'nothing is open'); await say('cornea'); await wait(1500); end = await say('plain'); await answered('Right eye: 17 today, 18 on');
    console.log(`    just asked, answered after ${((await page.evaluate((e) => performance.now() - e, end)) / 1000).toFixed(1)} s`); await wait(6000); await say('after'); await has('cornea[^]*macula');
    check(!/pressure|17|18|november|december|october/i.test(await text()), 'a question that is simply asked is answered, and only the findings are in the text: ' + await text()); await wait(1500);
    // the engine writes the drug as "Timilaw" about once in five times: then the page offers the name, and one press asks with it
    await say('plain_free'); await page.waitForFunction(() => /Stopped on/.test(document.querySelector('[data-testid=found]')?.textContent) || document.querySelector('[data-testid=meant] button'), null, { timeout: 40000 }).catch(async () => { throw new Error('FAILED: not answered: ' + await page.getByTestId('assistant').innerText() + ' | the text: ' + await text()); });
    if (await page.getByTestId('meant').count()) { console.log('    ' + await page.getByTestId('meant').innerText()); await page.getByTestId('meant').getByRole('button', { name: 'timolol', exact: true }).click(); await page.waitForFunction(() => /Stopped on/.test(document.querySelector('[data-testid=found]')?.textContent), null, { timeout: 10000 }); }
    check(!/tim[io]l|stop/i.test(await text()), 'one in own words, too: ' + await text()); await wait(5000);
    // the same kind of question, asked of somebody in the room: their answer brings both into the text
    await page.fill('#tx', ''); await say('plain_room'); await page.waitForFunction(() => /injection/i.test(document.querySelector('[data-testid=ask-drop]')?.textContent), null, { timeout: 40000 }); await wait(400); console.log('    ' + (await page.getByTestId('ask-drop').innerText()).split('\n').slice(5, 9).join(' | ')); await page.waitForFunction(() => { const l = window.__played.at(-1); return !l || performance.now() > l.at + l.secs * 1000 + 700; }); await say('plain_reply'); await has('last injection[^]*month ago'); check(/Somebody answered it/.test(await page.getByTestId('assistant').innerText()), 'somebody in the room answered: question and answer are dictated: ' + await text()); await wait(1500);
    await wait(1500); await page.fill('#tx', ''); await button.click(); await wait(400); await say('press_on'); await has('cornea clear'); check(!/pressure/i.test(await text()) && /in your text: .*clear/i.test(await page.getByTestId('assistant-note').innerText()), 'a finding said behind the question without a pause is dictated: ' + await text()); await wait(6000);
    await page.fill('#tx', ''); await button.click(); await wait(400); await say('after'); await page.keyboard.press('Escape'); await has('macula'); check(!(await asking()), 'never mind: what was said is dictated');
    // what belongs to the question, and what does not
    await wait(1500); await page.fill('#tx', ''); await page.focus('#tx'); await page.keyboard.press('F9'); await state('hearing'); await wait(400); await say('press_sorry'); await answered('^Left eye: 16 today'); check(await text() === '', 'F9 asks from inside the text box, and a correction belongs to the question: ' + await box.inputValue());
    await wait(6000); await button.click(); await wait(500); await say('press_heading'); await has('ulcer'); check(/^\W*left eye\W+corneal? ulcer/i.test(await text()), 'the eye of a finding stays with the finding: ' + await text()); await wait(6000);
    const were = async () => { await assistantOpen(page); const n = +/\d+/.exec(await page.locator('.askdrop details summary').filter({ hasText: 'Asked before' }).innerText())[0]; await page.keyboard.press('Escape'); return n; }, n0 = await were(), d0 = +await page.getByTestId('assistant').getAttribute('data-asked'); await page.fill('#tx', ''); await wait(500); await page.keyboard.press('F9'); await wait(100); await page.keyboard.press('F9'); await wait(400); await say('press_eye'); await wait(1400); await button.click(); await state('hearing'); await wait(300); await say('press_sorry'); await page.waitForFunction(([n]) => +document.querySelector('[data-testid=assistant]').dataset.asked >= n + 2, [d0], { timeout: 40000 }).catch(async () => { throw new Error('FAILED: not both answered: ' + await page.getByTestId('assistant').innerText()); }); await answered('^Left eye: 16 today'); await wait(3000); check(await text() === '' && await were() === n0 + 2, 'a press twice in a moment is one, and the next question does not wait for the answer: ' + await text());
    await assistantOpen(page); await page.getByTestId('over-open').click(); await page.getByTestId('record-sheet').waitFor(); await wait(5000); await button.click(); await state('hearing'); await page.keyboard.press('Escape'); await state(''); check(await page.getByTestId('record-sheet').count() === 1, 'Escape ends the question, the record stays'); await page.keyboard.press('Escape'); check(await page.getByTestId('record-sheet').count() === 0, 'and the next one closes it');
    // Stop, while a question is being said: it is the question that ends, no word of it is dictated
    await wait(1500); await page.fill('#tx', ''); await button.click(); await wait(400); await say('press_eye'); await mic.click(); await state(''); await page.waitForFunction(() => !/recording|finalizing|loading/.test(document.querySelector('[data-testid=dictation]').dataset.phase), null, { timeout: 60000 }); await page.waitForTimeout(500);
    check(await text() === '' && await open() === 0, 'Stop ends both, and the question is not dictated: ' + await text());
    // Start dictation while a question is open: the question ends there, the dictation begins
    await button.click(); await state('hearing'); await wait(300); await say('press_eye'); await mic.click(); await wait(700); check(await phase() === 'recording' && await open() === 1, 'one microphone, now dictating'); await say('after'); await has('macula');
    await mic.click(); await page.waitForFunction(() => !/recording|finalizing|loading/.test(document.querySelector('[data-testid=dictation]').dataset.phase), null, { timeout: 60000 }); await page.waitForTimeout(500); check(!/pressure/i.test(await text()), 'and only what came after is in the text: ' + await text());

    // 3. nothing is said, or nothing can be heard
    await page.fill('#tx', ''); await button.click(); await state('hearing'); await state(''); check(/No question was heard/.test(await page.getByTestId('assistant-note').innerText()) && await open() === 0, 'silence: it says so, and the microphone is closed');
    await button.click(); await state('hearing'); await page.getByTestId('ask-never').click(); check(await open() === 0 && !(await asking()), 'never mind closes the microphone');
    await page.evaluate(() => { window.__denied = true; }); await button.click(); await page.waitForFunction(() => /permission was denied/.test(document.querySelector('[data-testid=assistant-note]')?.textContent)); check(await phase() === 'ready' && (await menuItems(page, 'assistant-menu')).some((x) => x.id === 'ask-voice' && !x.off), 'a refused microphone is said, and typing still works');
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `fits a screen ${w} wide`); await shot(`ask_voice_${w}`); }
    check(!writes.some((x) => !/look-up$|listen$|said-meds$|\/whose$|spoken-words|links$|telemetry|scan|check-meds|medication-list|assistant-kept|\/draft/.test(x)), 'asking wrote nothing: ' + [...new Set(writes)].join(', '));
    check(!errs.length, 'no page errors ' + errs.join('; ')); console.log('ALL PASSED');
  } catch (e) { await shot('ask_voice_failed'); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e.message); process.exit(1); });
