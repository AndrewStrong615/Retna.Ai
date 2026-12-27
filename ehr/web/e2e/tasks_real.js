// Real-stack check of the Tasks page: a referral from a signed plan is sent and waited for until its report is back, a
// second one gets no report; the physicians are told both times and the chart shows it. Reads PostgreSQL after each step. Run with e2e/real_stack.sh. Synthetic only.
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const fs = require('fs');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234';   // seed.DEMO_PASSWORD (synthetic accounts)
fs.mkdirSync(SHOTS, { recursive: true });
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const sql = (q) => JSON.parse(execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', `SELECT coalesce(json_agg(t), '[]') FROM (${q}) t`], { encoding: 'utf8' }));
async function api(path, token, body) {
  const r = await fetch(WEB + '/api' + path, { method: body ? 'POST' : 'GET', headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const t = await r.text();
  if (!r.ok) throw new Error(`${path} -> ${r.status} ${t}`);
  return JSON.parse(t);
}
async function login(email) {   // secret read from the test database: another script may have enrolled the account
  const r = await api('/auth/login', null, { email, password: PASSWORD });
  if (!r.mfa_enrolled) await api('/auth/mfa/enroll', r.pending_token, {});
  const { mfa_secret } = sql(`SELECT mfa_secret FROM users WHERE email = '${email}'`)[0];
  const verify = async () => (await api('/auth/mfa/verify', r.pending_token, { code: await freshCode(mfa_secret) })).access_token;
  return [await verify().catch(verify), mfa_secret];   // the script before may have used this 30-second code: then the next one
}

(async () => {
  const [prov, provSecret] = await login('provider@demo.example');
  const [desk, secret] = await login('frontdesk@demo.example');
  // a technician of its own: auth_real.js runs next and needs the demo technician never signed in
  const TECH = `tasks-${crypto.randomBytes(3).toString('hex')}@demo.example`;
  execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, password_hash, role, full_name)
    SELECT clinic_id, '${TECH}', password_hash, role, 'Tasks E2E' FROM users WHERE email = 'technician@demo.example'`]);
  const [, techSecret] = await login(TECH);
  const last = 'Referral' + crypto.randomBytes(3).toString('hex');
  const p = await api('/patients?confirm_new=true', desk, { first_name: 'Test', last_name: last, dob: '1955-03-04', phone: '214-555-0143', insurance_payer_id: 'DEMO1', insurance_member_id: 'M1' });
  const e = await api('/encounters', prov, { patient_id: p.patient_id });
  const n = await api(`/encounters/${e.encounter_id}/process`, prov, { transcript: 'Lens OS 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 4 weeks. Refer to retina OD. Refer to cornea OD today. Order ESR and CRP today.' });
  await api(`/encounters/${e.encounter_id}/sign`, prov, Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])));
  const state = (what = 'retina') => sql(`SELECT status, due_on, detail, resolution FROM tasks WHERE patient_id = '${p.patient_id}' AND kind = 'referral' AND title ILIKE '%${what}%'`)[0];

  const overdue = async () => (await api('/tasks/overlooked', prov)).filter((t) => t.patient_id === p.patient_id && t.kind !== 'recall').map((t) => t.title);
  check((await overdue()).length === 0, 'what is wanted today is not overdue yet');
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage();
  const errs = [];
  page.on('pageerror', (x) => errs.push(x.message));
  try {
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', 'frontdesk@demo.example');
    await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secret));
    await page.click('button:has-text("Sign in")');
    await page.waitForURL(/schedule/);
    await page.goto(WEB + '/tasks');
    const row = page.locator('.li', { hasText: last }).filter({ hasText: 'retina' });
    const refs = page.locator('.li', { hasText: last }).filter({ hasText: 'Refer to' });
    await refs.nth(1).waitFor();
    const first = await refs.nth(0).innerText();
    check(first.includes('cornea') && first.includes('urgent') && !(await refs.nth(1).innerText()).includes('urgent'), 'the referral wanted today comes first, marked urgent');
    check((await refs.nth(0).boundingBox()).y < (await page.getByTestId('follow-ups').boundingBox()).y, 'and above the follow-ups to book');
    await page.screenshot({ path: `${SHOTS}/tasks_0_urgent.png` });
    await row.getByRole('button', { name: /^Report is back…/ }).click();
    await row.getByRole('button', { name: 'Report is back', exact: true }).click();
    check(state().status === 'open', 'nothing written: the referral is not closed');

    await row.getByRole('button', { name: /^Waiting…/ }).click();
    await row.getByLabel('What are you waiting for?').fill('Faxed to Dr. Lee');
    await page.screenshot({ path: `${SHOTS}/tasks_1_waiting.png` });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: `${SHOTS}/tasks_2_phone.png` });
    check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'fits a phone');
    await page.setViewportSize({ width: 1366, height: 900 });
    await row.getByRole('button', { name: 'Keep waiting' }).click();
    await row.getByText('Faxed to Dr. Lee').waitFor();
    check(state().status === 'open' && state().due_on && state().detail.includes('Faxed to Dr. Lee'), 'sent: still open, with a date to check again');

    check((await api('/patients/' + p.patient_id, prov)).tasks.some((t) => t.detail?.includes('Faxed to Dr. Lee')), "the wait is in the physicians' chart");
    await row.getByRole('button', { name: /^Report is back…/ }).click();
    await row.getByLabel('Who sent the report, and what does it say?').fill('Dr. Lee: no tear');
    const pdf = Buffer.from('%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n');
    await row.getByLabel('The report itself').setInputFiles({ name: 'letter.pdf', mimeType: 'application/pdf', buffer: pdf });
    await row.getByRole('button', { name: /^Report is back…/ }).click();   // again: the chosen file must not be dropped
    await page.screenshot({ path: `${SHOTS}/tasks_2b_report.png` });
    await row.getByRole('button', { name: 'Report is back', exact: true }).click();
    await row.waitFor({ state: 'detached' });
    check(state().status === 'done', 'the report is back: the referral is closed');
    const other = page.locator('.li', { hasText: last }).filter({ hasText: 'cornea' });
    await other.getByRole('button', { name: /^Waiting…/ }).click();
    await other.getByLabel('What are you waiting for?').fill('No slot today');
    await other.getByRole('button', { name: 'Keep waiting' }).click();
    await page.getByText('the physicians have been told').waitFor();
    check((await api('/tasks', prov)).some((t) => t.patient_id === p.patient_id && t.urgent && t.title.startsWith('Still waiting') && t.detail.includes('No slot today')), 'an urgent one on hold reaches the physicians at once');
    await other.getByRole('button', { name: /^No report…/ }).click();
    await other.getByLabel('Why will no report come?').fill('Patient declined');
    await other.getByRole('button', { name: 'Close without a report' }).click();
    await other.waitFor({ state: 'detached' });
    check(state('cornea').status === 'cancelled' && state('cornea').resolution === 'Patient declined', 'closed without a report, with the reason');
    const told = (await api('/tasks', prov)).filter((t) => t.patient_id === p.patient_id);
    check(told.some((t) => t.title.startsWith('No report') && t.detail.includes('Patient declined')), 'the physicians have a task about the missing report');

    // the physician: the filed report is on their list, opens as the PDF that was sent, and leaves the list once it is read
    const doc = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage();
    doc.on('pageerror', (x) => errs.push(x.message));
    await doc.goto(WEB + '/');
    await doc.fill('input[autocomplete=username]', 'provider@demo.example');
    await doc.fill('input[type=password]', PASSWORD);
    await doc.click('button:has-text("Continue")');
    await doc.fill('input[autocomplete=one-time-code]', await freshCode(provSecret));
    await doc.click('button:has-text("Sign in")');
    await doc.waitForFunction(() => location.pathname !== '/');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `UPDATE tasks SET due_on = current_date - 1 WHERE patient_id = '${p.patient_id}' AND status = 'open' AND kind = 'order'; UPDATE recalls SET due_on = current_date - 1 WHERE patient_id = '${p.patient_id}'`]);
    await doc.goto(WEB + '/tasks');
    const silent = doc.getByTestId('overlooked').locator('.li', { hasText: last }).filter({ hasText: 'ESR' });
    await silent.waitFor();
    const unbooked = doc.getByTestId('overlooked').locator('.li', { hasText: last }).filter({ hasText: 'Return visit not booked' });
    check((await unbooked.innerText()).includes('front desk') && (await unbooked.innerText()).includes('214-555-0143'), 'so is the return visit nobody booked, with the phone number');
    check(await doc.getByTestId('overlooked').locator('.li', { hasText: last }).count() === 1, 'one row for the patient, with the order and the return visit on it');
    check((await silent.innerText()).includes('ESR') && (await silent.innerText()).includes('technician') && (await silent.innerText()).includes('urgent'), 'an urgent blood test nobody touched since yesterday is on the physician\'s page, with who has it');
    const item = doc.getByTestId('unread-images').locator('.li', { hasText: last });
    await item.waitFor();
    check((await item.innerText()).includes('Outside report') && (await item.innerText()).includes('Dr. Lee: no tear'), "the report is on the physician's list, with what the front desk wrote");
    await doc.screenshot({ path: `${SHOTS}/tasks_4_provider.png` });
    await item.getByRole('button', { name: /^Read / }).click();
    const [sent] = await Promise.all([doc.context().waitForEvent('response', (r) => r.url().includes('/imaging/content/')), doc.getByRole('button', { name: 'Open the PDF' }).click()]);
    check(sent.status() === 200 && sent.headers()['content-type'] === 'application/pdf', 'and opens as a PDF');
    await doc.screenshot({ path: `${SHOTS}/tasks_5_report.png` });
    await doc.getByLabel('Read', { exact: true }).fill('No tear. Continue as planned.');
    await doc.getByRole('button', { name: 'Save read' }).click();
    await doc.getByText('Read recorded.').waitFor();
    check(!(await api('/imaging/unread', prov)).some((s) => s.patient_id === p.patient_id), 'read: off the list');

    // the technician: a blood test that is back reaches the physician as an urgent task, not only as a closed order
    const tech = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage();
    tech.on('pageerror', (x) => errs.push(x.message));
    await tech.goto(WEB + '/');
    await tech.fill('input[autocomplete=username]', TECH);
    await tech.fill('input[type=password]', PASSWORD);
    await tech.click('button:has-text("Continue")');
    await tech.fill('input[autocomplete=one-time-code]', await freshCode(techSecret));
    await tech.click('button:has-text("Sign in")');
    await tech.waitForFunction(() => location.pathname !== '/');
    // The page and the sidebar both ask for the tasks. When the two answers come in the same moment, the list has not changed: a press right after it is no press on a moved list
    await tech.addInitScript(() => {
      const real = window.fetch, held = [];
      window.fetch = async (url, init) => {
        const res = await real(url, init);
        if (!String(url).endsWith('/api/tasks') || held.done) return res;
        const body = await res.text(), side = !!new Headers(init?.headers).get('X-Aetheris-Background');
        return new Promise((go) => { held.push({ side, go: () => go({ ok: true, status: 200, headers: res.headers, body: { getReader: () => { let n = 0; return { read: async () => (n++ ? { done: true } : { done: false, value: new TextEncoder().encode(body) }) }; } } }) }); if (held.length === 2) { held.done = true; window.bothCame = true; const [own, bar] = held.sort((x, y) => x.side - y.side); own.go(); void (async () => { for (let k = 0; k < 40; k++) await null; bar.go(); })(); } });
      };
    });
    await tech.goto(WEB + '/tasks');
    const lab = tech.locator('.li', { hasText: last }).filter({ hasText: 'ESR' });
    await lab.getByRole('button', { name: /^Done…/ }).click();
    check(await tech.evaluate(() => window.bothCame) && await lab.getByLabel('What was done, and what is the result?').isVisible(), 'the first press on a list that has just come opens the form ' + (await tech.locator('main').innerText()).slice(0, 160).replace(/\n/g, ' | '));
    await lab.getByLabel('What was done, and what is the result?').fill('ESR 80, CRP 40');
    check(await lab.getByRole('checkbox').isChecked(), 'a physician reads the result unless somebody says there is none');
    await tech.screenshot({ path: `${SHOTS}/tasks_6_order.png` });
    await lab.getByRole('button', { name: 'Mark done' }).click();
    await tech.getByText("The result is on the physicians' list to read.").waitFor();
    check((await overdue()).length === 0, 'the technician recorded the result: no longer overdue');
    check((await api('/tasks', prov)).some((t) => t.patient_id === p.patient_id && t.urgent && t.title.startsWith('Read the result') && t.detail.includes('ESR 80, CRP 40')), 'the urgent result is an urgent task for the physicians');

    await page.goto(WEB + '/patient?id=' + p.patient_id);
    await page.getByText('Patient declined').waitFor();
    const chart = await page.locator('main').innerText();
    check(!chart.includes('Problems / diagnoses') && chart.includes('Faxed to Dr. Lee') && chart.includes("Your role does not see this patient's notes, problems, treatments, imaging, claims."), "the front desk's chart opens and says what it leaves out");
    await page.screenshot({ path: `${SHOTS}/tasks_3_chart.png` });
    check(errs.length === 0, 'no page errors ' + errs.join('; '));
    console.log('PASS');
  } catch (x) { await page.screenshot({ path: `${SHOTS}/tasks_fail.png`, fullPage: true }); throw x; } finally { await browser.close(); }
})().catch((x) => { console.error(x); process.exit(1); });
