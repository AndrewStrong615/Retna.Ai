// The assistant goes with the doctor (backend/app/assistant_kept.py, ask_chart.py; lib/assistant/useKept.ts, components/encounter/AskChart.tsx), on the REAL stack, built with NEXT_PUBLIC_ASSISTANT=1:
//  G1  reminders and "Seen" are there again after leaving the visit, on another computer too, until "Done"; leaving does not ask because of them; the doctor's own list says "2 reminders"
//  G2  not saved yet (no connection): leaving asks, and it is saved by itself as soon as there is one
//  G3  "Seen" is for the line with its values: another value is news again
//  G4  the same box on the patient's chart, beside a phone call and on a signed visit gives the answers of the visit, with the patient's name; nothing is written
//  G5  beside a call: nothing above the answer moves, the list holds still, each card answers for its own patient; no answer from the server is said, and the question stays
//  G6  the signing window names what is not done; signed, nothing is kept
//  G8  two windows: the same reminder asked again after "Done" elsewhere is a new one; closed elsewhere is said, and leaving names what was never kept; the old visit screen shows them too
//  G7  no box for anybody else: other roles, doctors who have not turned the assistant on
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=assistant_goes_real.js bash e2e/real_stack.sh      (ASKS=<file with one question per line>: these are compared as well)
const { chromium } = require('playwright');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { assistant, noteSaved, pressSign, unfold } = require('./visit');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS;
const PASSWORD = 'demo-password-1234', secrets = {};
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
function person(role, name) {   // a fresh account of the demo clinic with a known second factor
  const email = `go-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit(name)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
const login = async (email) => { const r = await api('/auth/login', { body: { email, password: PASSWORD } }); return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token; };
const ago = (days) => new Date(Date.now() - days * 864e5).toISOString().slice(0, 10);
const ASKS = ['last pressure right eye?', 'last vision?', 'is the pressure up?', 'is her vision worse?', 'how many injections has she had?', 'what drops is she on?', 'allergies?', 'when was her last injection?', 'highest pressure?', 'why was timolol stopped?', 'pressure history', 'catch me up', 'what is still open?', 'how old is she?', 'can she take Diamox?', 'what did we plan last time?', 'show the last visit',
  ...(process.env.ASKS ? fs.readFileSync(process.env.ASKS, 'utf8').split('\n').map((x) => x.trim()).filter(Boolean) : [])];

(async () => {
  const DOC = person('provider', 'Dana Doctor'), OTHER = person('provider', 'Olaf Other'), TECH = person('technician', 'Tess Tech'), DESK = person('frontdesk', 'Fay Desk'), doc = await login(DOC), tech = await login(TECH), desk = await login(DESK);
  const tail = crypto.randomBytes(3).toString('hex'), someone = async (first_name, dob, phone) => (await api('/patients?confirm_new=true', { token: doc, body: { first_name, last_name: 'Goes' + crypto.randomBytes(3).toString('hex'), dob, phone } })).patient_id;
  const visit = async (P, body, on) => { const e = (await api('/encounters', { token: doc, body: { patient_id: P, ...(on && { date_of_service: on }) } })).encounter_id; if (body) await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body }); return e; };
  const signed = async (P, body, on, transcript) => { const e = await visit(P, body, on), n = await api(`/encounters/${e}/process`, { token: doc, body: { transcript } });
    await api(`/encounters/${e}/sign`, { token: doc, body: { ...Object.fromEntries(['draft_version', 'findings', 'billing', 'medications', 'follow_up'].map((k) => [k, n[k]])), orders: [] } }); return e; };
  const A = await someone('Nora', '1951-06-03', '555-0101'), B = await someone('Bert', '1944-02-01', '555-0102');
  const OLD = await signed(A, { iop_od: 26, iop_os: 15, va_cc_od: '20/40' }, ago(200), 'Lens OD 3+ nuclear sclerosis. Assessment: cataract OD. Plan: observe.'); await signed(A, { iop_od: 16, iop_os: 14, va_cc_od: '20/30' }, ago(45), 'Cornea clear both eyes. Assessment: cataract OD. Plan: observe. Return in 6 weeks.');
  await signed(B, { iop_od: 33, iop_os: 32 }, ago(30), 'Cornea clear both eyes. Assessment: cataract OS. Plan: observe.');
  const drug = await api(`/patients/${A}/medications`, { token: tech, body: { name: 'timolol 0.5%', eye: 'OU', sig: 'twice daily' } }); await api(`/medications/${drug.med_id}/stop`, { token: tech, body: { reason: 'burning' } });
  await api(`/patients/${A}/medications`, { token: tech, body: { name: 'latanoprost 0.005%', eye: 'OU', sig: 'at bedtime' } }); await api(`/patients/${A}/allergies`, { token: tech, body: { substance: 'penicillin' } });
  await api(`/patients/${A}/treatments`, { token: doc, body: { name: 'Intravitreal injection', drug: 'aflibercept', eye: 'OS', done_on: ago(60) } });
  const E = await visit(A);
  const browser = await chromium.launch(), errs = [];
  const open = async (email, viewport = { width: 1440, height: 1000 }) => {
    const page = await (await browser.newContext({ viewport, timezoneId: 'UTC', deviceScaleFactor: SHOTS ? 2 : 1 })).newPage(); page.setDefaultTimeout(15000); page.asked = []; page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => { page.asked.push(d.message()); return d.accept(); });
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/)); return page;
  };
  const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${name}.png` }); } };
  const until = async (fn, msg) => { for (let i = 0; i < 100; i++) { if (await fn()) { console.log('ok  ' + msg); return; } await new Promise((r) => setTimeout(r, 100)); } throw new Error('FAILED: ' + msg); };
  const toVisit = async (page, id = E) => { await page.goto(`${WEB}/visit?id=${id}`); await page.getByTestId('dictation').waitFor(); }, left = (page) => page.getByTestId('reminder').evaluateAll((all) => all.map((x) => x.firstChild.textContent)).then((x) => x.join('|'));
  const page = await open(DOC);
  try {
    // G1
    await toVisit(page); await assistant(page, 'screen'); const box = page.getByTestId('ask-box'), ask = async (q) => { await box.fill(q); await box.press('Enter'); await page.locator('[data-testid=answer]').first().waitFor(); };
    await ask('remind me to check the angle again after dilating'); await ask('remind me to call her daughter'); await page.keyboard.press('Escape');
    const facts = page.getByTestId('fact'); await page.locator('#tx').fill('No known drug allergies. Last pressure was 30 right eye.'); await until(async () => (await facts.count()) === 2, 'two lines: the allergy, the last pressure');
    await until(async () => sql(`SELECT count(*) FROM assistant_kept WHERE encounter_id = '${E}'`) === '2', 'both reminders are on the server'); await shot(page, 'goes-visit');
    check(!/angle|daughter/.test(sql(`SELECT coalesce(string_agg(t::text, ' '), '') FROM (SELECT * FROM assistant_kept) t`)) && !/angle again|daughter/.test(sql(`SELECT coalesce(string_agg(t::text, ' '), '') FROM (SELECT * FROM audit_logs) t`)), 'their words can be read neither in the table nor in the access log');
    await facts.filter({ hasText: /pressure/i }).getByTestId('fact-seen').click(); await until(async () => (await facts.count()) === 1, '"Seen" puts one away'); await until(async () => sql(`SELECT count(*) FROM assistant_kept WHERE encounter_id = '${E}' AND kind = 'seen'`) === '1', 'and the server knows');
    await until(async () => (await api(`/encounters/${E}/spoken-words`, { token: doc })).words, 'the dictated words are kept'); await page.locator('a[href*="/worklist"]').first().click(); await page.waitForURL(/worklist/);
    check(!page.asked.length, 'leaving asks nothing'); const row = page.getByTestId('wl-row').filter({ hasText: 'Nora' }).first(); await row.waitFor(); check(/2 reminders/.test(await row.innerText()), 'the list says "2 reminders"'); await shot(page, 'goes-worklist');
    await row.click(); await page.getByTestId('dictation').waitFor(); await until(async () => (await left(page)) === 'check the angle again after dilating|call her daughter', 'back in the visit: both stand there again'); await until(async () => (await facts.count()) === 1 && /allerg/i.test(await facts.innerText()), 'and only the line that was not seen');
    const second = await open(DOC); await toVisit(second); await until(async () => (await left(second)) === 'check the angle again after dilating|call her daughter', 'on another computer too, where the assistant is not even turned on');
    await page.getByTestId('reminder').last().getByTestId('reminder-done').click(); await until(async () => sql(`SELECT count(*) FROM assistant_kept WHERE encounter_id = '${E}' AND words IS NOT NULL`) === '1', '"Done": its words are gone from the server');
    await second.waitForTimeout(5100); await second.evaluate(() => dispatchEvent(new Event('focus'))); await until(async () => (await left(second)) === 'check the angle again after dilating', 'and from the other computer, when the doctor comes back to it');
    const olaf = await open(OTHER); await olaf.goto(WEB + '/worklist'); await olaf.waitForSelector('[data-testid=wl-row]'); check(!/reminder/.test(await olaf.locator('main, body').first().innerText()), 'not on another doctor\'s list');

    // G2
    await page.route('**/assistant-kept', (r) => (r.request().method() === 'PUT' ? r.abort() : r.continue())); await ask('remind me to give her samples'); await page.keyboard.press('Escape'); page.removeAllListeners('dialog'); let asked = ''; page.once('dialog', (d) => { asked = d.message(); d.dismiss(); });
    await page.locator('a[href*="/worklist"]').first().click(); await page.waitForTimeout(600); check(/not saved yet: give her samples\. Leave/.test(asked) && /visit/.test(page.url()), 'not saved: leaving asks, and names it: ' + asked); page.on('dialog', (d) => { page.asked.push(d.message()); return d.accept(); });
    await page.unroute('**/assistant-kept'); await until(async () => sql(`SELECT count(*) FROM assistant_kept WHERE encounter_id = '${E}' AND words IS NOT NULL`) === '2', 'saved by itself once there is a connection');

    // G3
    await page.locator('#tx').fill('No known drug allergies. Last pressure was 34 right eye.'); await until(async () => (await facts.count()) === 2, 'another value: the line is there again'); await page.locator('#tx').fill('No known drug allergies. Last pressure was 30 right eye.'); await until(async () => (await facts.count()) === 1, 'the value that was seen: it is not');

    // G4: the same questions in the visit and on the chart
    const read = async (root) => (await root.innerText()).replace(/\s+/g, ' '), inVisit = {}, onChart = {}, plain = (t) => t.replace(/before this visit/g, 'ago').replace(/Show the patient /, '').replace(' signed visits and today.', ' signed visits.').replace(/Today, not signed yet: [^.]*\.(?: |$)|Today: no [a-z ]*\.(?: |$)/g, '').replace(/Not counted: the unsigned visits? of [^.]*\. ?/, '').replace(/\b(\d+) (seconds?|minutes?) ago/g, 'just now').trim();
    const written = () => sql(`SELECT (SELECT count(*) FROM audit_logs WHERE action <> 'READ') || ' ' || (SELECT count(*) FROM assistant_kept) || ' ' || (SELECT count(*) FROM notes)`);
    await page.locator('#tx').fill('');      // what is being dictated belongs to the visit alone
    for (const q of ASKS) { await ask(q); await page.waitForFunction(() => !/Looking|Loading/.test(document.querySelector('.askdrop').innerText)); await page.waitForTimeout(60); await unfold(page);
      inVisit[q] = [(await page.getByTestId('answer').allInnerTexts()).join(' ').replace(/\s+/g, ' '), await page.getByTestId('record-sheet').count() ? await read(page.getByTestId('record-sheet')) : '']; }
    await page.keyboard.press('Escape'); await page.waitForTimeout(500); await page.goto(`${WEB}/patient?id=${A}`); const chart = page.getByTestId('ask-chart'); await chart.waitFor(); check(await chart.count() === 1 && !await chart.locator('button').count(), 'the chart has the box, and no button beside it'); check(!await page.evaluate(() => document.activeElement.matches('input')), 'and it does not take the cursor when the page opens'); await shot(page, 'goes-chart');
    const askAt = async (at, q) => { await at.getByTestId('ask-chart-box').fill(q); await at.getByTestId('ask-chart-box').press('Enter'); }, answered = async (at, q) => { await askAt(at, q); await at.getByTestId('ask-chart-answer').filter({ hasText: q.slice(0, 200) }).waitFor(); await page.waitForFunction(() => !/Looking|Loading/.test(document.querySelector('[data-testid=ask-chart-answer]')?.innerText ?? 'Looking')); };
    const before = written();
    for (const q of ASKS) { await answered(chart, q); await page.waitForTimeout(60); await unfold(page); onChart[q] = [(await chart.getByTestId('ask-chart-line').allInnerTexts()).join(' ').replace(/\s+/g, ' '), await chart.getByTestId('record-sheet').count() ? await read(chart.getByTestId('record-sheet')) : '']; check(/Goes/.test(await read(chart.getByTestId('ask-chart-answer'))) && await chart.getByTestId('ask-chart-unsigned').count() === 1, `${q}: ${onChart[q][0].slice(0, 90)}`); }
    const here = ASKS.filter((q) => /open visit/.test(onChart[q][0])); check(here.every((q) => /today/i.test(q) && !onChart[q][1]), `asked of the open visit alone, so refused, with no older record left standing below: ${here.join(' ') || 'none of these'}`);
    const other = ASKS.filter((q) => !here.includes(q) && (plain(inVisit[q][0]) !== plain(onChart[q][0]) || plain(inVisit[q][1]) !== plain(onChart[q][1]))); for (const q of other) console.log(`    ${q}\n      visit: ${inVisit[q].join(' ## ').slice(0, 1500)}\n      chart: ${onChart[q].join(' ## ').slice(0, 1500)}`);
    check(!other.length, `${ASKS.length} questions: the chart answers as the visit does`); check(written() === before, 'and nothing was written by asking');
    for (const q of ['is the pressure up?', 'pressure history', 'vision over the years']) { await answered(chart, q); const said = await read(chart); check(/16|20\//.test(said) && !/today/i.test(said), `${q}: no visit is open, so nothing is said about today: ${said.slice(0, 200)}`); }
    await answered(chart, 'last pressure?'); check(/Not in this answer: the visit of .*, which is not signed yet/.test(await read(chart)), 'the open visit of today is named, as it is beside every answer above'); await answered(chart, 'pressure history'); await chart.getByTestId('over-OD').waitFor(); await shot(page, 'goes-chart-answer');
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); await page.waitForTimeout(200); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `fits a screen ${w} wide`); await shot(page, 'goes-chart-' + w); } await page.setViewportSize({ width: 1440, height: 1000 });
    for (const q of ['remind me to call her daughter', 'show the patient the pressure', 'order an OCT of the nerve, both eyes', 'refill latanoprost', 'fax the note to her PCP']) { await answered(chart, q); check(/open visit|opens in their visit/.test(await read(chart)), `${q}: said that it belongs to a visit`); } check(!await page.getByTestId('ready').count() && !await page.getByRole('button', { name: /^Add to/ }).count(), 'an instruction offers nothing to press outside a visit'); check(!await page.locator('.forpatient, [data-testid=for-patient]').count(), 'and no page for the patient opens');
    await answered(chart, 'last pressure right eye?'); await askAt(chart, 'and the left eye?'); await until(async () => /^Left eye: 14/.test(await read(chart.getByTestId('ask-chart-line').first())), '"and the left eye?" belongs to the question before'); await page.keyboard.press('Escape'); await until(async () => !await chart.getByTestId('ask-chart-answer').count(), 'Escape closes it');

    // two questions at once, the cursor after a press, a pressed question without an answer
    await askAt(chart, 'Any allergies? Last pressure right eye?'); await chart.getByTestId('ask-chart-also').waitFor(); check(/penicillin/i.test(await read(chart.getByTestId('ask-chart-also'))) && /16/.test(await chart.getByTestId('ask-chart-line').first().innerText()), 'two questions at once: both answers');
    await chart.getByTestId('ask-chart-box').fill('last pressure left eye?'); await chart.getByTestId('ask-chart-go').click(); await chart.getByTestId('ask-chart-line').filter({ hasText: /^Left eye: 14/ }).waitFor(); await page.keyboard.press('k'); await page.waitForTimeout(400);
    check(await chart.getByTestId('ask-chart-box').inputValue() === 'k' && page.url().includes(A), 'after the press on "Ask" the next letter goes into the box, and is no shortcut'); check(/Nora Goes\w+: Left eye: 14/.test(await chart.getByTestId('ask-chart-said').textContent()), 'a screen reader hears whose answer it is'); await chart.getByTestId('ask-chart-box').fill('');
    await answered(chart, 'when did she stop Timilaw?'); const meant = chart.getByTestId('meant').getByRole('button').first(); await meant.waitFor(); const words = await meant.innerText();
    await page.route('**/patients/*/ask', (r) => r.fulfill({ status: 503, body: '{}' })); await meant.click(); await chart.getByTestId('ask-chart-error').waitFor({ timeout: 40000 }); check(/timolol/.test(await chart.getByTestId('ask-chart-box').inputValue()) && /timolol.*stands in the box/.test(await read(chart.getByTestId('ask-chart-error'))), `"${words}" pressed without a connection: the question stands in the box`); await page.unroute('**/patients/*/ask'); await chart.getByTestId('ask-chart-box').fill('');

    await askAt(chart, 'allergies?'); await chart.getByTestId('ask-chart-box').fill(''); await chart.getByTestId('ask-chart-box').press('Enter'); await until(async () => !/Looking/.test(await read(chart)), 'Enter in the empty box meanwhile: the answer still comes'); await page.keyboard.press('Escape');

    // G5
    for (const [P, said] of [[A, 'my right eye hurts since last night'], [B, 'refill please, the drops are empty']]) await api(`/patients/${P}/calls`, { token: desk, body: { call_id: crypto.randomUUID(), said, phone: null, can_wait: false } });
    await page.goto(WEB + '/tasks'); const card = (name) => page.getByTestId('call').filter({ hasText: name }); await card('Nora').waitFor(); await card('Bert').waitFor(); await shot(page, 'goes-call');
    const nora = card('Nora').getByTestId('ask-chart'), bert = card('Bert').getByTestId('ask-chart'), places = () => card('Nora').locator('.acts button').evaluateAll((all) => all.map((b) => Math.round(b.getBoundingClientRect().top + scrollY)).join()), stood = await places();
    await answered(nora, 'last pressure right eye?'); check(/16/.test(await read(nora)) && /Goes/.test(await read(nora)) && await places() === stood, 'beside the call: the answer, and no button above it has moved'); await shot(page, 'goes-call-answer');
    await askAt(bert, 'last pressure right eye?'); await bert.getByTestId('ask-chart-line').filter({ hasText: /33/ }).waitFor(); check(/Bert/.test(await read(bert.getByTestId('ask-chart-answer'))) && /16/.test(await read(nora.getByTestId('ask-chart-answer'))), 'each card answers for its own patient');
    const C = await someone('Carl', '1950-01-01', '555-0103'); await api(`/patients/${C}/calls`, { token: desk, body: { call_id: crypto.randomUUID(), said: 'sudden loss of vision', phone: null, can_wait: false } });
    await page.evaluate(() => dispatchEvent(new Event('focus'))); await page.getByTestId('new-calls').waitFor(); check(!await card('Carl').count(), 'an answer is open: a new call waits behind "Show"'); await page.keyboard.press('Escape'); await page.getByTestId('new-calls').getByRole('button').click(); await card('Carl').waitFor();
    await page.route('**/patients/*/ask', (r) => r.fulfill({ status: 503, body: '{}' })); await askAt(nora, 'allergies?'); await nora.getByTestId('ask-chart-error').waitFor({ timeout: 40000 }); check(await nora.getByTestId('ask-chart-box').inputValue() === 'allergies?' && !await nora.getByTestId('ask-chart-answer').count() && /stands in the box/.test(await read(nora.getByTestId('ask-chart-error'))), 'no answer from the server is said, the question stays, no old answer stands there');
    await page.unroute('**/patients/*/ask'); await nora.getByTestId('ask-chart-go').click(); await nora.getByTestId('ask-chart-line').filter({ hasText: /penicillin/i }).waitFor(); check(true, 'pressed again: answered'); await page.keyboard.press('Escape');

    // G4 on a signed visit, G6
    await page.goto(`${WEB}/visit?id=${OLD}`); await page.getByTestId('signed-note').waitFor(); const old = page.getByTestId('ask-chart'); await answered(old, 'last pressure right eye?'); check(/16/.test(await read(old)), 'on a signed visit: the newest number of the record, not the one of that day'); await shot(page, 'goes-signed');
    await toVisit(page); await until(async () => (await left(page)) === 'check the angle again after dilating|give her samples', 'the reminders wait in the visit'); check(!await page.getByTestId('ask-chart').count(), 'an open visit has its own box only');
    await page.locator('#tx').fill('Cornea clear both eyes. Lens OD 3+ nuclear sclerosis. Assessment: cataract OD. Plan: observe. Return in 6 months.'); await page.getByTestId('structure').click(); await page.locator('[data-stage=note]').waitFor(); await noteSaved(page).catch(() => {});
    for (let i = 0; i < 8 && await page.getByTestId('review-sign').count() && await page.getByTestId('review-sign').isDisabled(); i++) { const b = page.locator('[data-testid^=review-item] button').filter({ hasText: /confirm|as filed|keep|leave/i }).first(); if (await b.count()) await b.click(); await page.waitForTimeout(400); }
    await page.getByTestId('review-sign').click(); check(/angle again after dilating\s+give her samples/.test(await page.getByTestId('sum-reminders').innerText()), 'the signing window names both'); await pressSign(page); await page.getByTestId('signed-banner').waitFor();
    check(sql(`SELECT count(*) FROM assistant_kept WHERE encounter_id = '${E}' AND words IS NOT NULL`) === '0', 'signed: the server keeps no words of them'); check(!/angle again|samples/.test(JSON.stringify((await api(`/encounters/${E}`, { token: doc })).notes)), 'and they are not in the note');

    // G8
    const X = await visit(B), at = (p) => p.getByTestId('ask-box'), say = async (p, q) => { await at(p).fill(q); await at(p).press('Enter'); await p.locator('[data-testid=answer]').first().waitFor(); await p.waitForTimeout(100); }, rows = () => sql(`SELECT count(*) FILTER (WHERE words IS NOT NULL) || ' of ' || count(*) FROM assistant_kept WHERE encounter_id = '${X}'`);
    await toVisit(page, X); await say(page, 'remind me to call his son'); await until(async () => rows() === '1 of 1', 'kept'); await toVisit(second, X); await assistant(second, 'screen'); await until(async () => (await left(second)) === 'call his son', 'in both windows');
    await page.keyboard.press('Escape'); await page.getByTestId('reminder-done').click(); await until(async () => rows() === '0 of 1', '"Done" in one'); await say(second, 'remind me to call his son'); await until(async () => rows() === '1 of 2', 'asked for again in the other one, which still showed the old one: a new reminder, kept'); check(await left(second) === 'call his son', 'it stands there once');
    await page.keyboard.press('Escape'); await toVisit(page, X); await until(async () => (await left(page)) === 'call his son', 'once in the first window, too');
    await Promise.all([say(page, 'remind me to check the angle'), say(second, 'remind me to check the angle')]); await until(async () => /^3 of /.test(rows()) || /^2 of 4/.test(rows()), 'both windows asked for the same at one moment'); for (const p of [page, second]) { await p.waitForTimeout(5100); await p.evaluate(() => dispatchEvent(new Event('focus'))); await until(async () => (await left(p)) === 'call his son|check the angle', 'it stands there once'); }
    await until(async () => /^2 of/.test(rows()), 'and is kept once'); await page.keyboard.press('Escape'); await page.getByTestId('reminder-done').last().click(); await until(async () => /^1 of/.test(rows()), 'one "Done" ends it');
    await second.goto(`${WEB}/visit?id=${X}&view=classic`); await second.locator('.card.banner').waitFor(); await until(async () => (await left(second)) === 'call his son', 'the old visit screen shows it too'); await second.locator('textarea[aria-label=Dictation]').fill('Cornea clear both eyes. Assessment: cataract OS. Plan: observe. Return in 6 months.'); await second.click('button:has-text("Done: structure")'); await second.locator('.signbar').waitFor(); check(/1 reminder above, it ends when you sign/.test(await second.getByTestId('sign-reminders').innerText()), 'and says so beside its button to sign');
    { const item = crypto.randomUUID(), put = (more) => api(`/encounters/${X}/assistant-kept`, { method: 'PUT', token: doc, body: { kind: 'reminder', item, ...more } }); await put({ text: 'ask about her sister' }); await until(async () => second.getByRole('button', { name: 'Review & Sign' }).isEnabled(), 'the old screen can sign'); await second.getByRole('button', { name: 'Review & Sign' }).click();
      await second.getByText('there is a reminder from another window').waitFor(); check(/ask about her sister/.test(await left(second)) && sql(`SELECT status FROM encounters WHERE encounter_id = '${X}'`) !== 'signed', 'a reminder from another window is shown before it signs'); await put({ done: true }); } await shot(second, 'goes-old-screen');
    await toVisit(page, X); await until(async () => (await left(page)) === 'call his son', 'there again'); await api(`/encounters/${X}/cancel`, { token: doc, body: { reason: 'Duplicate visit', seen: ['a draft note', 'a reminder'] } });
    await say(page, 'remind me to give him samples'); await page.keyboard.press('Escape'); await page.getByTestId('reminders-closed').waitFor(); check(/stands on this page only/.test(await page.getByTestId('asked-before').textContent().catch(() => '') + (await page.getByTestId('answer').allTextContents()).join(' ')) || (await page.getByTestId('ask-box').click(), /stands on this page only/.test(await page.locator('body').textContent())), 'closed in another window: said beside the reminders, and the answer takes its promise back'); page.removeAllListeners('dialog'); let last = ''; page.once('dialog', (d) => { last = d.message(); d.accept(); });
    await page.locator('a[href*="/worklist"]').first().click(); await page.waitForURL(/worklist/); check(/not kept, because this visit is closed: give him samples\. Leave/.test(last), 'and leaving names the one that was never kept: ' + last); page.on('dialog', (d) => { page.asked.push(d.message()); return d.accept(); });

    // G7
    await olaf.goto(`${WEB}/patient?id=${A}`); await olaf.getByTestId('doctor-chart').waitFor(); await olaf.waitForTimeout(500); check(!await olaf.getByTestId('ask-chart').count(), 'a doctor who has not turned the assistant on sees no box');
    for (const who of [TECH, DESK]) { const p = await open(who); await p.goto(`${WEB}/patient?id=${A}`); await p.waitForSelector('h1:has-text("Nora")'); await p.waitForTimeout(500); check(!await p.getByTestId('ask-chart').count(), 'no box for the staff'); await p.context().close(); }
    check(!page.asked.length, 'no page asked anything on the way: ' + page.asked.join('; ')); check(!errs.length, 'no page error ' + errs.join('; ')); console.log('ALL PASSED');
  } catch (e) { await shot(page, 'goes-failed'); console.log((await page.locator('body').innerText().catch(() => '')).slice(0, 2500)); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
