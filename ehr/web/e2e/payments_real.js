// Real-stack check of patient payments (app/payments.py, migration 023): the payer pays a claim and leaves the copay to the
// patient; the front desk sees it on the schedule and on Balances, records a wrong amount, voids it, records the right one,
// and nothing is owed any more. Run with e2e/real_stack.sh. Synthetic patient only.
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const OUTBOX = fs.mkdtempSync('/tmp/payments-outbox-');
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
  const prov = await apiLogin('provider@demo.example'), bill = await apiLogin('biller@demo.example'), desk = await apiLogin('frontdesk@demo.example');
  const last = 'Synthpay' + Date.now().toString(36);
  const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Pay', last_name: last, dob: '1950-01-02', phone: '555-0102', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' } });
  const doc = await api('/auth/me', { token: prov });   // not the first of /providers: earlier scripts add their own
  const a = await api('/appointments', { token: desk, body: { patient_id: p.patient_id, provider_id: doc.user_id, starts_at: new Date().toISOString(), reason: 'cataract check' } });
  const e = (await api(`/appointments/${a.appointment_id}/check-in`, { method: 'POST', token: desk })).encounter.encounter_id;
  const n = await api(`/encounters/${e}/process`, { token: prov, body: { transcript: 'Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year.' } });
  const claim = (await api(`/encounters/${e}/sign`, { token: prov, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) })).claim;
  if (claim.clearinghouse_status === 'review') await api(`/claims/${claim.claim_id}/approve`, { method: 'POST', token: bill });
  work();
  await api(`/claims/${claim.claim_id}/remit`, { method: 'POST', token: bill });
  const payments = () => sql(`SELECT * FROM patient_payments WHERE patient_id = '${p.patient_id}' ORDER BY taken_at`);

  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  const errs = []; page.on('pageerror', (x) => errs.push(x.message));
  try {
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', 'frontdesk@demo.example');
    await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets['frontdesk@demo.example']));
    await page.click('button:has-text("Sign in")');
    await page.waitForURL('**/schedule');
    const row = page.locator('tr', { hasText: last });
    await row.locator('text=owes $40.00').waitFor();
    await page.screenshot({ path: `${SHOTS}/payments_1_schedule.png`, fullPage: true });
    check(true, 'the schedule shows what the patient owes');
    await page.goto(WEB + '/balances');
    await row.locator('text=owes $40.00').waitFor();
    await page.screenshot({ path: `${SHOTS}/payments_2_balances.png`, fullPage: true });
    await row.locator('a.nmlink').click();

    const box = page.locator('[data-testid=account]'), form = page.locator('[data-testid=payment-form]'), balance = page.locator('[data-testid=balance]');
    await box.locator("text=patient's share $40.00").waitFor();
    await box.locator('button:has-text("Record payment")').click();
    check(await form.getByLabel('Amount received').inputValue() === '40.00', 'the amount owed is already filled in');
    await form.getByLabel('Amount received').fill('400');
    await page.screenshot({ path: `${SHOTS}/payments_3_form.png`, fullPage: true });
    await form.locator('button:has-text("Save")').click();
    await balance.locator('text=paid ahead $360.00').waitFor();
    await box.locator('button:has-text("Entered by mistake")').click();
    await box.getByLabel('What was wrong').fill('Typed 400 instead of 40');
    await box.locator('button:has-text("Void it")').click();
    await balance.locator('text=owes $40.00').waitFor();
    check(payments().length === 2 && payments()[1].voids === payments()[0].payment_id, 'the wrong payment is voided, and both rows stay on file');

    // answers get lost. First the whole connection: pressing Save again must not take the money twice
    // (the page sends a save again by itself: here every try is lost until `cut` is over)
    let offline = true, cut = true, lost = 0;
    await page.route('**/api/patients/*/payments', async (route) => {
      lost++;
      if (!cut) return route.continue();
      // it reaches the server, the answer does not come back
      await route.fetch(); await route.abort();
    });
    await page.route('**/api/patients/*/account', (route) => (offline && lost ? route.abort() : route.continue()));
    await box.locator('button:has-text("Record payment")').click();
    await form.getByLabel('Amount received').fill('15');
    await form.locator('button:has-text("Save")').click();
    await box.locator('.alert[role=alert]').waitFor();
    check(payments().length === 3 && lost > 1, 'sent several times by the page itself: on file once');
    offline = false; cut = false;
    await form.locator('button:has-text("Save")').click();
    await balance.locator('text=owes $25.00').waitFor();
    check(payments().length === 3, 'saving again after a lost answer records one payment, not two');
    // then only the answer: the screen looks again, finds the payment on file and does not ask for it a second time
    cut = true;
    await box.locator('button:has-text("Record payment")').click();
    await form.locator('button:has-text("Save")').click();
    await balance.locator('text=nothing owed').waitFor();
    check(await form.count() === 0 && payments().length === 4, 'a payment whose answer was lost is found on file');
    // a form changed after its first save went through must say so, not look saved
    offline = true;
    await box.locator('button:has-text("Record payment")').click();
    await form.getByLabel('Amount received').fill('5');
    await form.locator('button:has-text("Save")').click();
    await box.locator('.alert[role=alert]').waitFor();
    check(await box.locator('button:has-text("Entered by mistake")').first().isDisabled(), 'nothing else can be started while a save is unanswered');
    offline = false; cut = false;
    await form.getByLabel('Amount received').fill('7');
    await form.locator('button:has-text("Save")').click();
    await box.locator('text=already saved earlier, with other details').waitFor();
    check(payments().length === 5 && Number(payments()[4].amount) === 5, 'a changed form is not reported as saved');
    await box.locator('button:has-text("Entered by mistake")').first().click();
    await box.getByLabel('What was wrong').fill('Not received');
    await box.locator('button:has-text("Void it")').click();
    await balance.locator('text=nothing owed').waitFor();
    await page.screenshot({ path: `${SHOTS}/payments_4_paid.png`, fullPage: true });
    await page.goto(WEB + '/balances');
    await page.waitForSelector('text=owed by patients');
    check(await row.count() === 0, 'a settled patient is off the Balances list');

    // migration 037: a visit nobody insures is billed to the patient by the biller, who then writes a part off
    const last2 = 'Selfpay' + Date.now().toString(36);
    const p2 = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Una', last_name: last2, dob: '1961-01-02' } });
    const e2 = (await api('/encounters', { token: prov, body: { patient_id: p2.patient_id } })).encounter_id;
    const n2 = await api(`/encounters/${e2}/process`, { token: prov, body: { transcript: 'Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year.' } });
    const claim2 = (await api(`/encounters/${e2}/sign`, { token: prov, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n2[k]])) })).claim;
    const full = Number(claim2.total_charges);
    const bp = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
    bp.on('pageerror', (x) => errs.push(x.message));
    await bp.goto(WEB + '/');
    await bp.fill('input[autocomplete=username]', 'biller@demo.example');
    await bp.fill('input[type=password]', PASSWORD);
    await bp.click('button:has-text("Continue")');
    await bp.fill('input[autocomplete=one-time-code]', await freshCode(secrets['biller@demo.example']));
    await bp.click('button:has-text("Sign in")');
    await bp.waitForURL('**/claims');
    const cr = bp.locator('tr', { hasText: last2 });
    await cr.locator('text=no insurance on file').waitFor();
    await cr.locator('button:has-text("Approve and submit")').click();
    await bp.locator('.bad:has-text("no insurance on file")').first().waitFor();
    await cr.locator('button:has-text("Bill the patient")').click();
    const sp = bp.locator('[data-testid=self-pay-form]');
    await sp.getByLabel('Why').fill('Patient has no insurance');
    await sp.scrollIntoViewIfNeeded();
    await bp.screenshot({ path: `${SHOTS}/payments_5_self_pay.png`, fullPage: true });
    await sp.locator('button').click();
    await bp.locator(`text=The patient now owes $${full.toFixed(2)}`).waitFor();
    await bp.goto(WEB + '/balances');
    await bp.locator('[data-testid=billing-rules] input').first().waitFor();
    check(await bp.locator('[data-testid=billing-rules] input').first().isDisabled(), 'a biller sees the billing rules but cannot change them');
    await bp.screenshot({ path: `${SHOTS}/payments_6_rules.png`, fullPage: true });
    await bp.locator('tr', { hasText: last2 }).locator('a.nmlink').click();
    const bbox = bp.locator('[data-testid=account]'), bf = bp.locator('[data-testid=payment-form]'), bbal = bp.locator('[data-testid=balance]');
    await bbox.locator('button:has-text("Write off")').click();
    await bf.getByLabel('Amount the patient no longer owes').fill('60');
    await bf.getByLabel('Why').fill('Financial hardship');
    await bf.locator('button:has-text("Save")').click();
    await bbox.locator('[role=alert]:has-text("an administrator must write this off")').waitFor();
    await bf.getByLabel('Amount the patient no longer owes').fill('40');
    await bf.locator('button:has-text("Save")').click();
    await bbal.locator(`text=owes $${(full - 40).toFixed(2)}`).waitFor();
    await bbox.locator('text=written off $40.00').waitFor();
    check(await bbox.locator('button:has-text("Record refund")').count() === 0, 'forgiven money cannot be refunded');
    await bp.screenshot({ path: `${SHOTS}/payments_7_written_off.png`, fullPage: true });
    await page.goto(WEB + `/patient?id=${p2.patient_id}`);
    await box.locator('text=written off $40.00').waitFor();
    check(await box.locator('button:has-text("Write off"), button:has-text("Entered by mistake")').count() === 0, 'the front desk sees a write-off but can neither make nor undo one');
    check(errs.length === 0, 'no page errors: ' + errs.join(' | '));
    console.log('PASS payments_real');
  } catch (x) {
    await page.screenshot({ path: `${SHOTS}/payments_failure.png`, fullPage: true }).catch(() => {}); throw x;
  } finally { await browser.close(); }
})().catch((x) => { console.error(x); process.exit(1); });
