// The page a patient takes home, on the REAL stack: signing writes it with no press more, the front desk prints it from the schedule, a correction afterwards tells
// the front desk that the patient has an old one, and an administrator enters the clinic's name, address and phone (backend/app/summary.py).
//   E2E_SCRIPTS=summary_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { pressSign } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const PASSWORD = 'demo-password-1234';
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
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

async function signIn(browser, seeded) {
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: process.env.E2E_SHOTS ? 2 : 1 })).newPage(); page.setDefaultTimeout(15000);
  page.on('pageerror', (e) => { throw e; });
  const email = own(seeded);
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
  await page.click('button:has-text("Sign in")');
  await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
  return page;
}
async function confirmAll(p) {
  for (let i = 0; i < 80; i++) {
    const o = p.locator('[data-testid=review-item][data-open=true]');
    if (!(await o.count())) return;
    const b = o.first().locator('[data-testid=confirm-item]');
    if (await b.count()) { if (await b.isEnabled({ timeout: 1000 }).catch(() => false)) await b.click({ timeout: 1000 }).catch(() => {}); } else await o.first().locator('input').check({ timeout: 1000 }).catch(() => {});      // the item may close between two looks
    await p.waitForTimeout(150);
  }
  throw new Error('review items did not settle');
}

(async () => {
  const browser = await chromium.launch();
  const prov = await apiLogin('provider@demo.example'), desk = await apiLogin('frontdesk@demo.example'), tech = await apiLogin('technician@demo.example');
  const shot = async (p, name) => { if (process.env.E2E_SHOTS) { require('fs').mkdirSync(process.env.E2E_SHOTS, { recursive: true }); await p.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png`, fullPage: true }); } };
  const last = 'Home' + crypto.randomBytes(3).toString('hex');
  const P = (await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Hanna', last_name: last, dob: '1948-02-11', insurance_payer_id: 'DEMO1', insurance_member_id: 'M1' } })).patient_id;
  await api(`/patients/${P}/medications`, { token: tech, body: { name: 'latanoprost 0.005%', eye: 'OU', sig: 'qhs' } });
  await api(`/patients/${P}/medications`, { token: tech, body: { name: 'metformin', eye: 'NA', sig: '500 mg bid' } });
  const doctor = execFileSync('psql', [OWNER, '-Atc', `SELECT user_id FROM users WHERE email = ${lit(own('provider@demo.example'))}`]).toString().trim();
  const A = (await api('/appointments', { token: desk, body: { patient_id: P, provider_id: doctor, starts_at: new Date(Date.now() + 60000).toISOString(), reason: 'pressure check' } })).appointment_id;
  const E = (await api(`/appointments/${A}/check-in`, { token: desk, method: 'POST' })).encounter.encounter_id;
  await api(`/encounters/${E}/process`, { token: prov, body: { transcript: 'IOP 24 OD, 15 OS. Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: start timolol 0.5% 1 drop bid right eye. Continue latanoprost at bedtime. Return in 6 weeks.' } });

  // ---- the doctor signs as always: nothing about this page is asked
  const doc = await signIn(browser, 'provider@demo.example');
  await doc.goto(`${WEB}/visit?id=${E}`); await doc.locator('[data-testid=review-sign]').waitFor({ state: 'attached' });
  await doc.getByRole('button', { name: /^Prescribe timolol/ }).click(); await confirmAll(doc);
  await doc.locator('[data-testid=review-sign]:not([disabled])').click(); await doc.getByTestId('sign-dialog').waitFor();
  check(!/take.?home|summary for the patient/i.test(await doc.getByTestId('sign-dialog').innerText()), 'the doctor is asked nothing about it');
  await pressSign(doc); await doc.waitForSelector('[data-testid=action-signed]');

  // ---- the front desk prints it from the schedule
  const f = await signIn(browser, 'frontdesk@demo.example');
  await f.addInitScript(() => { window.printed = 0; window.print = () => { window.printed++; }; });
  await f.goto(`${WEB}/schedule`); const row = f.locator('tr', { hasText: last }); await row.waitFor(); await shot(f, 'summary_schedule');
  await row.getByRole('button', { name: /Print summary/ }).click(); const paper = f.getByTestId('summary'); await paper.waitFor();
  const text = await paper.innerText();
  const line = async (drug) => (await f.getByTestId('medicines').locator('tr', { hasText: drug }).innerText()).replace(/\s+/g, ' ');
  check(/timolol 0\.5% right eye .*twice a day.* New/i.test(await line('timolol')), 'the new drop: which eye, how often, New');
  check(/latanoprost 0\.005% both eyes at bedtime On your list/i.test(await line('latanoprost')), 'the one from before: on the list, in words a patient can read');
  check(text.indexOf('What your doctor wrote') < text.indexOf('Your medicines') && /start timolol 0\.5% 1 drop twice a day right eye/i.test(text), "the doctor's own words stand above the list");
  check(/Age-related nuclear cataract, left eye/.test(text) && !/H25|92012|92014|99\d\d\d\b/.test(text), 'the diagnosis in words, no codes');
  check(/metformin/.test(text) && /Not booked yet: please book a visit for about/.test(text) && /Demo Eye Clinic/.test(text) && /\(214\) 555-0100/.test(text), 'other medicines, the visit to book, whom to call');
  check(/A return visit is not booked yet/.test(await f.getByTestId('tell').innerText()), 'the desk is told what is still open');
  await f.getByRole('button', { name: 'Print', exact: true }).click(); await f.getByText(/Last printed on/).waitFor();
  check(await f.evaluate(() => window.printed) === 1, 'Print prints, and what the patient got is kept');
  await f.emulateMedia({ media: 'print' });
  check(await paper.isVisible() && !(await f.locator('.side').isVisible()) && !(await f.locator('.topbar').isVisible()) && !(await f.getByTestId('tell').isVisible()), 'only the page is on the paper');
  const pdf = await f.pdf({ format: 'Letter', preferCSSPageSize: false });
  check((pdf.toString('latin1').match(/\/Type\s*\/Page\b(?!s)/g) || []).length === 1, 'it is one sheet');
  if (process.env.E2E_SHOTS) require('fs').writeFileSync(`${process.env.E2E_SHOTS}/summary.pdf`, pdf);
  await f.emulateMedia({ media: 'screen' }); await shot(f, 'summary_page');

  // ---- corrected while the page is open: the old words cannot be printed any more, and the desk hears that the patient has them
  await api(`/encounters/${E}/amend`, { token: prov, body: { text: 'Timolol is for the left eye, not the right.' } });
  await f.getByRole('button', { name: 'Print', exact: true }).click(); await f.locator('main .msg.bad').waitFor(); await f.getByTestId('fix').waitFor();
  check(await f.evaluate(() => window.printed) === 1 && /Timolol is for the left eye/.test(await f.getByTestId('fix').innerText()), 'the old page is not printed again; the correction stands on top of the new one');
  check(/is out of date/.test(await f.getByTestId('out-of-date').innerText()), 'and the desk sees that the patient has an old one'); await shot(f, 'summary_corrected');
  await f.goto(`${WEB}/tasks`); const task = f.locator('.li', { hasText: 'Take-home page is out of date' }).filter({ hasText: 'Hanna' }).first(); await task.waitFor(); await shot(f, 'summary_task');
  await task.getByRole('button', { name: /Open the take-home page/ }).click(); await f.getByTestId('fix').waitFor();
  await f.getByRole('button', { name: 'Print', exact: true }).click(); await f.getByTestId('out-of-date').waitFor({ state: 'detached' });
  check(await f.evaluate(() => window.printed) === 1, 'the task opens the page, and the new one can be printed');

  // ---- from the patient's page, and printed with the browser's own menu
  await f.goto(`${WEB}/patient?id=${P}`); await f.getByRole('button', { name: /Print last visit/ }).click(); await paper.waitFor();
  // ---- from the browser's own menu the page would be the one that was opened, whatever happened since: nothing comes out
  await f.reload(); await paper.waitFor(); await f.emulateMedia({ media: 'print' });
  check(!(await paper.isVisible()) && await f.getByText('Nothing was printed. Press the Print button').isVisible(), 'printed from the browser menu: a sheet that says to use the button');
  if (process.env.E2E_SHOTS) {      // a long list goes on to a second sheet and starts on the first
    await f.evaluate(() => { document.querySelector('.summary').classList.add('ready'); const b = document.querySelector('.summary tbody'), r = [...b.rows]; for (let i = 0; i < 12; i++) r.forEach((x) => b.append(x.cloneNode(true))); });
    require('fs').writeFileSync(`${process.env.E2E_SHOTS}/summary_long.pdf`, await f.pdf({ format: 'Letter' }));
  }
  await f.emulateMedia({ media: 'screen' });

  // ---- on a phone nothing has to be pushed sideways
  await f.setViewportSize({ width: 390, height: 800 });
  check(await f.evaluate(() => document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll('.summary, .summary *')].every((x) => x.getBoundingClientRect().right <= innerWidth)), 'it fits a phone'); await shot(f, 'summary_phone');
  await f.setViewportSize({ width: 1440, height: 900 });

  // ---- the clinic's own details
  const a = await signIn(browser, 'admin@demo.example'); await a.goto(`${WEB}/balances`); const box = a.getByTestId('clinic-details'); await box.getByLabel('Phone').waitFor();
  await box.getByLabel('Phone').fill('555'); await box.getByRole('button', { name: 'Save clinic' }).click(); await box.locator('.bad').waitFor();
  check(/phone/i.test(await box.locator('.bad').innerText()), 'a phone number that cannot be right is refused');
  await box.getByLabel('Phone').fill('214 555 0142'); await box.getByLabel('Clinic name').fill('Demo Eye Clinic North'); await box.getByRole('button', { name: 'Save clinic' }).click(); await box.locator('.ok').waitFor();
  check(await box.getByLabel('Phone').inputValue() === '(214) 555-0142', 'saved'); await shot(a, 'summary_clinic');
  await f.reload(); await paper.waitFor(); check(/Demo Eye Clinic North/.test(await paper.innerText()) && /\(214\) 555-0142/.test(await paper.innerText()), 'and it stands on the page');
  await f.goto(`${WEB}/balances`); await f.getByRole('heading', { level: 1 }).waitFor(); check(!(await f.getByTestId('clinic-details').count()), 'only an administrator has the box');
  await api('/clinic/details', { method: 'PATCH', token: await apiLogin('admin@demo.example'), body: { name: 'Demo Eye Clinic', phone: '(214) 555-0100' } });

  await browser.close();
  console.log(`\nsummary_real: ${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
