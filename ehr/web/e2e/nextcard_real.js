// The worklist's "Next" card on the REAL stack (next start + FastAPI + PostgreSQL; run with e2e/real_stack.sh,
// E2E_SCRIPTS=nextcard_real.js). PR 83 review round 3: the card's clinical details must follow the server, survive slow,
// out-of-order and failed requests, and always say when they are not current. Another client (another tab, the front
// desk) changes the chart through the API while the worklist stays open. Checks:
//  R1  an allergy added elsewhere appears on the card without a reload (worklist refresh, 10 s)
//  R2  out of order: a SLOW older answer (sent before the change) arriving after a newer one never replaces it
//  R3  a failed refresh keeps the last details and says "Not updated since <time>"; Retry clears it
//  R4  a failed first load says "Could not load", shows no clinical value at all; Retry loads them
//  R5  the details on the card are those of the visit on the card (data-encounter = the card's visit)
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const PASSWORD = 'demo-password-1234';
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const secrets = {}, users = {};
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `nc-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text();
  if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const browser = await chromium.launch();
  const prov = await apiLogin('provider@demo.example'), desk = await apiLogin('frontdesk@demo.example'), tech = await apiLogin('technician@demo.example');
  // a visit ready for the doctor, so the card has someone to show
  const P = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Nell', last_name: 'Nextcard' + crypto.randomBytes(3).toString('hex'), dob: '1950-02-02' } });
  const E = (await api('/encounters', { token: prov, body: { patient_id: P.patient_id, chief_complaint: 'glaucoma follow-up' } })).encounter_id;
  await api(`/encounters/${E}/findings`, { method: 'PUT', token: tech, body: { va_sc_od: '20/30', va_sc_os: '20/40', iop_od: 15, iop_os: 16 } });
  await api(`/encounters/${E}/intake-done`, { method: 'POST', token: tech });

  const ctx = await browser.newContext({ viewport: { width: 1536, height: 864 } });
  const page = await ctx.newPage(); page.setDefaultTimeout(15000);
  const errs = []; page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
  const email = own('provider@demo.example');
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
  await page.click('button:has-text("Sign in")');
  await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
  if (!page.url().includes('/worklist')) await page.goto(WEB + '/worklist');
  await page.waitForSelector('[data-testid=next-card] .nc-facts[data-encounter]');

  // R5: the card's visit and the details' visit are the same
  const cardEnc = await page.getAttribute('[data-testid=next-card] .nc-facts', 'data-encounter');
  const enc = await api(`/encounters/${cardEnc}`, { token: prov });
  const cardName = (await page.locator('[data-testid=next-card] h2 button').innerText()).trim();
  check(cardName === `${enc.last_name}, ${enc.first_name}`, `R5: the details on the card belong to the visit on the card (${cardName})`);
  const pid = enc.patient_id;
  const facts = () => page.locator('[data-testid=next-card] .nc-facts').innerText();
  const detailsPath = (u) => new URL(u).pathname === `/api/encounters/${cardEnc}`;

  // R1: an allergy added by another client shows without a reload
  const tag1 = 'e2e-latex-' + crypto.randomBytes(2).toString('hex');
  await api(`/patients/${pid}/allergies`, { token: desk, body: { substance: tag1, reaction: 'hives', severity: 'moderate' } });
  const t1 = Date.now();
  await page.waitForFunction((t) => document.querySelector('[data-testid=next-card] .nc-facts')?.textContent.includes(t), tag1, { timeout: 12500 });
  check(true, `R1: allergy added by another client appears on the card in ${((Date.now() - t1) / 1000).toFixed(1)} s, no reload`);

  // R2: a slow OLD answer (taken before the change) is released only after a newer answer arrived: the card keeps the newer
  let slow = 0, release;
  const released = new Promise((r) => { release = r; });
  await page.route(detailsPath, async (route) => {
    if (route.request().method() !== 'GET' || slow++ > 0) return route.continue();
    const old = await route.fetch();   // answered by the server NOW, before the change below
    await released; await route.fulfill({ response: old });
  });
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));   // request 1 (held)
  await sleep(400);
  const tag2 = 'e2e-iodine-' + crypto.randomBytes(2).toString('hex');
  await api(`/patients/${pid}/allergies`, { token: desk, body: { substance: tag2, severity: 'mild' } });
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));   // request 2 (passes)
  await page.waitForFunction((t) => document.querySelector('[data-testid=next-card] .nc-facts')?.textContent.includes(t), tag2, { timeout: 8000 });
  release(); await sleep(1500);
  check((await facts()).includes(tag2), 'R2: the older answer, arriving last, did not replace the newer one');
  check(slow >= 2, `R2: the race really happened (${slow} detail requests while held)`);
  await page.unroute(detailsPath);

  // R3: a refresh fails: the last details stay, the card says they are not current; Retry recovers
  await page.route(detailsPath, (route) => route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"down"}' }));
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await page.waitForSelector('[data-testid=nc-stale]', { timeout: 8000 });
  const f3 = await facts();
  check(/Not updated since/.test(f3) && f3.includes(tag2) && /IOP/.test(f3), 'R3: a failed refresh keeps the last details and says "Not updated since ..."');
  await page.unroute(detailsPath);
  await page.click('[data-testid=nc-stale] button:has-text("Retry")');
  await page.waitForSelector('[data-testid=nc-stale]', { state: 'detached', timeout: 8000 });
  check(true, 'R3: Retry after the server is back clears the warning');

  // R4: the first load fails: nothing clinical is shown, only "Could not load" + Retry
  await page.route(detailsPath, (route) => route.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"boom"}' }));
  await page.reload(); await page.waitForSelector('[data-testid=nc-error]', { timeout: 15000 });
  const f4 = await facts();
  check(/Could not load/.test(f4) && !/IOP|VA |Allergy|No allergies/.test(f4), 'R4: a failed first load shows no clinical value, only "Could not load"');
  await page.unroute(detailsPath);
  await page.click('[data-testid=nc-error] button:has-text("Retry")');
  await page.waitForFunction((t) => document.querySelector('[data-testid=next-card] .nc-facts')?.textContent.includes(t), tag2, { timeout: 8000 });
  check(true, 'R4: Retry loads the details');
  check(errs.length === 0, 'no page errors ' + JSON.stringify(errs));
  await browser.close();
  console.log(`next card real-stack e2e: all ${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
