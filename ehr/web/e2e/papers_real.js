// A note for work or school and the facts for the insurer, on the REAL stack: dictated, one line each in the signing window (days or an eye that nobody said are one press there), printed by
// the front desk, and asked about again when the note is corrected (backend/app/papers.py).
//   E2E_SCRIPTS=papers_real.js bash e2e/real_stack.sh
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
  const patient = () => api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Paula', last_name: 'Paper' + crypto.randomBytes(3).toString('hex'), dob: '1961-05-05', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' } });
  const visit = async (transcript, P) => {
    P = P ?? (await patient()).patient_id;
    const E = (await api('/encounters', { token: prov, body: { patient_id: P } })).encounter_id;
    await api(`/encounters/${E}/process`, { token: prov, body: { transcript } });
    return E;
  };
  const tasks = async (E) => (await api('/tasks', { token: desk })).filter((t) => t.encounter_id === E && t.paper_id);
  const doc = await signIn(browser, 'provider@demo.example');
  const openVisit = async (E) => { await doc.goto(`${WEB}/visit?id=${E}`); await doc.locator('[data-testid=review-sign]').waitFor({ state: 'attached' }); 
    // a question may come a moment after the last one was answered (slow machine): look again until Sign can be pressed; if it never can, the last wait fails
    const sign = doc.locator('[data-testid=review-sign]:not([disabled])');
    for (let i = 0; i < 10; i++) { await confirmAll(doc); if (await sign.waitFor({ timeout: 1500 }).then(() => true, () => false)) return; }
    await sign.waitFor(); };
  const EXAM = 'Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor. ';

  // ---- nothing is open: the line only says what will stand on it
  const E1 = await visit(EXAM + 'Work note for two days, no heavy lifting. Return in 1 year.');
  await openVisit(E1); await doc.click('[data-testid=review-sign]');
  const line = doc.getByTestId('sum-papers'); await line.waitFor();
  check(/Note for work · Excused from .* to .*, both days included\. No heavy lifting\./.test(await line.innerText()), 'the signing window says exactly what will stand on it');
  check(await line.locator('.paperpick').count() === 0, 'and asks nothing');
  await doc.keyboard.press('Tab'); check(await doc.evaluate(() => document.activeElement.dataset.testid) === 'confirm-sign', 'Sign is still the first Tab stop');
  await shot(doc, 'papers_sign_known');
  await line.getByRole('button', { name: /Take off/ }).click(); check(/will not be written/.test(await line.innerText()), 'it can be taken off');
  await line.getByRole('button', { name: /^Write/ }).click(); check(/both days included/.test(await line.innerText()), 'and put back');
  await doc.click('[data-testid=confirm-sign]'); await doc.waitForSelector('[data-testid=action-signed]');
  check(/Note for work: with the front desk, not printed yet/.test(await doc.getByTestId('signed-paper').innerText()), 'the signed note says where it is');

  // ---- the front desk prints it
  const f = await signIn(browser, 'frontdesk@demo.example');
  await f.addInitScript(() => { window.printed = 0; window.print = () => { window.printed++; }; });
  await f.goto(`${WEB}/tasks`); const row = f.locator('.li', { hasText: 'Note for work' }).filter({ hasText: 'Paula' }).first(); await row.waitFor();
  check(await row.getByRole('button', { name: /^Done/ }).count() === 0, 'it is not closed with a plain Done');
  await row.getByRole('button', { name: /Open the paper/ }).click(); const paper = f.getByTestId('paper'); await paper.waitFor();
  const text = await paper.innerText();
  check(/Paula Paper\w+ was seen at this clinic on/.test(text) && /Please excuse Paula/.test(text) && /No heavy lifting/.test(text), 'the page has the visit, the days and the limits');
  check(!/catar|scler|lens|vision|\bO[DSU]\b|1961/i.test(text), 'and nothing medical, and no birthday');
  await f.getByRole('button', { name: 'Print', exact: true }).click(); check(await f.evaluate(() => window.printed) === 1, 'Print prints');
  await f.emulateMedia({ media: 'print' });
  check(await paper.isVisible() && !(await f.locator('.side').isVisible()) && !(await f.locator('.topbar').isVisible()), 'only the note is on the paper');
  if (process.env.E2E_SHOTS) await f.pdf({ path: `${process.env.E2E_SHOTS}/work_note.pdf`, format: 'Letter' });
  await f.emulateMedia({ media: 'screen' }); await shot(f, 'papers_work_note');
  await f.getByRole('button', { name: 'Given to the patient' }).click(); await f.getByTestId('paper-state').waitFor();
  check(/Given to the patient on .*This is the paper as it went/.test(await f.getByTestId('paper-state').innerText()) && !(await tasks(E1)).length, 'given: the task is closed and the page stays as it went');

  // ---- days and eye that nobody said
  const E2 = await visit(EXAM + 'Letter to the school. Do a prior auth for Eylea.');
  await openVisit(E2); await doc.click('[data-testid=review-sign]'); await line.waitFor();
  check(/For how long\? Open: the front desk asks you/.test(await line.innerText()) && /Which eye\?/.test(await line.innerText()), 'what nobody said is open, never filled in');
  await line.getByRole('button', { name: '3 days' }).click(); await line.getByRole('button', { name: 'Right', exact: true }).click();
  check(await line.getByRole('button', { name: '3 days' }).getAttribute('aria-pressed') === 'true' && /Excused \w+ \d+ to \w+ \d+/.test(await line.innerText()), 'one press each answers it');
  await shot(doc, 'papers_sign_open');
  await doc.click('[data-testid=confirm-sign]'); await doc.waitForSelector('[data-testid=action-signed]');
  const two = await tasks(E2); check(two.map((t) => t.title).sort().join('|') === 'Facts for the insurer: Eylea, right eye|Note for school', 'both are ready to print');
  await f.goto(`${WEB}/paper?id=${two.find((t) => /insurer/.test(t.title)).paper_id}`); await paper.waitFor();
  check(/Facts from the record about Eylea, right eye/.test(await paper.innerText()) && /member number M9/.test(await paper.innerText()), 'the sheet for the insurer');
  check(/No treatment is on file, right eye/.test(await f.getByTestId('missing').innerText()) && !/No treatment is on file/.test(await paper.innerText()), 'what the record lacks is named for the staff, beside the paper');
  await shot(f, 'papers_insurer_thin');

  // ---- something said later may change it: the words stand beside it and nothing is chosen
  const E5 = await visit(EXAM + 'Work note for two days. Return in 1 year. Actually make the work note three days.');
  await openVisit(E5); await doc.click('[data-testid=review-sign]'); await line.waitFor();
  check(/Said: “.*two days.*three days/.test(await line.getByTestId('paper-doubt').innerText()) && await line.locator('.paperpick [aria-pressed=true]').count() === 0, 'a correction said later is shown, and neither length is chosen');
  await shot(doc, 'papers_sign_doubt'); await line.getByRole('button', { name: '3 days' }).click();
  await doc.click('[data-testid=confirm-sign]'); await doc.waitForSelector('[data-testid=action-signed]');
  check((await tasks(E5)).map((t) => t.title).join() === 'Note for work', 'one press settles it');

  // ---- left open: the front desk asks, and writes down the answer
  const E3 = await visit(EXAM + 'She needs a note for work.');
  await openVisit(E3); await doc.click('[data-testid=review-sign]'); await line.waitFor(); await doc.click('[data-testid=confirm-sign]'); await doc.waitForSelector('[data-testid=action-signed]');
  const [t3] = await tasks(E3); check(t3.title === 'Ask the physician first: Note for work', 'left open, the task says so');
  await f.goto(`${WEB}/paper?id=${t3.paper_id}`); await f.getByTestId('ask-first').waitFor();
  check(await f.getByRole('button', { name: 'Print', exact: true }).count() === 0, 'nothing can be printed before');
  await shot(f, 'papers_ask');
  await f.getByRole('button', { name: 'Only that they were here' }).click(); await f.getByRole('button', { name: 'Print', exact: true }).waitFor();
  check(!/Please excuse/.test(await paper.innerText()), 'the answer stands on it');

  // ---- corrected before it went
  await api(`/encounters/${E3}/amend`, { token: prov, body: { text: 'Off work for one week.' } });
  await f.getByRole('button', { name: 'Mailed' }).click(); await f.locator('main .msg.bad').waitFor();
  check(/Off work for one week/.test(await f.getByTestId('ask-first').innerText()), 'a correction holds it, with its words');

  // ---- a patient with a history: rows with days, nothing else
  const Q = (await patient()).patient_id, tech = await apiLogin('technician@demo.example'), ago = (n) => new Date(Date.now() - n * 864e5).toISOString().slice(0, 10);
  for (const [n, d] of [[70, '0123'], [42, '0456']]) await api(`/patients/${Q}/treatments`, { token: tech, body: { name: 'Intravitreal injection', eye: 'OD', done_on: ago(n), drug: 'Avastin', lot: d } });
  const E4 = (await api('/encounters', { token: prov, body: { patient_id: Q } })).encounter_id;
  await api(`/encounters/${E4}/findings`, { method: 'PUT', token: tech, body: { va_cc_od: '20/80', va_cc_os: '20/25', iop_od: 15, iop_os: 14 } });
  await api(`/encounters/${E4}/process`, { token: prov, body: { transcript: 'Macula OD subretinal fluid. Assessment: wet AMD OD. Plan: do the prior authorization for Eylea, right eye. Return in 4 weeks.' } });
  await openVisit(E4); await doc.click('[data-testid=review-sign]'); await line.waitFor(); await doc.click('[data-testid=confirm-sign]'); await doc.waitForSelector('[data-testid=action-signed]');
  await f.goto(`${WEB}/paper?id=${(await tasks(E4))[0].paper_id}`); await paper.waitFor(); await shot(f, 'papers_insurer');
  const sheet = await paper.innerText();
  check(/H35\.32/.test(sheet) && /20\/80/.test(sheet) && (sheet.match(/Avastin/g) ?? []).length >= 2 && !/20\/25/.test(sheet) && !/necess/i.test(sheet), 'the diagnosis with its code, the vision of that eye, the treatments with their days, and no argument');

  console.log(`\npapers_real: ${count} checks passed`);
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
