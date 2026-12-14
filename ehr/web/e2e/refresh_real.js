// Real-stack end-to-end checks of how a page establishes its session and how tabs share the refresh token (PR 71
// review rounds 1-2). Drives the real Next.js server (`next start`) against FastAPI + PostgreSQL; run by
// e2e/real_stack.sh. Synthetic accounts only; each part uses its own account (own TOTP secret: no waiting for codes).
//
// A. Startup (Shell asks GET /auth/me before showing anything):
//    valid session; revoked session in an open tab; expired access token + valid refresh cookie; expired refresh
//    token (absolute lifetime over); disabled account; role changed; server 503 / network failure / hung refresh for
//    a new tab and for an open tab; recovery with "Try again"; no requests while waiting; and for EVERY load the page
//    title (the first protected content) is recorded the moment it appears, to prove nothing renders before the
//    server confirmed the session.
// B. Tabs and the refresh token (lib/tablock.ts):
//    three tabs refreshing at once, with Web Locks and without (IndexedDB lease), every refresh held 1 s on its way so
//    they surely overlap; mutual exclusion of the lock itself under load (32 critical sections from 4 tabs, checked
//    for overlap); a holder tab that closes, crashes, or is frozen past its lease; a rotation whose answer is lost on
//    the way back (the next refresh is a reuse and ends the session: fail-safe, by design); a stale tab / attacker
//    presenting an old token (session ended); and no legitimate session ended anywhere else.
// Env: E2E_WEB, E2E_OWNER_URL (Postgres owner URL), E2E_JWT_SECRET (the API's signing key), E2E_SHOTS.
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const JWT_SECRET = process.env.E2E_JWT_SECRET;
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234';   // seed.DEMO_PASSWORD (synthetic accounts)
const LEASE_MS = 15000;                  // lib/tablock.ts
fs.mkdirSync(SHOTS, { recursive: true });

