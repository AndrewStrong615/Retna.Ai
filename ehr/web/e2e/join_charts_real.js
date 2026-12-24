// Two charts of one person become one, on the REAL stack (next start + FastAPI + PostgreSQL; run by e2e/real_stack.sh).
// Before 2026-12-24 they stayed two for ever: a patient allergic to Keflex on the one was prescribed cephalexin on the other without a word.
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
const secrets = {};
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  const email = `jc-${crypto.randomBytes(3).toString('hex')}-${seeded}`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
    SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
  secrets[email] = secret; return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text();
  if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
const shot = (page, name) => process.env.E2E_SHOTS && page.screenshot({ path: `${process.env.E2E_SHOTS}/join-${name}.png`, fullPage: true });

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
  const mail = { desk: own('frontdesk@demo.example'), tech: own('technician@demo.example'), doctor: own('provider@demo.example') };
  const signIn = async (email) => { const r = await api('/auth/login', { body: { email, password: PASSWORD } });
    return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token; };
  const [desk, tech, doctor] = [await signIn(mail.desk), await signIn(mail.tech), await signIn(mail.doctor)];
  const last = 'Marchetti' + Array.from(crypto.randomBytes(4), (b) => 'abcdefghijklmnop'[b % 16]).join('');
  const chart = (b) => api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Rosa', last_name: last, dob: '1948-03-05', sex: 'F', ...b } }).then((r) => r.patient_id);
  const A = await chart({ phone: '555-010-2000', insurance_payer_id: 'DEMO1', insurance_member_id: 'M1' }), B = await chart({ insurance_payer_id: 'AETNA', insurance_member_id: 'W77', primary_care_name: 'Dr. Ann Lee' });
  await api(`/patients/${B}/allergies`, { token: tech, body: { substance: 'Keflex', reaction: 'hives' } });
  await api(`/patients/${B}/medications`, { token: tech, body: { name: 'latanoprost 0.005%', eye: 'OU', sig: 'at bedtime' } });
  const visit = (await api('/encounters', { token: doctor, body: { patient_id: A } })).encounter_id;
  for (const name of ['artificial tears', 'aspirin 81 mg', 'vitamin D']) await api(`/patients/${A}/medications`, { token: tech, body: { name, eye: 'NA' } });      // more on it than on the other one: proposed to stay
  const visitB = (await api('/encounters', { token: doctor, body: { patient_id: B } })).encounter_id;

  await api(`/encounters/${visit}/process`, { token: doctor, body: { transcript: 'IOP 14 OD, 15 OS. Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor, return in 1 year.' } });
  const browser = await chromium.launch();
  const as = async (email, home) => {
    const page = await (await browser.newContext({ viewport: { width: 1366, height: 900 }, timezoneId: 'UTC', deviceScaleFactor: process.env.E2E_SHOTS ? 2 : 1 })).newPage(); page.setDefaultTimeout(15000);
    page.on('pageerror', (e) => { throw e; });
    page.on('dialog', (d) => { if (d.type() === 'beforeunload') { left.push(page.url()); void d.accept(); } });
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")'); await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
    await page.click('button:has-text("Sign in")'); await page.waitForURL(home); return page; };
  const left = [];      // the browser's own "Leave site?": never after something was done
  const [front, eye, techPage] = await Promise.all([as(mail.desk, /schedule/), as(mail.doctor, /worklist/), as(mail.tech, /worklist/)]);

  // ---------- until somebody joins them ----------
  await eye.goto(`${WEB}/visit?id=${visit}`);
  const line = eye.locator('[data-testid=other-chart]');
  await line.waitFor();
  check(/another chart with this name and birthday.*allergy to Keflex \(hives\).*takes latanoprost 0\.005%/s.test(await line.innerText()), 'the doctor reads on the visit what stands on the other chart');
  check(await line.locator('text=Compare and join').count() === 0 && await line.locator('text=Look at it').count() === 1, 'and can look at it; joining is the front desk\'s');
  await shot(eye, 'doctor');

  await confirmAll(eye); await eye.locator('[data-testid=review-sign]:not([disabled])').click();
  const inSign = eye.locator('[data-testid=sign-dialog] [data-testid=other-chart]'); await inSign.waitFor();
  check(/allergy to Keflex/.test(await inSign.innerText()), 'and once more in the signing window'); await shot(eye, 'signing');
  await eye.keyboard.press('Escape');

  // ---------- side by side ----------
  await front.goto(WEB + '/patients');
  const pair = front.locator('[data-testid=doubles] .row', { hasText: last });
  await pair.waitFor(); await shot(front, 'patients');
  await pair.locator('text=Compare').click(); await front.waitForURL(/join\?a=/);
  const table = front.locator('[data-testid=side-by-side]'), joinB = front.locator('button:has-text("Join the two charts")');
  await table.waitFor();
  const stays = () => table.locator('tbody tr').first().locator('td').first().locator('a').getAttribute('href');
  check((await stays()).includes(A), 'the chart with the visit is proposed to stay');
  check(/Keflex \(hives\)/.test(await table.innerText()) && await table.locator('tr.differs').count() === 2 && /will be Dr\. Ann Lee/.test(await table.innerText()), 'both lists stand side by side; the two insurance lines that differ are marked; what is taken over is said');
  await table.locator('text=Keep this one instead').click();
  await front.waitForFunction((b) => document.querySelector('[data-testid=side-by-side] tbody td a').href.includes(b), B);
  await table.locator('text=Keep this one instead').click();
  await front.waitForFunction((a) => document.querySelector('[data-testid=side-by-side] tbody td a').href.includes(a), A);
  await front.fill('input[list=why-joined]', 'registered twice, asked the patient');
  await front.locator('[data-testid=ask-open_visits]').click();
  check(await joinB.isDisabled(), 'nothing can be joined before somebody says which insurance is right');
  await front.locator('[data-testid=which-insurer] label', { hasText: 'AETNA' }).click(); await shot(front, 'side-by-side');
  check(/DEMO1, then will be AETNA/.test(await table.innerText()) && /M1, then will be W77/.test(await table.innerText()), 'the table says which insurance will stand there');
  await techPage.goto(`${WEB}/intake?id=${visitB}`); await techPage.locator('[data-testid=other-chart]').waitFor();      // open at the technician's when the charts are joined
  const money = await as(mail.desk, /schedule/); await money.goto(`${WEB}/patient?id=${B}`); await money.locator('[data-testid=account]').waitFor();      // and at the desk, where somebody is paying
  await money.locator('text=Edit details').first().click(); await money.locator('[data-testid=details]').waitFor();
  await joinB.click(); await front.waitForURL((u) => u.pathname === '/patient' && u.search.includes(A));

  // ---------- one chart ----------
  const joined = front.locator('[data-testid=joined]');
  await joined.waitFor(); await shot(front, 'joined');
  check(/registered twice, asked the patient; by /.test(await joined.innerText()), 'the chart says that it was joined, why and by whom');
  check(await front.locator('.tags .chip.bad', { hasText: 'Keflex' }).count() === 1 && /AETNA/.test(await front.locator('body').innerText()) && /Before that, this one said: payer id DEMO1, member id M1/i.test(await joined.innerText()), 'the allergy and the chosen insurance stand on it, and what they replaced');
  await eye.reload(); await eye.locator('[data-testid=allergies]', { hasText: 'Keflex' }).waitFor();
  check(await line.count() === 0, 'the visit shows the allergy as the patient\'s own, and no line about another chart');
  const stop = await api(`/encounters/${visit}/check-meds`, { token: doctor, body: { medications: [{ name: 'cephalexin 500 mg', eye: 'NA', sig: 'four times a day' }] } });
  check(stop.some((a) => a.severity === 'stop'), 'cephalexin is stopped now');
  await front.goto(`${WEB}/patient?id=${B}`); await front.waitForURL((u) => u.search.includes(A)); await joined.waitFor();
  check(true, 'the old number opens the chart that stayed');
  await front.goto(`${WEB}/join?a=${A}&b=${B}`); await front.waitForURL((u) => u.pathname === '/patient' && u.search.includes(A)); await joined.waitFor();
  check(true, 'the side by side page of two joined charts (Back, a reload) opens it too');
  const allergies = techPage.locator('.lists section').first(), press = () => allergies.locator('text=Save').click();
  await allergies.locator('text=Add').click(); await allergies.locator('input').first().fill('iodine');
  await press(); await allergies.locator('.item', { hasText: 'iodine' }).waitFor();
  check((await api(`/patients/${A}`, { token: doctor })).allergies.length === 2, 'an allergy typed on a page from before is saved on the chart that stayed');
  check(await techPage.locator('[data-testid=other-chart]').count() === 0, 'and that chart is shown');
  await money.locator('[data-testid=details] label', { hasText: 'First name' }).locator('input').fill('Rosalind');
  await money.locator('[data-testid=details] input[list=why-corrected]').fill('misspelled'); await money.locator('[data-testid=details] button:has-text("Save")').click();
  await money.locator('[data-testid=details]', { hasText: 'was joined with another chart' }).waitFor();
  check((await api(`/patients/${A}`, { token: desk })).first_name === 'Rosa', 'a name corrected on a page from before is not written on the other chart unseen');
  await money.locator('[data-testid=account] button:has-text("Record payment")').click(); await money.locator('[data-testid=payment-form] input[type=number]').fill('25');
  await money.locator('[data-testid=payment-form] button:has-text("Save")').click(); await money.locator('[data-testid=balance]', { hasText: 'paid ahead $25.00' }).waitFor();
  check((await api(`/patients/${A}/account`, { token: desk })).payments.length === 1 && await money.locator('[data-testid=payment-form]').count() === 0, 'a payment taken on it is saved once and shown as saved');
  check(!left.length, 'nobody was asked whether to leave a page on which everything was done');

  // ---------- and back ----------
  const said = ['no', 'two cousins with one name'], asked = [];
  front.on('dialog', (d) => { if (d.type() !== 'beforeunload') { asked.push(d.defaultValue()); void d.accept(said.shift()); } });
  await joined.locator('text=Separate again').click(); await joined.locator('text=Separated.').waitFor();
  check(asked.join('|') === '|no', 'a reason that says nothing is asked again, with what was typed');
  check(/Not the same person as Rosa .*said by /.test(await front.locator('[data-testid=said-apart]').innerText()), 'both charts say that they are two people, and who said so');
  check(await front.locator('.tags .chip.bad', { hasText: 'Keflex' }).count() === 0, 'separated again, the allergy is back on its own chart');
  check(!/iodine/.test(await joined.innerText()), 'the front desk is told what is theirs to sort out');
  await eye.goto(`${WEB}/visit?id=${visitB}`); await eye.locator('[data-testid=mixed-up]').waitFor(); await shot(eye, 'mixed-up');
  check(/iodine/.test(await eye.locator('[data-testid=mixed-up]').innerText()) && await eye.locator('[data-testid=allergies]', { hasText: 'iodine' }).count() > 0, 'also to the doctor, on the visit of the other one, until a technician has asked');
  // the signing window on a small tablet: what stands there never pushes Sign or the questions out of sight
  await api(`/encounters/${visitB}/process`, { token: doctor, body: { transcript: 'IOP 14 OD, 15 OS. Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor, return in 1 year.' } });
  await eye.setViewportSize({ width: 1024, height: 700 }); await eye.reload(); await confirmAll(eye); await eye.locator('[data-testid=review-sign]:not([disabled])').click();
  const foot = eye.locator('[data-testid=sign-dialog] .signfoot'); await foot.locator('[data-testid=mixed-up]').waitFor(); await shot(eye, 'mixed-up-signing');
  check(/entries are listed on the page/.test(await foot.innerText()) && !/iodine/.test(await foot.innerText()) && (await foot.boundingBox()).height < 330, 'the signing window says it in short'); await eye.keyboard.press('Escape');
  check((await api(`/patients/${B}`, { token: doctor })).allergies.length === 2 && await front.locator('[data-testid=other-chart]').count() === 0, 'and two people are not called one again');
  // from the chart, by searching for the other one; the server's question about "two people" needs its own yes
  await front.locator('text=Join with another chart').click(); await front.fill('[aria-label="Search patients"]', 'Rosa ' + last);
  check(await front.locator('text=New patient').count() === 0, 'only charts that exist can be picked');
  await front.locator('.picker .li').nth(1).waitFor(); await front.locator('.picker .li').filter({ hasNotText: '555-010-2000' }).click();
  await front.waitForURL(/a=.*&b=/); await table.waitFor();
  await front.fill('input[list=why-joined]', 'one person after all'); await front.locator('[data-testid=which-insurer] label', { hasText: 'DEMO1' }).click();
  check(await joinB.isDisabled() && /two people/.test(await front.locator('[data-testid=ask-apart]').innerText()), 'what speaks against it is asked');
  await front.locator('[data-testid=ask-open_visits]').click(); await front.locator('[data-testid=ask-apart]').click(); await joinB.click(); await joined.waitFor();
  check((await api(`/patients/${A}`, { token: doctor })).allergies.some((a) => a.substance === 'Keflex'), 'joined again');
  // a third chart, and one of the pair joined into it meanwhile: the page compares with the chart that is there now, and never opens somebody else's as if it were done
  const C = await chart({ sex: 'U' }), D = await chart({ sex: 'U' });
  await front.goto(`${WEB}/join?a=${C}&b=${D}`); await table.waitFor(); await front.fill('input[list=why-joined]', 'registered three times');
  const seen = await api(`/patients/${A}/join/${D}`, { token: desk });
  await api(`/patients/${A}/join`, { token: desk, body: { other: D, reason: 'same person', shown: seen.shown, confirmed: seen.questions.map((q) => q.code) } });
  await joinB.click(); await front.locator('text=was joined with a third chart meanwhile').waitFor();
  await front.waitForFunction((a) => document.querySelector('[data-testid=side-by-side] tbody td a').href.includes(a), A);
  check((await table.innerText()).includes('Keflex') && front.url().includes(C) && !front.url().includes(D), 'one of the two joined with a third chart meanwhile: the page says so and compares with that one');
  await browser.close();
  console.log(`join_charts_real: ${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
