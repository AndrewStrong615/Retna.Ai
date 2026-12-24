// Real-stack check, on both visit screens (e2e/visit.js): a page opened in a NEW browser tab (a bookmark, "open in new tab", the browser closed and opened
// again) is the same page. A new tab holds no access token until its first request was answered, and a role read before that is nobody's: until 2026-12-24 a
// visit opened that way had no dictation box and no word why, and the front desk's list "Two charts, one person?" was missing.
// Synthetic patients only. Run: NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1|0 E2E_REBUILD=1 E2E_SCRIPTS=new_tab_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `nt-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}

(async () => {
  const browser = await chromium.launch(), last = 'Tab' + crypto.randomBytes(3).toString('hex');
  // one person at one browser: signed in once, then every page in a tab of its own
  const person = async (seeded) => {
    const ctx = await browser.newContext({ viewport: { width: 1366, height: 900 } }), page = await ctx.newPage(), email = own(seeded);
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    const api = (path, body) => page.evaluate(async ([p, b]) => {
      const r = await fetch('/api' + p, { method: b ? 'POST' : 'GET', headers: { 'content-type': 'application/json', authorization: 'Bearer ' + sessionStorage.getItem('token') }, body: b ? JSON.stringify(b) : undefined });
      if (!r.ok) throw new Error(`${p} -> ${r.status} ${await r.text()}`); return r.json(); }, [path, body]);
    const tab = async (path) => {   // Playwright's new page is a new tab: the cookies are there, sessionStorage is empty
      const x = await ctx.newPage(); x.setDefaultTimeout(15000); await x.goto(WEB + path); return x; };
    return { api, tab };
  };
  try {
    const desk = await person('frontdesk@demo.example'), doc = await person('provider@demo.example'), tech = await person('technician@demo.example');
    const born = { last_name: last, dob: '1950-02-02' }, a = await desk.api('/patients?confirm_new=true', { first_name: 'Nora', ...born }); await desk.api('/patients?confirm_new=true', { first_name: 'Nora', ...born });
    const e = await doc.api('/encounters', { patient_id: a.patient_id });

    const visit = await doc.tab(`/visit?id=${e.encounter_id}`), screen = await visitScreen(visit);
    await visit.locator(screen === 'workspace' ? '#tx' : 'textarea[aria-label="Dictation"]').fill('Lens clear OU.');
    check(true, `a visit in a new tab has its dictation box (${screen})`);

    const patients = await desk.tab('/patients');
    await patients.getByTestId('doubles').getByText(last).first().waitFor(); check(true, 'the front desk sees the two charts of one person');

    const list = await tech.tab('/worklist');
    await list.getByTestId('wl-row').filter({ hasText: last }).click();
    await list.waitForURL(/\/intake\?id=/); check(true, "a technician's Today opens the intake, not the doctor's visit");
  } finally { await browser.close(); }
  console.log('new tab: all checks passed');
})().catch((e) => { console.error(e); process.exit(1); });
