// Real-stack end-to-end check of the recall checkboxes on the visit screen (MASTER_ROADMAP.md C-1, Phase 0.1).
// Unlike e2e/demo.js (the static demo with a fake backend in the browser), this drives the real Next.js server
// (`next start`, not the demo build), which forwards /api/* to FastAPI on PostgreSQL. Run it with e2e/real_stack.sh.
// Works on both visit screens (e2e/visit.js). On the new one the tick boxes stand beside the follow-up field, so the note is made first.
// Synthetic patient only. Checks:
//  1. a visit opened from a recall-booked appointment pre-ticks THAT recall, and only that one;
//  2. the physician can untick it;
//  3. the sign request sends only the ticked recall ids;
//  4. unticked recalls are unchanged in PostgreSQL (every column);
//  5. the signed encounter, the signed note and the audit rows are right.
// Env: E2E_WEB (Next.js, default http://localhost:3000), E2E_OWNER_URL (Postgres owner URL of the e2e database,
// read-only checks with psql), E2E_SHOTS (screenshots on failure).
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const fs = require('fs');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234';   // seed.DEMO_PASSWORD (synthetic accounts)
fs.mkdirSync(SHOTS, { recursive: true });

function check(ok, msg) { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); }
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// ---- PostgreSQL, read as the owner (RLS does not hide rows from it); never writes ----
function sql(q) {
  const out = execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c',
    `SELECT coalesce(json_agg(t), '[]') FROM (${q}) t`], { encoding: 'utf8' });
  return JSON.parse(out);
}
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const recallRow = (id) => sql(`SELECT * FROM recalls WHERE recall_id = ${lit(id)}`)[0];

// ---- TOTP: e2e/totp.js (each code is accepted once, so every sign-in waits for an unused step) ----
const { freshCode } = require('./totp');
const { visitScreen, pressSign } = require('./visit');
const secrets = {};   // email -> TOTP secret, kept from the first (enrolling) sign-in

