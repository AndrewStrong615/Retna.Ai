// The patient's chart between visits, on the REAL stack (next start + FastAPI + PostgreSQL), workspace flag ON (run by the flagged step of
// ehr-ci.yml): a signed visit changes the medication list exactly as the signing dialog says, a stop only when the physician answers.
//   NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_REBUILD=1 E2E_SCRIPTS=chart_real.js bash e2e/real_stack.sh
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
  const prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example');
  const last = 'Chart' + crypto.randomBytes(3).toString('hex');
  const P = (await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Mina', last_name: last, dob: '1950-02-02' } })).patient_id;
  const med = (name, eye, sig) => api(`/patients/${P}/medications`, { token: tech, body: { name, eye, sig } });
  await med('timolol 0.5%', 'OU', 'once daily'); await med('latanoprost', 'OU', 'qhs'); await med('brimonidine', 'OU', 'tid');
  const visit = async (transcript) => {
    const E = (await api('/encounters', { token: prov, body: { patient_id: P } })).encounter_id;
    await api(`/encounters/${E}/process`, { token: prov, body: { transcript } });
    return E;
  };
  const list = async () => (await api(`/patients/${P}`, { token: prov })).medications.filter((m) => m.status === 'active').map((m) => `${m.name} ${m.eye} ${m.sig}`).sort();

  // ---- a changed dose, a stop in one eye, a stop left unanswered
  const E1 = await visit('Lens OS 2+ NS. Assessment: cataract OS. Plan: start timolol 0.5% OU twice a day. Stop latanoprost left eye. Stop brimonidine. Return 1 year.');
  const doc = await signIn(browser, 'provider@demo.example');
  await doc.goto(`${WEB}/visit?id=${E1}`); await doc.waitForSelector('[data-testid=workspace]');
  await confirmAll(doc);
  await doc.locator('[data-testid=review-sign]:not([disabled])').click();
  const sum = doc.locator('[data-testid=sum-meds]'), asks = doc.locator('[data-testid=sign-asks]'), q = (name) => asks.locator('[data-testid=med-question]', { hasText: name });
  await q('latanoprost').waitFor();
  check(/timolol 0.5% OU once daily/.test(await sum.innerText()) && /timolol 0.5% OU twice a day/.test(await sum.innerText()), 'the signing dialog shows the old and the new directions');
  await doc.keyboard.press('Tab');
  check(await doc.evaluate(() => document.activeElement.dataset.testid) === 'confirm-sign', 'Sign is still the first Tab stop, never an answer about a drug');
  await doc.keyboard.press('Tab'); await doc.keyboard.press('Tab');
  check(await asks.evaluate((x) => x.contains(document.activeElement)), 'the answers are reached with Tab after it');
  check(await asks.locator('[aria-pressed=true]').count() === 0, 'no stop is answered in advance');
  check(/No answer: staff will ask you later/.test(await asks.innerText()), 'and the window says what happens to a question left open');
  await q('latanoprost').locator('button', { hasText: 'Stop OS, OD goes on' }).click();
  check(/1 without an answer: staff will ask you later/.test(await asks.innerText()), 'one answered, one still open: it says so');
  if (process.env.E2E_SHOTS) { require('fs').mkdirSync(process.env.E2E_SHOTS, { recursive: true }); await doc.screenshot({ path: process.env.E2E_SHOTS + '/chart_sign_dialog.png' }); }
  await pressSign(doc); await doc.waitForSelector('[data-testid=action-signed]');
  check(JSON.stringify(await list()) === JSON.stringify(['brimonidine OU tid', 'latanoprost OD qhs', 'timolol 0.5% OU twice a day']), 'the list is exactly what the dialog said');
  const tasks = (await api('/tasks', { token: tech })).filter((t) => t.patient_id === P);
  check(tasks.some((t) => t.kind === 'clinical' && /is it stopped\? brimonidine/.test(t.title)) && tasks.some((t) => t.kind === 'rx' && /CHANGED, it replaces: timolol 0.5% OU once daily/.test(t.detail)), 'staff get the unanswered stop and the changed prescription');

  // ---- the technician finds out the patient quit: with a reason, and the physician sees it at the next visit
  const t = await signIn(browser, 'technician@demo.example');
  await t.goto(`${WEB}/patient?id=${P}`);
  t.once('dialog', (d) => d.accept('burns, she quit'));
  await t.locator('.lists .item', { hasText: 'brimonidine' }).locator('button', { hasText: 'Stop' }).click();
  await t.locator('.lists .item.struck', { hasText: 'burns, she quit' }).waitFor();
  // typed into the wrong chart: a button of its own, because no reading of the reason can tell it from a real stop
  await api(`/patients/${P}/medications`, { token: tech, body: { name: 'digoxin', eye: 'NA', sig: 'daily' } }); await t.reload();
  t.once('dialog', (d) => d.accept("another patient's"));
  await t.locator('.lists .item', { hasText: 'digoxin' }).locator('button', { hasText: 'Entered by mistake' }).click();
  await t.locator('.lists .item.struck', { hasText: 'digoxin' }).waitFor();
  const off = (await api(`/patients/${P}`, { token: tech })).medications;
  check(off.find((m) => m.name === 'digoxin').mistake === true && off.find((m) => /brimonidine/.test(m.name) && m.status === 'stopped').mistake === false, 'a medicine of another patient is told apart from one that was stopped');
  const E2 = await visit('Lens OS 2+ NS. Assessment: cataract OS. Plan: Return 1 year.');
  await doc.goto(`${WEB}/visit?id=${E2}`); await doc.waitForSelector('[data-testid=ctx-stopped]');
  check(/brimonidine[\s\S]*burns, she quit/.test(await doc.locator('[data-testid=ctx-stopped]', { hasText: 'brimonidine' }).innerText()), 'the next visit shows what was stopped and why');

  // ---- the list changes while the dialog is open: nothing is signed over it
  const E3 = await visit('Lens OS 2+ NS. Assessment: cataract OS. Plan: Stop timolol. Return 1 year.');
  await doc.goto(`${WEB}/visit?id=${E3}`); await doc.waitForSelector('[data-testid=workspace]'); await confirmAll(doc);
  await doc.locator('[data-testid=review-sign]:not([disabled])').click(); await q('timolol').waitFor();
  await med('aspirin', 'NA', 'daily');
  await q('timolol').locator('button', { hasText: 'Take it off the list' }).click();
  await pressSign(doc); await doc.waitForSelector('text=changed by someone else');
  check((await list()).length === 3 && (await api(`/encounters/${E3}`, { token: prov })).status !== 'signed', 'a list changed meanwhile: nothing is signed');
  await doc.locator('[data-testid=review-sign]:not([disabled])').click(); await q('timolol').locator('button', { hasText: 'Take it off the list' }).click();
  await pressSign(doc); await doc.waitForSelector('[data-testid=action-signed]');
  check(!(await list()).some((m) => /timolol/.test(m)), 'signed again with the list as it is now');
  // ---- words that name no line: which one is meant?
  const E4 = await visit('Lens OS 2+ NS. Assessment: cataract OS. Plan: Stop the glaucoma drop. Return 1 year.');
  await doc.goto(`${WEB}/visit?id=${E4}`); await doc.waitForSelector('[data-testid=workspace]'); await confirmAll(doc);
  await doc.locator('[data-testid=review-sign]:not([disabled])').click(); const un = doc.locator('[data-testid=med-unclear]'); await un.waitFor();
  await un.locator('.row', { hasText: 'latanoprost' }).locator('button', { hasText: 'Take it off the list' }).click(); await un.locator('button', { hasText: 'That is all it means' }).click();
  if (process.env.E2E_SHOTS) await doc.screenshot({ path: process.env.E2E_SHOTS + '/chart_unclear.png' });
  await pressSign(doc); await doc.waitForSelector('[data-testid=action-signed]');
  check(JSON.stringify(await list()) === JSON.stringify(['aspirin NA daily']) && !(await api('/tasks', { token: tech })).some((x) => x.patient_id === P && /which medication/.test(x.title)), 'a stop that names no line is answered in the dialog');
  // ---- the chart over time: an eye that was not measured is a gap, an amendment is seen at the next visit, a problem ends with a reason
  const measured = async (vitals) => {
    const E = await visit('Lens OS 2+ NS. Assessment: cataract OS. Plan: Return 1 year.');
    await api(`/encounters/${E}/findings`, { token: tech, method: 'PUT', body: vitals });
    await doc.goto(`${WEB}/visit?id=${E}`); await doc.waitForSelector('[data-testid=workspace]'); await confirmAll(doc);
    await doc.locator('[data-testid=review-sign]:not([disabled])').click(); await pressSign(doc); await doc.waitForSelector('[data-testid=action-signed]');
    return E;
  };
  const A = await measured({ iop_od: 24, iop_os: 18, va_cc_od: '20/40' }); await measured({ iop_os: 17, va_cc_os: '20/25' });
  await api(`/encounters/${A}/amend`, { token: prov, body: { text: 'Pressure OD was 14, not 24.' } });
  await t.goto(`${WEB}/patient?id=${P}`); await t.waitForSelector('[data-testid=vision]');   // everyone but the physician: the chart as it was
  const svg = await t.locator('svg[aria-label^="Eye pressure"]').getAttribute('aria-label');
  check(/OD 24 OS 18/.test(svg) && /OD not measured OS 17/.test(svg) && await t.locator('[data-testid=iop-od] line').count() === 1 && await t.locator('[data-testid=iop-os] line').count() === 2, 'an eye that was not measured is a gap in the pressures, not a zero');
  check(/20\/40/.test(await t.locator('[data-testid=vision]').innerText()) && /20\/25/.test(await t.locator('[data-testid=vision]').innerText()) && /amended after signing/.test(await t.locator('body').innerText()), 'vision over time, with the amended visit marked');
  check(await t.locator('[data-testid=doctor-chart]').count() === 0 && /claim/.test(await t.locator('main').innerText()) && await t.locator('.lists').getByRole('button', { name: 'Add', exact: true }).count() === 3, 'the technician keeps the whole chart as it was, claims and buttons included');

  // given today by the clinic's day, read on a computer whose clock is still on yesterday (another time zone): it must not vanish
  await api(`/patients/${P}/treatments`, { token: tech, body: { name: 'Intravitreal injection', eye: 'OS', drug: 'aflibercept (Eylea)', done_on: (await api(`/patients/${P}`, { token: tech })).today } });
  await api(`/patients/${P}`, { token: prov, method: 'PATCH', body: { phone: '+1 (312) 555-0100 ext. 4411' } });
  await doc.clock.setFixedTime(new Date(Date.now() - 864e5));
  await doc.goto(`${WEB}/patient?id=${P}`); await doc.locator('[data-testid=doctor-chart]').waitFor();
  check(/Left eye: last injection today/.test(await doc.locator('[data-testid=ctx-treatments]').innerText()) && !/-\d+ days? ago/.test(await doc.locator('[data-testid=doctor-chart]').innerText()), "days are counted from the clinic's day, not this computer's: today's injection is there");
  await doc.clock.setFixedTime(new Date());
  // ---- the physician's chart: the medical story first, nothing about claims, and nothing lost
  await doc.setViewportSize({ width: 1440, height: 900 });
  await doc.goto(`${WEB}/patient?id=${P}`); const chart = doc.locator('[data-testid=doctor-chart]'); await chart.waitFor();
  const bottom = async (sel) => { const b = await chart.locator(sel).first().boundingBox(); return b.y + b.height; };
  check(await bottom('.known3') < 900 && await bottom('[data-testid=measurements]') < 900 && await bottom('.last') < 900 && /Plan Return 1 year/.test(await chart.locator('.last').innerText()), "the first screen: allergies, medications, problems, the numbers per eye and the last visit's plan");
  const [od, os] = await chart.locator('.eyecard').allInnerTexts();
  check(!/\b24\b/.test(os) && /17/.test(os) && !/17/.test(od) && /Measured/.test(await chart.locator('[data-testid=as-of]').innerText()), 'the numbers of the last measured visit, each with its own eye, and their date');
  await chart.locator('summary', { hasText: 'All numbers, 2 visits' }).click();
  const numbers = await chart.locator('[data-testid=numbers] tbody tr').evaluateAll((trs) => trs.map((r) => [...r.cells].map((c) => c.textContent)));
  check(JSON.stringify(numbers.map((r) => r.slice(1))) === JSON.stringify([['–', '–', '–', '–', '20/25', '17'], ['–', '20/40', '24', '–', '–', '18']]) && !/\*/.test(numbers[0][0]) && /\*/.test(numbers[1][0]), 'every number of every visit under its eye, what was not measured left open, the amended visit marked');
  const visits = await chart.locator('[data-testid=visits]').innerText(), signedVisits = (await api(`/patients/${P}`, { token: prov })).encounters.length;
  check((await chart.locator('[data-testid=visits] .visit').allInnerTexts()).filter((x) => /^\S+ \d+\s+cataract OS/.test(x)).length === 5, 'every visit says its own assessment, also when it is the same as the one before');
  check(await chart.locator('[data-testid=visits] .visit > a').count() === signedVisits && /Amended .*Pressure OD was 14, not 24\./.test(visits), 'one row per visit, with what was added to its note later');
  check(!/claim|payer|insurance/i.test(await chart.innerText()), 'no billing in the medical story');
  await doc.locator('[data-testid=fold-rest] > summary').click();
  check(/claim · Claim \$/.test(await doc.locator('[data-testid=fold-rest]').innerText()), 'and it is one press away');
  check(await chart.locator('.lists button').count() === 0, 'no rare buttons while reading');
  const pencil = chart.getByRole('button', { name: 'Edit allergies, medications and problems' }); await pencil.click();
  await chart.locator('.lists button', { hasText: 'Add' }).first().click(); await chart.locator('.lists input').first().fill('late');
  const shut = chart.getByRole('button', { name: 'Done editing allergies, medications and problems' });
  doc.once('dialog', (d) => d.dismiss()); await shut.click();
  check(await chart.locator('.lists input').first().inputValue() === 'late', 'an entry half typed is not thrown away without asking');
  // a save that is slow and then fails: Done waits for it, and the error is seen
  await doc.route('**/api/patients/*/allergies', async (r) => { await sleep(700); await r.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"not saved"}' }); });
  await chart.locator('.lists button', { hasText: /^Save$/ }).click();
  const said = []; doc.once('dialog', (d) => { said.push(d.message()); d.dismiss(); }); await shut.click();
  check(/Still being saved/.test(said.join()) && await chart.locator('.lists input').first().isDisabled(), 'Done while it is being saved says so, and nothing can be typed into it meanwhile');
  await chart.locator('.lists .bad').filter({ hasNotText: /allerg/i }).first().waitFor(); check(await chart.locator('.lists input').first().inputValue() === 'late', 'a failed save is seen and the words are still there'); await doc.unroute('**/api/patients/*/allergies');
  doc.once('dialog', (d) => d.accept()); await shut.click(); await pencil.click();
  await chart.getByRole('button', { name: 'Edit treatments' }).click(); await chart.locator('button', { hasText: 'Add an earlier one' }).click(); await chart.getByRole('button', { name: 'Done editing treatments' }).click();
  check(await chart.getByRole('button', { name: 'Edit treatments' }).count() === 1, 'nothing typed: nothing asked');
  const cataract = doc.locator('.lists .item', { hasText: 'H25.12' }); doc.once('dialog', (d) => d.accept('cataract removed elsewhere'));
  await cataract.locator('button', { hasText: 'Resolved' }).click(); await doc.locator('.lists .item.struck', { hasText: 'cataract removed elsewhere' }).waitFor();
  await shut.click(); check(!/removed elsewhere/.test(await chart.innerText()) && await chart.locator('summary', { hasText: /1 ended/ }).count() === 1 && (await chart.innerText()).match(/Stopped: (.*)/)[1].split(/, | · /).sort().join() === '1 changed,1 entered by mistake,brimonidine OU,latanoprost OD,latanoprost OU,timolol 0.5% OU', 'read again: what has ended is folded, not gone, and a stopped drug keeps its name and eye, one that was only changed is not called stopped');
  await doc.setViewportSize({ width: 390, height: 844 }); check(await doc.evaluate(() => document.documentElement.scrollWidth) <= 390, 'a phone shows the whole width'); await doc.setViewportSize({ width: 1440, height: 900 });
  if (process.env.E2E_SHOTS) await doc.screenshot({ path: process.env.E2E_SHOTS + '/chart_page.png', fullPage: true });
  const E7 = await visit('Lens OS clear. Assessment: dry eye OU. Plan: Return 1 year.');
  await doc.goto(`${WEB}/visit?id=${E7}`); await doc.waitForSelector('[data-testid=context]');
  const seen = await doc.locator('[data-testid=context]').innerText();
  check(!/H25\.12/.test(seen), 'a resolved problem is off the next visit');
  await browser.close(); console.log(`ALL OK (${count} checks)`);
})().catch((e) => { console.error(e); process.exit(1); });
