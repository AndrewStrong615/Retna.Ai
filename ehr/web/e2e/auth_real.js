// Real-stack end-to-end check of sign-in throttling and TOTP replay protection (MASTER_ROADMAP.md C-4, Phase 0.3).
// Drives the real Next.js server (`next start`), which forwards /api/* to FastAPI on PostgreSQL; run by
// e2e/real_stack.sh after recalls_real.js. Synthetic accounts only. Checks:
//  1. in the browser, 5 wrong authenticator codes are refused as wrong, the 6th attempt is locked out (and says so),
//     and the right code is refused while locked; the lock, the attempts and the AUTH audit rows are in PostgreSQL;
//  2. a code accepted by the browser is refused when replayed through the API, and the next step's code works;
//  3. the password step answers a real and an unknown email identically (10 x 401, then 429), and the browser shows
//     the lockout message;
//  4. no password, code or secret appears in the audit log or the attempt log.
// Env: E2E_WEB (Next.js, default http://localhost:3000), E2E_OWNER_URL (Postgres owner URL, read-only checks),
// E2E_SHOTS (screenshots on failure).
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const { totp, freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234';   // seed.DEMO_PASSWORD (synthetic accounts)
fs.mkdirSync(SHOTS, { recursive: true });

function check(ok, msg) { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); }
function sql(q) {
  const out = execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c',
    `SELECT coalesce(json_agg(t), '[]') FROM (${q}) t`], { encoding: 'utf8' });
  return JSON.parse(out);
}
const userId = (email) => sql(`SELECT user_id FROM users WHERE email = '${email}'`)[0].user_id;
async function api(path, body, token) {
  const r = await fetch(WEB + '/api' + path, {
    method: 'POST', headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) },
    body: JSON.stringify(body || {}) });
  return { status: r.status, body: await r.json().catch(() => null) };
}
const sent = [];   // every code this script sent, to prove none reached a log
function wrongCode(secret) {
  const now = Math.floor(Date.now() / 30000);
  const good = new Set([now - 1, now, now + 1, now + 2].map((s) => totp(secret, s)));
  for (let n = 123456; ; n = (n + 7919) % 1e6) { const c = String(n).padStart(6, '0'); if (!good.has(c)) return c; }
}

