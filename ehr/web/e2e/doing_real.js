// Real-stack check of "say it, and it is ready" (lib/assistant/doing.ts, components/encounter/Ready.tsx), built with NEXT_PUBLIC_ASSISTANT=1:
//  1. a typed instruction is one line; nothing is written before its press, the eye that was not said is asked, a double click is one press, the same thing is not offered twice;
//  2. dictated ("Chart, order a visual field."): the words stand in the text without "Chart", only the eye is asked, and the note does not make itself before that;
//  3. with a note the press files the row that the line shows (backend/app/told.py), and nothing is asked about it; until then it holds the signature, and leaving asks; what the server is
//     not sure of is read like dictated words; what the assistant cannot do is said in one line;
//  4. what was ordered is in the note with its eye, "Chart" is nowhere, and nothing was filed that was not pressed.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=doing_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { assistant } = require('./visit');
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
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), PROV = own('provider@demo.example');
  const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Dora', last_name: 'Doing' + crypto.randomBytes(3).toString('hex'), dob: '1956-03-09' } });
  const E = (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id;
  const notes = () => +psql(`SELECT count(*) FROM notes WHERE encounter_id = '${E}' AND kind = 'ai_draft'`);
  const copy = () => JSON.parse(psql(`SELECT content FROM physician_drafts WHERE encounter_id = '${E}' ORDER BY revision DESC LIMIT 1`));
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] }), ctx = await browser.newContext({ viewport: { width: 1366, height: 900 }, permissions: ['microphone'], timezoneId: 'UTC' }); await ctx.addInitScript(EARS);
  const page = await ctx.newPage(), errs = [], asked = []; let stay = false; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => { asked.push(d.message()); return stay ? d.dismiss() : d.accept(); });
  const t = (id) => page.getByTestId(id), box = page.locator('#tx'), line = t('ready'), sign = t('review-sign'), shot = async (n) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${n}.png` }); } };
  const tell = async (words) => { await t('ask-box').fill(words); await t('ask-box').press('Enter'); await page.waitForTimeout(250); }, text = () => box.inputValue(), lines = async () => (await line.allInnerTexts()).map((x) => x.replace(/\s+/g, ' ').trim());
  const say = async (words) => { await page.waitForTimeout(500); await t('dict-toggle').click(); await page.waitForFunction(() => document.querySelector('[data-testid=dictation]').dataset.phase === 'recording'); await page.evaluate(() => { window.__auto = false; }); await page.waitForTimeout(1500); await t('dict-toggle').click();
    await page.waitForFunction(() => window.__posts.length > 0); await page.waitForTimeout(400); await page.evaluate((w) => window.__hearAll(w), words); await page.waitForFunction(() => !/recording|finalizing/.test(document.querySelector('[data-testid=dictation]').dataset.phase)); };
  try {
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    await page.goto(`${WEB}/visit?id=${E}`); await t('dictation').waitFor(); await assistant(page, 'screen');

    // ---- 1. typed
    await tell('order an OCT of the nerve'); await line.waitFor();
    check(/Order an OCT of the nerve\. Which eye\? Right Left Both Don’t add/.test((await lines())[0]) && await text() === '' && await t('ask-drop').count() === 0, 'one line, the eye is asked, nothing is written, no panel over it: ' + await lines()); await shot('ready-eye');
    await line.getByRole('button', { name: 'both eyes' }).dblclick(); await page.waitForTimeout(300); check(await text() === 'Order an OCT of the nerve, both eyes.' && await line.count() === 0, 'a double click writes it once: ' + await text());
    await tell('Order an OCT of the nerve, both eyes'); check(await line.count() === 0 && /stands in your text already/.test(await t('assistant-note').innerText()), 'the same again is not offered twice');
    await tell('book him in 7 weeks'); await tell('draft a letter to his PCP'); await tell('draft a letter to his PCP'); await tell('start brimonidine twice a day');
    check(JSON.stringify((await lines()).map((x) => x.split(/\.| Add to| Which/)[0])) === JSON.stringify(['Return in 7 weeks', 'Letter to his PCP', 'Start brimonidine twice a day']), 'three lines, each once: ' + (await lines()).join(' | ')); await shot('ready-three');
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); await line.first().scrollIntoViewIfNeeded(); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `fits a screen ${w} wide`); await shot('ready-' + w); } await page.setViewportSize({ width: 1366, height: 900 });
    await line.nth(2).getByTestId('ready-away').click(); await line.first().getByTestId('ready-add').dblclick(); await page.waitForTimeout(600); check(await line.count() === 1, 'pressed twice adds one, not the next line too'); await line.getByTestId('ready-add').click();
    check(await text() === 'Order an OCT of the nerve, both eyes. Return in 7 weeks. Letter to his PCP.' && await line.count() === 0, 'in the text: ' + await text());
    await tell('sign the note'); check(/never signs/.test(await t('answer').innerText()) && await line.count() === 0, 'what it cannot do is said in one line'); await tell('last pressure'); check(await line.count() === 0 && await t('answer').count() > 0, 'a question is still a question');
    check(notes() === 0, 'nothing was filed by all this');

    // a note for work, and the insurer's sheet, also when it is asked as a question (backend/app/papers.py)
    await tell('What does the insurer need for Eylea?'); check(/^Facts for the insurer about Eylea\. Which eye\? /.test((await lines())[0]) && await t('ask-drop').count() === 0, 'the insurer: one line, the eye is asked: ' + await lines()); await line.getByTestId('ready-away').click();
    await tell('she needs a note for work'); check(/^She needs a note for work Add to your words/.test((await lines())[0]), 'a note for work: ' + await lines()); await line.getByTestId('ready-away').click();
    await tell('he needs a letter for the DMV'); check(await line.count() === 0 && /No paper for the DMV/.test(await t('answer').innerText()), 'the DMV is named as not possible');

    // ---- 2. dictated
    await say('Chart, order a visual field. Cornea clear both eyes. Assessment: glaucoma suspect. Plan: observe. Return in 7 weeks.'); await line.waitFor();
    check(/Letter to his PCP\. Order a visual field\. Cornea clear/.test(await text()) && !/chart/i.test(await text()), 'dictated: it stands in the text, without "Chart"'); await page.waitForTimeout(1200);
    check(/^Order a visual field\. Which eye\? Right Left Both No eye$/.test((await lines())[0]) && notes() === 0, 'only its eye is asked, and the note waits for that: ' + await lines()); await shot('ready-dictated');
    await line.getByRole('button', { name: 'left eye' }).click(); await page.waitForTimeout(200); check(/Order a visual field, left eye\. Cornea clear/.test(await text()) && await line.count() === 0, 'the eye goes into its own sentence');
    await t('structure').click(); await t('note').waitFor(); await page.locator('[data-testid=save-state][data-s=saved]').waitFor();
    check(JSON.stringify(copy().orders.map((o) => [o.title, o.eye])) === JSON.stringify([['OCT of the nerve', 'OU'], ['Visual field', 'OS']]), 'both orders, each with its eye: ' + JSON.stringify(copy().orders.map((o) => [o.title, o.eye])));
    check(copy().follow_up && !/Order|Letter to his PCP/.test(await text()) && /Letter to his PCP\./.test(copy().findings.plan_text) && await t('ready').count() === 0, 'what was pressed stands in the note, not in the dictated text: ' + await text());
    const items = async () => (await page.getByTestId('review-item').allInnerTexts()).join(' | '); check(!/OCT|visual field|PCP|7 weeks/i.test(await items()), 'and nothing is asked about it: ' + await items());

    // ---- 3. with a note
    await tell('refer to retina'); await line.waitFor(); check(await sign.isDisabled() || !await sign.isVisible(), 'a line that is not decided holds the signature'); check(notes() === 1 && copy().orders.length === 2 && /Add to the note/.test((await lines())[0]), 'and nothing is filed yet'); await shot('ready-note');
    stay = true; await page.locator('a[href*="/patient"]').first().click(); await page.waitForTimeout(700); stay = false; check(/Not added to the note yet: Refer to retina\./.test(asked.at(-1) ?? '') && await line.count() === 1, 'leaving asks: ' + asked.at(-1));
    const before = await text(), until = async (f) => { for (let i = 0; i < 60 && !f(); i++) await page.waitForTimeout(150); };
    await line.getByTestId('ready-add').dblclick(); await until(() => copy().orders.length > 2); await page.waitForTimeout(800);
    check(copy().orders.length === 3 && copy().orders[2].title === 'Refer to retina' && notes() === 1 && await text() === before && !/retina/i.test(await items()), 'one press, and it is an order of the note: no new draft, no question, nothing in the dictated text');
    await tell('refer to retina'); await line.getByTestId('ready-add').click(); await page.waitForTimeout(900); check(copy().orders.length === 3 && /stands in the note already/.test(await t('assistant-note').innerText()), 'the same again is not filed twice');
    await tell('start brimonidine twice a day'); await line.getByRole('button', { name: 'right eye' }).click(); await until(() => copy().medications.length > 0); check(JSON.stringify(copy().medications.map((m) => [m.name, m.eye, m.sig])) === '[["brimonidine","OD","twice a day"]]' && !/brimonidine/i.test(await items()), 'a drop with its eye: ' + JSON.stringify(copy().medications));
    await tell('order an OCT of the nerve right eye'); await line.getByTestId('ready-add').click(); await until(() => notes() > 1); await page.waitForTimeout(1200); check(notes() === 2, 'something like it stands in the note: read like dictated words, the old way');
    { let n = 0; await page.route('**/told', (r) => (n++, r.abort())); await tell('refer to glaucoma'); await line.getByTestId('ready-add').click(); await page.getByText(/^Not added:/).waitFor({ timeout: 40000 }); check(await line.count() === 1 && n > 1, 'no connection: the line stays, and says so'); await page.unroute('**/told'); await line.getByTestId('ready-add').click(); await until(() => copy().orders.some((o) => /glaucoma/.test(o.title))); check(copy().orders.filter((o) => /glaucoma/.test(o.title)).length === 1, 'pressed again: filed once'); }
    await tell('tell the front desk to call her daughter'); check(/^Task for the front desk: call her daughter/.test((await lines())[0]), 'the line says what is filed: ' + await lines()); await line.getByTestId('ready-add').click(); await until(() => copy().orders.some((o) => /daughter/.test(o.title))); check(copy().orders.at(-1).kind === 'referral' && !/daughter/.test(await items()), 'the front desk: a task, and no question');
    // "refill all drops" (app/same_again.py): the line brings the words, the question shows the exact row, and its press files it
    { const med = (await api(`/patients/${p.patient_id}/medications`, { token: prov, body: { name: 'Latanoprost 0.005%', eye: 'OU', sig: 'at bedtime' } }));
      await tell('refill all drops'); check(/^Refill all drops\. Add to the note/.test((await lines())[0]), 'refill all drops: one line, no eye asked: ' + await lines()); await line.getByTestId('ready-add').click();
      const rows = page.locator('[data-testid=again-rows] li'); await rows.first().waitFor(); check(await rows.count() === 1 && /Latanoprost 0\.005%/.test(await rows.first().innerText()) && !copy().medications.some((m) => m.refill), 'the row of the list is shown, and nothing is filed yet: ' + JSON.stringify(med && await rows.first().innerText()));
      await page.locator('[data-testid=review-item]', { has: page.getByTestId('same-again') }).getByTestId('file-again').click(); await until(() => copy().medications.some((m) => m.refill)); check(await t('same-again').count() === 0, 'one press files it, and the question is gone'); }
    // a computer without a microphone: what is typed still needs one press
    await page.evaluate(() => { navigator.mediaDevices.getUserMedia = async () => { throw new DOMException('no microphone', 'NotFoundError'); }; }); await page.waitForTimeout(500); await t('dict-toggle').click(); await page.getByText(/^Dictation stopped/).waitFor();
    { await tell('refer to cornea'); await line.getByTestId('ready-add').click(); await until(() => /cornea/.test(copy().orders.at(-1).title)); check(copy().orders.at(-1).title === 'Refer to cornea', 'one press also when the microphone failed'); }
    await shot('ready-desk'); check(!/chart/i.test(JSON.stringify(copy().orders) + copy().findings.plan_text), '"Chart" is nowhere in the note'); check(errs.length === 0, 'no page errors ' + errs.join(' | '));
    console.log('say it, and it is ready: all checks passed');
  } catch (e) { await page.screenshot({ path: '/tmp/doing-failed.png', fullPage: true }).catch(() => {}); console.error('lines:', await lines().catch(() => ''), '\ntext:', await text().catch(() => '')); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
