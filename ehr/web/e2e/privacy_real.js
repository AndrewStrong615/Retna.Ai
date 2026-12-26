// Real-stack check of what a shared clinic computer keeps after someone signs out: nothing about a patient on the
// screen when the next person presses Back, nothing in the browser's own storage, and no patient's name in the files the
// browser wrote to its disk. And no name in the server logs of a search. Run with e2e/real_stack.sh. Synthetic patient only.
// The full browser with its back/forward cache ON: Playwright switches that cache off by default, real browsers have it.
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const LOGS = process.env.E2E_LOGS || '/tmp/e2e-real-logs';
const PASSWORD = 'demo-password-1234';   // seed.DEMO_PASSWORD (synthetic accounts)
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const secretOf = (email) => execFileSync('psql', [OWNER, '-At', '-c', `SELECT mfa_secret FROM users WHERE email = '${email}'`], { encoding: 'utf8' }).trim();
async function api(p, token, body) {
  const r = await fetch(WEB + '/api' + p, { method: body ? 'POST' : 'GET', headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const t = await r.text();
  if (!r.ok) throw new Error(`${p} -> ${r.status} ${t}`);
  return JSON.parse(t);
}
// every file under dir that holds the text (the browser may write it as UTF-8 or UTF-16)
function filesWith(dir, text) {
  const out = [], a = Buffer.from(text), b = Buffer.from(text, 'utf16le');
  for (const f of fs.readdirSync(dir, { recursive: true, withFileTypes: true })) {
    if (!f.isFile()) continue;
    const full = path.join(f.parentPath ?? f.path, f.name);
    const data = fs.readFileSync(full);
    if (data.includes(a) || data.includes(b)) out.push(path.relative(dir, full));
  }
  return out;
}

(async () => {
  const email = 'provider@demo.example';
  const r = await api('/auth/login', null, { email, password: PASSWORD });
  if (!r.mfa_enrolled) await api('/auth/mfa/enroll', r.pending_token, {});
  const secret = secretOf(email);
  const verify = async () => (await api('/auth/mfa/verify', r.pending_token, { code: await freshCode(secret) })).access_token;
  const token = await verify().catch(verify);
  const last = 'Privacy' + crypto.randomBytes(3).toString('hex');
  const p = await api('/patients?confirm_new=true', token, { first_name: 'Test', last_name: last, dob: '1955-03-04', phone: '214-555-0177' });

  const dir = fs.mkdtempSync('/tmp/privacy-profile-');
  const ctx = await chromium.launchPersistentContext(dir, { channel: 'chromium', viewport: { width: 1366, height: 900 }, ignoreDefaultArgs: ['--disable-back-forward-cache'] });
  const page = await ctx.newPage();
  try {
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', email);
    await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secret));
    await page.click('button:has-text("Sign in")');
    await page.waitForURL(/worklist/);
    // Find the patient by name, as the desk does all day, and open the chart
    await page.keyboard.press('Control+k');
    await page.fill('.palette input', last);
    await page.locator('.palette [role=option]', { hasText: last }).click();
    await page.waitForURL(/patient\?id=/);
    await page.getByText(last).first().waitFor();
    check((await page.locator('body').innerText()).includes('214-555-0177'), 'the chart is open');
    // From here on this page does not learn who is signed in until the test lets it: the answer is held inside the page, which
    // the browser keeps in memory with it. (Playwright's route() missed the requests of a restored page, so nothing was slow.)
    const hold = () => page.evaluate(() => {
      window.__same = true;
      const answered = new Promise((ok) => { window.__answer = ok; }), real = window.fetch;
      window.fetch = async (...a) => { if (String(a[0]).endsWith('/auth/me')) { window.__asked = true; await answered; } return real(...a); };
    });
    const answer = () => page.evaluate(() => window.__answer?.()).catch(() => {});   // or the page has gone to sign-in by itself
    // Putting a kept page back is reported as two navigations a millisecond apart. A question asked in between is lost ("Execution context was
    // destroyed") although the page is there, so only then it is asked once more. The answer itself is never asked for twice.
    const ask = async (fn) => { for (let i = 0; ; i++) try { return await page.evaluate(fn); } catch (e) { if (i >= 5 || !/context was destroyed/.test(e.message)) throw e; await page.waitForTimeout(50); } };
    await hold();

    await page.click('button:has-text("Sign out")');
    await page.waitForFunction(() => location.pathname === '/');
    await page.locator('input[type=password]').waitFor();
    const left = await page.evaluate(async () => JSON.stringify([{ ...localStorage }, { ...sessionStorage },
      await Promise.all((await caches.keys()).map(async (k) => (await (await caches.open(k)).keys()).map((q) => q.url)))]));
    check(!left.includes(last) && !left.includes(p.patient_id), 'signed out: nothing about the patient in the browser\'s own storage');

    // The next person presses Back, and the server has not answered yet who is signed in.
    const seen = () => page.locator('body').innerText().catch(() => '');   // innerText leaves out what is hidden
    await page.goBack({ waitUntil: 'commit' }).catch(() => {});
    check(await ask(() => window.__same === true), 'Back after signing out: the browser put the old page back from memory');
    let shown = false;
    for (let i = 0; i < 25 && !page.url().endsWith('/?ended=1'); i++) { if ((await seen()).includes(last)) shown = true; await page.waitForTimeout(100); }
    check(!shown, 'the patient was never on the screen');
    await answer();
    await page.waitForFunction(() => location.pathname === '/');
    check(await page.locator('input[type=password]').isVisible(), 'and the browser is at the sign-in page');

    // Still signed in: Back returns the page as it was left, with what was typed
    await page.fill('input[autocomplete=username]', email);
    await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secret));
    await page.click('button:has-text("Sign in")');
    await page.waitForURL(/worklist/);
    await page.goto(WEB + '/patients');
    await page.fill('.picker input', last);
    await page.locator('.picker', { hasText: 'Test' }).getByText(last).first().waitFor();
    await hold();
    await page.click('nav a:has-text("Tasks")');
    await page.waitForURL(/tasks/);
    await page.goBack({ waitUntil: 'commit' });
    check(await ask(() => window.__same === true), 'Back while signed in: the browser put the old page back from memory');
    await page.keyboard.press('Control+k');   // shortcuts must not work on a page nobody can see yet
    check(await ask(() => !!document.documentElement.dataset.covered && !document.querySelector('.palette')), 'covered: the keyboard does nothing');
    await page.waitForFunction(() => window.__asked);
    check(!(await seen()).includes(last), 'and nothing shows until the server has said who is signed in');
    await answer();
    await page.waitForFunction(() => !document.documentElement.dataset.covered);
    check(await page.inputValue('.picker input') === last && (await seen()).includes(last), 'still signed in: Back shows the page again, with what was typed');
    await page.keyboard.press('Control+k');
    await page.locator('.palette').waitFor();
    check(true, 'and the keyboard works again');
  } finally { await ctx.close(); }
  const kept = filesWith(dir, last);
  check(kept.length === 0, `no file of the browser on disk holds the patient's name (${kept.join(', ') || 'none'})`);
  fs.rmSync(dir, { recursive: true, force: true });
  for (const f of ['api.log', 'web.log']) {
    const log = path.join(LOGS, f);
    if (fs.existsSync(log)) check(!fs.readFileSync(log, 'utf8').includes(last), `the search left no name in ${f}`);
  }
  console.log('privacy_real: all checks passed');
})().catch((e) => { console.error(e); process.exit(1); });
