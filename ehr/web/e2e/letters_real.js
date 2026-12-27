// Letters to other doctors, on the REAL stack: a dictated "letter to primary care" is written at signing with no press more, the front desk prints it and
// says how it went, a correction afterwards asks for a corrected one (backend/app/letters.py).
//   E2E_SCRIPTS=letters_real.js bash e2e/real_stack.sh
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

async function signIn(browser, seeded) {
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage(); page.setDefaultTimeout(15000);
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
  const prov = await apiLogin('provider@demo.example'), desk = await apiLogin('frontdesk@demo.example');
  const shot = async (p, name) => { if (process.env.E2E_SHOTS) { require('fs').mkdirSync(process.env.E2E_SHOTS, { recursive: true }); await p.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png`, fullPage: true }); } };
  const patient = (more) => api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Lena', last_name: 'Letter' + crypto.randomBytes(3).toString('hex'), dob: '1951-05-05', insurance_payer_id: 'DEMO1', insurance_member_id: 'M1', ...more } });
  const visit = async (P, transcript) => {
    const E = (await api('/encounters', { token: prov, body: { patient_id: P } })).encounter_id;
    await api(`/encounters/${E}/process`, { token: prov, body: { transcript } });
    return E;
  };
  const tasks = async (E) => (await api('/tasks', { token: desk })).filter((t) => t.encounter_id === E && t.kind === 'letter');
  const doc = await signIn(browser, 'provider@demo.example');
  const openVisit = async (E) => { await doc.goto(`${WEB}/visit?id=${E}`); await doc.locator('[data-testid=review-sign]').waitFor({ state: 'attached' }); 
    // a question may come a moment after the last one was answered (slow machine): look again until Sign can be pressed; if it never can, the last wait fails
    const sign = doc.locator('[data-testid=review-sign]:not([disabled])');
    for (let i = 0; i < 10; i++) { await confirmAll(doc); if (await sign.waitFor({ timeout: 1500 }).then(() => true, () => false)) return; }
    await sign.waitFor(); };
  const SAID = 'IOP 14 OD, 15 OS. Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor, letter to primary care, return in 1 year.';

  // ---- dictated: two presses sign it, as without a letter
  const P = (await patient()).patient_id, E1 = await visit(P, SAID);
  await openVisit(E1);
  await doc.click('[data-testid=review-sign]'); const line = doc.getByTestId('sum-letters'); await line.waitFor();
  check(/To primary care · the front desk prints it/.test(await line.innerText()), 'the signing window has one line for the letter');
  await doc.keyboard.press('Tab'); check(await doc.evaluate(() => document.activeElement.dataset.testid) === 'confirm-sign', 'Sign is still the first Tab stop');
  await shot(doc, 'letter_sign');
  await line.locator('button').click(); check(/will not be written/.test(await line.innerText()), 'it can be taken off');
  await line.locator('button').click(); check(/the front desk prints it/.test(await line.innerText()), 'and put back');
  await doc.click('[data-testid=confirm-sign]'); await doc.waitForSelector('[data-testid=action-signed]');
  check(/Letter to primary care: with the front desk, not sent yet/.test(await doc.getByTestId('signed-letter').innerText()), 'the signed note says where the letter is');
  check((await tasks(E1)).length === 1, 'the front desk has one task');

  // ---- the front desk: who it goes to, print, how it went
  const f = await signIn(browser, 'frontdesk@demo.example');
  await f.addInitScript(() => { window.printed = 0; window.print = () => { window.printed++; }; });
  await f.goto(`${WEB}/tasks`); const row = f.locator('.li', { hasText: 'Letter to primary care' }).filter({ hasText: 'Lena' }).first(); await row.waitFor();
  check(await row.getByRole('button', { name: /^Done/ }).count() === 0, 'a letter is not closed with a plain Done');
  await shot(f, 'letter_task');
  await row.getByRole('button', { name: /Open the letter/ }).click(); const paper = f.getByTestId('letter'); await paper.waitFor();
  const text = await paper.innerText();
  check(/Lena Letter/.test(text) && /cataract OS/.test(text) && /monitor, letter to primary care, return in 1 year/.test(text) && /2\+ nuclear sclerosis/.test(text) && !/H25|92012|92014/.test(text), 'the letter holds the signed assessment, plan and findings, and no codes');
  const print = f.getByRole('button', { name: 'Print', exact: true });
  check(await print.isDisabled() && await f.getByRole('button', { name: 'Mailed' }).isDisabled(), 'nobody on file: a name is needed first');
  await f.getByLabel('Doctor or office').fill('Dr. Ann Lee'); await f.getByLabel('Address or fax number').fill('1 Main St, Dallas TX 75201');
  check(/Dr\. Ann Lee\s+1 Main St/.test(await paper.innerText()), 'what is typed stands on the letter');
  await print.click(); check(await f.evaluate(() => window.printed) === 1, 'Print prints');
  await f.emulateMedia({ media: 'print' });
  check(await paper.isVisible() && !(await f.locator('.side').isVisible()) && !(await f.locator('.topbar').isVisible()) && !(await print.isVisible()), 'only the letter is on the paper');
  if (process.env.E2E_SHOTS) await f.pdf({ path: `${process.env.E2E_SHOTS}/letter.pdf`, format: 'Letter' });
  await f.emulateMedia({ media: 'screen' }); await shot(f, 'letter_page');
  let asked = ''; f.once('dialog', (d) => { asked = d.message(); void d.dismiss(); });
  await f.locator('.side a', { hasText: 'Schedule' }).click(); await sleep(300);
  check(/how this letter went/.test(asked) && /\/letter/.test(f.url()), 'leaving a printed letter asks how it went');

  // ---- the physician corrects the note between the printing and the mailing
  await api(`/encounters/${E1}/amend`, { token: prov, body: { text: 'Vision is 20/25 in the left eye.' } });
  await f.getByRole('button', { name: 'Mailed' }).click(); await f.locator('main .msg.bad').waitFor();
  check(/print it again/.test(await f.locator('main .msg.bad').innerText()), 'a letter printed before the correction cannot be recorded as sent');
  await f.getByText('Vision is 20/25 in the left eye.').waitFor();
  check(await f.getByLabel('Doctor or office').inputValue() === 'Dr. Ann Lee', 'the correction is on the letter, what was typed is kept');
  check(await f.getByRole('button', { name: 'Mailed' }).isDisabled() && /print it again/.test(await f.getByTestId('corrected').innerText()), 'the old print cannot be recorded with a second press');
  await print.click(); await f.getByRole('button', { name: 'Mailed' }).click(); await f.getByTestId('letter-state').waitFor();
  check(/^Mailed on /.test(await f.getByTestId('letter-state').innerText()) && !(await tasks(E1)).length, 'mailed: the task is closed');
  const p = await api(`/patients/${P}`, { token: desk });
  check(p.primary_care_name === 'Dr. Ann Lee' && /1 Main St/.test(p.primary_care_contact), 'the doctor is on the patient\'s file for next time');
  await f.goto(`${WEB}/patient?id=${P}`); await f.getByRole('button', { name: 'Edit details' }).click();
  check(await f.getByLabel('Primary care doctor').inputValue() === 'Dr. Ann Lee', 'and can be changed there');

  // ---- corrected after it had gone
  await doc.reload(); await doc.getByTestId('signed-letter').waitFor();
  check(/\(Dr\. Ann Lee\): mailed on/.test(await doc.getByTestId('signed-letter').innerText()), 'the physician sees that it went');
  await doc.getByLabel('Amendment').fill('The cataract is in the right eye.'); await doc.getByRole('button', { name: 'Add amendment' }).click();
  await doc.getByTestId('signed-letter').nth(1).waitFor();
  check(/Corrected letter to primary care/.test(await doc.getByTestId('signed-letter').nth(1).innerText()) && /^Corrected letter/.test((await tasks(E1))[0].title), 'a corrected letter waits for the front desk');

  // ---- nobody dictated it: a new referring doctor gets the first letter, and it is seen before the signature
  const R = (await patient({ referring_name: 'Dr. Ref Kim' })).patient_id, E2 = await visit(R, SAID.replace(' letter to primary care,', ''));
  await doc.route('**/medication-list', async (r) => { await sleep(1200); await r.continue(); });
  await openVisit(E2); await doc.click('[data-testid=review-sign]'); await doc.click('[data-testid=confirm-sign]'); await line.waitFor(); await sleep(900);
  check(await doc.getByTestId('sign-dialog').isVisible() && /To the referring doctor \(Dr\. Ref Kim\)/.test(await line.innerText()), 'Sign pressed early waits: the letter is shown first');
  await line.locator('button').click(); await doc.click('[data-testid=confirm-sign]'); await doc.waitForSelector('[data-testid=action-signed]');
  check(!(await tasks(E2)).length && await doc.getByTestId('signed-letter').count() === 0, 'taken off: no letter and no task');
  await doc.unroute('**/medication-list');

  // ---- a condition is not a request: the line is there, off, and one press writes it
  const C = (await patient()).patient_id, E3 = await visit(C, SAID.replace('letter to primary care,', 'letter to primary care if the A1c is over 9,'));
  await openVisit(E3); await doc.click('[data-testid=review-sign]'); await line.waitFor();
  check(/not written/.test(await line.innerText()) && await line.getByRole('button', { name: 'Write the letter to primary care' }).count() === 1, 'a letter "if ..." is offered, not written'); await shot(doc, 'letter_if');
  await line.locator('button').click(); await doc.click('[data-testid=confirm-sign]'); await doc.waitForSelector('[data-testid=action-signed]');
  check((await tasks(E3)).length === 1, 'one press writes it');

  // ---- a letter for the DMV is no letter to a doctor: said, but nothing to press (one for school or work is written: papers_real.js)
  const S = (await patient()).patient_id, E4 = await visit(S, SAID.replace('letter to primary care,', 'letter to the DMV,'));
  await openVisit(E4); await doc.click('[data-testid=review-sign]'); await line.waitFor();
  check(/writes to doctors only/.test(await line.innerText()) && !await line.locator('button').count(), 'a letter to the DMV is named as not written'); await shot(doc, 'letter_dmv');

  await browser.close();
  console.log(`\nletters_real: ${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
