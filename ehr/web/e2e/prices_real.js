// Real-stack check of clean claims (app/charges.py, migration 041): an ordinary visit's claim goes without the biller; a service without a price waits until
// the administrator enters one; the drug the physician named is billed by itself, Avastin is asked. Run with e2e/real_stack.sh. Synthetic patients only.
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const OUTBOX = fs.mkdtempSync('/tmp/prices-outbox-');
const PASSWORD = 'demo-password-1234';   // seed.DEMO_PASSWORD (synthetic accounts)
fs.mkdirSync(SHOTS, { recursive: true });

function check(ok, msg) { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); }
function sql(q) { return JSON.parse(execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', `SELECT coalesce(json_agg(t), '[]') FROM (${q}) t`], { encoding: 'utf8' })); }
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
const secrets = {}, WHO = ['provider', 'biller', 'admin'].map((x) => x + '@demo.example');
execFileSync('psql', [OWNER, '-q', '-c', `UPDATE users SET mfa_secret = NULL, mfa_enabled = false WHERE email IN (${WHO.map((x) => `'${x}'`)})`, '-c', 'DELETE FROM clinic_prices']);
async function apiLogin(email) {
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  secrets[email] = (await api('/auth/mfa/enroll', { method: 'POST', token: r.pending_token })).secret;
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const [prov] = await Promise.all(WHO.map(apiLogin));
  const stamp = Date.now().toString(36);
  let k = 0;
  async function visit(transcript, { drug, test, again, separate } = {}) {   // signed as the visit page does it; returns the patient's last name
    const last = again?.last ?? `Synthprice${++k}${stamp}`;
    const p = again?.p ?? await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Price', last_name: last, dob: '1950-01-02', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' } });
    const e = (await api('/encounters', { body: { patient_id: p.patient_id }, token: prov })).encounter_id;
    const n = await api(`/encounters/${e}/process`, { token: prov, body: { transcript } });
    if (test) n.billing.diagnostics.push(test);
    if (separate) n.billing.visit_code.modifiers = ['25'];
    const inj = n.billing.procedures.find((x) => x.code === '67028');
    await api(`/encounters/${e}/sign`, { token: prov, body: { ...Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((x) => [x, n[x]])),
      treatments: inj ? [{ code: '67028', eye: 'OD', drug }] : [] } });
    return { last, p, claim: () => sql(`SELECT b.* FROM billing_claims b WHERE encounter_id = '${e}'`)[0] };
  }
  const plain = await visit('Lens OD 2+ NS. Assessment: cataract OD. Plan: return 1 year.');
  const field = await visit('Disc OD 0.8. Visual field done today, right eye. Assessment: open-angle glaucoma OD. Plan: return 4 months.', { test: { code: '92083', description: 'Visual field', modifiers: [] } });
  const inject = 'Macula OD subretinal fluid. Faricimab injection OD today. Assessment: wet AMD OD. Plan: return 6 weeks.';
  const vabysmo = await visit(inject, { drug: 'Vabysmo (faricimab) 6 mg' });
  const avastin = await visit(inject.replace('Faricimab', 'Avastin'), { drug: 'Avastin (bevacizumab)' });
  check(plain.claim().clearinghouse_status === 'pending', 'an ordinary visit: its claim goes without the biller');
  check([field, vabysmo, avastin].every((v) => v.claim().clearinghouse_status === 'review'), 'no price or an open drug question: the claim waits');

  const browser = await chromium.launch(), errs = [];
  async function signIn(email, home) {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
    page.on('pageerror', (x) => errs.push(x.message)); page.setDefaultTimeout(15000);
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
    await page.click('button:has-text("Sign in")'); await page.waitForURL('**' + home);
    return page;
  }
  const page = await signIn('biller@demo.example', '/claims'); let other;
  try {
    const row = (v, p = page) => p.locator('tr', { hasText: v.last });
    const send = (v) => row(v).locator('button:has-text("Approve and submit")');
    await row(field).locator('text=No price for 92083 (Visual field test)').waitFor();
    check(await send(field).isDisabled() && await send(vabysmo).count() === 0 && await send(avastin).count() === 0, 'none of them can be approved yet');
    await row(vabysmo).locator('text=Did the clinic pay for the drug?').waitFor();
    await page.screenshot({ path: `${SHOTS}/prices_1_claims.png`, fullPage: true });
    await row(field).locator('a:has-text("your administrator enters it")').click();
    await page.locator('td:has-text("92083")').first().waitFor();
    check(await page.locator('button:has-text("Enter price")').count() === 0, 'the biller reads the price list, the administrator changes it');

    const boss = await signIn('admin@demo.example', '/schedule'); other = boss;
    await boss.goto(WEB + '/claims/prices');
    await boss.locator('.callout button:has-text("92083")').click();
    const form = boss.getByTestId('price-form');
    await form.getByLabel(/^Price/).fill('0');
    await form.locator('text=never charged for').waitFor();
    await form.locator('button:has-text("Save")').click();
    check(sql('SELECT 1 AS x FROM clinic_prices').length === 0, 'a price of 0 is saved only when it is said to be meant');
    await form.getByLabel(/^Price/).fill('64.50');
    await form.locator('button:has-text("Save")').click();
    await boss.locator('text=/92083: [$]64.50. [1-9][0-9]* waiting claims? updated/').waitFor();
    await boss.goto(WEB + '/claims/prices?code=J2777');
    await form.getByLabel(/^Price/).fill('38.5');
    await form.locator('text=6 mg is 60 units: $2310.00 for one eye').waitFor();
    await boss.screenshot({ path: `${SHOTS}/prices_2_list.png`, fullPage: true });
    await form.locator('button:has-text("Save")').click();
    await boss.locator('text=J2777: $38.50').waitFor();
    check(await boss.locator('.callout button:has-text("92083")').count() === 0, 'no claim waits for a price any more');

    await page.goto(WEB + '/claims');
    await row(avastin).locator('button:has-text("Drug…")').click();
    const box = page.getByTestId('drug-box');
    await box.locator('text=Every payer wants bevacizumab billed in its own way').waitFor();
    check(await box.locator('label:has-text("Drug code") input').inputValue() === '', 'Avastin is asked, and nothing is suggested the first time');
    await page.screenshot({ path: `${SHOTS}/prices_3_drug.png`, fullPage: true });
    await box.locator('label:has-text("Drug code") input').fill('j2777'); await box.locator('label:has-text("Units given") input').fill('1');
    await box.getByLabel('It came from').selectOption('false'); await box.locator('button:has-text("Bill it this way")').click();
    await box.locator('.alert:has-text("the chart says Avastin")').waitFor();
    check(true, 'the code of another drug is refused');
    await box.locator('text=not billed, because').first().waitFor();
    await box.locator('label:has-text("it is not billed") input').fill('sent by a specialty pharmacy'); await box.locator('button:has-text("Do not bill it")').click();
    await box.locator('text=not billed: sent by a specialty pharmacy').waitFor();
    await page.waitForFunction((n) => { const r = [...document.querySelectorAll('tr')].find((x) => x.textContent.includes(n)); return [...(r?.querySelectorAll('button') ?? [])].find((b) => b.textContent === 'Approve and submit')?.disabled === false; }, avastin.last);
    check(true, 'the answer opens the way to approval');
    await row(vabysmo).locator('button:has-text("Drug…")').click();
    await box.locator('text=The chart says 6 mg').waitFor();
    check(await box.getByLabel('Drug code').inputValue() === 'J2777' && await box.getByLabel('Units given').inputValue() === '60', 'the first Vabysmo of a patient: code and units stand ready');
    await page.screenshot({ path: `${SHOTS}/prices_4_first.png`, fullPage: true });
    await box.locator('button:has-text("bill it this way")').click();
    await row(vabysmo).locator('text=67028-RT · J2777-JZ x60').waitFor();
    check(true, 'one press, and the drug stands on the claim: 60 units, nothing thrown away');
    for (const v of [vabysmo, avastin]) { await row(v).locator('button:has-text("add 25")').click(); await row(v).locator('text=92012-25').waitFor(); }
    check(await page.locator('button:has-text("add 25")').count() === 0, 'one press says that the exam beside the injection was separate work');
    for (const v of [field, vabysmo, avastin]) { await send(v).click(); await send(v).waitFor({ state: 'detached' }); }
    for (let i = 0; i < 6 && [plain, field, vabysmo, avastin].some((v) => v.claim().clearinghouse_status !== 'accepted'); i++) work();
    check([plain, field, vabysmo, avastin].every((v) => v.claim().clearinghouse_status === 'accepted'), 'all four were accepted by the stub clearinghouse');
    const edi = (v) => fs.readFileSync(path.join(OUTBOX, v.claim().claim_id + '.837'), 'utf8');
    const next = await visit(inject, { drug: 'Vabysmo', again: vabysmo, separate: true });
    const second = sql(`SELECT b.clearinghouse_status, b.total_charges FROM billing_claims b JOIN encounters USING (encounter_id) WHERE patient_id = '${next.p.patient_id}' ORDER BY b.created_at DESC`)[0];
    check(second.clearinghouse_status === 'pending' && Number(second.total_charges) > 2310, 'the next injection of the same drug goes by itself');
    check(edi(vabysmo).includes('SV1*HC:J2777:JZ*2310.00*UN*60*'), 'the 837 carries the drug with its units and price');
    check(edi(field).includes('SV1*HC:92083*64.50*UN*1*') && !edi(avastin).includes('J'  + '9035'), 'the visual field at the clinic\'s price; the pharmacy\'s Avastin is not billed');
    check(!errs.length, 'no page errors' + (errs.length ? ': ' + errs.join(' | ') : ''));
    console.log('PASS prices_real');
  } catch (x) { await (other ?? page).screenshot({ path: `${SHOTS}/prices_FAILED.png`, fullPage: true }); throw x; } finally { await browser.close(); }
})().catch((x) => { console.error(x); process.exit(1); });
