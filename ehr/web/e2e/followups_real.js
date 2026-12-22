// Real-stack check of the front desk's follow-up list (components/FollowUps.tsx, migration 018): one signed plan is
// followed on screen through booking, a missed appointment, "use the one they already have", a cancellation and closing
// with a reason, reading PostgreSQL after each step. Run with e2e/real_stack.sh. Synthetic patient only.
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
  const [prov] = await login('provider@demo.example');
  const [desk, secret] = await login('frontdesk@demo.example');
  const last = 'Followup' + crypto.randomBytes(3).toString('hex');
  const p = await api('/patients?confirm_new=true', desk, { first_name: 'Test', last_name: last, dob: '1955-03-04', phone: '214-555-0142', insurance_payer_id: 'DEMO1', insurance_member_id: 'M1' });
  const e = await api('/encounters', prov, { patient_id: p.patient_id });
  const n = await api(`/encounters/${e.encounter_id}/process`, prov, { transcript: 'Lens OS 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 4 weeks.' });
  await api(`/encounters/${e.encounter_id}/sign`, prov, Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])));
  const state = () => sql(`SELECT r.status, r.closed_reason, (SELECT count(*) FROM appointments a WHERE a.recall_id = r.recall_id) AS appts FROM recalls r WHERE patient_id = '${p.patient_id}'`);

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
    const list = page.getByTestId('follow-ups'), row = list.locator('.qlist').last().locator('.li', { hasText: last });
    await row.waitFor();
    check((await row.innerText()).includes('214-555-0142'), 'the signed plan is on the follow-up list, with the phone number');
    check(await page.locator('.li', { hasText: last }).count() === 1, 'it is listed once');
    const badge = async () => Number(await page.locator('nav a[aria-current=page] em').innerText());
    const n0 = await badge();
    check(n0 >= 1, 'the sidebar counts it');
    await page.screenshot({ path: `${SHOTS}/followups_1_list.png` });

    await row.getByRole('button', { name: 'Book', exact: true }).click();
    await page.screenshot({ path: `${SHOTS}/followups_2_book.png` });
    await row.getByRole('button', { name: 'Book it' }).click();
    await row.waitFor({ state: 'detached' });
    check(JSON.stringify(state()) === JSON.stringify([{ status: 'scheduled', closed_reason: null, appts: 1 }]), 'booked: off the list, one appointment');

    // the day passes and nobody checks the patient in or marks the appointment
    execFileSync('psql', [OWNER, '-q', '-c', `UPDATE appointments SET starts_at = now() - interval '2 days' WHERE patient_id = '${p.patient_id}'`]);
    await page.reload();
    const past = page.getByTestId('unresolved').locator('.li', { hasText: last });
    await past.waitFor();
    check(true, 'a forgotten past appointment is asked about');
    await page.screenshot({ path: `${SHOTS}/followups_3_forgotten.png` });
    await past.getByRole('button', { name: 'No-show' }).click();
    await row.waitFor();
    check((await row.innerText()).includes('Missed') && state()[0].status === 'due', 'marked no-show: back on the list, saying it was missed');

    // booked later than the plan can wait: said before saving, and the physicians get a task
    await row.getByRole('button', { name: 'Book' }).click();
    const far = new Date(Date.now() + 60 * 864e5).toLocaleDateString('en-CA');
    check(await row.getByText('The doctor wanted this visit by').count() === 0, 'a day in time needs no warning');
    await row.getByLabel('When').fill(`${far}T09:00`);
    await row.getByText('The doctor wanted this visit by').waitFor();
    await page.screenshot({ path: `${SHOTS}/followups_3b_late.png` });
    await row.getByRole('button', { name: 'Book it' }).click();
    await page.getByText('so the physicians were told').waitFor();
    check((await api('/tasks', prov)).some((t) => t.patient_id === p.patient_id && t.title.startsWith('Return visit booked late') && t.detail.includes(far)), 'the physicians have a task with the day');
    execFileSync('psql', [OWNER, '-q', '-c', `DELETE FROM appointments WHERE patient_id = '${p.patient_id}' AND status = 'scheduled'; UPDATE recalls SET status = 'due' WHERE patient_id = '${p.patient_id}'`]);

    // checked in, but gone before the doctor came: asked about the next days
    const { recall_id } = sql(`SELECT recall_id FROM recalls WHERE patient_id = '${p.patient_id}'`)[0];
    const b = await api(`/recalls/${recall_id}/schedule`, desk, { starts_at: new Date().toISOString() });
    await api(`/appointments/${b.appointment_id}/check-in`, desk, {});
    execFileSync('psql', [OWNER, '-q', '-c', `UPDATE appointments SET starts_at = now() - interval '1 day' WHERE appointment_id = '${b.appointment_id}'`]);
    await page.reload();
    await past.getByRole('button', { name: 'Left without being seen' }).click();
    await row.waitFor();
    check((await row.innerText()).includes('Left without being seen') && state()[0].status === 'due', 'left without being seen: back on the list');

    // the patient phoned and was booked from the Schedule page, without naming the follow-up
    const provider = (await api('/providers', desk))[0].user_id;
    const a = await api('/appointments', desk, { patient_id: p.patient_id, provider_id: provider, starts_at: new Date(Date.now() + 5 * 864e5).toISOString(), reason: 'phoned in' });
    await page.reload();
    await row.getByRole('button', { name: 'Use it for this' }).click();
    await row.waitFor({ state: 'detached' });
    check(state()[0].status === 'scheduled' && state()[0].appts === 3, 'the appointment they already had now covers it');
    await api(`/appointments/${a.appointment_id}/status`, desk, { status: 'cancelled' });
    await page.reload();
    await row.waitFor();
    check((await row.innerText()).includes('Cancelled'), 'cancelled: back on the list');

    await row.getByRole('button', { name: 'Close…' }).click();
    await row.getByRole('button', { name: 'Close follow-up' }).click();
    check(state()[0].status === 'due', 'closing without a reason is refused');
    await row.getByLabel('Why is no visit needed?').fill('moved away');
    await page.screenshot({ path: `${SHOTS}/followups_4_close.png` });
    await row.getByRole('button', { name: 'Close follow-up' }).click();
    await row.waitFor({ state: 'detached' });
    check(state()[0].status === 'closed' && state()[0].closed_reason === 'moved away', 'closed with its reason on file');
    check((await api('/tasks', prov)).some((t) => t.patient_id === p.patient_id && t.title.includes('moved away')), 'the physicians have a task saying so');
    check(errs.length === 0, 'no page errors: ' + errs.join(' | '));
    console.log('PASS followups_real');
  } catch (x) {
    await page.screenshot({ path: `${SHOTS}/followups_failure.png`, fullPage: true }).catch(() => {});
    throw x;
  } finally { await browser.close(); }
})().catch((x) => { console.error(x); process.exit(1); });
