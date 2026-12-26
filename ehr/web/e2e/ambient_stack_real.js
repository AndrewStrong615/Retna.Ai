// One synthetic conversation through EVERYTHING real except the ears: the production screen, its Whisper transcriber code (only the
// model itself is replaced by a Worker that "hears" what the test says), the HTTP adapter, FastAPI's /ambient/v1, the engine's
// rule extractor (simulated, NOT AI), Postgres, review, save, reload and signature.
// Checks: words keep the speaker they were said under when the label changes without a pause; a dictated order, prescription and
// return visit reach the draft; what the draft lost blocks signing until it is added or left out; edits survive a reload; the
// signed note, order task and recall are in the database; a failed "make draft" never replaces edits made since.
// Build:  AMBIENT_ENABLED=1 AMBIENT_SNAPSHOT_KEY=<32+ characters> NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 NEXT_PUBLIC_AMBIENT=1 \
//   E2E_REBUILD=1 E2E_SCRIPTS=ambient_stack_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const fs = require('fs');
const { freshCode } = require('./totp');
const { pressSign } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234';
fs.mkdirSync(SHOTS, { recursive: true });
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const secrets = {}, users = {};
function own(seeded) {
  if (!users[seeded]) {
    const email = `amb-stack-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: token.startsWith('Bearer') ? token : 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text();
  if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}
const sql = (q) => execFileSync('psql', [OWNER, '-At', '-c', q]).toString().trim();
const FAKE_EARS = () => {
  window.__say = '';
  window.Worker = class {
    constructor() { this.onmessage = null; setTimeout(() => this.onmessage?.({ data: { type: 'ready' } }), 5); }
    postMessage(m) { if (!m.audio) return; const text = window.__say; setTimeout(() => this.onmessage?.({ data: { type: 'text', id: m.id, text } }), 20); }
    terminate() {}
  };
};

(async () => {
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] });
  let page;
  try {
    const [prov, desk, tech] = [await apiLogin('provider@demo.example'), await apiLogin('frontdesk@demo.example'), await apiLogin('technician@demo.example')];
    const visit = async () => {
      const P = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Hal', last_name: 'Stack' + crypto.randomBytes(3).toString('hex'), dob: '1951-05-06' } });
      const id = (await api('/encounters', { token: prov, body: { patient_id: P.patient_id, chief_complaint: 'blurry vision left eye' } })).encounter_id;
      await api(`/encounters/${id}/findings`, { method: 'PUT', token: tech, body: { va_sc_od: '20/30', va_sc_os: '20/40', iop_od: 15, iop_os: 16 } });
      await api(`/encounters/${id}/intake-done`, { method: 'POST', token: tech });
      return id;
    };
    const email = own('provider@demo.example');
    const ctx = await browser.newContext({ viewport: { width: 1568, height: 1003 }, permissions: ['microphone'] });
    await ctx.addInitScript(FAKE_EARS);
    page = await ctx.newPage(); let onDialog = (d) => d.accept(); page.on('dialog', (d) => onDialog(d));
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));

    const record = async (id, lines) => {
      await page.goto(`${WEB}/visit?id=${id}`); await page.waitForSelector('[data-testid=amb-start]');
      await page.click('[data-testid=amb-start]'); await page.waitForSelector('[data-testid=amb-stop]');
      for (const [who, text] of lines) {     // the label changes while the microphone stays open: no pause between speakers
        await page.click(`[data-testid=amb-speaker] button:has-text("${who}")`);
        await page.evaluate((t) => { window.__say = t; }, text);
        await page.waitForTimeout(1300);
      }
    };
    const open = () => page.locator('[data-testid=review-item][data-open=true]');
    const waitOpen = async (n) => { await page.waitForFunction((k) => document.querySelectorAll('[data-testid=review-item][data-open=true]').length === k, n, { timeout: 15000 }); };

    // ---- 1. conversation -> draft
    const E = await visit();
    await record(E, [
      ['Patient', 'I had an injection in my left eye last month. My left eye is blurry again.'],
      ['Me', 'The macula shows edema in the left eye. Lens clear OU. Assessment: exudative macular degeneration left eye.'],
      ['Patient', 'Should I start ofloxacin twice a day like my wife?'],
      ['Me', 'Plan: OCT macula left eye today. Continue Preservision twice a day. Continue Zyxadrine drops twice a day in both eyes. Follow up in 4 weeks.'],
    ]);
    await page.click('[data-testid=amb-stop]');
    await page.waitForSelector('[data-testid=review-item]', { timeout: 20000 });
    const [spoken, draft] = [sql(`SELECT transcript FROM notes WHERE encounter_id='${E}' AND kind='ai_draft'`), JSON.parse(sql(`SELECT content - 'ambient' FROM notes WHERE encounter_id='${E}' AND kind='ai_draft'`))];
    check(/^Patient: I had an injection.*\nPhysician: The macula.*\nPatient: Should I.*\nPhysician: Plan/.test(spoken), 'every sentence is stored under the person who said it');
    check(/edema/.test(draft.findings.macula_os) && !/OCT/.test(JSON.stringify(draft.findings.macula_os)), 'the macula holds the finding, not the plan');
    check(draft.orders.some((o) => /OCT/.test(o.title) && o.eye === 'OS'), 'the dictated scan is an order for the left eye');
    check(draft.medications.length === 1 && !JSON.stringify(draft.medications).includes('ofloxacin'), "the known prescription is drafted; the patient's question is not");
    check(/4 weeks/.test(draft.follow_up), 'the return visit is drafted');

    // ---- 2. what the draft lost is shown and blocks signing
    await waitOpen(1);
    check(/Zyxadrine/.test(await open().innerText()), 'the prescription the draft lost is shown with its words');
    check(await page.locator('[data-testid=review-sign]').isDisabled(), 'and the note cannot be signed');
    await page.screenshot({ path: SHOTS + '/ambient-stack-omission.png', fullPage: true });
    await page.click('[data-testid=add-dictated]');
    await page.waitForFunction(() => /Zyxadrine/.test(document.querySelector('#f-plan_text').value));
    await waitOpen(0);
    check(true, 'one click adds the words to the plan and clears it');

    // ---- 3. reload keeps the edit; sign
    await page.waitForTimeout(800); await page.reload(); await page.waitForSelector('#f-plan_text');
    await page.waitForFunction(() => /Zyxadrine/.test(document.querySelector('#f-plan_text').value));
    check(true, 'the edit survives a reload');
    await page.waitForSelector('[data-testid=review-sign]:not([disabled])', { timeout: 15000 });
    await page.click('[data-testid=review-sign]'); await pressSign(page);
    await page.waitForSelector('[data-testid=signed-note]', { timeout: 15000 });
    check(['signed', 'billed'].includes(sql(`SELECT status FROM encounters WHERE encounter_id='${E}'`)), 'the visit is signed');
    check(/Zyxadrine/.test(sql(`SELECT content->'findings'->>'plan_text' FROM notes WHERE encounter_id='${E}' AND kind='signed'`)), 'the signed note holds the added words');
    check(+sql(`SELECT count(*) FROM tasks WHERE encounter_id='${E}' AND title ILIKE '%OCT%'`) === 1, 'the scan is one task');
    check(+sql(`SELECT count(*) FROM recalls WHERE patient_id=(SELECT patient_id FROM encounters WHERE encounter_id='${E}')`) === 1, 'the return visit is one recall');
    check(+sql(`SELECT count(*) FROM billing_claims WHERE encounter_id='${E}'`) === 1, 'one claim');

    // ---- 3b. a lost prescription: the button says what it files, and it reaches the chart and the staff
    const G = await visit();
    await api(`/encounters/${G}/process`, { token: prov, body: { transcript: 'Lens clear OU. Assessment: dry eye syndrome OU. Start timolol twice a day in the left eye. Follow up in 6 months.' } });
    await page.goto(`${WEB}/visit?id=${G}`);
    await waitOpen(1);
    await page.waitForSelector('[data-testid=add-dictated]:not([disabled])', { timeout: 15000 });     // enabled = the server has read the line
    const offers = page.locator('[data-testid=add-dictated]');
    check(JSON.stringify(await offers.allInnerTexts()) === JSON.stringify(['Prescribe timolol, left eye: twice a day', 'Add to plan text only']), 'one button names the drug, the eye and the whole line, the other files only words');
    await offers.first().click(); await waitOpen(0);
    await page.waitForSelector('[data-testid=review-sign]:not([disabled])', { timeout: 15000 });
    await page.click('[data-testid=review-sign]'); await pressSign(page);
    await page.waitForSelector('[data-testid=signed-note]', { timeout: 15000 });
    check(sql(`SELECT name || ' ' || eye || ' ' || sig FROM medications WHERE encounter_id='${G}'`) === 'timolol OS twice a day', 'the chart holds the prescription exactly as the button said it');
    check(+sql(`SELECT count(*) FROM tasks WHERE encounter_id='${G}' AND kind='rx' AND title ILIKE '%timolol%'`) === 1, 'someone has the task to send it');

    // ---- 4. a retry after a failed "make draft" never replaces edits made since
    const F = await visit();
    await api(`/encounters/${F}/process`, { token: prov, body: { transcript: 'Lens clear OU. Assessment: glaucoma suspect. Follow up in 6 months.' } });
    const versions = () => +sql(`SELECT count(*) FROM notes WHERE encounter_id='${F}' AND kind='ai_draft'`);
    let asked = 0;
    await page.route('**/api/ambient/v1/sessions/*/finalize', (r) => { asked++; return r.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"synthetic failure"}' }); });
    await record(F, [['Me', 'Cornea clear OU. Assessment: dry eye. Follow up in 3 months.']]);
    await page.click('[data-testid=amb-stop]'); await page.waitForSelector('[data-testid=amb-retry]', { timeout: 20000 });
    check(asked === 1 && versions() === 1, 'the new draft failed once; the earlier draft is still there');
    await page.unroute('**/api/ambient/v1/sessions/*/finalize');
    await page.fill('#f-assessment_text', 'Typed after the failure'); await page.waitForTimeout(300);
    await page.click('[data-testid=amb-retry]');
    await page.waitForSelector('[data-testid=amb-confirm-replace]', { timeout: 5000 });
    check(versions() === 1 && await page.inputValue('#f-assessment_text') === 'Typed after the failure', 'the retry asks first; the typed words are untouched');

    // ---- 5. words typed beside a conversation: not in the note made from it, so they stay and are asked about; an erased conversation never comes back through the box
    const H = await visit(), extra = 'Start brimonidine twice a day in the right eye.';
    await page.goto(`${WEB}/visit?id=${H}`); await page.click('[data-testid=amb-dictate]'); await page.fill('#tx', extra); await page.click('[data-testid=amb-back]');
    await page.click('[data-testid=amb-start]'); await page.waitForSelector('[data-testid=amb-stop]');
    await page.click('[data-testid=amb-speaker] button:has-text("Me")'); await page.evaluate(() => { window.__say = 'Cornea clear OU. Assessment: dry eye. Follow up in 3 months.'; }); await page.waitForTimeout(1300);
    const answer = new Promise((ok) => { onDialog = (d) => { ok(d.type() + ': ' + d.message()); void d.dismiss(); }; });
    await page.locator('a:visible', { hasText: /^Today$/ }).last().click();
    check(/conversation is being recorded/.test(await answer) && page.url().includes(H) && await page.locator('[data-testid=amb-stop]').count() === 1, 'leaving during a recording asks, and a no keeps it running');
    onDialog = (d) => d.accept();
    await page.click('[data-testid=amb-stop]');
    const item = page.locator('[data-testid=requirement][data-fix=dictation]'); await item.waitFor({ timeout: 20000 });
    check(/brimonidine/.test(await item.innerText()) && !/dry eye/.test(await item.innerText()) && await page.locator('[data-testid=review-sign]').isDisabled(), 'words typed beside the conversation are shown as not in the note, and hold the signature');
    await page.click('[data-testid=amb-dictate]');
    check(/dry eye[^]*brimonidine/.test(await page.inputValue('#tx')), 'the box holds the conversation and, after it, those words');
    await page.click('[data-testid=amb-back]'); await page.click('[data-testid=amb-discard]'); await page.click('[data-testid=amb-end-confirm]');
    await page.waitForSelector('[data-testid=amb-ended]'); await page.click('[data-testid=amb-dictate]');
    await page.waitForFunction((t) => document.querySelector('#tx').value === t, extra, { timeout: 8000 });
    check(!/dry eye/.test(await item.innerText()), 'the recording discarded: its words leave the page, only the typed ones stay');

    // ---- 6. a running microphone keeps its Stop button; a conversation that replaces a dictated note keeps the dictated words; the session ends: the chart goes
    const K = await visit();
    await page.goto(`${WEB}/visit?id=${K}`); await page.click('[data-testid=amb-dictate]'); await page.click('[data-testid=dict-toggle]');
    await page.waitForFunction(() => /^Stop/.test(document.querySelector('[data-testid=dict-toggle]').textContent));
    check(await page.locator('[data-testid=amb-back]').isDisabled(), 'while dictating the page does not change to conversation mode, which has no Stop for this microphone');
    await page.click('[data-testid=dict-toggle]'); await page.waitForSelector('[data-testid=amb-back]:not([disabled])');
    await page.fill('#tx', 'Lens clear OU. Assessment: dry eye syndrome OU. Plan: start timolol twice a day in the left eye.'); await page.click('[data-testid=structure]'); await page.waitForSelector('[data-testid=note]');
    await page.waitForTimeout(1500); await page.click('[data-testid=amb-back]'); await page.click('[data-testid=amb-start]'); await page.waitForSelector('[data-testid=amb-stop]');
    await page.click('[data-testid=amb-speaker] button:has-text("Me")'); await page.evaluate(() => { window.__say = 'Cornea clear OU. Assessment: dry eye. Follow up in 3 months.'; }); await page.waitForTimeout(1300);
    await page.click('[data-testid=amb-stop]'); await page.waitForSelector('[data-testid=amb-drafted]', { timeout: 20000 });
    await item.waitFor(); check(/timolol/.test(await item.innerText()) && await page.locator('[data-testid=review-sign]').isDisabled(), 'the dictated note was replaced by one from a conversation: its words are asked about, not gone');
    // the conversation's words never go into a note made by /process: the server could not erase that one
    check(!await page.locator('[data-testid=more-again]').count() && /write into it/.test(await item.innerText()), 'a note from a conversation is not made again from the box: the words are written in by hand');
    await page.click('[data-testid=amb-dictate]'); await page.waitForSelector('[data-testid=from-recording]'); await page.focus('#tx');
    check(!await page.locator('[data-testid=structure]').count(), 'nor from the dictation panel'); check(!await page.locator('#tx').isEditable(), 'what was said in the conversation is not edited there either: corrections belong in the note'); await page.click('[data-testid=amb-back]');
    await page.waitForTimeout(1000); await page.goto(`${WEB}/visit?id=${K}&view=classic`); const again = page.locator('button.big:has-text("structure")'); await again.waitFor(); await page.waitForSelector('text=Draft note');
    check(await again.isDisabled(), 'nor on the old visit screen');
    await page.goto(`${WEB}/visit?id=${K}`); await page.waitForSelector('[data-testid=amb-withdraw]');
    await page.click('[data-testid=amb-withdraw]'); await page.click('[data-testid=amb-end-confirm]'); await page.waitForSelector('[data-testid=amb-ended]'); await page.waitForTimeout(1500);
    check(sql(`SELECT count(*) FROM notes WHERE encounter_id = '${K}' AND kind = 'ai_draft' AND (transcript ~ 'Cornea' OR content::text ~* 'cornea clear')`) === '0', 'consent withdrawn: no draft on the server holds the conversation');
    await page.click('[data-testid=amb-dictate]'); await page.waitForSelector('#tx:not([readonly])');      // "Make the note again" comes with the cursor in the words
    await page.fill('#tx', 'Lens clear OU. Assessment: cataract OU.'); await page.click('[data-testid=structure]'); await page.waitForSelector('[data-testid=from-recording]', { state: 'detached' });
    check(await page.locator('[data-testid=structure]').isEnabled(), 'and a note can be made by dictation again');

    // the answer to "make draft" is lost: the note loaded afterwards replaces the dictated one, whose words are asked about too
    const N = await visit();
    await page.goto(`${WEB}/visit?id=${N}`); await page.click('[data-testid=amb-dictate]');
    await page.fill('#tx', 'Lens clear OU. Assessment: dry eye syndrome OU. Plan: start timolol twice a day in the left eye.'); await page.click('[data-testid=structure]'); await page.waitForSelector('[data-testid=note]');
    await page.waitForTimeout(1500); await page.click('[data-testid=amb-back]'); await page.click('[data-testid=amb-start]'); await page.waitForSelector('[data-testid=amb-stop]');
    await page.click('[data-testid=amb-speaker] button:has-text("Me")'); await page.evaluate(() => { window.__say = 'Cornea clear OU. Assessment: dry eye. Follow up in 3 months.'; }); await page.waitForTimeout(1300);
    await page.route('**/finalize', async (r) => { await r.fetch(); await r.abort(); }); await page.click('[data-testid=amb-stop]'); await page.waitForSelector('[data-testid=amb-retry]', { timeout: 20000 }); await page.unroute('**/finalize');
    await page.click('[data-testid=amb-retry]'); await page.waitForSelector('[data-testid=amb-retry]:has-text("Load saved version")'); await page.click('[data-testid=amb-retry]');
    await item.waitFor(); check(/timolol/.test(await item.innerText()) && !/Cornea/.test(await item.innerText()), 'the lost answer: the dictated words are asked about after loading');
    // the recording is past its time (the worker closed it) and the visit is recorded again: the first conversation is not taken for the physician's own words
    sql(`UPDATE ambient_sessions SET state = 'closed', snapshot = NULL, end_reason = 'expired', ended_at = now(), row_version = row_version + 1 WHERE encounter_id = '${N}'`);
    await page.goto(`${WEB}/visit?id=${N}`); await page.waitForSelector('[data-testid=amb-start]'); await page.waitForSelector('[data-testid=note]'); await page.click('[data-testid=amb-start]'); await page.waitForSelector('[data-testid=amb-stop]');
    await page.click('[data-testid=amb-speaker] button:has-text("Me")'); await page.evaluate(() => { window.__say = 'Macula flat OU. Assessment: cataract.'; }); await page.waitForTimeout(1300);
    await page.click('[data-testid=amb-stop]'); await page.waitForSelector('[data-testid=amb-drafted]', { timeout: 20000 }); await page.waitForTimeout(1500);
    check(!await item.count(), 'recorded again: the words of the first recording are not asked about');
    await page.click('[data-testid=amb-discard]'); await page.click('[data-testid=amb-end-confirm]'); await page.waitForSelector('[data-testid=amb-ended]'); await page.waitForTimeout(1500); await page.click('[data-testid=amb-dictate]');
    check(!/Cornea|Macula/.test(await page.inputValue('#tx')), 'and once that one is discarded no conversation is left in the box');
    const L = await visit();
    await page.goto(`${WEB}/visit?id=${L}`); await page.click('[data-testid=amb-start]'); await page.waitForSelector('[data-testid=amb-stop]');
    await api('/auth/logout-all', { method: 'POST', token: prov }); await page.waitForURL('**/?ended=1**', { timeout: 9000 });
    check(!/Stack/.test(await page.innerText('body')), 'the session ended during a recording: the chart leaves the screen at once');
  } catch (x) {
    if (page) await page.screenshot({ path: SHOTS + '/ambient-stack-failed.png', fullPage: true }).catch(() => {});
    throw x;
  } finally { await browser.close(); }
  console.log(`${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
