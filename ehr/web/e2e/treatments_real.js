// Treatments given, on the REAL stack (next start + FastAPI + PostgreSQL), workspace flag ON (run by the flagged step of ehr-ci.yml):
// what was injected is in the note, on the chart and at the door of the next visit; the claim and the history name the same eye.
//   NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_REBUILD=1 E2E_SCRIPTS=treatments_real.js bash e2e/real_stack.sh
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
    if (await b.count()) { if (await b.isEnabled()) await b.click(); } else await o.first().locator('input').check();
    await p.waitForTimeout(150);
  }
  throw new Error('review items did not settle');
}


(async () => {
  const browser = await chromium.launch();
  const prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example');
  const P = (await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Ines', last_name: 'Treat' + crypto.randomBytes(3).toString('hex'), dob: '1944-02-02' } })).patient_id;
  const visit = async (transcript) => {
    const E = (await api('/encounters', { token: prov, body: { patient_id: P } })).encounter_id;
    await api(`/encounters/${E}/process`, { token: prov, body: { transcript } });
    return E;
  };
  const chart = async () => (await api(`/patients/${P}`, { token: prov })).treatments.map((t) => `${t.eye} ${t.drug}${t.removed_at ? ' (off)' : ''}`);
  const shot = async (p, name) => { if (process.env.E2E_SHOTS) { require('fs').mkdirSync(process.env.E2E_SHOTS, { recursive: true }); await p.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png`, fullPage: true }); } };

  // ---- the technician types in what another practice gave
  const t = await signIn(browser, 'technician@demo.example');
  await t.goto(`${WEB}/patient?id=${P}`); const box = t.locator('[data-testid=treatments]');
  await box.locator('button', { hasText: 'Add an earlier one' }).click();
  const before = new Date(Date.now() - 35 * 864e5).toISOString().slice(0, 10);
  await box.locator('[aria-label="Date given"]').fill(before); await box.locator('[aria-label=Drug]').fill('bevacizumab (Avastin)');
  await box.locator('[aria-label=Note]').fill('Dr. Elsewhere, 3 before');
  check(await box.locator('button', { hasText: 'Save' }).isDisabled(), 'no eye is assumed: Save waits until one is picked');
  await box.locator('[aria-label=Eye]').selectOption('OD'); await box.locator('button', { hasText: 'Save' }).click();
  await box.locator('.item', { hasText: 'Dr. Elsewhere, 3 before' }).waitFor();
  check(JSON.stringify(await chart()) === JSON.stringify(['OD bevacizumab (Avastin)']), 'an earlier injection elsewhere is on the chart');

  // ---- the visit: what was given last is there, today's drug is one click on what was dictated
  const doc = await signIn(browser, 'provider@demo.example');
  const E1 = await visit('Macula subretinal fluid OD. Assessment: wet AMD OD. Injected Vabysmo OD today. Plan: return in 6 weeks.');
  await doc.goto(`${WEB}/visit?id=${E1}`); await doc.waitForSelector('[data-testid=done-today]');
  check(/last injection 5 weeks ago/.test(await doc.locator('[data-testid=ctx-treatments]').innerText()), 'the visit says how long ago the last injection was');
  check(await doc.inputValue('[data-testid=drug-OD]') === '', 'no drug is filled in by itself');
  await confirmAll(doc);
  await doc.locator('[data-testid=done-today] button', { hasText: 'faricimab' }).click();
  check(await doc.inputValue('[data-testid=drug-OD]') === 'faricimab (Vabysmo)', 'one click on the drug that was dictated'); await doc.locator('[aria-label^="Lot number"]').fill('LOT-7');
  await shot(doc, 'treatments_visit');
  await doc.locator('[data-testid=review-sign]:not([disabled])').click();
  check(/faricimab \(Vabysmo\)/.test(await doc.locator('[data-testid=sum-done]').innerText()), 'the signing dialog names the drug once more'); await doc.click('[data-testid=confirm-sign]'); await doc.waitForSelector('[data-testid=action-signed]');
  check(/faricimab \(Vabysmo\)[\s\S]*LOT-7/.test(await doc.locator('[data-testid=signed-treatment]').innerText()), 'the signed note names the drug and the lot number');
  check(JSON.stringify(await chart()) === JSON.stringify(['OD faricimab (Vabysmo)', 'OD bevacizumab (Avastin)']), 'and so does the chart');

  // ---- no drug said: nothing is guessed, the technician is asked, and answering on the chart closes the question
  const E2 = await visit('Macula subretinal fluid OD. Assessment: wet AMD OD. Injection given OD today. Plan: return in 6 weeks.');
  await doc.goto(`${WEB}/visit?id=${E2}`); await doc.waitForSelector('[data-testid=done-today]'); await confirmAll(doc);
  check(await doc.inputValue('[data-testid=drug-OD]') === '' && /Same as [^:]+: faricimab \(Vabysmo\)/.test(await doc.locator('[data-testid=done-today]').innerText()), 'a drug nobody named is left empty, the last one is only offered');
  await doc.locator('[data-testid=review-sign]:not([disabled])').click();
  const ask = doc.locator('[data-testid=ask-drug-OD]'); await ask.waitFor();
  check(await ask.locator('[aria-pressed=true]').count() === 0 && /No answer: staff will ask you later/.test(await doc.locator('[data-testid=sign-asks]').innerText()), 'the signing window asks for it, with nothing chosen in advance'); await doc.click('[data-testid=confirm-sign]'); await doc.waitForSelector('[data-testid=action-signed]');
  const asked = async () => (await api('/tasks', { token: tech })).filter((x) => x.patient_id === P && /Which drug was given/.test(x.title)).length;
  check(await asked() === 1 && /drug not recorded/.test(await doc.locator('[data-testid=signed-treatment]').innerText()), 'the note says so and a technician is asked');
  await t.goto(`${WEB}/patient?id=${P}`); const row = box.locator('.item', { hasText: 'signed visit' }).first();
  await row.locator('button', { hasText: 'Add the drug' }).click(); await row.locator('[aria-label="Drug given"]').fill('aflibercept'); await row.locator('button', { hasText: 'Save' }).click();
  await box.locator('.item', { hasText: 'aflibercept' }).waitFor();
  check(await asked() === 0, 'the answer closes the question');
  await doc.reload(); await doc.waitForSelector('[data-testid=signed-treatment]');
  check(/aflibercept \(added after signing\)/.test(await doc.locator('[data-testid=signed-treatment]').innerText()), 'the signed note marks it as added afterwards');
  check(await box.locator('.item', { hasText: 'signed visit' }).locator('button', { hasText: 'Entered by mistake' }).count() === 0, 'a technician cannot take off what the physician signed');

  // ---- the drug was dictated and nobody touched the note: the signing window asks, one press answers it and Sign can follow at once
  const E4 = await visit('Macula subretinal fluid OD. Assessment: wet AMD OD. Injected Eylea OD today. Plan: return in 6 weeks.');
  await doc.goto(`${WEB}/visit?id=${E4}`); await doc.waitForSelector('[data-testid=done-today]'); await confirmAll(doc);
  // an iPad held upright: nothing the physician must read is cut off, and Enter in a one-line field stays one line
  await doc.setViewportSize({ width: 820, height: 1180 }); const fu = doc.locator('#fu');
  await fu.fill('6 weeks for OCT and injection in the right eye, sooner with new distortion, a new blind spot or pain; bring the glasses and the drop list along');
  await fu.press('Enter');
  check(!/\n/.test(await fu.inputValue()) && await fu.evaluate((x) => x.scrollHeight <= x.clientHeight + 2 && x.clientHeight > 45), 'a long follow-up is shown in full on an upright iPad');
  check((await doc.locator('.note textarea').evaluateAll((all) => all.filter((x) => x.checkVisibility() && (x.scrollWidth > x.clientWidth + 1 || x.scrollHeight > x.clientHeight + 3)).map((x) => x.value))).length === 0, 'and so is every other field of the note');
  await doc.setViewportSize({ width: 1440, height: 900 });
  await doc.locator('[data-testid=review-sign]:not([disabled])').click(); await ask.waitFor();
  check(await ask.locator('[aria-pressed=true]').count() === 0 && !/not said/.test(await doc.locator('[data-testid=sign-dialog]').innerText()), 'a dictated drug is offered, never chosen, and the window does not claim it was not said');
  await doc.keyboard.press('Tab'); check(await doc.evaluate(() => document.activeElement.dataset.testid) === 'confirm-sign', 'Sign is still the first Tab stop');
  await shot(doc, 'treatments_sign');
  const eylea = ask.locator('button', { hasText: 'aflibercept' }).first();
  await eylea.dblclick(); check(await eylea.getAttribute('aria-pressed') === 'true', 'a double press is one answer');
  await eylea.click(); check(await eylea.getAttribute('aria-pressed') === 'false' && /No answer/.test(await doc.locator('[data-testid=sign-asks]').innerText()), 'pressed again, the answer is taken back');
  await ask.locator('button', { hasText: 'Another' }).click(); await ask.locator('input').fill('ranibizumab');
  await eylea.click(); await doc.click('[data-testid=confirm-sign]'); await doc.waitForSelector('[data-testid=action-signed]');
  check(/aflibercept/.test(await doc.locator('[data-testid=signed-treatment]').innerText()) && /^OD aflibercept/.test((await chart())[0]) && await asked() === 0, 'the last answer is signed and on the chart, and nobody is asked again');
  check(/67028/.test(await doc.locator('[data-testid=signed-codes]').innerText()), 'the signed note shows every code billed');

  // ---- a planned injection is not a given one
  const E3 = await visit('Macula subretinal fluid OD. Assessment: wet AMD OD. Plan: inject faricimab OD next week. Return in 6 weeks.');
  await doc.goto(`${WEB}/visit?id=${E3}`); await doc.waitForSelector('[data-testid=workspace]'); await doc.waitForSelector('[data-testid=ctx-treatments]');
  check(await doc.locator('[data-testid=done-today]').count() === 0, 'a planned injection is not shown as done');
  await t.goto(`${WEB}/patient?id=${P}`); await box.waitFor(); await shot(t, 'treatments_chart');
  await browser.close(); console.log(`ALL OK (${count} checks)`);
})().catch((e) => { console.error(e); process.exit(1); });
