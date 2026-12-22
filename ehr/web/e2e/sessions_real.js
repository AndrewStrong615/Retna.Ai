// Real-stack end-to-end check of server-side sessions (Phase 0.4, migration 011). Drives the real Next.js server
// (`next start`), which forwards /api/* to FastAPI on PostgreSQL; run by e2e/real_stack.sh. Synthetic accounts only.
// Checks, in a real browser:
//  1. sign-in sets the refresh token as an HttpOnly, SameSite=Strict cookie for /api/auth only; JavaScript cannot
//     read it, and nothing token-like is in sessionStorage except the short access token;
//  2. a new tab with no access token gets one from the session (refresh through the Next.js proxy) without signing in;
//  3. an invalid access token: several requests at once cause ONE refresh, then succeed;
//  4. two tabs refreshing at the same moment take turns (Web Locks), so the server never sees a reused token;
//  5. the Sessions page lists this device; ending another session from it works; "Sign out" ends the session on the
//     server (another tab is sent to sign-in on its next request, the cookie is gone);
//  6. idle timeout and "sign out everywhere" end sessions the browser still holds tokens for.
// Env: E2E_WEB, E2E_OWNER_URL (Postgres owner URL: creates the test account and moves session clocks back),
// E2E_SHOTS (screenshots on failure).
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234';   // seed.DEMO_PASSWORD (synthetic accounts)
const SECRET = 'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP';
fs.mkdirSync(SHOTS, { recursive: true });

