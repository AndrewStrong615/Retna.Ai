// Real-stack check of saves whose answer gets lost on weak wireless, on the real pages: the page finds out by itself whether it was saved and says so in plain
// words, pressing again never stores anything twice, a changed entry is not put beside the one that did arrive, and the doctor's own autosave is never
// mistaken for another window, while a real change from another window is still shown. Synthetic patients only.
// Run: E2E_REBUILD=1 E2E_SCRIPTS=lost_saves_real.js bash e2e/real_stack.sh        ONLY=tech,desk,...: these parts alone (`parts` below; they run side by side)
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234';
const secrets = {}, lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const psql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
let count = 0;
const check = (ok, msg, more = '') => { if (!ok) throw new Error('FAILED: ' + msg + (more && '\n' + more)); count++; console.log('ok  ' + msg); };
function own(role) {   // a fresh copy of a seeded account with a known TOTP secret
  const email = `lost-${crypto.randomBytes(3).toString('hex')}-${role}@demo.example`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  psql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled, npi)
    SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true, npi FROM users WHERE email = ${lit(role + '@demo.example')}`);
  secrets[email] = secret; return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
const signInApi = async (email) => { const r = await api('/auth/login', { body: { email, password: PASSWORD } }); return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token; };
const CHECKING = 'No answer from the server. Checking whether it was saved', UNKNOWN = /not known yet whether this was saved\. Press again if it is not there: it is never saved twice/;

(async () => {
  const mails = Object.fromEntries(['provider', 'technician', 'frontdesk'].map((r) => [r, own(r)])), token = {};
  for (const r of ['provider', 'frontdesk']) token[r] = await signInApi(mails[r]);
  const last = 'Lost' + crypto.randomBytes(3).toString('hex');
  const person = async (first) => (await api('/patients?confirm_new=true', { token: token.frontdesk, body: { first_name: first, last_name: last, dob: '1950-01-02' } })).patient_id;
  const doctor = psql(`SELECT user_id FROM users WHERE email = ${lit(mails.provider)}`);
  const browser = await chromium.launch();
  const turn = {};      // the server takes the codes of one account in their order only: one sign-in after the other
  const signIn = async (role, mail = mails[role]) => {
    const page = await (await browser.newContext({ viewport: { width: 1366, height: 1000 }, timezoneId: 'UTC' })).newPage(); page.setDefaultTimeout(40000);
    page.on('pageerror', (x) => { throw x; }); await page.goto(WEB + '/');
    const before = turn[mail]; let done; turn[mail] = new Promise((f) => { done = f; }); await before;
    await page.fill('input[autocomplete=username]', mail); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => u.pathname !== '/'); done();
    page.token = await page.evaluate(() => sessionStorage.getItem('token')); page.asked = []; page.on('dialog', (d) => { page.asked.push(d.message()); return d.accept('typed on the wrong chart'); });
    // what happens to a save on its way. arrived: the server has it, only the answer is lost. never: it does not get there. silent: it arrives, and nothing ever comes back (the browser waits)
    const how = { arrived: async (r) => { await r.fetch(); await r.abort('connectionfailed'); }, never: (r) => r.abort('connectionfailed'), silent: async (r) => { await r.fetch(); },
      late: async (r) => { await sleep(9500); await r.fetch().catch(() => {}); } };      // late: on its way for a long time, and then it does arrive
    let rule = null; const seen = [];
    await page.route('**/api/**', async (r) => {
      const q = r.request(), what = `${q.method()} ${new URL(q.url()).pathname.slice(4)}`;
      if (!rule || !rule.re.test(what)) return r.fallback();
      seen.push(q.headers()['x-aetheris-save'] ?? q.postDataJSON()?.request_id); return rule.times-- > 0 ? how[rule.kind](r) : r.fallback();
    });
    page.lose = (re, kind, times = 99) => { rule = { re, kind, times }; seen.length = 0; }; page.found = () => { rule = null; }; page.sent = seen;
    page.says = async () => (await page.innerText('body')).replace(/\s+/g, ' ');
    page.plain = async (msg) => check(!/Failed to fetch|NetworkError|AbortError|Internal Server|undefined/.test(await page.says()), msg);
    return page;
  };

  const parts = {
    async tech() {
      const pid = await person('Tina'), visit = (await api('/encounters', { token: token.provider, body: { patient_id: pid } })).encounter_id, page = await signIn('technician');
      await page.goto(`${WEB}/intake?id=${visit}`); await page.getByRole('heading', { name: 'Allergies', exact: true }).waitFor();
      const n = (table, where = 'true') => Number(psql(`SELECT count(*) FROM ${table} WHERE patient_id = '${pid}' AND ${where}`));
      const box = (title) => page.locator('.lists section').filter({ has: page.getByRole('heading', { name: title, exact: true }) }), note = page.getByTestId('save-notice');
      const fill = async (title, first, a) => { const s = box(title); if (await s.getByRole('button', { name: 'Add', exact: true }).count()) await s.getByRole('button', { name: 'Add', exact: true }).click(); await s.getByPlaceholder(first).fill(a); return s; };
      const save = (s) => s.getByRole('button', { name: 'Save', exact: true });

      let s = await fill('Allergies', 'Substance', 'sulfa');
      page.lose(/^POST .*\/allergies$/, 'arrived', 1); await save(s).click();
      await note.filter({ hasText: CHECKING }).waitFor(); check(await box('Medications').getByRole('button', { name: /Checked with the patient|Patient says/ }).isEnabled() && await box('Medications').getByRole('button', { name: 'Add', exact: true }).isDisabled(), 'an allergy whose answer got lost: the page says that it is checking, and the other lists can be used');
      await note.filter({ hasText: 'Saved.' }).waitFor(); await s.locator('.item', { hasText: 'sulfa' }).waitFor();
      check(n('allergies') === 1 && new Set(page.sent).size === 1 && page.sent.length === 2, 'then "Saved.", without a press, and the allergy stands there once');
      await note.waitFor({ state: 'detached' });

      s = await fill('Medications', 'Medication', 'Latanoprost');
      page.lose(/^POST .*\/medications$/, 'arrived'); await save(s).click(); await page.getByText(UNKNOWN).waitFor();
      check(await s.getByPlaceholder('Medication').inputValue() === 'Latanoprost' && page.sent.length === 4, 'no answer at all: it says that nobody knows yet, and what was typed stands there');
      await page.plain('in plain words');
      check(await note.count() === 0, 'and the page no longer says that it is checking');
      page.found(); await save(s).click(); await s.getByPlaceholder('Medication').waitFor({ state: 'detached' });
      check(n('medications') === 1, 'pressed again when the connection is back: the medicine is on the list once');

      s = await fill('Medications', 'Medication', 'Timolol');
      page.lose(/^POST .*\/medications$/, 'arrived'); await save(s).click(); await page.getByText(UNKNOWN).waitFor(); page.found();
      await s.getByPlaceholder('Medication').fill('Timolol 0.5%'); await save(s).click(); await page.getByText(/did arrive after all/).waitFor();
      await s.locator('.item', { hasText: 'Timolol' }).waitFor();
      check(n('medications', "name LIKE 'Timolol%'") === 1 && await s.getByPlaceholder('Medication').inputValue() === 'Timolol 0.5%', 'changed before it was pressed again: the first one did arrive, so the page shows it and saves nothing beside it by itself');
      await save(s).click(); await s.getByPlaceholder('Medication').waitFor({ state: 'detached' }); check(n('medications', "name = 'Timolol 0.5%'") === 1, 'and a second yes saves it');

      s = await fill('Medications', 'Medication', 'Dorzolamde');
      page.lose(/^POST .*\/medications$/, 'never'); await save(s).click(); await page.getByText(UNKNOWN).waitFor(); page.found();
      await s.getByPlaceholder('Medication').fill('Dorzolamide'); await save(s).click(); await s.getByPlaceholder('Medication').waitFor({ state: 'detached' });
      check(n('medications', "name LIKE 'Dorzolam%'") === 1 && n('medications', "name = 'Dorzolamide'") === 1, 'one that never arrived: the corrected one is saved in its place at once');

      s = await fill('Problems / diagnoses', 'Problem', 'Dry eye'); const t0 = Date.now();
      page.lose(/^POST .*\/problems$/, 'silent', 1); await save(s).click(); await s.getByPlaceholder('Problem').waitFor({ state: 'detached' });
      check(n('problems') === 1 && Date.now() - t0 < 15000, `an answer that never comes is not waited for: saved once, known after ${Math.round((Date.now() - t0) / 1000)} s`);

      await page.locator('input[aria-label*="IOP"], input[aria-label*="ressure"]').first().fill('15');
      page.lose(/^(PUT .*\/findings|POST .*\/intake-done)$/, 'arrived', 1); await page.getByRole('button', { name: /Save and send to doctor/ }).click(); await page.waitForURL(/worklist/);
      check(psql(`SELECT intake_done_at IS NOT NULL FROM encounters WHERE encounter_id = '${visit}'`) === 't', '"Save and send to doctor" finds out by itself too');
      await page.context().close();
    },

    async desk() {
      const pid = await person('Desk'), page = await signIn('frontdesk');
      const at = (await api('/appointments', { token: token.frontdesk, body: { patient_id: pid, provider_id: doctor, starts_at: `${new Date().toISOString().slice(0, 10)}T23:30:00Z`, reason: 'pressure check' } })).appointment_id;
      await page.goto(WEB + '/schedule'); const row = page.locator('tr, .appt, li').filter({ hasText: last }).filter({ hasText: 'Desk' }).last();
      page.lose(/^POST .*\/check-in$/, 'arrived'); await row.getByRole('button', { name: /Check in/ }).click(); await page.getByText(UNKNOWN).waitFor(); await page.plain('check-in without an answer: plain words');
      check(psql(`SELECT status FROM appointments WHERE appointment_id = '${at}'`) === 'checked-in', '(it did arrive)');
      await row.getByRole('button', { name: /Check in/ }).waitFor({ state: 'detached' }); check(true, 'and the row shows what the server has, without a reload');
      check(psql(`SELECT count(*) FROM encounters WHERE patient_id = '${pid}'`) === '1', 'one visit');
      page.found();

      await page.goto(WEB + '/patients'); await page.getByRole('button', { name: 'New patient' }).click();
      const label = (t) => page.locator('.picker label').filter({ hasText: t }).locator('input').first();
      await label('First name').fill('Regina'); await label('Last name').fill(last); await label(/birth/i).fill('1944-05-06');
      page.lose(/^POST \/patients$/, 'arrived'); await page.getByRole('button', { name: /^Register/ }).click();
      await page.getByText(UNKNOWN).or(page.getByText('Is it one of these?')).first().waitFor();
      check(await page.getByText(UNKNOWN).count() === 1, 'a registration without an answer: said, and not taken for a double of itself');
      page.found(); await page.getByRole('button', { name: /^Register/ }).click(); await page.waitForURL(/patient\?id=/);
      check(psql(`SELECT count(*) FROM patients WHERE last_name = ${lit(last)} AND first_name = 'Regina'`) === '1', 'registered again: the chart that was made, and no second one');
      await page.context().close();
    },

    async doctor() {
      const page = await signIn('provider'), pid = await person('Walter');
      await page.goto(WEB + '/worklist'); await page.getByRole('button', { name: /Walk-in|Start a visit|Start visit|New visit/i }).first().click();
      await page.getByLabel('Search patients').fill(last); page.lose(/^POST \/encounters$/, 'arrived');
      const start = page.locator('.picker').getByRole('button', { name: /Walter/ }).first(); await start.click(); await page.getByText(UNKNOWN).waitFor(); await page.plain('"Start visit" without an answer: plain words'); page.found();
      check(psql(`SELECT count(*) FROM encounters WHERE patient_id = '${pid}'`) === '1', '(it did arrive)');
      await sleep(1600); await start.click(); await page.waitForURL(/visit\?id=/); check(psql(`SELECT count(*) FROM encounters WHERE patient_id = '${pid}'`) === '1', 'pressed again: that visit opens, no second one');

      const E = psql(`SELECT encounter_id FROM encounters WHERE patient_id = '${pid}'`); if (await visitScreen(page) !== 'workspace') throw new Error('this script needs the new visit screen');
      const t = (x) => page.getByTestId(x), conflict = t('conflict'), said = 'Cornea clear both eyes. Lens 2+ nuclear sclerosis both eyes. Assessment: cataract both eyes. Plan: return in 4 months.';
      await page.fill('#tx', said); await t('structure').click(); await t('review-title').waitFor(); await sleep(2500);
      const cornea = page.locator('#f-cornea_od'), type = async (x) => { await cornea.fill(x); await cornea.blur(); };
      page.lose(/^PUT .*\/physician-draft$/, 'arrived'); const t0 = Date.now();
      for (let k = 0; Date.now() - t0 < 40000; k++) { await type('clear, old scar ' + k); await sleep(5000); if (await conflict.count()) break; }
      check(await conflict.count() === 0 && page.sent.length >= 4, `${page.sent.length} answers to the doctor's own saves lost in 40 s, longer than the look for other windows: no "changed in another window"`, await page.says());
      page.found(); await type('clear, old scar at last'); await page.locator('[data-testid=save-state][data-s=saved]').waitFor();
      const copy = () => psql(`SELECT content->'findings'->>'cornea_od' FROM physician_drafts WHERE encounter_id = '${E}' ORDER BY revision DESC LIMIT 1`);
      for (let i = 0; i < 40 && copy() !== 'clear, old scar at last'; i++) await sleep(250);
      check(copy() === 'clear, old scar at last' && await conflict.count() === 0, 'the connection is back: the last words are on file');

      // the note is made again, and the answer never comes: no other window's note
      page.lose(/^POST .*\/process$/, 'arrived'); await page.fill('#tx', said.replace('cataract both eyes', 'cataract and dry eye both eyes')); await t('structure').click();
      const yes = page.getByRole('button', { name: /Replace|Make it again|Make the note again|Yes/ }); if (await yes.count()) await yes.first().click();
      const versions = () => psql(`SELECT count(*) FROM notes WHERE encounter_id = '${E}'`);
      for (let i = 0; i < 80 && page.sent.length < 4; i++) await sleep(250);
      check(versions() === '2' && new Set(page.sent).size === 1, '(the new note did arrive, once)'); await sleep(1000); page.found();
      const assessment = page.locator('#f-assessment_text'); for (let i = 0; i < 160 && !/ry eye/.test(await assessment.inputValue().catch(() => '')); i++) await sleep(250);
      check(/ry eye/.test(await assessment.inputValue()), 'the page fetches a note whose answer got lost by itself', await page.says());
      await sleep(17000);
      check(await conflict.count() === 0 && versions() === '2', 'and it is no other window\'s note', await page.says());

      // and a real change from another window is still one
      const b = await api(`/encounters/${E}/physician-draft`, { token: token.provider });
      await api(`/encounters/${E}/physician-draft`, { method: 'PUT', token: token.provider, body: { source_draft_version: b.working.source_draft_version, expected_revision: b.working.revision, request_id: crypto.randomUUID(), content: { ...b.working.content, findings: { ...b.working.content.findings, lens_od: 'from the other window' } }, review_decisions: [] } });
      await conflict.waitFor({ timeout: 25000 }); check((await page.says()).includes('from the other window'), 'a real change from another window is still shown, with its words');

      // the same while a save of this window has no answer: the other window saved in between
      const second = (await api('/encounters', { token: token.provider, body: { patient_id: await person('Zoe') } })).encounter_id; await page.goto(`${WEB}/visit?id=${second}`);
      await page.fill('#tx', said); await t('structure').click(); await t('review-title').waitFor(); await page.locator('[data-testid=save-state][data-s=saved]').waitFor();
      page.lose(/^PUT .*\/physician-draft$/, 'never'); await type('mine'); for (let i = 0; i < 40 && !page.sent.length; i++) await sleep(100);
      const c = await api(`/encounters/${second}/physician-draft`, { token: token.provider });
      await api(`/encounters/${second}/physician-draft`, { method: 'PUT', token: token.provider, body: { source_draft_version: c.working.source_draft_version, expected_revision: c.working.revision, request_id: crypto.randomUUID(), content: { ...c.working.content, findings: { ...c.working.content.findings, lens_od: 'theirs' } }, review_decisions: [] } });
      page.found(); await conflict.waitFor({ timeout: 25000 }); check((await page.says()).includes('theirs') && await cornea.inputValue() === 'mine', 'also when this window\'s own save got lost first: nothing of either is overwritten');

      await page.context().close();
    },

    async amendment() {
      const page = await signIn('provider'), said = 'Lens OS 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 4 months.';
      const S = (await api('/encounters', { token: token.provider, body: { patient_id: await person('Amy') } })).encounter_id, n = await api(`/encounters/${S}/process`, { token: token.provider, body: { transcript: said } });
      await api(`/encounters/${S}/sign`, { token: token.provider, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) });
      await page.goto(`${WEB}/visit?id=${S}`); const amend = page.getByLabel('Amendment', { exact: true }); await amend.fill('The cataract is denser in the left eye.');
      page.lose(/^POST .*\/amend$/, 'arrived'); await page.getByRole('button', { name: 'Add amendment' }).click(); await page.getByText(UNKNOWN).waitFor(); page.found();
      check(await amend.inputValue() === 'The cataract is denser in the left eye.', 'an amendment without an answer: the words stay'); await page.getByText('Amendment v').first().waitFor(); check(true, 'and the page shows that it did arrive'); await page.getByRole('button', { name: 'Add amendment' }).click(); for (let i = 0; i < 80 && await amend.inputValue(); i++) await sleep(250);
      check(await amend.inputValue() === '', 'pressed again: saved');
      check(psql(`SELECT count(*) FROM notes WHERE encounter_id = '${S}' AND kind = 'amendment'`) === '1', 'pressed again: it is in the note once');
      await page.context().close();
    },
  };
  const visitOf = async (page, first) => (await api('/encounters', { token: page.token, body: { patient_id: await person(first) } })).encounter_id;
  const said1 = 'Cornea clear both eyes. Assessment: cataract both eyes. Plan: return in 4 months.', said2 = said1.replace('cataract', 'cataract and dry eye');
  const tries = async (page, n) => { for (let i = 0; i < 160 && page.sent.length < n; i++) await sleep(250); await sleep(1200); };
  const make = async (page, text) => { await page.fill('#tx', text); await page.getByTestId('structure').click(); };
  const again = async (page) => { const yes = page.getByRole('button', { name: /Replace|Make it again|Make the note again|Yes/ }); if (await yes.count()) await yes.first().click(); };
  const row = (page, first) => page.locator('tr, .appt, li').filter({ hasText: last }).filter({ hasText: first }).last();
  const book = async (pid, time) => (await api('/appointments', { token: token.frontdesk, body: { patient_id: pid, provider_id: doctor, starts_at: `${new Date().toISOString().slice(0, 10)}T${time}:00Z`, reason: 'pressure check' } })).appointment_id;

  // What the first review of these rules broke, each as it happened there.
  Object.assign(parts, {
    async old() {      // an old number must not swallow a real, later save of the same thing
      const pid = await person('Olga'), visit = (await api('/encounters', { token: token.provider, body: { patient_id: pid } })).encounter_id, page = await signIn('technician', own('technician'));
      await page.goto(`${WEB}/intake?id=${visit}`); const a = page.locator('.lists section').filter({ has: page.getByRole('heading', { name: 'Allergies', exact: true }) }), item = a.locator('.item', { hasText: 'penicillin' });
      const add = async () => { await a.getByRole('button', { name: 'Add', exact: true }).click(); await a.getByPlaceholder('Substance').fill('penicillin'); await a.getByRole('button', { name: 'Save', exact: true }).click(); };
      page.lose(/^POST .*\/allergies$/, 'arrived'); await add(); await page.getByText(UNKNOWN).waitFor(); page.found(); await item.waitFor(); await a.getByRole('button', { name: 'Cancel' }).click();
      await a.getByRole('button', { name: 'Entered by mistake' }).click(); await item.waitFor({ state: 'detached' });
      const n = () => psql(`SELECT count(*) FROM allergies WHERE patient_id = '${pid}' AND removed_at IS NULL`);
      await add(); await page.getByText(/arrived when you saved it the first time/).waitFor();
      check(n() === '0', 'an allergy saved without an answer, taken off, and entered again: the page does not say "saved" for the first one');
      await a.getByRole('button', { name: 'Save', exact: true }).click(); await item.waitFor(); check(n() === '1', 'and one more press puts it on the list');
      // the same when the answer of taking it off is lost, too
      page.lose(/^POST .*\/(allergies|remove)$/, 'arrived'); await a.getByRole('button', { name: 'Add', exact: true }).click(); await a.getByPlaceholder('Substance').fill('latex'); await a.getByRole('button', { name: 'Save', exact: true }).click(); await page.getByText(UNKNOWN).waitFor();
      const latex = a.locator('.item', { hasText: 'latex' }); await latex.waitFor(); page.sent.length = 0; await latex.getByRole('button', { name: 'Entered by mistake' }).click(); await tries(page, 4); page.found();
      await a.getByRole('button', { name: 'Save', exact: true }).click(); await page.getByText(/arrived when you saved it the first time/).waitFor();
      await a.getByRole('button', { name: 'Save', exact: true }).click(); await a.getByPlaceholder('Substance').waitFor({ state: 'detached' }); check(n() === '2', 'taken off without an answer and saved again at once: it is on the list in the end, not silently missing');
      await page.context().close();
    },
    async counter() {      // the same at the front desk, and leaving the page while nobody knows
      const pid = await person('Carl'), at = await book(pid, '23:30'), page = await signIn('frontdesk', own('frontdesk')), st = () => psql(`SELECT status FROM appointments WHERE appointment_id = '${at}'`);
      await page.goto(WEB + '/schedule'); const btn = row(page, 'Carl').getByRole('button', { name: /Check in/ });
      page.lose(/^POST .*\/check-in$/, 'never'); await btn.click(); await page.getByTestId('save-notice').waitFor();
      await page.getByRole('link', { name: 'Patients' }).first().click(); await page.waitForURL(/patients/);
      check(page.asked.length === 1 && /no answer yet/.test(page.asked[0]) && st() === 'scheduled', 'leaving while the page still checks whether a save arrived: it asks first');
      page.found(); await page.goto(WEB + '/schedule');
      page.lose(/^POST .*\/check-in$/, 'arrived'); await btn.click(); await page.getByText(UNKNOWN).waitFor(); page.found(); await btn.waitFor({ state: 'detached' });
      const e = psql(`SELECT encounter_id FROM encounters WHERE patient_id = '${pid}'`);
      await api(`/encounters/${e}/cancel`, { token: token.provider, body: { reason: 'opened for the wrong patient', seen: [] } });
      await page.evaluate(() => { const d = Date.now; Date.now = () => d() + 120000; });      // two minutes later
      await btn.waitFor({ timeout: 60000 }); await btn.click(); await page.getByText(/arrived when you saved it the first time/).waitFor(); check(st() === 'scheduled', 'checked in, taken back, checked in again: not called done because of the first time');
      await btn.click(); await btn.waitFor({ state: 'detached' }); check(st() === 'checked-in', 'and one more press checks in');
      await page.context().close();
    },
    async order() {      // an older save, on its way for a long time, must not put its value over the correction
      const page = await signIn('admin', own('admin')), code = '76514', st = () => psql(`SELECT price FROM clinic_prices WHERE code = '${code}' ORDER BY price_id DESC LIMIT 1`);
      await page.goto(`${WEB}/claims/prices?code=${code}`); const line = page.locator('tr.sel');
      const open = async (c) => { await page.getByRole('button', { name: new RegExp('for ' + c) }).click(); };
      const set = async (v) => { await line.getByLabel('Price ($)').first().fill(v); await line.getByRole('button', { name: /Save/ }).click(); };
      await line.waitFor(); page.lose(/^PUT .*\/prices$/, 'late', 1); await set('6500'); await sleep(800);
      await page.getByLabel('Find a code').fill(''); await open(code); await set('65'); await line.waitFor({ state: 'detached' });
      check(Number(st()) === 65, 'a price typed wrong, its save silent, and corrected: the correction is saved'); await sleep(11000);
      check(Number(st()) === 65, 'and it stands, although the first one arrives long after it');
      // two codes one after the other: two separate things, both are kept
      const both = ['65222', '65855']; page.lose(/^PUT .*\/prices$/, 'late', 1); await open(both[0]); await set('111'); await sleep(500); await open(both[1]); await set('222');
      const prices = () => psql(`SELECT string_agg(code || ' ' || price::numeric::int, ', ' ORDER BY code) FROM clinic_prices WHERE code IN ('${both.join("', '")}')`);
      for (let i = 0; i < 100 && prices() !== '65222 111, 65855 222'; i++) await sleep(250); check(prices() === '65222 111, 65855 222', 'two prices, the first one slow: both are saved', prices());
      await page.context().close();
    },
    async first() {      // the very first note of a visit, its answer lost
      const page = await signIn('provider', own('provider')), E = await visitOf(page, 'Fay'); await page.goto(`${WEB}/visit?id=${E}`);
      page.lose(/^POST .*\/process$/, 'arrived'); await make(page, said1); await tries(page, 4); page.found();
      await page.getByTestId('review-title').waitFor(); check(psql(`SELECT count(*) FROM notes WHERE encounter_id = '${E}'`) === '1', 'the first note of a visit, its answer lost: it stands there without a press');
      const F = await visitOf(page, 'Wanda'); await page.goto(`${WEB}/visit?id=${F}`);
      page.lose(/^POST .*\/process$/, 'never'); await make(page, said1); await page.getByTestId('gen-failed').waitFor(); page.found();
      await api(`/encounters/${F}/process`, { token: page.token, body: { transcript: 'Lens OD 2+ NS. Assessment: cataract OD. Plan: return in 1 year.' } });
      await page.getByText('A note was already made in another window; it is shown here.').waitFor(); check(psql(`SELECT count(*) FROM notes WHERE encounter_id = '${F}'`) === '1' && /cataract OD/.test(await page.locator('#f-assessment_text').inputValue()), 'the first note got lost and another window made one: that one is shown, not replaced');
      await page.context().close();
    },
    async late() {      // the note made again got lost, the physician writes on, and then it arrives after all
      const page = await signIn('provider', own('provider')), E = await visitOf(page, 'Lena'), t = (x) => page.getByTestId(x); await page.goto(`${WEB}/visit?id=${E}`);
      await make(page, said1); await t('review-title').waitFor(); await page.locator('[data-testid=save-state][data-s=saved]').waitFor();
      let req; page.on('request', (r) => { if (/\/process$/.test(r.url()) && r.method() === 'POST') req = r; });
      page.lose(/^POST .*\/process$/, 'never'); await make(page, said2); await again(page); await tries(page, 4);
      const cornea = page.locator('#f-cornea_od'), mine = 'dendrite with corneal edema, seen by me'; await cornea.fill(mine); await cornea.blur();
      const copy = () => psql(`SELECT content->'findings'->>'cornea_od' FROM physician_drafts WHERE encounter_id = '${E}' ORDER BY revision DESC LIMIT 1`);
      for (let i = 0; i < 60 && copy() !== mine; i++) await sleep(250);
      const h = await req.allHeaders(), r = await fetch(req.url(), { method: 'POST', headers: { 'content-type': 'application/json', authorization: h.authorization, 'x-aetheris-save': h['x-aetheris-save'] }, body: req.postData() });
      const made = psql(`SELECT count(*) FROM notes WHERE encounter_id = '${E}' AND kind = 'ai_draft'`); page.found(); await sleep(16000);      // the look for other windows has run once more
      check(r.status === 409 && made === '1' && await cornea.inputValue() === mine && copy() === mine, 'words written after a lost note are not replaced when that note arrives after all: the server makes none from the older note', `on file: ${copy()}\n${await page.says()}`);
      await page.context().close();
    },
  });
  const only = process.env.ONLY?.split(',') ?? Object.keys(parts);
  const done = await Promise.allSettled(only.map((p) => parts[p]()));
  await browser.close();
  const bad = done.flatMap((d, i) => (d.status === 'rejected' ? [`${only[i]}: ${d.reason.message}`] : []));
  if (bad.length) throw new Error(bad.join('\n\n'));
  console.log(`all ${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
