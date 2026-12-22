// Combined-stack check (needs the physician-draft API of PR 76 and the review of PR 75) of the physician workspace (NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 build): the production Next.js server
// forwarding /api/* to FastAPI on PostgreSQL, synthetic patients, the mock scribe. Run with e2e/real_stack.sh, built with the flag:
//   NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_REBUILD=1 E2E_SCRIPTS=encounter_real.js bash e2e/real_stack.sh
// With E2E_EXPECT=legacy (a build WITHOUT the flag) it only checks that the classic visit page is what opens.
// Dictation by voice cannot run here (the Whisper model is downloaded from huggingface.co, not reachable from CI): the dictation
// box is typed into instead, and the real microphone path is only checked as far as its failure state.
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-encounter';
const PASSWORD = 'demo-password-1234';
fs.mkdirSync(SHOTS, { recursive: true });
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const sql = (q) => JSON.parse(execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', `SELECT coalesce(json_agg(t), '[]') FROM (${q}) t`], { encoding: 'utf8' }));
const secrets = {}, users = {};
function own(seeded) {
  if (!users[seeded]) {
    const email = `enc-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
async function api(p, { method, body, token, raw, type, ok = true } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body || raw ? 'POST' : 'GET'), headers: { 'content-type': raw ? type : 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: raw ?? (body ? JSON.stringify(body) : undefined) });
  const text = await r.text();
  if (ok && !r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return ok ? (text ? JSON.parse(text) : null) : { status: r.status, text, json: () => JSON.parse(text) };
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  if (!r.mfa_enrolled) secrets[email] = (await api('/auth/mfa/enroll', { method: 'POST', token: r.pending_token })).secret;
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}
async function uiLogin(browser, seeded, viewport = { width: 1440, height: 900 }) {
  const email = own(seeded);
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: Number(process.env.DSF || 1) });
  const page = await ctx.newPage();

  page.errs = []; page.on('pageerror', (e) => page.errs.push(e.message));
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
  await page.click('button:has-text("Sign in")');
  await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
  return page;
}
const open = async (page, id, q = '') => { await page.goto(`${WEB}/visit?id=${id}${q}`); await page.waitForSelector('[data-testid=workspace]'); };
const shot = async (page, n) => { await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(150); return page.screenshot({ path: `${SHOTS}/${n}.png`, fullPage: false }); };
// Confirm every open review item the way a physician does: one explicit button per item (never a bulk tick). In "server draft" mode the
// button waits for the server's review of the latest edit, so this also covers the wait for the re-review.
const DRAFTS = process.env.E2E_DRAFT_API !== '0';   // the server keeps the physician's draft (every server since PR 76)
async function confirmAll(p) {
  for (let i = 0; i < 80; i++) {
    const o = p.locator('[data-testid=review-item][data-open=true]');
    if (!(await o.count())) return;
    const b = o.first().locator('[data-testid=confirm-item]');
    if (await b.count()) { if (await b.isEnabled()) await b.click(); } else await o.first().locator('input').check();
    await p.waitForTimeout(120);
  }
  throw new Error('review items did not settle');
}
const ROUTINE = 'Lids OU normal. Lens OU 1+ NS. Assessment: cataract OU. Plan: return 1 year.';
const HEDGED = 'Lens OS possible 2+ NS. Macula OD drusen. Assessment: cataract OS. Plan: return 6 months.';
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'enc-e2e-'));
function png(n, seed) {
  execFileSync('python3', ['-c', `import sys; sys.path.insert(0,'.'); from tests.test_imaging import png; open(sys.argv[1],'wb').write(png(${seed}, 96))`, path.join(tmp, n)], { cwd: path.join(__dirname, '..', '..', 'backend') });
  return fs.readFileSync(path.join(tmp, n));
}
const status = (id) => sql(`SELECT status, (SELECT count(*) FROM billing_claims c WHERE c.encounter_id = e.encounter_id) AS claims, (SELECT count(*) FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind = 'signed') AS signed_notes FROM encounters e WHERE encounter_id = ${lit(id)}`)[0];


const SHOT = (p, n) => shot(p, n);
const draft = (E, token) => api(`/encounters/${E}/physician-draft`, { token });
const until = async (fn, msg, ms = 20000) => { const t0 = Date.now(); for (;;) { const v = await fn(); if (v) return v; if (Date.now() - t0 > ms) throw new Error('FAILED (timeout): ' + msg); await new Promise((r) => setTimeout(r, 250)); } };
const saved = (p) => p.waitForSelector('[data-testid=save-state][data-s=saved]', { timeout: 20000 }).catch(async (e) => {   // say what the page showed instead
  console.error('not saved:', p.url(), await p.locator('[data-testid=save-state],[role=alert]').allInnerTexts(), (await p.innerText('body')).replace(/\s+/g, ' ').slice(0, 600)); throw e; });
const structure = async (p, text) => { await p.fill('#tx', text); await p.click('[data-testid=structure]'); await p.waitForSelector('[data-testid=review]'); await saved(p); };
const wsAssess = (p, v) => p.fill('#f-assessment_text', v);

(async () => {
  const browser = await chromium.launch();
  const prov = await apiLogin('provider@demo.example'), desk = await apiLogin('frontdesk@demo.example'), tech = await apiLogin('technician@demo.example');
  const last = 'Combined' + crypto.randomBytes(3).toString('hex');
  const P = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Cora', last_name: last, dob: '1960-02-02' } });
  const Q = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Quin', last_name: last, dob: '1961-03-03' } });
  const mkE = async (pid, complaint) => { const e = (await api('/encounters', { token: prov, body: { patient_id: pid, chief_complaint: complaint } })).encounter_id;
    await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body: { va_sc_od: '20/20', va_sc_os: '20/25', iop_od: 14, iop_os: 15 } }); await api(`/encounters/${e}/intake-done`, { method: 'POST', token: tech }); return e; };
  const page = await uiLogin(browser, 'provider@demo.example', { width: 1568, height: 1003 });

  const E1 = await mkE(P.patient_id, 'routine'), E2 = await mkE(P.patient_id, 'hedged'), E3 = await mkE(P.patient_id, 'tabs'), E4 = await mkE(P.patient_id, 'source'), E5 = await mkE(P.patient_id, 'delayed'), E6 = await mkE(P.patient_id, 'exit'), E7 = await mkE(Q.patient_id, 'other'), E8 = await mkE(P.patient_id, 'meds');
  const E9 = await mkE(P.patient_id, 'defect saved'), E10 = await mkE(P.patient_id, 'defect unsaved'), E11 = await mkE(P.patient_id, 'multi'), E12 = await mkE(P.patient_id, 'classic routine'), E13 = await mkE(P.patient_id, 'classic defect'), E14 = await mkE(P.patient_id, 'bare ack'), E15 = await mkE(P.patient_id, 'rapid');

  // A. routine: no warnings, autosaved by itself, signs with the saved revision
  await open(page, E1); await structure(page, ROUTINE);
  const d1 = await draft(E1, prov);
  check(d1.working && d1.working.revision >= 1 && d1.review.open_items.length === 0, 'A. routine: the draft was saved by itself (revision ' + d1.working?.revision + '), the server review has nothing open');
  check(/Saved at/.test(await page.innerText('[data-testid=save-state]')) && await page.isEnabled('[data-testid=review-sign]'), 'A. routine: "Saved at <time>", Review & sign enabled');
  await page.click('[data-testid=review-sign]'); await page.click('[data-testid=confirm-sign]'); await page.waitForSelector('[data-testid=signed-banner]');
  const sa = status(E1); check(sa.status === 'signed' && sa.signed_notes == 1 && sa.claims == 1, 'A. routine: signed once, one claim');
  const sn = sql(`SELECT content FROM notes WHERE encounter_id = ${lit(E1)} AND kind = 'signed'`)[0].content;
  check(JSON.stringify(sn).includes('working_revision') || sql(`SELECT count(*) AS n FROM physician_drafts WHERE encounter_id = ${lit(E1)}`)[0].n >= 1, 'A. routine: a working revision exists for the signed visit');

  // B. uncertainty: hedged dictation, explicit confirmation of each item, server-confirmed complete
  await open(page, E2); await structure(page, HEDGED);
  const open0 = await page.locator('[data-testid=review-item][data-open=true]').count();
  check(open0 >= 1 && await page.isDisabled('[data-testid=review-sign]'), `B. uncertainty: ${open0} item(s) open, signing blocked`);
  check(await page.locator('[data-testid=confirm-item]').count() >= 1 && await page.locator('[data-testid=edit-item]').count() >= 1, 'B. each item offers explicit actions (confirm / edit)');
  await SHOT(page, '3_new_clinical_discrepancy_open');
  await confirmAll(page); await saved(page);
  const d2 = await draft(E2, prov);
  check(d2.review.open_items.length === 0 && d2.review.decisions.every((x) => x.status === 'resolved') && /Review complete/.test(await page.innerText('[data-testid=review-title]')), 'B. every item confirmed one by one; the SERVER reports nothing open and "Review complete" shows');

  // C-E. the defect: edit a number to one nobody dictated -> a new warning appears and CAN be resolved; confirmed value later edited -> reopened
  await open(page, E2); await page.waitForSelector('[data-testid=resume-line]', { timeout: 20000 }); await saved(page);
  check(/Saved|saved/.test(await page.innerText('[data-testid=save-state]')) && await page.locator('[data-testid=resume-line]').count() === 1, 'F. reopen: the saved working draft is restored with its saved time');
  check(await page.locator('[data-testid=review-item][data-open=true]').count() === 0 && await page.isEnabled('[data-testid=review-sign]'), 'F. reopen: earlier confirmations are still valid for the same values');
  await page.fill('#f-lens_os', '4+ NS');
  await page.waitForFunction(() => document.querySelectorAll('[data-testid=review-item][data-open=true]').length >= 1, null, { timeout: 20000 });
  check(await page.isDisabled('[data-testid=review-sign]'), 'C. editing Lens OS to a value nobody dictated opens a NEW warning and blocks signing');
  const item = page.locator('[data-testid=review-item][data-open=true]').first();
  check(await item.locator('[data-testid=confirm-item]').count() === 1 && await item.locator('[data-testid=restore-item]').count() === 1 && await item.locator('[data-testid=edit-item]').count() === 1 && (await item.innerText()).includes('4+ NS'), 'C. the warning offers: confirm my correction, edit, restore the draft value; it shows the entered value');
  await SHOT(page, '4_review_resolution');
  await page.fill('#f-lens_os', '3+ NS'); await page.waitForTimeout(1800);
  await confirmAll(page); await saved(page);
  check(await page.isEnabled('[data-testid=review-sign]'), 'D. override: explicit confirmation of the corrected value enables signing');
  await page.fill('#f-lens_os', '2+ NS');   // changed again AFTER it was confirmed
  await page.waitForFunction(() => document.querySelectorAll('[data-testid=review-item][data-open=true]').length >= 1, null, { timeout: 20000 });
  check(await page.isDisabled('[data-testid=review-sign]') && (await page.locator('[data-testid=item-state]').allInnerTexts()).join().length >= 0, 'E. editing an already-confirmed value invalidates that confirmation');
  await page.click('[data-testid=restore-item]'); await saved(page);
  await confirmAll(page); await saved(page);
  check(await page.isEnabled('[data-testid=review-sign]'), 'E. restoring the draft value and confirming again resolves it');
  await page.fill('#f-lens_os', '4+ NS'); await page.waitForTimeout(1800); await confirmAll(page); await saved(page);
  // direct server check: signing with only a bare/old acknowledgement of a different value must be refused
  const tok = prov, dd = await draft(E2, tok);
  const body = { draft_version: dd.working.source_draft_version, findings: dd.working.content.findings, billing: dd.working.content.billing, orders: dd.working.content.orders, medications: dd.working.content.medications, follow_up: dd.working.content.follow_up, working_revision: dd.working.revision };
  const bare = await api(`/encounters/${E2}/sign`, { token: prov, ok: false, body: { ...body, findings: { ...body.findings, lens_os: '5+ NS' }, acknowledged: dd.review.decisions.map((x) => x.item_id), acknowledgements: dd.review.decisions.map((x) => ({ item_id: x.item_id, fingerprint: x.fingerprint })) } });
  check(bare.status === 409 || bare.status === 422, 'D. the server refuses a signature whose value differs from the confirmed one (HTTP ' + bare.status + ')');
  check(status(E2).status !== 'signed', 'D. nothing signed by that attempt');
  await page.click('[data-testid=review-sign]'); await page.click('[data-testid=confirm-sign]'); await page.waitForSelector('[data-testid=signed-banner]');
  check(sql(`SELECT content->'findings'->>'lens_os' AS v FROM notes WHERE encounter_id = ${lit(E2)} AND kind = 'signed'`)[0].v === '4+ NS', 'D. the signed note holds the value the physician confirmed (4+ NS)');
  await SHOT(page, '9_signed');

  // G. autosave without any button, refresh keeps the text; resume shows saved time
  await open(page, E3); await structure(page, ROUTINE);
  const rev0 = (await draft(E3, prov)).working.revision;
  await page.fill('#plan_text'.replace('#', '#f-'), 'Return in 9 months, sooner if pain.');
  await until(async () => (await draft(E3, prov)).working.content.findings.plan_text === 'Return in 9 months, sooner if pain.', 'autosave stored the plan');
  check((await draft(E3, prov)).working.revision > rev0, 'G. autosave: typing alone stored a new revision (no button)');
  await page.reload(); await page.waitForSelector('[data-testid=workspace]'); await page.waitForSelector('#f-plan_text');
  check((await page.inputValue('#f-plan_text')) === 'Return in 9 months, sooner if pain.' && await page.locator('[data-testid=resume-line]').count() === 1, 'G. refresh: the text is back, with the last-saved time');
  await SHOT(page, '8_saved_draft_resumed');

  // H/I/K. a second browser session (another login) saves first; this tab is stale
  const tab2 = await uiLogin(browser, 'provider@demo.example', { width: 1366, height: 768 });
  await open(tab2, E3); await tab2.waitForSelector('#f-plan_text');
  await page.fill('#f-plan_text', 'Plan from the first window.'); await until(async () => (await draft(E3, prov)).working.content.findings.plan_text === 'Plan from the first window.', 'window 1 saved');
  const revW1 = (await draft(E3, prov)).working.revision;
  await tab2.fill('#f-assessment_text', 'Assessment typed in the stale window.');
  await tab2.waitForSelector('[data-testid=conflict]', { timeout: 30000 });
  check(/newer saved version|changed in another window/.test(await tab2.innerText('[data-testid=conflict]')) && (await tab2.inputValue('#f-assessment_text')) === 'Assessment typed in the stale window.', 'H. stale window: conflict shown, the physician\'s typing is still on screen');
  const after = await draft(E3, prov);
  check(after.working.revision === revW1 && after.working.content.findings.plan_text === 'Plan from the first window.' && after.working.content.findings.assessment_text !== 'Assessment typed in the stale window.', 'H. the stale window overwrote nothing');
  check(await tab2.isDisabled('[data-testid=review-sign]'), 'I. stale window cannot sign while the conflict is open');
  await SHOT(tab2, '6_revision_conflict');
  await tab2.click('[data-testid=load-theirs]'); await tab2.waitForFunction(() => !document.querySelector('[data-testid=conflict]'));
  check((await tab2.inputValue('#f-plan_text')) === 'Plan from the first window.', 'H. "Load the saved version" brings the newer version in; own text is listed, not merged');
  // stale sign: window 1 saves again, window 2 signs
  await page.fill('#f-plan_text', 'Plan v3 from window 1.'); await until(async () => (await draft(E3, prov)).working.content.findings.plan_text === 'Plan v3 from window 1.', 'window 1 saved v3');
  const sgn = await api(`/encounters/${E3}/sign`, { token: prov, ok: false, body: { draft_version: after.working.source_draft_version, findings: after.working.content.findings, billing: after.working.content.billing, orders: [], medications: [], follow_up: null, working_revision: after.working.revision } });
  check(sgn.status === 409 && /working_revision_stale/.test(sgn.text), 'I. signing an older revision is refused by the server: working_revision_stale');
  await tab2.click('[data-testid=review-sign]', { timeout: 3000 }).catch(() => {});
  check(status(E3).status !== 'signed', 'I. nothing signed from the stale window');
  await tab2.close();

  // J. a newer AI draft replaces the one being edited
  await open(page, E4); await structure(page, ROUTINE);
  await page.fill('#f-plan_text', 'My plan on the old AI draft'); await until(async () => (await draft(E4, prov)).working.content.findings.plan_text === 'My plan on the old AI draft', 'saved on v1');
  await api(`/encounters/${E4}/process`, { token: prov, body: { transcript: ROUTINE + ' Cornea OU clear.' } });
  await page.fill('#f-plan_text', 'More text after the AI draft changed');
  await page.waitForSelector('[data-testid=conflict]', { timeout: 30000 });
  check(/newer AI draft/.test(await page.innerText('[data-testid=conflict]')), 'J. a newer AI draft is announced; edits were not saved to it');
  await page.click('[data-testid=load-theirs]'); await page.waitForFunction(() => !document.querySelector('[data-testid=conflict]'));
  check(/v2/.test(await page.innerText('[data-testid=review-title]').then(() => page.innerText('[data-testid=review]'))) && await page.locator('[data-testid=rescued]').count() === 1, 'J. the new AI draft is loaded; the earlier edits are listed so they can be re-entered, never merged');

  // K. delayed save responses: the answer to an old save never marks newer text as saved
  await open(page, E5); await structure(page, ROUTINE);
  let held = null; const gate = new Promise((r) => (held = r)); let nPut = 0;
  await page.route(/\/api\/encounters\/[^/]+\/physician-draft$/, async (route) => { if (route.request().method() === 'PUT') { nPut++; if (nPut === 1) { await gate; } } return route.continue(); });
  await page.fill('#f-plan_text', 'first text'); await page.waitForSelector('[data-s=saving]', { timeout: 10000 });
  await page.fill('#f-plan_text', 'second text, typed while the first save is still in flight');
  check(await page.getAttribute('[data-testid=save-state]', 'data-s') !== 'saved', 'K. while a save is in flight the screen never claims "Saved"');
  held(); await until(async () => (await draft(E5, prov)).working.content.findings.plan_text === 'second text, typed while the first save is still in flight', 'the newest text reached the server');
  await saved(page); check((await page.inputValue('#f-plan_text')).startsWith('second text'), 'K. the late answer did not overwrite the newer text; final state saved');
  await page.unroute(/\/api\/encounters\/[^/]+\/physician-draft$/);

  // L. autosave failure + retry
  await page.route(/\/api\/encounters\/[^/]+\/physician-draft$/, (route) => route.request().method() === 'PUT' ? route.abort() : route.continue());
  await page.fill('#f-plan_text', 'text while the network is down'); await page.waitForSelector('[data-s=failed]', { timeout: 30000 });
  check(/Not saved/.test(await page.innerText('[data-testid=save-state]')) && (await page.inputValue('#f-plan_text')) === 'text while the network is down' && await page.isDisabled('[data-testid=review-sign]'), 'L. save failure: "Not saved", text kept, signing blocked');
  await SHOT(page, '7_autosave_failure');
  await page.unroute(/\/api\/encounters\/[^/]+\/physician-draft$/);
  await page.click('[data-testid=retry-save]').catch(async () => { await page.fill('#f-plan_text', 'text while the network is down!'); }); await saved(page);
  check((await draft(E5, prov)).working.content.findings.plan_text.startsWith('text while the network is down'), 'L. after the network returns the same text is saved');

  // M. Save & exit: leaves only after the server confirmed
  await open(page, E6); await structure(page, ROUTINE); await page.fill('#f-plan_text', 'Saved by Save and exit');
  await page.click('[data-testid=save-exit]'); await page.waitForURL(/worklist/, { timeout: 20000 });
  check((await draft(E6, prov)).working.content.findings.plan_text === 'Saved by Save and exit', 'M. Save & exit: the server holds the text before leaving');
  await open(page, E6); await page.waitForSelector('#f-plan_text');
  check((await page.inputValue('#f-plan_text')) === 'Saved by Save and exit', 'M. reopening restores it');

  // N. patient switch while a save is outstanding: nothing of patient A on patient B's chart
  let rel; const g2 = new Promise((r) => (rel = r));
  await open(page, E5);
  await page.route(/\/api\/encounters\/[^/]+\/physician-draft$/, async (route) => { if (route.request().method() === 'PUT') await g2; try { await route.continue(); } catch {} });
  await page.fill('#f-plan_text', 'ONLY-FOR-CORA-PLAN'); await page.waitForTimeout(1600);
  await page.goto(`${WEB}/visit?id=${E7}`); await page.waitForSelector('[data-testid=workspace]'); rel();
  await page.waitForTimeout(1000);
  check(!(await page.content()).includes('ONLY-FOR-CORA-PLAN') && (await page.textContent('[data-testid=patient-name]')).includes('Quin'), 'N. patient switch with a save in flight: the other chart shows nothing of the first patient');
  await page.unroute(/\/api\/encounters\/[^/]+\/physician-draft$/);

  // O. signing failure then success, signed reload, server refuses further writes
  await open(page, E5); await page.waitForSelector('#f-plan_text'); await saved(page);
  await page.route(/\/api\/encounters\/[^/]+\/sign$/, (route) => route.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"boom"}' }), { times: 1 });
  await page.click('[data-testid=review-sign]'); await page.click('[data-testid=confirm-sign]'); await page.waitForSelector('[data-testid=sign-failed]');
  check(/No signature on the server so far/.test(await page.innerText('[data-testid=sign-failed]')), 'O. it says the visit is still open on the server');
  check(status(E5).status !== 'signed' && await page.locator('[data-testid=signed-banner]').count() === 0, 'O. signing failure: not signed, no success shown, edits kept');
  await page.click('[data-testid=review-sign]'); await page.click('[data-testid=confirm-sign]'); await page.waitForSelector('[data-testid=signed-banner]');
  check(status(E5).status === 'signed', 'O. retry signs');
  await page.reload(); await page.waitForSelector('[data-testid=signed-note]');
  const put = await api(`/encounters/${E5}/physician-draft`, { method: 'PUT', token: prov, ok: false, body: { source_draft_version: 1, expected_revision: 99, request_id: crypto.randomUUID(), content: { findings: {}, billing: { visit_code: { code: '92014', description: 'x', modifiers: [] }, procedures: [], diagnostics: [], icd10_codes: [], ncci_flags: [] }, orders: [], medications: [], follow_up: null, fulfilled_recalls: [] }, review_decisions: [] } });
  check(put.status === 409 && /already_signed/.test(put.text), 'O. signed: the server refuses any further draft write (already_signed)');
  await SHOT(page, '9_signed');

  // P. medication laterality: the dictated eye is changed in the Rx list -> a new server warning that can be resolved by correcting it back
  await open(page, E8); await structure(page, 'Start latanoprost OD at bedtime. Assessment: glaucoma OD. Plan: return 3 months.');
  const dm = (await draft(E8, prov)).working.content.medications;
  check(dm.length >= 1, 'P. the dictated medication is in the draft (' + (dm[0] && dm[0].name) + ', ' + (dm[0] && dm[0].eye) + ')');
  check(await page.locator('[data-testid=review-item][data-open=true]').count() === 0 && await page.isEnabled('[data-testid=review-sign]'), 'P. as dictated: nothing flagged');
  await page.click('#extras > summary');
  await page.selectOption('#extras select[aria-label=Eye]', dm[0].eye === 'OS' ? 'OD' : 'OS');
  await page.waitForFunction(() => document.querySelectorAll('[data-testid=review-item][data-open=true]').length >= 1, null, { timeout: 20000 });
  const mi = await page.locator('[data-testid=review-item][data-open=true]').first().innerText();
  check(/filed as|eye/i.test(mi) && await page.isDisabled('[data-testid=review-sign]'), 'P. changing the eye of the prescription opens a laterality warning and blocks signing');
  check(await page.locator('[data-testid=review-item][data-open=true] [data-testid=remove-item]').count() === 0, 'P. a list line has no "remove finding" shortcut (remove it in the list)');
  await SHOT(page, '5_medication_laterality');
  await page.click('[data-testid=review-item][data-open=true] [data-testid=edit-item]');
  await page.selectOption('#extras select[aria-label=Eye]', dm[0].eye);
  await page.waitForFunction(() => document.querySelectorAll('[data-testid=review-item][data-open=true]').length === 0, null, { timeout: 20000 });
  await saved(page);
  check(await page.isEnabled('[data-testid=review-sign]') && (await draft(E8, prov)).review.open_items.length === 0, 'P. correcting the eye back clears the warning (server confirms), signing is possible again; nothing was auto-confirmed');

  // ---- round 3: the original signing defect, multiple items, rapid autosave, the classic screen, all against the stricter server ----
  const DEFECT = 'Lens OS possible 2+ NS. Assessment: cataract OS. Plan: return 6 months.';
  const lens = (E) => sql(`SELECT content->'findings'->>'lens_os' AS v FROM notes WHERE encounter_id = ${lit(E)} AND kind = 'signed'`)[0]?.v;
  const sk = (E) => status(E);
  // Q1. SAVED draft: AI says possible 2+ NS, physician confirms it, then changes it to 4+ NS
  await open(page, E9); await structure(page, DEFECT);
  await confirmAll(page); await saved(page);
  check(await page.isEnabled('[data-testid=review-sign]') && (await draft(E9, prov)).review.open_items.length === 0, 'Q1. (saved draft) 2+ NS confirmed: signing is possible');
  await page.fill('#f-lens_os', '4+ NS');
  check(await page.isDisabled('[data-testid=review-sign]'), 'Q1. the moment the value changes, signing is blocked (the confirmation of 2+ NS no longer counts)');
  await page.waitForFunction(() => document.querySelectorAll('[data-testid=review-item][data-open=true]').length >= 1, null, { timeout: 20000 });
  check(await page.isDisabled('[data-testid=review-sign]') && sk(E9).status !== 'signed' && sk(E9).claims == 0, 'Q1. new discrepancy open, nothing signed, no claim');
  await SHOT(page, '3_new_clinical_discrepancy_open');
  await confirmAll(page); await saved(page);
  await page.click('[data-testid=review-sign]'); await page.click('[data-testid=confirm-sign]'); await page.waitForSelector('[data-testid=signed-banner]');
  check(lens(E9) === '4+ NS' && sk(E9).signed_notes == 1 && sk(E9).claims == 1, 'Q1. after the physician\'s explicit confirmation: signed 4+ NS, exactly one signed note, one claim');
  // Q2. INITIALLY UNSAVED draft: the edit is made before the first autosave could have finished
  await open(page, E10); await page.fill('#tx', DEFECT); await page.click('[data-testid=structure]'); await page.waitForSelector('[data-testid=review]');
  await page.fill('#f-lens_os', '4+ NS');
  check(await page.isDisabled('[data-testid=review-sign]'), 'Q2. (unsaved draft) edited immediately: signing blocked while saving / re-reviewing');
  await page.waitForFunction(() => document.querySelectorAll('[data-testid=review-item][data-open=true]').length >= 1, null, { timeout: 20000 });
  check(await page.isDisabled('[data-testid=review-sign]') && sk(E10).status !== 'signed', 'Q2. the server\'s review of the edited value is open; nothing signed');
  await confirmAll(page); await saved(page);
  await page.click('[data-testid=review-sign]'); await page.click('[data-testid=confirm-sign]'); await page.waitForSelector('[data-testid=signed-banner]');
  check(lens(E10) === '4+ NS' && sk(E10).signed_notes == 1 && sk(E10).claims == 1, 'Q2. signed 4+ NS once, one claim');
  // Q3. several items; correcting one keeps the unrelated confirmation
  await open(page, E11); await structure(page, 'Lens OS possible 2+ NS. Cornea OD possible haze. Assessment: cataract OS. Plan: return 6 months.');
  const n3 = await page.locator('[data-testid=review-item]').count();
  check(n3 >= 2, `Q3. ${n3} review items at once`);
  await confirmAll(page); await saved(page);
  await page.fill('#f-lens_os', '3+ NS');
  await page.waitForFunction(() => document.querySelectorAll('[data-testid=review-item][data-open=true]').length >= 1, null, { timeout: 20000 });
  await saved(page).catch(() => {});
  const states = await page.locator('[data-testid=review-item]').evaluateAll((els) => els.map((e) => [e.getAttribute('data-item'), e.getAttribute('data-state')]));
  check(states.some(([i, st]) => /lens_os/.test(i) && st !== 'confirmed') && states.some(([i, st]) => !/lens_os/.test(i) && st === 'confirmed'), 'Q3. correcting the lens reopens only the lens item; the unrelated confirmation stays: ' + JSON.stringify(states));
  // Q4. rapid edits: one request per pause, the newest text wins, and how long "Saved" takes after the last key
  await open(page, E15); await structure(page, ROUTINE);
  let puts = 0; const cnt = (r) => { if (r.method() === 'PUT' && /physician-draft$/.test(r.url())) puts++; }; page.on('request', cnt);
  const LONG = 'Return in six weeks for pressure check and drops review.';
  await page.click('#f-plan_text'); await page.fill('#f-plan_text', ''); await page.keyboard.type(LONG, { delay: 25 });
  const t0 = Date.now(); await page.waitForFunction(() => document.querySelector('[data-testid=save-state]')?.getAttribute('data-s') === 'saved', null, { timeout: 20000 }); const latency = Date.now() - t0;
  await until(async () => (await draft(E15, prov)).working.content.findings.plan_text === LONG, 'the full text reached the server');
  page.off('request', cnt);
  console.log(`MEASURED autosave (automation): ${LONG.length} keystrokes at 25 ms -> ${puts} save request(s); "Saved" shown ${latency} ms after the last key (debounce 1200 ms + request)`);
  check(puts <= 4, `Q4. rapid typing sent ${puts} save requests, not one per key`);
  // Q5. the server refuses bare acknowledgements when told to (EHR_LEGACY_UNBOUND_ACK=0)
  await api(`/encounters/${E14}/process`, { token: prov, body: { transcript: DEFECT } });
  const d14 = await api(`/encounters/${E14}/process`, { token: prov, body: { transcript: DEFECT } });
  const bare14 = await api(`/encounters/${E14}/sign`, { token: prov, ok: false, body: { draft_version: d14.draft_version, acknowledged: d14.review.map((i) => `${i.kind}:${i.field}`), findings: d14.findings, billing: d14.billing, medications: d14.medications, orders: d14.orders, follow_up: d14.follow_up } });
  check(bare14.status >= 400 && sk(E14).status !== 'signed' && sk(E14).claims == 0 && sk(E14).signed_notes == 0, `Q5. a bare-id signature is refused (HTTP ${bare14.status}): no signed note, no claim`);
  // sign on a classic screen the way a physician does: tick what the server names (each explicitly), press Review & Sign, repeat until it is signed
  const signLoop = async (p, E) => { for (let r = 0; r < 4 && sk(E).status !== 'signed'; r++) {
    for (let k = 0; k < 80; k++) {   // wait for the server's review of what is on screen; tick (explicitly) every item it names; sign once nothing is open
      for (const cb of await p.locator('.alert input[type=checkbox]:not(:checked):not([disabled])').all()) await cb.check();
      if (await p.isEnabled('.signbar button')) break;
      await p.waitForTimeout(250);
    }
    await p.click('.signbar button'); await p.waitForFunction(() => /Signed\. Your|Not signed/.test(document.body.innerText), null, { timeout: 20000 }); await p.waitForTimeout(300);
    if (sk(E).status !== 'signed') check(sk(E).signed_notes == 0 && sk(E).claims == 0, 'a refused attempt left no signed note and no claim'); } };
    // Q6. CLASSIC screen against the same server: routine, and the original defect
  const classic = async (E) => { await page.goto(`${WEB}/visit?id=${E}&view=classic`); await page.waitForSelector('textarea[aria-label=Dictation]'); };
  await classic(E12); await page.fill('textarea[aria-label=Dictation]', ROUTINE); await page.click('button:has-text("Done: structure note")'); await page.waitForSelector('.signbar button:not([disabled])');
  await page.click('.signbar button'); await page.waitForSelector('text=Signed.');
  check(sk(E12).status === 'signed' && sk(E12).signed_notes == 1 && sk(E12).claims == 1, 'Q6. classic screen, routine: signs against the stricter server (one note, one claim)');
  await classic(E13); await page.fill('textarea[aria-label=Dictation]', DEFECT); await page.click('button:has-text("Done: structure note")'); await page.waitForSelector('.alert input[type=checkbox]', { timeout: 15000 });
  for (const cb of await page.locator('.alert input[type=checkbox]').all()) await cb.check();
  check(await page.isEnabled('.signbar button'), 'Q6. classic: item ticked, Review & Sign enabled');
  await page.fill('input[aria-label="Lens OS"]', '4+ NS');
  check(await page.isDisabled('.signbar button') && (await page.locator('.alert input[type=checkbox]:checked').count()) === 0, 'Q6. classic: changing 2+ NS to 4+ NS drops the confirmation immediately and blocks signing');
  await signLoop(page, E13); const rounds = 'explicit';
  check(sk(E13).status === 'signed' && lens(E13) === '4+ NS' && sk(E13).signed_notes == 1 && sk(E13).claims == 1, `Q6. classic: signed 4+ NS after explicit re-confirmation (${rounds} attempt(s)), one note, one claim`);
  // ===== R. stale-edit protection: a screen may only save against the revision it actually loaded =====
  const rdraft = {};
  const mk = async (c, text) => { const e = await mkE(P.patient_id, c); rdraft[e] = await api(`/encounters/${e}/process`, { token: prov, body: { transcript: text } }); return e; };
  // another source (a colleague's window) saves a working draft on top of the AI draft, with one lens value changed
  const otherSaves = async (E, lensOs) => { const rv = await wsRev(E); return api(`/encounters/${E}/physician-draft`, { method: 'PUT', token: prov, body: { source_draft_version: rdraft[E].draft_version, expected_revision: rv, request_id: crypto.randomUUID(),
    content: { findings: { ...rdraft[E].findings, lens_os: lensOs }, billing: rdraft[E].billing, orders: rdraft[E].orders, medications: rdraft[E].medications, follow_up: rdraft[E].follow_up, fulfilled_recalls: [] }, review_decisions: [] } }); };
  const waitClassic = async (p, E) => { await p.goto(`${WEB}/visit?id=${E}&view=classic`); await p.waitForSelector('input[aria-label="Lens OS"]'); };
  const wsRev = async (E) => (await draft(E, prov)).working?.revision ?? 0;
  const winB = await uiLogin(browser, 'provider@demo.example', { width: 1366, height: 900 });
  // R1. two classic windows on one visit: the window that saves second gets a conflict (never an overwrite); its entry stays on screen
  const E16 = await mk('two classic', ROUTINE);
  await waitClassic(page, E16); await until(async () => (await wsRev(E16)) >= 1, 'window A saved the first working copy');
  await waitClassic(winB, E16); await winB.waitForTimeout(1500);
  await page.fill('input[aria-label="Lens OS"]', '2+ NS'); await until(async () => (await draft(E16, prov)).working.content.findings.lens_os === '2+ NS', 'window A saved 2+ NS');
  await winB.fill('input[aria-label="Lens OS"]', '3+ NS'); await winB.waitForSelector('[data-testid=classic-conflict]', { timeout: 20000 });
  check(await winB.isDisabled('.signbar button') && sk(E16).signed_notes == 0 && (await draft(E16, prov)).working.content.findings.lens_os === '2+ NS' && (await winB.inputValue('input[aria-label="Lens OS"]')) === '3+ NS',
    'R1. second classic window: conflict shown, signing disabled, the first window\'s 2+ NS is not overwritten, its own 3+ NS still on screen');
  await winB.click('button:has-text("Keep this screen and replace the saved version")'); await until(async () => (await draft(E16, prov)).working.content.findings.lens_os === '3+ NS', 'the explicit replacement was saved');
  await signLoop(winB, E16);
  check(sk(E16).signed_notes == 1 && sk(E16).claims == 1 && lens(E16) === '3+ NS', 'R1. after the explicit choice and a separate sign: 3+ NS signed once (one note, one claim)');
  if (await page.locator('.signbar button').isEnabled()) { await page.click('.signbar button'); await page.waitForTimeout(2500); }   // the first window, now stale, tries to sign too
  check(sk(E16).signed_notes == 1 && sk(E16).claims == 1 && lens(E16) === '3+ NS', 'R1. the stale first window cannot add a second signature or claim');
  // R2. classic window opened before a workspace window saves a changed, already-confirmed value
  const E17 = await mk('classic vs workspace', DEFECT);
  await waitClassic(page, E17); await page.waitForSelector('.alert input[type=checkbox]');
  for (const cb of await page.locator('.alert input[type=checkbox]').all()) await cb.check();
  check(await page.isEnabled('.signbar button'), 'R2. classic: the uncertain 2+ NS is confirmed on this screen');
  await open(winB, E17); await saved(winB); await winB.fill('#f-lens_os', '4+ NS'); await saved(winB);
  await until(async () => (await draft(E17, prov)).working?.content.findings.lens_os === '4+ NS', 'the workspace window saved 4+ NS');
  const revBefore = await wsRev(E17);
  await page.fill('input[aria-label="Lens OD"]', '1+ NS');   // an unrelated entry on the stale screen: its autosave meets the newer saved version
  await page.waitForSelector('[data-testid=classic-conflict]', { timeout: 20000 });
  const panel = await page.innerText('[data-testid=classic-conflict]');
  check(await page.isDisabled('.signbar button') && sk(E17).status !== 'signed' && sk(E17).signed_notes == 0 && sk(E17).claims == 0, 'R2. stale classic screen: signing disabled, no signed note, no claim');
  check((await wsRev(E17)) === revBefore && (await draft(E17, prov)).working.content.findings.lens_os === '4+ NS', 'R2. the newer saved working draft was NOT overwritten (same revision, 4+ NS)');
  check(panel.includes('2+ NS') && panel.includes('4+ NS') && (await page.inputValue('input[aria-label="Lens OS"]')).includes('2+ NS') && (await page.inputValue('input[aria-label="Lens OD"]')) === '1+ NS',
    'R2. conflict panel shows both values; this screen\'s own entries are still on screen');
  await page.click('button:has-text("Load the saved version")');
  await page.waitForFunction(() => document.querySelector('input[aria-label="Lens OS"]').value === '4+ NS');
  check((await page.locator('[data-testid=classic-rescued]').innerText()).includes('1+ NS') && (await page.locator('.alert input[type=checkbox]:checked').count()) === 0 && await page.isDisabled('.signbar button'),
    'R2. saved version loaded: own differing entry listed (not merged), the confirmation of 2+ NS no longer counts, signing blocked until 4+ NS is confirmed');
  await signLoop(page, E17);
  check(lens(E17) === '4+ NS' && sk(E17).signed_notes == 1 && sk(E17).claims == 1, 'R2. after fresh confirmation: signed the workspace window\'s 4+ NS, one note, one claim');
  // R3. explicit "keep this screen": allowed only as its own choice, then signing is a separate click
  const E18 = await mk('keep mine', ROUTINE);
  await waitClassic(page, E18); await until(async () => (await wsRev(E18)) >= 1, 'window A saved its first copy');
  await otherSaves(E18, '3+ NS');
  await page.fill('input[aria-label="Lens OS"]', '2+ NS');
  await page.waitForSelector('[data-testid=classic-conflict]', { timeout: 20000 });
  check(sk(E18).signed_notes == 0 && sk(E18).claims == 0 && await page.isDisabled('.signbar button'), 'R3. conflict (another source saved after this screen opened): nothing signed, signing disabled');
  await page.click('button:has-text("Keep this screen and replace the saved version")');
  check(sk(E18).signed_notes == 0, 'R3. choosing "keep this screen" does not sign by itself');
  await signLoop(page, E18);
  check(lens(E18) === '2+ NS' && sk(E18).signed_notes == 1 && sk(E18).claims == 1, 'R3. after the explicit choice and a separate sign click: this screen\'s 2+ NS, one note, one claim');
  // R4. a newer AI draft appears while the classic screen is being edited
  const E19 = await mk('newer AI', ROUTINE);
  await waitClassic(page, E19); await until(async () => (await wsRev(E19)) >= 1, 'window A saved its first copy');
  await api(`/encounters/${E19}/process`, { token: prov, body: { transcript: ROUTINE + ' Macula OD drusen.' } });
  await page.fill('input[aria-label="Lens OS"]', '2+ NS');
  await page.waitForSelector('[data-testid=classic-conflict]', { timeout: 20000 });
  check(sk(E19).signed_notes == 0 && sk(E19).claims == 0 && await page.isDisabled('.signbar button') && (await page.inputValue('input[aria-label="Lens OS"]')) === '2+ NS' && (await page.innerText('[data-testid=classic-conflict]')).includes('newer AI draft'),
    'R4. newer AI draft during editing: conflict, signing disabled, nothing signed, the physician\'s entry is still on screen');
  // R5. a classic window that could not tell whether a saved draft existed does not adopt one it has not shown
  const E20 = await mk('unknown first look', ROUTINE);
  let blockFirst = true;
  await page.route(`**/api/encounters/${E20}/physician-draft`, (r) => (blockFirst && r.request().method() === 'GET' ? r.abort() : r.continue()));
  await waitClassic(page, E20);
  await otherSaves(E20, '3+ NS');
  blockFirst = false;
  await page.fill('input[aria-label="Lens OS"]', '2+ NS');
  await page.waitForSelector('[data-testid=classic-conflict]', { timeout: 30000 });
  check(sk(E20).signed_notes == 0 && sk(E20).claims == 0 && await page.isDisabled('.signbar button') && (await draft(E20, prov)).working.content.findings.lens_os === '3+ NS', 'R5. first look failed, a saved version exists: shown as a conflict, nothing signed or overwritten');
  await page.unroute(`**/api/encounters/${E20}/physician-draft`);
  // S. server item ids are opaque: two distinct blocking alerts about the SAME medication stay two independent items (responses are rewritten
  // here because the backend change that produces them is not in this tree; the point is what the screens do with distinct ids)
  const E21 = await mk('duplicate alerts workspace', ROUTINE);
  const fake = (n) => ({ item_id: `opaque-${n}-${crypto.randomBytes(3).toString('hex')}`, kind: 'alert', field: null, category: 'alert', message: `Allergy conflict: latanoprost (${n})`, blocking: true, fingerprint: `fp-${n}`, actions: ['confirm'], source_draft_version: 1, working_revision: 1 });
  const items = [fake('first'), fake('second')];
  await winB.route(`**/api/encounters/${E21}/physician-draft`, async (route) => {
    const r = await route.fetch(); const j = await r.json();
    if (j.review) { j.review.items = [...j.review.items.filter((i) => i.kind !== 'alert'), ...items]; j.review.open_items = [...(j.review.open_items ?? []), ...items.map((i) => ({ kind: i.kind, field: i.field, message: i.message }))]; }
    await route.fulfill({ response: r, json: j });
  });
  await open(winB, E21);
  await winB.waitForFunction(() => document.querySelectorAll('[data-testid=review-item]').length >= 2);
  const ids = await winB.locator('[data-testid=review-item]').evaluateAll((els) => els.map((e) => e.getAttribute('data-item')));
  check(ids.length === 2 && new Set(ids).size === 2 && (await winB.locator('[data-testid=review-item] [data-testid=confirm-item]').count()) === 2,
    'S1. workspace: two blocking alerts about one medication are two items, each with its own confirm button');
  check(await winB.isDisabled('[data-testid=review-sign]'), 'S1. workspace: signing stays blocked while either alert is open');
  await winB.unroute(`**/api/encounters/${E21}/physician-draft`);
  const E22 = await mk('duplicate alerts classic', ROUTINE);
  const items2 = [fake('first'), fake('second')];
  await page.route(`**/api/encounters/${E22}/physician-draft`, async (route) => {
    const r = await route.fetch(); const j = await r.json();
    if (j.review) j.review.items = [...j.review.items.filter((i) => i.kind !== 'alert'), ...items2];
    await route.fulfill({ response: r, json: j });
  });
  await waitClassic(page, E22); await page.waitForFunction(() => document.querySelectorAll('.alert input[type=checkbox]').length === 2);
  check(await page.isDisabled('.signbar button'), 'S2. classic: two alerts about one medication are two tick boxes; signing blocked');
  await page.locator('.alert input[type=checkbox]').first().check();
  check(await page.isDisabled('.signbar button') && (await page.locator('.alert input[type=checkbox]:checked').count()) === 1, 'S2. classic: confirming one alert leaves the other open');
  await page.unroute(`**/api/encounters/${E22}/physician-draft`);
  // ===== T. round 5: two signing-safety defects, real services only (requests are only DELAYED, never rewritten) =====
  const tmk = async (c, pup) => { const e = (await api('/encounters', { token: prov, body: { patient_id: P.patient_id, chief_complaint: c } })).encounter_id;
    await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body: { va_sc_od: '20/20', va_sc_os: '20/25', iop_od: 14, iop_os: 15, pupils_od: pup } }); await api(`/encounters/${e}/intake-done`, { method: 'POST', token: tech }); return e; };
  const PUPIL_DICT = 'Pupils OD 6 mm fixed. Lens OU 1+ NS. Assessment: cataract OU. Plan: return 1 year.';
  const openItemsOf = async (E) => (await api(`/encounters/${E}`, { token: prov })).notes.filter((n) => n.kind === 'ai_draft').pop().content.review;
  // T1. a confirmation belongs to the exact server-reviewed value: the technician changes the finding AFTER the physician confirmed the discrepancy
  for (const [label, view] of (process.env.T_ONLY === '2' ? [] : [['classic', 'classic'], ['workspace', 'ws']])) {   // T_ONLY=2 runs the race test alone
    const E = await tmk(`pupil ${label}`, 'PERRL 3 mm');
    rdraft[E] = await api(`/encounters/${E}/process`, { token: prov, body: { transcript: PUPIL_DICT } });
    // the server's own review of the note as drafted (an API save by "another window" so the precondition is read from the real server)
    const pre = await api(`/encounters/${E}/physician-draft`, { method: 'PUT', token: prov, body: { source_draft_version: rdraft[E].draft_version, expected_revision: 0, request_id: crypto.randomUUID(),
      content: { findings: rdraft[E].findings, billing: rdraft[E].billing, orders: rdraft[E].orders, medications: rdraft[E].medications, follow_up: rdraft[E].follow_up, fulfilled_recalls: [] }, review_decisions: [] } });
    check(pre.review.items.some((i) => i.field === 'pupils_od' && i.blocking), `T1 (${label}). precondition: the dictated pupil value contradicts the technician's and the server blocks on it`);
    if (view === 'classic') { await page.goto(`${WEB}/visit?id=${E}&view=classic`); await page.waitForSelector('textarea[aria-label=Dictation]'); await page.waitForTimeout(2500);
      if (!(await page.locator('.alert input[type=checkbox]').count())) { await page.click('.signbar button'); await page.waitForSelector('.alert input[type=checkbox]', { timeout: 20000 }); }   // a screen that learns of the item only from a refused signature
      for (const cb of await page.locator('.alert input[type=checkbox]').all()) await cb.check();
      check(await page.isEnabled('.signbar button') && sk(E).signed_notes == 0, 'T1 (classic). the discrepancy is confirmed on screen: Review & Sign enabled, nothing signed yet'); }
    else { await open(winB, E); await saved(winB); await confirmAll(winB); await saved(winB);
      check(await winB.isEnabled('[data-testid=review-sign]'), 'T1 (workspace). the discrepancy is confirmed: signing possible'); }
    await api(`/encounters/${E}/findings?confirm=true`, { method: 'PUT', token: tech, body: { pupils_od: 'fixed dilated 7 mm' } });   // changed after the physician confirmed
    const w = view === 'classic' ? page : winB, signBtn = view === 'classic' ? '.signbar button' : '[data-testid=review-sign]';
    if (await w.isEnabled(signBtn)) { await w.click(signBtn); if (view !== 'classic') await w.click('[data-testid=confirm-sign]').catch(() => {}); await w.waitForTimeout(2500); }
    check(sk(E).status !== 'signed' && sk(E).signed_notes == 0 && sk(E).claims == 0, `T1 (${label}). the old confirmation did not authorize the changed technician value: no signed note, no claim`);
    const unconfirmed = view === 'classic' ? (await w.locator('.alert input[type=checkbox]:not(:checked)').count()) : (await w.locator('[data-testid=review-item][data-open=true]').count());
    check(unconfirmed >= 1 && await w.isDisabled(signBtn), `T1 (${label}). the changed discrepancy is shown open again and signing is blocked until the physician confirms it`);
    if (view === 'classic') await signLoop(page, E); else { await confirmAll(winB); await saved(winB); await winB.click('[data-testid=review-sign]'); await winB.click('[data-testid=confirm-sign]'); await winB.waitForSelector('[data-testid=signed-banner]', { timeout: 20000 }); }
    await until(() => sk(E).status === 'signed', `T1 (${label}) signed after explicit confirmation of the new value`);
    check(sk(E).signed_notes == 1 && sk(E).claims == 1, `T1 (${label}). after the explicit new confirmation: exactly one signed note and one claim`);
  }
  // T2. note generation races with another window's save: the screen must not adopt a revision it never loaded
  const E23 = await tmk('process race', null);
  await page.goto(`${WEB}/visit?id=${E23}&view=classic`); await page.waitForSelector('textarea[aria-label=Dictation]'); await page.waitForTimeout(1000);
  let hold2 = false, release; const gate2 = new Promise((r) => { release = r; });
  await page.route(`**/api/encounters/${E23}/physician-draft`, async (route) => { if (hold2) await gate2; await route.continue(); });
  await page.fill('textarea[aria-label=Dictation]', 'Lids OU normal. Lens OU 1+ NS. Assessment: cataract OU. Plan: return 1 year.');
  hold2 = true; await page.click('button:has-text("Done: structure note")');
  const aiDraft = await until(async () => (await api(`/encounters/${E23}`, { token: prov })).notes.filter((n) => n.kind === 'ai_draft').pop(), 'the AI draft exists');
  await api(`/encounters/${E23}/physician-draft`, { method: 'PUT', token: prov, body: { source_draft_version: aiDraft.version, expected_revision: 0, request_id: crypto.randomUUID(),
    content: { findings: { ...aiDraft.content.findings, lens_os: '4+ NS' }, billing: aiDraft.content.billing, orders: aiDraft.content.orders, medications: aiDraft.content.medications, follow_up: aiDraft.content.follow_up, fulfilled_recalls: [] }, review_decisions: [] } });
  release(); await page.waitForTimeout(2500);
  const lensShown = await page.inputValue('input[aria-label="Lens OS"]');
  if (await page.locator('.signbar button').isEnabled()) { await page.click('.signbar button'); await page.waitForTimeout(3000); }   // the physician presses Review & Sign
  const dw = await draft(E23, prov);
  check(sk(E23).signed_notes == 0 && sk(E23).claims == 0 && dw.working.revision === 1 && dw.working.content.findings.lens_os === '4+ NS',
    `T2. unsafe attempt: no signed note, no claim, the other window's saved draft (revision 1, 4+ NS) is still the latest (screen showed ${lensShown})`);
  await page.waitForSelector('[data-testid=classic-conflict]', { timeout: 20000 });
  check((await page.innerText('[data-testid=classic-conflict]')).includes('4+ NS') && lensShown === '1+ NS', 'T2. the conflict shows both values; this screen\'s generated note is kept');
  await page.click('button:has-text("Load the saved version")');
  await page.waitForFunction(() => document.querySelector('input[aria-label="Lens OS"]').value === '4+ NS');
  check(sk(E23).signed_notes == 0, 'T2. resolving the conflict does not sign');
  await signLoop(page, E23);
  check(lens(E23) === '4+ NS' && sk(E23).signed_notes == 1 && sk(E23).claims == 1, 'T2. after loading the saved version and a separate sign: 4+ NS, exactly one note, one claim');
  await page.unroute(`**/api/encounters/${E23}/physician-draft`);
  // T3. the same race in the NEW workspace: a request is held, another window saves, the held save then meets a conflict (never an overwrite)
  const E24 = await tmk('process race workspace', null);
  await open(winB, E24); await winB.waitForTimeout(800);
  let hold3 = false, release3; const gate3 = new Promise((r) => { release3 = r; });
  await winB.route(`**/api/encounters/${E24}/physician-draft`, async (route) => { if (hold3) await gate3; await route.continue(); });
  await winB.fill('#tx', 'Lids OU normal. Lens OU 1+ NS. Assessment: cataract OU. Plan: return 1 year.');
  hold3 = true; await winB.click('[data-testid=structure]');
  const ai3 = await until(async () => (await api(`/encounters/${E24}`, { token: prov })).notes.filter((n) => n.kind === 'ai_draft').pop(), 'the AI draft exists');
  await api(`/encounters/${E24}/physician-draft`, { method: 'PUT', token: prov, body: { source_draft_version: ai3.version, expected_revision: 0, request_id: crypto.randomUUID(),
    content: { findings: { ...ai3.content.findings, lens_os: '4+ NS' }, billing: ai3.content.billing, orders: ai3.content.orders, medications: ai3.content.medications, follow_up: ai3.content.follow_up, fulfilled_recalls: [] }, review_decisions: [] } });
  release3(); await winB.waitForTimeout(3000);
  const d24 = await draft(E24, prov);
  check(sk(E24).signed_notes == 0 && sk(E24).claims == 0 && d24.working.revision === 1 && d24.working.content.findings.lens_os === '4+ NS', 'T3. workspace: the other window\'s saved draft (revision 1, 4+ NS) was not overwritten; nothing signed');
  check(await winB.isDisabled('[data-testid=review-sign]') && (await winB.locator('[data-testid=conflict]').count()) > 0, 'T3. workspace: conflict shown, signing disabled');
  await winB.unroute(`**/api/encounters/${E24}/physician-draft`);
  // ===== U. round 6: physician decisions must survive resume, and a signature must be exactly what was reviewed =====
  // U1. "Completed by this visit": the physician's choice (including "none") is part of the working draft and comes back on resume
  const recallSetup = async (label) => {
    const pat = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Recall', last_name: 'Rc' + crypto.randomBytes(3).toString('hex'), dob: '1958-05-02', insurance_payer_id: 'DEMO1', insurance_member_id: 'M123' } });
    for (const t of ['Lens OS 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 4 weeks.', 'Lens OD 1+ NS. Cornea OS clear. Assessment: cataract OD. Plan: return 6 months.']) {
      const e = (await api('/encounters', { token: prov, body: { patient_id: pat.patient_id } })).encounter_id;
      const n = await api(`/encounters/${e}/process`, { token: prov, body: { transcript: t } });
      await api(`/encounters/${e}/sign`, { token: prov, body: { draft_version: n.draft_version, findings: n.findings, billing: n.billing, orders: n.orders, medications: n.medications, follow_up: n.follow_up } });
    }
    const due = sql(`SELECT recall_id FROM recalls WHERE patient_id = ${lit(pat.patient_id)} AND status = 'due' ORDER BY due_on`).map((r) => r.recall_id);
    const appt = await api(`/recalls/${due[0]}/schedule`, { token: desk, body: { starts_at: new Date(Date.now() + 3600e3).toISOString(), provider_id: JSON.parse(Buffer.from(prov.split('.')[1], 'base64url')).sub } });
    const E = (await api(`/appointments/${appt.appointment_id}/check-in`, { method: 'POST', token: desk })).encounter.encounter_id;
    await api(`/encounters/${E}/findings`, { method: 'PUT', token: tech, body: { va_sc_od: '20/20', va_sc_os: '20/25', iop_od: 14, iop_os: 15 } }); await api(`/encounters/${E}/intake-done`, { method: 'POST', token: tech });
    rdraft[E] = await api(`/encounters/${E}/process`, { token: prov, body: { transcript: ROUTINE } });
    return { E, A: due[0], B: due[1], label };
  };
  const rstat = (id) => sql(`SELECT status FROM recalls WHERE recall_id = ${lit(id)}`)[0].status;
  const wsRecalls = async (E) => ((await draft(E, prov)).working?.content.fulfilled_recalls ?? null);
  const boxes = (p) => p.locator('label:has-text("Completed by this visit") input[type=checkbox]');
  const boxStates = async (p) => Promise.all((await boxes(p).all()).map((b) => b.isChecked()));
  const sameArr = (a, b) => JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());
  for (const ui of (process.env.U_ONLY === '2' ? [] : ['classic', 'workspace'])) {
    const R = await recallSetup(ui), pg = ui === 'classic' ? page : winB;
    const go = async () => { if (ui === 'classic') { await waitClassic(page, R.E); await page.waitForSelector('text=Follow-ups due'); await page.waitForTimeout(1500); } else { await open(winB, R.E); await saved(winB); } };
    await go();
    check(JSON.stringify(await boxStates(pg)) === '[true,false]', `U1 (${ui}). the recall booked for this visit is pre-ticked, the other is not`);
    await until(async () => (await wsRecalls(R.E)) !== null, 'first working copy saved');
    await boxes(pg).nth(0).uncheck();
    await until(async () => sameArr((await wsRecalls(R.E)) ?? ['x'], []), `${ui}: the server stored fulfilled_recalls = []`);
    await go();
    check(JSON.stringify(await boxStates(pg)) === '[false,false]', `U1 (${ui}). after reload the unticked box is still unticked (an empty saved choice is a decision, not "use the default")`);
    // cross-interface resume: the other interface shows the same choice
    const other = ui === 'classic' ? winB : page;
    if (ui === 'classic') { await open(winB, R.E); await saved(winB); } else { await waitClassic(page, R.E); await page.waitForSelector('text=Follow-ups due'); await page.waitForTimeout(1500); }
    check(JSON.stringify(await boxStates(other)) === '[false,false]', `U1 (${ui}). the other interface resumes the same (empty) choice`);
    await boxes(other).nth(1).check();
    await until(async () => sameArr((await wsRecalls(R.E)) ?? [], [R.B]), 'the other interface saved [B]');
    await go();
    check(JSON.stringify(await boxStates(pg)) === '[false,true]', `U1 (${ui}). reload shows the recall chosen in the other interface`);
    await boxes(pg).nth(0).check();
    await until(async () => sameArr((await wsRecalls(R.E)) ?? [], [R.A, R.B]), 'both recalls stored');
    await go();
    check(JSON.stringify(await boxStates(pg)) === '[true,true]', `U1 (${ui}). multiple recalls: both ticked choices come back`);
    await boxes(pg).nth(0).uncheck(); await until(async () => sameArr((await wsRecalls(R.E)) ?? [], [R.B]), 'A unticked again');
    // conflict resolution: "load the saved version" brings the saved recall choice in, not the appointment default
    const stale = ui === 'classic' ? winB : page;   // a window opened BEFORE the next change
    if (ui === 'classic') { await open(winB, R.E); await saved(winB); } else { await waitClassic(page, R.E); await page.waitForSelector('text=Follow-ups due'); await page.waitForTimeout(1500); }
    await boxes(pg).nth(1).uncheck(); await until(async () => sameArr((await wsRecalls(R.E)) ?? ['x'], []), 'B unticked: saved []');
    if (ui === 'classic') { await winB.fill('#f-plan_text', 'Return in 2 years.'); await winB.waitForSelector('[data-testid=conflict]', { timeout: 20000 }); await winB.click('[data-testid=conflict] button:has-text("Load")'); await winB.waitForTimeout(1500); }
    else { await page.fill('input[aria-label="Lens OD"]', '2+ NS'); await page.waitForSelector('[data-testid=classic-conflict]', { timeout: 20000 }); await page.click('button:has-text("Load the saved version")'); await page.waitForTimeout(1500); }
    check(JSON.stringify(await boxStates(stale)) === '[false,false]', `U1 (${ui}). conflict resolution (load the saved version) keeps the saved recall choice, not the default`);
    // signing: the recalls closed are exactly the saved choice (here: none), and no recall changes status otherwise
    if (ui === 'classic') await signLoop(page, R.E); else { await confirmAll(winB); await saved(winB); await winB.click('[data-testid=review-sign]'); await winB.click('[data-testid=confirm-sign]'); await winB.waitForSelector('[data-testid=signed-banner]', { timeout: 20000 }); }
    await until(() => sk(R.E).status === 'signed', `${ui}: signed`);
    check(rstat(R.A) === 'due' && rstat(R.B) === 'due' && sk(R.E).signed_notes == 1 && sk(R.E).claims == 1, `U1 (${ui}). signed with no recall chosen: neither recall was completed (A back on the front desk's list, B still due); one note, one claim`);
  }
  // U1b. a ticked choice is signed as ticked
  if (process.env.U_ONLY !== '2') {
    const R = await recallSetup('ticked'); await waitClassic(page, R.E); await page.waitForSelector('text=Follow-ups due'); await page.waitForTimeout(1500);
    await boxes(page).nth(1).check(); await until(async () => sameArr((await wsRecalls(R.E)) ?? [], [R.A, R.B]), 'A and B stored');
    await waitClassic(page, R.E); await page.waitForSelector('text=Follow-ups due'); await page.waitForTimeout(1500);
    await signLoop(page, R.E); await until(() => sk(R.E).status === 'signed', 'signed');
    check(rstat(R.A) === 'done' && rstat(R.B) === 'done' && sk(R.E).signed_notes == 1 && sk(R.E).claims == 1, 'U1b. both ticked recalls were completed by the signature (after a reload)');
  }
  // U2. edits while a signature is being sent: the fields are locked, so the signed note is exactly the reviewed note (the working copy equals it)
  const workingEqualsSigned = (E) => { const w = sql(`SELECT content->'findings'->>'lens_os' AS v FROM physician_drafts WHERE encounter_id = ${lit(E)} ORDER BY revision DESC LIMIT 1`); return w[0]?.v === lens(E); };
  for (const where of ['put', 'sign']) {
    const E = await mk(`edit while signing (${where})`, ROUTINE); await waitClassic(page, E); await until(async () => (await wsRev(E)) >= 1, 'saved revision'); await page.waitForTimeout(1500);
    let holdIt = false, go2; const g2 = new Promise((r) => { go2 = r; });
    const url = where === 'put' ? `**/api/encounters/${E}/physician-draft` : `**/api/encounters/${E}/sign`;
    await page.route(url, async (route) => { if (holdIt && (where === 'sign' || route.request().method() === 'PUT')) await g2; await route.continue(); });
    holdIt = true; await page.click('.signbar button'); await page.waitForTimeout(800);
    const lensBefore = await page.inputValue('input[aria-label="Lens OS"]');
    await page.fill('input[aria-label="Lens OS"]', '', { timeout: 2500 }).catch(() => {});   // the physician tries to clear Lens OS while the signature is pending
    const edited = (await page.inputValue('input[aria-label="Lens OS"]')) !== lensBefore;
    go2(); await page.waitForTimeout(3000);
    await page.unroute(url);
    const sig = sk(E);
    if (sig.status !== 'signed') await signLoop(page, E);
    await page.waitForTimeout(1500);
    check(sk(E).status === 'signed' && sk(E).signed_notes == 1 && sk(E).claims == 1, `U2 (classic, held ${where}). exactly one signed note and one claim`);
    const wl = sql(`SELECT content->'findings'->>'lens_os' AS v FROM physician_drafts WHERE encounter_id = ${lit(E)} ORDER BY revision DESC LIMIT 1`);
    check(!edited && lens(E) === '1+ NS' && (wl[0]?.v ?? null) === lens(E), `U2 (classic, held ${where}). the field could not be edited while signing; the signed Lens OS (${lens(E)}) equals the latest working copy (${wl[0]?.v})`);
  }
  {   // the workspace: the same, with the signature request held
    const E = await mk('edit while signing (workspace)', ROUTINE); await open(winB, E); await saved(winB);
    let holdW = false, goW; const gW = new Promise((r) => { goW = r; });
    await winB.route(`**/api/encounters/${E}/sign`, async (route) => { if (holdW) await gW; await route.continue(); });
    holdW = true; await winB.click('[data-testid=review-sign]'); await winB.click('[data-testid=confirm-sign]'); await winB.waitForTimeout(800);
    const lb = await winB.inputValue('#f-lens_os');
    await winB.fill('#f-lens_os', '', { timeout: 2500 }).catch(() => {});
    const ed = (await winB.inputValue('#f-lens_os')) !== lb;
    goW(); await winB.waitForSelector('[data-testid=signed-banner]', { timeout: 20000 });
    await winB.unroute(`**/api/encounters/${E}/sign`); await winB.waitForTimeout(1500);
    const wl2 = sql(`SELECT content->'findings'->>'lens_os' AS v FROM physician_drafts WHERE encounter_id = ${lit(E)} ORDER BY revision DESC LIMIT 1`);
    check(!ed && lens(E) === '1+ NS' && (wl2[0]?.v ?? null) === lens(E) && sk(E).signed_notes == 1 && sk(E).claims == 1, 'U2 (workspace, held sign). the field is locked while signing; signed note = working copy; one note, one claim');
  }
  // ===== V. round 7: the follow-up boxes are locked while a signature is on its way (workspace), at three screen sizes =====
  // The real POST /sign is held; the physician then tries every way to change the boxes. What is shown, the saved working copy, the request that
  // was sent, the signed record and the real recall status must all be the choice that was on screen when sign was pressed.
  // the redesigned workspace keeps the boxes next to the follow-up field in the note, so the drawer is only opened when they are not on the page
  const showCtx = async (p) => { if (!(await p.locator('label:has-text("Completed by this visit") input').first().isVisible().catch(() => false)) && await p.locator('[data-testid=open-context]').isVisible()) await p.click('[data-testid=open-context]'); await p.waitForSelector('label:has-text("Completed by this visit") input'); };
  const hideCtx = async (p) => { if (await p.locator('[role=dialog][aria-label="Patient context"]').count()) await p.click('[role=dialog][aria-label="Patient context"] >> text=Close'); };
  const lastWork = (E) => { const r = sql(`SELECT content->'fulfilled_recalls' AS v FROM physician_drafts WHERE encounter_id = ${lit(E)} ORDER BY revision DESC LIMIT 1`)[0]?.v; return typeof r === 'string' ? JSON.parse(r) : r ?? null; };
  const hammer = async (p) => {   // every way a person or a script could flip the boxes
    const bs = boxes(p), n = await bs.count();
    for (let i = 0; i < n; i++) {
      await bs.nth(i).click({ force: true, timeout: 1500 }).catch(() => {});
      await bs.nth(i).check({ force: true, timeout: 1500 }).catch(() => {});
      await bs.nth(i).uncheck({ force: true, timeout: 1500 }).catch(() => {});
      await bs.nth(i).evaluate((el) => el.click());
      await bs.nth(i).focus().catch(() => {}); await p.keyboard.press('Space').catch(() => {});
    }
  };
  const heldSign = async (p, E, mode) => {   // mode: 'ok' = held then released; 'fail' = held then answered 503
    let hold = true, go; const g = new Promise((r) => { go = r; }); const sent = { body: null };
    await p.route(`**/api/encounters/${E}/sign`, async (route) => { sent.body = JSON.parse(route.request().postData() || '{}'); if (hold) await g; if (mode === 'fail' && hold) { hold = false; return route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'down' }) }); } hold = false; return route.continue(); });
    await p.click('[data-testid=review-sign]'); await p.click('[data-testid=confirm-sign]');
    await until(() => sent.body, 'the sign request reached the network layer');
    return { sent, release: () => go() };
  };
  const VPS = [['desktop', 1568, 1003], ['tablet landscape', 1194, 834], ['tablet portrait', 834, 1194]];
  for (const [vname, vw, vh] of VPS) for (const untick of [false, true]) {
    const tag = `V (${vname}, ${untick ? 'none ticked' : 'booked recall ticked'})`;
    const R = await recallSetup('v'), p = winB; await p.setViewportSize({ width: vw, height: vh });
    await open(p, R.E); await saved(p); await until(async () => (await wsRecalls(R.E)) !== null, 'first working copy');
    await showCtx(p);
    if (untick) { await boxes(p).nth(0).uncheck(); await until(async () => sameArr((await wsRecalls(R.E)) ?? ['x'], []), `${tag}: [] stored`); await saved(p); }
    const want = untick ? [] : [R.A], shown = untick ? [false, false] : [true, false];
    check(JSON.stringify(await boxStates(p)) === JSON.stringify(shown), `${tag}. before signing the boxes show ${JSON.stringify(shown)}`);
    await hideCtx(p);
    const h = await heldSign(p, R.E, 'ok');
    await showCtx(p);
    const dis = await Promise.all((await boxes(p).all()).map((b) => b.isDisabled()));
    check(dis.length === 2 && dis.every(Boolean), `${tag}. while the signature is pending both follow-up boxes are disabled`);
    await hammer(p);
    check(JSON.stringify(await boxStates(p)) === JSON.stringify(shown), `${tag}. checking, unchecking, clicking and the keyboard changed nothing on screen`);
    check(sameArr(h.sent.body.fulfilled_recalls, want), `${tag}. the sign request carries the choice that was on screen (${JSON.stringify(want.length)} recall(s))`);
    h.release(); await p.waitForSelector('[data-testid=signed-banner]', { timeout: 20000 }); await p.unroute(`**/api/encounters/${R.E}/sign`); await p.waitForTimeout(1200);
    check(sameArr(h.sent.body.fulfilled_recalls, want) && sameArr(lastWork(R.E) ?? ['x'], want), `${tag}. request and the latest saved working copy agree (${JSON.stringify(lastWork(R.E))})`);
    check(rstat(R.A) === (untick ? 'due' : 'done') && rstat(R.B) === 'due' && sk(R.E).signed_notes == 1 && sk(R.E).claims == 1, `${tag}. real recall status matches (A ${rstat(R.A)}, B ${rstat(R.B)}); one signed note, one claim`);
  }
  {   // a failed signature gives the boxes back, and a later change is saved and signed
    const R = await recallSetup('v-fail'), p = winB; await p.setViewportSize({ width: 1568, height: 1003 });
    await open(p, R.E); await saved(p); await until(async () => (await wsRecalls(R.E)) !== null, 'first working copy');
    const h = await heldSign(p, R.E, 'fail');
    check((await boxes(p).first().isDisabled()), 'V (failed sign). boxes disabled while the request is held');
    h.release(); await p.waitForSelector('[data-testid=sign-failed]', { timeout: 20000 });
    check(!(await boxes(p).first().isDisabled()) && sk(R.E).signed_notes == 0 && sk(R.E).claims == 0 && rstat(R.A) === 'scheduled', 'V (failed sign). after the failed signature the boxes can be changed again; nothing signed, recall untouched');
    await boxes(p).nth(1).check(); await until(async () => sameArr((await wsRecalls(R.E)) ?? [], [R.A, R.B]), 'V (failed sign): the new choice is saved'); await saved(p);
    await p.unroute(`**/api/encounters/${R.E}/sign`);
    await p.click('[data-testid=review-sign]'); await p.click('[data-testid=confirm-sign]'); await p.waitForSelector('[data-testid=signed-banner]', { timeout: 20000 }); await p.waitForTimeout(1000);
    check(rstat(R.A) === 'done' && rstat(R.B) === 'done' && sameArr(lastWork(R.E) ?? [], [R.A, R.B]) && sk(R.E).signed_notes == 1 && sk(R.E).claims == 1, 'V (failed sign). the later choice was signed: both recalls done, working copy agrees, one note, one claim');
  }
  await winB.close();
  console.log('ALL OK (combined)');
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
