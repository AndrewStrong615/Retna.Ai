// Real-stack check of "Who opened this chart" (GET /patients/{id}/access): the front desk opens a chart, the provider leaves a
// list with the patient on it open, and the clinic's admin sees which was which. Run with e2e/real_stack.sh. Synthetic patient only.
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const fs = require('fs');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234';   // seed.DEMO_PASSWORD (synthetic accounts)
fs.mkdirSync(SHOTS, { recursive: true });
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const sql = (q) => execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
async function api(p, token, body, headers = {}) {
  const r = await fetch(WEB + '/api' + p, { method: body ? 'POST' : 'GET', headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}), ...headers }, body: body && JSON.stringify(body) });
  const t = await r.text();
  if (!r.ok) throw new Error(`${p} -> ${r.status} ${t}`);
  return JSON.parse(t);
}
async function signIn(email) {
  const r = await api('/auth/login', null, { email, password: PASSWORD });
  if (!r.mfa_enrolled) await api('/auth/mfa/enroll', r.pending_token, {});
  const secret = sql(`SELECT mfa_secret FROM users WHERE email = '${email}'`);
  const verify = async () => (await api('/auth/mfa/verify', r.pending_token, { code: await freshCode(secret) })).access_token;
  return { secret, token: await verify().catch(verify) };
}

(async () => {
  const desk = (await signIn('frontdesk@demo.example')).token, doc = (await signIn('provider@demo.example')).token;
  const admin = await signIn('admin@demo.example');
  const last = 'Access' + crypto.randomBytes(3).toString('hex');
  const p = await api('/patients?confirm_new=true', desk, { first_name: 'Test', last_name: last, dob: '1955-03-04' });
  await api('/patients/' + p.patient_id, desk);
  await api('/encounters', doc, { patient_id: p.patient_id, provider_id: (await api('/auth/me', doc)).user_id });
  const before = Number(sql(`SELECT count(*) FROM audit_logs WHERE action = 'READ' AND table_name = 'patients' AND record_id = '${p.patient_id}'`));
  for (let i = 0; i < 5; i++) await api('/encounters', doc, null, { 'X-Aetheris-Background': '1' });   // the sidebar's timer
  check(Number(sql(`SELECT count(*) FROM audit_logs WHERE action = 'READ' AND table_name = 'patients' AND record_id = '${p.patient_id}'`)) === before + 1, 'a list left open is logged once, not every 20 seconds');

  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1366, height: 900 }, deviceScaleFactor: 2 });
  try {
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', 'admin@demo.example');
    await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(admin.secret));
    await page.click('button:has-text("Sign in")');
    await page.locator('button:has-text("Sign out")').waitFor();
    await page.goto(WEB + '/patient?id=' + p.patient_id);
    const box = page.locator('[data-testid=chart-access]');
    await box.locator('button:has-text("Show")').click();
    const line = (name) => box.locator('.kv2', { hasText: name });
    await line('Demo Frontdesk').waitFor();
    check(/opened once/.test(await line('Demo Frontdesk').innerText()) && /changed: .*details/.test(await line('Demo Frontdesk').innerText()), 'the front desk registered the patient and opened the chart');
    const seen = await line('Demo Provider').innerText();
    check(/changed: .*visit/.test(seen) && /on a list/.test(seen), 'the provider opened a visit and saw the name on a list: ' + seen.replace(/\n/g, ' '));
    check(/opened/.test(await line('Demo Admin').innerText()), 'the admin who is looking is on it too');
    await box.scrollIntoViewIfNeeded();
    await page.screenshot({ path: SHOTS + '/chart-access.png' });
    console.log('ALL OK');
  } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
