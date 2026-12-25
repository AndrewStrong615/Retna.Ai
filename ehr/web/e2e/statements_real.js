// Real-stack check of statements and receipts on paper (app/statements.py, migration 057): the front desk prints the statements of everybody who is due with
// one press, prints them again, loses an answer without printing anybody twice, takes a payment and prints its receipt, takes the payment back, and prints the
// letter that takes back a statement which asks for too much. What the printer gets is read in the browser's print view, and the sheets are counted in its PDF. Run with e2e/real_stack.sh. Synthetic patients only.
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const OUTBOX = fs.mkdtempSync('/tmp/statements-outbox-'), PASSWORD = 'demo-password-1234';   // seed.DEMO_PASSWORD (synthetic accounts)
fs.mkdirSync(SHOTS, { recursive: true });
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const psql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
const work = () => execFileSync('python', ['-c', 'from app import db, worker; print(worker.run_once()); db.close_all()'], { cwd: path.join(__dirname, '../../backend'),   // one pass of the real billing worker, as its own database role
  env: { ...process.env, APP_MODE: 'test', OUTBOX_DIR: OUTBOX, WORKER_DATABASE_URL: OWNER.replace(/\/\/[^@]+@/, '//ehr_worker:ehr_worker_dev@') } });
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return JSON.parse(text);
}
const secrets = {}, WHO = ['provider', 'biller', 'frontdesk', 'admin'].map((x) => x + '@demo.example');
psql(`UPDATE users SET mfa_secret = NULL, mfa_enabled = false WHERE email IN (${WHO.map((x) => `'${x}'`)})`);
async function apiLogin(email) {
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  secrets[email] = (await api('/auth/mfa/enroll', { method: 'POST', token: r.pending_token })).secret;
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const [prov, bill, desk, admin] = [await apiLogin(WHO[0]), await apiLogin(WHO[1]), await apiLogin(WHO[2]), await apiLogin(WHO[3])];
  await api('/clinic/details', { method: 'PATCH', token: admin, body: { name: 'Lakeside Eye Clinic', address_line: '12 Harbor Road', city: 'Springfield', state: 'IL', zip: '62701', phone: '(217) 555-0140' } });
  const doc = (await api('/auth/me', { token: prov })).user_id, mark = Date.now().toString(36);
  const owing = async (first, more = {}) => {      // a patient whose insurer paid and left $40 to them
    const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: first, last_name: 'Synthpaper' + mark, dob: '1950-01-02', phone: '555-0102', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9', ...more } });
    const a = await api('/appointments', { token: desk, body: { patient_id: p.patient_id, provider_id: doc, starts_at: new Date().toISOString(), reason: 'cataract check' } });      // checking in asks the insurer, which tells the copay
    const e = (await api(`/appointments/${a.appointment_id}/check-in`, { method: 'POST', token: desk })).encounter.encounter_id, n = await api(`/encounters/${e}/process`, { token: prov, body: { transcript: 'Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year.' } });
    const claim = (await api(`/encounters/${e}/sign`, { token: prov, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) })).claim;
    if (claim.clearinghouse_status === 'review') await api(`/claims/${claim.claim_id}/approve`, { method: 'POST', token: bill });
    work(); await api(`/claims/${claim.claim_id}/remit`, { method: 'POST', token: bill });
    return { ...p, claim: claim.claim_id };
  };
  const ada = await owing('Ada', { address_line: '4 Elm Street', city: 'Springfield', state: 'IL', zip: '62702', language: 'Spanish', needs_interpreter: true }), ben = await owing('Ben');
  const onFile = (p) => Number(psql(`SELECT count(*) FROM patient_statements WHERE patient_id = '${p.patient_id}'`));

  const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: 'UTC' })).newPage(), errs = [];
  page.on('pageerror', (x) => errs.push(x.message)); page.setDefaultTimeout(20000);
  await page.addInitScript(() => { window.printed = 0; window.print = () => { window.printed++; }; });
  const pressed = (n) => page.waitForFunction((k) => window.printed === k, n);
  const paper = async (name) => {      // what the printer gets, sheet by sheet
    const pdf = await page.pdf({ path: `${SHOTS}/statements_${name}.pdf`, format: 'Letter', preferCSSPageSize: true }), n = pdf.toString('latin1').match(/\/Type \/Page\b(?!s)/g).length;
    await page.emulateMedia({ media: 'print' }); const text = (await page.locator('body').innerText()).replace(/\s+/g, ' '), sheets = (await page.locator('.papers .sheet').allInnerTexts()).map((x) => x.replace(/\s+/g, ' ')); await page.emulateMedia({ media: null });
    if (sheets.length) check(n === sheets.length && text.replace(/ /g, '') === sheets.join('').replace(/ /g, ''), `${name}: ${n} sheets, and nothing else on them`);
    return sheets.length ? sheets : [text];
  };
  try {
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', WHO[2]); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[WHO[2]])); await page.click('button:has-text("Sign in")'); await page.waitForURL('**/schedule');

    // 1. everybody's statements with one press
    const box = page.getByTestId('statements'), row = (p) => page.locator('tr', { hasText: `${p.last_name}, ${p.first_name}` });
    await page.goto(WEB + '/balances');
    await row(ada).getByText('Not printed yet').waitFor();
    const due = (await api('/statements', { token: desk })).due; check(due >= 2, `${due} statements are due`);
    await page.screenshot({ path: `${SHOTS}/statements_1_balances.png`, fullPage: true });
    // no answer gets through until the page gives up: pressing again prints the same people, nobody twice
    let lost = true, tries = 0;
    await page.route('**/api/statements', async (r) => { if (r.request().method() !== 'POST' || !lost) return r.fallback(); tries++; await r.fetch(); await r.abort(); });
    await box.getByRole('button', { name: `Print ${due} statements` }).click();
    await box.locator('.bad').waitFor({ timeout: 60000 }); lost = false; check(tries > 1, `the page asked ${tries} times by itself`); check(await page.evaluate(() => window.printed) === 0 && onFile(ada) === 1, 'the answer is lost: nothing is printed, and it says so');
    check(await box.getByRole('button', { name: 'Print them again' }).count() === 0, 'only one button says what to do now');
    await box.getByRole('button', { name: 'Print again', exact: true }).click(); await pressed(1);
    check(onFile(ada) === 1 && onFile(ben) === 1, 'pressed again: the same statements, nobody has two');
    const all = await paper('2_all');
    check(all.length === due, `the printer gets ${due} sheets, one page each`);
    const hers = all.find((x) => x.includes('Ada Synthpaper'));
    check(['Lakeside Eye Clinic', '12 Harbor Road', '(217) 555-0140', '4 Elm Street', 'Springfield, IL 62702', 'Please pay $40.00', 'Insurance paid', 'Payments are counted toward the oldest visit first'].every((x) => hers.includes(x)), 'it says clinic, patient, address, amount, whom to call');
    check(!/cataract|nuclear|H25|99\d{3}|1950/i.test(all.join(' ')) && !/Balances|Schedule|Print/.test(all.join(' ')), 'no diagnosis, no code, no birthday, nothing of the screen');
    await page.getByTestId('to-hand').getByText(/Ben Synthpaper/).waitFor(); check(true, 'who has no address is named');
    await row(ada).getByText(/^Printed /).waitFor(); await box.getByText('No statement is due').waitFor();
    await page.screenshot({ path: `${SHOTS}/statements_3_printed.png`, fullPage: true });
    let once = 1; await page.route('**/api/statements', async (r) => { if (r.request().method() !== 'POST' || !once--) { once = 0; return r.fallback(); } await r.fetch(); await r.abort(); });      // one lost answer: the page heals it, without a press
    await box.getByRole('button', { name: 'Print them again' }).click(); await pressed(2);
    check((await paper('4_again')).length === due && onFile(ada) === 1, 'printed again after a paper jam: the same pages, nothing new on file');

    // 2. one patient's page: what goes to the printer from the browser's own menu is not a statement
    await row(ada).getByRole('link', { name: 'Statement' }).click(); await page.getByTestId('printed').waitFor();
    await page.getByText('Interpreter needed: Spanish').waitFor(); await page.getByTestId('statement-paper').waitFor();
    await page.screenshot({ path: `${SHOTS}/statements_5_page.png`, fullPage: true });
    check(/Nothing was printed/.test((await paper('menu')).join(' ')), "the browser's own print command gives no statement");

    await page.getByRole('button', { name: 'Print it again' }).click(); await pressed(1);
    check((await paper('6_same')).length === 1 && onFile(ada) === 1, 'the page of today printed once more is not a second statement');

    // 3. she pays; the receipt is one press away, now and later; the statement has nothing left to ask
    await page.goto(WEB + `/patient?id=${ada.patient_id}`);
    const acc = page.getByTestId('account'), form = page.getByTestId('payment-form');
    await acc.getByRole('button', { name: 'Record payment' }).click(); await form.getByLabel('How').selectOption('check'); await form.getByRole('button', { name: 'Save' }).click();
    await acc.getByTestId('saved').getByRole('button', { name: 'Print receipt' }).click(); await pressed(1);
    await page.screenshot({ path: `${SHOTS}/statements_6_account.png`, fullPage: true });
    let slip = await paper('7_receipt');
    check(slip.length === 1 && ['Receipt', 'Paid $40.00', 'Ada Synthpaper', 'Check', 'Receipt number'].every((x) => slip[0].includes(x)) && !/does not count|Record payment/.test(slip[0]), 'the receipt says who, what, when and how');
    const other = await page.context().newPage(); await other.goto(WEB + `/statement?id=${ada.patient_id}`); await other.getByTestId('nothing').waitFor();
    check(await other.getByRole('button', { name: /^Print/ }).count() === 0, 'paid: there is nothing to print again'); await other.close();
    await acc.getByRole('button', { name: 'Entered by mistake' }).click(); await acc.getByLabel('What was wrong').fill('The check came back'); await acc.getByRole('button', { name: 'Void it' }).click();
    await acc.getByText('owes $40.00').waitFor();
    await acc.getByRole('button', { name: 'Receipt', exact: true }).click(); await pressed(2);
    slip = await paper('8_receipt_back'); check(/This receipt does not count/.test(slip[0]) && !/Thank you/.test(slip[0]), 'a payment that was taken back says so on its receipt');

    // 4. the biller writes Ben's bill off: the page Ben holds asks for too much, and the next press prints a letter that takes it back
    await api(`/patients/${ben.patient_id}/write-offs`, { token: bill, body: { payment_id: crypto.randomUUID(), claim_id: ben.claim, amount: '40.00', reason: 'our mistake' } });
    await page.goto(WEB + '/balances');
    await page.getByTestId('takes-back').getByText('Ben Synthpaper').waitFor(); await page.screenshot({ path: `${SHOTS}/statements_9_takes_back.png`, fullPage: true });
    await page.goto(WEB + `/statement?id=${ben.patient_id}`); await page.getByTestId('too-much').waitFor();
    await page.getByTestId('earlier').getByRole('button', { name: 'Show' }).click(); check(await page.getByTestId('statement-paper').count() === 2, 'the earlier page can be looked at');
    await page.screenshot({ path: `${SHOTS}/statements_10_letter.png`, fullPage: true });
    // the same page stands open at another desk, which prints first
    const desk2 = await page.context().newPage(); await desk2.goto(WEB + `/statement?id=${ben.patient_id}`); await desk2.getByRole('button', { name: 'Print', exact: true }).waitFor();
    await page.getByRole('button', { name: 'Print', exact: true }).click(); await pressed(1);
    await desk2.getByRole('button', { name: 'Print', exact: true }).click(); await desk2.getByText('was printed a moment ago').waitFor(); await desk2.getByRole('button', { name: 'Print it again' }).waitFor();
    check(onFile(ben) === 2, 'two desks: one letter, and the second desk is told'); await desk2.close();
    const letter = await paper('11_letter');
    check(letter.length === 1 && /Please do not pay our earlier statement of/.test(letter[0]) && /You do not owe us anything now/.test(letter[0]) && !/How to pay|Please pay/.test(letter[0]), 'the letter takes the old page back');
    await page.getByTestId('nothing').getByText('Nothing left to pay').waitFor();
    await page.getByRole('button', { name: 'Print it again' }).click(); await pressed(2); check(onFile(ben) === 2, 'the letter can be printed once more');
    check(!errs.length, 'no page errors: ' + errs.join(' | '));
    console.log('PASS statements_real');
  } catch (x) { await page.screenshot({ path: `${SHOTS}/statements_failure.png`, fullPage: true }).catch(() => {}); throw x; } finally { await browser.close(); }
})().catch((x) => { console.error(x); process.exit(1); });
