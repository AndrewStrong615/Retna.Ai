// One chart per person, and no doctor booked twice in silence, on the REAL stack (next start + FastAPI + PostgreSQL; run by e2e/real_stack.sh).
// Before 2026-12-23 "Grace Okafor", a phone number or 01/22/1960 found nobody, one wrong digit in a birthday made a second chart without the
// allergies, a wrong name could not be corrected, and two patients could get one doctor's 10:20 without a word.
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
const secrets = {}, users = {};
function own(seeded, name) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  const key = seeded + (name || '');
  if (!users[key]) {
    const email = `fd-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, ${name ? lit(name) : 'full_name'}, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[key] = email; secrets[email] = secret;
  }
  return users[key];
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text();
  if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
const letters = (n) => Array.from(crypto.randomBytes(n), (b) => 'abcdefghijklmnop'[b % 16]).join('');
const shot = (page, name) => process.env.E2E_SHOTS && page.screenshot({ path: `${process.env.E2E_SHOTS}/front-desk-${name}.png` });

(async () => {
  const adams = 'Dr. Adams ' + letters(4), baker = 'Dr. Baker ' + letters(4);
  const emailA = own('provider@demo.example', adams), emailB = own('provider@demo.example', baker), deskMail = own('frontdesk@demo.example'), techMail = own('technician@demo.example');
  const signInApi = async (email) => { const r = await api('/auth/login', { body: { email, password: PASSWORD } });
    return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token; };
  const [desk, tech] = [await signInApi(deskMail), await signInApi(techMail)];
  const doctors = await api('/providers', { token: desk }), A = doctors.find((d) => d.full_name === adams).user_id, B = doctors.find((d) => d.full_name === baker).user_id;
  // Grace, with a sulfa allergy, seen by Dr. Adams; the phone and birthday belong to this run only
  const last = 'Okafor' + letters(4), phone = `(469) 555-${String(crypto.randomInt(1000, 9999))}`, first = 'Grace' + letters(3), cap = (s) => s[0].toUpperCase() + s.slice(1);
  const G = await api('/patients?confirm_new=true', { token: desk, body: { first_name: first, last_name: last, dob: '1960-01-22', sex: 'F', phone } });
  await api(`/patients/${G.patient_id}/allergies`, { token: tech, body: { substance: 'sulfa' } });
  const at = (n, t) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10) + 'T' + t;
  await api('/appointments', { token: desk, body: { patient_id: G.patient_id, provider_id: A, starts_at: at(-30, '10:00:00Z'), reason: 'cataract check' } });

  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1366, height: 900 }, timezoneId: 'UTC', deviceScaleFactor: process.env.E2E_SHOTS ? 2 : 1 })).newPage(); page.setDefaultTimeout(15000);
  page.on('pageerror', (e) => { throw e; });
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', deskMail); await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")'); await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[deskMail]));
  await page.click('button:has-text("Sign in")'); await page.waitForURL(/schedule/);

  // ---------- one search box ----------
  await page.goto(WEB + '/patients');
  const box = page.locator('[aria-label="Search patients"]'), hit = page.locator('.picker .li', { hasText: last });
  const seven = phone.replace(/\D/g, '').slice(3);
  for (const q of [`${first} ${last}`, `${last}, ${first}`, last.slice(2).toUpperCase(), phone, phone.replace(/\D/g, ''), seven, `1/22/1960 ${last}`, `01-22-1960 ${first}`]) {
    await box.fill(''); await page.waitForFunction(() => !document.querySelector('.picker .li')); await box.fill(q); await hit.first().waitFor();
  }
  check((await hit.first().innerText()).includes('01/22/1960') && (await hit.first().innerText()).includes(phone), 'found by name in any order, part of a name, phone and birthday; the row shows both');
  await shot(page, 'search');
  // an answer that comes late never stands under newer words
  await page.route('**/api/patients/search', async (route) => { if (JSON.parse(route.request().postData()).q === last) await new Promise((r) => setTimeout(r, 1500)); await route.continue(); });
  await box.fill(last); await page.waitForTimeout(400); await box.fill('Zzqx' + letters(5)); await page.waitForSelector('text=No match'); await page.waitForTimeout(1500);
  check(!(await hit.count()), 'a slow answer to earlier words does not replace the newer one');
  await page.unroute('**/api/patients/search');
  await page.route('**/api/patients/search', async (route) => { await new Promise((r) => setTimeout(r, 1200)); await route.continue(); });
  await box.fill(last); await page.waitForSelector('text=Searching…'); await hit.first().waitFor(); await box.fill(last.slice(0, -1));
  check(await hit.first().isDisabled() && await page.locator('text=Searching…').count() === 1, 'while newer words are being looked up the older rows cannot be pressed');
  await page.unroute('**/api/patients/search');
  // Ctrl K: Enter pressed before the answer opens the patient that was asked for
  await page.keyboard.press('Control+k'); await page.locator('.palette input').fill(phone); await page.keyboard.press('Enter');
  await page.waitForURL((u) => u.search.includes(G.patient_id)); check(true, 'Ctrl K finds the phone number, Enter opens that chart');
  const twin = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Aaron', last_name: last, dob: '1933-03-04' } });
  await page.keyboard.press('Control+k'); await page.locator('.palette input').fill(last); await page.keyboard.press('Enter'); await page.locator('.palette button', { hasText: 'Aaron' }).waitFor(); await page.waitForTimeout(400);
  check(page.url().includes(G.patient_id) && await page.locator('.palette').count() === 1, 'two people fit: Enter pressed before the answer opens neither'); await page.keyboard.press('Escape');
  await page.keyboard.press('Control+k'); await page.locator('.palette input').fill(`Aaron M ${last}`); await page.keyboard.press('Enter'); await page.locator('.palette button', { hasText: 'Aaron' }).waitFor(); await page.waitForTimeout(400);
  check(page.url().includes(G.patient_id), 'nor one whose chart does not hold the middle initial that was typed'); await page.keyboard.press('Escape');
  await page.route('**/api/patients/search', (route) => route.abort()); await page.keyboard.press('Control+k'); await page.locator('.palette input').fill(last);
  await page.waitForSelector('text=did not answer'); check(!(await page.locator('.palette >> text=No match').count()), 'a search that failed is not "No match"'); await page.keyboard.press('Escape'); await page.unroute('**/api/patients/search');

  // ---------- the question before a second chart ----------
  await page.goto(WEB + '/patients'); await box.fill(`${first} ${last.slice(0, -1)} 1/12/1960`); await page.waitForSelector('text=No match');
  await page.click('button:has-text("New patient")');
  check(await page.getByLabel('First name').inputValue() === cap(first) && await page.getByLabel('Date of birth').inputValue() === '1960-01-12', 'what was typed into the search starts the form');
  await page.click('button:text-is("Register")');
  const near = page.locator('[data-testid=near-matches]'); await near.waitFor();
  check((await near.innerText()).includes(last) && (await near.innerText()).includes('birthday almost the same'), 'a wrong digit and a missing letter: "Is it one of these?", with why');
  await shot(page, 'near-match');
  await page.getByLabel('Date of birth').fill('1960-01-21'); check(!(await near.count()), 'other details: the question is asked anew');
  await page.click('button:text-is("Register")'); await near.waitFor(); await near.locator('.row', { hasText: last }).locator('button').click();
  await page.waitForURL((u) => u.search.includes(G.patient_id)); await page.waitForSelector('.chip.bad:has-text("sulfa")');
  check((await api('/patients/search', { token: desk, body: { q: first } })).length === 1, 'the chart on file is used, with its allergy; no second one was made');
  // "None of these" pressed while another desk makes the same chart: asked again, with the new one
  await page.goto(WEB + '/patients'); await box.fill(`${first} ${last} 1/23/1960`); await page.waitForSelector('text=No match'); await page.click('button:has-text("New patient")');
  await page.click('button:text-is("Register")'); await near.waitFor(); const rows = await near.locator('.row').count();
  await api('/patients?confirm_new=true', { token: desk, body: { first_name: first, last_name: last, dob: '1960-01-24', phone: '972-555-0001' } });
  await near.locator('button:has-text("None of these")').click(); await page.waitForFunction((n) => document.querySelectorAll('[data-testid=near-matches] .row').length > n, rows);
  check((await near.innerText()).includes('01/24/1960'), 'a chart made meanwhile is a new question, not covered by the earlier no');
  let asked = 0; page.on('dialog', (d) => { asked++; return d.accept(); });
  await page.getByLabel('Phone', { exact: true }).fill('1'); await page.locator('a[href*="/schedule"]').first().click(); await page.waitForURL(/schedule/); check(asked === 1, 'leaving with a half typed registration asks once');
  await page.goto(WEB + '/patients'); await page.click('button:has-text("New patient")');
  const husband = { 'First name': 'Bartholomew', 'Last name': last, 'Date of birth': '1957-08-30', Phone: phone };
  for (const [k, v] of Object.entries(husband)) await page.getByLabel(k, { exact: true }).fill(v);
  await page.click('button:text-is("Register")'); await page.waitForURL(/patient\?id=/); check(!page.url().includes(G.patient_id), 'her husband, same name and phone, is registered without a question');

  // ---------- correcting a name ----------
  await page.goto(WEB + '/patient?id=' + G.patient_id); await page.click('button:has-text("Edit details")');
  const box2 = page.locator('[data-testid=details]'), save = box2.locator('button.primary:text-is("Save")'), married = 'Vandermeer' + letters(4);
  await box2.getByLabel('Last name').fill(married); check(await save.isDisabled(), 'a name is not changed without a reason');
  await box2.getByLabel('Why is this changed?').fill('Name changed (marriage)'); await box2.getByLabel('City').fill('Frisco'); await shot(page, 'correct'); await save.click();
  await page.waitForSelector(`h1:has-text("${married}")`); const kept = page.locator('[data-testid=corrections]');
  check((await kept.innerText()).includes(`${first} ${last}`) && (await kept.innerText()).includes('marriage') && (await page.locator('text=City: Frisco').count()) === 1, 'corrected in one step with the rest; the old name stays on the chart');
  await shot(page, 'corrected');
  await page.goto(WEB + '/patients'); await box.fill(last); await page.locator('.picker .li', { hasText: married }).waitFor();
  check((await page.locator('.picker .li', { hasText: married }).innerText()).includes('formerly'), 'she is still found by her old name');
  await page.goto(WEB + '/patient?id=' + G.patient_id); await page.click('button:has-text("Edit details")');
  await box2.getByLabel('First name').fill('Wilhelmina'); await box2.getByLabel('Last name').fill('Zwick'); await box2.getByLabel('Date of birth').fill('1988-05-06'); await box2.getByLabel('Why is this changed?').fill('wrong patient'); await save.click();
  await page.waitForSelector('[data-testid=look-again]'); check((await page.locator('[data-testid=look-again]').innerText()).includes('somebody else'), 'turning the chart into another person is questioned');
  await box2.locator('button:text-is("Cancel")').click(); await page.reload(); await page.waitForSelector(`h1:has-text("${married}")`);

  // the save arrived, its answer did not: the chart is asked, and nothing is left hanging
  await page.click('button:has-text("Edit details")'); await box2.getByLabel('First name').fill(first + 'a'); await box2.getByLabel('Why is this changed?').fill('misspelled');
  let saved = 'no request came';   // this step failed twice on GitHub without a word about why: now it says what the server answered and what the page showed
  await page.route('**/correct', async (route) => { const r = await route.fetch(); saved = `${r.status()} ${await r.text()}`; await route.abort(); }, { times: 1 }); await save.click();
  await page.waitForSelector(`h1:has-text("${first}a")`).catch(async (e) => { console.log('server:', saved, '| page:', await page.locator('main, body').first().innerText()); throw e; });
  check(saved.startsWith('200'), 'the correction reached the server'); check(!(await box2.count()) && !(await page.locator('.bad[role=alert]').count()), 'a correction whose answer was lost is seen to be saved');
  // someone else corrects the name while this form is open: both are shown, what was typed stays
  await page.click('button:has-text("Edit details")'); await box2.getByLabel('Last name').fill(married + 'x'); await box2.getByLabel('Why is this changed?').fill('read from the ID');
  const wasNow = { first_name: first + 'a', last_name: married, dob: '1960-01-22', sex: 'F' };
  await api(`/patients/${G.patient_id}/correct`, { token: desk, body: { ...wasNow, last_name: married + 'y', was: wasNow, reason: 'other desk', confirm: true } }); await save.click();
  await page.waitForSelector('text=On file now'); check((await box2.innerText()).includes(married + 'y') && await box2.getByLabel('Last name').inputValue() === married + 'x', 'a correction made meanwhile is named, the typed one stays');
  await save.click(); await page.waitForSelector(`h1:has-text("${married}x")`); check(true, 'and can then be saved');

  // ---------- booking ----------
  const holidays = (await api('/clinic/hours', { token: desk })).holidays.map((x) => x.day);   // a working day: a holiday would be named beside the time
  const day = (() => { const d = new Date(Date.now() + 40 * 864e5); while ([0, 6].includes(d.getUTCDay()) || holidays.includes(d.toISOString().slice(0, 10))) d.setUTCDate(d.getUTCDate() + 1); return d.toISOString().slice(0, 10); })();
  const other = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Ottokar', last_name: 'Quast' + letters(5), dob: '1941-06-07' } });
  await api('/appointments', { token: desk, body: { patient_id: other.patient_id, provider_id: A, starts_at: day + 'T09:00:00Z', reason: 'pressure check' } });
  await page.goto(WEB + '/schedule'); await page.fill('input[aria-label=Day]', day); await page.locator('tr', { hasText: other.last_name }).waitFor();
  check((await page.locator('tr', { hasText: other.last_name }).innerText()).includes(adams), "every row names its doctor");
  await page.getByLabel('Doctor', { exact: true }).selectOption(B); check(!(await page.locator('tr', { hasText: other.last_name }).count()), "one doctor's day on its own"); await page.getByLabel('Doctor', { exact: true }).selectOption('');
  const pick = async (words) => { await page.click('button:has-text("+ Book appointment")'); await box.fill(words); await page.locator('.picker .li', { hasText: married }).click(); };
  const when = page.locator('input[type=datetime-local]'), hint = page.locator('[data-testid=booked-then]'), bookIt = page.locator('.card button.primary:text-is("Book")');
  await page.route('**/api/appointments?day=*', async (route) => { await new Promise((r) => setTimeout(r, 900)); await route.continue(); });
  await pick(phone); await page.waitForSelector('text=Looking for the first free time'); check(await bookIt.isDisabled(), 'nothing can be booked before the free time is known');
  await page.waitForFunction((v) => document.querySelector('input[type=datetime-local]')?.value === v, `${day}T09:20`);
  await page.unroute('**/api/appointments?day=*');
  check(await page.getByLabel('Provider').inputValue() === A, 'her own doctor and the first free time of that day are filled in');
  await when.fill('2024-01-05T10:00'); check((await hint.innerText()).includes('This day is over') && await bookIt.isDisabled(), 'a day that is over cannot be booked');
  await page.route('**/api/appointments?day=*', (route) => route.abort()); await when.fill(`${day.slice(0, 8)}28T10:00`); await page.waitForSelector('text=Could not check who'); check(await bookIt.isEnabled(), 'without the list of that day it says so, and booking still works');
  await page.unroute('**/api/appointments?day=*');
  await when.fill(`${day}T09:10`); await page.waitForSelector('[data-testid=booked-then]:has-text("Ottokar")');
  check((await hint.innerText()).includes('9:00'), 'a time that is taken says who has it'); await shot(page, 'taken');
  await page.click('.card button.primary:text-is("Book")'); const said = page.locator('.msg', { hasText: 'That time is shared' }); await said.waitFor();
  check((await said.innerText()).includes('Ottokar') && (await said.innerText()).includes(adams), 'and it is booked all the same, said once more'); await shot(page, 'schedule');
  // moving her: her own appointment is not in her way; another doctor is free
  await page.locator('tr', { hasText: married }).locator('button:text-is("Move")').click(); await hint.waitFor();
  check((await when.inputValue()) === `${day}T09:10` && !(await hint.innerText()).includes(first), 'moving keeps the time until another is chosen, and she is not in her own way');
  await page.getByLabel('Provider').selectOption(B); check(!(await hint.innerText()).includes('Ottokar'), 'the other doctor is free then');
  await page.getByLabel('Doctor', { exact: true }).selectOption(A); await page.click('.card button.primary:text-is("Move")'); await page.locator('.msg.ok', { hasText: 'Moved' }).waitFor();
  check((await page.locator('tr', { hasText: married }).innerText()).includes(baker), 'the row just moved is never hidden by the filter');
  // a full day goes on to the next one with a free time
  for (let i = 0; i < 24; i++) await api('/appointments?confirm_second=true', { token: desk, body: { patient_id: other.patient_id, provider_id: B, starts_at: `${day}T${String(9 + Math.floor(i / 3)).padStart(2, '0')}:${String((i % 3) * 20).padStart(2, '0')}:00Z` } });
  await page.click('button:has-text("+ Book appointment")'); await box.fill(married); await page.locator('.picker .li', { hasText: married }).click(); await page.getByLabel('Provider').selectOption(B);
  await page.waitForFunction((d) => { const v = document.querySelector('input[type=datetime-local]').value; return v.slice(0, 10) > d && ![0, 6].includes(new Date(v.slice(0, 10) + 'T12:00Z').getUTCDay()); }, day);
  await page.waitForSelector('[data-testid=booked-then]:has-text("First free time after")'); check((await when.inputValue()).endsWith('T09:00') && await bookIt.isEnabled(), 'a full day goes on to the next working day, and says so');
  await page.setViewportSize({ width: 390, height: 800 }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'on a phone the page is not wider than the screen'); await shot(page, 'phone');
  await browser.close();
  console.log(`PASS front_desk_real (${count} checks)`);
})().catch((e) => { console.error(e); process.exit(1); });