function check(ok, msg) { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); }
function sql(q) {
  const out = execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c',
    `SELECT coalesce(json_agg(t), '[]') FROM (${q}) t`], { encoding: 'utf8' });
  return JSON.parse(out);
}
function exec(q) { execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', q]); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (fn, ms = 30000) => { for (const end = Date.now() + ms; !fn() && Date.now() < end;) await sleep(100); };

// a fresh provider with its own TOTP secret
function newUser(tag) {
  const email = `${tag}-${crypto.randomBytes(3).toString('hex')}@demo.example`;
  const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  exec(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
        SELECT clinic_id, '${email}', 'Refresh Tester', 'provider', password_hash, '${secret}', true
        FROM users WHERE email = 'provider@demo.example'`);
  return { email, secret, id: sql(`SELECT user_id FROM users WHERE email = '${email}'`)[0].user_id };
}
const reason = (sid) => sql(`SELECT revoke_reason FROM auth_sessions WHERE session_id = '${sid}'`)[0].revoke_reason;
const claimsOf = (token) => JSON.parse(Buffer.from(token.split('.')[1], 'base64url'));
const NAMES = sql(`SELECT DISTINCT last_name FROM patients`).map((r) => r.last_name);
const READY = 'main h1';   // the page title: rendered only once the session is confirmed

function expiredToken(claims) {   // same session and user, signed by the API's key, expired a minute ago
  const now = Math.floor(Date.now() / 1000);
  const b64 = (o) => Buffer.from(JSON.stringify(o)).toString('base64url');
  const body = b64({ ...claims, iat: now - 1000, exp: now - 60 });
  const head = b64({ alg: 'HS256', typ: 'JWT' });
  const sig = crypto.createHmac('sha256', JWT_SECRET).update(`${head}.${body}`).digest('base64url');
  return `${head}.${body}.${sig}`;
}

async function signIn(page, u) {
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', u.email);
  await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(u.secret));
  await page.click('button:has-text("Sign in")');
  await page.waitForURL(/\/worklist/);
  await page.waitForSelector(READY);
}
const accessToken = (page) => page.evaluate(() => sessionStorage.getItem('token'));
const breakToken = (p) => p.evaluate(() => { const t = sessionStorage.getItem('token'); sessionStorage.setItem('token', t.slice(0, -6) + 'AAAAAA'); });

// A context whose pages report (a) when protected content first appears and (b) every API answer, in order, so a
// check can prove that /api/auth/me answered 200 BEFORE anything was shown.
async function context(browser, { locks = true } = {}) {
  const ctx = await browser.newContext({ viewport: { width: 1200, height: 900 } });
  const log = [];
  await ctx.exposeBinding('__seen', ({ page }, what) => log.push({ page, what, t: Date.now() }));
  await ctx.addInitScript(() => {
    new MutationObserver((_, obs) => {
      if (document.querySelector('main h1')) { window.__seen('content:' + location.pathname); obs.disconnect(); }
    }).observe(document, { childList: true, subtree: true });
  });
  if (!locks) await ctx.addInitScript(() => Object.defineProperty(Navigator.prototype, 'locks', { get: () => undefined }));
  ctx.on('response', (r) => { if (r.url().includes('/api/')) log.push({ page: r.frame()?.page(), what: `${r.status()} ${new URL(r.url()).pathname}`, t: Date.now() }); });
  ctx.on('page', (p) => { p.on('dialog', (d) => d.accept()); p.on('pageerror', (e) => errs.push(e.message)); });
  return { ctx, log };
}
const errs = [];
// protected content = a signed-in page's title (the sign-in page at / has its own title, which is not protected)
const isContent = (e) => e.what.startsWith('content:') && e.what !== 'content:/';
const contentShown = (log, page, since) => log.some((e) => e.page === page && e.t >= since && isContent(e));
// the first protected content of this load came after a 200 from /auth/me
function confirmedFirst(log, page, since) {
  const mine = log.filter((e) => e.page === page && e.t >= since);
  const shown = mine.findIndex(isContent);
  const me = mine.findIndex((e) => e.what === '200 /api/auth/me');
  return shown >= 0 && me >= 0 && me < shown;
}

// a page that cannot verify its session: the message, the same URL, no content and no data answered
async function expectDown(tab, path, log, since, label) {
  await tab.waitForSelector('text=Cannot reach the server to check your session', { timeout: 25000 });
  check(new URL(tab.url()).pathname === path, `${label}: the tab stays on its page (not sent to sign-in)`);
  const main = await tab.locator('main').innerText();
  const data = log.filter((e) => e.page === tab && e.t >= since && /^2\d\d /.test(e.what) && !e.what.endsWith('/api/auth/refresh'));
  check(!NAMES.some((n) => main.includes(n)) && !contentShown(log, tab, since) && data.length === 0,
    `${label}: no page content and no data received while the session is unconfirmed`);
}
async function expectEnded(tab, log, since, label) {
  await tab.waitForURL(/\/\?ended=1/, { timeout: 20000 });
  check(await tab.isVisible('text=Your session ended') && !contentShown(log, tab, since),
    `${label}: sent to sign-in, and nothing of the page was shown first`);
}

(async () => {
  const browser = await chromium.launch();
  let shotPage;
  try {
    // =========================== A. startup ===========================
    const { ctx, log } = await context(browser);
    let u = newUser('start');
    const page = await ctx.newPage();
    shotPage = page;
    await signIn(page, u);
    let sid = claimsOf(await accessToken(page)).sid;

    let t0 = Date.now();
    await page.goto(WEB + '/worklist');
    await page.waitForSelector(READY);
    check(confirmedFirst(log, page, t0), 'valid session: the page asks the server (/auth/me 200) before showing anything');

    // an access token past its 15 minutes, a valid refresh cookie: one refresh, then the page
    await page.evaluate((t) => sessionStorage.setItem('token', t), expiredToken(claimsOf(await accessToken(page))));
    t0 = Date.now();
    await page.reload();
    await page.waitForSelector(READY);
    const seq = log.filter((e) => e.page === page && e.t >= t0).map((e) => e.what);
    check(seq.indexOf('401 /api/auth/me') >= 0 && seq.indexOf('200 /api/auth/refresh') > seq.indexOf('401 /api/auth/me')
      && confirmedFirst(log, page, t0) && reason(sid) === null,
      'expired access token + valid refresh cookie: refused, one refresh, then the page (session kept)');

    // the session revoked while this tab is open (it still holds a well-signed, unexpired access token)
    exec(`UPDATE auth_sessions SET revoked_at = clock_timestamp(), revoke_reason = 'revoked_by_user' WHERE session_id = '${sid}'`);
    t0 = Date.now();
    await page.reload();
    await expectEnded(page, log, t0, 'revoked session in an open tab');

    // the refresh token expired (absolute lifetime over) while the tab is open
    u = newUser('start');
    await signIn(page, u);
    sid = claimsOf(await accessToken(page)).sid;
    exec(`UPDATE auth_sessions SET created_at = now() - interval '13 hours', last_activity_at = now(),
          absolute_expires_at = now() - interval '1 hour' WHERE session_id = '${sid}'`);
    t0 = Date.now();
    await page.reload();
    await expectEnded(page, log, t0, 'expired session / refresh token');
    check(reason(sid) === 'absolute_timeout', 'the server recorded the absolute timeout');

    // the account disabled while the tab is open
    u = newUser('start');
    await signIn(page, u);
    sid = claimsOf(await accessToken(page)).sid;
    exec(`UPDATE users SET disabled_at = now() WHERE user_id = '${u.id}'`);
    t0 = Date.now();
    await page.reload();
    await expectEnded(page, log, t0, 'disabled account');
    check(reason(sid) === 'account_disabled', 'the server recorded the disabled account');

    // the role changed while the tab is open (migration 012)
    u = newUser('start');
    await signIn(page, u);
    sid = claimsOf(await accessToken(page)).sid;
    exec(`UPDATE users SET role = 'technician' WHERE user_id = '${u.id}'`);
    t0 = Date.now();
    await page.reload();
    await expectEnded(page, log, t0, 'role changed');
    check(reason(sid) === 'role_changed', 'the server recorded the role change');
    await signIn(page, u);
    check(claimsOf(await accessToken(page)).role === 'technician', 'signing in again gives the new role');
    sid = claimsOf(await accessToken(page)).sid;

    // server trouble: a new tab (no access token) and an open tab (with one)
    const outage = async (label, how, { openTab = false } = {}) => {
      const tab = await ctx.newPage();
      if (openTab) {   // an open tab: its token in sessionStorage, the server down when it reloads
        await tab.goto(WEB + '/worklist');
        await tab.waitForSelector(READY);
        await tab.route('**/api/**', how);   // the whole API down, as in a real outage
      } else {
        await tab.route('**/api/auth/refresh', how);
      }
      const since = Date.now();
      if (openTab) await tab.reload(); else await tab.goto(WEB + '/worklist');
      await expectDown(tab, '/worklist', log, since, label);
      return tab;
    };
    const tabs = [
      [await outage('new tab, database outage (503)', (r) => r.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"service unavailable"}' })), '503'],
      [await outage('new tab, network failure', (r) => r.abort('internetdisconnected')), 'network'],
      [await outage('new tab, refresh that never answers (10 s timeout)', () => {}), 'timeout'],
      [await outage('open tab, server answers 503', (r) => r.fulfill({ status: 503, body: '' }), { openTab: true }), 'open tab 503'],
    ];
    check(reason(sid) === null, 'the session is still open on the server after all of them');
    for (const [t, label] of tabs) {
      let calls = 0;
      await t.unroute('**/api/auth/refresh');
      await t.unroute('**/api/**');
      t.on('request', (r) => { if (r.url().endsWith('/api/auth/refresh')) calls++; });
      const since = Date.now();
      await t.click('button:has-text("Try again")');
      await t.waitForSelector(READY);
      check(new URL(t.url()).pathname === '/worklist' && claimsOf(await accessToken(t)).sid === sid && calls <= 1
        && confirmedFirst(log, t, since), `recovery after ${label}: "Try again" confirms with the server, no sign-in`);
      await t.close();
    }
    const idle = await outage('outage left open', (r) => r.fulfill({ status: 503, body: '' }));
    let more = 0;
    idle.on('request', (r) => { if (r.url().includes('/api/')) more++; });
    await idle.waitForTimeout(5000);
    check(more === 0, 'while the server is down, a waiting tab sends no requests on its own (no refresh loop)');
    await idle.close();
    await page.screenshot({ path: SHOTS + '/refresh_startup_ok.png' });
    await ctx.close();

    // =========================== B. tabs and the refresh token ===========================
    for (const locks of [true, false]) {
      const kind = locks ? 'Web Locks' : 'no Web Locks (IndexedDB lease)';
      const { ctx: c, log: clog } = await context(browser, { locks });
      const usr = newUser(locks ? 'locks' : 'idb');
      const tabs3 = [await c.newPage(), await c.newPage(), await c.newPage()];
      shotPage = tabs3[0];
      await signIn(tabs3[0], usr);
      check(await tabs3[0].evaluate(() => !!navigator.locks) === locks, `${kind}: browser set up as intended`);
      for (const t of tabs3.slice(1)) { await t.goto(WEB + '/worklist'); await t.waitForSelector(READY); }
      const s = claimsOf(await accessToken(tabs3[0])).sid;
      const refreshes = [];
      c.on('response', (r) => { if (r.url().endsWith('/api/auth/refresh')) refreshes.push(r.status()); });

      // every refresh held 1 s on its way to the server: without coordination two would carry the same cookie
      const slow = async (r) => { await sleep(1000); await r.continue().catch(() => {}); };
      await c.route('**/api/auth/refresh', slow);
      for (let round = 1; round <= 2; round++) {
        refreshes.length = 0;
        await Promise.all(tabs3.map(breakToken));
        await Promise.all(tabs3.map((t) => t.reload()));
        await until(() => refreshes.length >= 3);
        await Promise.all(tabs3.map((t) => t.waitForSelector(READY)));
        await sleep(500);
        check(refreshes.length === 3 && refreshes.every((x) => x === 200) && reason(s) === null,
          `${kind}, round ${round}: three tabs refresh at once, one at a time, all 200, session open (${JSON.stringify(refreshes)})`);
      }
      await c.unroute('**/api/auth/refresh', slow);

      // the lock itself: 4 tabs x 8 critical sections of 20-60 ms; no two may overlap
      const four = [...tabs3, await c.newPage()];
      await four[3].goto(WEB + '/worklist'); await four[3].waitForSelector(READY);
      const spans = (await Promise.all(four.map((t) => t.evaluate(async () => {
        const out = [];
        for (let i = 0; i < 8; i++) {
          const r = await window.__aetherisExclusive('e2e-stress', async () => {
            const a = performance.timeOrigin + performance.now();
            await new Promise((ok) => setTimeout(ok, 20 + Math.random() * 40));
            return [a, performance.timeOrigin + performance.now()];
          });
          out.push(r);
        }
        return out;
      })))).flat();
      spans.sort((x, y) => x[0] - y[0]);
      const overlap = spans.some((x, i) => i > 0 && x[0] < spans[i - 1][1]);
      check(spans.length === 32 && spans.every(Boolean) && !overlap, `${kind}: 32 critical sections from 4 tabs, none overlapping`);

      // a holder that closes: the next tab gets the lock at once (Web Locks: released by the browser; IndexedDB:
      // released on pagehide)
      const holder = four[3];
      await holder.evaluate(() => { window.__aetherisExclusive('e2e-close', () => new Promise(() => {})); });
      await sleep(300);
      let tw = Date.now();
      const got = tabs3[0].evaluate(() => window.__aetherisExclusive('e2e-close', async () => 'mine'));
      await holder.close();
      // (IndexedDB: the release on pagehide is best effort, a closing page may not finish it; then the lease expiry
      // frees it, so the wait is bounded by LEASE_MS either way)
      const closedWait = (await got === 'mine') && Date.now() - tw;
      check(closedWait !== false && closedWait < (locks ? 5000 : LEASE_MS + 3000),
        `${kind}: holder tab closed: the next tab gets the lock (${closedWait} ms)`);

      if (!locks) {
        // a holder that crashed (no pagehide ran): it leaves its lease record behind, exactly as written here through
        // IndexedDB under another tab's id. The next tab must wait for that lease to expire, then take over.
        await tabs3[1].evaluate((lease) => new Promise((ok, fail) => {
          const req = indexedDB.open('aetheris-coordination', 1);
          req.onupgradeneeded = () => req.result.createObjectStore('locks');
          req.onsuccess = () => {
            const t = req.result.transaction('locks', 'readwrite');
            t.objectStore('locks').put({ id: 'crashed-tab', until: Date.now() + lease }, 'e2e-crash');
            t.oncomplete = ok; t.onerror = fail;
          };
        }), LEASE_MS);
        tw = Date.now();
        const got2 = await tabs3[0].evaluate(() => window.__aetherisExclusive('e2e-crash', async () => 'mine'));
        const waited = Date.now() - tw;
        check(got2 === 'mine' && waited >= LEASE_MS - 1000 && waited < LEASE_MS + 5000,
          `${kind}: a crashed holder's lease is taken over only after it expired (${waited} ms)`);
      }

      if (!locks) {
        // a holder that stops running past its lease (a suspended tab: its timers do not fire; simulated by a long
        // wait inside the lock, because headless Chromium ignores the CDP freeze request): another tab takes over
        // once the lease expired, and the old holder, when it runs again, sees it no longer holds the lease, which
        // is the check refreshSession makes right before it would send the cookie
        const res = tabs3[1].evaluate((lease) => window.__aetherisExclusive('e2e-freeze', async ({ left }) => {
          const before = await left();
          await new Promise((ok) => setTimeout(ok, lease + 2000));
          return [before, await left()];
        }), LEASE_MS);
        await sleep(300);
        tw = Date.now();
        const other = await tabs3[2].evaluate(() => window.__aetherisExclusive('e2e-freeze', async () => Date.now()));
        const [before, after] = await res;
        check(before > LEASE_MS - 2000 && after === 0 && other - tw >= LEASE_MS - 2000,
          `suspended holder: another tab took over after the lease expired (${other - tw} ms); on resuming it sees ${after} ms left`);
      }

      // a stale tab / attacker presenting an old refresh token: the server ends the session (replay protection)
      const before = (await c.cookies()).find((k) => k.name === 'aetheris_refresh').value;
      await breakToken(tabs3[0]);
      await tabs3[0].reload();
      await tabs3[0].waitForSelector(READY);
      const replay = await c.request.post(WEB + '/api/auth/refresh', { headers: { 'X-Requested-With': 'aetheris', Cookie: `aetheris_refresh=${before}` } });
      check(replay.status() === 401 && reason(s) === 'refresh_reuse', `${kind}: an old refresh token presented again is refused and ends the session`);
      const since = Date.now();
      await tabs3[1].reload();
      await expectEnded(tabs3[1], clog, since, `${kind}: after the replay, the other tabs`);
      await c.close();
    }

    // a rotation whose answer never reaches the browser: the server rotated, the browser kept the old cookie, so the
    // next refresh presents a used token and the session ends. Fail-safe by design (strict replay protection).
    {
      const { ctx: c, log: clog } = await context(browser);
      const usr = newUser('lost');
      const p = await c.newPage();
      shotPage = p;
      await signIn(p, usr);
      const s = claimsOf(await accessToken(p)).sid;
      // the request reaches the server (which rotates), then the connection drops before the answer arrives. Playwright's
      // route.fetch stores the answer's cookie in the context, so put the old one back: the browser never saw the new one.
      const old = (await c.cookies()).find((k) => k.name === 'aetheris_refresh');
      const lose = async (r) => { await r.fetch().catch(() => {}); await c.addCookies([old]); await r.abort('connectionreset'); };
      await p.route('**/api/auth/refresh', lose);
      await breakToken(p);
      let since = Date.now();
      await p.reload();
      await expectDown(p, '/worklist', clog, since, 'rotation answer lost');
      check(sql(`SELECT count(*)::int AS n FROM refresh_tokens WHERE session_id = '${s}'`)[0].n === 2,
        'the server did rotate (two generations), the browser never got the new cookie');
      await p.unroute('**/api/auth/refresh', lose);
      since = Date.now();
      await p.click('button:has-text("Try again")');
      await expectEnded(p, clog, since, 'retry after a lost rotation');
      check(reason(s) === 'refresh_reuse', 'the session ended as a reused token (fail-safe), never silently kept');
      await c.close();
    }

    check(errs.length === 0, 'no page errors' + (errs.length ? ': ' + errs.join(' | ') : ''));
    console.log('refresh e2e: all checks passed');
  } catch (e) {
    await shotPage?.screenshot({ path: SHOTS + '/refresh_failure.png' }).catch(() => {});
    console.error(e);
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
