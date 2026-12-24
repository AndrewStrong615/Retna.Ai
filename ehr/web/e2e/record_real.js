// A copy of the record for the patient, on the REAL stack: the front desk makes a file and a paper from the patient's page without seeing the chart on the screen,
// writes down who got it, and the administrator finds it under who opened the chart (backend/app/record_copy.py).
//   E2E_SCRIPTS=record_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto'), fs = require('fs'), os = require('os'), path = require('path');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');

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
(async () => {
  const browser = await chromium.launch();
  const prov = await apiLogin('provider@demo.example'), desk = await apiLogin('frontdesk@demo.example'), tech = await apiLogin('technician@demo.example');
  const shot = async (p, name) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(process.env.E2E_SHOTS, { recursive: true }); await p.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png`, fullPage: true }); } };
  const last = 'Copy' + crypto.randomBytes(3).toString('hex');
  const P = (await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Hanna', last_name: last, dob: '1948-02-11', insurance_payer_id: 'DEMO1', insurance_member_id: 'M1' } })).patient_id;
  await api(`/patients/${P}/allergies`, { token: tech, body: { substance: 'sulfa', reaction: 'rash' } });
  await api(`/patients/${P}/medications`, { token: tech, body: { name: 'latanoprost 0.005%', eye: 'OU', sig: 'qhs' } });
  const visit = async (transcript) => { const E = (await api('/encounters', { token: prov, body: { patient_id: P } })).encounter_id; return [E, await api(`/encounters/${E}/process`, { token: prov, body: { transcript } })]; };
  const [E, note] = await visit('Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor, return in 1 year.');
  const body = Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, note[k]]));
  await api(`/encounters/${E}/sign`, { token: prov, body });
  await visit('Macula OD subretinal fluid. Assessment: wet macular degeneration OD.');      // never signed
  // a photo, made here: 640 x 480, two colours
  const photo = Buffer.from((await (await browser.newPage()).evaluate(() => { const c = document.createElement('canvas'); c.width = 640; c.height = 480; const x = c.getContext('2d'); x.fillStyle = '#7a2b12'; x.fillRect(0, 0, 640, 480); x.fillStyle = '#e8b04a'; x.beginPath(); x.arc(430, 230, 40, 0, 7); x.fill(); return c.toDataURL('image/png'); })).split(',')[1], 'base64');
  const S = (await api(`/patients/${P}/imaging`, { token: tech, body: { kind: 'fundus_photo', eye: 'OS' } })).study_id;
  const up = await fetch(`${WEB}/api/imaging/${S}/instances?eye=OS`, { method: 'POST', headers: { 'content-type': 'image/png', authorization: 'Bearer ' + tech }, body: photo });
  check(up.status === 201, 'a photo is on the chart');

  // ---- the front desk opens it from the patient's page
  const f = await signIn(browser, 'frontdesk@demo.example');
  await f.addInitScript(() => { window.printed = 0; window.print = () => { window.printed++; }; });
  await f.goto(`${WEB}/patient?id=${P}`); await f.getByRole('link', { name: 'Copy of the record' }).click();
  await f.getByRole('heading', { name: `Copy of the record of Hanna ${last}` }).waitFor();
  check(/is not signed yet and will not be in the copy/.test(await f.getByTestId('tell').innerText()), 'the desk hears what will not be in it');
  const screen = async () => (await f.locator('body').innerText()).toLowerCase(); const secret = /cataract|sclerosis|sulfa|latanoprost|macular/;
  check(!secret.test(await screen()), 'nothing medical is on the screen'); await shot(f, 'record_page');

  // ---- a file: the page and the photo as it was taken
  const [dl] = await Promise.all([f.waitForEvent('download'), f.getByRole('button', { name: 'Save as a file' }).click()]);
  check(!dl.suggestedFilename().includes(last), 'the name of the file does not name the patient');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'record-')), zip = path.join(dir, 'x.zip'); await dl.saveAs(zip);
  execFileSync('python3', ['-I', '-m', 'zipfile', '-e', zip, dir]);
  const pictures = fs.readdirSync(path.join(dir, 'pictures'));
  check(pictures.length === 1 && fs.readFileSync(path.join(dir, 'pictures', pictures[0])).equals(photo), 'the photo is in it byte for byte');
  const read = await (await browser.newContext({ offline: true, viewport: { width: 900, height: 1200 } })).newPage(), asked = []; read.on('request', (r) => { if (!/^(file|data):/.test(r.url())) asked.push(r.url()); });
  await read.goto('file://' + path.join(dir, 'record.html')); const text = await read.locator('body').innerText();
  check(/Hanna/.test(text) && /sulfa/.test(text) && /latanoprost/.test(text) && /cataract OS/.test(text) && /monitor, return in 1 year/.test(text), 'the page opens without a network and holds the record');
  check(!/subretinal|wet macular/.test(text), 'the visit that is not signed is not in it');
  check(asked.length === 0 && await read.locator('img').evaluate((i) => i.complete && i.naturalWidth === 640), 'its picture shows, and it asks no other computer for anything'); await shot(read, 'record_file');

  // ---- who got it, once
  const row = f.getByTestId('copy').first(); await row.getByLabel('Given to').waitFor();
  check(await row.getByLabel('Given to').inputValue() === `Hanna ${last}`, 'the patient is filled in as who gets it'); await shot(f, 'record_give');
  await row.getByRole('button', { name: 'Given', exact: true }).click(); await f.getByText(`Given to Hanna ${last}, in person`).waitFor(); check(true, 'one press writes down who got it');

  // ---- on paper, for another doctor
  await f.getByLabel('Who asked for it').selectOption('doctor');
  check(await f.getByRole('button', { name: 'Print', exact: true }).isDisabled(), 'a doctor has a name');
  await f.getByLabel('Their name').fill('Dr. Alvarez'); await f.getByLabel('Their name').press('Enter'); await f.waitForTimeout(500);
  check(await f.getByTestId('copy').count() === 1, 'Enter behind a name makes no copy'); await f.getByRole('button', { name: 'Print', exact: true }).click();
  await f.waitForFunction(() => window.printed === 1); await f.getByText('The print window was opened.').waitFor();
  check(!secret.test(await screen()), 'still nothing medical on the screen');
  await f.emulateMedia({ media: 'print' });
  const paper = f.locator('.recordpaper');
  check(await paper.isVisible() && !(await f.locator('.side').isVisible()) && !(await f.locator('.record').isVisible()) && /cataract OS/.test(await paper.innerText()), 'only the copy is on the paper');
  const pdf = await f.pdf({ format: 'Letter', preferCSSPageSize: false }); if (process.env.E2E_SHOTS) fs.writeFileSync(`${process.env.E2E_SHOTS}/record.pdf`, pdf);
  await f.emulateMedia({ media: 'screen' });
  await row.getByLabel('How').selectOption('mailed'); await row.getByRole('button', { name: 'Given', exact: true }).click(); await f.getByText('Given to Dr. Alvarez, mailed').waitFor();
  check(await paper.evaluate((x) => x.childElementCount) === 0, 'and once it is handed over the copy is out of the browser'); await shot(f, 'record_done');
  await f.emulateMedia({ media: 'print' }); check(await f.getByText('Nothing was printed. Press the Print button').isVisible(), "the browser's own print menu prints a sheet that says so"); await f.emulateMedia({ media: 'screen' });

  // ---- from a day on
  await f.getByLabel('From a day on', { exact: true }).check(); check(await f.getByRole('button', { name: 'Save as a file' }).isDisabled(), 'a day has to be chosen');
  await f.getByLabel('Who asked for it').selectOption('patient'); await f.getByLabel('From this day on').fill('2025-01-01');
  await Promise.all([f.waitForEvent('download'), f.getByRole('button', { name: 'Save as a file' }).click()]); await f.getByText('from January 1, 2025 on').waitFor(); check(true, 'visits from a day on');

  // ---- a name that was typed for one copy stays while another one is made
  await f.getByLabel('Given to').fill('Granddaughter Paola'); await f.getByRole('button', { name: 'Print', exact: true }).click(); await f.waitForFunction(() => window.printed === 2);
  await f.getByText('The print window was opened.').waitFor();
  check(await f.getByTestId('copy').count() === 4 && await f.getByTestId('copy').nth(1).getByLabel('Given to').inputValue() === 'Granddaughter Paola', 'a typed name is not lost, and stays with its copy');

  // ---- also a name that is typed while the next copy is being made
  await f.getByTestId('copy').nth(1).getByLabel('Given to').fill('Hanna ' + last);      // as it was offered: nothing typed yet
  await f.route('**/record-copies', async (r) => { if (r.request().method() === 'POST') await new Promise((x) => setTimeout(x, 1500)); await r.continue(); });
  await f.getByRole('button', { name: 'Print', exact: true }).click(); await f.getByTestId('copy').nth(1).getByLabel('Given to').fill('Grandson Teo'); await f.waitForFunction(() => window.printed === 3);
  await f.getByText('The print window was opened.').waitFor(); await f.unroute('**/record-copies');
  check(await f.getByTestId('copy').count() === 5 && await f.getByTestId('copy').nth(2).getByLabel('Given to').inputValue() === 'Grandson Teo', 'a name typed while the next copy is made is not lost');
  await f.getByLabel('From a day on').check(); await f.getByLabel('From this day on').fill('0202-01-01');
  check(await f.getByRole('button', { name: 'Print', exact: true }).isDisabled(), 'a year that is still being typed makes no copy'); await f.getByLabel('The whole record').check();

  // ---- an answer that ends in the middle is no copy
  await f.route('**/record-copies', async (r) => { if (r.request().method() !== 'POST') return r.continue(); const a = await r.fetch(); await r.fulfill({ response: a, body: (await a.body()).subarray(0, 2000) }); });
  await f.getByRole('button', { name: 'Print', exact: true }).click(); await f.getByText('did not arrive whole').waitFor();
  check(await f.evaluate(() => window.printed) === 3 && await paper.evaluate((x) => x.childElementCount) === 0, 'a copy that was cut off on the way is not printed'); await f.unroute('**/record-copies');

  // ---- a chart that was joined into another one: its address leads to the one that stayed, and the copy is made from there
  const other = (await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Hanna', last_name: last, dob: '1948-02-11' } })).patient_id;
  const seen = await api(`/patients/${P}/join/${other}`, { token: desk });
  await api(`/patients/${P}/join`, { token: desk, body: { other, reason: 'registered twice', shown: seen.shown, confirmed: seen.questions.map((q) => q.code) } });
  await f.goto(`${WEB}/record?id=${other}`); await f.getByRole('heading', { name: `Copy of the record of Hanna ${last}` }).waitFor();
  await f.getByRole('button', { name: 'Print', exact: true }).click(); await f.getByText('The print window was opened.').waitFor(); check(true, 'a copy from the address of a chart that was joined');

  // ---- the biller has no such button, and the administrator finds who made it
  const b = await signIn(browser, 'biller@demo.example'); await b.goto(`${WEB}/patient?id=${P}`); await b.getByText(last).first().waitFor();
  check(await b.getByRole('link', { name: 'Copy of the record' }).count() === 0, 'the biller cannot make one');
  const a = await signIn(browser, 'admin@demo.example'); await a.goto(`${WEB}/patient?id=${P}`); await a.getByRole('button', { name: 'Show', exact: true }).click(); await a.getByText(/changed: .*copy of the record/).first().waitFor(); check(true, 'the access list names the copies');
  await browser.close(); console.log(`record_real: ${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