// ---- the API, through the same Next.js server the browser uses (/api/* -> FastAPI) ----
async function api(path, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + path, {
    method: method || (body ? 'POST' : 'GET'),
    headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) },
    body: body ? JSON.stringify(body) : undefined });
  const text = await r.text();
  if (!r.ok) throw new Error(`${method || (body ? 'POST' : 'GET')} ${path} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(email) {
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  if (!r.mfa_enrolled) secrets[email] = (await api('/auth/mfa/enroll', { method: 'POST', token: r.pending_token })).secret;
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}
async function signedVisit(prov, pid, transcript) {   // setup only: an earlier visit that leaves a recall behind
  const e = await api('/encounters', { body: { patient_id: pid }, token: prov });
  const n = await api(`/encounters/${e.encounter_id}/process`, { body: { transcript }, token: prov });
  const body = Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]]));
  await api(`/encounters/${e.encounter_id}/sign`, { body, token: prov });
  return e.encounter_id;
}
async function bookAndCheckIn(desk, recallId) {
  const when = new Date(Date.now() + 3600e3).toISOString();
  const a = await api(`/recalls/${recallId}/schedule`, { body: { starts_at: when }, token: desk });
  return (await api(`/appointments/${a.appointment_id}/check-in`, { method: 'POST', token: desk })).encounter.encounter_id;
}

(async () => {
  // ---------- setup through the API: one synthetic patient with two open recalls ----------
  const desk = await apiLogin('frontdesk@demo.example');
  const prov = await apiLogin('provider@demo.example');
  const providerId = sql(`SELECT user_id FROM users WHERE email = 'provider@demo.example'`)[0].user_id;
  const p = await api('/patients?confirm_new=true', { token: desk, body: {
    first_name: 'Recall', last_name: 'Synthetic' + crypto.randomBytes(3).toString('hex'), dob: '1958-05-02',
    insurance_payer_id: 'DEMO1', insurance_member_id: 'M123' } });
  await signedVisit(prov, p.patient_id, 'Lens OS 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 4 weeks.');
  await signedVisit(prov, p.patient_id, 'Lens OD 1+ NS. Cornea OS clear. Assessment: cataract OD. Plan: return 6 months.');
  const open = sql(`SELECT recall_id, reason, due_on FROM recalls WHERE patient_id = ${lit(p.patient_id)} AND status = 'due' ORDER BY due_on`);
  check(open.length === 2, 'setup: two open recalls (the second visit did not close the first)');
  const [A, B] = open.map((r) => r.recall_id);   // A due in 4 weeks, B in 6 months

  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push('pageerror ' + e.message));
  page.on('dialog', (d) => d.accept());
  const signBodies = [];
  page.on('request', (r) => { if (r.method() === 'POST' && /\/api\/encounters\/[^/]+\/sign$/.test(r.url())) signBodies.push(JSON.parse(r.postData())); });

  try {
    // ---------- the physician signs in through the real sign-in page (password, then authenticator code) ----------
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', 'provider@demo.example');
    await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets['provider@demo.example']));
    await page.click('button:has-text("Sign in")');
    await page.waitForURL((u) => !u.pathname.match(/^\/?$/));

    // The follow-up list shows the patient's open recalls in due-date order (the API's ORDER BY due_on). Reasons
    // can repeat (visit 1 adds its own "cataract OS" recall), so find the row by its place in that order and check
    // its text names the same reason.
    const boxFor = async (rid) => {
      const want = sql(`SELECT recall_id, reason FROM recalls WHERE patient_id = ${lit(p.patient_id)} AND status IN ('due', 'scheduled') ORDER BY due_on`);
      const rows = page.locator(isNew ? '[data-testid=note] .recalls label' : 'aside .item').filter({ has: page.locator('input[type=checkbox]') });
      await rows.first().waitFor();
      check(await rows.count() === want.length, `follow-up list shows the ${want.length} open recalls`);
      const i = want.findIndex((r) => r.recall_id === rid);
      check(i >= 0 && (await rows.nth(i).innerText()).includes(want[i].reason), `row ${i + 1} is recall "${want[i] && want[i].reason}"`);
      return rows.nth(i).locator('input[type=checkbox]');
    };
    let isNew = false;
    async function openVisit(E) {   // up to the tick boxes; on the way, both screens name the open follow-ups before anything is dictated
      await page.goto(`${WEB}/visit?id=${E}`);
      isNew = await visitScreen(page) === 'workspace';
      if (!isNew) return void await page.waitForSelector('text=Follow-ups due');
      const before = await page.innerText('[data-testid=context]');
      check(open.every((r) => before.includes(r.reason)), 'new screen: the open follow-ups are listed before there is a note');
      await dictate();
    }
    async function dictate() {
      await page.fill(isNew ? '#tx' : 'textarea[aria-label="Dictation"]', 'Lens OS 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 1 year.');
      await page.click(isNew ? '[data-testid=structure]' : 'button:has-text("Done: structure note")');
      await page.waitForSelector(isNew ? '[data-testid=note]' : 'text=Draft note');
    }
    async function sign() {
      if (isNew) {
        const ready = page.locator('[data-testid=review-sign]:not([disabled])'), item = page.locator('[data-testid=confirm-item]:not([disabled])').first();
        for (let i = 0; i < 40 && !(await ready.count()); i++) { await item.click({ timeout: 500 }).catch(() => {}); await page.waitForTimeout(200); }   // each open question by its own button
        await ready.click();
        await pressSign(page);      // not at once: a press in the first moments is ignored when the medication list comes late
        return void await page.waitForSelector('[data-testid=signed-banner]');
      }
      await dictate();
      for (const a of await page.locator('.alert input[type=checkbox]').all()) if (!(await a.isChecked())) await a.check();
      await page.click('button:has-text("Review & Sign")');
      await page.waitForSelector('text=Signed. Your active time');
    }
    const audit = (rid) => sql(`SELECT log_id, action, user_id FROM audit_logs WHERE table_name = 'recalls' AND action <> 'READ' AND record_id = ${lit(rid)} ORDER BY log_id`);

    // ---------- visit 1: booked from recall A; the physician unticks it ----------
    const beforeA0 = recallRow(A), beforeB0 = recallRow(B);
    const enc1 = await bookAndCheckIn(desk, A);
    const afterBookA = recallRow(A);
    check(afterBookA.status === 'scheduled' && afterBookA.fulfilled_by_encounter === null, 'booking A only schedules it');
    const auditA1 = audit(A).length, auditB1 = audit(B).length;
    await openVisit(enc1);
    const a1 = await boxFor(A), b1 = await boxFor(B);
    check(await a1.isChecked(), 'visit 1: recall A (booked for this visit) is pre-ticked');
    check(!(await b1.isChecked()), 'visit 1: recall B (not booked) is not ticked');
    await page.screenshot({ path: `${SHOTS}/1_preticked.png`, fullPage: true });
    await a1.uncheck();
    check(!(await a1.isChecked()), 'visit 1: the physician can untick A');
    await sign();
    check(signBodies.length === 1 && same(signBodies[0].fulfilled_recalls, []), 'visit 1: sign request sent fulfilled_recalls = []');
    check(same(recallRow(A), { ...afterBookA, status: 'due' }), 'visit 1: A left open goes back to the follow-up list (due), every other column unchanged');
    check(same(recallRow(B), beforeB0), 'visit 1: B unchanged in PostgreSQL (still due, every column)');
    check(audit(A).length === auditA1 + 1 && audit(B).length === auditB1, 'visit 1: one audit row for A (back to due), none for B');
    const s1 = sql(`SELECT status, signed_by FROM encounters WHERE encounter_id = ${lit(enc1)}`)[0];
    check(s1.status === 'signed' && s1.signed_by === providerId, 'visit 1: encounter signed by the provider');
    const n1 = sql(`SELECT content FROM notes WHERE encounter_id = ${lit(enc1)} AND kind = 'signed'`);
    check(n1.length === 1 && same(n1[0].content.recalls_fulfilled, []), 'visit 1: signed note records no fulfilled recall');

    // ---------- visit 2: booked from recall B; signed as suggested ----------
    const enc2 = await bookAndCheckIn(desk, B);
    const beforeA2 = recallRow(A);
    const auditA2 = audit(A).length, auditB2 = audit(B).length;
    await openVisit(enc2);
    const a2 = await boxFor(A), b2 = await boxFor(B);
    check(await b2.isChecked(), 'visit 2: recall B (booked for this visit) is pre-ticked');
    check(!(await a2.isChecked()), 'visit 2: recall A (booked for visit 1) is not ticked');
    await sign();
    check(signBodies.length === 2 && same(signBodies[1].fulfilled_recalls, [B]), 'visit 2: sign request sent fulfilled_recalls = [B]');
    const doneB = recallRow(B);
    check(doneB.status === 'done' && doneB.fulfilled_by_encounter === enc2 && doneB.done_by === providerId && doneB.done_at,
      'visit 2: B done, fulfilled by visit 2, by the provider, with a time');
    check(['patient_id', 'due_on', 'reason', 'clinic_id', 'created_at'].every((k) => same(doneB[k], beforeB0[k])),
      'visit 2: B keeps its history (patient, due date, reason, created)');
    check(same(recallRow(A), beforeA2), 'visit 2: A unchanged in PostgreSQL');
    check(audit(A).length === auditA2, 'visit 2: no audit row written for A');
    const updB = audit(B).slice(auditB2);
    check(updB.length === 1 && updB[0].action === 'UPDATE' && updB[0].user_id === providerId,
      "visit 2: audit has exactly one new row for B: its completion (UPDATE) under the provider");
    const s2 = sql(`SELECT status, signed_by FROM encounters WHERE encounter_id = ${lit(enc2)}`)[0];
    check(s2.status === 'signed' && s2.signed_by === providerId, 'visit 2: encounter signed by the provider');
    const n2 = sql(`SELECT content FROM notes WHERE encounter_id = ${lit(enc2)} AND kind = 'signed'`);
    check(n2.length === 1 && same(n2[0].content.recalls_fulfilled, [B]), 'visit 2: signed note records B');
    for (const e of [enc1, enc2]) {   // each visit has exactly one SIGN event, under the provider
      const rows = sql(`SELECT user_id, detail FROM audit_logs WHERE table_name = 'encounters' AND action = 'SIGN' AND record_id = ${lit(e)}`);
      check(rows.length === 1 && rows[0].user_id === providerId, `audit: one SIGN event for visit ${e.slice(0, 8)}, by the provider`);
    }
    check(!sql(`SELECT 1 FROM audit_logs WHERE action = 'FAILED' AND record_id IN (${lit(enc1)}, ${lit(enc2)})`).length, 'audit: no failed request on either visit');
    check(errs.length === 0, 'no page errors: ' + errs.join(' | '));
    console.log('PASS recalls_real');
  } catch (e) {
    await page.screenshot({ path: `${SHOTS}/failure.png`, fullPage: true }).catch(() => {});
    throw e;
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
