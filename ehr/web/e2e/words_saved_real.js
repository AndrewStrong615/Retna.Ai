// Real-stack check, on both visit screens (e2e/visit.js): dictated words that are in no note yet survive everything that can happen to a page.
//  1. a crash without any goodbye: opened again, they are in the box, with one line saying from when; leaving asks nothing, they are kept;
//  2. the note made, or the box cleared: nothing is kept any more, nothing comes back;
//  3. words said after the note was made: the same;
//  4. a second window with older words never overwrites newer ones; one button brings them in and loses none of its own;
//  5. words of another window are never signed over;  6. the server is away: the page says so, asks before it is left, and saves later;
//  7. what the database holds cannot be read there;  8. a server that never answers, or refuses once, neither hides the warning nor holds a signature for good;
//  9. words that are in the note already do not come back beside it.
// Synthetic patient only. Run: NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1|0 E2E_REBUILD=1 E2E_SCRIPTS=words_saved_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen, pressSign, inMenu } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `ws-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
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
  const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Wendy', last_name: 'Saved' + crypto.randomBytes(3).toString('hex'), dob: '1956-03-09', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' } });
  const visit = async () => (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id;
  const kept = (e) => api(`/encounters/${e}/spoken-words`, { token: prov }).then((k) => k.words);
  const until = async (fn, what) => { for (let i = 0; i < 60; i++) { if (await fn()) return check(true, what); await new Promise((r) => setTimeout(r, 200)); } check(false, what); };

  const browser = await chromium.launch(), ctx = await browser.newContext({ viewport: { width: 1366, height: 900 } });
  const errs = [], asked = []; let leave = true;
  const window_ = async () => { const x = await ctx.newPage(); x.setDefaultTimeout(15000); x.on('pageerror', (e) => errs.push(e.message)); x.on('dialog', (d) => { asked.push(d.type()); return leave ? d.accept() : d.dismiss(); }); return x; };
  let page = await window_();
  try {
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    const signIn = await page.evaluate(() => ({ ...sessionStorage }));       // another tab of the same person
    let isNew = false;
    const open = async (id, x = page) => { await x.goto(`${WEB}/visit?id=${id}`); isNew = await visitScreen(x) === 'workspace'; await x.waitForLoadState('networkidle'); };
    const tab = async (id) => { const x = await window_(); await x.addInitScript((s) => { if (!sessionStorage.length) Object.assign(sessionStorage, s); }, signIn); await open(id, x); return x; };
    const A = await visit(); await open(A);
    const box = (x = page) => x.locator(isNew ? '#tx' : 'textarea[aria-label="Dictation"]'), make = () => page.locator(isNew ? '[data-testid=structure]' : 'button:has-text("tructure")');
    const line = (x = page) => x.getByTestId('words-back'), other = (x = page) => x.getByTestId('words-other'), more = () => page.locator(isNew ? '[data-testid=requirement][data-fix=dictation]' : '[data-testid=more]');
    const noted = () => page.waitForSelector(isNew ? '[data-testid=note]' : 'text=Draft note');
    const signable = () => page.waitForFunction((n) => { const b = n ? document.querySelector('[data-testid=review-sign]') : [...document.querySelectorAll('button')].find((x) => /Review & Sign/.test(x.textContent)); return b && !b.disabled; }, isNew);
    const sign = async () => { await signable(); await page.locator(isNew ? '[data-testid=review-sign]' : 'button:has-text("Review & Sign")').click(); if (isNew) await pressSign(page); };
    const value = (t, x = page) => x.waitForFunction(([n, t]) => document.querySelector(n ? '#tx' : 'textarea[aria-label="Dictation"]')?.value === t, [isNew, t]);
    const crash = async (id) => { const next = await tab(id); await page.close({ runBeforeUnload: false }); page = next; };

    // ---- 1. a crash in the middle of the exam
    const FIRST = 'Lens OU 1+ NS.\nMacula flat OU.';
    check(await line().count() === 0 && await box().inputValue() === '', 'a new visit: an empty box and no extra line');
    await box().fill(FIRST); await until(async () => await kept(A) === FIRST, 'a few seconds later the words are on the server, nothing was pressed');
    if (isNew) check(await page.getByTestId('unsaved').count() === 0, 'nothing new on the screen');
    check(psql(`SELECT count(*) FROM spoken_words WHERE encounter_id = '${A}' AND position('Macula' in encode(words, 'escape')) = 0 AND words IS NOT NULL`) === '1', 'the database holds them encrypted');
    await crash(A); await value(FIRST);
    check(/^Your words from \d{1,2}:\d\d( [AP]M)?$/.test((await line().innerText()).trim()), `the page crashed and was opened again: the words are in the box, with one line ("${(await line().innerText()).trim()}")`);
    await page.screenshot({ path: `${SHOTS}/words_back_${isNew ? 'new' : 'old'}.png`, fullPage: true });
    asked.length = 0; leave = false; await page.locator('a:visible', { hasText: /^Today$/ }).last().click(); await page.waitForURL('**/worklist**');
    check(asked.length === 0, 'they are kept, so leaving asks nothing'); leave = true;
    await open(A); await value(FIRST); check(true, 'and they are there again');

    // ---- 2. the note holds them
    const WHOLE = FIRST + ' Assessment: cataract OU. Plan: return 1 year.';
    await box().fill(WHOLE); await make().click(); await noted(); await signable();
    await until(() => psql(`SELECT words IS NULL FROM spoken_words WHERE encounter_id = '${A}'`) === 't', 'the note was made: nothing is kept beside it');
    await crash(A); await noted(); check(await line().count() === 0 && await more().count() === 0 && await box().inputValue() === WHOLE, 'opened again: the note and its dictation, no line, no question');

    // ---- 3. words after the note
    const MORE = WHOLE + ' Start timolol OS twice daily.';
    await box().fill(MORE); await until(async () => await kept(A) === MORE, 'words said after the note are kept too');
    await crash(A); await value(MORE); await more().waitFor();
    check(await line().count() === 1 && /timolol/.test(await more().innerText()), 'opened again: they are in the box and still wait for a decision');
    await page.getByTestId('more-out').click(); await until(async () => await kept(A) === '', 'left out: gone from the server as well');

    // ---- 5. words of another window are never signed over
    await signable(); const now = await api(`/encounters/${A}/spoken-words`, { token: prov });
    await api(`/encounters/${A}/spoken-words`, { method: 'PUT', token: prov, body: { words: WHOLE + ' Sorry, the right eye.', draft_version: 1, expected_revision: now.revision } });
    await sign(); await other().waitFor();
    check(psql(`SELECT status FROM encounters WHERE encounter_id = '${A}'`) === 'queued' && /Nothing was signed/.test(await page.innerText('body')), 'another window has words that no note holds: nothing is signed, and the page says why');
    if (isNew) await page.keyboard.press('Escape');
    await other().getByRole('button').click(); await value(WHOLE + ' Sorry, the right eye.'); await more().waitFor();
    check(await other().count() === 0, 'one press brings them into the box');
    await page.getByTestId('more-out').click(); await until(async () => await kept(A) === '', 'left out on purpose'); await sign();
    await until(() => ['signed', 'billed'].includes(psql(`SELECT status FROM encounters WHERE encounter_id = '${A}'`)), 'then the visit is signed');

    // ---- 4. two windows
    const B = await visit(); await open(B); const desk2 = await tab(B);
    await box().fill('Cornea clear OU.'); await until(async () => await kept(B) === 'Cornea clear OU.', 'said at the first window');
    await box(desk2).fill('Vitreous syneresis OD.'); await other(desk2).waitFor();
    check(await kept(B) === 'Cornea clear OU.' && await box(desk2).inputValue() === 'Vitreous syneresis OD.', 'the second window had not seen them: nothing is overwritten on either side');
    await desk2.screenshot({ path: `${SHOTS}/words_other_${isNew ? 'new' : 'old'}.png` });
    await other(desk2).getByRole('button').click(); await until(async () => await kept(B) === 'Cornea clear OU.\nVitreous syneresis OD.', 'one press: both are in the box and kept');
    await box().fill('Cornea clear OU. Iris flat OU.'); await other().waitFor(); check(true, 'now the first window is the one with older words'); await desk2.close();
    await other().getByRole('button').click(); await until(async () => /syneresis OD\.\nIris flat OU\.$/.test(await kept(B)), 'and gets them the same way, each word once');
    await box().fill(''); await until(async () => await kept(B) === '', 'the box cleared: gone from the server'); await crash(B); check(await box().inputValue() === '' && await line().count() === 0, 'and they do not come back');

    // ---- 6. the server is away
    await page.route('**/spoken-words', (r) => r.abort()); await box().fill('Pupils round OU.'); await page.waitForTimeout(2500);
    if (isNew) check(/Not saved on the server/.test(await page.getByTestId('unsaved').innerText()), 'no connection: the page says that the words are not saved');
    asked.length = 0; leave = false; await page.locator('a:visible', { hasText: /^Today$/ }).last().click(); await page.waitForTimeout(400);
    check(asked.length === 1 && page.url().includes(B) && await box().inputValue() === 'Pupils round OU.', 'and asks before it is left'); leave = true;
    await page.unroute('**/spoken-words'); await until(async () => await kept(B) === 'Pupils round OU.', 'the connection is back: they are saved without a press');
    if (isNew) await until(async () => await page.getByTestId('unsaved').count() === 0, 'and the warning is gone');

    // ---- 8. a server that never answers; 9. nothing twice
    const quiet = (r) => {}, words = '**/spoken-words';                        // the request stays open
    const C = await visit(); await open(C); await box().fill(WHOLE); await make().click(); await noted(); await signable();
    const LATE = WHOLE + ' Floaters discussed.'; await box().fill(LATE); await until(async () => await kept(C) === LATE, 'words after the note, kept');
    let once = 0; await page.route(words, (r) => r.request().method() === 'PUT' && !once++ ? r.fulfill({ status: 429, contentType: 'application/json', body: '{"detail":"slow down"}' }) : r.continue());
    await page.getByTestId('more-out').click(); await until(async () => await kept(C) === '' && once === 2, 'left out, refused once ("slow down"), then taken'); await page.unroute(words);
    once = 0; await page.route(words, async (r) => { if (r.request().method() !== 'PUT' || once++) return r.continue(); await r.fetch(); return r.fulfill({ status: 502, contentType: 'text/plain', body: 'bad gateway' }); });
    await box().fill(LATE); await until(async () => await kept(C) === LATE && once === 1, 'said again: saved, but the answer got lost');
    await page.getByTestId('more-out').click(); await until(async () => await kept(C) === '', 'left out all the same: gone from the server'); await page.unroute(words); check(await other().count() === 0, 'and not offered as words of another window');
    await box().fill(LATE); await until(async () => await kept(C) === LATE, 'and said once more');
    await page.route(words, quiet);
    if (isNew) { await box().fill(LATE + ' Dry eye discussed.'); await page.getByTestId('unsaved').waitFor(); check(/last dictated words are not/.test(await page.getByTestId('unsaved').innerText()), 'the server does not answer: the page says that it could not save'); }
    await page.getByTestId('more-out').click(); let t0 = Date.now(); await sign();
    await page.waitForFunction(() => /The words you left out were not off the server yet/.test(document.body.innerText)); check(Date.now() - t0 < 12000, `signing says so after ${Math.round((Date.now() - t0) / 1000)} s and holds nothing`);
    await page.unroute(words, quiet);
    await until(async () => await kept(C) === '', 'it answers again: the words left out are gone'); if (isNew) await page.keyboard.press('Escape'); await sign(); await until(() => ['signed', 'billed'].includes(psql(`SELECT status FROM encounters WHERE encounter_id = '${C}'`)), 'and the visit can be signed');

    const D = await visit(); await open(D); const two = await tab(D);
    await box(two).fill('Vitreous syneresis OD.'); await until(async () => await kept(D) === 'Vitreous syneresis OD.', 'the second window says something');
    await box().fill('Lens OS clear. Assessment: cataract OD. Plan: return 1 year.'); await other().waitFor(); await other().getByRole('button').click();
    await until(async () => /year\.$/.test(await kept(D)), 'the first one brings it in'); await box().fill('Lens OS clear. Assessment: cataract OD. Plan: return 1 year. Vitreous syneresis OD.');
    await page.route('**/process', (r) => r.abort()); await make().click(); await page.waitForTimeout(600); check(await kept(D) === await box().inputValue(), 'the note is asked for: the latest wording is kept first'); await page.unroute('**/process');
    if (isNew) { await page.waitForFunction(() => !document.querySelector('[data-testid=structure]')?.disabled, null, { timeout: 40000 }); if (await make().count()) await make().click(); } else await make().click(); await noted();      // the page may have asked again by itself meanwhile, and the note is there
    await box(two).fill('Vitreous syneresis OD. PVD OD.'); await until(async () => /PVD/.test(await kept(D)), 'the second window has no note yet and says more'); await two.close();
    await crash(D); await more().waitFor(); check(/Vitreous syneresis OD\.\nPVD OD\.$/.test(await box().inputValue()), 'opened again: only what is not in the note stands behind it');
    const three = await tab(D); await box(three).fill(await box(three).inputValue() + ' Drusen OS.'); await until(async () => /Drusen/.test(await kept(D)), 'a third window adds to it');
    await box().fill(await box().inputValue() + ' Iris OK.'); await other().waitFor(); await three.getByTestId('more-out').click(); await until(async () => await kept(D) === '', 'and leaves it all out');
    await other().waitFor({ state: 'detached', timeout: 25000 }); check(true, 'the line about other words goes by itself'); await three.close();

    const E = await visit(); await open(E); const four = await tab(E);
    await box(four).fill('CME OD. Start ketorolac OD.'); await until(async () => /CME/.test(await kept(E)), 'one window hears "CME OD."'); await four.close();
    await api(`/encounters/${E}/process`, { token: prov, body: { transcript: 'Lens clear OU. Assessment: cataract OU. No CME OD.' } }); await crash(E); await more().waitFor();
    check(/No CME OD\.\nCME OD\. Start ketorolac OD\.$/.test(await box().inputValue()), 'beside a note that ends with "No CME OD." nothing of it is dropped');

    // ---- cancelling names them
    await page.close({ runBeforeUnload: false }); page = await tab(B);
    await inMenu(page, 'visit-menu', 'cancel-open'); await page.click('button:has-text("Duplicate visit")'); await page.getByTestId('cancel-confirm').click();
    check(/dictated words/.test(await page.getByTestId('cancel-has').innerText()), 'cancelling the visit names the dictated words before it goes through');
    check(!errs.length, 'no page errors ' + errs.join('; '));
  } catch (e) { await page.screenshot({ path: `${SHOTS}/words_saved_failed.png`, fullPage: true }).catch(() => {}); throw e; } finally { await browser.close(); }
  console.log('ALL PASSED');
})().catch((e) => { console.error(e); process.exit(1); });
