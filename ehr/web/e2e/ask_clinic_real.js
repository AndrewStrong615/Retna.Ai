// Questions about the doctor's own day (lib/assistant/clinic.ts, components/encounter/Clinic.tsx) on the REAL stack, built with NEXT_PUBLIC_ASSISTANT=1:
//  D1  on Today: the ten questions of the audit, each compared with the database; every row opens; N still opens the next patient; the page never gives the cursor to the box
//  D2  in a visit: only the count, no other patient's name before the press; the heading is never the open patient; the patient's own questions are answered from their record as before
//  D3  "next patient" typed leaves by the page's own way (a reminder that is not saved is asked about), and goes to the patient the sidebar calls next
//  D4  the page for the patient: a clinic answer cannot be turned to them, and one asked meanwhile stays behind it
//  D5  the same on the chart; asking about the clinic does not open the patient's record (access log); "search the record instead" does
//  D6  a list that cannot be read: no number at all, and "Try again"; other roles have no box
//  D7  all patients (app/ask_all.py): only the count in a visit, one press for the names, a row opens that chart; written in the access log as a list, not as an opened chart; nothing is read aloud but "on the screen"
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=ask_clinic_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { assistant } = require('./visit');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS;
const PASSWORD = 'demo-password-1234', secrets = {};
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
function person(role, name) {   // a fresh account of the demo clinic with a known second factor
  const email = `day-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit(name)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
const login = async (email) => { const r = await api('/auth/login', { body: { email, password: PASSWORD } }); return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token; };
const dayOf = (days) => new Date(Date.now() + days * 864e5).toISOString().slice(0, 10), N = (text, words) => { const m = new RegExp(`(\\d+) ${words}`).exec(text); return m ? Number(m[1]) : 0; };

(async () => {
  const DOC = person('provider', 'Dana Dayton'), OTHER = person('provider', 'Olaf Other'), TECH = person('technician', 'Tess Tech'), DESK = person('frontdesk', 'Fay Desk'), doc = await login(DOC), olaf = await login(OTHER), tech = await login(TECH), desk = await login(DESK);
  const me = sql(`SELECT user_id FROM users WHERE email = ${lit(DOC)}`), NAMES = [], someone = async (first_name) => { const last_name = 'Dayq' + crypto.randomBytes(9).toString('hex'); NAMES.push(last_name); return (await api('/patients?confirm_new=true', { token: doc, body: { first_name, last_name, dob: `${1930 + crypto.randomInt(50)}-${String(1 + crypto.randomInt(12)).padStart(2, '0')}-${1 + crypto.randomInt(28)}`.replace(/-(\d)$/, '-0$1'), phone: '555-' + crypto.randomInt(1000, 9999) } })).patient_id; };
  const visit = async (P, body, { by = doc, on, done = true } = {}) => { const e = (await api('/encounters', { token: by, body: { patient_id: P, ...(on && { date_of_service: on }) } })).encounter_id; if (body) await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body }); if (body && done) await api(`/encounters/${e}/intake-done`, { method: 'POST', token: tech }); return e; };
  const sign = async (P, values, on, transcript) => { const e = await visit(P, values, { on }), n = await api(`/encounters/${e}/process`, { token: doc, body: { transcript } }); const body = { ...Object.fromEntries(['draft_version', 'findings', 'billing', 'medications', 'follow_up'].map((k) => [k, n[k]])), orders: [] };
    try { await api(`/encounters/${e}/sign`, { token: doc, body }); } catch (x) { const asks = JSON.parse(x.message.slice(x.message.indexOf('{'))).detail.review.items; await api(`/encounters/${e}/sign`, { token: doc, body: { ...body, acknowledgements: asks.map(({ item_id, fingerprint }) => ({ item_id, fingerprint })) } }); } return e; };
  const book = async (P, day, hour, reason) => api('/appointments', { token: desk, body: { patient_id: P, provider_id: me, starts_at: `${day}T${String(hour).padStart(2, '0')}:00:00Z`, reason } });
  // the day: Nora is on the screen; Bert is ready, Cleo urgent, Dirk with the technician, Emma another doctor's; Finn's visit of last week is not signed; Gina missed her injection; Hugo has called
  const [nora, bert, cleo, dirk, emma, finn, gina, hugo, ivan, jane] = [await someone('Nora'), await someone('Bert'), await someone('Cleo'), await someone('Dirk'), await someone('Emma'), await someone('Finn'), await someone('Gina'), await someone('Hugo'), await someone('Ivan'), await someone('Jane')];
  await sign(nora, { iop_od: 17, iop_os: 15 }, dayOf(-60), 'Cornea clear both eyes. Assessment: cataract OD. Plan: observe.');
  const E = await visit(nora, { iop_od: 18, iop_os: 16 }), B = await visit(bert, { iop_od: 14, iop_os: 14, dilation_time: new Date(Date.now() - 12 * 6e4).toISOString() }), C = await visit(cleo, { iop_od: 46, iop_os: 14 }), D = await visit(dirk, null); await visit(emma, { iop_od: 12, iop_os: 12 }, { by: olaf }); await visit(finn, { iop_od: 13, iop_os: 13 }, { on: dayOf(-7) });
  // the words name no injection: it counts because the visit that ordered the return gave one
  await api('/patients/' + gina + '/treatments', { token: doc, body: { name: 'Intravitreal injection', drug: 'aflibercept', eye: 'OD', done_on: dayOf(-90) } }); const G = await sign(gina, { iop_od: 13, iop_os: 13 }, dayOf(-60), 'Macula OD subretinal fluid. Injected faricimab OD today without complication. Assessment: wet AMD OD. Plan: return 4 weeks.');
  check(sql(`SELECT count(*) FROM recalls r JOIN treatments t USING (encounter_id) WHERE r.encounter_id = '${G}' AND r.status = 'due' AND r.due_on < current_date AND t.code = '67028'`) === '1', 'set up: a return after an injection, past due');
  await api(`/patients/${hugo}/calls`, { token: desk, body: { call_id: crypto.randomUUID(), said: 'red eye since last night', phone: null, can_wait: false } });
  await api(`/patients/${gina}/iop-target`, { token: doc, body: { targets: { OD: 10 }, was: {} } });
  await book(ivan, dayOf(1), 15, 'pressure check'); await book(jane, dayOf(1), 16, 'cataract evaluation');
  const isOpen = `e.status IN ('queued','in-progress') AND e.date_of_service = current_date`, count = (q) => Number(sql(`SELECT count(*) FROM ${q}`));
  const browser = await chromium.launch(), errs = [];
  const open = async (email, viewport = { width: 1440, height: 1000 }) => {
    const page = await (await browser.newContext({ viewport, timezoneId: 'UTC', deviceScaleFactor: SHOTS ? 2 : 1 })).newPage(); page.setDefaultTimeout(15000); page.asked = []; page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => { page.asked.push(d.message()); return page.stay ? d.dismiss() : d.accept(); });
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/)); return page;
  };
  const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${name}.png` }); } };
  const until = async (fn, msg) => { for (let i = 0; i < 100; i++) { if (await fn()) { console.log('ok  ' + msg); return; } await new Promise((r) => setTimeout(r, 100)); } throw new Error('FAILED: ' + msg); };
  const others = (text) => NAMES.slice(1).filter((n) => text.includes(n)), page = await open(DOC), sheet = page.getByTestId('clinic-sheet'), rows = page.getByTestId('clinic-row');
  try {
    // D2: in the visit
    await page.goto(`${WEB}/visit?id=${E}`); await page.getByTestId('dictation').waitFor(); await assistant(page, 'screen'); const box = page.getByTestId('ask-box'), text = async () => (await page.getByTestId('ask-drop').innerText()).replace(/\s+/g, ' ');
    const ask = async (q) => { await box.fill(q); await box.press('Enter'); await page.locator('[data-testid=ask-drop]').filter({ hasText: q }).waitFor(); await page.waitForFunction(() => !/Looking for it|Loading…/.test(document.querySelector('[data-testid=ask-drop]').innerText)); };
    const everybody = async () => { const all = page.getByTestId('clinic-all'); if (await all.count()) await all.click(); };      // a database that was used before has more than twelve
    const TEN = ['Who is next?', 'How many patients are left today?', 'Which of my patients are waiting?', 'Which visits have I not signed?', 'Who called today?', 'Is anybody urgent?', 'When is my last patient?', 'What is on my list tomorrow?', 'Which patients missed their injection?', 'Who was the patient with the corneal ulcer last week?'];
    const written = () => sql(`SELECT count(*) FROM audit_logs WHERE action <> 'READ' AND user_id = '${me}'`), before0 = written();
    for (const q of TEN) { await ask(q); const t = await text(); console.log(`    ${q} -> ${(await page.getByTestId('answer').first().innerText())}`); check(await sheet.count() === 1 && (/tomorrow/.test(q) ? /The clinic as of/ : /The clinic, today as of/).test(t) && !others(t).length && !t.includes(NAMES[0]) && !await page.getByTestId('record-sheet').count(), `${q}: about the clinic, nobody is named`); check(!others(await page.locator('.ws').first().innerHTML()).length, 'not in the page behind it either'); }
    await ask('Which of my patients are waiting?'); check(N(await text(), 'patients? are ready for you') === count(`encounters e WHERE ${isOpen} AND provider_id = '${me}' AND intake_done_at IS NOT NULL AND encounter_id <> '${E}'`), 'the count is the database\'s, without the patient on the screen'); await shot(page, 'clinic-visit');
    await page.getByTestId('clinic-names').click(); await everybody(); check(await rows.count() === count(`encounters e WHERE ${isOpen} AND encounter_id <> '${E}'`) && others(await text()).length >= 4, 'one press: who they are'); check(await page.evaluate(() => document.activeElement.dataset.testid === 'clinic-rows'), 'the cursor is on the list, not nowhere'); await page.keyboard.press('j'); await page.waitForTimeout(500); check(page.url().includes(E) && await rows.count() > 0, 'a letter pressed there opens no other patient'); await shot(page, 'clinic-visit-names');
    await ask('Who called today?'); check(!others(await text()).length, 'the next answer hides them again'); await page.getByTestId('clinic-names').click(); await everybody(); check((await text()).includes(NAMES[7]) && /red eye since last night/.test(await text()), 'the call, in its words');
    await ask('Which patients missed their injection?'); await page.getByTestId('clinic-names').click(); await everybody(); check((await text()).includes(NAMES[6]) && N(await text(), 'return visits? after') === count(`recalls r WHERE r.status = 'due' AND EXISTS (SELECT 1 FROM treatments t WHERE t.encounter_id = r.encounter_id AND t.code = '67028' AND t.removed_at IS NULL) AND r.due_on < current_date`), 'the return after an injection that nobody booked'); await shot(page, 'clinic-injections');
    // the names come and the next question is typed before the page has moved the cursor: it stays in the box (a slow machine lost the question here)
    await ask('Who called today?'); check(await page.evaluate(async () => { const at = (id) => document.querySelector(`[data-testid=${id}]`); at('clinic-names').click(); at('ask-box').focus(); await new Promise((r) => setTimeout(r, 300)); return !!at('clinic-rows') && document.activeElement === at('ask-box'); }), 'typing the next question already: the cursor stays there');
    await ask('Who was the patient with the corneal ulcer last week?'); check(/I found no list of the clinic for this/.test(await text()), 'no list has it: said in one line'); await page.getByTestId('clinic-own').click(); await page.getByTestId('record-sheet').waitFor(); check((await page.getByTestId('record-sheet').innerText()).includes(NAMES[0]), '"search the record instead" does that, under the patient\'s name');
    await ask('Which visits have I not signed?'); check(/^Not signed: 1 visit of earlier days\.$/.test(await page.getByTestId('answer').first().innerText()), 'a visit that was only measured is not called a note begun'); await ask('last pressure right eye?'); console.log('    ' + (await text()).slice(0, 200)); check(/17/.test(await text()) && !await sheet.count(), 'a question about the patient is answered from the record'); await ask('Did she call?'); check(await page.getByTestId('record-sheet').count() === 1 && !await sheet.count(), '"did she call" is about her');
    await ask('is there an opening tomorrow?'); check(/Yes, with you|Nothing free with you/.test(await text()) && !others(await text()).length, 'free times: ' + await page.getByTestId('answer').first().innerText());
    check(written() === before0, 'asking writes nothing');

    // D7: all patients, asked beside one open record
    const seen7 = () => sql(`SELECT count(*) FROM audit_logs WHERE action = 'READ' AND user_id = '${me}' AND detail->>'route' = '/ask-all'`), looks7 = seen7();
    await ask('Who is above their target pressure?'); check(/^1 patient of yours\.$/.test(await page.getByTestId('answer').first().innerText()) && !others(await text()).length && !(await text()).includes('target 10'), 'only the count: ' + await page.getByTestId('answer').first().innerText());
    check(/Counted:.*last/i.test(await text()), 'and how it was counted'); await shot(page, 'all-count'); await page.getByTestId('clinic-names').click(); check(await rows.count() === 1 && (await rows.innerText()).includes(NAMES[6]) && /right eye 13.*target 10/i.test(await rows.innerText()), 'one press: who, and the numbers: ' + await rows.innerText()); await shot(page, 'all-names');
    check(Number(seen7()) > Number(looks7), 'the look is in the access log, as a list');
    await ask('Which patients on Humira have no visit ahead?'); check(/^0 patients of yours\.$/.test(await page.getByTestId('answer').first().innerText()) && !await page.getByTestId('clinic-names').count(), 'nobody: ' + await page.getByTestId('answer').first().innerText());
    await ask('Which patients live in Dallas?'); check(/I found no list of the clinic for this/.test(await text()) && !await page.getByTestId('record-sheet').count(), 'no such list: said, and never searched in the open record');
    await page.route('**/ask-all?**', (r) => r.fulfill({ status: 503, body: '{}' })); await box.fill('Who is above their target pressure?'); await box.press('Enter'); await sheet.getByTestId('try-again').waitFor({ timeout: 40000 }); check(!/patients? of yours/.test(await sheet.innerText()), 'the lists cannot be read: no number'); await page.unroute('**/ask-all?**');
    check(written() === before0, 'none of it writes anything');

    // D4: the page for the patient
    await ask('Who is next?'); check(!await page.getByTestId('show-patient').count(), 'no button turns the clinic to the patient'); await ask('show the patient the pressure'); const facing = page.getByTestId('for-patient'); await facing.waitFor(); check(!others(await facing.innerText()).length, 'their own page names nobody'); await shot(page, 'clinic-patient');
    await page.getByTestId('for-patient-back').click().catch(() => page.keyboard.press('Escape')); await facing.waitFor({ state: 'detached' });

    // D3: next patient
    const next = await page.locator('[data-testid=next-patient]').getAttribute('href').catch(() => null); await ask('Who is next?'); check(/is marked urgent/.test(await text()), 'the urgent patient is next'); page.stay = true; await page.route('**/assistant-kept', (r) => (r.request().method() === 'PUT' ? r.abort() : r.continue())); await box.fill('remind me to call her daughter'); await box.press('Enter'); await page.getByTestId('reminder').waitFor();
    // a slow answer never takes the page away from under the next question
    await page.route('**/encounters', async (r) => { if (r.request().method() === 'GET') await new Promise((f) => setTimeout(f, 1500)); await r.continue(); });
    const before3 = page.asked.length; await box.fill('next patient'); await box.press('Enter'); await page.waitForTimeout(200); await box.pressSequentially('why was'); await page.getByTestId('clinic-go').waitFor(); await page.waitForTimeout(500);
    check(page.url().includes(E) && page.asked.length === before3 && await box.inputValue() === 'why was', 'typing went on meanwhile: the page stays, the button is there'); await page.unroute('**/encounters'); await box.fill('');
    await page.route('**/encounters', (r) => (r.request().method() === 'GET' ? r.fulfill({ status: 503, body: '{}' }) : r.continue())); await box.fill('next patient'); await box.press('Enter'); await page.getByTestId('try-again').waitFor({ timeout: 40000 }); await page.unroute('**/encounters');
    await page.getByRole('button', { name: 'Try again' }).click(); await page.getByTestId('clinic-go').waitFor(); await page.waitForTimeout(500); check(page.url().includes(E) && page.asked.length === before3, '"Try again" looks it up and leaves nobody'); await ask('show the list'); check(page.url().includes(E), 'nor does "show the list"');
    await ask('show the next one'); check(page.url().includes(E) && !await page.getByTestId('clinic-go').count(), '"show the next one" may be a scan: it leaves nobody');
    await box.fill('next patient'); await box.press('Enter'); await until(() => page.asked.length > 0, 'typed "next patient" with something unsaved: the page asks first'); check(page.url().includes(E), 'and stays when the doctor says so'); page.stay = false; await page.unroute('**/assistant-kept');
    await until(() => sql(`SELECT count(*) FROM assistant_kept WHERE encounter_id = '${E}' AND words IS NOT NULL`) === '1', 'the reminder is saved now'); await page.getByTestId('clinic-go').click(); await page.waitForURL((u) => u.search.includes(C)); check(!next || next.includes(C), 'the next patient, as in the sidebar');
    await page.getByTestId('dictation').waitFor(); await assistant(page, 'screen'); await page.getByTestId('ask-box').fill('open the schedule'); await page.getByTestId('ask-box').press('Enter'); await page.waitForURL(/schedule/); check(true, '"open the schedule" opens it');

    // D1: Today
    await page.goto(WEB + '/worklist'); const day = page.getByTestId('clinic-box'), line = page.getByTestId('clinic-line'); await day.waitFor(); await page.getByTestId('wl-row').first().waitFor(); check(await page.evaluate(() => document.activeElement === document.body), 'the box does not take the cursor'); await shot(page, 'clinic-today');
    const on = async (q) => { await page.getByTestId('clinic-ask').fill(q); await page.getByTestId('clinic-ask').press('Enter'); await day.filter({ hasText: q }).waitFor(); await line.waitFor(); return (await line.innerText()).replace(/\s+/g, ' '); };
    let t = await on('How many patients are left today?'); check(N(t, 'patients? left') === count(`encounters e WHERE ${isOpen} AND provider_id = '${me}'`) + count(`appointments WHERE provider_id = '${me}' AND status = 'scheduled' AND starts_at::date = current_date`), t); check(others(await day.innerText()).length >= 3, 'on Today, where the names stand anyway, they are shown at once'); await shot(page, 'clinic-today-left');
    t = await on('Which visits have I not signed?'); check(N(t, 'visits? of earlier') === count(`encounters WHERE provider_id = '${me}' AND status IN ('queued','in-progress') AND date_of_service < current_date`) && (await day.innerText()).includes(NAMES[5]), t);
    t = await on('Who is dilated?'); check(/^1 patient of yours has had the dilating drops, the first 1\d min/.test(t) && (await day.innerText()).includes(NAMES[1]), t);
    t = await on('What is on my list tomorrow?'); check(N(t, 'patients?,') === 2 && (await day.innerText()).includes(NAMES[8]), t); t = await on('Is anybody urgent?'); check(N(t, 'patients? (?:is|are) marked') >= 1 && (await day.innerText()).includes(NAMES[2]), t);
    t = await on('last pressure right eye?'); check(/I found no list of the clinic/.test(t) && /open the patient first/.test(await day.innerText()), 'a question about one patient: open the patient first');
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); await on('Which of my patients are waiting?'); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `fits a screen ${w} wide`); await shot(page, `clinic-today-${w}`); } await page.setViewportSize({ width: 1440, height: 1000 });
    await rows.filter({ hasText: NAMES[1] }).click(); await page.waitForURL((u) => u.search.includes(B)); check(true, 'a row opens that visit');
    await page.goto(WEB + '/worklist'); await day.waitFor(); t = await on('Who is above their target pressure?'); check(N(t, 'patient') === 1, t); await shot(page, 'all-today'); await rows.filter({ hasText: NAMES[6] }).click(); await page.waitForURL((u) => u.pathname.startsWith('/patient') && u.search.includes(gina)); check(true, 'a row opens that chart');

    // D6: a list that cannot be read
    await page.goto(WEB + '/worklist'); await day.waitFor(); await page.route('**/recalls?status=due', (r) => r.fulfill({ status: 503, body: '{}' })); await page.getByTestId('clinic-ask').fill('Which patients missed their injection?'); await page.getByTestId('clinic-ask').press('Enter'); await day.getByTestId('try-again').waitFor({ timeout: 40000 });
    check(!await line.count() && !await rows.count(), 'one list is missing: no number at all'); await page.unroute('**/recalls?status=due'); await day.getByRole('button', { name: 'Try again' }).click(); await line.waitFor(); check(/after an injection/.test(await line.innerText()), 'Try again: answered');
    await page.getByTestId('clinic-close').click(); await page.evaluate(() => document.activeElement.blur()); await page.keyboard.press('n'); await page.waitForURL((u) => u.search.includes(C)); check(true, 'N still opens the next patient');

    // D5: on the chart
    await page.goto(`${WEB}/patient?id=${nora}`); const chart = page.getByTestId('ask-chart'); await chart.waitFor(); await page.waitForTimeout(800); const looks = () => sql(`SELECT count(*) FROM audit_logs WHERE action = 'READ' AND user_id = '${me}' AND record_id = '${nora}'`), before = looks();
    await chart.getByTestId('ask-chart-box').fill('Who called today?'); await chart.getByTestId('ask-chart-box').press('Enter'); await chart.getByTestId('clinic-line').waitFor(); let c = await chart.innerText(); check(/calls? waits? for a doctor|call waits/.test(c) && !others(c).length && !c.includes(NAMES[0]), 'the clinic, and nobody named: ' + await chart.getByTestId('clinic-line').innerText());
    check(looks() === before, 'this patient\'s record was not opened for it'); await shot(page, 'clinic-chart'); await chart.getByTestId('clinic-names').click(); check((await chart.innerText()).includes(NAMES[7]), 'one press: who');
    await chart.getByTestId('clinic-own').click(); await chart.getByTestId('ask-chart-answer').waitFor(); check((await chart.getByTestId('ask-chart-answer').innerText()).includes(NAMES[0]) && !await chart.getByTestId('clinic-sheet').count(), 'then the record of this patient, under their name'); check(looks() > before, 'and that look is in the access log');
    await chart.getByTestId('ask-chart-box').fill('Any allergies? Who is next?'); await chart.getByTestId('ask-chart-box').press('Enter'); await chart.getByText('That is a question about the clinic').first().waitFor(); check(true, 'both kinds at once: said, not mixed');

    const techPage = await open(TECH); await techPage.goto(WEB + '/worklist'); await techPage.getByTestId('wl-row').first().waitFor(); check(!await techPage.getByTestId('clinic-box').count(), 'no box for a technician'); const plain = await open(OTHER); await plain.goto(WEB + '/worklist'); await plain.getByTestId('wl-row').first().waitFor(); check(!await plain.getByTestId('clinic-box').count(), 'nor for a doctor who has not turned the assistant on');
    check(!errs.length, 'no error on any page: ' + errs.join(' | ')); console.log('ask_clinic_real: all good');
  } catch (e) { await page.screenshot({ path: '/tmp/ask_clinic_fail.png' }).catch(() => {}); console.log((await page.locator('body').innerText().catch(() => '')).slice(0, 1500)); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
