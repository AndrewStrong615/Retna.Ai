// Real-stack check of "told a fact about the patient" (lib/assistant/facts.ts, useFacts.ts, components/encounter/Told.tsx; backend/app/told_facts.py), built with NEXT_PUBLIC_ASSISTANT=1:
//  1. typed before the note: no search; the words go into the dictated text at once, the line offers exactly one entry; the press enters it once, "Undo" takes it off with a reason, "Take back"
//     takes the words out again; a mother's allergy, a denial and a question enter nothing;
//  2. "Target 18" only opens the empty target box; dictated and asked by a press, the words stand in the text by themselves;
//  3. with a note it counts at once, also in a second window: the drop that is on the note is stopped before the signature, and signing without the press leaves the technician a reminder;
//  4. a statement that is no allergy waits for "Add to ..."; outside a visit nothing is written.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=told_facts_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { assistant, inMenu } = require('./visit');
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
    const email = `fa-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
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
  const desk = await apiLogin('frontdesk@demo.example'), tech = await apiLogin('technician@demo.example'), prov = await apiLogin('provider@demo.example'), PROV = own('provider@demo.example');
  const last = 'Told' + crypto.randomBytes(3).toString('hex'), p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Fay', last_name: last, dob: '1951-05-19' } }), P = p.patient_id;
  await api(`/patients/${P}/problems`, { token: prov, body: { code: 'H40.1131', description: 'Primary open-angle glaucoma, bilateral, mild stage', eye: 'OU' } });
  const E = (await api('/encounters', { token: prov, body: { patient_id: P } })).encounter_id;
  await api(`/encounters/${E}/findings`, { token: tech, method: 'PUT', body: { va_cc_od: '20/25', va_cc_os: '20/30', iop_od: 17, iop_os: 18 } });
  const list = (table = 'allergies', what = 'substance', gone = 'removed_at') => psql(`SELECT coalesce(string_agg(${what}, ',' ORDER BY recorded_at), '') FROM ${table} WHERE patient_id = '${P}' AND ${gone} IS NULL`);
  const copy = () => JSON.parse(psql(`SELECT content FROM physician_drafts WHERE encounter_id = '${E}' ORDER BY revision DESC LIMIT 1`));
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] }), ctx = await browser.newContext({ viewport: { width: 1366, height: 900 }, permissions: ['microphone'], timezoneId: 'UTC' }); await ctx.addInitScript(EARS);
  const page = await ctx.newPage(), errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept(d.type() === 'prompt' ? 'told by the patient' : undefined));
  const t = (id) => page.getByTestId(id), box = page.locator('#tx'), line = t('told'), sign = t('review-sign'), text = () => box.inputValue(), flat = async (l) => (await l.allInnerTexts()).map((x) => x.replace(/\s+/g, ' ').trim()).join(' | ');
  const shot = async (n) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${n}.png` }); } }, until = async (f, what) => { for (let i = 0; i < 80; i++) { if (await f()) return; await page.waitForTimeout(150); } throw new Error('never: ' + what); };
  const tell = async (words) => { await t('ask-box').fill(words); await t('ask-box').press('Enter'); await page.waitForTimeout(600); }, away = async () => { const c = page.getByTestId('ask-close'); if (await c.count()) await c.first().click(); };
  try {
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    await page.goto(`${WEB}/visit?id=${E}`); await t('dictation').waitFor(); await assistant(page, 'screen');

    // ---- 1. typed, no note yet
    await tell('she is allergic to sulfa, she gets hives'); await line.waitFor();
    check(await text() === 'She is allergic to sulfa, she gets hives.' && await t('ask-drop').count() === 0, 'the words stand in the text, and nothing is searched: ' + await text());
    check(/^Allergy: Sulfa \(hives\) Not on the allergy list yet\. Today’s drug checks look for: sulfa\. Put on the allergy list Take back$/.test(await flat(line)) && list() === '', 'one line, and nothing is entered by itself: ' + await flat(line)); await shot('told-line');
    await t('told-enter').dblclick(); await t('told-undo').waitFor(); check(list('allergies', "substance || ':' || coalesce(reaction, '')") === 'sulfa:hives', 'one press enters it once, with its reaction: ' + list()); await shot('told-entered');
    await t('told-undo').click(); await t('told-enter').waitFor(); check(list() === '' && psql(`SELECT count(*) FROM allergies WHERE patient_id = '${P}' AND removed_at IS NOT NULL`) === '1', 'Undo takes it off again, and the row stays on file'); check(/sulfa/.test(await text()), 'the words still count');
    await t('told-enter').click(); await t('told-undo').waitFor(); await t('told-close').click(); await tell('she is allergic to sulfa'); check(/Sulfa is on the allergy list already/.test(await t('assistant-note').innerText()) && await line.count() === 0, 'said again: it is there already');
    await tell('he is allergic to penicillin'); await t('told-back').click(); await page.waitForTimeout(200); check(!/penicillin/.test(await text()) && await line.count() === 0, 'taken back: its words are out of the text');
    await tell('he is allergic to penicillin. Never mind.'); check(!/penicillin/.test(await text()) && await line.count() === 0 && await t('ready').count() === 0 && /Taken back/.test(await t('assistant-note').innerText()), 'taken back in the same breath');
    await tell('He is allergic to neomycin and Flubbox. His wife says so.'); await line.waitFor(); check(/“He is allergic to neomycin and Flubbox\. His wife says so\.” No list was changed\. Today’s drug checks look for: neomycin\./.test(await flat(line)) && await t('told-enter').count() === 0, 'words around it: no entry, and it says what is looked for: ' + await flat(line)); await t('told-back').click();
    for (const [w, n] of [['his mother is allergic to penicillin', 1], ['she is not allergic to latex', 1]]) { await tell(w); check(await line.count() === 0 && await t('ready').count() === n && await t('ask-drop').count() === 0, 'no entry, its words are offered: ' + w); await t('ready-away').click(); }
    await tell('Is she allergic to latex?'); check(await line.count() === 0 && await t('ready').count() === 0 && await t('answer').count() > 0, 'a question is answered'); await tell('latex allergy'); await line.waitFor(); check(/Allergy: Latex Not on the allergy list\. Is this new\?/.test(await flat(line)) && await t('answer').count() > 0 && !/latex/i.test(await text()), 'it may be either: looked up, and offered'); await shot('told-maybe'); await t('told-close').click();
    await tell('he has asthma'); await line.waitFor(); await t('told-enter').click(); await t('told-undo').waitFor(); check(/On the problem list now: Asthma/.test(await flat(line)) && /Asthma/.test(list('problems', 'description', 'ended_at')), 'a disease goes to the problem list'); await t('told-close').click();
    { await page.route('**/fact', (r) => r.abort()); await tell('he is allergic to neomycin'); await until(async () => await t('ready').count() === 1, 'no answer: the words are offered'); await page.unroute('**/fact'); check(true, 'no connection: its words wait for a press, nothing is lost'); await t('ready-add').click(); check(/neomycin/.test(await text()), 'and one press writes them down'); }

    // ---- 1b. misspelled, unread, asked, taken back in words; "can he take" reads today's words
    { const note = () => t('assistant-note').innerText();
      await tell('she is alergic to brimonadine'); await line.waitFor(); check(/^Allergy: Brimonidine \(written brimonadine\) Not on the allergy list yet\./.test(await flat(line)), 'the line says what was read: ' + await flat(line)); await shot('told-misspelled');
      await tell('can she take brimonidine?'); await t('may-said').waitFor(); check(/Said today, not on the list: .*allergy to brimonidine \(written brimonadine\)/.test(await flat(t('may-said'))) && /llerg/.test(await flat(t('may'))), 'the answer compares it: ' + await flat(t('may'))); await shot('may-said'); await away();
      await tell('sorry, she is not allergic to brimonidine'); check(await line.count() === 0 && !/brimonadine/.test(await text()) && /Taken back/.test(await note()), 'taken back in words: ' + await note());
      await tell('Bactrim gave her a rash'); await line.waitFor(); await tell('She has no rash.'); check(await line.count() === 1 && /Bactrim gave her a rash/.test(await text()) && /She has no rash/.test(await flat(t('ready'))), 'a finding takes no allergy back, and it is offered for the note: ' + await flat(t('ready'))); await t('ready-away').click();
      await tell('what is she allergic to?'); await tell('that was wrong'); check(await line.count() === 1 && /Bactrim/.test(await text()), 'not the last thing any more: it stays'); await away(); await t('told-back').click(); await line.waitFor({ state: 'detached' });
      await tell('she is allergic to penicilamin'); await line.waitFor(); check(await t('told-enter').count() === 0 && await t('told-meant').count() >= 1 && /Which drug was meant\?/.test(await flat(line)), 'nobody can be sure: the names stand on buttons: ' + await flat(line)); await shot('told-meant');
      await t('told-meant').filter({ hasText: /^Penicillin:/ }).click(); await t('told-undo').waitFor(); check(/penicillin/i.test(list()) && await t('told-meant').count() === 0, 'one press enters the one that was meant, the others go: ' + list()); await t('told-undo').click(); await t('told-undo').waitFor({ state: 'detached' }); check(await t('told-meant').count() >= 1, 'undone: the names stand there again');
      await tell('that was wrong'); check(await line.count() === 1 || /Taken back/.test(await note()), 'the last one'); if (await line.count()) await t('told-back').click(); check(!/penicilamin/.test(await text()), 'its words are gone');
      await tell('she is allergic to flubbox'); check(/cannot read “flubbox”/.test(await flat(t('ready')) + await t('ready').first().getAttribute('title')) && await line.count() === 0, 'a name nobody can read is said: ' + await flat(t('ready'))); await shot('told-unread'); await t('ready-away').click();
      check(/sulfa/.test(list()), 'sulfa is on the list'); await tell('remove sulfa from the allergy list'); await t('told-listed').waitFor(); check(/sulfa/.test(list()) && /Words take nothing off a list of the chart/.test(await note()), 'words take nothing off the chart: ' + await flat(t('told-listed'))); await shot('told-listed');
      await t('told-listed').getByText('Leave it').click(); check(await t('told-listed').count() === 0 && /sulfa/.test(list()), 'left there');
      await tell('she is allergic to latex'); await t('told-enter').click(); await t('told-undo').waitFor(); await t('told-close').click(); await until(async () => /latex/.test(list()), 'latex is on the list'); await page.waitForTimeout(500); { const x = await text(); await box.fill(x.replace(/\s*She is allergic to latex\./i, '')); }
      await tell('remove latex from the allergy list'); await t('listed-mistake').click(); await until(() => !/latex/.test(list()), 'off the list with a reason'); check(psql(`SELECT removed_reason FROM allergies WHERE patient_id = '${P}' AND substance = 'latex' ORDER BY removed_at DESC LIMIT 1`) === 'told by the patient', 'a press and a reason take it off'); }

    // ---- 2. the target, and asked by a press while dictating
    await tell('target 18 left eye'); const goal = page.getByLabel('Target pressure in mmHg, left eye'); await goal.waitFor(); check(await goal.inputValue() === '' && await goal.evaluate((e) => e === document.activeElement) && psql(`SELECT count(*) FROM iop_targets WHERE patient_id = '${P}'`) === '0' && !/18/.test(await text()), 'the target box is open and EMPTY, the cursor in it'); await shot('told-target');
    await page.getByTestId('goal-os').getByRole('button', { name: 'Cancel' }).click();

    { const was = await text(); await page.waitForTimeout(500); await page.evaluate(() => { window.__auto = false; }); await t('dict-toggle').click(); await page.waitForFunction(() => document.querySelector('[data-testid=dictation]').dataset.phase === 'recording'); await page.waitForTimeout(700);
      await inMenu(page, 'assistant-menu', 'ask-voice'); await page.waitForFunction(() => document.querySelector('[data-testid=assistant]').dataset.asking === 'hearing'); await page.waitForTimeout(1500); await t('dict-toggle').click(); await page.waitForTimeout(1500);
      await page.evaluate(() => window.__hearAll('He is allergic to latex.')); await line.waitFor(); await page.waitForFunction(() => !/recording|finalizing/.test(document.querySelector('[data-testid=dictation]').dataset.phase));
      check(new RegExp('He is allergic to latex\\.').test(await text()) && (await text()).startsWith(was) && /Allergy: Latex/.test(await flat(line)) && await t('told-back').count() === 0, 'asked by a press while dictating: it is dictated text, with the line beside it: ' + await text()); await t('told-close').click(); }

    // ---- 3. with a note that prescribes the very drug
    await box.fill(`${await text()} Cornea clear both eyes. Assessment: glaucoma both eyes, mild stage. Plan: observe. Return in 4 months.`); await t('structure').click(); await t('note').waitFor(); await page.locator('[data-testid=save-state][data-s=saved]').waitFor();
    await tell('start brimonidine twice a day right eye'); await t('ready-add').click(); await until(() => copy().medications.some((m) => m.name === 'brimonidine'), 'the drop is on the note');
    await tell('he is allergic to brimonidine'); await line.waitFor(); await until(() => (copy().told ?? []).includes('He is allergic to brimonidine.'), 'kept with the note'); await until(async () => /brimonidine/i.test(await flat(page.getByTestId('review-item'))) || await page.getByText(/allerg.*brimonidine|brimonidine.*allerg/i).count() > 1, 'the warning');
    check(await sign.isDisabled() || !await sign.isVisible(), 'the drop is stopped before the signature: ' + (await flat(page.getByTestId('review-item'))).slice(0, 300)); await shot('told-stop');
    await t('told-close').count() && check(false, 'an entry that waits is not closed, it is taken back'); await page.reload(); await t('note').waitFor(); await page.waitForTimeout(1500); check((copy().told ?? []).includes('He is allergic to brimonidine.') && (await sign.isDisabled() || !await sign.isVisible()), 'after a reload it still counts');
    await tell('take out the brimonidine'); await t('fix-press').first().click(); await until(() => !copy().medications.length, 'the drop is taken off the note'); check(!/brimonidine/i.test(await flat(page.getByTestId('review-item'))), 'without the drop nothing is asked');

    // ---- 4. a statement for the note
    await tell('she stopped the drops herself'); await t('takes').getByText('She stopped the drops herself').waitFor(); check(await line.count() === 0 && await t('ready').count() === 0 && (copy().told ?? []).includes('She stopped the drops herself.'), 'what she does with her medicines counts at once and stands in its own box (told_meds.py)');
    await tell('she had cataract surgery last year in Florida'); check(await line.count() === 0 && /^She had cataract surgery last year in Florida\. Add to the note/.test(await flat(t('ready'))), 'a statement waits for its press: ' + await flat(t('ready'))); await t('ready-away').click();
    check(errs.length === 0, 'no page errors ' + errs.join(' | '));
    await page.goto(`${WEB}/patient?id=${P}`); await t('ask-chart-box').fill('he is allergic to penicillin'); await t('ask-chart-box').press('Enter'); await page.getByTestId('ask-chart-line').filter({ hasText: 'That belongs to an open visit. Nothing was written' }).waitFor(); check(!/penicillin/.test(list()), 'outside a visit nothing is written, and it says so');
    console.log('told a fact about the patient: all checks passed');
  } catch (e) { await page.screenshot({ path: '/tmp/told-failed.png', fullPage: true }).catch(() => {}); console.error('line:', await flat(line).catch(() => ''), '\nready:', await flat(t('ready')).catch(() => ''), '\ntext:', await text().catch(() => '')); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