(async () => {
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1200, height: 900 } })).newPage();
  try {
    // ---- 1. TOTP lockout in the browser (biller: first sign-in, so the page shows the enrolment key) ----
    const BILLER = 'biller@demo.example';
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', BILLER);
    await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    const secret = (await page.textContent('pre')).trim();
    async function submitCode(code) {
      sent.push(code);
      await page.fill('input[autocomplete=one-time-code]', code);
      const [resp] = await Promise.all([
        page.waitForResponse((r) => r.url().endsWith('/api/auth/mfa/verify')),
        page.click('button:has-text("Sign in")')]);
      await page.waitForSelector('p[role=alert]');
      return { status: resp.status(), text: await page.textContent('p[role=alert]') };
    }
    for (let i = 1; i <= 5; i++) {
      const r = await submitCode(wrongCode(secret));
      check(r.status === 401 && r.text.includes('Code not accepted'), `wrong code ${i}: 401, "Code not accepted" shown`);
    }
    let r = await submitCode(wrongCode(secret));
    check(r.status === 429 && r.text.includes('Too many sign-in attempts'), '6th attempt: 429, lockout message shown');
    r = await submitCode(totp(secret));
    check(r.status === 429, 'the right code is refused while locked');
    const biller = userId(BILLER);
    check(sql(`SELECT 1 FROM auth_lockouts WHERE scope = 'totp' AND key = 'user:${biller}' AND locked_until > now()
               AND locked_until < now() + interval '15 minutes 5 seconds'`).length === 1, 'PostgreSQL: 15-minute TOTP lock');
    const audit = sql(`SELECT detail->>'result' AS result, detail->>'reason' AS reason FROM audit_logs
                       WHERE action = 'AUTH' AND user_id = '${biller}' AND detail->>'stage' = 'totp' ORDER BY log_id`);
    check(audit.filter((a) => a.result === 'fail' && a.reason === 'wrong_code').length === 5
          && audit.filter((a) => a.result === 'lockout').length === 1 && audit.filter((a) => a.result === 'locked').length === 1,
          'audit: 5 wrong codes, 1 lockout, 1 refused while locked');
    check(sql(`SELECT 1 FROM users WHERE user_id = '${biller}' AND mfa_enabled`).length === 0, 'MFA never switched on for the locked account');

    // ---- 2. replay: the browser signs in, the same code through the API is refused ----
    const TECH = 'technician@demo.example';
    const page2 = await (await browser.newContext()).newPage();
    await page2.goto(WEB + '/');
    await page2.fill('input[autocomplete=username]', TECH);
    await page2.fill('input[type=password]', PASSWORD);
    await page2.click('button:has-text("Continue")');
    const techSecret = (await page2.textContent('pre')).trim();
    const used = await freshCode(techSecret); sent.push(used);
    await page2.fill('input[autocomplete=one-time-code]', used);
    await Promise.all([page2.waitForURL(/\/worklist/), page2.click('button:has-text("Sign in")')]);
    check(true, 'technician signed in in the browser');
    let login = await api('/auth/login', { email: TECH, password: PASSWORD });
    check(login.status === 200, 'password step again (API through Next.js)');
    r = await api('/auth/mfa/verify', { code: used }, login.body.pending_token);
    check(r.status === 401, 'the code the browser used is refused when replayed');
    check(sql(`SELECT 1 FROM auth_attempts WHERE account_key = 'user:${userId(TECH)}' AND reason = 'replay'`).length === 1,
          'PostgreSQL: attempt recorded as a replay');
    const next = await freshCode(techSecret); sent.push(next);
    r = await api('/auth/mfa/verify', { code: next }, login.body.pending_token);
    check(r.status === 200 && r.body.access_token, "the next step's code is accepted");
    check(sql(`SELECT count(*)::int AS n FROM totp_used WHERE user_id = '${userId(TECH)}'`)[0].n === 2, 'two steps recorded, no codes');

    // ---- 3. password step: a real and an unknown email answer alike ----
    const seen = {};
    for (const email of ['admin@demo.example', 'nobody-e2e@demo.example']) {
      seen[email] = [];
      for (let i = 0; i < 10; i++) {
        const x = await api('/auth/login', { email, password: 'not-the-password' });
        seen[email].push([x.status, JSON.stringify(x.body)]);
      }
    }
    check(JSON.stringify(seen['admin@demo.example']) === JSON.stringify(seen['nobody-e2e@demo.example'])
          && seen['admin@demo.example'].every(([s]) => s === 401), 'real and unknown email: the same 10 x 401');
    for (const email of ['admin@demo.example', 'nobody-e2e@demo.example']) {
      const p = await (await browser.newContext()).newPage();
      await p.goto(WEB + '/');
      await p.fill('input[autocomplete=username]', email);
      await p.fill('input[type=password]', PASSWORD);   // even the right password, once locked
      const [resp] = await Promise.all([p.waitForResponse((x) => x.url().endsWith('/api/auth/login')),
                                        p.click('button:has-text("Continue")')]);
      await p.waitForSelector('p[role=alert]');
      check(resp.status() === 429 && (await p.textContent('p[role=alert]')).includes('Too many sign-in attempts'),
            `${email}: 11th attempt locked, message shown`);
    }

    // ---- 4. nothing secret in the logs ----
    const logs = JSON.stringify(sql(`SELECT detail FROM audit_logs WHERE action = 'AUTH'`))
      + JSON.stringify(sql(`SELECT stage, account_key, ip, result, reason FROM auth_attempts`));
    const secretsNow = sql(`SELECT mfa_secret FROM users WHERE mfa_secret IS NOT NULL`).map((x) => x.mfa_secret);
    check(![PASSWORD, 'not-the-password', 'nobody-e2e', ...secretsNow].some((s) => logs.includes(s))
          && !sent.some((c) => sql(`SELECT 1 FROM audit_logs WHERE action = 'AUTH' AND detail::text LIKE '%${c}%'`).length),
          'no password, email, code or secret in the audit or attempt logs');
    console.log('auth_real: all checks passed');
    await browser.close();
  } catch (e) {
    await page.screenshot({ path: `${SHOTS}/auth-failure.png`, fullPage: true }).catch(() => {});
    await browser.close();
    throw e;
  }
})().catch((e) => { console.error(e); process.exit(1); });
