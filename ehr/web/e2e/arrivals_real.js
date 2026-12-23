// One arrival, one visit, on the REAL stack (next start + FastAPI + PostgreSQL; run by e2e/real_stack.sh): the front desk books,
// moves and checks in; the doctor opens a visit before the desk does. Before 2026-12-22 that left two charts for one patient,
// and moving an appointment meant cancelling, booking again and a follow-up nobody needed on the to-book list.
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const PASSWORD = 'demo-password-1234';
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const secrets = {}, users = {};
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
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text();
  if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const browser = await chromium.launch();
  const desk = await apiLogin('frontdesk@demo.example'), tech = await apiLogin('technician@demo.example');
  const last = 'Arrive' + crypto.randomBytes(3).toString('hex');
  const P = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Arno', last_name: last, dob: '1950-02-02' } });
  const signIn = async (seeded) => {
    const page = await (await browser.newContext({ viewport: { width: 1536, height: 864 }, timezoneId: 'UTC' })).newPage(); page.setDefaultTimeout(15000);
    page.on('pageerror', (e) => { throw e; });
    const email = own(seeded);
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
    await page.click('button:has-text("Sign in")');
    await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    return page;
  };
  const fd = await signIn('frontdesk@demo.example'), doc = await signIn('provider@demo.example');
  const row = fd.locator('tr', { hasText: last + ',' }), ymd = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);
  const provider = (await api('/providers', { token: desk }))[0].user_id;
  const start = async (at, reason) => {
    await fd.goto(WEB + '/schedule'); await fd.click('button:has-text("+ Book appointment")');
    await fd.fill('[aria-label="Search patients"]', last); await fd.click(`.picker .li:has-text("${last},")`);
    await fd.getByLabel('Provider').selectOption(provider);   // several doctors here and none has seen this patient: the page asks which one
    await fd.fill('input[type=datetime-local]', at); await fd.fill('label:has-text("Reason") input', reason);
    await fd.click('.card button.primary:text-is("Book")');
  };
  // booked for the day after tomorrow; the page moves it to today
  await api('/appointments', { token: desk, body: { patient_id: P.patient_id, provider_id: provider, starts_at: ymd(2) + 'T10:00:00Z', reason: 'AMD follow-up' } });
  await start(ymd(2) + 'T15:00', 'flashes'); await fd.waitForSelector('text=Already booked that day');
  check((await fd.locator('.callout').innerText()).includes('AMD follow-up'), 'a second booking on one day is asked about, naming the first');
  await fd.click('button:text-is("Back")');
  await fd.fill('input[aria-label=Day]', ymd(2)); await row.waitFor();
  check(await row.count() === 1 && !(await row.locator('button:has-text("Check in")').count()) && !(await row.locator('button:has-text("No-show")').count()), 'another day offers no check-in and no no-show');
  await row.locator('button:has-text("Move")').click(); await fd.fill('input[type=datetime-local]', ymd(0) + 'T23:30');
  await fd.click('.card button.primary:text-is("Move")'); await fd.waitForSelector('text=Moved');
  await row.locator('button:has-text("Check in")').waitFor();
  check((await row.innerText()).includes('AMD follow-up') && !(await api('/recalls', { token: desk })).some((r) => r.patient_id === P.patient_id), 'moved in one step: reason kept, nothing left on the to-book list');

  // the doctor starts first (same account as the booking), the technician measures, the desk checks in after
  const visits = async () => (await api('/encounters', { token: tech })).filter((e) => e.patient_id === P.patient_id);
  await api('/encounters', { token: tech, body: { patient_id: P.patient_id, provider_id: provider } });
  await row.locator('button:has-text("Check in")').click(); await fd.waitForSelector('text=already open');
  let v = await visits();
  check(v.length === 1 && v[0].chief_complaint === 'AMD follow-up', 'check-in joins the visit that was already open');

  // seen and signed before the desk checked in: asked which visit it was, no empty chart for someone who has left
  const docT = await apiLogin('provider@demo.example'), docId = (await api('/auth/me', { token: docT })).user_id;
  const Q = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Quin', last_name: last + 'q', dob: '1950-02-02' } });
  await api('/appointments', { token: desk, body: { patient_id: Q.patient_id, provider_id: docId, starts_at: ymd(0) + 'T23:20:00Z', reason: 'red eye' } });
  const qe = (await api('/encounters', { token: docT, body: { patient_id: Q.patient_id } })).encounter_id;
  const n = await api(`/encounters/${qe}/process`, { token: docT, body: { transcript: 'Lens OS 2+ NS. Assessment: cataract OS. Plan: observe.' } });
  await api(`/encounters/${qe}/sign`, { token: docT, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) });
  await fd.reload(); const qr = fd.locator('tr', { hasText: last + 'q' }); await qr.locator('button:has-text("Check in")').click();
  await fd.click('button:has-text("Yes, already seen")'); await fd.waitForSelector('text=seen and signed; this appointment');
  await qr.locator('text=seen, ready for checkout').waitFor();
  check((await api('/encounters', { token: tech })).filter((x) => x.patient_id === Q.patient_id).length === 1, 'a patient seen before check-in gets no second chart');

  // an interpreter asked for at registration is named wherever someone meets or books the patient
  const chip = (pg, at) => pg.locator(at).locator('[data-testid=language]:has-text("Interpreter needed: Spanish")').first().waitFor();
  await fd.click('button:has-text("+ Book appointment")'); await fd.click('button:has-text("New patient")');
  await fd.getByLabel('Last name').fill(last + 'z'); await fd.getByLabel('Date of birth').fill('1960-01-01');
  await fd.getByLabel('Preferred language').fill('Spanish'); await fd.getByLabel('Interpreter').selectOption('true');
  await fd.getByLabel('First name').fill('Luz');
  await fd.click('button:text-is("Register")'); await chip(fd, '.card h2');
  await fd.getByLabel('Provider').selectOption(provider); await fd.fill('input[type=datetime-local]', ymd(0) + 'T23:25'); await fd.click('.card button.primary:text-is("Book")');
  // registered a second time by mistake: the chart on file is offered with its interpreter
  await fd.click('button:has-text("+ Book appointment")'); await fd.click('button:has-text("New patient")');
  await fd.getByLabel('First name').fill('Luz'); await fd.getByLabel('Last name').fill(last + 'z'); await fd.getByLabel('Date of birth').fill('1960-01-01');
  await fd.click('button:text-is("Register")'); await chip(fd, '.alert.warn'); await fd.click('button:text-is("Use this chart")'); await chip(fd, '.card h2'); await fd.click('.ph button:text-is("Close")');
  const zr = fd.locator('tr', { hasText: last + 'z' }); await chip(fd, `tr:has-text("${last}z")`);
  await zr.locator('button:has-text("Check in")').click(); await fd.waitForSelector('text=Sent to the technician');
  const z = (await api('/encounters', { token: tech })).find((x) => x.last_name === last + 'z');
  await doc.goto(WEB + '/worklist'); await chip(doc, `[data-testid=wl-row]:has-text("${last}z")`);
  await doc.goto(WEB + '/visit?id=' + z.encounter_id); await chip(doc, 'body');
  const tp = await signIn('technician@demo.example'); await tp.goto(WEB + '/intake?id=' + z.encounter_id); await chip(tp, '.who2p');
  if (process.env.E2E_SHOTS) for (const [k, pg] of [['schedule', fd], ['intake', tp], ['visit', doc]]) await pg.screenshot({ path: `${process.env.E2E_SHOTS}/language-${k}.png` });
  await tp.goto(WEB + '/patient?id=' + z.patient_id); await chip(tp, '.tags'); await tp.click('button:has-text("Edit details")');
  check(await tp.getByLabel('Preferred language').inputValue() === 'Spanish', 'the interpreter is named on the schedule, worklist, visit, intake and chart');
  await tp.getByLabel('Interpreter').selectOption('false'); await tp.click('.box button.primary:text-is("Save")'); await tp.waitForSelector('text=Language: Spanish, no interpreter needed');
  check((await api(`/patients/${z.patient_id}`, { token: desk })).needs_interpreter === false, 'the technician can correct it on the chart');

  // the other way round: checked in already, then the doctor searches the patient under Walk-in
  const me = await doc.evaluate(async () => (await (await fetch('/api/auth/me', { headers: { authorization: 'Bearer ' + sessionStorage.getItem('token') } })).json()).user_id);
  const b = await api('/appointments?confirm_second=true', { token: desk, body: { patient_id: P.patient_id, provider_id: me, starts_at: ymd(0) + 'T23:40:00Z', reason: 'second doctor' } });
  const e = (await api(`/appointments/${b.appointment_id}/check-in`, { method: 'POST', token: desk })).encounter.encounter_id;
  await doc.goto(WEB + '/worklist'); await doc.waitForSelector(`[data-testid=wl-row]:has-text("${last},")`);
  await doc.click('button:has-text("+ Walk-in")'); await doc.fill('[aria-label="Search patients"]', last); await doc.click(`.picker .li:has-text("${last},")`);
  await doc.waitForURL(/visit/); v = await visits();
  check(doc.url().includes(e) && v.length === 2, 'Walk-in opens the visit the patient was checked in to, no third one');

  // walks out before being seen: off everyone's list at once, and on the list of follow-ups to book
  fd.once('dialog', (d) => d.accept()); await fd.reload();
  await fd.locator('tr', { hasText: 'second doctor' }).locator('button:text-is("Left")').click();
  await fd.locator('tr', { hasText: 'second doctor' }).locator('.pill:text-is("left")').waitFor(); v = await visits();
  check(v.length === 1 && v[0].encounter_id !== e && (await api('/recalls', { token: desk })).some((r) => r.patient_id === P.patient_id), 'a patient who leaves unseen is off the list the same day and has to be booked again');
  await browser.close();
  console.log(`PASS arrivals_real (${count} checks)`);
})().catch((e) => { console.error(e); process.exit(1); });
