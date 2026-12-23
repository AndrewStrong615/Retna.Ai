// Real-stack check, on both visit screens: what the page does with dictated words it is not sure of (components/Heard.tsx). The speech model is replaced by a worker
// that answers when the test says so; what it really hears is tested in speech_real.js, when a passage counts as lost in speech_unit.mjs.
//  1. speech without words: a mark in the text and a question; no note is made before it is answered (also when "make the note" was pressed while speaking);
//  2. a misheard drug that is on this patient's chart is written, with what was heard and a way back; 3. any other one is asked about, never written;
//  4. an engine that dies, never loads or never answers keeps the words that were already on the screen and marks every place without words; 5. typed words are not
//  touched; 6. "Put back" changes the place that was written, not the same name dictated elsewhere; 7. "Try again" is no way past an open question;
//  8. a very loud room: the page says that no voice is heard; 9. a misheard eye word is written correctly without a question, with what was heard and a way back;
//  10. a word that is no word is only named, before and after the note is made; a press goes to it; it holds nothing up. The word list comes with the microphone, not with the page.
//  11. after Stop the first note makes itself once an assessment or plan was said; not in the middle of the exam, not over a question, a typed correction or a dead
//  engine, never a second time; on the old screen the button is still pressed; 12. the bar at the bottom is one row on a desktop, with the whole reason for a screen reader.
// Synthetic patient only. Run: NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1|0 E2E_REBUILD=1 E2E_SCRIPTS=speech_questions_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const EARS = () => {
  window.__posts = []; window.__mics = [];
  const later = window.setTimeout; window.setTimeout = (f, ms, ...a) => later(f, ms === 90000 ? 4000 : ms, ...a);   // the wait for a silent engine, shortened
  const real = navigator.mediaDevices?.getUserMedia.bind(navigator.mediaDevices);
  if (real) navigator.mediaDevices.getUserMedia = async (c) => { const s = await real(c); window.__mics.push(s); return s; };
  window.__micOn = () => window.__mics.some((s) => s.getTracks().some((t) => t.readyState === 'live'));
  window.Worker = class {
    constructor() { window.__ears = this; }
    postMessage(m) { if (m.audio) window.__posts.push({ id: m.id, prompt: m.prompt, secs: m.audio.length / 16000 }); }
    terminate() { this.gone = true; }
  };
  window.__ready = () => window.__ears.onmessage({ data: { type: 'ready' } });
  window.__hear = (id, text, lost) => window.__ears.onmessage({ data: { type: 'text', id, text, lost: lost ?? [], doubt: !!lost?.length } });
};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `sq-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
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


(async () => {
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), PROV = own('provider@demo.example');
  const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Quentin', last_name: 'Quest' + crypto.randomBytes(3).toString('hex'), dob: '1949-11-20' } });
  await api(`/patients/${p.patient_id}/medications`, { token: prov, body: { name: 'latanoprost 0.005%', sig: 'at bedtime', eye: 'OU' } });
  const E = (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id, drafts = async () => (await api(`/encounters/${E}`, { token: prov })).notes.filter((n) => n.kind === 'ai_draft');
  const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: +(process.env.E2E_SCALE || 1), permissions: ['microphone'] })).newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
  try {
    await page.addInitScript(EARS);
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    await page.goto(`${WEB}/visit?id=${E}`); const isNew = await visitScreen(page) === 'workspace';
    const box = page.locator(isNew ? '#tx' : 'textarea[aria-label="Dictation"]'), mic = page.locator(isNew ? '[data-testid=dict-toggle]' : 'button.big').first();
    const make = page.locator(isNew ? '[data-testid=structure]' : 'button.big:has-text("structure")').first(), ask = page.getByTestId('heard-missing'), name = page.getByTestId('heard-name'), wrote = page.getByTestId('heard-wrote');
    // a microphone whose sound the test decides
    await page.evaluate(() => { const Real = window.AudioContext; window.AudioContext = class extends Real { constructor(...a) { super(...a); } createScriptProcessor() { const n = { connect() {}, disconnect() {} }; window.__node = n; return n; } createMediaStreamSource() { return { connect() {} }; } get sampleRate() { return 16000; } };
      window.__sound = (secs, level) => { for (let i = 0; i < secs * 10; i++) window.__node.onaudioprocess({ inputBuffer: { getChannelData: () => Float32Array.from({ length: 1600 }, (_, k) => (i % 5 < 4 ? level : 0) * Math.sin(k * 0.3)) } }); }; });
    const posts = () => page.evaluate(() => window.__posts), speak = async () => { await page.evaluate(() => { window.__node = null; }); await mic.click(); await page.waitForFunction(() => window.__node?.onaudioprocess); await page.evaluate(() => window.__ready()); };
    // the page may ask twice for the same sound: a preview that missed something is heard again
    const answer = async (text, lost) => { for (let had = 0, n; (n = (await posts()).length) > had; had = n) { await page.evaluate(([i, t, l]) => window.__hear(i, t, l), [(await posts()).at(-1).id, text, lost]); await page.waitForTimeout(150); } };

    const list = () => page.evaluate(() => performance.getEntriesByType('resource').some((r) => /\/chunks\//.test(r.name) && r.decodedBodySize > 2.5e6));
    check(!await list(), 'the word list does not come with the page');

    // ---- 1. a passage without words
    await speak(); await page.evaluate(() => window.__sound(3, 0.2)); await mic.click(); await page.waitForFunction(() => window.__posts.length);
    check(/latanoprost\.$/.test((await posts()).at(-1).prompt), 'the model is told the names on this patient\'s chart');
    await answer('Lens clear both eyes. Return in one year.', [{ at: 21, from: 1, to: 2.8 }]); await ask.waitFor();
    check(/^Lens clear both eyes\. \[words missing \d\d:\d\d:\d\d\] Return in one year\.$/.test(await box.inputValue()), 'the text says where words are missing: ' + await box.inputValue());
    check(await make.isDisabled(), 'no note is made of it before the question is answered');
    check(await ask.locator('button').first().innerText() === 'Play', 'the passage can be listened to'); await ask.locator('button').first().click();
    await ask.locator('button:has-text("Type them")').click(); await page.keyboard.type('Macula flat both eyes.');
    check(await box.inputValue() === 'Lens clear both eyes. Macula flat both eyes. Return in one year.' && await ask.count() === 0 && await make.isEnabled(), 'typed in its place: answered');

    // ---- 2. and 3. names
    await speak(); await page.evaluate(() => window.__sound(3, 0.2)); await mic.click(); await page.waitForTimeout(200); await answer('Continue latanaprost at bedtime. Start dorzol three times a day.', []); await wrote.waitFor();
    check(/Continue latanoprost at bedtime\. Start dorzol three/.test(await box.inputValue()) && /heard .latanaprost/.test(await wrote.innerText()), 'the drug on the chart is written, and what was heard is shown');
    check(await name.count() === 1 && /Start\s+.dorzol.\s+three times a day/.test(await name.innerText()) && await name.locator('button:has-text("dorzolamide")').count() === 1 && await name.locator('button:has-text("Durezol")').count() === 1, 'a name that may be two drugs is asked about: ' + await name.innerText());
    check(await make.isDisabled(), 'first the question, then the note');
    await wrote.locator('button').click(); check(/Continue latanaprost at bedtime/.test(await box.inputValue()) && await wrote.count() === 0 && await name.count() === 1, '"Put back" puts back what was heard, and does not ask again');
    await page.screenshot({ path: `${SHOTS}/speech_questions_${isNew ? 'new' : 'old'}.png` }).catch(() => {});
    await name.locator('button:has-text("dorzolamide")').click(); check(/Start dorzolamide three times a day/.test(await box.inputValue()) && await name.count() === 0 && await make.isEnabled(), 'one press writes it');

    // ---- 10. a word that is no word
    const strange = page.getByTestId('heard-strange'), marked = () => page.evaluate(() => { const e = document.activeElement; return [e.id || e.tagName, e.value?.slice(e.selectionStart, e.selectionEnd)]; });
    check(await list() && await strange.count() === 0, 'it came after the first dictation, and correct words are not named');
    await box.fill('Dr. Whitcombe sent her. Lid scrubs twice daily, earthermice and ointment at bedtime.'); await strange.waitFor();
    check((await strange.locator('button').allInnerTexts()).join() === 'earthermice' && await make.isEnabled(), 'only the word that is none is named, and the note can be made');
    await strange.locator('button').click(); check((await marked())[1] === 'earthermice', 'a press goes to it: ' + await marked()); await page.keyboard.type('erythromycin'); check(await strange.count() === 0 && /daily, erythromycin and/.test(await box.inputValue()), 'typed over: gone');
    await box.fill('Lens clear both eyes. '.repeat(120) + 'Then earthermice and ointment. ' + 'Macula flat both eyes. '.repeat(120)); await strange.locator('button').click(); await page.waitForTimeout(300);
    const seen = await box.evaluate((e) => { const m = document.createElement('div'), c = getComputedStyle(e); for (const k of ['font', 'letterSpacing', 'lineHeight', 'padding', 'border', 'boxSizing']) m.style[k] = c[k]; m.style.width = e.clientWidth + 'px'; m.style.whiteSpace = 'pre-wrap'; m.style.overflowWrap = 'break-word';
      m.textContent = e.value.slice(0, e.selectionStart); const s = document.createElement('span'); s.textContent = 'earthermice'; m.append(s); document.body.append(m); const y = s.offsetTop - m.offsetTop; m.remove(); return { y, top: e.scrollTop, high: e.clientHeight }; });
    check((await marked())[1] === 'earthermice' && seen.y > seen.top - 30 && seen.y < seen.top + seen.high, 'in a long dictation the press shows the word: ' + JSON.stringify(seen));

    // ---- 6. the same name twice: one written by the page, one dictated correctly
    await box.fill(''); await speak(); await page.evaluate(() => window.__sound(3, 0.2)); await mic.click(); await page.waitForTimeout(200); await answer('Stop lattanoprost right eye. Continue latanoprost left eye.', []); await wrote.waitFor();
    check(/^Stop latanoprost right eye\. Continue latanoprost left eye\.$/.test(await box.inputValue()), 'written from the chart');
    await wrote.locator('button').click(); check(await box.inputValue() === 'Stop lattanoprost right eye. Continue latanoprost left eye.', '"Put back" hits the place that was written: ' + await box.inputValue());

    // ---- 9. eye words: corrected and shown, no question, each with its own way back
    const eyes = page.getByTestId('heard-eyes'); await box.fill(''); await speak(); await page.evaluate(() => window.__sound(3, 0.2)); await mic.click(); await page.waitForTimeout(200);
    await answer('Macula has intermediate dreusen in both eyes, no edima. Retina without retinal tier. Pressure 15 right, 16 left.', []); await eyes.waitFor();
    check(await box.inputValue() === 'Macula has intermediate drusen in both eyes, no edema. Retina without retinal tear. Pressure 15 right, 16 left.' && await make.isEnabled() && await name.count() === 0, 'misheard eye words are written correctly, nothing is asked: ' + await box.inputValue());
    check(await eyes.locator('button').count() === 3 && /drusen heard .dreusen/.test(await eyes.innerText()), 'and all of them are shown with what was heard');
    await eyes.scrollIntoViewIfNeeded(); await page.screenshot({ path: `${SHOTS}/speech_eyewords_${isNew ? 'new' : 'old'}.png` }).catch(() => {});
    await eyes.locator('button:has-text("dreusen")').click(); check(/intermediate dreusen in both eyes, no edema/.test(await box.inputValue()) && await eyes.locator('button').count() === 2, 'one press puts one word back, the others stay');
    await speak(); await page.evaluate(() => window.__sound(3, 0.2)); await mic.click(); await page.waitForTimeout(200); await answer('Lens clear.', []); await page.waitForTimeout(300);
    check(/intermediate dreusen in both eyes, no edema.*Lens clear\.$/.test(await box.inputValue()), 'and it is not corrected again: ' + await box.inputValue());
    await box.fill(''); await speak(); await page.evaluate(() => window.__sound(3, 0.2)); await mic.click(); await page.waitForTimeout(200);
    await answer('Right eye: vitreous clear, macula intermediate dreusen, vessels normal, periphery flat. Left eye: vitreous clear, macula intermediate dreusen, vessels normal, periphery flat.', []); await eyes.waitFor();
    check((await eyes.innerText()).split('said more than once').length === 3 && await eyes.locator('button').count() === 0, 'the same words for both eyes: both corrections are still shown');

    // ---- 4a. never loads: eight seconds spoken meanwhile are marked, with their sound. 4b. never answers although somebody keeps speaking
    await box.fill('Lens clear both eyes.'); await page.evaluate(() => { window.__node = null; }); await mic.click(); await page.waitForFunction(() => window.__node?.onaudioprocess); await page.evaluate(() => window.__sound(8, 0.2)); await page.waitForTimeout(700);
    await page.evaluate(() => window.__ears.onmessage({ data: { type: 'error', message: 'could not load the speech model: fetch failed' } })); await ask.first().waitFor();
    check(/^Lens clear both eyes\. \[words missing/.test(await box.inputValue()) && await make.isDisabled() && await ask.first().locator('button:has-text("Play")').count() === 1, 'the model never loads: what was said is marked and can be listened to');
    while (await ask.count()) await ask.first().locator('button:has-text("Nothing missing")').click();
    await speak(); const t0 = Date.now(); while (Date.now() - t0 < 9000 && await page.evaluate(() => window.__micOn())) { await page.evaluate(() => { window.__sound(4.2, 0.2); window.__sound(1.4, 0); }); await page.waitForTimeout(400); }
    check(Date.now() - t0 < 8000 && await page.getByText('does not answer').count() > 0 && await ask.count() > 1 && await make.isDisabled(), 'an engine that never answers is noticed while the physician keeps speaking; every piece is marked: ' + await ask.count());
    while (await ask.count()) await ask.first().locator('button:has-text("Nothing missing")').click();
    check(await box.inputValue() === 'Lens clear both eyes.', 'all answered');

    // ---- 8. a room so loud that no voice stands out: the page says it instead of writing nothing without a word
    let told = (await posts()).length; const hush = async () => { for (const p of (await posts()).slice(told)) { told++; await page.evaluate((i) => window.__hear(i, '', []), p.id); } };   // the model finds no words in it
    await speak(); const loudRoom = page.getByText('Only noise is heard, no voice'); check(await loudRoom.count() === 0, 'nothing is said about noise at first');
    for (let i = 0; i < 30 && !await loudRoom.count(); i++) { await page.evaluate(() => { for (let k = 0; k < 30; k++) window.__node.onaudioprocess({ inputBuffer: { getChannelData: () => Float32Array.from({ length: 1600 }, (_, j) => 0.05 * Math.sin(j * 0.3)) } }); }); await page.waitForTimeout(350); await hush(); }
    check(await loudRoom.count() === 1, 'a very loud room: the page says that no voice is heard'); await mic.click(); await page.waitForTimeout(200); check(await loudRoom.count() === 0, 'and stops saying so with the microphone off'); await hush();
    while (await ask.count()) await ask.first().locator('button:has-text("Nothing missing")').click();

    // ---- 1b. "make the note" pressed while speaking: a question that comes with the last words stops it
    await box.fill('Lens clear both eyes. Macula flat both eyes. Assessment: healthy eyes. Plan: lid scrubs, earthermice and ointment at bedtime, return in one year.'); await speak(); await page.evaluate(() => window.__sound(3, 0.2)); await page.waitForTimeout(400); await make.click(); await page.waitForTimeout(200);
    await answer('Pressure is fine.', [{ at: 17, from: 1.5, to: 3 }]); await ask.waitFor(); await page.waitForTimeout(800);
    check((await drafts()).length === 0 && await make.isDisabled(), 'pressed while speaking: no note is made of words with a gap');
    await ask.locator('button:has-text("Nothing missing")').click(); check(!/missing/.test(await box.inputValue()), 'nothing was missing: the mark is gone');
    if (isNew) {   // ---- 7.
      const good = await box.inputValue(); await page.route('**/process*', (route) => route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":{"scribe_error":"x","message":"not now","retryable":true}}' }));
      await make.click(); const again = page.locator('[data-testid=gen-failed] button'); await again.waitFor(); await box.fill(good + ' [words missing 09:04:07 Macula'); 
      check(await ask.count() === 1 && await again.isDisabled(), 'making the note failed: "Try again" is no way past a question, also not with half a mark'); await box.fill(good); await page.unroute('**/process*');
    }
    const refused = await fetch(`${WEB}/api/encounters/${E}/process`, { method: 'POST', headers: { 'content-type': 'application/json', authorization: 'Bearer ' + prov }, body: JSON.stringify({ transcript: 'Lens clear. [words missing 09:04:07]' }) });
    check(refused.status === 422, 'the server makes no note of it either');
    await make.click(); for (let i = 0; i < 40 && !(await drafts()).length; i++) await page.waitForTimeout(250);
    check((await drafts()).length === 1 && !/words missing/.test((await drafts())[0].transcript), 'then the note is made');
    const planBox = page.locator(isNew ? '#f-plan_text' : 'label:has-text("Plan") textarea').first(); await planBox.waitFor(); const sign = page.locator(isNew ? '[data-testid=review-sign]' : 'button:has-text("Review & Sign")').first();
    check(/earthermice/.test(await planBox.inputValue()) && await strange.locator('button').innerText() === 'earthermice', 'the word stands in the note and is still named'); const could = await sign.isEnabled();
    await strange.scrollIntoViewIfNeeded(); await page.screenshot({ path: `${SHOTS}/speech_strange_${isNew ? 'new' : 'old'}.png` }).catch(() => {});
    await strange.locator('button').click(); check((await marked())[1] === 'earthermice' && await planBox.evaluate((e) => e === document.activeElement), 'now a press goes to the word in the note: ' + await marked());
    await page.keyboard.type('erythromycin'); await page.waitForTimeout(200); check(await strange.count() === 0 && /scrubs, erythromycin and/.test(await planBox.inputValue()) && /earthermice/.test(await box.inputValue()), 'corrected in the note: gone, the dictation stays as it was');
    const said = await box.inputValue(); await box.fill(said + ' Also earthermice and ointment tonight.'); check(await strange.locator('button').count() === 1, 'said again after the note was made: named again');
    await strange.locator('button').click(); check((await marked())[0] !== 'f-plan_text' && await box.evaluate((e) => e === document.activeElement && e.selectionStart > e.value.length - 40), 'and the press goes to the new place');
    await box.fill(said.replace('Lens clear', 'Lens very clear')); check(await strange.count() === 0, 'the dictation is changed: what is right in the note is not named'); await box.fill(said);
    check(await sign.isEnabled() === could, 'the word never held the signature');

    // ---- 4. after the note: only the new words are asked about; an engine that dies keeps what was on the screen
    await page.waitForTimeout(1200); await speak(); await page.evaluate(() => { window.__sound(2, 0.2); window.__sound(0.5, 0); }); await page.waitForTimeout(900); const shown = (await posts()).at(-1).id;
    await page.evaluate((id) => window.__hear(id, 'Also add timolol'), shown); await page.locator('.partial').waitFor(); await page.evaluate(() => window.__ears.onmessage({ data: { type: 'error', message: 'boom' } }));
    await ask.waitFor(); check(/Also add timolol \[words missing/.test(await box.inputValue()), 'the engine dies: the words on the screen are kept, and the place is marked');
    check(await page.locator(isNew ? '[data-testid=review-sign]' : 'button:has-text("Review & Sign")').first().isDisabled(), 'and nothing is signed over it');
    const more = page.getByTestId('more-add'); if (isNew) check(await more.isDisabled(), '"Add to the note" waits for the answer too');
    await ask.locator('button:has-text("Nothing missing")').click(); check(await ask.count() === 0, 'answered');
    if (isNew) check(await more.isEnabled(), 'then the words can be added to the note');

    // ---- 11. the note makes itself after Stop
    const EXAM = 'Lens clear both eyes. Macula flat both eyes.', END = ' Assessment: posterior vitreous detachment right eye. Plan: return in one year.';
    const fresh = async () => {
      const id = (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id; await page.goto(`${WEB}/visit?id=${id}`); await visitScreen(page); await box.waitFor();
      await page.evaluate(() => { const Real = window.AudioContext; window.AudioContext = class extends Real { createScriptProcessor() { const n = { connect() {}, disconnect() {} }; window.__node = n; return n; } createMediaStreamSource() { return { connect() {} }; } get sampleRate() { return 16000; } };
        window.__sound = (secs, level) => { for (let i = 0; i < secs * 10; i++) window.__node.onaudioprocess({ inputBuffer: { getChannelData: () => Float32Array.from({ length: 1600 }, (_, k) => (i % 5 < 4 ? level : 0) * Math.sin(k * 0.3)) } }); }; });
      return async () => (await api(`/encounters/${id}`, { token: prov })).notes.filter((n) => n.kind === 'ai_draft');
    };
    const say = async (text, lost = [], first = async () => {}) => { await speak(); await page.evaluate(() => window.__sound(3, 0.2)); const n = (await posts()).length; await mic.click(); await page.waitForFunction((k) => window.__posts.length > k, n); await first(); await answer(text, lost); };
    const never = async (made, n, msg) => { await page.waitForTimeout(1200); check((await made()).length === n && await box.isEditable(), msg); };
    let made = await fresh(); await say(EXAM); await never(made, 0, 'Stop in the middle of the exam makes no note');
    await say(END.trim());
    if (!isNew) await never(made, 0, 'the old screen still waits for its button');
    else {
      await page.getByTestId('note').waitFor(); await page.waitForTimeout(1200);
      check((await made()).length === 1 && (await made())[0].transcript === EXAM + END, 'the assessment and the plan were said: Stop is the only press, and the note holds every word');
      await say('Also start artificial tears.'); await never(made, 1, 'words said after the note never make a second one'); check(/artificial tears/.test(await page.locator('[data-testid=requirement][data-fix=dictation]').innerText()), 'they are shown as not in the note');
      made = await fresh(); await say(EXAM + END, [], async () => { await box.click(); await page.keyboard.type('Typed. '); }); await never(made, 0, 'typed into the box while the last words arrive: no note until the button is pressed'); check(await make.isEnabled(), 'and the button is there');
      made = await fresh(); await say(EXAM + END, [], async () => { await box.click(); }); await never(made, 0, 'the cursor stands in the text to correct it: no note, no key goes anywhere else');
      { // the same visit in a second window, opened before the note existed
        made = await fresh(); const id = new URL(page.url()).searchParams.get('id'); await api(`/encounters/${id}/process`, { token: prov, body: { transcript: 'Lens 2+ nuclear sclerosis both eyes. Assessment: cataract both eyes. Plan: observe.' } });
        await say(END.trim()); await page.getByTestId('note').waitFor(); await never(made, 1, 'another window made the note meanwhile: it is shown, not replaced');
        check(/cataract/.test(await page.locator('#f-assessment_text').inputValue()) && /vitreous detachment/.test(await box.inputValue()) && /vitreous detachment/.test(await page.locator('[data-testid=requirement][data-fix=dictation]').innerText()), 'and the words said here are kept and asked about');
      }
      made = await fresh(); await say(EXAM + END, [{ at: 21, from: 1, to: 2.8 }]); await ask.waitFor(); await never(made, 0, 'a passage without words: the question comes first');
      await ask.locator('button:has-text("Nothing missing")').click(); await never(made, 0, 'and the answer alone makes no note either'); await make.click(); await page.getByTestId('note').waitFor();
      made = await fresh(); await box.fill(EXAM + END); await say('', []); await never(made, 0, 'nothing was heard: the typed text makes no note by itself');
      made = await fresh(); await box.fill(EXAM + END); await speak(); await page.evaluate(() => window.__sound(3, 0.2)); await mic.click(); await page.evaluate(() => window.__ears.onmessage({ data: { type: 'error', message: 'boom' } })); await never(made, 0, 'an engine that died makes no note');
      // ---- 12. the bar
      while (await ask.count()) await ask.first().locator('button:has-text("Nothing missing")').click();
      await box.fill('Pressure 21 right, 24 left. Optic nerve 0.8 left eye. Assessment: open angle glaucoma, blepharitis. Plan: SLT left eye next week, start timolol twice a day.'); await make.click(); await page.getByTestId('note').waitFor(); await page.getByTestId('blocked-reason').waitFor();
      for (const width of [900, 1100, 1140, 1280, 1440]) {
        await page.setViewportSize({ width, height: 900 }); await page.waitForTimeout(150);
        const r = await page.locator('.actions').evaluate((b) => ({ high: b.getBoundingClientRect().height, over: Math.max(...[b, b.querySelector('.why2')].map((x) => x.scrollWidth - x.clientWidth)), tops: new Set([...b.querySelectorAll('button')].filter((x) => x.offsetParent).map((x) => { const y = x.getBoundingClientRect(); return Math.round((y.top + y.bottom) / 20); })).size }));
        check(r.high < 80 && r.over <= 1 && r.tops === 1, `the bar is one row at ${width} px: ` + JSON.stringify(r));
      }
      check(/before signing: ./.test(await page.getByTestId('blocked-reason').textContent()), 'a screen reader still gets the whole reason: ' + await page.getByTestId('blocked-reason').textContent());
      await page.screenshot({ path: `${SHOTS}/one_row_bar.png` });
    }
    check(!errs.length, 'no page error ' + errs.join('; '));
  } catch (e) { await page.screenshot({ path: SHOTS + '/speech_questions_fail.png' }).catch(() => {}); console.log((await box0(page)).slice(0, 1500)); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e.message); process.exit(1); });
async function box0(page) { return page.locator('[data-testid=dictation], main').first().innerText().catch(() => ''); }
