// Real-stack check of the note's open questions answered in words (lib/assistant/answers.ts, useAnswers.ts, components/encounter/AskedLine.tsx), built with NEXT_PUBLIC_ASSISTANT=1:
//  1. "What is still open?" marks the first question; typed answers do what the press does, one after the other, into the saved copy, and never into the dictated text;
//  2. Undo; a word no button holds, a warning about an allergy, and "keep it as plan text" where no such button stands: nothing is pressed;
//  3. dictated: only right behind a question that was asked, else the words are dictation; "Put ... in the text"; the assistant switched off: always dictation;
//  4. signing is never done by words;
//  5. the old visit screen: a note made again keeps what the doctor changed.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=answers_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { assistant } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
// The microphone and the speech model are pretend ones; everything between them (pauses, pieces, previews) is the page's own.
const EARS = () => {
  // a microphone of our own: every sentence is a tone whose pitch is its number; the pretend engine reads the numbers back out of the sound
  window.__words = []; window.__delay = 150; window.__log = [];
  const boot = () => { if (window.__ac) return; const ac = window.__ac = new AudioContext(); window.__dest = ac.createMediaStreamDestination(); const g = window.__gain = ac.createGain(); g.gain.value = 0; const o = window.__osc = ac.createOscillator(); o.connect(g); g.connect(window.__dest); o.start();
    const n = ac.createBufferSource(), b = ac.createBuffer(1, ac.sampleRate * 2, ac.sampleRate), d = b.getChannelData(0); for (let i = 0; i < d.length; i++) d[i] = (Math.random() - 0.5) * 0.001; n.buffer = b; n.loop = true; n.connect(window.__dest); n.start(); };
  navigator.mediaDevices.getUserMedia = async () => { boot(); await window.__ac.resume(); return window.__dest.stream.clone(); };
  window.__speak = async (words, ms = 900) => { boot(); const k = window.__words.push(words) - 1, t = window.__ac.currentTime + 0.02; window.__osc.frequency.setValueAtTime(400 + 100 * k, t); window.__gain.gain.setValueAtTime(0.3, t); window.__gain.gain.setValueAtTime(0, t + ms / 1000); await new Promise((r) => setTimeout(r, ms + 30)); };
  const read = (x) => { const F = 320, out = []; let run = [], quiet = 0; const end = () => { if (run.length >= 5) { const m = run.slice(1, -1).sort((a, b) => a - b)[Math.floor((run.length - 2) / 2)], k = Math.round((m - 400) / 100); if (out.at(-1) !== k) out.push(k); } run = []; };
    for (let i = 0; i + F <= x.length; i += F) { let s = 0, z = 0; for (let j = i; j < i + F; j++) { s += x[j] * x[j]; if (j > i && (x[j] >= 0) !== (x[j - 1] >= 0)) z++; } if (Math.sqrt(s / F) > 0.02) run.push(z * 25); else end(); } end(); return out.map((k) => window.__words[k] ?? '?' + k).join(' '); };
  window.Worker = class {
    constructor() { window.__ears = this; setTimeout(() => this.onmessage?.({ data: { type: 'ready' } }), 50); }
    postMessage(m) { if (!m.audio) return; const text = read(m.audio); setTimeout(() => { window.__log.push([m.final, m.id, text]); this.onmessage?.({ data: { type: 'text', id: m.id, text } }); }, window.__delay); }
    terminate() {}
  };
};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `do-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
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


const WORDS = 'Vision a little worse right eye. Lids 1+ blepharitis. Cornea clear both eyes. Macula OD intraretinal fluid. Macula OS flat. Assessment: wet AMD right eye, active. Plan: Eylea right eye today. Refer to cornea. Order OCT. Start timolol twice a day. Return in 4 weeks.';

(async () => {
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), PROV = own('provider@demo.example');
  const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Anna', last_name: 'Answer' + crypto.randomBytes(3).toString('hex').replace(/\d/g, 'k'), dob: '1949-02-17' } });
  await api(`/patients/${p.patient_id}/allergies`, { token: prov, body: { substance: 'sulfa' } });
  let E; const visit = async () => (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id;
  const copy = () => { const c = psql(`SELECT content FROM physician_drafts WHERE encounter_id = '${E}' ORDER BY revision DESC LIMIT 1`); return c ? JSON.parse(c) : null; }, notes = () => +psql(`SELECT count(*) FROM notes WHERE encounter_id = '${E}' AND kind = 'ai_draft'`);
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] }), ctx = await browser.newContext({ viewport: { width: 1366, height: 900 }, deviceScaleFactor: process.env.E2E_SHOTS ? 2 : 1, permissions: ['microphone'], timezoneId: 'UTC' }); await ctx.addInitScript(EARS);
  const page = await ctx.newPage(), errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); let dialogs = 0; page.on('dialog', (d) => { dialogs++; d.accept(); });
  const t = (id) => page.getByTestId(id), box = page.locator('#tx, textarea[aria-label="Dictation"]').first(), text = () => box.inputValue(), flat = (s) => s.replace(/\s+/g, ' ').trim();
  const shot = async (n) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${n}.png` }); } };
  const until = async (f, msg) => { for (let i = 0; i < 100; i++) { if (await f()) return; await page.waitForTimeout(150); } throw new Error('FAILED waiting: ' + msg); };
  const line = async () => flat((await t('asked').first().innerText().catch(() => '')) || ''), asked = async () => flat(await page.locator('.rv.asked').first().innerText().catch(() => '')), open = () => page.locator('[data-testid=review] .rv[data-open=true]').count();
  const saved = () => page.locator('[data-testid=save-state][data-s=saved]').waitFor(), tell = async (words) => { await page.waitForTimeout(900); await t('ask-box').fill(words); await t('ask-box').press('Enter'); await page.waitForTimeout(700); };
  const speak = (words, ms = Math.min(2500, 350 + 45 * words.length)) => page.evaluate(([w, m]) => window.__speak(w, m), [words, ms]);
  const phase = () => page.evaluate(() => document.querySelector('[data-testid=dictation]').dataset.phase);
  const micOn = async () => { if ((await phase()) !== 'recording') { await t('dict-toggle').click(); await page.waitForFunction(() => document.querySelector('[data-testid=dictation]').dataset.phase === 'recording'); await page.waitForTimeout(500); } };
  const micOff = async () => { if ((await phase()) === 'recording') await t('dict-toggle').click(); await page.waitForFunction(() => !/recording|finalizing/.test(document.querySelector('[data-testid=dictation]').dataset.phase)); await page.waitForTimeout(500); };
  const say = async (words) => { await page.waitForTimeout(700); await micOn(); await speak(words); await page.waitForTimeout(200); await micOff(); await page.waitForTimeout(700); };
  const begin = async (words, view = '') => { E = await visit(); await page.goto(`${WEB}/visit?id=${E}${view}`); await box.waitFor(); await page.waitForTimeout(800); await box.fill(words); };
  try {
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));

    // ---- 1. asked and answered, typed
    await begin(WORDS); await t('structure').click(); await t('note').waitFor(); await saved(); await assistant(page, 'screen'); await page.waitForTimeout(400);
    const n0 = await open(), was = await text(); check(await page.locator('.rv.asked').count() === 0, `${n0} questions, none is asked by itself`);
    await tell('What is still open?'); await until(async () => /Eylea|injection/i.test(await asked()), 'the first question is asked: ' + await asked()); check(await page.locator('.rv.asked').count() === 1 && await t('ask-drop').count() === 0, 'one question is marked, no panel over it'); await shot('answers-asked');
    await tell('done today, right eye'); await until(() => /67028/.test(JSON.stringify(copy()?.billing ?? '')), 'the injection'); check(/right eye/i.test(await line()) && /Undo/.test(await line()), 'it says what was done: ' + await line());
    await until(async () => /timolol/i.test(await asked()), 'the next one is asked: ' + await asked());
    await tell('right eye'); check(await t('write-rx').count() === 1 && !/timolol/i.test(JSON.stringify(copy().medications)), 'the eye alone fills the form in, nothing is prescribed: ' + await line()); await shot('answers-form');
    await tell('prescribe it'); await until(() => copy().medications.some((m) => /timolol/i.test(m.name)), 'prescribed'); check(copy().medications.length === 1 && copy().medications[0].eye === 'OD' && /twice/i.test(copy().medications[0].sig), 'timolol, right eye, twice a day: ' + JSON.stringify(copy().medications));
    await until(async () => /blepharitis/i.test(await asked()), 'the lids: ' + await asked());
    await tell('the lids are both eyes'); await until(() => /blepharitis/.test(JSON.stringify(copy().findings)), 'filed'); { const f = JSON.stringify(Object.fromEntries(Object.entries(copy().findings).filter(([k, v]) => /blepharitis/.test(v)))); check(/_od/.test(f) && /_os/.test(f), 'the lids of both eyes: ' + f); }
    check(await text() === was, 'no answer went into the dictated text');

    // ---- 2. Undo, and what is no answer
    await t('answer-undo').first().click(); await until(() => !/blepharitis/.test(JSON.stringify(copy().findings)), 'Undo'); check(/67028/.test(JSON.stringify(copy().billing)) && copy().medications.length === 1, 'takes back the last answer only');
    const still = JSON.stringify(copy()); await tell('what is still open?'); await tell('keep it as plan text'); check(/Please press one/.test(await line()) && await t('my-plan-keep').count() === 0, 'no such button here: ' + await line()); await shot('answers-press');
    await tell('done today'); check(/Please press one/.test(await line()), 'another card\'s word: ' + await line()); check(JSON.stringify(copy()) === still, 'nothing was changed by either');
    await tell('what is the last pressure?'); check(await page.locator('.rv.asked').count() === 0, 'asking something else ends the question'); await page.keyboard.press('Escape'); await tell('left eye'); await page.waitForTimeout(500); check(JSON.stringify(copy()) === still, 'and "left eye" answers nothing any more'); await page.keyboard.press('Escape');

    // ---- 3. dictated
    await say('Both eyes.'); check(/Both eyes\.$/.test(await text()) && JSON.stringify(copy()) === still, 'no question was asked: it is dictation'); await box.fill(was);
    await tell('next question'); await until(async () => /blepharitis/i.test(await asked()), 'asked: ' + await asked()); await say('Both eyes.');
    await until(() => /blepharitis/.test(JSON.stringify(copy().findings)), 'the dictated answer: ' + await line()); check(await text() === was, 'it is not in the text'); await shot('answers-said');
    await t('answer-text').first().click(); await until(() => !/blepharitis/.test(JSON.stringify(copy().findings)), 'taken back'); check(/Both eyes\.$/.test(await text()), 'and the words stand in the text'); await box.fill(was);
    await tell('next question'); await until(async () => /blepharitis/i.test(await asked()), 'asked again'); await say('The cornea has a scar in the left eye.'); check(/scar in the left eye\.$/.test(await text()) && !/scar/.test(JSON.stringify(copy().findings)), 'a finding behind a question is dictation: ' + (await text()).slice(-60)); await box.fill(was);
    // half a sentence, a heading, and who types right behind an answer (all found by a reviewer)
    const lids = async () => { for (let i = 0; i < 6; i++) { await tell('next question'); if (/blepharitis/i.test(await asked())) return; } throw new Error('FAILED: the lids are not asked: ' + await asked()); }, filed = () => /blepharitis/.test(JSON.stringify(copy().findings));
    await lids(); await say('There is a new corneal ulcer in the'); check(/type the answer/.test(await line()), 'only the next passage may answer: ' + await line()); await say('left eye.'); await page.waitForTimeout(1200); check(/ulcer in the left eye\.$/.test(await text()) && !filed(), 'the end of a sentence is no answer: ' + (await text()).slice(-50)); await box.fill(was);
    await lids(); await say('Right eye.'); await until(filed, 'an answer so far'); await say('Cornea scar inferiorly.'); await until(() => !filed(), 'it was a heading: taken back'); check(/ Right eye\. Cornea scar inferiorly\.$/.test(await text()) && /still open/.test(await line()), 'both stand in the text, in that order: ' + await line()); await shot('answers-heading'); await box.fill(was);
    await lids(); await tell('both eyes'); await until(filed, 'answered'); { const plan = page.locator('#f-plan_text'); await plan.click(); await plan.press('End'); await page.keyboard.type(' Call at once if vision drops.', { delay: 15 }); await page.waitForTimeout(2500); check(await t('answer-undo').count() === 0 && /Call at once/.test(await plan.inputValue()), 'what was typed since cannot be undone with the answer'); }
    // "undo that" takes back the newest change: the answer, not the correction before it
    await begin('Cornea clear both eyes. Macula flat both eyes. Assessment: primary open angle glaucoma both eyes, mild. Plan: Start latanoprost at bedtime. Return in 4 weeks.'); await t('structure').click(); await t('note').waitFor(); await saved(); await assistant(page, 'screen');
    await tell('Return in 3 months instead.'); await t('fix-press').first().click(); await until(() => /3 months/.test(copy().follow_up), 'corrected'); await tell('what is still open?'); await until(async () => /latanoprost/i.test(await asked()), 'asked: ' + await asked()); const cards = await open();
    await tell('keep it as plan text'); await until(async () => await open() === cards - 1, 'answered'); await tell('undo that'); await until(async () => await open() === cards, 'the answer is taken back'); check(/3 months/.test(copy().follow_up), 'and the correction stands');
    // a dictated eye never prescribes
    const w2 = await text(); await tell('next question'); await until(async () => /latanoprost/i.test(await asked()), 'asked again'); await say('Left eye.'); await page.waitForTimeout(1500); check(!/latanoprost/i.test(JSON.stringify(copy().medications)) && /prescribe it/i.test(await line()), 'the eye is chosen, nothing is prescribed: ' + await line()); await shot('answers-eye-said');
    await t('answer-text').first().click(); await page.waitForTimeout(600); check(/ Left eye\.$/.test(await text()) && await t('write-rx-file').count() === 0 && await page.locator('.rv .acts .eyes button[aria-pressed=true], .rv .rvbody .eyes button[aria-pressed=true]').count() === 0, 'and into the text, nothing is chosen any more'); await box.fill(w2);
    await tell('next question'); await say('Left eye.'); await page.waitForTimeout(700); await say('Prescribe it.'); await until(() => copy().medications.some((m) => /latanoprost/i.test(m.name) && m.eye === 'OS'), 'two dictated answers prescribe it: ' + await line()); check(await text() === w2, 'neither is in the text');
    // what the doctor typed and chose stays when a dictated eye is taken back; without directions the form says so (found by a reviewer)
    await begin('Lids 1+ blepharitis. Cornea clear both eyes. Lens 2+ nuclear sclerosis. Disc pallor. Assessment: wet AMD right eye, active. Plan: Start timolol twice a day, then as we discussed. Order OCT macula both eyes. Return in 4 weeks.'); await t('structure').click(); await t('note').waitFor(); await saved(); await assistant(page, 'screen');
    const reach = async (rx) => { for (let i = 0; i < 6; i++) { await tell('next question'); if (rx.test(await asked())) return; } throw new Error('FAILED: not asked: ' + rx); }, form = () => page.locator('[data-testid=write-rx] textarea').inputValue(), eye = () => page.locator('[data-testid=write-rx] select').inputValue();
    await reach(/timolol/i); await tell('prescribe it, both eyes'); await until(() => copy()?.medications?.some((m) => m.eye === 'OU'), 'eye and yes in one answer: ' + await line()); await t('answer-undo').first().click(); await until(() => !copy().medications.length, 'and undone');
    await t('write-it').first().click(); await page.locator('[data-testid=write-rx] textarea').fill('twice a day for 2 weeks, shake well'); await reach(/timolol/i); await say('Right eye.'); check(await eye() === 'OD', 'a dictated eye in the open form');
    await say('Conjunctiva quiet and white.'); await until(async () => /still open/.test(await line()), 'taken back'); check(await form() === 'twice a day for 2 weeks, shake well' && await eye() === '', 'only the eye is empty again, the typed directions stay'); await page.locator('[data-testid=write-rx]').getByText('Cancel').click();
    await reach(/Exam/); const row = page.locator('.rv.asked .xlines li'); check(await row.count() === 3, 'three lines'); await row.nth(0).getByRole('button', { name: 'Left' }).click(); await say('Lens, right eye.'); check(await row.nth(1).locator('button[aria-pressed=true]').innerText() === 'Right', 'the lens has its eye'); await say('Vitreous clear.'); await until(async () => /still open/.test(await line()), 'taken back');
    check(await row.nth(0).locator('button[aria-pressed=true]').innerText() === 'Left' && await row.nth(1).locator('button[aria-pressed=true]').count() === 0, 'the line chosen by hand keeps its eye');
    // "Undo" pressed while the answer is still being saved
    let wait = 2500; const slow = async (r) => { if (wait && r.request().method() !== 'GET') await new Promise((x) => setTimeout(x, wait)); await r.continue().catch(() => {}); }; await page.route(/physician-draft/, slow);
    { const n = await page.locator('.rv[data-open=true]').count(); await reach(/OCT|timolol|ophth/i); const q = await asked(); await tell('leave it out'); if (/Please press/.test(await line())) await tell('keep it as plan text'); await t('answer-undo').first().click(); await page.waitForTimeout(400); check(await t('answer-undo').count() === 0 && await page.locator('.rv[data-open=true]').count() >= n - 1, 'Undo while saving takes the answer back: ' + q.slice(0, 60)); }
    wait = 0; await page.waitForTimeout(3000);
    // the microphone stays on: each answer is taken after its own pause, also when it is short or said soon after the question
    await begin('Lids 1+ blepharitis. Cornea clear both eyes. Assessment: primary open angle glaucoma both eyes, mild. Plan: Start latanoprost at bedtime. Return in 4 weeks.'); await t('structure').click(); await t('note').waitFor(); await saved(); await assistant(page, 'screen'); const w3 = await text();
    await reach(/blepharitis/i); await micOn(); await page.waitForTimeout(2500); await reach(/blepharitis/i); await speak('Both eyes.'); await until(filed, 'taken without another word'); await until(async () => /latanoprost/i.test(await asked()), 'the next question'); await page.waitForTimeout(1000); await speak('Left eye.');
    await until(async () => /prescribe it/i.test(await line()), 'the next answer, said a second later: ' + await line()); check(filed(), 'the first answer stands'); await page.waitForTimeout(900); await speak('Prescribe it.'); await until(() => copy().medications.some((m) => /latanoprost/i.test(m.name) && m.eye === 'OS'), 'prescribed'); check(await text() === w3, 'no answer is in the text'); await speak('Conjunctiva quiet both eyes.'); await micOff(); check(/ Conjunctiva quiet both eyes\.$/.test(await text()) && filed(), 'and dictation goes on as before');
    await begin(WORDS); await t('structure').click(); await t('note').waitFor(); await saved();
    await assistant(page, 'off'); await page.waitForTimeout(500); check(await page.locator('.rv.asked').count() === 0, 'switched off: no question is asked'); await say('Both eyes.'); check(/Both eyes\.$/.test(await text()), 'and all of it is dictation');

    // ---- 4. a warning, and the signature
    await begin('Cornea clear both eyes. Macula flat both eyes. Assessment: primary open angle glaucoma both eyes, mild. Plan: start acetazolamide 250 mg twice a day by mouth. Return in 4 weeks.'); await t('structure').click(); await t('note').waitFor(); await saved(); await assistant(page, 'screen');
    await tell('next question'); await tell('prescribe it'); await until(() => copy().medications.length === 1, 'acetazolamide is prescribed');
    const alert = page.locator('.rv[data-open=true][data-kind=alert], .rv[data-open=true][data-kind=allergy]').first(); await alert.waitFor(); const before = JSON.stringify(copy());
    for (let i = 0; i < 8 && !/^(alert|allergy)$/.test(await page.locator('.rv.asked').first().getAttribute('data-kind').catch(() => '')); i++) await tell('next question');
    check(/^(alert|allergy)$/.test(await page.locator('.rv.asked').first().getAttribute('data-kind')), 'the warning is asked: ' + await asked());
    for (const x of ['yes', 'confirm', 'confirm it', 'as dictated', flat(await alert.locator('.acts button').first().innerText())]) { await tell(x); check(/answered by a press only/.test(await line()), `"${x}": ` + await line()); } await shot('answers-warning');
    check(await page.locator('.rv[data-open=true][data-kind=alert], .rv[data-open=true][data-kind=allergy]').count() > 0 && JSON.stringify(copy()) === before, 'the warning still stands');
    for (const x of ['sign it', 'sign the note', 'yes, sign']) await tell(x); check(psql(`SELECT status FROM encounters WHERE encounter_id = '${E}'`) !== 'signed' && await page.locator('[role=dialog]').count() === 0, 'nothing is signed by words');

    // ---- 5. the old visit screen
    await begin('Cornea clear both eyes. Macula flat both eyes. Assessment: primary open angle glaucoma both eyes, mild, stable. Plan: observe. Order visual field both eyes. Return in 4 months.', '&view=classic'); await page.waitForSelector('.card.banner');
    const make = async () => { const n = notes(); await page.locator('button.big', { hasText: /structure/i }).click(); await until(() => notes() === n + 1, 'a note'); await page.waitForTimeout(2200); };
    await make(); const field = (name) => page.locator('textarea, input').filter({ visible: true }).evaluateAll((all, v) => all.findIndex((x) => x.id !== 'tx' && x.getAttribute('aria-label') !== 'Dictation' && x.value === v), name);
    const put = async (old, v) => { const i = await field(old); check(i >= 0, `the box that says "${old}"`); await page.locator('textarea, input').filter({ visible: true }).nth(i).fill(v); await page.waitForTimeout(1800); };
    await put(copy().follow_up, 'Return in 6 months'); await put(copy().findings.assessment_text, 'primary open angle glaucoma both eyes, moderate'); await until(() => /6 months/.test(copy().follow_up) && /moderate/.test(copy().findings.assessment_text), 'corrected by hand'); dialogs = 0;
    await box.fill(await text() + ' Pupils round and reactive both eyes.'); await make(); await shot('answers-old-screen');
    check(dialogs === 0, 'no warning that corrections are replaced'); check(/6 months/.test(copy().follow_up) && /moderate/.test(copy().findings.assessment_text), 'old screen, made again: the corrections stand: ' + copy().follow_up); check(/round/.test(JSON.stringify(copy().findings)), 'and the new finding is in the note');
    check(await field(copy().follow_up) >= 0 && await field(copy().findings.assessment_text) >= 0, 'and that is what the screen shows'); check(!/another window/i.test(await page.locator('main, body').first().innerText()), 'no false talk of another window');
    await put(copy().follow_up, 'Return in 5 months'); await until(() => /5 months/.test(copy().follow_up), 'and it goes on saving');
    { const n = notes(); await page.locator('button.big', { hasText: /structure/i }).click(); await until(async () => /Nothing new was said/.test(await page.locator('body').innerText()), 'nothing new: it says so'); check(notes() === n && /5 months/.test(copy().follow_up), 'and the note stays as it is'); }
    // "Keep this screen" says "saved" only when it is
    { const two = await ctx.newPage(); await two.goto(page.url()); await two.waitForSelector('.card.banner'); await two.waitForTimeout(1500); const f = two.locator('textarea, input').filter({ visible: true }), i = await f.evaluateAll((all) => all.findIndex((x) => x.value === 'Return in 5 months')); await f.nth(i).fill('Return in 9 months'); await until(() => /9 months/.test(copy().follow_up), 'the other window saved'); await two.close(); }
    await page.bringToFront(); await put('Return in 5 months', 'Return in 2 months'); const refuse = (r) => (r.request().method() === 'GET' ? r.continue() : r.abort()); await page.route(/physician-draft/, refuse); await page.getByRole('button', { name: /Keep this screen/ }).click(); await until(async () => /Not saved over the other version yet/.test(await page.locator('body').innerText()), 'not saved: it says so'); check(/9 months/.test(copy().follow_up), 'the other version still stands');
    await page.unroute(/physician-draft/, refuse); await until(() => /2 months/.test(copy().follow_up), 'and it is saved as soon as that works');
    // a note nobody touched is made anew, as before
    await begin('Cornea clear both eyes. Return in 4 months.', '&view=classic'); await page.waitForSelector('.card.banner'); await make(); await box.fill('Cornea clear both eyes. Return in 3 months.'); await make(); check(/3 months/.test(copy().follow_up), 'an untouched note is made anew: ' + copy().follow_up);

    check(errs.length === 0, 'no page errors ' + errs.join(' | '));
    console.log('answers: all checks passed');
  } catch (e) { await page.screenshot({ path: '/tmp/answers-failed.png', fullPage: true }).catch(() => {}); console.error('line:', await line().catch(() => ''), '\nasked:', await asked().catch(() => ''), '\ntext:', await text().catch(() => ''), errs); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