function check(ok, msg) { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); }
function sql(q) {
  const out = execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c',
    `SELECT coalesce(json_agg(t), '[]') FROM (${q}) t`], { encoding: 'utf8' });
  return JSON.parse(out);
}
function exec(q) { execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', q]); }

const EMAIL = `sessions-${crypto.randomBytes(3).toString('hex')}@demo.example`;
exec(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, '${EMAIL}', 'Session Tester', 'provider', password_hash, '${SECRET}', true
      FROM users WHERE email = 'provider@demo.example'`);
const UID = sql(`SELECT user_id FROM users WHERE email = '${EMAIL}'`)[0].user_id;
const live = () => sql(`SELECT session_id FROM auth_sessions WHERE user_id = '${UID}' AND revoked_at IS NULL`).map((r) => r.session_id);
const reason = (sid) => sql(`SELECT revoke_reason FROM auth_sessions WHERE session_id = '${sid}'`)[0].revoke_reason;
const sidOf = (token) => JSON.parse(Buffer.from(token.split('.')[1], 'base64url')).sid;

async function signIn(page) {
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', EMAIL);
  await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(SECRET));
  await page.click('button:has-text("Sign in")');
  await page.waitForURL(/\/worklist/);
  await page.waitForSelector('nav.side a:has-text("Today")');
}
const accessToken = (page) => page.evaluate(() => sessionStorage.getItem('token'));

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1200, height: 900 } });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  page.on('dialog', (d) => d.accept());
  const refreshes = [];
  ctx.on('request', (r) => { if (r.url().endsWith('/api/auth/refresh')) refreshes.push(r.url()); });
  try {
    // ---- 1. the cookie ----
    await signIn(page);
    const cookies = (await ctx.cookies()).filter((c) => c.name.startsWith('aetheris_refresh'));
    check(cookies.length === 1 && cookies[0].httpOnly && cookies[0].sameSite === 'Strict' && cookies[0].path === '/api/auth',
      'refresh token is an HttpOnly, SameSite=Strict cookie for /api/auth only');
    check(!(await page.evaluate(() => document.cookie)).includes('aetheris_refresh'), 'JavaScript cannot read the refresh token');
    const store = await page.evaluate(() => JSON.stringify(sessionStorage));
    check(!store.includes(cookies[0].value), 'the refresh token is not in sessionStorage');
    const sid = sidOf(await accessToken(page));
    check(live().length === 1 && live()[0] === sid, 'one server-side session, named by the access token');

    // ---- 2. a new tab gets its access token from the session ----
    refreshes.length = 0;
    const tab2 = await ctx.newPage();
    tab2.on('dialog', (d) => d.accept());
    await tab2.goto(WEB + '/worklist');
    await tab2.waitForSelector('nav.side a:has-text("Today")');
    check(tab2.url().includes('/worklist') && refreshes.length === 1, 'new tab: signed in through one refresh, no sign-in page');
    check(sidOf(await accessToken(tab2)) === sid && live().length === 1, 'same session (rotated, not a new one)');

    // Break the access token and reload in ONE step: with two steps a background poll could refresh in between, which is
    // correct behaviour but one refresh more than the page load itself makes.
    const spoil = (p) => Promise.all([p.waitForNavigation(), p.evaluate(() => { const t = sessionStorage.getItem('token'); sessionStorage.setItem('token', t.slice(0, -6) + 'AAAAAA'); location.reload(); })]);

    // ---- 3. a bad access token: many requests, one refresh ----
    refreshes.length = 0;
    // the worklist page fires several requests at once on load (the list and the sidebar counts): all get 401
    // (a token with a broken signature: it still names the role, so the page fires all its requests)
    const r401 = [];
    const on = (r) => { if (r.status() === 401 && r.url().includes('/api/')) r401.push(r.url()); };
    page.on('response', on);
    await spoil(page);
    await page.waitForSelector('nav.side a:has-text("Today")');
    await page.waitForSelector('main h1');
    page.off('response', on);
    check(r401.length >= 2, `several requests were refused at once (${r401.length})`);
    await page.waitForTimeout(500);
    check(refreshes.length === 1, `one refresh for the whole page (saw ${refreshes.length})`);
    check(live().length === 1 && reason(sid) === null, 'session still open (no token reused)');

    // A refusal that arrives after the refresh has finished: the request is sent again with the new token, no second refresh.
    refreshes.length = 0;
    let late = 0, lateStatus;
    const slow = (u) => u.pathname.startsWith('/api/') && !u.pathname.startsWith('/api/auth/');
    await page.route(slow, async (route) => {
      if (late++) return route.continue();
      const response = await route.fetch();
      lateStatus = response.status();
      await new Promise((r) => setTimeout(r, 2500));
      await route.fulfill({ response });
    });
    await spoil(page);
    await page.waitForSelector('nav.side a:has-text("Today")');
    await page.waitForTimeout(3500);
    await page.unroute(slow);
    check(late > 1 && lateStatus === 401 && refreshes.length === 1, `a late refusal starts no second refresh (saw ${refreshes.length})`);

    // ---- 4. two tabs refresh at the same moment ----
    refreshes.length = 0;
    await Promise.all([spoil(page), spoil(tab2)]);
    await Promise.all([page, tab2].map((p) => p.waitForSelector('nav.side a:has-text("Today")')));
    await page.waitForTimeout(500);
    check(refreshes.length === 2, `two tabs, two refreshes in turn (saw ${refreshes.length})`);
    check(live().length === 1 && reason(sid) === null, 'session still open after both (no token reused)');
    check(await page.evaluate(() => fetch('/api/tasks', { headers: { authorization: 'Bearer ' + sessionStorage.getItem('token') } }).then((r) => r.status)) === 200
      && await tab2.evaluate(() => fetch('/api/tasks', { headers: { authorization: 'Bearer ' + sessionStorage.getItem('token') } }).then((r) => r.status)) === 200,
      'both tabs hold working access tokens');

    // ---- 5. Sessions page, ending another session, sign out ----
    const other = await browser.newContext();
    const otherPage = await other.newPage();
    await signIn(otherPage);
    const otherSid = sidOf(await accessToken(otherPage));
    await page.goto(WEB + '/sessions');
    await page.waitForSelector('text=this device');
    check((await page.locator('.qlist .li').count()) === 2, 'Sessions lists both devices');
    await page.click('button:has-text("End session")');
    await page.waitForSelector('text=Session ended.');
    check(reason(otherSid) === 'revoked_by_user', 'the other device\'s session ended on the server');
    await otherPage.goto(WEB + '/tasks');
    await otherPage.waitForURL(/\/\?ended=1/);
    check(await otherPage.isVisible('text=Your session ended'), 'the other device is sent to sign-in with an explanation');
    await page.screenshot({ path: SHOTS + '/sessions_page.png' });

    await page.click('nav.side button:has-text("Sign out")');
    await page.waitForURL((u) => new URL(u).pathname === '/');
    check(reason(sid) === 'logout', 'Sign out ended the session on the server');
    check(!(await ctx.cookies()).some((c) => c.name.startsWith('aetheris_refresh')), 'the cookie is gone');
    await tab2.click('nav.side a:has-text("Patients")');
    await tab2.waitForURL(/\/\?ended=1/);
    check(true, 'the second tab (still holding an access token) is sent to sign-in on its next request');

    // ---- 6. idle timeout and sign out everywhere ----
    await signIn(page);
    const idleSid = sidOf(await accessToken(page));
    exec(`UPDATE auth_sessions SET last_activity_at = clock_timestamp() - interval '31 minutes' WHERE session_id = '${idleSid}'`);
    await page.click('nav.side a:has-text("Patients")');
    await page.waitForURL(/\/\?ended=1/);
    check(reason(idleSid) === 'idle_timeout', 'an idle session is refused and the browser returns to sign-in');

    await signIn(page);
    await signIn(otherPage);
    check(live().length === 2, 'two devices signed in');
    await page.goto(WEB + '/sessions');
    await page.click('button:has-text("Sign out everywhere")');
    await page.waitForURL((u) => new URL(u).pathname === '/');
    check(live().length === 0, 'Sign out everywhere ended both sessions');
    await otherPage.click('nav.side a:has-text("Patients")');
    await otherPage.waitForURL(/\/\?ended=1/);
    check(errs.length === 0, 'no page errors' + (errs.length ? ': ' + errs.join(' | ') : ''));
    await other.close();
    console.log('sessions e2e: all checks passed');
  } catch (e) {
    await page.screenshot({ path: SHOTS + '/sessions_failure.png' }).catch(() => {});
    console.error(e);
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
