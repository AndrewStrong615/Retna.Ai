// Real-stack check of the physician workspace (NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 build): the production Next.js server
// forwarding /api/* to FastAPI on PostgreSQL, synthetic patients, the mock scribe. Run with e2e/real_stack.sh, built with the flag:
//   NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_REBUILD=1 E2E_SCRIPTS=encounter_real.js bash e2e/real_stack.sh
// On a build with NEXT_PUBLIC_ENCOUNTER_WORKSPACE=0 it only checks that the classic visit page is what opens.
// Dictation by voice cannot run here (the Whisper model is downloaded from huggingface.co, not reachable from CI): the dictation
// box is typed into instead, and the real microphone path is only checked as far as its failure state.
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path');
const { freshCode } = require('./totp');
const { pressSign, inMenu, menuItems } = require('./visit');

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
  page.on('dialog', (d) => d.accept());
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
    if (await b.count()) { if (await b.isEnabled({ timeout: 1000 }).catch(() => false)) await b.click({ timeout: 1000 }).catch(() => {}); }      // the server's answer may take the item away between two looks: look again
    else await o.first().locator('input').check({ timeout: 1000 }).catch(() => {});      // likewise: gone between two looks; items that stay open still fail below
    await p.waitForTimeout(120);
  }
  throw new Error('review items did not settle: ' + (await p.innerText('[data-testid=review]').catch(() => '')) + ' | save state ' + (await p.locator('[data-testid=save-state]').first().getAttribute('data-s').catch(() => '')));
}
const ROUTINE = 'Lids OU normal. Lens OU 1+ NS. Assessment: cataract OU. Plan: return 1 year.';
const HEDGED = 'Lens OS possible 2+ NS. Macula OD drusen. Assessment: cataract OS. Plan: return 6 months.';
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'enc-e2e-'));
function png(n, seed) {
  execFileSync('python3', ['-c', `import sys; sys.path.insert(0,'.'); from tests.test_imaging import png; open(sys.argv[1],'wb').write(png(${seed}, 96))`, path.join(tmp, n)], { cwd: path.join(__dirname, '..', '..', 'backend') });
  return fs.readFileSync(path.join(tmp, n));
}
const status = (id) => sql(`SELECT status, (SELECT count(*) FROM billing_claims c WHERE c.encounter_id = e.encounter_id) AS claims, (SELECT count(*) FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind = 'signed') AS signed_notes FROM encounters e WHERE encounter_id = ${lit(id)}`)[0];

