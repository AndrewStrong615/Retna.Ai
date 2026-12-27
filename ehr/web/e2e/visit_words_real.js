// Real-stack check, on both visit screens (e2e/visit.js): what a physician said, typed or should know is never lost in silence.
//  1. words dictated after the note was made: shown as "not in this note yet", signing waits for a decision (make the note again, or leave them out);
//  2. leaving the page asks first while such words, or an amendment, are not saved;
//     once, whichever way (a link, J / K, signing out); a yes leaves for good; a session that ended covers the chart without any question;
//  2b. "make the note again" asks before it replaces corrections, also those saved before the page was opened;
//  2c. the microphone: words still being written down count as unsaved and hold the signature, a stop is a stop, a speech engine that hangs lets go;
//  3. a visit that is not today's says its day; a correction to an OLDER visit is on the page without a press.
// Synthetic patient only. Run: NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1|0 E2E_REBUILD=1 E2E_SCRIPTS=visit_words_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen, pressSign, inMenu } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
// The microphone is Chromium's pretend one; only the speech model is replaced, by a worker that answers when the test says so (window.__hear).
const EARS = () => {
  window.__posts = []; window.__mics = [];
  const real = navigator.mediaDevices?.getUserMedia.bind(navigator.mediaDevices);
  if (real) navigator.mediaDevices.getUserMedia = async (c) => { const s = await real(c); window.__mics.push(s); return s; };
  window.__micOn = () => window.__mics.some((s) => s.getTracks().some((t) => t.readyState === 'live'));
  window.Worker = class {
    constructor() { window.__ears = this; }
    postMessage(m) { if (m.audio) window.__posts.push(m.id); }
    terminate() { this.gone = true; }
  };
  window.__ready = () => window.__ears.onmessage({ data: { type: 'ready' } });
  window.__hear = (id, text) => window.__ears.onmessage({ data: { type: 'text', id, text } });
};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `nc-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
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

(async () => {
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), PROV = own('provider@demo.example');
  const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Wanda', last_name: 'Words' + crypto.randomBytes(3).toString('hex'), dob: '1956-03-09', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' } });
  const visit = async () => (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id;
  const signed = async (daysAgo, transcript) => {   // an earlier visit, dated back
    const e = await visit(), n = await api(`/encounters/${e}/process`, { token: prov, body: { transcript } });
    psql(`UPDATE encounters SET date_of_service = current_date - ${daysAgo} WHERE encounter_id = '${e}'`);
    await api(`/encounters/${e}/sign`, { token: prov, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) });
    return e;
  };
  const older = await signed(200, 'Lens OS 2+ NS. Assessment: cataract OS. Plan: return 6 months.');
  await api(`/encounters/${older}/amend`, { token: prov, body: { text: 'CORRECTION: the cataract is in the RIGHT eye' } });
  await signed(100, 'Lens OD 1+ NS. Assessment: cataract OD. Plan: return 3 months.');
  const E = await visit();

  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] });
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 900 }, permissions: ['microphone'] }); await ctx.addInitScript(EARS);
  const page = await ctx.newPage(), errs = [];
  page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message));
  // Everything below is about words that could NOT be kept on the server (words_saved_real.js: those that are). Not with route(): it holds every request while this script sleeps.
  await ctx.addInitScript(() => { const real = window.fetch; window.fetch = (u, o) => (/\/spoken-words$/.test(String(u)) ? Promise.reject(new TypeError('no connection')) : real(u, o)); });
  let leave = true; const asked = []; page.on('dialog', (d) => { asked.push(d.type()); return leave ? d.accept() : d.dismiss(); });
  try {
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    const open = async (id) => { await page.goto(`${WEB}/visit?id=${id}`); return await visitScreen(page) === 'workspace'; };
    const isNew = await open(E);
    const box = page.locator(isNew ? '#tx' : 'textarea[aria-label="Dictation"]'), makeIt = page.locator(isNew ? '[data-testid=structure]' : 'button:has-text("tructure")'),
      make = { click: async () => { if (isNew && !await makeIt.count()) await box.focus(); await makeIt.click(); } };      // once there is a note, "Make the note again" stands beside the words as soon as the cursor is in them
    const sign = page.locator(isNew ? '[data-testid=review-sign]' : 'button:has-text("Review & Sign")'), more = page.locator(isNew ? '[data-testid=requirement][data-fix=dictation]' : '[data-testid=more]'), out = page.getByTestId('more-out');
    const today = () => page.locator('a:visible', { hasText: /^Today$/ }).last();      // an ordinary link off the page
    const signable = () => page.waitForFunction((n) => { const b = n ? document.querySelector('[data-testid=review-sign]') : [...document.querySelectorAll('button')].find((x) => /Review & Sign/.test(x.textContent)); return b && !b.disabled; }, isNew);

    // ---- 3. before anything is said
    const text = await page.innerText('body');
    check(/CORRECTION: the cataract is in the RIGHT eye/.test(text), 'a correction to the visit before last is on the page without a press');
    if (isNew) {
      check(await page.getByTestId('visit-day').count() === 0, "today's visit does not repeat its date");
      await page.click('summary:has-text("Earlier visits")');
      check(/return 6 months/.test(await page.innerText('[data-testid=context]')), 'and an earlier visit shows its plan');
    }

    // ---- 1. words after the note
    const FIRST = 'Lens OU 1+ NS. Assessment: cataract OU. Plan: return 1 year.';
    await box.fill(FIRST); await make.click(); await page.waitForSelector(isNew ? '[data-testid=note]' : 'text=Draft note');
    await signable(); check(await more.count() === 0, 'a note of everything that was said: nothing is asked');
    await box.fill(FIRST + '\n '); await signable(); check(await more.count() === 0, 'spaces are not words');
    await box.fill(FIRST + ' Start timolol OS twice daily.');
    await more.waitFor();
    check(/Start timolol OS twice daily/.test(await more.innerText()) && !/cataract OU/.test(await more.innerText()) && await sign.isDisabled(), 'said after the note was made: shown, and the note cannot be signed over it');
    await page.screenshot({ path: `${SHOTS}/words_${isNew ? 'new' : 'old'}.png`, fullPage: true });
    // ---- 2. leaving with them
    leave = false; asked.length = 0; await today().click().catch(() => {}); await page.waitForTimeout(300);
    check(asked.length === 1 && /visit/.test(page.url()) && /timolol/.test(await box.inputValue()), 'leaving the page asks once, and staying keeps the words');
    leave = true;
    await out.click(); await signable();
    check(await box.inputValue() === FIRST && await more.count() === 0, '"Leave these words out": the box holds what the note was made from, and it can be signed');
    await box.fill(FIRST + ' Start timolol OS twice daily.'); await more.waitFor();
    await (isNew ? page.getByTestId('more-again') : make).click();
    await more.waitFor({ state: 'detached' });
    await page.waitForFunction(() => [...document.querySelectorAll('input, textarea')].some((x) => x.id !== 'tx' && x.getAttribute('aria-label') !== 'Dictation' && /timolol/i.test(x.value)) || /timolol/i.test(document.querySelector('[data-testid=note]')?.textContent ?? ''));
    check(true, 'made again: the timolol is in the note');
    // the page loaded again: the box holds the dictation of the note, nothing is asked
    await page.waitForTimeout(2500); await open(E); await page.waitForSelector(isNew ? '[data-testid=note]' : 'text=Draft note');
    check(await more.count() === 0 && /timolol/.test(await box.inputValue()), 'opened again: the dictation is there and nothing is asked');

    // ---- 2b. corrections, saved before this page was opened, are not replaced without a question
    const assessment = page.locator(isNew ? '#f-assessment_text' : 'label:has-text("Assessment") textarea'), before = await assessment.inputValue();
    const drafts = () => +psql(`SELECT count(*) FROM notes WHERE encounter_id = '${E}' AND kind = 'ai_draft'`), again = async () => { asked.length = 0; await make.click(); await page.waitForTimeout(400); return isNew ? page.locator('[role=alertdialog]').count() : asked.length; };
    const saved = (t) => { for (let i = 0; i < 40; i++) { if (psql(`SELECT count(*) FROM physician_drafts WHERE encounter_id = '${E}' AND content->'findings'->>'assessment_text' = ${lit(t)}`) === '1') return true; execFileSync('sleep', ['0.25']); } return false; };
    leave = false;
    await assessment.fill('cataract OU, my own words'); check(saved('cataract OU, my own words'), 'a correction is saved');
    // the row is there a moment before the page has its answer; until then it asks before it is left, and this script says no (page.goto: net::ERR_ABORTED)
    await page.waitForFunction(() => window.dispatchEvent(new Event('beforeunload', { cancelable: true })));
    await open(E); await page.waitForSelector(isNew ? '[data-testid=note]' : 'text=Draft note'); await page.waitForTimeout(500);
    let v = drafts();
    if (isNew) {      // the new screen keeps the correction, so there is nothing to ask; the old one still replaces it, after its warning
      check(await again() === 0, 'opened again, "make the note again" needs no warning'); await page.locator('text=your note stays as it is').waitFor();
      check(drafts() === v && await assessment.inputValue() === 'cataract OU, my own words', 'nothing new was said: the corrected note stays as it is');
      await box.fill(await box.inputValue() + ' Vitreous clear OU.'); await make.click();
      for (let i = 0; i < 40 && drafts() === v; i++) await page.waitForTimeout(250);
      await signable(); check(drafts() === v + 1 && await assessment.inputValue() === 'cataract OU, my own words' && /clear/.test(psql(`SELECT content->'findings'->>'vitreous_od' FROM physician_drafts WHERE encounter_id = '${E}' ORDER BY revision DESC LIMIT 1`)), 'made again: the correction and the new finding stand in it'); check(await page.locator('text=your note stays as it is').count() === 0, 'and the line about nothing new is gone');
    } else check(await again() === 1 && drafts() === v && await assessment.inputValue() === 'cataract OU, my own words', 'opened again, "make the note again" asks before it replaces the correction');
    await assessment.fill(before); saved(before);
    if (isNew) await box.fill('Vitreous clear OU. ' + FIRST + ' Start timolol OS twice daily.');      // an exam finding said behind the plan is asked about
    v = drafts(); check(await again() === 0, 'nothing corrected: it does not ask');
    for (let i = 0; i < 40 && drafts() === v; i++) await page.waitForTimeout(250);
    check(drafts() === v + 1, 'and makes the note'); await signable();

    // ---- 2. every way out asks once; a no keeps everything
    const F = await visit();   // someone else's turn: J leads there
    await open(E); await page.waitForSelector(isNew ? '[data-testid=note]' : 'text=Draft note'); await signable();
    await box.fill(await box.inputValue() + ' Uses a cane.'); await more.waitFor();
    const blur = () => page.evaluate(() => document.activeElement?.blur()), J = async () => { await blur(); asked.length = 0; await page.keyboard.press('j'); await page.waitForTimeout(400); await page.keyboard.press('k'); await page.waitForTimeout(400); };
    await J(); check(asked.length >= 1 && page.url().includes(E) && /cane/.test(await box.inputValue()), 'J and K ask, and a no keeps the words');
    asked.length = 0; await page.click('button:has-text("Sign out")'); await page.waitForTimeout(600);
    check(asked.length === 1 && page.url().includes(E) && /cane/.test(await box.inputValue()), '"Sign out" asks before it signs out, and a no keeps the words');
    check((await page.evaluate(() => fetch('/api/auth/me', { headers: { Authorization: 'Bearer ' + sessionStorage.getItem('token') } }).then((r) => r.status))) === 200, 'and the session');
    leave = true; asked.length = 0; if (isNew) await page.getByTestId('visit-menu').click(); await page.locator('a', { hasText: isNew ? 'Open full chart' : 'Full chart' }).first().click(); await page.waitForURL('**/patient?**');
    check(asked.length === 1, 'a yes: one question, not two');
    leave = false; await page.goBack(); await page.waitForFunction(() => !document.documentElement.dataset.covered); await page.waitForSelector(isNew ? '[data-testid=note]' : 'text=Draft note');
    await box.fill(await box.inputValue() + ' Uses a stick.'); await more.waitFor();
    asked.length = 0; await today().click().catch(() => {}); await page.waitForTimeout(300);
    check(asked.length === 1 && page.url().includes(E), 'back again with the Back button: the earlier yes does not count any more');
    leave = true;

    // ---- 2c. the microphone
    const mic = page.locator(isNew ? '[data-testid=dict-toggle]' : 'button.big').first(), micOn = () => page.evaluate(() => window.__micOn()), posts = () => page.evaluate(() => window.__posts.length);
    const heard = async (n) => { for (let i = 0; i < 40 && await posts() < n; i++) await page.waitForTimeout(250); return page.evaluate(() => window.__posts.at(-1)); };
    const fresh = async () => { await open(E); await page.waitForSelector(isNew ? '[data-testid=note]' : 'text=Draft note'); await signable(); };
    await fresh(); await mic.click(); await page.waitForFunction(() => window.__micOn());
    check(await sign.isDisabled(), 'the speech model is still loading, but the microphone is on: the note cannot be signed');
    leave = false; asked.length = 0; await today().click(); await page.waitForTimeout(300); check(asked.length === 1 && page.url().includes(E), 'and leaving asks');
    await page.waitForTimeout(1200); await mic.click(); check(!await micOn(), 'it can be stopped before the model is loaded: the microphone is off');
    check(await sign.isDisabled(), 'stopped before a single word was written down: the note cannot be signed yet');
    // The engine answers EVERY piece it was sent, in the order they came. On a slow machine the microphone is on long enough for two, and the page rightly waits for both.
    const hear = (text) => page.evaluate((t) => { const all = [...new Set(window.__posts)]; all.forEach((id, i) => window.__hear(id, i === all.length - 1 ? t : '')); }, text);
    await heard(1); await page.evaluate(() => window.__ready()); await hear('Start brimonidine OD twice daily.'); await more.waitFor();
    check(/brimonidine/.test(await more.innerText()) && await sign.isDisabled() && !await micOn(), 'the last words arrive after Stop: shown, not signed over');
    await out.click(); await signable();
    // "Make the note again" while dictating waits for the last words, however long they take
    await page.waitForTimeout(500); await mic.click(); await page.waitForFunction(() => window.__micOn()); await page.waitForTimeout(1500); v = drafts(); await make.click(); await page.waitForTimeout(2500);
    check(drafts() === v && !await micOn(), '"make the note again" while dictating: it stops and waits for the last words');
    check(await assessment.isDisabled(), 'meanwhile nothing can be typed into the note that is about to be replaced');
    await page.click('[data-testid=no-wait]');
    for (let i = 0; i < 40 && await assessment.isDisabled(); i++) await page.waitForTimeout(50);   // the page draws once more
    check(await assessment.isEnabled() && await sign.isDisabled() && drafts() === v, '"Keep this note for now": the note can be used again, nothing was replaced, and it cannot be signed while words are due');
    await make.click();
    await hear('Start brimonidine OD twice daily.');
    for (let i = 0; i < 40 && drafts() === v; i++) await page.waitForTimeout(250);
    check(/brimonidine/.test(psql(`SELECT transcript FROM notes WHERE encounter_id = '${E}' AND kind = 'ai_draft' ORDER BY version DESC LIMIT 1`)), 'and they are in the note');
    // one short word right before Stop is sent too; silence is not (the model invents words for silence)
    await page.waitForTimeout(1500); await fresh();
    await page.evaluate(() => { window.AudioContext = class { sampleRate = 16000; destination = {}; createScriptProcessor() { return (window.__node = { connect() {}, disconnect() {} }); } createMediaStreamSource() { return { connect() {} }; } close() {} };
      window.__sound = (level) => window.__node.onaudioprocess({ inputBuffer: { getChannelData: () => new Float32Array(4800).fill(level) } }); });
    await mic.click(); await page.waitForFunction(() => window.__node?.onaudioprocess); await page.evaluate(() => window.__sound(0)); await page.waitForTimeout(500); /* sooner it is a double click */ await mic.click(); await signable();
    check(await posts() === 0, 'a third of a second of silence: nothing to write down');
    await page.waitForTimeout(500); await page.evaluate(() => { window.__node = null; }); await mic.click(); await page.waitForFunction(() => window.__node?.onaudioprocess); await page.evaluate(() => window.__sound(0.3)); await page.waitForTimeout(500); await mic.click(); await page.waitForTimeout(200);
    check(await posts() === 1 && await sign.isDisabled(), 'a third of a second of speech right before Stop is written down as well');
    // a draft that failed: trying again asks about what was corrected meanwhile
    if (isNew) {
      leave = true; await fresh(); await page.route('**/process', (r) => r.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"synthetic failure"}' }));
      await make.click(); await page.getByTestId('gen-failed').waitFor(); await page.unroute('**/process'); await assessment.fill('typed after the failure');
      await page.getByTestId('gen-failed').locator('button').click(); await page.getByTestId('gen-failed').waitFor({ state: 'detached' }); await signable();
      check(await assessment.inputValue() === 'typed after the failure', '"Try again" after a failed draft keeps what was typed since');
      await assessment.fill(before); await box.fill(await box.inputValue() + ' Uses a cane.'); await more.waitFor();
      leave = false; asked.length = 0; await inMenu(page, 'visit-menu', 'save-exit'); await page.waitForTimeout(1500);
      check(asked.join() === 'confirm' && page.url().includes(E), '"Save & exit" with words that no note holds asks, on an iPad too');
      await out.click();
    }
    leave = true; await page.waitForTimeout(1500);
    await page.clock.install(); await fresh(); await mic.click(); await page.waitForFunction(() => window.__micOn()); await page.evaluate(() => window.__ready()); await page.waitForTimeout(1500); await mic.click();
    check(await sign.isDisabled(), 'a speech engine that does not answer holds the signature');
    await page.clock.fastForward(95000); await page.getByText(/Your last words are missing: see below/).waitFor();
    check(/words missing \d\d:\d\d:\d\d/.test(await box.inputValue()) && await sign.isDisabled(), 'but not for ever: after 90 seconds the page says which words are missing, and they are not signed over');
    await page.getByTestId('heard-missing').getByRole('button', { name: 'Nothing missing' }).click(); await signable();
    check(!/words missing/.test(await box.inputValue()), 'and one press answers it');

    // ---- a signature on its way: nothing can be said into a note that is already being signed
    if (isNew) {
      const S = await visit(); await api(`/encounters/${S}/process`, { token: prov, body: { transcript: FIRST } });
      await open(S); await signable(); let go; const held = new Promise((r) => { go = r; });
      await page.route('**/sign', async (r) => { await held; await r.continue(); });
      await sign.click(); await pressSign(page); await page.waitForTimeout(500);
      check(await box.isDisabled() && await mic.isDisabled(), 'while the signature is on its way nothing can be dictated or typed');
      asked.length = 0; go(); await page.waitForSelector('[data-testid=signed-note]'); await page.unroute('**/sign');
    }

    // ---- a picture that is still on its way is not "no imaging"
    if (isNew) {
      await api(`/patients/${p.patient_id}/imaging`, { token: prov, body: { kind: 'oct_macula', eye: 'OD', encounter_id: E } });
      await open(E); await page.getByText('No picture has arrived yet.').waitFor();
      check(!/No imaging studies on file/.test(await page.innerText('[data-testid=imaging]')), 'a scan without a picture yet is shown as such');
    }

    // ---- 3. a visit of another day, open and signed; 2. a typed amendment
    psql(`UPDATE encounters SET date_of_service = current_date - 3 WHERE encounter_id = '${E}'`);
    const say = (d) => new Date(psql(`SELECT date_of_service FROM encounters WHERE encounter_id = '${d}'`) + 'T12:00:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
    for (const [id, what] of [[E, 'an unsigned visit'], [older, 'a signed visit']]) {
      await open(id);
      if (isNew) check((await page.getByTestId('visit-day').innerText()).includes(say(id)), `${what} of another day says which day`);
    }
    await page.fill('input[aria-label="Amendment"]', 'half an amendment');
    leave = false; asked.length = 0; await today().click().catch(() => {}); await page.waitForTimeout(300);
    check(asked.length === 1 && await page.inputValue('input[aria-label="Amendment"]') === 'half an amendment', 'an amendment that is still being typed: leaving asks first');
    await blur(); asked.length = 0; await page.keyboard.press('k'); await page.waitForTimeout(400);
    check(asked.length === 1 && await page.inputValue('input[aria-label="Amendment"]') === 'half an amendment', 'so does K');
    // ---- the session ends while something is unsaved: the chart goes at once, without a question, and the sign-in page says what happened
    leave = true; await open(E); await page.waitForSelector(isNew ? '[data-testid=note]' : 'text=Draft note'); await box.fill(await box.inputValue() + ' One more word.'); await more.waitFor();
    leave = false; asked.length = 0; await api('/auth/logout-all', { method: 'POST', token: prov });
    await page.evaluate(() => window.dispatchEvent(new Event('focus'))); if (isNew) await page.fill('#f-plan_text', 'typed after the session ended'); else await page.locator('label:has-text("Plan") textarea').fill('typed after the session ended');
    await page.waitForURL('**/?ended=1**');
    check(asked.length === 0 && /not saved yet is gone/.test(await page.innerText('body')) && !/Ada|cataract/.test(await page.innerText('body')), 'a session that ended: the chart leaves the screen without a question, and the sign-in page says that unsaved words are gone');
    leave = true;
    check(!errs.length, 'no page errors ' + errs.join(' | '));
    console.log('PASS visit_words_real');
  } catch (e) { await page.screenshot({ path: `${SHOTS}/visit_words_failure.png`, fullPage: true }).catch(() => {}); throw e; }
  finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
