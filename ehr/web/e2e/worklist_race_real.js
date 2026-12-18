// The worklist and the sidebar against OUT-OF-ORDER answers to GET /encounters, on the REAL stack (next start + FastAPI +
// PostgreSQL; E2E_SCRIPTS=worklist_race_real.js bash e2e/real_stack.sh). PR 83 review round 4 reproduced: hold an older
// list request (A next), let a newer one through (A signed, B next), release the older one: A became "next" again and N
// opened A's signed visit. Every list request is now numbered and only the newest one's answer (data OR error) is used.
// Checks:
//  W1  focus refresh: an older answer released after a newer one does not bring A back (card, list, sidebar "Up next")
//  W2  N then opens B, the patient who is really next (not A's signed visit)
//  W3  polling overlap: a held 10 s poll answer released after a focus refresh's newer answer changes nothing
//  W4  an older request that FAILS after a newer one succeeded shows no error and keeps the newer list
//  W5  the sidebar (own requests) under the same race: "Up next" stays current; a failed refresh keeps the day list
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
function own(seeded) {
  if (!users[seeded]) {
    const email = `wr-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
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
  // every visit still open from earlier scripts is signed first, so "next" is decided by this script's visits only
  const signIt = async (e) => {
    const n = await api(`/encounters/${e}/process`, { body: { transcript: 'Lids OU normal. Lens OU 1+ NS. Assessment: cataract OU. Plan: return 1 year.' }, token: prov });
    const body = Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]]));
    await api(`/encounters/${e}/sign`, { body, token: prov });
  };
  const mk = async (last) => {
    const P = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Rae', last_name: last + crypto.randomBytes(2).toString('hex'), dob: '1955-05-05' } });
    const e = (await api('/encounters', { token: prov, body: { patient_id: P.patient_id, chief_complaint: 'cataract evaluation' } })).encounter_id;
    await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body: { va_sc_od: '20/30', va_sc_os: '20/40', iop_od: 15, iop_os: 16 } });
    await api(`/encounters/${e}/intake-done`, { method: 'POST', token: tech });
    return { id: e, name: `${P.last_name}, ${P.first_name}` };
  };
  // Visits left open by earlier scripts (often another doctor's, which this account may not sign) would be "next" before
  // this script's visits: test setup only, as the database owner, they go back to "waiting for intake".
  execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', "UPDATE encounters SET intake_done_at = NULL WHERE intake_done_at IS NOT NULL AND status NOT IN ('signed', 'billed')"]);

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

  // the list request (exact path, GET) can be held: its answer is taken from the server at once, released later
  const isList = (u) => new URL(u).pathname === '/api/encounters';
  let holding = false, failHeld = false; const held = [];
  await page.route(isList, async (route) => {
    if (route.request().method() !== 'GET' || !holding) return route.continue();
    const answer = await route.fetch();   // the server's answer NOW (before the change)
    held.push(async () => failHeld ? route.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"old request failed"}' }) : route.fulfill({ response: answer }));
  });
  const releaseAll = async () => { const h = held.splice(0); for (const f of h) await f(); };
  const cardName = () => page.locator('[data-testid=next-card] h2 button').innerText().then((s) => s.trim()).catch(() => '');
  const sideNext = () => page.locator('[data-testid=side-next]').innerText().catch(() => '');
  const focus = () => page.evaluate(() => window.dispatchEvent(new Event('focus')));

  // ---- W1 + W2: focus refresh race
  const A = await mk('Ahead'); await sleep(1100); const B = await mk('Behind');
  await page.goto(WEB + '/worklist'); await page.waitForFunction((n) => document.querySelector('[data-testid=next-card] h2 button')?.textContent.trim() === n, A.name);
  check(true, `W1 setup: ${A.name} is next`);
  holding = true; await focus(); await sleep(1200);
  check(held.length >= 1, `W1: an older list request is held (${held.length})`);
  holding = false; await signIt(A.id);
  await focus();
  await page.waitForFunction((n) => document.querySelector('[data-testid=next-card] h2 button')?.textContent.trim() === n, B.name);
  await releaseAll(); await sleep(1500);
  check(await cardName() === B.name, `W1: the older answer, released last, did not bring ${A.name} back (card shows ${await cardName()})`);
  const rowA = await page.locator('[data-testid=wl-row]', { hasText: A.name }).innerText();
  check(/signed/.test(rowA), 'W1: the list still shows A as signed');
  await page.locator('h1, .pane').first().click({ position: { x: 3, y: 3 } }).catch(() => {});
  await page.keyboard.press('n'); await page.waitForURL(/visit\?id=/);
  check(page.url().includes(B.id), `W2: N opens ${B.name}, not ${A.name}'s signed visit`);

  // ---- W3: a 10 s poll overlapping a focus refresh
  await page.goto(WEB + '/worklist'); await page.waitForFunction((n) => document.querySelector('[data-testid=next-card] h2 button')?.textContent.trim() === n, B.name);
  const C = await mk('Coming');
  holding = true; const t0 = Date.now();
  while (!held.length && Date.now() - t0 < 25000) await sleep(200);   // the poll (10 s worklist, 20 s sidebar) gets held
  check(held.length >= 1, `W3: a polling request is held after ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  holding = false; await signIt(B.id); await focus();
  await page.waitForFunction((n) => document.querySelector('[data-testid=next-card] h2 button')?.textContent.trim() === n, C.name);
  await releaseAll(); await sleep(1500);
  check(await cardName() === C.name, `W3: the held poll answer did not bring ${B.name} back`);

  // ---- W4: an older request that fails after a newer one succeeded
  holding = true; failHeld = true; await focus(); await sleep(1200);
  holding = false; await focus(); await sleep(1500);
  await releaseAll(); await sleep(1200); failHeld = false;
  check(await page.locator('.bad[role=alert]').count() === 0 && await cardName() === C.name, 'W4: a late failure of an older request shows no error and keeps the current list');

  // ---- W5: the sidebar (its own list requests: 20 s timer and focus) under the same race
  const D = await mk('Dawn');   // D is checked in now; C stays next
  await page.goto(WEB + '/tasks');   // "Up next" is on every page but the worklist (which has the Next card)
  await page.waitForFunction((n) => document.querySelector('[data-testid=side-next]')?.textContent.includes(n), C.name.split(',')[0]);
  holding = true; await focus(); await sleep(1500);   // the sidebar's request held (C not yet signed: old answer)
  check(held.length >= 1, `W5: the sidebar's list request is held (${held.length})`);
  holding = false; await signIt(C.id); await focus();
  await page.waitForFunction((n) => document.querySelector('[data-testid=side-next]')?.textContent.includes(n), D.name.split(',')[0]);
  await releaseAll(); await sleep(1500);
  check((await sideNext()).includes(D.name.split(',')[0]), `W5: sidebar "Up next" stays ${D.name} after the older answer arrives`);
  // J / K walk the sidebar's CURRENT list: from D's visit, K goes to C (checked in before D), shown signed (read-only)
  await page.goto(WEB + '/visit?id=' + D.id); await page.waitForSelector('.side .slot, [data-testid=side-next], .side');
  await sleep(1500);
  const slotC = await page.locator('.side .slot', { hasText: C.name.split(',')[0] }).innerHTML().catch(() => '');
  check(/done/.test(slotC), 'W5: the sidebar day list shows C as signed');
  // a failed sidebar refresh keeps the day list (it used to empty it and zero the counts)
  await page.route(isList, (route) => route.request().method() === 'GET' ? route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"down"}' }) : route.continue());
  await page.waitForSelector('.side .slot'); await sleep(500);
  const slots0 = await page.locator('.side .slot').count();
  await focus(); await sleep(1500);
  check(slots0 > 0 && await page.locator('.side .slot').count() === slots0, `W5: a failed sidebar refresh keeps the day list (${slots0} visits)`);
  await page.unroute(isList);
  await page.locator('h1').first().click({ position: { x: 2, y: 2 } }).catch(() => {});
  await page.keyboard.press('k'); await page.waitForURL((u) => !u.href.includes(D.id));
  check(page.url().includes(C.id), 'W5: K from D opens C, the visit before it in the sidebar list');
  check(errs.length === 0, 'no page errors ' + JSON.stringify(errs));
  await browser.close();
  console.log(`worklist race real-stack e2e: all ${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
