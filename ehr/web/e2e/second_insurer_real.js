// Real-stack check of a second insurer (migration 053, app/second_claims.py): the front desk registers a patient whose first plan is a parent's and who has a
// second insurer; the first insurer pays and the second claim writes itself; nobody is asked for money until the second one has answered. Then: which insurer is
// first is swapped with one press, a denied second claim is asked about before it goes out again, and the patient is billed for the rest.
// Run with e2e/real_stack.sh. Synthetic patients only.
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const OUTBOX = fs.mkdtempSync('/tmp/second-outbox-');
const PASSWORD = 'demo-password-1234';   // seed.DEMO_PASSWORD (synthetic accounts)
fs.mkdirSync(SHOTS, { recursive: true });

function check(ok, msg) { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); }
function sql(q) {   // read as the owner; never writes
  return JSON.parse(execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', `SELECT coalesce(json_agg(t), '[]') FROM (${q}) t`], { encoding: 'utf8' }));
}
function work() {   // one pass of the real billing worker, as its own database role
  execFileSync('python', ['-c', 'from app import db, worker; print(worker.run_once()); db.close_all()'], { cwd: path.join(__dirname, '../../backend'),
    env: { ...process.env, APP_MODE: 'test', OUTBOX_DIR: OUTBOX, WORKER_DATABASE_URL: OWNER.replace(/\/\/[^@]+@/, '//ehr_worker:ehr_worker_dev@') } });
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'),
    headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text();
  if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return JSON.parse(text);
}
const secrets = {};
execFileSync('psql', [OWNER, '-q', '-c', "UPDATE users SET mfa_secret = NULL, mfa_enabled = false WHERE email IN ('provider@demo.example', 'biller@demo.example', 'frontdesk@demo.example')"]);
async function apiLogin(email) {
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  secrets[email] = (await api('/auth/mfa/enroll', { method: 'POST', token: r.pending_token })).secret;
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const [prov, bill, desk] = [await apiLogin('provider@demo.example'), await apiLogin('biller@demo.example'), await apiLogin('frontdesk@demo.example')];
  const browser = await chromium.launch(), errs = [];
  async function signedIn(email, home) {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })).newPage();
    page.on('pageerror', (x) => errs.push(x.message));
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', email);
    await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
    await page.click('button:has-text("Sign in")');
    await page.waitForURL('**' + home);
    return page;
  }
  const shot = (page, name) => page.screenshot({ path: `${SHOTS}/second_${name}.png`, fullPage: true });
  let page;
  try {
    // ---- the front desk registers
    page = await signedIn('frontdesk@demo.example', '/schedule');
    const last = 'Synthtwo' + Date.now().toString(36);
    await page.goto(WEB + '/patients');
    await page.click('button:has-text("New patient")');
    const box = page.getByTestId('more-insurance');
    check(await box.count() === 0 && await page.locator('select').count() === 2, 'nobody with one insurer sees more boxes');
    for (const [l, v] of [['First name', 'Tess'], ['Last name', last], ['Date of birth', '2012-01-02'], ['Payer ID', 'DEMO1'], ['Member ID', 'A1']]) await page.getByLabel(l, { exact: true }).fill(v);
    await page.click('button:has-text("Second insurer, or a plan held by someone else")');
    check(await box.getByLabel('Who holds this plan?').evaluate((x) => x === document.activeElement), 'the keyboard goes on in the first new box');
    await box.getByLabel('Who holds this plan?').selectOption('child');
    await box.getByLabel('Payer ID (second)').fill('DEMO2');
    await box.getByLabel('Member ID (second)').fill('B1');
    await page.click('button:has-text("Register")');
    await page.locator('[role=alert]', { hasText: 'birthday of the person who holds the plan' }).waitFor();
    check(true, 'a parent without a name is asked about, and nothing typed is lost');
    await box.getByLabel("Holder's first name").fill('Ann');
    await box.getByLabel("Holder's last name").fill('Holder');
    await box.getByLabel("Holder's date of birth").fill('1980-03-04');
    await shot(page, '1_register');
    await page.click('button:has-text("Register")');
    await page.waitForURL('**/patient?id=*');
    const pid = new URL(page.url()).searchParams.get('id');
    const chart = () => sql(`SELECT * FROM patients WHERE patient_id = '${pid}'`)[0];
    check(chart().insurance_holder.first_name === 'Ann' && chart().second_payer_id === 'DEMO2' && chart().second_holder === null, 'both insurers and the parent are on file');
    await page.locator('text=Insured through: Ann Holder, born 03/04/1980 (parent)').first().waitFor();

    // ---- one press makes the second one the first; pressed again it is as before
    const box2 = () => page.getByTestId('more-insurance'), details = page.getByTestId('details'), open = () => page.locator('button', { hasText: /^Edit details$|^Details$|^Edit$/ }).first().click();
    await open();
    await details.locator('button:has-text("Make DEMO2 the first insurer")').click();
    await shot(page, '2_swap');
    await details.locator('button:has-text("Save")').click();
    await details.waitFor({ state: 'detached' });
    check(chart().insurance_payer_id === 'DEMO2' && chart().second_payer_id === 'DEMO1' && chart().second_holder.last_name === 'Holder' && chart().insurance_holder === null, 'the plans change places whole, with the person who holds them');
    await open();
    await details.locator('button:has-text("Make DEMO1 the first insurer")').click();
    await details.locator('button:has-text("Save")').click();
    await details.waitFor({ state: 'detached' });
    check(chart().insurance_payer_id === 'DEMO1' && chart().second_payer_id === 'DEMO2', 'and back');

    // ---- a visit; the first insurer pays
    const doc = await api('/auth/me', { token: prov });
    const a = await api('/appointments', { token: desk, body: { patient_id: pid, provider_id: doc.user_id, starts_at: new Date().toISOString(), reason: 'cataract check' } });
    const e = (await api(`/appointments/${a.appointment_id}/check-in`, { method: 'POST', token: desk })).encounter.encounter_id;
    const n = await api(`/encounters/${e}/process`, { token: prov, body: { transcript: 'Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year.' } });
    const claim = (await api(`/encounters/${e}/sign`, { token: prov, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) })).claim;
    if (claim.clearinghouse_status === 'review') await api(`/claims/${claim.claim_id}/approve`, { method: 'POST', token: bill });
    work();
    const b = await signedIn('biller@demo.example', '/claims');
    const all = () => b.locator('[role=tab]', { hasText: /^All/ }).click();   // it opens on "Needs review" while any claim waits there
    const row = b.locator('table').last().locator('tr', { hasText: last });
    await all();
    await row.locator('button:has-text("Post 835")').click();
    const second = b.getByTestId('second-claims'), line = second.locator('tr', { hasText: last });
    await line.locator('text=goes out by itself').waitFor();
    check(await line.locator('button').count() === 0, 'the claim for the second insurer has written itself; nothing to press');
    await shot(b, '3_claims');

    const account = page.getByTestId('account');
    await page.reload();
    await account.locator('text=waiting for DEMO2, $40.00').waitFor();
    check(await page.getByTestId('balance').innerText() === 'nothing owed', 'the front desk sees that it waits, not that the patient owes');
    await account.scrollIntoViewIfNeeded(); await shot(page, '4_account');
    await page.goto(WEB + '/schedule');
    await page.locator('tr', { hasText: last }).waitFor();
    const today = page.locator('tr', { hasText: last });
    check(await today.locator('text=owes').count() === 0 && await today.locator('text=copay').count() === 0 && await today.locator('text=then DEMO2').count() === 1, 'the schedule does not ask for money either: it names who is asked next');

    // ---- the second one denies: asked before it is sent again; then the patient owes the rest
    await api(`/patients/${pid}`, { method: 'PATCH', token: desk, body: { second_member_id: 'X9' } });
    work();                                                          // the chart changed since it was written: a person looks
    await b.reload();
    await line.locator('text=needs review').waitFor();
    await line.locator('button:has-text("Send")').click();
    await line.locator('text=goes out by itself').waitFor();
    work();
    await b.reload();
    await line.locator('button:has-text("Post 835")').click();
    await line.locator('text=denied CO-27').waitFor();
    await line.locator('button:has-text("Bill the patient")').click();
    check(await line.getByLabel('The patient owes ($)').inputValue() === '40.00', 'what the first insurer left is filled in');
    await line.getByLabel('Why?').fill('plan ended before the visit');
    await shot(b, '5_denied');
    await line.locator('button:has-text("Save")').click();
    await line.waitFor({ state: 'detached' });
    await page.goto(WEB + '/balances');
    await page.locator('tr', { hasText: last }).locator('text=owes $40.00').waitFor();
    check(true, 'only now the patient owes the $40');

    // ---- the plan was right after all: the insurer may have a claim, so somebody has to say that it does not
    await api(`/patients/${pid}`, { method: 'PATCH', token: desk, body: { second_member_id: 'B1' } });
    const settled = sql(`SELECT * FROM second_claims WHERE encounter_id = '${e}'`);
    check(settled.length === 1 && settled[0].status === 'closed', 'one second claim, closed');
    const settledToo = () => b.locator('button:has-text("Show settled")').click();
    await b.reload(); await settledToo();
    await line.locator('button:has-text("Send after all")').click();
    await line.locator('text=got a claim for this visit and denied it').first().waitFor();
    check(await line.getByLabel("The insurer's claim number").inputValue() !== '', 'the number of the claim it denied is filled in');
    await shot(b, '6_on_file');
    await line.getByLabel('Nothing for this visit: I asked').check();
    await line.locator('button:has-text("Send it")').click();
    await line.locator('text=goes out by itself').waitFor();
    check(sql(`SELECT * FROM second_claims WHERE encounter_id = '${e}' AND superseded_at IS NOT NULL AND denial_code = 'CO-27'`).length === 1, 'the denied claim stays on file beside the new one');
    work();
    await b.reload();
    await line.locator('button:has-text("Post 835")').click();
    await line.waitFor({ state: 'detached' });
    await settledToo();
    await line.locator('text=paid $32.00, patient owes $8.00').waitFor();
    await page.goto(WEB + `/patient?id=${pid}`);
    await account.locator('text=DEMO2 paid $32.00').waitFor();
    check(await page.getByTestId('balance').innerText() === 'owes $8.00', 'the second insurer paid $32, the patient owes $8');
    await account.scrollIntoViewIfNeeded(); await shot(page, '7_paid');

    // ---- the first claim is corrected afterwards: the second insurer's payment is asked about, never lost
    const full = await api(`/claims/${claim.claim_id}`, { token: bill });
    const fixed = await api(`/claims/${claim.claim_id}/correct`, { token: bill, body: { reason: 'place of service', icd10_codes: full.icd10_codes, cpt_codes: full.cpt_codes.map(({ code, description, modifiers }) => ({ code, description, modifiers })) } });
    await api(`/claims/${fixed.claim_id}/approve`, { method: 'POST', token: bill });
    work();
    await api(`/claims/${fixed.claim_id}/remit`, { method: 'POST', token: bill });
    await b.reload();
    await line.locator('text=paid 32.00 and left 8.00').waitFor();
    await line.locator('button:has-text("Bill the patient")').click();
    check(await line.getByLabel('The patient owes ($)').inputValue() === '' && await line.locator('text=has paid for this visit before').count() === 1, 'nothing is filled in when that insurer has paid before');
    await line.getByLabel('The patient owes ($)').fill('8');
    await line.getByLabel('Why?').fill('their payment stands');
    await shot(b, '8_stands');
    await line.locator('button:has-text("Save")').click();
    await line.waitFor({ state: 'detached' });
    await page.reload();
    await account.getByTestId('balance').waitFor();
    check(await page.getByTestId('balance').innerText() === 'owes $8.00', 'the payment made before the correction still counts');

    // ---- two people at the desk: what was typed over the old plans is not put on the new ones
    await open();
    await api(`/patients/${pid}`, { method: 'PATCH', token: desk, body: { insurance_payer_id: 'DEMO2', insurance_member_id: 'B1', second_payer_id: 'DEMO1', second_member_id: 'A1' } });
    await details.getByLabel('Member ID', { exact: true }).fill('A2');
    await details.locator('button:has-text("Save")').click();
    await page.locator('text=has changed this patient\'s insurance meanwhile').first().waitFor();
    check(chart().insurance_member_id === 'B1' && await details.getByLabel('Member ID', { exact: true }).inputValue() === 'B1', 'the form shows what is on file now');
    // DEMO2 is the first insurer now: a correction has to say that it has a claim already, as the second one
    await b.reload();
    await b.getByRole('tab', { name: /^All/ }).click();
    await row.first().locator('button', { hasText: /Correct|take back/ }).click();
    const correct = b.getByTestId('correct-form'), had = sql(`SELECT payer_claim_number AS n FROM second_claims WHERE encounter_id = '${e}' AND paid_amount IS NOT NULL ORDER BY posted_at DESC`)[0].n;
    await correct.locator('label', { hasText: `got this visit as the second insurer, number ${had}` }).click();
    check(await correct.getByLabel(/Payer.s claim number/).inputValue() === had, 'and its number is filled in');
    await correct.scrollIntoViewIfNeeded(); await shot(b, '9_correct');
    // the second plan is typed while somebody corrects the first one's member number: what was typed stays
    await api(`/patients/${pid}`, { method: 'PATCH', token: desk, body: { insurance_member_id: 'B7' } });
    await box2().getByLabel('Member ID (second)').fill('A7');
    await details.locator('button:has-text("Save")').click();
    await page.locator('text=has changed this patient\'s insurance meanwhile').first().waitFor();
    check(await box2().getByLabel('Member ID (second)').inputValue() === 'A7', 'what was typed about the other plan is kept');
    await box2().getByLabel('Payer ID (second)').fill('');
    check(await box2().isVisible(), 'emptying a box does not take it away');
    check(errs.length === 0, 'no page errors: ' + errs.join(' | '));
  } catch (x) { if (page) await shot(page, 'failed'); throw x; } finally { await browser.close(); }
  console.log('second insurer: all checks passed');
})().catch((x) => { console.error(x); process.exit(1); });