(async () => {
  const browser = await chromium.launch();
  const prov = await apiLogin('provider@demo.example');
  if (process.env.NEXT_PUBLIC_ENCOUNTER_WORKSPACE === '0') {
    const desk = await apiLogin('frontdesk@demo.example');
    const P = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Flag', last_name: 'Off' + crypto.randomBytes(3).toString('hex'), dob: '1960-01-01' } });
    const e = await api('/encounters', { token: prov, body: { patient_id: P.patient_id } });
    const page = await uiLogin(browser, 'provider@demo.example');
    await page.goto(`${WEB}/visit?id=${e.encounter_id}`); await page.waitForSelector('.card.banner');
    check(await page.locator('[data-testid=workspace]').count() === 0 && await page.locator('text=Start dictation').count() === 1, 'flag OFF: the classic visit page opens, the workspace code path is not used');
    await page.goto(`${WEB}/visit?id=${e.encounter_id}&view=workspace`); await page.waitForSelector('.card.banner');
    check(await page.locator('[data-testid=workspace], [data-testid=to-workspace]').count() === 0, 'flag OFF: asking for the workspace in the URL does not turn it on');
    await browser.close(); console.log('ALL OK (flag off)'); return;
  }
  const desk = await apiLogin('frontdesk@demo.example'), tech = await apiLogin('technician@demo.example');
  const last = 'Workspace' + crypto.randomBytes(3).toString('hex');
  const mk = (first, l = last, dob = '1958-03-09') => api('/patients?confirm_new=true', { token: desk, body: { first_name: first, last_name: l, dob } });
  const A = await mk('Ada');
  await api(`/patients/${A.patient_id}/allergies`, { token: desk, body: { substance: 'sulfa', reaction: 'rash' } });
  await api(`/patients/${A.patient_id}/problems`, { token: tech, body: { description: 'Primary open-angle glaucoma', code: 'H40.1131' } });
  await api(`/patients/${A.patient_id}/medications`, { token: tech, body: { name: 'Latanoprost', eye: 'OU', sig: 'qHS' } });
  const intake = async (id, f) => { await api(`/encounters/${id}/findings`, { method: 'PUT', token: tech, body: f }); await api(`/encounters/${id}/intake-done`, { method: 'POST', token: tech }); };
  // an earlier signed visit (IOP 17/18, VA 20/25 20/40), then today's visit with different measurements
  const old = await api('/encounters', { token: prov, body: { patient_id: A.patient_id, date_of_service: '2026-06-01', chief_complaint: 'glaucoma check' } });
  await intake(old.encounter_id, { va_sc_od: '20/25', va_sc_os: '20/40', iop_od: 17, iop_os: 18 });
  const on = await api(`/encounters/${old.encounter_id}/process`, { token: prov, body: { transcript: ROUTINE } });
  await api(`/encounters/${old.encounter_id}/sign`, { token: prov, body: { draft_version: on.draft_version, findings: on.findings, billing: on.billing, medications: on.medications } });
  const today = async (patient, complaint = 'glaucoma follow-up') => (await api('/encounters', { token: prov, body: { patient_id: patient, chief_complaint: complaint } })).encounter_id;
  const E1 = await today(A.patient_id);
  await intake(E1, { va_sc_od: '20/25', va_sc_os: '20/60', iop_od: 22, iop_os: 18 });
  // imaging: a prior OD fundus photo (June) and today's (this visit)
  const study = async (kind, eye, encounter_id, at, n, seed) => { const s = await api(`/patients/${A.patient_id}/imaging`, { token: tech, body: { kind, eye, encounter_id, study_at: at } });
    await api(`/imaging/${s.study_id}/instances?eye=${eye}`, { token: tech, raw: png(n, seed), type: 'image/png' }); return s; };
  await study('fundus_photo', 'OD', undefined, '2026-06-01T10:00:00Z', 'a.png', 11);
  await study('fundus_photo', 'OD', E1, '2026-12-15T10:00:00Z', 'b.png', 99);
  // patient B: intake NOT finished
  const B = await mk('Ben', 'Other' + crypto.randomBytes(3).toString('hex'), '1971-11-30');
  const E2 = await today(B.patient_id, 'blurred vision');
  const E4 = await today(A.patient_id, 'responsive check'); await intake(E4, { va_sc_od: '20/20', va_sc_os: '20/25', iop_od: 16, iop_os: 17 });
  const E5 = await today(A.patient_id, 'routine count'); await intake(E5, { va_sc_od: '20/20', va_sc_os: '20/20', iop_od: 14, iop_os: 15 });
  const E6 = await today(A.patient_id, 'exception count'); await intake(E6, { va_sc_od: '20/20', va_sc_os: '20/20', iop_od: 14, iop_os: 15 });
  const E3 = await today(A.patient_id, 'recheck'); await intake(E3, { iop_od: 15, iop_os: 15 });   // made before any session is ended below

  const page = await uiLogin(browser, 'provider@demo.example');
  const requests = []; page.on('request', (r) => { if (r.url().includes('/api/encounters/') && r.method() === 'POST') requests.push(r.url().split('/api')[1]); });
  const apiRoute = (re, handler, times) => page.route(re, handler, times ? { times } : undefined);
  const posts = (suffix) => requests.filter((u) => u.endsWith(suffix)).length;

  // 1. loads the right patient, with real values; missing values stay missing; changes since last visit; no fabricated normals
  await open(page, E1);
  check((await page.textContent('[data-testid=patient-name]')).includes(`Ada ${last}`), 'opens the right patient (name from the server)');
  const strip = await page.innerText('[data-testid=strip]') + '\n' + await page.innerText('[data-testid=facts]');   // one card per eye + the line under them
  check(/20\/25/.test(strip) && /22 mmHg/.test(strip) && /20\/60/.test(strip), 'technician measurements shown with explicit eyes');
  check(/22 mmHg\s*\+5 from 17/.test(strip) && /20\/60\s*was 20\/40/.test(strip) && /Compared with [A-Z][a-z]{2} \d/.test(strip) && !/progress|worse|better|improv/i.test(strip), 'changes since last visit: same eye, dated, numbers only, no interpretation');
  check(/not recorded/.test(strip), 'a value nobody recorded (corrected VA, pupils) says "not recorded", never a normal value');
  const head = await page.innerText('.ws .head');
  check(head.includes('Primary open-angle glaucoma') && (await page.innerText('[data-testid=allergies]')).includes('Allergy · sulfa'), 'header: the problem, and the allergy on a line of its own');
  check(await page.locator('.paper [data-testid=context]').isVisible() && await page.locator('.paper [data-testid=imaging]').isVisible(), 'before there is a note the last visit and the scans stand in the middle of the page');
  check(/Last visit\s*[A-Z][a-z]{2} \d+(, \d{4})? · .+ ago/.test(await page.innerText('[data-testid=context]')), 'the last visit says when it was, in words');
  // 2. imaging: this patient's studies, explicit eyes and dates, compare with prior
  // today's unread photo stands beside June's; one press reads it, and then it is in the list like any other
  await page.waitForFunction(() => { const i = [...document.querySelectorAll('[data-testid=scan] img')]; return i.length === 2 && i.every((k) => k.complete && k.naturalWidth > 0); });
  check(await page.locator('[data-testid=scan]').count() === 1 && /Jun/.test(await page.innerText('[data-testid=scan-prior]')) && (await page.innerText('[data-testid=scan]')).includes('OD · right eye'), "imaging: today's unread photo beside the last one of the same eye");
  await page.fill('[data-testid=scan-text]', 'Disc and macula unchanged'); await page.click('[data-testid=save-reads]');
  await page.waitForFunction(() => document.querySelectorAll('[data-testid=study]').length === 2);
  const st = await page.locator('[data-testid=study]').count();
  check(st === 2, 'imaging: both studies of THIS patient listed');
  check((await page.innerText('[data-testid=imaging]')).includes('OD · right eye') && await page.locator('[data-testid=compare]').count() === 1, 'imaging: eye stated, one "compare with prior"');
  await shot(page, '1_standard_encounter_desktop_1440');
  await page.click('[data-testid=compare]'); await page.waitForSelector('[data-testid=compare-dialog] img');
  await page.waitForFunction(() => [...document.querySelectorAll('[data-testid=compare-dialog] img')].length === 2 && [...document.querySelectorAll('[data-testid=compare-dialog] img')].every((i) => i.complete && i.naturalWidth > 0));
  const cmpTxt = await page.innerText('[data-testid=compare-dialog]');
  check(/Jun 1, 2026|1 Jun 2026|06\/01\/2026/.test(cmpTxt) && /prior/.test(cmpTxt) && /this visit/.test(cmpTxt) && /no automated comparison/i.test(cmpTxt), 'side-by-side: both images loaded through signed links, each dated and labelled prior / this visit, no automated interpretation');
  await shot(page, '4_imaging_comparison'); await page.click('[data-testid=compare-dialog] button:has-text("Close")');
  check(sql(`SELECT count(*) AS n FROM audit_logs WHERE action = 'READ' AND table_name = 'imaging_instances'`)[0].n >= 2, 'both image views were audited by the server (the existing imaging audit)');

  // 3. dictation states, structuring failure + retry, draft, review warnings, correction
  check((await page.getAttribute('[data-testid=dictation]', 'data-phase')) === 'ready' && await page.locator('[data-testid=structure]').count() === 0, 'dictation: ready, "Make the note" is not offered with nothing dictated');
  const size0 = page.viewportSize(); check(!(await page.isVisible('[data-testid=review-sign]')), 'desktop, before a note: nothing to sign is offered');
  await page.setViewportSize({ width: 1000, height: 900 });   // where the bar stands before a note; with the assistant its line holds the next step, and there is no bar yet
  if (await page.getByTestId('assistant').count()) check(!(await page.isVisible('[data-testid=actions]')) && await page.isDisabled('[data-testid=review-sign]'), 'before a note: no bar, and nothing can be signed');
  else check(await page.isDisabled('[data-testid=review-sign]') && /press “Make the note”/.test(await page.innerText('[data-testid=blocked-reason]')), 'Review & sign disabled, with the reason');
  await page.setViewportSize(size0); await page.waitForSelector('.margin #tx');
  if (!DRAFTS) check(!(await menuItems(page, 'visit-menu')).some((x) => x.id === 'save-exit' && !x.off), 'Save & exit is not offered (the server cannot keep a physician draft) rather than pretending to save');
  await page.route('**/spoken-words', (r) => r.abort());   // no connection: these words cannot be kept (words_saved_real.js: when they can)
  await page.fill('#tx', HEDGED);
  check((await page.getAttribute('[data-testid=dictation]', 'data-phase')) === 'paused', 'dictation: text present, not recording = Paused');
  check(/Not saved on the server/.test(await page.innerText('[data-testid=unsaved]')), 'unsaved dictation is announced as not saved');
  await page.unroute('**/spoken-words');
  let n = 0; await apiRoute(/\/api\/encounters\/[^/]+\/process$/, async (route) => { n++; if (n === 1) return route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: { scribe_error: 'overloaded', message: 'The structuring service is busy.', retryable: true } }) }); return route.continue(); });
  await page.click('[data-testid=structure]'); await page.waitForSelector('[data-testid=gen-failed]');
  check((await page.inputValue('#tx')) === HEDGED && (await page.getAttribute('[data-testid=dictation]', 'data-phase')) === 'failed', 'structuring failed: dictation kept, state Failed, nothing signed');
  check(status(E1).status !== 'signed' && sql(`SELECT count(*) AS n FROM notes WHERE encounter_id = ${lit(E1)} AND kind = 'ai_draft'`)[0].n === 0, 'a failed request stored nothing');
  await shot(page, 'x_processing_failure');
  await page.click('text=Try again'); await page.waitForSelector('[data-testid=review]');
  check(await page.locator('[data-testid=gen-failed]').count() === 0, 'retry makes the draft; the failure banner is gone');
  // Wait for the settled state and read it in ONE page evaluation: after the save the screen briefly shows "Checking your latest edit with the server..." as the
  // (also blocking) reason, so separate reads could see that transient text. The assertions themselves are unchanged.
  const settled = await page.waitForFunction(() => {
    const r = document.querySelector('[data-testid=blocked-reason]')?.textContent || '', st = document.querySelector('[data-testid=save-state]')?.getAttribute('data-s') ?? null;
    return /to resolve/.test(r) && [null, 'saved'].includes(st) ? { why: r, dis: document.querySelector('[data-testid=review-sign]')?.disabled === true, open: document.querySelectorAll('[data-testid=review-item][data-open=true]').length } : false;
  }, null, { timeout: 20000 }).then((h) => h.jsonValue());
  const open1 = settled.open;
  check(settled.open >= 1 && /to resolve/.test(settled.why) && settled.dis, `the hedged dictation raises ${settled.open} review item(s); signing blocked, with the count (reason "${settled.why}", sign disabled ${settled.dis})`);
  check((await page.getAttribute('[data-testid=dictation]', 'data-phase')) === 'review', 'state: Awaiting review');
  check((await page.innerText('[data-testid=review]')).includes('possible'), 'the review item shows the dictated words');
  await shot(page, '3_unresolved_clinical_warning');
  // correction: editing never clears a warning
  await page.fill('#f-assessment_text', 'Nuclear cataract OS, mild; glaucoma stable per IOP');
  check((await page.locator('[data-testid=review-item][data-open=true]').count()) === open1, 'editing text does not resolve the warning');
  await page.locator('#f-assessment_text ~ details summary').first().click();
  check(/Edited by you/.test(await page.innerText('.ap')), 'source of an edited field: "Edited by you", with what the draft said');
  // stale: a newer draft appears on the server (another window re-structured)
  await api(`/encounters/${E1}/process`, { token: prov, body: { transcript: HEDGED + ' Cornea OU clear.' } });
  if (DRAFTS) {   // with server drafts the next save (or the background check) meets the newer AI draft first: conflict, nothing saved to it, nothing signable
    await page.fill('#f-plan_text', 'plan typed after a newer draft appeared');
    await page.waitForSelector('[data-testid=conflict]', { timeout: 30000 });
    check(status(E1).status !== 'signed' && await page.isDisabled('[data-testid=review-sign]') && /newer AI draft/.test(await page.innerText('[data-testid=conflict]')), 'stale draft: newer AI draft detected, nothing signed, signing blocked until the physician loads it');
    await page.click('[data-testid=load-theirs]'); await page.waitForSelector('[data-testid=rescued]');
  } else {
  await confirmAll(page);
  check(await page.isEnabled('[data-testid=review-sign]'), 'all items confirmed: Review & sign enabled');
  await page.click('[data-testid=review-sign]'); await pressSign(page);
  await page.waitForSelector('[data-testid=sign-stale]');
  check(status(E1).status !== 'signed' && /Load latest/.test(await page.innerText('[data-testid=sign-stale]')), 'stale draft: server refused, nothing signed, explicit "Load latest draft"');
  check(await page.isDisabled('[data-testid=review-sign]') && /newer draft/.test(await page.innerText('[data-testid=blocked-reason]')), 'signing stays blocked until the newer draft is loaded');
  await page.click('[data-testid=load-latest]'); await page.waitForSelector('[data-testid=rescued]');
  check((await page.innerText('[data-testid=rescued]')).includes('assessment text') && !(await page.inputValue('#f-assessment_text')).includes('glaucoma stable'), 'newer draft loaded; the physician\'s earlier correction is listed, NOT merged or silently applied');
  }
  check((await page.locator('[data-testid=review-item][data-open=true]').count()) >= 1, 'review items are open again on the new draft (nothing carried over)');
  // 4. sign rejection (server 422), then success; duplicate click
  await confirmAll(page);
  await shot(page, '2_draft_ready_for_review');
  await apiRoute(/\/api\/encounters\/[^/]+\/sign$/, (route) => route.fulfill({ status: 422, contentType: 'application/json', body: JSON.stringify({ detail: { problems: ['resolve before signing: example server refusal'] } }) }), 1);
  await page.click('[data-testid=review-sign]'); await pressSign(page); await page.waitForSelector('[data-testid=sign-rejected]');
  check(/example server refusal/.test(await page.innerText('[data-testid=sign-rejected]')) && status(E1).status !== 'signed' && !(await page.locator('[data-testid=signed-banner]').count()), 'server refusal shown with its reason; no success shown; still unsigned');
  // the refusal keeps the note NOT ready (it used to go back to "Ready to sign"); with nothing to change, the physician asks for a re-check explicitly
  check(await page.isDisabled('[data-testid=review-sign]') && await page.locator('[data-testid=ready]').count() === 0 && /server problem/.test(await page.innerText('[data-testid=blocked-reason]')), 'after the refusal: not ready, the action bar names the server problem');
  await page.click('[data-testid=recheck]'); await page.waitForSelector('[data-testid=ready]');
  const before = posts('/sign');
  await page.click('[data-testid=review-sign]');
  await page.waitForSelector('[data-testid=confirm-sign][aria-disabled=false]'); await page.waitForTimeout(800);   // as pressSign
  await page.dblclick('[data-testid=confirm-sign]');
  await page.waitForSelector('[data-testid=signed-banner]');
  check(posts('/sign') - before === 1, 'double-clicking Sign sends ONE signature request');
  const s = status(E1);
  check(s.status === 'signed' && s.claims == 1 && s.signed_notes == 1, 'the server signed once: one signed note, one claim');
  check(await page.locator('#f-assessment_text').count() === 0 && await page.locator('[data-testid=signed-note]').count() === 1 && !(await menuItems(page, 'visit-menu')).some((x) => x.id === 'save-exit'), 'signed record is read-only, no Save & exit');
  await shot(page, '6_signed_encounter');
  await page.reload(); await page.waitForSelector('[data-testid=signed-note]');
  check(await page.locator('#f-assessment_text').count() === 0 && /Signed/.test(await page.innerText('[data-testid=actions]')), 'reload: still signed, read-only, from the server');
  const again = await api(`/encounters/${E1}/sign`, { token: prov, ok: false, body: { draft_version: 1, findings: {}, billing: { visit_code: { code: '92014', description: 'x', modifiers: [] }, procedures: [], diagnostics: [], icd10_codes: [], ncci_flags: [] } } });
  check(again.status === 409 || again.status === 422 || again.status === 404, 'the server refuses a second signature on a signed visit (' + again.status + ')');

  // 5. missing intake, then rapid switching and late answers
  await open(page, E2);
  const strip2 = async () => await page.innerText('[data-testid=strip]') + '\n' + await page.innerText('[data-testid=facts]');
  check((await strip2()).includes('Not finished by the technician') && (await page.innerText('[data-testid=status]')) === 'Intake not finished', 'missing intake is visible and says so');
  check(!/\d\/\d\d/.test(await strip2()) && /not recorded/.test(await strip2()), 'no measurement is invented for the missing intake');
  await page.reload(); await page.waitForSelector('[data-testid=intake-missing]');
  check(sql(`SELECT intake_done_at FROM encounters WHERE encounter_id = ${lit(E2)}`)[0].intake_done_at === null, 'reload does not complete the intake');
  await shot(page, '5_missing_technician_intake');
  // late process answer stays on its own patient: delay it, leave for the other patient
  let release; const gate = new Promise((r) => (release = r));
  await apiRoute(/\/api\/encounters\/[^/]+\/process$/, async (route) => { await gate; try { await route.continue(); } catch {} }, 1);
  await page.fill('#tx', 'Lids OU normal. Assessment: blepharitis OU. Plan: lid hygiene, return 3 months.');
  await page.click('[data-testid=structure]');
  const said = await page.inputValue('#tx'); await page.click('#tx'); await page.keyboard.type('k1');      // read-only, not disabled: letters typed there must not become shortcuts (K = another patient)
  check(!await page.isEditable('#tx') && await page.inputValue('#tx') === said && page.url().includes(E2) && /Making the note/.test(await page.innerText('[data-testid=structure]')), 'while the draft is being made the dictation is locked (a late answer cannot overwrite typing)');
  await page.goto(`${WEB}/visit?id=${E1}`); await page.waitForSelector('[data-testid=workspace]'); release();
  await page.waitForTimeout(800);
  check((await page.textContent('[data-testid=patient-name]')).includes('Ada') && !(await page.content()).includes('blepharitis'), 'rapid switch: the late answer for the other patient never shows on this chart');
  await page.close();

  // 6. the session ends while a visit is unsigned. The app may notice by itself (background check) before the physician clicks, or at the
  // click; both are legitimate. What must hold either way: the session is revoked, the old token cannot sign, nothing is signed, no claim
  // is made, and the screen ends up signed out.
  const p3 = await uiLogin(browser, 'provider@demo.example');
  await open(p3, E3); await p3.fill('#tx', ROUTINE); await p3.click('[data-testid=structure]'); await p3.waitForSelector('[data-testid=review]');
  const tok = await p3.evaluate(() => sessionStorage.getItem('token'));
  const claims0 = sql(`SELECT count(*) AS n FROM billing_claims`)[0].n;
  await api('/auth/logout-all', { method: 'POST', token: tok });
  check(sql(`SELECT count(*) AS n FROM auth_sessions s JOIN users u USING (user_id) WHERE u.email = ${lit(users['provider@demo.example'])} AND s.revoked_at IS NULL`)[0].n === 0, 'session expiry: every session of this user is revoked in the database');
  const direct = await api(`/encounters/${E3}/sign`, { token: tok, ok: false, body: { draft_version: 1, findings: {}, billing: { visit_code: { code: '92014', description: 'x', modifiers: [] }, procedures: [], diagnostics: [], icd10_codes: [], ncci_flags: [] } } });
  check(direct.status === 401, 'session expiry: the old token cannot sign (HTTP ' + direct.status + ')');
  let how = 'background check';
  for (let i = 0; i < 60 && !/ended=1/.test(p3.url()); i++) {   // the screen may already be on its way to sign-in; if not, the physician tries to sign
    if (await p3.locator('[data-testid=review-sign]').isEnabled().catch(() => false)) { how = 'sign attempt'; await p3.click('[data-testid=review-sign]', { timeout: 2000 }).catch(() => {}); await p3.click('[data-testid=confirm-sign]', { timeout: 2000 }).catch(() => {}); }
    await p3.waitForTimeout(500);
  }
  check(/ended=1/.test(p3.url()), `session expiry: the screen reached the signed-out state (noticed by: ${how})`);
  check(await p3.locator('text=Your session ended').count() === 1 && await p3.locator('[data-testid=workspace]').count() === 0, 'session expiry: sign-in page explains it; no clinical content left on screen');
  check(status(E3).status !== 'signed' && status(E3).signed_notes == 0 && sql(`SELECT count(*) AS n FROM billing_claims`)[0].n === claims0, 'session expiry: no signed note, no new claim');
  await p3.close();

  // 7. classic view is still there, and the legacy page needs nothing from the workspace
  const p4 = await uiLogin(browser, 'provider@demo.example');
  await p4.goto(`${WEB}/visit?id=${E3}&view=classic`); await p4.waitForSelector('.card.banner'); await p4.waitForSelector('.signbar');   // the stored draft arrives after the banner
  check(await p4.locator('[data-testid=workspace]').count() === 0 && await p4.locator('text=Full chart').count() === 1 && await p4.locator('.signbar').count() === 1, 'classic view still opens with &view=classic, with its stored draft and Review & Sign');
  await p4.click('[data-testid=to-workspace]'); await p4.waitForSelector('[data-testid=note]');
  await p4.getByTestId('visit-menu').click(); await p4.click('text=Use the old visit screen'); await p4.waitForSelector('.signbar');
  check(sql(`SELECT count(*) AS n FROM notes WHERE encounter_id = '${E3}' AND kind = 'ai_draft'`)[0].n == 1 && p4.url().includes(E3), 'one press to the new screen and one press back, the same visit with the same draft');
  await p4.close();


  // 7b. interaction counts (clicks and typed keys by the physician, from the page itself). Dictation is typed here only as a stand-in
  // for speaking, so the typing of the dictation text is NOT counted; automation time is not physician time and no time claim is made.
  const count = async (p) => { await p.evaluate(() => { window.__c = { clicks: 0, keys: 0 }; document.addEventListener('click', () => window.__c.clicks++, true); document.addEventListener('keydown', (e) => { if (!['Shift', 'Control', 'Alt', 'Meta'].includes(e.key)) window.__c.keys++; }, true); }); };
  const read = (p) => p.evaluate(() => window.__c);
  const pc = await uiLogin(browser, 'provider@demo.example');
  await open(pc, E5); await pc.fill('#tx', ROUTINE); await count(pc);
  // the scans (and the dictation box) are the same elements before the note, with it and after signing: nothing is loaded or typed twice
  const mark = (s) => pc.evaluate((q) => { document.querySelector(q).__same = true; }, s), same = (s) => pc.evaluate((q) => !!document.querySelector(q)?.__same, s);
  await mark('[data-testid=imaging]'); await mark('#tx');
  await pc.click('[data-testid=structure]'); await pc.waitForSelector('[data-testid=review]');
  check(await same('[data-testid=imaging]') && await same('#tx') && await pc.locator('.margin [data-testid=context]').count() === 1 && await pc.locator('[data-testid=context]').count() === 1, 'with the note: scans and dictation stay as they were, the last visit moved beside it, once');
  await pc.click('[data-testid=review-sign]'); await pressSign(pc); await pc.waitForSelector('[data-testid=signed-banner]');
  check(await same('[data-testid=imaging]'), 'after signing the scans are still the same panel');
  const routine = await read(pc);
  await open(pc, E6); await pc.fill('#tx', HEDGED); await count(pc);
  await pc.click('[data-testid=structure]'); await pc.waitForSelector('[data-testid=review]');
  await pc.locator('#f-assessment_text').click(); await pc.keyboard.type(' mild', { delay: 5 });
  await confirmAll(pc);
  await pc.click('[data-testid=review-sign]'); await pressSign(pc); await pc.waitForSelector('[data-testid=signed-banner]');
  const exception = await read(pc);
  console.log(`MEASURED interaction counts (not physician time): routine visit, nothing flagged = ${routine.clicks} clicks, ${routine.keys} keys; visit with one flagged item and one typed correction = ${exception.clicks} clicks, ${exception.keys} keys`);
  check(routine.clicks === 3 && routine.keys === 0, 'routine flow: Finish, Review & sign, Sign = 3 clicks, 0 keys (dictation excluded)');
  await pc.close();

  // 7c. ordinary but long values ("20/100 -2") never touch the next number, at any size; turning the tablet rebuilds nothing; a missed
  // follow-up looks missed; the visits before the last one are one click away
  const prov2 = await apiLogin('provider@demo.example'), G = await mk('Greta'); let Gx;   // step 6 ended every session of this physician
  for (const [day, od] of [['2026-03-02', 14], ['2026-06-01', 17], [undefined, 21]]) {
    const v = await api('/encounters', { token: prov2, body: { patient_id: G.patient_id, date_of_service: day, chief_complaint: 'glaucoma check' } }); Gx = v.encounter_id;
    await intake(Gx, { va_sc_od: '20/100 -2', va_sc_os: '20/400 +1', va_cc_od: '20/100 -2', va_cc_os: 'CF 3 FT', iop_od: od, iop_os: 31 });
    if (day) { const n = await api(`/encounters/${Gx}/process`, { token: prov2, body: { transcript: ROUTINE.replace('1 year', '2 months') } }); await api(`/encounters/${Gx}/sign`, { token: prov2, body: { draft_version: n.draft_version, findings: n.findings, billing: n.billing, medications: n.medications, follow_up: n.follow_up } }); }
  }
  const pg = await uiLogin(browser, 'provider@demo.example'); await open(pg, Gx); await pg.fill('#tx', 'words not yet a note');
  await pg.evaluate(() => { for (const q of ['[data-testid=imaging]', '[data-testid=patient-header]', '[data-testid=context]']) document.querySelector(q).__same = true; });
  for (const [width, height] of [[1440, 900], [1280, 800], [1180, 820], [1100, 700], [820, 1180], [390, 844]]) {
    await pg.setViewportSize({ width, height }); await pg.waitForTimeout(150);
    const bad = await pg.evaluate(() => { const out = [];   // every value against its own cell and its card, and any two values against each other
      const R = [...document.querySelectorAll('.eyecard b, .eyecard .missing')].map((b) => { const g = document.createRange(); g.selectNodeContents(b); const t = g.getBoundingClientRect(), c = b.closest('.eyecard').getBoundingClientRect(); if (t.right > c.right + 1) out.push(b.textContent + ' leaves its card'); return [b.textContent, t]; });
      R.forEach(([x, a], i) => R.slice(i + 1).forEach(([y, b]) => { if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom) out.push(`${x} touches ${y}`); }));
      if (document.documentElement.scrollWidth > innerWidth + 1) out.push('page scrolls sideways'); return [R.length, out]; });
    check(bad[0] === 6 && !bad[1].length, `${width} px: vision and pressure of both eyes stand apart` + (bad[1].length ? ': ' + bad[1].join('; ') : ''));
  }
  check(await pg.evaluate(() => ['[data-testid=imaging]', '[data-testid=patient-header]', '[data-testid=context]'].every((q) => document.querySelector(q)?.__same)) && (await pg.inputValue('#tx')) === 'words not yet a note', 'turning the tablet keeps the same page: scans not loaded again, dictated words kept');
  await pg.setViewportSize({ width: 1440, height: 900 });
  check(/^was due /.test(await pg.innerText('[data-testid=context] .late >> nth=0')), 'a follow-up nobody booked and that has passed says "was due"');
  check(/\+4 from 17/.test(await pg.innerText('[data-testid=strip]')) && /Compared with Jun 1/.test(await pg.innerText('[data-testid=facts]')), 'numbers are compared with the visit just before');
  await pg.click('[data-testid=context] summary:has-text("Earlier visits")'); check(/Mar 2/.test(await pg.innerText('[data-testid=context] details:has(summary:has-text("Earlier visits"))')), 'the visits before the last one open from the same place');
  await shot(pg, '7c_long_values');
  await pg.click('[data-testid=structure]'); await pg.waitForSelector('[data-testid=review]');
  check(await pg.locator('.recalls .late').count() >= 1 && /^was due /.test(await pg.innerText('.recalls .late >> nth=0')), 'with the note the missed follow-up still says "was due", beside its tick box');
  const mid = await api('/encounters', { token: prov2, body: { patient_id: G.patient_id, date_of_service: '2026-04-15', chief_complaint: 'left unsigned' } });
  await open(pg, mid.encounter_id);
  check(/newer visit was signed on Jun 1/.test(await pg.innerText('[data-testid=newer-visit]')) && /Mar 2/.test(await pg.innerText('[data-testid=context] .last')), 'a visit left unsigned is compared with the one before it and says that a newer one was signed');
  await pg.close();

  // 8. responsive layouts (no horizontal scrolling, key controls reachable) + screenshots
  for (const [name, vp] of [['desktop_1568x1003', [1568, 1003]], ['desktop_1366x768', [1366, 768]], ['ipad_landscape_1194x834', [1194, 834]], ['ipad_portrait_834x1194', [834, 1194]], ['zoom200_720x500', [720, 500]]]) {
    const p = await uiLogin(browser, 'provider@demo.example', { width: vp[0], height: vp[1] });
    await open(p, E4); if (!(await p.locator('[data-testid=review]').count())) check(await p.isVisible('.paper [data-testid=context]') && await p.isVisible('[data-testid=dict-toggle]'), `${name}: before the note, what came before and the dictation button are on the page`);
    await p.fill('#tx', ROUTINE); await p.click('[data-testid=structure]'); await p.waitForSelector('[data-testid=review]');
    check(await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${name}: no horizontal scrolling`);
    check(await p.isVisible('[data-testid=actions]') && await p.isVisible('[data-testid=review-sign]'), `${name}: action bar and sign button visible`);
    check(await p.locator('[data-testid=context]').count() === 1 && await p.isVisible('[data-testid=context]') && await p.isVisible('[data-testid=imaging]'), `${name}: the last visit and the scans are on the page, not behind a button`);
    check(await p.evaluate(() => { const a = document.querySelector('[data-testid=actions]').getBoundingClientRect(), n = document.querySelector('nav.side').getBoundingClientRect(); return a.bottom <= n.top || a.left >= n.right; }), `${name}: the sign bar does not cover the menu`);
    await shot(p, name); await p.close();
  }
  await browser.close();
  console.log('ALL OK');
})().catch((e) => { console.error(e); process.exit(1); });
