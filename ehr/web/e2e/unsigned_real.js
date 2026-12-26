// A visit left unsigned overnight, on the REAL stack (next start + FastAPI + PostgreSQL; run by e2e/real_stack.sh): it leaves
// the day list, so the physician's worklist lists it separately until it is signed. A technician does not see that list,
// and a failed check says so instead of looking like "nothing open". One opened by mistake is cancelled with a reason.
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { inMenu, menuItems } = require('./visit');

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
  const prov = await apiLogin('provider@demo.example');
  const last = 'Overnight' + crypto.randomBytes(3).toString('hex');
  const P = await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Olga', last_name: last, dob: '1950-02-02' } });
  const E = (await api('/encounters', { token: prov, body: { patient_id: P.patient_id, chief_complaint: 'red eye' } })).encounter_id;
  await api(`/encounters/${E}/process`, { token: prov, body: { transcript: 'Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year.' } });
  const signIn = async (seeded) => {
    const page = await (await browser.newContext({ viewport: { width: 1536, height: 864 } })).newPage(); page.setDefaultTimeout(15000);
    page.on('pageerror', (e) => { throw e; });
    const email = own(seeded);
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
    await page.click('button:has-text("Sign in")');
    await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    await page.goto(WEB + '/worklist'); await page.waitForSelector('[data-testid=wl-row], [data-testid=empty-day]');
    return page;
  };
  const page = await signIn('provider@demo.example');
  const row = page.locator('[data-testid=unsigned-row]', { hasText: last });
  check(await page.locator('[data-testid=wl-row]', { hasText: last }).count() === 1 && await row.count() === 0, "today's visit is on the day list only");
  execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `UPDATE encounters SET date_of_service = current_date - 1 WHERE encounter_id = ${lit(E)}`]);
  await row.waitFor();   // the worklist left open refreshes by itself
  check(await page.locator('[data-testid=wl-row]', { hasText: last }).count() === 0, 'the next day it has left the day list');
  check(/note not signed/.test(await row.innerText()), 'and is listed as not signed, from an earlier day');
  if (process.env.E2E_SHOT) await page.screenshot({ path: process.env.E2E_SHOT });

  await page.route('**/api/encounters/unsigned', (r) => r.fulfill({ status: 503, body: '{}' }));
  await page.waitForSelector('text=Could not check for unsigned visits');
  check(await row.count() === 1, 'a failed check is said, and keeps what was listed');
  await page.unroute('**/api/encounters/unsigned');

  const tech = await signIn('technician@demo.example');
  check(await tech.locator('[data-testid=unsigned-earlier]').count() === 0, 'a technician does not get the list');

  await row.click(); await page.waitForURL((u) => u.pathname.startsWith('/visit') && u.search.includes(E));
  check(true, 'it opens the visit');
  const note = (await api(`/encounters/${E}`, { token: prov })).notes.at(-1);
  await api(`/encounters/${E}/sign`, { token: prov, body: { draft_version: note.version, ...Object.fromEntries(['findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, note.content[k]])) } });
  await page.goto(WEB + '/worklist'); await page.waitForSelector('[data-testid=wl-row], [data-testid=empty-day]'); await page.waitForTimeout(1500);
  check(await row.count() === 0, 'once signed it is gone');

  // opened by mistake: the technician measured something meanwhile, so the physician is told before it is cancelled
  const M = (await api('/encounters', { token: prov, body: { patient_id: P.patient_id, chief_complaint: 'opened twice' } })).encounter_id;
  await page.goto(WEB + '/visit?id=' + M);
  await inMenu(page, 'visit-menu', 'cancel-open');
  check(await page.locator('[data-testid=cancel-confirm]').isDisabled(), 'cancelling needs a reason');
  await api(`/encounters/${M}/findings`, { method: 'PUT', token: await apiLogin('technician@demo.example'), body: { iop_od: 18 } });
  await page.click('button:has-text("Duplicate visit")'); await page.click('[data-testid=cancel-confirm]');
  await page.waitForSelector('[data-testid=cancel-has]');
  check(/already has measurements/.test(await page.innerText('[data-testid=cancel-has]')) && (await api(`/encounters/${M}`, { token: prov })).status === 'in-progress', 'what it already holds is named first, and nothing has changed yet');
  if (process.env.E2E_SHOT) await page.screenshot({ path: process.env.E2E_SHOT.replace('.png', '-cancel.png'), fullPage: true });
  await page.click('[data-testid=cancel-confirm]');
  await page.waitForURL((u) => u.pathname.startsWith('/worklist')); await page.waitForSelector('[data-testid=wl-row], [data-testid=empty-day]');
  check(await page.locator('[data-testid=wl-row]', { hasText: 'opened twice' }).count() === 0, 'cancelled: it is off the day list');
  await page.goto(WEB + '/visit?id=' + M); await page.waitForSelector('[data-testid=cancelled-visit]');
  check(/Duplicate visit/.test(await page.innerText('[data-testid=cancelled-visit]')) && !(await page.getByTestId('visit-menu').count() && (await menuItems(page, 'visit-menu')).some((x) => x.id === 'cancel-open')) && await page.locator('[data-testid=cancel-open], button:has-text("Add amendment")').count() === 0, 'the visit itself still opens, read-only, with the reason');
  if (process.env.E2E_SHOT) await page.screenshot({ path: process.env.E2E_SHOT.replace('.png', '-cancelled.png'), fullPage: true });

  // the physician of a visit has left the clinic: the others see it, and can only cancel it
  const G = (await api('/encounters', { token: prov, body: { patient_id: P.patient_id, chief_complaint: 'left behind' } })).encounter_id;
  execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `WITH g AS (INSERT INTO users (clinic_id, email, full_name, role, password_hash, disabled_at)
    SELECT clinic_id, 'gone-' || gen_random_uuid(), 'Dr. Gone', 'provider', 'x', now() FROM users WHERE email = 'provider@demo.example' RETURNING user_id)
    UPDATE encounters SET date_of_service = current_date - 1, provider_id = (SELECT user_id FROM g) WHERE encounter_id = ${lit(G)}`]);
  await page.goto(WEB + '/worklist');
  const left = page.locator('[data-testid=unsigned-row]', { hasText: 'left behind' }); await left.waitFor();
  check(/Dr. Gone can no longer sign: you can only cancel it/.test(await left.innerText()), 'a visit of a physician who left is listed for the others, with that name');
  if (process.env.E2E_SHOT) await page.screenshot({ path: process.env.E2E_SHOT.replace('.png', '-gone.png') });
  await left.click(); await inMenu(page, 'visit-menu', 'cancel-open'); await page.click('button:has-text("Patient was not seen")'); await page.click('[data-testid=cancel-confirm]');
  await page.waitForURL((u) => u.pathname.startsWith('/worklist')); await page.waitForTimeout(1500);
  check(await left.count() === 0, 'cancelled with a reason, it is gone');
  await browser.close(); console.log(`${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
