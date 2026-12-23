// Real-stack end-to-end check of the staff accounts (audit C10.3, migration 042): the administrator adds a doctor, hands over the
// one-time code, the doctor sets up password and phone alone and signs in; reset, role, closing and one's own password, all on the
// real screens (Next.js -> FastAPI -> PostgreSQL). Synthetic accounts only.
// Env as the other scripts: E2E_WEB, E2E_OWNER_URL, E2E_SHOTS (pictures of each step).
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', NEW = 'seven quiet herons at dusk', OTHER = 'nine loud geese by noon';
fs.mkdirSync(SHOTS, { recursive: true });
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const sql = (q) => execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
const DOC = `ana.ruiz.${Date.now()}@demo.example`;
const secrets = {};

(async () => {
  const browser = await chromium.launch();
  const open = async (width = 1200) => (await browser.newContext({ viewport: { width, height: 900 } })).newPage();
  const shot = (p, name) => p.screenshot({ path: `${SHOTS}/staff-${name}.png` });
  const alertText = async (p, re) => { await p.waitForFunction((s) => [...document.querySelectorAll('[role=alert]')].some((e) => new RegExp(s).test(e.textContent)), re.source); };
  async function signIn(p, email, password = PASSWORD) {
    await p.goto(WEB + '/');
    await p.fill('input[autocomplete=username]', email);
    await p.fill('input[type=password]', password);
    await p.click('button:has-text("Continue")');
    await p.waitForSelector('input[autocomplete=one-time-code]');
    if (await p.locator('pre').count()) secrets[email] = (await p.textContent('pre')).trim();
    await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
    await p.click('button:has-text("Sign in")');
    await p.waitForURL((u) => u.pathname !== '/');
  }
  async function useCode(p, email, code) {
    await p.goto(WEB + '/');
    await p.click('text=I have a one-time code');
    await p.fill('[data-testid=setup-start] input[autocomplete=username]', email);
    await p.fill('[data-testid=setup-start] input[placeholder^=XXXX]', code);
    await p.click('button:has-text("Next")');
  }
  const person = (p, name) => p.locator('[data-testid=person]', { hasText: name });
  const boss = await open(), doc = await open();
  let page = boss;
  try {
    // ---- adding a doctor ----
    sql(`UPDATE users SET npi = NULL WHERE email = 'provider@demo.example'`);
    await signIn(boss, 'admin@demo.example');
    await boss.click('nav a:has-text("Staff")');
    await boss.waitForSelector('[data-testid=person]');
    check(await boss.locator('[data-testid=one-admin]').count() === 1, 'a clinic with one administrator is told what happens if they lose their phone');
    check(/NPI missing/.test(await person(boss, 'provider@demo.example').textContent()), 'a doctor without an NPI is marked');
    await shot(boss, '1-list');
    await boss.click('button:has-text("Add a person")');
    const add = boss.locator('[data-testid=add-person]');
    await add.locator('select').selectOption('provider');
    await add.getByLabel('Name').fill('Dr. Ana Ruiz');
    await add.getByLabel('Email').fill(DOC);
    await add.getByLabel('NPI').fill('1234567890');
    await add.locator('button:has-text("Add and show")').click();
    await alertText(boss, /NPI is not valid/);
    check(sql(`SELECT count(*) FROM users WHERE email = '${DOC}'`) === '0', 'a mistyped NPI is refused and nobody is added');
    await add.getByLabel('NPI').fill('1234567893');
    await shot(boss, '2-add');
    await add.locator('button:has-text("Add and show")').click();
    const code = (await boss.textContent('[data-testid=code]')).trim();
    let asked = '';
    boss.once('dialog', (d) => { asked = d.type(); return d.dismiss(); });
    await boss.reload({ timeout: 3000 }).catch(() => {});
    check(asked === 'beforeunload' && await boss.locator('[data-testid=code]').count() === 1, 'a reload while the code is shown asks first');
    check(/^\w{4}-\w{4}-\w{4}$/.test(code), 'the one-time code is shown');
    await shot(boss, '3-code');
    await boss.keyboard.press('Escape');
    check(await boss.locator('[data-testid=code]').count() === 1, 'Escape does not throw the only copy of the code away');
    await boss.click('button:has-text("I have written it down")');
    check(!(await boss.content()).includes(code), 'afterwards the page does not hold the code any more');
    check(/code valid until/.test(await person(boss, 'Ana Ruiz').textContent()), 'the list says that the code is waiting to be used');

    // ---- the doctor, alone ----
    page = doc;
    await useCode(doc, DOC, 'AAAA-BBBB-CCCC');
    await alertText(doc, /not accepted/);
    await shot(doc, '4-code-entry');
    await useCode(doc, DOC, code.toLowerCase().replace(/-/g, ''));
    await doc.waitForSelector('[data-testid=setup-finish]');
    check(await doc.locator('[data-testid=qr] path').count() === 1, 'the authenticator key is shown as a picture to scan');
    const secret = (await doc.textContent('pre')).trim();
    const pw = doc.locator('input[type=password]');
    await pw.nth(0).fill('password1234'); await pw.nth(1).fill('password1234');
    await doc.fill('input.otp', await freshCode(secret));
    await doc.click('button:has-text("Save and open")');
    await alertText(doc, /too easy/);
    check(sql(`SELECT password_hash IS NULL FROM users WHERE email = '${DOC}'`) === 't', 'a password that is too easy is refused, and nothing is saved');
    await pw.nth(0).fill(NEW); await pw.nth(1).fill(NEW + 'x');
    await shot(doc, '5-set-up');
    check(/do not match/.test(await doc.textContent('main')), 'two different passwords are noticed');
    await pw.nth(1).fill(NEW);
    await doc.fill('input.otp', await freshCode(secret));
    await doc.click('button:has-text("Save and open")');
    await doc.waitForURL(/\/worklist/);
    secrets[DOC] = secret;
    check(true, 'the doctor is signed in with their own password and phone');
    const thief = await open(); page = thief;
    await useCode(thief, DOC, code);
    await alertText(thief, /not accepted/);
    check(true, 'the used code opens nothing');
    await thief.context().close();

    // ---- reset, with the administrator's own code first ----
    page = boss;
    sql(`UPDATE auth_sessions SET created_at = created_at - interval '16 minutes' WHERE user_id = (SELECT user_id FROM users WHERE email = 'admin@demo.example')`);
    await boss.reload();
    await person(boss, 'Ana Ruiz').click();
    await shot(boss, '6-manage');
    await boss.click('button:has-text("Reset sign-in")');
    await shot(boss, '7-reset');
    await boss.click('button:has-text("Reset and show the code")');
    await boss.waitForSelector('[data-testid=confirm-code]');
    check(sql(`SELECT password_hash IS NOT NULL FROM users WHERE email = '${DOC}'`) === 't', 'after 15 minutes a reset first asks for the administrator\'s own 6-digit code');
    await shot(boss, '8-confirm');
    await boss.fill('[data-testid=confirm-code] input', await freshCode(secrets['admin@demo.example']));
    await boss.click('[data-testid=confirm-code] button:has-text("Continue")');
    const second = (await boss.textContent('[data-testid=code]')).trim();
    check(second !== code, 'then it goes on by itself: a new code');
    await boss.click('button:has-text("I have written it down")');
    page = doc;
    await doc.reload();
    await doc.waitForURL(/ended=1/);
    check(true, 'the doctor\'s open screen is signed out at the next step');
    await useCode(doc, DOC, second);
    await doc.locator('input[type=password]').nth(0).fill(OTHER); await doc.locator('input[type=password]').nth(1).fill(OTHER);
    secrets[DOC] = (await doc.textContent('pre')).trim();
    await doc.fill('input.otp', await freshCode(secrets[DOC]));
    await doc.click('button:has-text("Save and open")');
    await doc.waitForURL(/\/worklist/);
    check(true, 'and is back with the new code');

    // ---- one's own password ----
    await doc.goto(WEB + '/sessions');
    await doc.click('button:has-text("Change password")');
    const dlg = doc.locator('[data-testid=change-password] input');
    await dlg.nth(0).fill('not this one'); await dlg.nth(1).fill(NEW); await dlg.nth(2).fill(NEW);
    await shot(doc, '9-password');
    await doc.click('[data-testid=change-password] button.primary');
    await alertText(doc, /current password is not right/);
    await dlg.nth(0).fill(OTHER);
    await doc.click('[data-testid=change-password] button.primary');
    await doc.waitForURL(/changed=1/);
    await doc.waitForSelector('text=Your password was changed');
    await signIn(doc, DOC, NEW);
    check(true, 'the doctor changes their password and signs in with the new one');

    // ---- answers that never arrive ----
    page = boss;
    const LOST = `lost.${Date.now()}@demo.example`;
    const drop = async (p, path) => p.route('**/api' + path, async (r) => { if (r.request().method() !== 'POST') return r.fallback(); await r.fetch(); await r.abort(); }, { times: 1 });
    await boss.click('button:has-text("Add a person")');
    await add.getByLabel('Name').fill('Lou Lost'); await add.getByLabel('Email').fill(LOST);
    await drop(boss, '/users');
    await add.locator('button:has-text("Add and show")').click();
    await alertText(boss, /did not answer/);
    await add.locator('button:has-text("Cancel")').click();
    await person(boss, 'Lou Lost').click();
    await boss.click('button:has-text("New one-time code")');
    await boss.click('button:has-text("Reset and show the code")');
    const third = (await boss.textContent('[data-testid=code]')).trim();
    await boss.click('button:has-text("I have written it down")');
    check(true, 'a person whose code got lost with the answer is in the list, and gets a new code there');
    const lou = await open(); page = lou;
    await useCode(lou, LOST, third);
    await lou.locator('input[type=password]').nth(0).fill(NEW); await lou.locator('input[type=password]').nth(1).fill(NEW);
    secrets[LOST] = (await lou.textContent('pre')).trim();
    await drop(lou, '/auth/setup/finish');
    await lou.fill('input.otp', await freshCode(secrets[LOST]));
    await lou.click('button:has-text("Save and open")');
    await alertText(lou, /did not answer/);
    await lou.click('button:has-text("Save and open")');
    await alertText(lou, /probably saved the first time/);
    await signIn(lou, LOST, NEW);
    check(true, 'a set-up whose answer got lost sends the person to sign in, and that works');

    // ---- one save, all or nothing; nothing typed gets lost; one's own address ----
    page = boss;
    await person(boss, 'Lou Lost').click();
    const manage = boss.locator('[data-testid=manage]');
    await manage.locator('select').selectOption('biller'); await manage.getByLabel('Email').fill('provider@demo.example');
    check(await manage.locator('button:has-text("Reset sign-in")').count() === 0, 'with something unsaved there is no reset or closing');
    await manage.locator('button:has-text("Save")').click();
    await alertText(boss, /cannot be used/);
    check(sql(`SELECT role FROM users WHERE email = '${LOST}'`) === 'technician', 'a refused address leaves the role alone too');
    await manage.locator('button:has-text("Cancel")').click();
    await person(boss, 'admin@demo.example').click();
    check(await manage.getByLabel('Email').isDisabled(), 'their own address is not theirs to change');
    await manage.locator('button:has-text("Cancel")').click();
    await boss.route('**/api/users', (r) => r.request().method() === 'POST' ? r.fulfill({ status: 500, body: 'Internal Server Error' }) : r.fallback(), { times: 1 });
    await boss.click('button:has-text("Add a person")');
    await add.getByLabel('Name').fill('Gil Gone'); await add.getByLabel('Email').fill('gil@demo.example');
    await add.locator('button:has-text("Add and show")').click();
    await alertText(boss, /did not answer/);
    await add.locator('button:has-text("Cancel")').click();
    check(true, 'a server that broke off is told as "may or may not have been saved"');

    // ---- one browser, two people: the refresh cookie is the second one's now ----
    const shared = await lou.context().newPage(); page = shared;
    await signIn(shared, 'biller@demo.example');
    page = lou;
    sql(`UPDATE auth_sessions SET revoked_at = now(), revoke_reason = 'logout' WHERE revoked_at IS NULL AND user_id = (SELECT user_id FROM users WHERE email = '${LOST}')`);
    await lou.reload();
    await lou.waitForURL(/ended=1/);
    check(await lou.evaluate(() => !sessionStorage.getItem('token')), 'a tab never turns into the person who signed in in another tab');
    await shared.reload(); await shared.waitForSelector('nav a:has-text("Claims")');
    check(true, 'and the other person goes on working');
    await lou.context().close();

    // ---- closing ----
    sql(`INSERT INTO encounters (clinic_id, patient_id, provider_id) SELECT u.clinic_id, p.patient_id, u.user_id FROM users u JOIN patients p USING (clinic_id) WHERE u.email = '${DOC}' LIMIT 1`);
    page = boss;
    await boss.reload();
    await person(boss, 'Ana Ruiz').click();
    await boss.click('button:has-text("Close account")');
    check(/1 visit is not signed/.test(await boss.textContent('[data-testid=left-behind]')), 'before closing, the page says what only this doctor can sign');
    await shot(boss, '10-close');
    await boss.click('button:has-text("Close the account")');
    await boss.waitForSelector('text=is closed.');
    page = doc;
    await doc.reload();
    await doc.waitForURL(/ended=1/);
    await doc.fill('input[autocomplete=username]', DOC); await doc.fill('input[type=password]', NEW);
    await doc.click('button:has-text("Continue")');
    await doc.waitForSelector('p[role=alert]');
    check(!(await doc.locator('input[autocomplete=one-time-code]').count()), 'a closed account is signed out at once and cannot sign in');
    page = boss;
    await boss.click('summary:has-text("Closed accounts")');
    await person(boss, 'Ana Ruiz').click();
    await boss.click('button:has-text("Open the account again")');
    await boss.waitForSelector('text=can sign in again');
    check(sql(`SELECT disabled_at IS NULL FROM users WHERE email = '${DOC}'`) === 't', 'the account is opened again');
    // the administrator's own row has no way to lock themselves out
    await person(boss, 'admin@demo.example').click();
    const own = await boss.textContent('[data-testid=manage]');
    check(!/Reset sign-in|Close account/.test(own) && await boss.locator('[data-testid=manage] select').isDisabled(), 'their own role, sign-in and account are not theirs to change');
    await boss.keyboard.press('Escape');

    // ---- nobody else ----
    const front = await open(390); page = front;
    await signIn(front, 'frontdesk@demo.example');
    check(await front.locator('nav a:has-text("Staff")').count() === 0, 'the front desk has no Staff page in the menu');
    await front.goto(WEB + '/staff');
    await alertText(front, /./).catch(() => {});
    check(!(await front.locator('[data-testid=person]').count()), 'and opening its address shows nobody');
    // a phone-sized screen
    await boss.setViewportSize({ width: 390, height: 800 });
    await boss.waitForTimeout(200);
    check(await boss.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the page fits a phone');
    await shot(boss, '11-phone');
    const secretsLeft = [code, second, NEW, OTHER, secrets[DOC]];
    const log = sql('SELECT string_agg(to_jsonb(a)::text, \' \') FROM audit_logs a');
    check(secretsLeft.every((x) => !log.includes(x)), 'no code, password or key is in the audit log');
    console.log('staff_real: all checks passed');
  } catch (e) {
    await shot(page, 'failed').catch(() => {});
    console.error(e); process.exitCode = 1;
  } finally { await browser.close(); }
})();
