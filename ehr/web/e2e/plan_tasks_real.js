// Real-stack check: no line of the plan is forgotten (backend/app/plan_lines.py, components/encounter/Note.tsx PlanLines).
//  1. an open globe: "CT orbits now" and "send to the operating room at the hospital today" stand in ONE question, each with the people it goes to;
//     one press on a line makes that task, the last one ends the question; after signing the technician and the front desk have them, urgent;
//  2. "Make all N tasks" makes them all; "Nobody needs to be told" makes none.
// Synthetic patients only. Run: E2E_REBUILD=1 E2E_SCRIPTS=plan_tasks_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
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
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const psql = (q) => execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
async function api(path, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + path, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${path} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example'), PROV = own('provider@demo.example');
  const visit = async (transcript) => {
    const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Omar', last_name: 'Planned' + crypto.randomBytes(3).toString('hex'), dob: '1951-04-02', insurance_payer_id: 'DEMO1', insurance_member_id: 'M7' } });
    const E = (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id;
    await api(`/encounters/${E}/process`, { token: prov, body: { transcript } });
    return { P: p.patient_id, E };
  };
  const browser = await chromium.launch();
  let page;
  try {
    page = await (await browser.newContext({ viewport: { width: 1366, height: 900 }, deviceScaleFactor: 2 })).newPage(); const errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    const t = (id) => page.getByTestId(id), shot = (n) => page.screenshot({ path: `${SHOTS}/plan_${n}.png` });
    const q = () => page.locator('[data-testid=review-item][data-open=true]', { hasText: 'nobody is told' });
    const open = async (E) => { await page.goto(`${WEB}/visit?id=${E}`); check(await visitScreen(page) === 'workspace', 'the new visit screen'); await q().getByTestId('make-tasks').waitFor(); };
    const sign = async () => {
      await page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; });
      await t('review-sign').click(); await t('sign-dialog').waitFor();
    };
    const tasks = async (P) => psql(`SELECT string_agg(title || ' | ' || role || ' | ' || urgent, E'\\n' ORDER BY title) FROM tasks WHERE patient_id = '${P}'`).split('\n');

    // ---- 1. an open globe
    const a = await visit('Assessment: open globe left eye. Plan: shield left eye. CT orbits now. Nothing by mouth. Send to the operating room at the hospital today. Return in 1 week.');
    await open(a.E); await q().scrollIntoViewIfNeeded(); await shot('1_question');
    const rows = () => q().locator('[data-testid=plan-lines] li').allInnerTexts();
    check((await rows()).length === 2 && /CT orbits now/.test((await rows())[0]) && /operating room/.test((await rows())[1]), 'one question holds both lines and nothing else: ' + (await rows()).join(' / ').replace(/\n/g, ' '));
    check(await q().getByTestId('make-tasks').innerText() === 'Make all 2 tasks', 'one press can make both');
    await q().locator('[data-testid=plan-lines] li').first().getByRole('button').click();
    await page.waitForFunction(() => document.querySelectorAll('[data-testid=plan-lines] li').length === 1);
    check(/operating room/.test((await rows())[0]), 'a line that was pressed is gone, the other still asks');
    await q().getByTestId('make-tasks').click(); await q().waitFor({ state: 'detached' });
    check(true, 'the last press ends the question');
    await t('dx-offer').first().click();
    await sign(); await shot('2_signing'); await t('confirm-sign').click(); await t('signed-note').waitFor();
    const ta = await tasks(a.P);
    check(ta.some((x) => /^CT orbits now \| technician \| true/.test(x)) && ta.some((x) => /^Send to the operating room.* \| frontdesk \| true/.test(x)), 'both tasks are with the right people, urgent: ' + ta.join(' / '));

    // ---- 2. all at once, and none
    const b = await visit('Assessment: ptosis right eye. Plan: acetylcholine receptor antibodies. Chest CT. Return in 2 weeks.');
    await open(b.E); await q().getByTestId('make-tasks').click(); await q().waitFor({ state: 'detached' });
    check(true, 'one press for all of them');
    const c = await visit('Assessment: dry eye both eyes. Plan: sleep study. Return in 3 months.');
    await open(c.E); check(/^Make a task for the /.test(await q().getByTestId('make-tasks').innerText()), 'one line: the button says who gets it');
    await q().getByRole('button', { name: 'Nobody needs to be told' }).click(); await q().waitFor({ state: 'detached' });
    await t('dx-offer').first().click();
    await sign(); await t('confirm-sign').click(); await t('signed-note').waitFor();
    check(!(await tasks(c.P)).some((x) => /sleep/i.test(x)), '"Nobody needs to be told" makes no task');
    check(!errs.length, 'no page errors ' + errs.join(' | '));
    console.log('PASS plan_tasks_real');
  } catch (e) { await page?.screenshot({ path: `${SHOTS}/plan_failure.png`, fullPage: true }).catch(() => {}); throw e; }
  finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
