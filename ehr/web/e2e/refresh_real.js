// Real-stack end-to-end check of how a page opens a session and survives server trouble (PR 71 review, issues 1-2).
// Drives the real Next.js server against FastAPI + PostgreSQL; run by e2e/real_stack.sh. Synthetic accounts only.
// Checks, in a real browser:
//  1. a new tab with a valid refresh cookie and a healthy server opens the page without signing in;
//  2. a new tab whose session was revoked goes to sign-in ("Your session ended");
//  3. a new tab while the server answers 503 (database outage) or the network fails or the refresh hangs: a
//     "cannot reach the server" message, NOT sign-in, no page content and no patient data received; the session
//     stays open on the server; "Try again" recovers once the server is back, without signing in;
//  4. a browser WITHOUT the Web Locks API: two tabs refreshing at once take turns through the localStorage lease,
//     so the server never sees a reused token; a lease left by a crashed tab expires and is then taken over.
// Env: E2E_WEB, E2E_OWNER_URL (Postgres owner URL), E2E_SHOTS.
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

const EMAIL = `refresh-${crypto.randomBytes(3).toString('hex')}@demo.example`;
exec(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, '${EMAIL}', 'Refresh Tester', 'provider', password_hash, '${SECRET}', true
      FROM users WHERE email = 'provider@demo.example'`);
const UID = sql(`SELECT user_id FROM users WHERE email = '${EMAIL}'`)[0].user_id;
const live = () => sql(`SELECT session_id FROM auth_sessions WHERE user_id = '${UID}' AND revoked_at IS NULL`).map((r) => r.session_id);
const reason = (sid) => sql(`SELECT revoke_reason FROM auth_sessions WHERE session_id = '${sid}'`)[0].revoke_reason;
const sidOf = (token) => JSON.parse(Buffer.from(token.split('.')[1], 'base64url')).sid;
// every patient surname in the database: the "no protected data" checks look for each of them on the page
const NAMES = sql(`SELECT DISTINCT last_name FROM patients`).map((r) => r.last_name);
const READY = 'main h1';   // the page title: shown only once the session is confirmed

async function signIn(page) {
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', EMAIL);
  await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(SECRET));
  await page.click('button:has-text("Sign in")');
  await page.waitForURL(/\/worklist/);
  await page.waitForSelector('nav.side a:has-text("Encounters")');
}
const accessToken = (page) => page.evaluate(() => sessionStorage.getItem('token'));
const until = async (fn, ms = 30000) => { for (const end = Date.now() + ms; !fn() && Date.now() < end;) await new Promise((r) => setTimeout(r, 100)); };
const breakToken = (p) => p.evaluate(() => { const t = sessionStorage.getItem('token'); sessionStorage.setItem('token', t.slice(0, -6) + 'AAAAAA'); });

// A new tab while the refresh cannot get through (how = a route handler). It must show the "cannot reach" message,
// stay on the page, show no content and receive no data.
async function outage(ctx, how, label) {
  const tab = await ctx.newPage();
  const data = [];
  tab.on('response', (r) => { if (r.url().includes('/api/') && !r.url().endsWith('/api/auth/refresh') && r.ok()) data.push(r.url()); });
  await tab.route('**/api/auth/refresh', how);
  await tab.goto(WEB + '/worklist');
  await tab.waitForSelector('text=Cannot reach the server to check your session', { timeout: 20000 });
  check(new URL(tab.url()).pathname === '/worklist', `${label}: the tab stays on its page (not sent to sign-in)`);
  const main = await tab.locator('main').innerText();
  check(!NAMES.some((n) => main.includes(n)) && !(await tab.isVisible('main h1')) && data.length === 0,
    `${label}: no page content and no data received while the session is unconfirmed`);
  await tab.screenshot({ path: SHOTS + `/refresh_${label.replace(/\W+/g, '_')}.png` });
  return tab;
}

(async () => {
  const browser = await chromium.launch();
  const errs = [];
  const watch = (p) => { p.on('pageerror', (e) => errs.push(e.message)); p.on('dialog', (d) => d.accept()); return p; };
  try {
    // ---- 1. healthy server, valid cookie ----
    const ctx = await browser.newContext({ viewport: { width: 1200, height: 900 } });
    ctx.on('page', watch);
    const page = await ctx.newPage();
    await signIn(page);
    const sid = sidOf(await accessToken(page));
    const tab = await ctx.newPage();
    await tab.goto(WEB + '/worklist');
    await tab.waitForSelector(READY);
    check(sidOf(await accessToken(tab)) === sid, 'new tab, healthy server: page opens on the same session, no sign-in');
    await tab.close();

    // ---- 3. outages: 503, network failure, a refresh that never answers; then recovery ----
    const t503 = await outage(ctx, (r) => r.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"service unavailable"}' }), 'database outage (503)');
    const tNet = await outage(ctx, (r) => r.abort('internetdisconnected'), 'network failure');
    const tHang = await outage(ctx, () => {}, 'refresh that never answers (10 s timeout)');
    check(live().includes(sid) && reason(sid) === null, 'the session is still open on the server after all three');
    for (const [t, label] of [[t503, '503'], [tNet, 'network'], [tHang, 'timeout']]) {
      let calls = 0;
      await t.unroute('**/api/auth/refresh');
      t.on('request', (r) => { if (r.url().endsWith('/api/auth/refresh')) calls++; });
      await t.click('button:has-text("Try again")');
      await t.waitForSelector(READY);
      check(new URL(t.url()).pathname === '/worklist' && sidOf(await accessToken(t)) === sid && calls === 1,
        `recovery after ${label}: "Try again" opens the page with one refresh, no sign-in`);
      await t.close();
    }
    // no retry storm while the server is down: a tab left on the message sends nothing by itself
    const idle = await outage(ctx, (r) => r.fulfill({ status: 503, body: '' }), 'outage left open');
    let more = 0;
    idle.on('request', (r) => { if (r.url().includes('/api/')) more++; });
    await idle.waitForTimeout(5000);
    check(more === 0, 'while the server is down, a waiting tab sends no requests on its own (no refresh loop)');
    await idle.close();

    // ---- 2. revoked session ----
    exec(`UPDATE auth_sessions SET revoked_at = clock_timestamp(), revoke_reason = 'revoked_by_user' WHERE session_id = '${sid}'`);
    const gone = await ctx.newPage();
    await gone.goto(WEB + '/worklist');
    await gone.waitForURL(/\/\?ended=1/);
    check(await gone.isVisible('text=Your session ended'), 'new tab, revoked session: sent to sign-in with an explanation');
    await ctx.close();

    // ---- 4. no Web Locks ----
    const nolock = await browser.newContext({ viewport: { width: 1200, height: 900 } });
    await nolock.addInitScript(() => Object.defineProperty(Navigator.prototype, 'locks', { get: () => undefined }));
    nolock.on('page', watch);
    const refreshes = [];
    nolock.on('response', (r) => { if (r.url().endsWith('/api/auth/refresh')) refreshes.push(r.status()); });
    const a = await nolock.newPage();
    await signIn(a);
    check(await a.evaluate(() => navigator.locks === undefined), 'this browser has no Web Locks API');
    const sid2 = sidOf(await accessToken(a));
    const b = await nolock.newPage();
    await b.goto(WEB + '/worklist');
    await b.waitForSelector(READY);
    // every refresh is held 1 s on its way to the server, so the two tabs' attempts overlap for sure: without
    // coordination both would carry the same cookie and the second would end the session as a reused token
    const slow = async (r) => { await new Promise((res) => setTimeout(res, 1000)); await r.continue().catch(() => {}); };
    await nolock.route('**/api/auth/refresh', slow);
    for (let round = 1; round <= 3; round++) {
      refreshes.length = 0;
      await Promise.all([a, b].map(breakToken));
      await Promise.all([a.reload(), b.reload()]);
      await until(() => refreshes.length >= 2);
      await a.waitForTimeout(500);   // a third refresh, if any, would show up here
      check(refreshes.length === 2 && refreshes.every((s) => s === 200) && reason(sid2) === null,
        `no Web Locks, round ${round}: two tabs refresh at once, both 200 in turn, session still open (${JSON.stringify(refreshes)}, ${reason(sid2)})`);
    }
    await nolock.unroute('**/api/auth/refresh', slow);
    // a lease left behind by a tab that crashed mid-refresh: the next tab waits for it to expire, then refreshes
    refreshes.length = 0;
    await a.evaluate(() => localStorage.setItem('aetheris-refresh-lock', JSON.stringify({ id: 'crashed-tab', until: Date.now() + 4000 })));
    await breakToken(a);
    const t0 = Date.now();
    await a.reload();
    await until(() => refreshes.length >= 1);
    const waited = Date.now() - t0;
    check(waited >= 3000 && refreshes.length === 1 && reason(sid2) === null,
      `a lease left by a crashed tab expires and is taken over (${waited} ms), session still open`);
    check(await a.evaluate(() => localStorage.getItem('aetheris-refresh-lock')) === null, 'the lease is released after the refresh');
    await nolock.close();

    check(errs.length === 0, 'no page errors' + (errs.length ? ': ' + errs.join(' | ') : ''));
    console.log('refresh e2e: all checks passed');
  } catch (e) {
    console.error(e);
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
