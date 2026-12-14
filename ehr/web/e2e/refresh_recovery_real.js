// Real-stack checks of the refresh recovery protocol (PR 71, final review): a rotation the server committed but whose
// answer the browser never applied (delayed, lost, or the tab suspended past its lease) must be recoverable without
// ending the session, while every other use of an old refresh token still ends it.
// Drives the real Next.js server (`next start`) against FastAPI + PostgreSQL; run by e2e/real_stack.sh.
//
// How the browser side is simulated: a Playwright route lets the refresh reach the real server (which rotates the
// token in Postgres), then puts the OLD cookie back (Playwright stores the answer's cookie in the context; a browser
// that never received the answer still has the old one) and holds or drops the answer. A suspended tab is paused with
// the CDP debugger (its timers and its JavaScript stop; the network and other tabs go on).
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
const LEASE_MS = 15000;                  // lib/tablock.ts
const READY = 'main h1';
fs.mkdirSync(SHOTS, { recursive: true });

function check(ok, msg) { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); }
function sql(q) {
  const out = execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c',
    `SELECT coalesce(json_agg(t), '[]') FROM (${q}) t`], { encoding: 'utf8' });
  return JSON.parse(out);
}
function exec(q) { execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', q]); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (fn, ms = 30000) => { for (const end = Date.now() + ms; !(await fn()) && Date.now() < end;) await sleep(100); };

function newUser(tag) {
  const email = `${tag}-${crypto.randomBytes(3).toString('hex')}@demo.example`;
  const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  exec(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
        SELECT clinic_id, '${email}', 'Recovery Tester', 'provider', password_hash, '${secret}', true
        FROM users WHERE email = 'provider@demo.example'`);
  return { email, secret, id: sql(`SELECT user_id FROM users WHERE email = '${email}'`)[0].user_id };
}
const reason = (sid) => sql(`SELECT revoke_reason FROM auth_sessions WHERE session_id = '${sid}'`)[0].revoke_reason;
const tokens = (sid) => sql(`SELECT generation, used_at IS NOT NULL AS used FROM refresh_tokens
                             WHERE session_id = '${sid}' ORDER BY generation`);
const live = (sid) => tokens(sid).filter((t) => !t.used).length;
const audits = (sid, ev) => sql(`SELECT 1 FROM audit_logs WHERE record_id = '${sid}' AND detail->>'event' = '${ev}'`).length;
const claimsOf = (token) => JSON.parse(Buffer.from(token.split('.')[1], 'base64url'));
const accessToken = (page) => page.evaluate(() => sessionStorage.getItem('token'));
const breakToken = (p) => p.evaluate(() => { const t = sessionStorage.getItem('token'); sessionStorage.setItem('token', t.slice(0, -6) + 'AAAAAA'); });
// the refresh cookie(s): since migration 013 each token has its own name, aetheris_refresh_<16 hex>
const refreshJar = async (c) => (await c.cookies()).filter((k) => k.name.startsWith('aetheris_refresh'));
const cookie = async (c) => (await refreshJar(c))[0];
// an attacker / stale copy presenting ONE old token, from outside the browser (nothing else in its cookie jar)
const replay = (token, extra = {}) => fetch(WEB + '/api/auth/refresh', { method: 'POST',
  headers: { 'X-Requested-With': 'aetheris', Cookie: `aetheris_refresh=${token}`, ...extra } });
const errs = [];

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
async function context(browser, { locks = true } = {}) {
  const ctx = await browser.newContext({ viewport: { width: 1200, height: 900 } });
  if (!locks) await ctx.addInitScript(() => Object.defineProperty(Navigator.prototype, 'locks', { get: () => undefined }));
  // The pages' own background polls (every 10 s) are dropped: one landing between a test's breakToken and its reload
  // would start an extra refresh and make the token counts below depend on timing.
  await ctx.route('**/api/**', (r) => (r.request().headers()['x-aetheris-background'] ? r.abort() : r.fallback()));
  ctx.on('page', (p) => { p.on('dialog', (d) => d.accept()); p.on('pageerror', (e) => errs.push(e.message)); });
  return ctx;
}
async function setup(browser, tag, { locks = true, tabs = 1 } = {}) {
  const c = await context(browser, { locks });
  const u = newUser(tag);
  const pages = [];
  for (let i = 0; i < tabs; i++) pages.push(await c.newPage());
  await signIn(pages[0], u);
  for (const p of pages.slice(1)) { await p.goto(WEB + '/worklist'); await p.waitForSelector(READY); }
  return { c, u, pages, sid: claimsOf(await accessToken(pages[0])).sid };
}
// The refresh reaches the real server, which rotates; the browser keeps the old cookie (answer not applied yet).
// Returns a handle: .sent (the request reached the server and was answered there), .op (the recovery id it carried),
// .deliver() (the late answer finally arrives, with its Set-Cookie), .drop() (the connection is lost).
async function intercept(page, c) {
  const h = {};
  h.sent = new Promise((ok) => { h._ok = ok; });
  const handler = async (route) => {
    const before = await refreshJar(c);
    const old = before[0];
    h.op = route.request().headers()['x-aetheris-refresh-op'] ?? null;
    const resp = await route.fetch();
    h.status = resp.status();
    h.newCookie = (resp.headersArray().find((x) => x.name.toLowerCase() === 'set-cookie' && /^aetheris_refresh[^=]*=[^;]{20,}/.test(x.value))?.value.match(/=([^;]*)/) || [])[1];
    // undo what route.fetch stored: the browser has not received this answer
    for (const k of await refreshJar(c)) await c.clearCookies({ name: k.name });
    await c.addCookies(before);
    // the late answer arrives: the page gets it if it is still waiting, and the browser's cookie store applies its
    // Set-Cookie headers either way (the network stack does that on receipt, whatever the tab is doing)
    h.deliver = async () => { await route.fulfill({ response: resp }).catch(() => {}); await applySetCookies(c, resp, old); };
    h.drop = () => route.abort('connectionreset').catch(() => {});
    h._ok();
  };
  await page.route('**/api/auth/refresh', handler, { times: 1 });   // only the next refresh of this tab
  return h;
}
// What the browser does with an answer's Set-Cookie headers for the refresh cookie(s): store or delete them.
async function applySetCookies(c, resp, like) {
  for (const { name, value } of resp.headersArray()) {
    if (name.toLowerCase() !== 'set-cookie' || !value.startsWith('aetheris_refresh')) continue;
    const [nv, ...attrs] = value.split(';');
    const [n, v] = [nv.slice(0, nv.indexOf('=')).trim(), nv.slice(nv.indexOf('=') + 1).trim()];
    const gone = !v || v === '""' || attrs.some((x) => /max-age=0\b/i.test(x.trim()));
    if (gone) await c.clearCookies({ name: n });
    else await c.addCookies([{ ...like, name: n, value: v, expires: like.expires }]);
  }
}
async function expectEnded(tab, label) {
  await tab.waitForURL(/\/\?ended=1/, { timeout: 25000 });
  check(await tab.isVisible('text=Your session ended'), `${label}: sent to sign-in`);
}
const down = (tab) => tab.waitForSelector('text=Cannot reach the server to check your session', { timeout: 25000 });

(async () => {
  const browser = await chromium.launch();
  let shot;
  try {
    // ---- 1. A tab suspended after its refresh reached the server, past its lease (IndexedDB fallback) ----
    {
      const { c, pages: [a, b], sid } = await setup(browser, 'susp', { locks: false, tabs: 2 });
      shot = a;
      const n0 = tokens(sid).length;
      const h = await intercept(a, c);
      await breakToken(a);
      a.reload();                                     // A: 401 -> takes the lease -> sends the refresh
      await h.sent;
      check(h.status === 200 && tokens(sid).length === n0 + 1 && !!h.op, 'tab A: the server rotated the token (one new generation)');
      const cdp = await c.newCDPSession(a);           // A is suspended before it receives the answer
      await cdp.send('Debugger.enable');
      await cdp.send('Debugger.pause');
      await sleep(LEASE_MS + 1500);                   // ... until its lease has expired
      const t0 = Date.now();
      await breakToken(b);
      await b.reload();                               // B: 401 -> takes over the lease -> refreshes with the OLD cookie
      await b.waitForSelector(READY, { timeout: 30000 });
      check(reason(sid) === null && live(sid) === 1 && tokens(sid).length === n0 + 1,
        `tab B, while A's request is unresolved: recovered in ${Date.now() - t0} ms, session open, still ONE live token (no second rotation)`);
      check(audits(sid, 'refresh_recovered') === 1 && audits(sid, 'refresh_reuse') === 0, 'the server recorded one recovery, no reuse');
      h.deliver();                                    // A's answer finally arrives (same new cookie)
      await cdp.send('Debugger.resume');
      await sleep(1500);
      await breakToken(a);
      await a.reload();
      await a.waitForSelector(READY, { timeout: 30000 });
      await breakToken(b);
      await b.reload();
      await b.waitForSelector(READY, { timeout: 30000 });
      check(reason(sid) === null && tokens(sid).length >= n0 + 3 && live(sid) === 1 && audits(sid, 'refresh_reuse') === 0,
        `tab A resumed after the rotation: both tabs refresh normally afterwards, one live token, session open`);
      // nothing JavaScript can read holds a refresh token: localStorage, sessionStorage and the IndexedDB lease store
      const raws = (await refreshJar(c)).map((k) => k.value);
      for (const t of [a, b]) {
        const dump = await t.evaluate(() => new Promise((ok) => {
          const out = [JSON.stringify({ ...localStorage }), JSON.stringify({ ...sessionStorage }), document.cookie];
          const req = indexedDB.open('aetheris-coordination', 1);
          req.onupgradeneeded = () => req.result.createObjectStore('locks');
          req.onsuccess = () => {
            const all = req.result.transaction('locks').objectStore('locks').getAll();
            all.onsuccess = () => ok([...out, JSON.stringify(all.result)].join('\n'));
          };
        }));
        check(raws.length >= 1 && raws.every((raw) => raw.length >= 43 && !dump.includes(raw)) && !dump.includes('aetheris_refresh'),
          'no refresh token in localStorage, sessionStorage, IndexedDB or document.cookie');
      }
      await c.close();
    }

    // ---- 2. Web Locks: the answer is delayed past A's 10 s timeout; B refreshes while A's request is unresolved ----
    {
      const { c, pages: [a, b], sid } = await setup(browser, 'delay', { locks: true, tabs: 2 });
      shot = a;
      const n0 = tokens(sid).length;
      const h = await intercept(a, c);
      await breakToken(a);
      a.reload();
      await h.sent;
      await down(a);                                  // A gave up after 10 s ("cannot reach"), nothing decided
      await breakToken(b);
      await b.reload();
      await b.waitForSelector(READY, { timeout: 30000 });
      check(reason(sid) === null && live(sid) === 1 && tokens(sid).length === n0 + 1,
        'Web Locks: B refreshed with the old cookie while A\'s answer was still held: recovered, one live token');
      h.deliver();
      await a.click('button:has-text("Try again")');
      await a.waitForSelector(READY, { timeout: 30000 });
      check(reason(sid) === null, 'A recovers with "Try again", session open');
      await c.close();
    }

    // ---- 3. Connection lost after the server rotated; 4. lost before the server processed it ----
    {
      const { c, pages: [p], sid } = await setup(browser, 'lost');
      shot = p;
      const n0 = tokens(sid).length;
      const h = await intercept(p, c);
      await breakToken(p);
      p.reload();
      await h.sent;
      h.drop();
      await down(p);
      check(tokens(sid).length === n0 + 1, 'answer lost after the server processed it: the server rotated');
      await p.click('button:has-text("Try again")');
      await p.waitForSelector(READY, { timeout: 30000 });
      check(reason(sid) === null && tokens(sid).length === n0 + 1 && live(sid) === 1,
        'the retry recovers the same rotation (no new generation), session open');

      await p.route('**/api/auth/refresh', (r) => r.abort('internetdisconnected'));
      await breakToken(p);
      await p.reload();
      await down(p);
      check(tokens(sid).length === n0 + 1, 'network failure before the server processed it: nothing rotated');
      await p.unroute('**/api/auth/refresh');
      await p.click('button:has-text("Try again")');
      await p.waitForSelector(READY, { timeout: 30000 });
      check(reason(sid) === null && tokens(sid).length === n0 + 2 && live(sid) === 1, 'the retry is an ordinary rotation, session open');
      await c.close();
    }

    // ---- 5. Genuine reuse outside the protocol still ends the session ----
    for (const [label, how, again] of [
      ['an old token without the recovery id', (op) => ({})],
      ['an old token with another recovery id', (op) => ({ 'X-Aetheris-Refresh-Op': crypto.randomBytes(16).toString('base64url') })],
      ['an old token with its recovery id after the new token was used', (op) => ({ 'X-Aetheris-Refresh-Op': op }), true],
    ]) {
      const { c, pages: [p], sid } = await setup(browser, 'reuse');
      shot = p;
      const old = (await cookie(c)).value;
      let op;
      p.on('request', (r) => { if (r.url().endsWith('/api/auth/refresh')) op ??= r.headers()['x-aetheris-refresh-op']; });
      await breakToken(p);
      await p.reload();
      await p.waitForSelector(READY);
      if (again) {   // the successor was rotated too: the old token's rotation is no longer the latest
        await breakToken(p);
        await p.reload();
        await p.waitForSelector(READY);
      }
      check(!!op, 'the page sent a recovery id with its refresh');
      const r = await replay(old, how(op));
      check(r.status === 401 && reason(sid) === 'refresh_reuse' && audits(sid, 'refresh_reuse') === 1,
        `${label}: refused (401) and the session ended as refresh_reuse`);
      await breakToken(p);
      await p.reload();
      await expectEnded(p, `${label}: the open tab`);
      await c.close();
    }

    // ---- 6. Expired recovery window; 7. disabled account and revoked session during a pending recovery ----
    for (const [label, spoil, want] of [
      ['recovery window over', (sid) => exec(`UPDATE refresh_tokens SET used_at = used_at - interval '10 minutes', issued_at = issued_at - interval '10 minutes' WHERE session_id = '${sid}' AND generation = 1`), 'refresh_reuse'],
      ['account disabled', (sid, u) => exec(`UPDATE users SET disabled_at = now() WHERE user_id = '${u.id}'`), 'account_disabled'],
      ['session revoked', (sid) => exec(`UPDATE auth_sessions SET revoked_at = clock_timestamp(), revoke_reason = 'revoked_by_user' WHERE session_id = '${sid}'`), 'revoked_by_user'],
    ]) {
      const { c, u, pages: [p], sid } = await setup(browser, 'spoil');
      shot = p;
      const h = await intercept(p, c);
      await breakToken(p);
      p.reload();
      await h.sent;
      h.drop();
      await down(p);
      spoil(sid, u);
      await p.click('button:has-text("Try again")');
      await expectEnded(p, `${label}: the retry`);
      check(reason(sid) === want && audits(sid, 'refresh_recovered') === 0, `${label}: no recovery, session ended (${reason(sid)})`);
      await c.close();
    }

    // ---- 8. A late answer must not replace a NEWER cookie (Web Locks and IndexedDB) ----
    // A's refresh rotates S0 -> S1 but its answer is held; B recovers S1 (same operation) and then rotates S1 -> S2;
    // only THEN does A's answer arrive, with its Set-Cookie for S1. The next refresh must not end the session.
    for (const locks of [true, false]) {
      const kind = locks ? 'Web Locks' : 'IndexedDB lease';
      const { c, pages: [a, b], sid } = await setup(browser, 'late', { locks, tabs: 2 });
      shot = a;
      const n0 = tokens(sid).length;
      const h = await intercept(a, c);
      await breakToken(a);
      a.reload();
      await h.sent;
      await down(a);                                  // A gave up waiting; its answer is still on the way
      await breakToken(b);
      await b.reload();
      await b.waitForSelector(READY, { timeout: 30000 });
      check(audits(sid, 'refresh_recovered') === 1 && tokens(sid).length === n0 + 1, `${kind}: B recovered A's rotation (S1)`);
      await breakToken(b);
      await b.reload();
      await b.waitForSelector(READY, { timeout: 30000 });
      check(tokens(sid).length === n0 + 2 && live(sid) === 1, `${kind}: B rotated again (S1 -> S2)`);
      await h.deliver();                              // A's original answer finally arrives (Set-Cookie for S1)
      await sleep(500);
      const jar = (await refreshJar(c)).map((k) => k.value);
      check(jar.includes(h.newCookie) && jar.length === 2,
        `${kind}: the late answer's cookie (S1) landed NEXT TO the newer one (S2), not over it`);
      await breakToken(b);
      await b.reload();
      await b.waitForSelector(READY, { timeout: 30000 });
      await a.click('button:has-text("Try again")');
      await a.waitForSelector(READY, { timeout: 30000 });
      check(reason(sid) === null && audits(sid, 'refresh_reuse') === 0 && live(sid) === 1 && tokens(sid).length >= n0 + 3,
        `${kind}: after the late answer both tabs refresh normally, session open, no reuse`);
      await c.close();
    }

    check(errs.length === 0, 'no page errors' + (errs.length ? ': ' + errs.join(' | ') : ''));
    console.log('refresh recovery e2e: all checks passed');
  } catch (e) {
    await shot?.screenshot({ path: SHOTS + '/refresh_recovery_failure.png' }).catch(() => {});
    console.error(e);
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
