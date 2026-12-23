// Real-stack check of claim correction (app/claims.py, migration 017): the biller, in the real web app against FastAPI +
// PostgreSQL + the real worker code (stub clearinghouse), turns a denied claim into a paid replacement, then tries to bill
// the other eye, which waits for the physician's confirmation. Run with e2e/real_stack.sh. Synthetic patient only.
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const OUTBOX = fs.mkdtempSync('/tmp/claims-outbox-');
const PASSWORD = 'demo-password-1234';   // seed.DEMO_PASSWORD (synthetic accounts)
fs.mkdirSync(SHOTS, { recursive: true });

function check(ok, msg) { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); }
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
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
// The other real-stack scripts may have enrolled these accounts already: start this one from a clean second factor.
execFileSync('psql', [OWNER, '-q', '-c', "UPDATE users SET mfa_secret = NULL, mfa_enabled = false WHERE email IN ('provider@demo.example', 'biller@demo.example')"]);
async function apiLogin(email) {
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  secrets[email] = (await api('/auth/mfa/enroll', { method: 'POST', token: r.pending_token })).secret;
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const prov = await apiLogin('provider@demo.example'), bill = await apiLogin('biller@demo.example');
  const last = 'Synthclaim' + Date.now().toString(36);
  const p = await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Claim', last_name: last, dob: '1950-01-02', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' } });
  const e = (await api('/encounters', { body: { patient_id: p.patient_id }, token: prov })).encounter_id;
  const n = await api(`/encounters/${e}/process`, { token: prov, body: { transcript: 'Macula OS subretinal fluid. Eylea injection OS. Assessment: wet AMD OS. Plan: return 4 weeks.' } });
  await api(`/encounters/${e}/sign`, { token: prov, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) });
  const claims = () => sql(`SELECT * FROM billing_claims WHERE encounter_id = ${lit(e)} ORDER BY created_at`);
  const notes = () => JSON.stringify(sql(`SELECT * FROM notes WHERE encounter_id = ${lit(e)} AND kind = 'signed'`));
  const signedNote = notes();
  // nobody said which drug was injected, so the claim waits for that answer (prices_real.js)
  const { claim_id: first, to_do } = claims()[0];
  await api(`/claims/${first}/drug`, { token: bill, body: { drug: to_do[0].drug, not_billed: 'a sample' } });
  await api(`/claims/${first}/approve`, { method: 'POST', token: bill });
  work();
  check(claims()[0].clearinghouse_status === 'accepted', 'the signed claim was accepted by the stub clearinghouse');

  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  const errs = []; page.on('pageerror', (x) => errs.push(x.message));
  try {
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', 'biller@demo.example');
    await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets['biller@demo.example']));
    await page.click('button:has-text("Sign in")');
    await page.waitForURL('**/claims');
    const row = page.locator('tr', { hasText: last });
    const all = () => page.click('[role=tab]:has-text("All")');
    await all(); await row.locator('button:has-text("Post 835")').click();
    await row.locator('.pill:has-text("denied")').waitFor();
    const denied = claims()[0];
    check(denied.denial_code === 'CO-197', 'the payer denied it: no prior authorization');
    check(await row.locator('button:has-text("Resend")').count() === 0, 'a denied claim offers no plain resend');

    const pa = await api(`/patients/${p.patient_id}/prior-auths`, { token: bill, body: { cpt_code: '67028', drug: 'Avastin', eye: 'OS' } });
    await row.locator('button:has-text("Correct")').click();
    const form = page.locator('[data-testid=correct-form]');
    await form.waitFor();
    check(await form.getByLabel('Prior authorization number').inputValue() === pa.auth_number, 'the authorization on file is already filled in');
    check(await form.getByLabel("Payer's claim number").inputValue() === denied.payer_claim_number, "the payer's claim number is already filled in");
    await form.getByLabel('What was wrong').fill('Prior authorization obtained');
    await page.screenshot({ path: `${SHOTS}/claims_1_correct.png`, fullPage: true });
    await form.locator('button:has-text("Save corrected claim")').click();
    await page.waitForSelector('text=Corrected claim saved');
    check(claims().length === 2 && claims()[1].clearinghouse_status === 'review', 'a second claim version waits for approval');
    await row.locator('button:has-text("Approve and submit")').click();
    await page.waitForSelector('text=/: approved, [$]/');
    work();
    const v2 = claims()[1], edi = fs.readFileSync(`${OUTBOX}/${v2.claim_id}.837`, 'utf8');
    check(edi.includes('*11:B:7*') && edi.includes(`REF*F8*${denied.payer_claim_number}~`) && edi.includes(`REF*G1*${pa.auth_number}~`), 'the 837 replaces the denied claim and carries the authorization');
    await page.reload(); await all(); await row.locator('button:has-text("Post 835")').click();
    await row.locator('.pill:has-text("paid")').waitFor();
    await row.locator('button:has-text("History")').click();
    await page.waitForSelector('[data-testid=claim-detail] li:nth-child(2)');
    const hist = await page.innerText('[data-testid=claim-detail]');
    check(hist.includes('denied CO-197') && hist.includes('Prior authorization obtained'), 'history shows the denial and the correction');
    await page.screenshot({ path: `${SHOTS}/claims_2_history.png`, fullPage: true });
    const v1 = claims()[0]; delete v1.superseded_at; const was = { ...denied }; delete was.superseded_at;
    check(JSON.stringify(v1) === JSON.stringify(was), 'the denied claim is unchanged in PostgreSQL');

    // the other eye: not what the physician signed
    await page.click('[data-testid=claim-detail] button:has-text("Close")');
    await row.locator('button:has-text("Correct")').click();
    await form.getByLabel('Modifiers for 67028').fill('RT');
    await form.getByLabel('What was wrong').fill('Injection was in the right eye');
    await form.locator('button:has-text("Save corrected claim")').click();
    await page.waitForSelector('text=waits for the physician to confirm');
    const approve = row.locator('button:has-text("Approve and submit"):enabled');
    await row.locator('text=Waiting for Demo Provider to confirm: 67028-RT').waitFor();
    check(await approve.count() === 0, 'the claim cannot be approved while the note does not support it');
    await page.screenshot({ path: `${SHOTS}/claims_3_waiting.png`, fullPage: true });
    check(sql(`SELECT 1 FROM tasks WHERE encounter_id = ${lit(e)} AND role = 'provider' AND status = 'open' AND detail LIKE '%67028-RT%'`).length === 1, 'the physician has a task naming the code');
    // the physician answers from their task list
    const doc = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage(); doc.on('pageerror', (x) => errs.push(x.message));
    await doc.goto(WEB + '/');
    await doc.fill('input[autocomplete=username]', 'provider@demo.example'); await doc.fill('input[type=password]', PASSWORD);
    await doc.click('button:has-text("Continue")');
    await doc.fill('input[autocomplete=one-time-code]', await freshCode(secrets['provider@demo.example']));
    await doc.click('button:has-text("Sign in")'); await doc.waitForURL('**/worklist'); await doc.goto(WEB + '/tasks');
    await doc.locator('.li', { hasText: last }).locator('button:has-text("Answer")').click(); await doc.waitForURL('**/claims');
    const drow = doc.locator('tr', { hasText: last });
    await drow.locator('button:has-text("Answer")').click();
    check(await drow.locator('button:has-text("Correct"), button:has-text("Approve")').count() === 0, 'the physician sees no billing buttons');
    await doc.getByLabel('What was done, or why not').fill('Correction: the injection was given in the right eye.');
    await doc.screenshot({ path: `${SHOTS}/claims_4_answer.png`, fullPage: true });
    await doc.click('button:has-text("Yes: amend the note and confirm")'); await doc.waitForSelector('text=Amendment added');
    await page.reload(); await row.locator("text=not on the patient's chart").waitFor();
    check(await approve.count() === 0, 'the chart still has the injection in the left eye: the claim waits');
    const [{ treatment_id: old, name, done_on }] = sql(`SELECT * FROM treatments WHERE encounter_id = ${lit(e)}`);
    await api(`/treatments/${old}/remove`, { token: prov, body: { reason: 'It was the right eye' } });
    await api(`/patients/${p.patient_id}/treatments`, { token: prov, body: { name, eye: 'OD', done_on } });
    await page.reload(); await row.locator('button:has-text("Drug")').click();
    await page.getByLabel(/not billed, because/).fill('a sample'); await page.click('button:has-text("Do not bill it")');
    await approve.waitFor();
    await approve.click();
    await page.waitForSelector('text=/: approved, [$]/');
    check(['pending', 'queued'].includes(claims()[2].clearinghouse_status), 'after the physician confirms, the biller can approve it');
    check(notes() === signedNote, 'the signed note is unchanged');

    // the payer never answers: 40 days later (moved in the test database) the claim is on the biller's list
    work();
    const age = (set) => execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `UPDATE billing_claims SET ${set} WHERE claim_id = ${lit(claims()[2].claim_id)}`]);
    age("submitted_at = now() - interval '40 days'");
    await page.reload(); await page.click('[role=tab]:has-text("No answer")');
    await row.locator('text=No answer from the payer since').waitFor();
    await row.locator('button:has-text("Still waiting")').click();
    await page.getByLabel('What the payer said').fill('Received, in process');
    await page.screenshot({ path: `${SHOTS}/claims_5_no_answer.png`, fullPage: true });
    await page.click('button:has-text("Keep waiting")'); await page.waitForSelector('text=Back on this list on');
    await row.waitFor({ state: 'detached' }).catch(() => {});     // the message comes first, then the list is read again
    check(await row.count() === 0 && claims()[2].check_on !== null, 'after asking the payer it is off the list until the chosen day');
    age('check_on = current_date');
    await page.reload(); await page.click('[role=tab]:has-text("No answer")'); await row.locator('button:has-text("Correct")').click();
    await form.getByLabel('What was wrong').fill('Payer has no record of it');
    await form.getByLabel('the payer does not have this claim').check();
    await form.locator('button:has-text("Save corrected claim")').click(); await page.waitForSelector('text=Corrected claim saved');
    check(claims().length === 4 && claims()[2].submitted_at && claims()[2].superseded_at, 'sent again as a new claim; the first sending stays on file');
    await page.click('[role=tab]:has-text("Needs review")'); await row.locator('button:has-text("History")').click();
    await page.waitForSelector('[data-testid=claim-detail] >> text=Received, in process');
    await page.click('button:has-text("The payer answered this one after all")');
    await page.waitForSelector('button:has-text("The payer answered this one after all")', { state: 'detached' });
    check(claims()[2].posted_at !== null, 'a late answer is recorded on the claim that was replaced');
    await page.screenshot({ path: `${SHOTS}/claims_6_late_answer.png`, fullPage: true });
    await row.locator('button:has-text("Approve and submit")').click(); await page.waitForSelector('text=meanwhile decided');
    // paid after all: the correction is not needed, and closing it takes it off the list
    await row.locator('button:has-text("Correct or close")').click();
    const close = page.locator('[data-testid=close-form]');
    await close.getByLabel('Why').fill('The earlier claim was paid');
    await page.screenshot({ path: `${SHOTS}/claims_7_close.png`, fullPage: true });
    await close.locator('button:has-text("Close claim")').click(); await page.waitForSelector('text=Claim closed');
    await page.waitForFunction((n) => ![...document.querySelectorAll('tr')].some((r) => r.textContent.includes(n)), last);
    await page.click('[role=tab]:has-text("Closed")'); await row.locator('text=The earlier claim was paid').waitFor();
    check(claims()[3].closed_at !== null && claims()[3].clearinghouse_status === 'review', 'a claim no longer needed is closed with a reason and never sent');
    await page.screenshot({ path: `${SHOTS}/claims_8_closed.png`, fullPage: true });

    // it should never have been billed: the payer is asked to take the paid claim back
    await row.locator('button:has-text("Correct")').click();
    const back = page.locator('[data-testid=void-form]');
    await back.getByLabel('Why').fill('Billed to the wrong patient');
    await page.screenshot({ path: `${SHOTS}/claims_9_take_back.png`, fullPage: true });
    await back.locator('button:has-text("Take claim back")').click(); await page.waitForSelector('text=Ready to take back');
    await row.locator('button:has-text("Approve and submit")').click(); await page.waitForSelector('text=/: approved, [$]/');
    work();
    const edi8 = fs.readFileSync(`${OUTBOX}/${claims()[4].claim_id}.837`, 'utf8');
    check(edi8.includes('*11:B:8*') && edi8.includes(`REF*F8*${claims()[2].payer_claim_number}~`), "the 837 takes the paid claim back by the payer's number");
    await page.reload(); await all(); await row.locator('button:has-text("Post 835")').click();
    await row.locator('.pill:has-text("taken back")').waitFor();
    await row.locator('button:has-text("Bill again")').click(); await page.waitForSelector('text=Bill this visit again');
    check(await back.count() === 0, 'a claim that was taken back cannot be taken back twice');
    await page.screenshot({ path: `${SHOTS}/claims_10_taken_back.png`, fullPage: true });

    // the patient changed plans since: the biller says which one the visit belongs to, and the new one gets a new claim
    await api(`/patients/${p.patient_id}`, { method: 'PATCH', token: prov, body: { insurance_payer_id: 'DEMO2', insurance_member_id: 'M22' } });
    await page.reload(); await all(); await row.locator('button:has-text("Bill again")').click();
    await page.waitForSelector("text=Which insurer covered this visit?");
    await form.getByLabel('What was wrong').fill('DEMO2 covered this visit');
    await form.locator('button:has-text("Save corrected claim")').click();
    check(claims().length === 5, 'nothing is saved until an insurer is chosen');
    await form.getByLabel('DEMO2').check();
    await page.screenshot({ path: `${SHOTS}/claims_11_insurer.png`, fullPage: true });
    await form.locator('button:has-text("Save corrected claim")').click(); await page.waitForSelector('text=Corrected claim saved');
    await row.locator('button:has-text("Approve and submit")').click(); await page.waitForSelector('text=/: approved, [$]/');
    work();
    const ediB = fs.readFileSync(`${OUTBOX}/${claims()[5].claim_id}.837`, 'utf8');
    check(claims()[4].payer_id === 'DEMO1' && ediB.includes('*PI*DEMO2~') && ediB.includes('*MI*M22~') && ediB.includes('*11:B:1*') && !ediB.includes('REF*F8'), 'the new insurer gets a new claim, without the old one\'s number');
    check(errs.length === 0, 'no page errors: ' + errs.join(' | '));
    console.log('PASS claims_real');
  } catch (x) {
    await page.screenshot({ path: `${SHOTS}/claims_failure.png`, fullPage: true }).catch(() => {}); throw x;
  } finally { await browser.close(); }
})().catch((x) => { console.error(x); process.exit(1); });
