// Real-stack check of words for the next visit (backend/app/next_time.py, components/encounter/NextTime.tsx), built with NEXT_PUBLIC_ASSISTANT=1:
//  1. typed and behind "Chart": one line, one press; kept on the patient, never in the note; an order for that day and a reminder of today are what they were;
//  2. signed: it stands on the technician's page and on top of the next visit, with day and name, also with the assistant off, on the old screen and on the chart;
//  3. a visit that is cancelled ends nothing; "Again next time", "Done", "Undo", and what is done is gone from the visit after.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=next_time_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { assistant, noteSaved, pressSign } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
// The microphone is Chromium's pretend one; only the speech model is replaced, by a worker that hears nothing until the test says what (window.__auto = false, then __hearAll).
const EARS = () => {
  window.__posts = []; window.__auto = true;
  window.Worker = class {
    constructor() { window.__ears = this; setTimeout(() => this.onmessage?.({ data: { type: 'ready' } }), 50); }
    postMessage(m) { if (!m.audio) return; if (window.__auto) setTimeout(() => window.__hear(m.id, ''), 20); else window.__posts.push(m.id); }
    terminate() {}
  };
  window.__hear = (id, text) => window.__ears.onmessage({ data: { type: 'text', id, text } });
  window.__hearAll = (text) => { const all = [...new Set(window.__posts)]; window.__posts = []; window.__auto = true; all.forEach((id, i) => window.__hear(id, i === all.length - 1 ? text : '')); };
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

(async () => {
  const prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example'), PROV = own('provider@demo.example'), TECH = own('technician@demo.example');
  const P = (await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Nell', last_name: 'Nextly' + crypto.randomBytes(3).toString('hex'), dob: '1950-04-08' } })).patient_id;
  const day = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10), visit = async (on) => (await api('/encounters', { token: prov, body: { patient_id: P, ...(on && { date_of_service: on }) } })).encounter_id;
  const measured = async (e) => { await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body: { iop_od: 17, iop_os: 15 } }); return e; }, one = await measured(await visit(day(-90))), kept = () => psql(`SELECT words FROM next_time_notes WHERE patient_id = '${P}' AND ended_at IS NULL ORDER BY written_at`).split('\n').filter(Boolean);
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] }), errs = [], asked = [];
  const open = async (email) => { const ctx = await browser.newContext({ viewport: { width: 1366, height: 900 }, permissions: ['microphone'], timezoneId: 'UTC' }); await ctx.addInitScript(EARS); const page = await ctx.newPage(); page.setDefaultTimeout(15000);
    page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => { asked.push(d.message()); return d.accept(); });
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/)); return page; };
  const page = await open(PROV), t = (id) => page.getByTestId(id), box = page.locator('#tx'), line = page.locator('li[data-testid=ready]'), text = () => box.inputValue(), flat = (s) => s.replace(/\s+/g, ' ').trim();
  const shot = async (n, p = page) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await p.screenshot({ path: `${SHOTS}/${n}.png` }); } };
  const tell = async (words) => { await t('ask-box').fill(words); await t('ask-box').press('Enter'); await page.waitForTimeout(250); }, until = async (f, n = 40) => { for (let i = 0; i < n && !(await f()); i++) await page.waitForTimeout(150); };
  const say = async (words) => { await page.waitForTimeout(500); await t('dict-toggle').click(); await page.waitForFunction(() => document.querySelector('[data-testid=dictation]').dataset.phase === 'recording'); await page.evaluate(() => { window.__auto = false; }); await page.waitForTimeout(1500); await t('dict-toggle').click();
    await page.waitForFunction(() => window.__posts.length > 0); await page.waitForTimeout(400); await page.evaluate((w) => window.__hearAll(w), words); await page.waitForFunction(() => !/recording|finalizing/.test(document.querySelector('[data-testid=dictation]').dataset.phase)); };
  const go = async (e) => { await page.goto(`${WEB}/visit?id=${e}`); await t('dictation').waitFor(); }, group = (g) => t('next-' + g).locator('li');
  try {
    // ---- 1. said at visit one
    await go(one); await assistant(page, 'screen');
    await tell('Remind me next visit to do gonioscopy.'); await line.waitFor(); check(/^For the next visit: do gonioscopy Keep for the next visit Don\u2019t keep$/.test(flat(await line.innerText())), 'one line, one press: ' + flat(await line.innerText())); await shot('next-line'); check(!kept().length, 'nothing is kept before the press');
    await line.getByTestId('ready-add').dblclick(); await until(async () => kept().length > 0); check(kept().join() === 'do gonioscopy' && await text() === '' && await line.count() === 0, 'kept word for word, and not in the text: ' + kept());
    await group('kept').first().waitFor(); check(/do gonioscopy/.test(await group('kept').innerText()), 'it stands on the visit: "For the next visit"');
    await tell('If the pressure is above 21 next time, add timolol'); await line.getByTestId('ready-add').click(); await until(() => kept().length === 2); check(kept()[1] === 'If the pressure is above 21 next time, add timolol', 'an "if" is kept whole');
    await tell('Note for next time: he hates the chin rest'); await line.getByTestId('ready-away').click(); await page.waitForTimeout(400); check(kept().length === 2 && !await line.count(), '"Don\u2019t keep" keeps nothing');
    await tell('Order an OCT of the nerve next visit, both eyes'); check(/Add to your words/.test(await line.innerText()), 'an order stays an order'); await line.getByTestId('ready-away').click(); await tell('remind me to give her samples'); await t('reminder').waitFor(); check(kept().length === 2, 'a reminder of today stays one'); await t('reminder-done').click();
    // dictated: only behind "Chart", and the plan keeps its own words
    await say('Cornea clear both eyes. Assessment: glaucoma suspect. Plan: observe. Next time check the angle. Return in 7 weeks. Chart, at the next visit, dilate him.'); await line.waitFor(); check(await line.count() === 1 && /dilate him/.test(await line.innerText()) && /Next time check the angle\./.test(await text()), 'dictated behind "Chart": one line; plain dictation stays dictation: ' + await text());
    await line.getByTestId('ready-add').click(); await until(() => kept().length === 3); await page.waitForTimeout(500); check(kept()[2] === 'dilate him' && /At the next visit, dilate him\./.test(await text()), 'kept; the dictated words stay as they are until the note is made: ' + await text());
    await t('structure').click(); await t('note').waitFor(); check(/At the next visit, dilate him\./.test(await text()) && /Next time check the angle\./.test(await text()), 'the note is made from every word that was said: ' + await text()); await t('dx-offer').first().click(); await noteSaved(page);
    // the answer to the press gets lost, though it was stored: "Don\u2019t keep" takes it back there too
    await page.route('**/next-time', async (route) => { await route.fetch(); await route.abort(); }); await tell('Remember he is a poor responder to Avastin'); await line.getByTestId('ready-add').click(); await until(() => kept().length === 4); await until(async () => await line.getByTestId('ready-away').isEnabled(), 200); check(kept().length === 4 && await line.count() === 1, 'no answer: the line stays'); await page.unroute('**/next-time');
    await line.getByTestId('ready-away').click(); await line.waitFor({ state: 'detached' }); check(kept().length === 3 && !await line.count(), '"Don\u2019t keep" afterwards keeps nothing');
    await t('review-sign').click(); await pressSign(page); await t('signed-banner').waitFor(); const note = psql(`SELECT string_agg(content::text, ' ') FROM notes WHERE encounter_id = '${one}'`);
    check(/check the angle/.test(note) && /dilate him/.test(note) && !/gonioscopy|above 21/.test(note), 'signed: the note holds what was dictated, nothing that was only told to the assistant'); check(kept().length === 3, 'and all three are still there'); check(await group('kept').count() === 3 && await t('next-time').locator('button').count() === 0, 'a signed visit shows them and has no buttons for them'); await shot('next-signed');

    // ---- 2. the next visit is cancelled: nothing ends. The one after: the technician first, then the physician
    const gone = await visit(day(-20)); { const n = psql(`SELECT next_id FROM next_time_notes WHERE patient_id = '${P}' AND words = 'dilate him'`); await api(`/next-time/${n}`, { token: tech, body: { do: 'done', encounter_id: gone } }); check(kept().length === 2, 'ticked off at a visit'); await api(`/encounters/${gone}/cancel`, { token: prov, body: { reason: 'Patient did not stay', seen: [] } }); check(kept().length === 3, 'the visit is cancelled: it is still to be done'); }
    const two = await visit(), room = await open(TECH), r = (id) => room.getByTestId(id); await room.goto(`${WEB}/intake?id=${two}`); await r('next-now').waitFor();
    check(await r('next-now').locator('li').count() === 3 && /dilate him [^]*ago/.test(flat(await r('next-now').innerText())), 'the technician sees all three with their day: ' + flat(await r('next-now').innerText())); await shot('next-intake', room);
    await r('next-now').locator('li', { hasText: 'dilate him' }).getByTestId('next-done').dblclick(); await r('next-done').first().waitFor(); await room.waitForTimeout(500); check(kept().length === 2, 'Done, pressed twice, ends one'); 
    await r('next-done').last().getByTestId('next-open').click(); await until(() => kept().length === 3); check(kept().length === 3, 'Undo'); await r('next-now').locator('li', { hasText: 'dilate him' }).getByTestId('next-done').click(); await until(() => kept().length === 2); await room.close();
    await go(two); await group('now').first().waitFor(); check(await t('assistant').getAttribute('data-mode') !== 'off', 'the choice of the assistant stands'); await assistant(page, 'off');
    check(await group('now').count() === 2 && /do gonioscopy/.test(await group('now').first().innerText()) && await page.evaluate(() => { const n = document.querySelector('[data-testid=next-time]'), l = document.querySelector('[data-testid=last-visit]'); return !l || !!(n.compareDocumentPosition(l) & 4); }), 'assistant off: they stand there all the same, above the last visit'); await shot('next-visit');
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); await t('next-time').scrollIntoViewIfNeeded(); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `fits a screen ${w} wide`); await shot('next-' + w); } await page.setViewportSize({ width: 1366, height: 900 });
    await group('now').filter({ hasText: 'above 21' }).getByTestId('next-again').click(); await t('next-later').waitFor(); await group('now').filter({ hasText: 'gonioscopy' }).getByTestId('next-done').click(); await until(() => kept().length === 1); await page.waitForTimeout(300); check(await page.evaluate(() => document.activeElement?.dataset.testid === 'next-time'), 'the cursor stays with the notes'); check(kept()[0].startsWith('If the pressure'), '"Again next time" stays open, "Done" ends the other'); await shot('next-done');
    // the page for the patient has none of it
    await assistant(page, 'screen'); await tell('show the patient the pressure'); await t('for-patient').waitFor(); check(/17/.test(await t('for-patient').innerText()) && !/above 21|gonioscopy|dilate/.test(await t('for-patient').innerText()), 'not on the page for the patient'); await page.keyboard.press('Escape'); await t('for-patient').waitFor({ state: 'detached' });
    // the old visit screen
    await page.goto(`${WEB}/visit?id=${two}&view=classic`); await page.waitForSelector('.card.banner'); await t('next-later').waitFor(); check(/above 21/.test(await t('next-later').innerText()) && await group('done').count() === 2, 'the old visit screen has them too'); await shot('next-old');
    // the chart, and the visit after
    await page.goto(`${WEB}/patient?id=${P}`); await t('next-time').waitFor(); check(/above 21 next time/.test(await t('next-time').innerText()) && !/gonioscopy/.test(await t('next-time').innerText()), 'the chart: what is open'); await shot('next-chart');
    await api(`/encounters/${two}/cancel`, { token: prov, body: { reason: 'Entered twice', seen: [] } });
    check(psql(`SELECT count(*) FROM next_time_notes WHERE patient_id = '${P}' AND ended_at IS NULL`) === '3', 'that visit is cancelled too: what was ticked off there is due again');
    const three = await visit(); await go(three); await group('now').first().waitFor(); check(await group('now').count() === 3, 'and stands on the next one'); for (let n = 3; n; n--) { await group('now').first().getByTestId('next-done').click(); await until(() => kept().length === n - 1); await page.waitForTimeout(200); }
    check(!kept().length && !await group('now').count(), 'all done'); await go(three); await page.waitForTimeout(600); check(!await group('now').count(), 'and after a reload they are gone from the visit');
    check(errs.length === 0, 'no page errors ' + errs.join(' | '));
    console.log('ALL PASSED');
  } catch (e) { await shot('next-failed'); console.log((await page.locator('body').innerText().catch(() => '')).slice(0, 2500)); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
