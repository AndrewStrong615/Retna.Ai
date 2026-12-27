// Real-stack check of the opening hours: the administrator enters hours, lunch, visit lengths, closed days, holidays and a doctor's day away; the booking form
// and the follow-ups offer only times inside them, another time can still be booked and says why it is unusual, and patients who were booked before a day was
// closed are listed for the front desk to move or to keep. Synthetic patients only; the clinic's hours are taken off again at the end.
// Run: E2E_REBUILD=1 E2E_SCRIPTS=hours_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen, pressSign } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234';
const users = {}, secrets = {}, lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const psql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
function own(role, name) {   // a fresh copy of a seeded account with a known TOTP secret
  const email = `hours-${crypto.randomBytes(3).toString('hex')}-${role}@demo.example`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  psql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
    SELECT clinic_id, ${lit(email)}, ${name ? lit(name) : 'full_name'}, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  secrets[email] = secret; return (users[role] ??= email) && email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
const signInApi = async (email) => { const r = await api('/auth/login', { body: { email, password: PASSWORD } }); return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token; };
const plus = (d, n) => { const x = new Date(`${d}T12:00:00Z`); x.setUTCDate(x.getUTCDate() + n); return x.toISOString().slice(0, 10); };
const shot = (page, name) => process.env.E2E_SHOTS && page.screenshot({ path: `${process.env.E2E_SHOTS}/hours-${name}.png`, fullPage: true });
const reset = () => psql("UPDATE clinics SET hours = NULL; DELETE FROM closures; UPDATE appointments SET closed_ok = '{}'");

(async () => {
  const tag = Array.from(crypto.randomBytes(4), (b) => 'abcdefghijklmnop'[b % 16]).join(''), adams = 'Dr. Hours ' + tag, baker = 'Dr. Holiday ' + tag;
  const mailA = own('provider', adams), mailB = own('provider', baker), admin = own('admin'), deskMail = own('frontdesk');
  const desk = await signInApi(deskMail), prov = await signInApi(mailB);
  const doctors = await api('/providers', { token: desk }), A = doctors.find((d) => d.full_name === adams).user_id, B = doctors.find((d) => d.full_name === baker).user_id;
  // a Monday about five weeks ahead, with nobody booked by this script yet
  let mon = new Date(Date.now() + 33 * 864e5).toISOString().slice(0, 10); while (new Date(`${mon}T12:00Z`).getUTCDay() !== 1) mon = plus(mon, 1);
  const holidays = (await api('/clinic/hours', { token: desk })).holidays.map((x) => x.day);      // nothing is filled in on a US holiday: two weeks without one
  while (holidays.some((x) => x >= mon && x <= plus(mon, 14))) mon = plus(mon, 7);
  const person = async (first) => api('/patients?confirm_new=true', { token: desk, body: { first_name: first, last_name: `Zeit${tag}${first.toLowerCase()}`, dob: '1950-01-02', phone: '214-555-0199' } });
  // What the scripts before this one booked for today stands on the same list when today is a Saturday or Sunday, and the list shows five rows at first
  psql("UPDATE appointments SET status = 'cancelled' WHERE status = 'scheduled' AND starts_at >= now()");
  const anna = await person('Anna'), berta = await person('Berta'), carl = await person('Carl');
  const put = (p, provider_id, day, t) => api('/appointments', { token: desk, body: { patient_id: p.patient_id, provider_id, starts_at: `${day}T${t}:00Z`, reason: 'pressure check' } });
  await put(anna, A, mon, '10:00'); await put(berta, A, mon, '11:00');
  // Carl's signed plan asks for a visit that falls on the Wednesday the clinic will close
  const e = await api('/encounters', { token: prov, body: { patient_id: carl.patient_id } });
  const n = await api(`/encounters/${e.encounter_id}/process`, { token: prov, body: { transcript: 'Lens OS 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 4 weeks.' } });
  await api(`/encounters/${e.encounter_id}/sign`, { token: prov, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) });
  psql(`UPDATE recalls SET due_on = '${plus(mon, 2)}' WHERE patient_id = '${carl.patient_id}'`);

  const browser = await chromium.launch();
  const open = async (email, at) => {
    const page = await (await browser.newContext({ viewport: { width: 1366, height: 900 }, timezoneId: 'UTC', deviceScaleFactor: process.env.E2E_SHOTS ? 2 : 1 })).newPage(); page.setDefaultTimeout(15000);
    page.on('pageerror', (x) => { throw x; }); await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => u.pathname !== '/');
    await page.goto(WEB + at); return page;
  };
  try {
    // ---------- the front desk before anything is entered ----------
    const fd = await open(deskMail, '/schedule'), when = fd.locator('input[type=datetime-local]'), hint = fd.getByTestId('booked-then'), box = fd.locator('[aria-label="Search patients"]');
    const pick = async (p, day, doctor) => { await fd.fill('input[aria-label=Day]', day); if (!(await box.count())) await fd.click('button:has-text("+ Book appointment")'); await box.fill(p.last_name); await fd.locator('.picker .li', { hasText: p.last_name }).click(); await fd.getByLabel('Provider').selectOption(doctor); };
    const value = (v) => fd.waitForFunction((x) => document.querySelector('input[type=datetime-local]')?.value === x && !document.body.innerText.includes('Looking for the first'), v);
    const settled = async (v, msg) => { await value(v).catch(async () => { throw new Error(`FAILED: ${msg}: ${await when.inputValue()}, ${await hint.innerText()}`); }); check(true, msg); };
    await pick(anna, plus(mon, 5), B); await settled(`${plus(mon, 7)}T09:00`, 'nothing entered: a Saturday goes on to Monday, 9:00, as before');
    await when.fill(`${plus(mon, 5)}T03:00`); await fd.waitForSelector('[data-testid=booked-then]:has-text("outside Monday to Friday")'); check(true, 'Saturday, 3 AM is called unusual');

    // a doctor's day away counts although no hours are entered and other patients are booked that day
    const boss = await signInApi(admin), shut = async (body) => (await api('/clinic/closures', { token: boss, body: [body] })).closures.find((x) => (x.provider_id ?? undefined) === body.provider_id && x.from_day === body.from_day).closure_id;
    const list = fd.getByTestId('to-move'), row = (p) => list.locator('.li', { hasText: p.last_name });
    const away = await shut({ from_day: mon, provider_id: A }); await fd.goto(WEB + '/schedule'); await list.waitFor();
    await row(anna).getByRole('button', { name: 'Move' }).click(); await settled(`${plus(mon, 1)}T09:00`, 'nothing entered: Move leaves the day the doctor is away, also with others booked on it');
    // both reasons are said, and "Keep" asks first
    const closed = await shut({ from_day: mon, label: 'Water damage' }); await fd.goto(WEB + '/schedule'); await list.waitFor();
    check(/Water damage/.test(await row(berta).innerText()) && (await row(berta).innerText()).includes(`${adams} is away that day.`), 'the clinic closed and the doctor away: both are said');
    let said = ''; fd.once('dialog', (d) => { said = d.message(); return d.dismiss(); }); await row(berta).getByRole('button', { name: 'Keep this time' }).click(); await fd.waitForTimeout(300);
    check(said.includes('Berta') && said.includes('is away that day') && await row(berta).count() === 1, 'Keep this time asks once, with the reasons; no answer keeps the patient on the list');
    // while the question is open, another desk moves the patient: this yes must not fall on the new time
    const appt = (await api('/appointments/to-move', { token: desk })).find((x) => x.patient_id === berta.patient_id), to = (day, t) => api(`/appointments/${appt.appointment_id}/move?confirm_second=true`, { token: desk, body: { starts_at: `${day}T${t}:00Z` } });
    fd.once('dialog', async (d) => { await to(plus(mon, 2), '09:00'); await d.accept(); }); await row(berta).getByRole('button', { name: 'Keep this time' }).click(); await list.locator('.msg.bad', { hasText: 'moved meanwhile to' }).waitFor(); await row(berta).waitFor({ state: 'detached' });
    check(true, 'moved by somebody else while the patient was asked: said, and the list is read again'); await to(mon, '11:00');
    await fd.fill('input[aria-label=Day]', ''); check(!/Invalid Date|undefined/.test(await fd.innerText('main')), 'an emptied day shows no nonsense');
    await fd.route('**/api/appointments/to-move', (x) => x.abort()); await fd.goto(WEB + '/schedule'); await fd.waitForSelector('text=Could not check whether patients are booked on closed days.'); check(true, 'a list that cannot be loaded says so'); await fd.unroute('**/api/appointments/to-move');
    // the follow-up's day does not depend on the list of that day: without it the form still goes to the day it is due, never to tomorrow
    await fd.route('**/api/appointments?day=*', (x) => x.abort()); await fd.route('**/api/clinic/hours', (x) => setTimeout(() => x.continue(), 600)); await fd.goto(WEB + '/tasks');
    const blind = fd.getByTestId('follow-ups').locator('.qlist').last().locator('.li', { hasText: carl.last_name }); await blind.getByRole('button', { name: 'Book', exact: true }).click();
    await fd.waitForSelector('[data-testid=booked-then]:has-text("Could not check who already has this time")'); check((await when.inputValue()).startsWith(plus(mon, 2)), `the day's list does not load: still the day the follow-up is due (${await when.inputValue()})`);
    await fd.unroute('**/api/appointments?day=*'); await fd.unroute('**/api/clinic/hours');
    // "Move" while a request fails: never back onto the closed day by itself
    const again = async () => { await fd.goto(WEB + '/schedule'); await list.waitFor(); };
    await again(); await fd.route('**/api/appointments?day=*', (x) => x.abort()); await row(anna).getByRole('button', { name: 'Move' }).click(); await fd.waitForSelector('[data-testid=booked-then]:has-text("Could not check who already has this time")');
    check((await when.inputValue()) === `${plus(mon, 1)}T09:00`, `Move without the list of the day: the next open day all the same (${await when.inputValue()})`); await fd.unroute('**/api/appointments?day=*');
    await again(); await fd.route('**/api/clinic/hours', (x) => x.abort()); await row(anna).getByRole('button', { name: 'Move' }).click(); await fd.waitForSelector('[data-testid=booked-then]:has-text("Could not check the opening hours")');
    check((await when.inputValue()) === '' && await fd.locator('.card button.primary:text-is("Move")').isDisabled(), 'Move without the opening hours: no time is filled in, a person chooses'); await fd.unroute('**/api/clinic/hours');
    // a doctor full for weeks, one closed day in between: the search gives up on an open day, not on a weekend
    await fd.route('**/api/appointments?day=*', (x) => { const d = new URL(x.request().url()).searchParams.get('day'), wd = new Date(`${d}T12:00Z`).getUTCDay(); return x.fulfill({ json: wd % 6 ? Array.from({ length: 24 }, (_, i) => ({ appointment_id: `${d}${i}`, provider_id: B, status: 'scheduled', first_name: 'Full', last_name: 'Day', starts_at: new Date(Date.parse(`${d}T09:00:00Z`) + i * 12e5).toISOString() })) : [] }); });
    await fd.goto(WEB + '/schedule'); await pick(anna, plus(mon, 4), B); await fd.waitForFunction(() => document.querySelector('input[type=datetime-local]') && !document.body.innerText.includes('Looking for the first'), null, { timeout: 30000 });
    const gaveUp = await when.inputValue(); check(new Date(`${gaveUp.slice(0, 10)}T12:00Z`).getUTCDay() % 6 > 0 && gaveUp > plus(mon, 20), `a doctor who is full for weeks: ends on a working day (${gaveUp})`); await fd.unroute('**/api/appointments?day=*');
    for (const x of [away, closed]) await api(`/clinic/closures/${x}/remove`, { token: boss, body: {} });

    // ---------- the administrator enters it ----------
    const ad = await open(admin, '/balances'), form = ad.getByTestId('hours-form'), off = ad.getByTestId('closure-form'), section = ad.getByTestId('clinic-hours');
    await form.waitFor(); check((await form.innerText()).includes('Nothing is entered yet'), 'the box says that nothing is entered yet');
    await shot(ad, 'settings-empty');
    await form.getByLabel('Monday from').fill('08:00'); await form.getByRole('checkbox', { name: 'Friday' }).uncheck(); await form.getByLabel('Lunch from').fill('12:00');
    let asks = 0; ad.once('dialog', (d) => { asks++; return d.dismiss(); }); await ad.locator('nav a', { hasText: 'Schedule' }).first().click(); await ad.waitForTimeout(300);
    check(asks === 1 && ad.url().includes('/balances'), 'leaving with unsaved hours asks once');
    await form.getByLabel('Lunch to').fill('13:00'); await form.getByLabel(`Minutes with ${baker}`).fill('45'); await form.getByRole('button', { name: 'Save hours' }).click();
    await form.locator('.msg.ok').waitFor(); check((await form.innerText()).includes('Saved'), 'hours, lunch and the length of a visit are saved in one press');
    await form.getByLabel('Tuesday from').fill('07:15'); await form.getByRole('checkbox', { name: 'Tuesday' }).uncheck(); await form.getByRole('checkbox', { name: 'Tuesday' }).check(); check(await form.getByLabel('Tuesday from').inputValue() === '07:15', 'a day unticked by mistake gets its typed times back'); await form.getByLabel('Tuesday from').fill('09:00');
    await off.getByLabel('Who').selectOption(A); await off.getByLabel('From').fill(mon); await off.getByLabel('To (empty: one day)').fill(plus(mon, 1)); check(!(await off.getByLabel('Called (optional)').count()), 'nobody is asked why a doctor is away');
    await off.getByRole('button', { name: 'Add' }).click(); await section.locator('.msg.ok', { hasText: 'Added.' }).waitFor();
    check((await section.innerText()).includes('2 patients are booked then'), "a doctor's days away: the two patients booked on them are counted");
    await off.getByLabel('Who').selectOption(''); await off.getByLabel('From').fill(plus(mon, 2)); await off.getByLabel('Called (optional)').fill('Staff day'); await off.getByRole('button', { name: 'Add' }).click();
    await section.getByTestId('closure').filter({ hasText: 'Staff day' }).waitFor();
    await off.getByLabel('From').fill(plus(mon, 2)); await off.getByRole('button', { name: 'Add' }).click(); await section.locator('.msg.bad', { hasText: 'entered already' }).waitFor(); check(true, 'the same day twice is refused in words');
    ad.once('dialog', (d) => d.accept());
    await section.locator('summary').click(); check(await section.locator('details input:checked').count() === 0, 'US holidays are offered, none is ticked');
    const thanks = section.locator('details label', { hasText: 'Thanksgiving Day' }).first(); await thanks.locator('input').check(); await shot(ad, 'settings'); await section.getByRole('button', { name: 'Close on the ticked days' }).click();
    await section.getByTestId('closure').filter({ hasText: 'Thanksgiving Day' }).waitFor(); check(!(await section.locator('details label', { hasText: 'Thanksgiving Day' }).count()), 'one press closes on the ticked holiday, and it is offered no more');
    await ad.reload(); await form.waitFor(); check(await form.getByLabel('Monday from').inputValue() === '08:00' && !(await form.getByRole('checkbox', { name: 'Friday' }).isChecked()) && await form.getByLabel(`Minutes with ${baker}`).inputValue() === '45', 'all of it is still there after a reload');

    // ---------- the front desk moves or keeps who was booked ----------
    await fd.goto(WEB + '/schedule'); await fd.fill('input[aria-label=Day]', mon); await list.waitFor();
    check((await row(anna).innerText()).includes('is away that day') && (await row(anna).innerText()).includes('214-555-0199') && await row(berta).count() === 1, 'both are listed with the reason and the phone number');
    check((await fd.getByTestId('day-closed').innerText()).includes(`${adams} is away`), 'the day itself says who is away'); await shot(fd, 'to-move');
    fd.once('dialog', (d) => d.accept()); await row(berta).getByRole('button', { name: 'Keep this time' }).click(); await row(berta).waitFor({ state: 'detached' }); check(await row(anna).count() === 1, 'one keeps the time: off the list, the other stays');
    await row(anna).getByRole('button', { name: 'Move' }).click(); await settled(`${plus(mon, 3)}T09:00`, 'Move looks for the first day the doctor is there: not Tuesday (away), not Wednesday (closed)');
    await fd.getByLabel('Provider').selectOption(B); await settled(`${mon}T08:00`, 'the other doctor can see her on the same day, from 8:00'); await fd.click('.card button.primary:text-is("Move")'); await fd.locator('.msg.ok', { hasText: 'Moved' }).waitFor(); await list.waitFor({ state: 'detached' }); check(true, 'moved: the list is gone');

    // ---------- booking inside the hours ----------
    await pick(carl, mon, B); await settled(`${mon}T08:45`, 'visits of 45 minutes: the next place is 8:45');
    await when.fill(`${mon}T11:30`); await fd.waitForSelector('[data-testid=booked-then]:has-text("Lunch is 12:00 PM to 1:00 PM.")'); check(await fd.locator('.card button.primary:text-is("Book")').isEnabled(), 'a visit that runs into lunch says so and can be booked');
    await when.fill(`${plus(mon, 2)}T10:00`); await fd.waitForSelector('[data-testid=booked-then]:has-text("The clinic is closed that day (Staff day).")'); await shot(fd, 'closed-day');
    await fd.click('.card button.primary:text-is("Book")'); await fd.locator('.msg.warn', { hasText: 'closed that day (Staff day)' }).waitFor(); check(!(await list.count()), 'an emergency is booked on a closed day all the same, said once more, and not listed to be moved');
    psql(`UPDATE appointments SET status = 'cancelled' WHERE patient_id = '${carl.patient_id}'`);
    await pick(anna, plus(mon, 4), B); await settled(`${plus(mon, 7)}T08:00`, 'a Friday, closed since today, goes on to Monday'); check((await hint.innerText()).includes('The clinic is closed on Fridays.'), 'and says why');

    // ---------- the follow-up ----------
    await fd.goto(WEB + '/tasks'); const due = fd.getByTestId('follow-ups').locator('.qlist').last().locator('.li', { hasText: carl.last_name }); await due.getByRole('button', { name: 'Book', exact: true }).click();
    const w = due.getByLabel('When'); await fd.waitForFunction((x) => document.querySelector('input[type=datetime-local]')?.value.startsWith(x) && !document.body.innerText.includes('Looking for the first'), plus(mon, 1));
    check((await due.innerText()).includes('The clinic is closed that day (Staff day).') && !(await due.innerText()).includes('The doctor wanted this visit by'), 'a return visit due on a closed day goes to the day before, and says why'); await shot(fd, 'follow-up');
    await due.getByLabel('Provider').selectOption(A); await fd.waitForFunction((x) => !document.querySelector('input[type=datetime-local]')?.value.startsWith(x) && !document.body.innerText.includes('Looking for the first'), plus(mon, 1));
    check((await w.inputValue()).startsWith(plus(mon, 3)) && !(await due.innerText()).includes('The doctor wanted this visit by'), `with the doctor who is away on Monday and Tuesday: one day late, which this visit can wait (${await w.inputValue()})`);
    await due.getByLabel('Provider').selectOption(B); await fd.waitForFunction((x) => document.querySelector('input[type=datetime-local]')?.value.startsWith(x) && !document.body.innerText.includes('Looking for the first'), plus(mon, 1));
    await due.getByRole('button', { name: 'Book it' }).click(); await due.waitFor({ state: 'detached' }); check(true, 'booked');

    // ---------- a return visit that its own doctor cannot see in time ----------
    reset(); const today = new Date().toISOString().slice(0, 10), d1 = plus(today, 1), dates = (d) => new Date(`${d}T12:00Z`).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC' });
    await api('/clinic/hours', { method: 'PUT', token: boss, body: { hours: { days: Array(7).fill(['08:00', '18:00']) }, was: null } }); await shut({ from_day: d1, to_day: plus(today, 8), provider_id: A });
    let named = []; const real = async (page) => page.route('**/api/clinic/hours', async (x) => { const got = await x.fetch(); return x.fulfill({ json: { ...await got.json(), holidays: named } }); });   // today may be the day before a real one
    await real(fd); const doc = await open(mailA, '/'), provA = await signInApi(mailA); await real(doc);
    const back = async (p, sign, plan = 'return tomorrow for pressure check') => {
      const v = await api('/encounters', { token: provA, body: { patient_id: p.patient_id } }), x = await api(`/encounters/${v.encounter_id}/process`, { token: provA, body: { transcript: `Lens OS 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: ${plan}.` } });
      if (sign) await api(`/encounters/${v.encounter_id}/sign`, { token: provA, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, x[k]])) }); return v.encounter_id;
    };
    const dora = await person('Dora'), emil = await person('Emil'), dv = await back(dora);
    await doc.goto(`${WEB}/visit?id=${dv}`);
    if (await visitScreen(doc) === 'workspace') {
      await doc.click('[data-testid=review-sign]:not([disabled])'); const line = doc.getByTestId('sum-away'); await line.waitFor(); const x = await line.innerText();
      check(x.startsWith(`Tomorrow: you are away. You are here again on ${dates(plus(today, 9))}, `) && x.endsWith(`on ${dates(d1)}.`), `the signing window says it while the patient is still here (${x})`);
      check(await doc.locator('[data-testid=confirm-sign][aria-disabled=false]').count() === 1, 'it asks nothing: Sign can be pressed'); await shot(doc, 'sign-away'); await pressSign(doc); await doc.waitForSelector('[data-testid=action-signed]');
    } else throw new Error('FAILED: this script needs the new visit screen');
    const wait = async (p) => { await fd.goto(WEB + '/tasks'); const li = fd.getByTestId('follow-ups').locator('.li', { hasText: p.last_name }); await li.getByRole('button', { name: 'Book', exact: true }).click(); return li; };
    const li = await wait(dora), offer = li.getByTestId('offers').locator('button'), go = li.getByRole('button', { name: 'Book it' }), filled = (v) => fd.waitForFunction((x) => document.querySelector('input[type=datetime-local]')?.value === x && !document.body.innerText.includes('Looking for the first'), v);
    await offer.first().waitFor(); check(await when.inputValue() === '' && await go.isDisabled(), 'nothing past the limit is filled in, and nothing can be booked before somebody chooses');
    const [one, last] = [await offer.first().innerText(), await offer.last().innerText()];
    check(await offer.count() === 2 && one.startsWith(dates(d1)) && one.endsWith('in time') && !one.includes(adams) && last.startsWith(dates(plus(today, 9))) && last.includes(`with ${adams}`) && last.endsWith('8 days late'), `two lines: another doctor in time, or the own doctor late (${one} | ${last})`); await shot(fd, 'offers');
    await offer.first().click(); await filled(`${d1}T08:00`); await li.getByRole('button', { name: 'Book', exact: true }).click(); await offer.first().waitFor(); check(await when.inputValue() === '' && await offer.locator('[aria-pressed=true]').count() === 0, 'Book pressed again: the form begins anew, the chosen day is not left beside the doctor who is away');
    await offer.last().click(); await filled(`${plus(today, 9)}T08:00`); check((await li.innerText()).includes('If no earlier day is possible, book it: the physicians will be told.') && await go.isEnabled(), 'the late day takes one press and says that the physicians will be told');
    await offer.first().click(); await filled(`${d1}T08:00`); check(!(await li.innerText()).includes('the physicians will be told') && await li.getByLabel('Provider').inputValue() !== A, 'the other doctor, in time: one press, day and doctor are filled in');
    await go.click(); await li.waitFor({ state: 'detached' }); check(true, 'booked with the other doctor');
    // moved by hand, and moved because the clinic closes: the limit still holds
    await fd.goto(WEB + '/schedule'); await fd.fill('input[aria-label=Day]', d1); await fd.locator('tr', { hasText: dora.last_name }).getByRole('button', { name: 'Move' }).click(); check(!(await fd.innerText('main')).includes('The doctor wanted this visit by'), 'moving it by hand: no warning before the day is changed');
    await when.fill(`${plus(today, 4)}T10:00`); await fd.waitForSelector('text=The doctor wanted this visit by'); check(true, 'a day past the limit says so, also when the visit is moved by hand');
    const his = (await api(`/appointments?day=${d1}`, { token: desk })).find((x) => x.patient_id === dora.patient_id); await api(`/appointments/${his.appointment_id}/move`, { token: desk, body: { provider_id: B, starts_at: `${d1}T09:00:00Z` } });
    await shut({ from_day: d1, to_day: plus(today, 2), provider_id: B }); await fd.goto(WEB + '/schedule'); await row(dora).getByRole('button', { name: 'Move' }).click(); await fd.getByTestId('offers').waitFor();
    check(await when.inputValue() === '' && (await fd.getByTestId('offers').locator('button').first().innerText()).endsWith('in time'), '"call and move" past the limit offers a doctor who is here in time'); await shot(fd, 'offers-move');
    // full days: the form answers with who is really free. `packed`: whose day is full on which day
    const packed = {}; await fd.route('**/api/appointments?day=*', async (x) => { const day = new URL(x.request().url()).searchParams.get('day'), got = await (await x.fetch()).json();
      return x.fulfill({ json: [...got, ...(packed[day] ?? []).flatMap((p) => Array.from({ length: 30 }, (_, i) => ({ appointment_id: `${day}${p}${i}`, provider_id: p, status: 'scheduled', first_name: 'Full', last_name: 'Day', starts_at: new Date(Date.parse(`${day}T08:00:00Z`) + i * 12e5).toISOString() })))] }); });
    psql('DELETE FROM closures'); await shut({ from_day: d1, to_day: plus(today, 8), provider_id: A }); const them = doctors.map((d) => d.user_id).filter((x) => x !== A && x !== B); packed[d1] = them;
    const gus = await person('Gus'); await back(gus, true); const gl = await wait(gus), go1 = gl.getByTestId('offers').locator('button').first(); await go1.waitFor(); check((await go1.innerText()).includes(`with ${baker} `) && (await go1.innerText()).endsWith('in time'), `a doctor who is full that day is passed over for one who is free (${await go1.innerText()})`);
    packed[d1] = [...them, B]; await wait(gus); await go1.waitFor(); check((await go1.innerText()).endsWith('in time, but that day is full'), `everybody full: said, and still offered before a day that is too late (${await go1.innerText()})`);
    // while the patient is on the phone somebody else takes the time: the line that is pressed then looks again
    packed[d1] = them; await wait(gus); await go1.waitFor(); psql(`INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason) SELECT clinic_id, patient_id, '${B}', '${d1}T08:00:00Z', 'taken' FROM patients WHERE patient_id = '${emil.patient_id}'`);
    await go1.click(); await filled(`${d1}T08:20`); check(true, 'a time taken during the phone call is not filled in'); psql("UPDATE appointments SET status = 'cancelled' WHERE reason = 'taken'");
    // due today and missed: today is looked at too, as long as it is not over
    psql(`UPDATE recalls SET due_on = '${today}' WHERE patient_id = '${gus.patient_id}'`); const early = new Date().getUTCHours() < 17; await wait(gus);
    if (early) { await fd.waitForFunction((x) => document.querySelector('input[type=datetime-local]')?.value.startsWith(x) && !document.body.innerText.includes('Looking for the first'), today); check(!(await gl.innerText()).includes('the physicians will be told'), `due today: a free time today is filled in (${await when.inputValue()})`); }
    // a booking that was in time is moved because the clinic closes: the nearest day with a free place, not the nearest day
    psql('DELETE FROM closures'); const hal = await person('Hal'); await back(hal, true, 'return 4 weeks'); const rc = (await api('/recalls', { token: desk })).find((x) => x.patient_id === hal.patient_id), day = rc.due_on;
    const hv = await api(`/recalls/${rc.recall_id}/schedule`, { token: desk, body: { provider_id: A, starts_at: `${day}T10:00:00Z` } }); await shut({ from_day: day, label: 'Water damage' }); packed[plus(day, -1)] = packed[plus(day, 1)] = [A];
    const moved = async () => { await fd.goto(WEB + '/schedule'); await row(hal).getByRole('button', { name: 'Move' }).click(); }; await moved(); await filled(`${plus(day, -2)}T08:00`).catch(async () => { throw new Error(`FAILED: moved to ${await when.inputValue()}: ${await hint.innerText()}`); });
    check(!(await fd.getByTestId('offers').count()), 'call and move: the days beside it are full, so the nearest one with a free place');
    // booked far too late, and then moved: the days are counted from the day the doctor wanted, and an earlier one is filled in
    await api(`/appointments/${hv.appointment_id}/move`, { token: desk, body: { provider_id: A, starts_at: `${plus(day, 40)}T10:00:00Z` } }); await shut({ from_day: plus(day, 38), to_day: plus(day, 45), provider_id: A }); await moved(); await filled(`${plus(day, -2)}T08:00`);
    check(true, 'a visit booked weeks too late is moved back into the time the doctor wanted, when there is a place'); await fd.unroute('**/api/appointments?day=*');
    // a US holiday nobody has marked is never the day filled in: it stands there as a question
    await back(emil, true); named = [{ day: d1, name: 'Test Day' }]; psql('DELETE FROM closures'); const em = await wait(emil), first = em.getByTestId('offers').locator('button').first(); await first.waitFor();
    check(await when.inputValue() === '' && /in time\. This is Test Day, and the clinic is not marked as closed\. Ask first\.$/.test(await first.innerText()), `an unmarked holiday is not filled in (${await first.innerText()})`);
    // the list of doctors does not come: the form waits and says so, it does not fill in the late day
    await fd.route('**/api/providers', (x) => x.abort()); await shut({ from_day: d1, to_day: plus(today, 8), provider_id: A }); named = []; const no = await wait(emil); await fd.waitForSelector('text=Waiting for the list of doctors'); check(await no.getByRole('button', { name: 'Book it' }).isDisabled(), 'without the list of doctors nothing late is filled in');
    await when.fill(`${plus(today, 9)}T10:00`); check(await no.getByRole('button', { name: 'Book it' }).isEnabled(), 'a time typed by hand can still be booked'); await fd.unroute('**/api/providers');
    await fd.setViewportSize({ width: 390, height: 800 }); await wait(emil); await fd.getByTestId('offers').waitFor(); check(await fd.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'the offers fit a phone'); await shot(fd, 'offers-phone'); await fd.setViewportSize({ width: 1366, height: 900 });
    await fd.unroute('**/api/clinic/hours');
    // the hours cannot be read: booking still works and says so
    await fd.route('**/api/clinic/hours', (r) => r.abort()); await fd.goto(WEB + '/schedule'); await pick(anna, plus(mon, 7), A); await fd.waitForSelector('[data-testid=booked-then]:has-text("Could not check the opening hours")'); check(await fd.locator('.card button.primary:text-is("Book")').isEnabled(), 'without the opening hours the form says so and still books');
    await fd.unroute('**/api/clinic/hours'); await fd.setViewportSize({ width: 390, height: 800 }); check(await fd.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'on a phone the schedule is not wider than the screen');
    await ad.setViewportSize({ width: 390, height: 800 }); check(await ad.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'nor is the settings page'); await shot(ad, 'settings-phone');
  } finally { reset(); await browser.close(); }
  console.log(`PASS hours_real (${count} checks)`);
})().catch((e) => { console.error(e); process.exit(1); });
