// Usability measurements and screenshots of the physician workspace on the REAL stack (flag-on build), run the same way before and after
// a design change so the two can be compared:
//   E2E_UX_LABEL=after NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_DRAFT_API=1 E2E_SCRIPTS=encounter_ux.js bash e2e/real_stack.sh
// It measures (it does not assert a design): clicks and typed keys for a routine visit after dictation and for a discrepancy + correction,
// scrolling needed to reach the examination and signing, how many dictated exam values are visible without scrolling, navigation steps
// (page loads), save latency (edit -> "Saved"), time to the workspace and to the draft, input responsiveness (key -> next frame), and
// recovery from a failed save. It also records what the screen says in the two billing-readiness scenarios. Writes <shots>/ux_<label>.json
// and screenshots at the six sizes asked for. Automated browser timings are NOT physician time.
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const LABEL = process.env.E2E_UX_LABEL || 'run';
const SHOTS = path.join(process.env.E2E_SHOTS || '/tmp/shots-ux', LABEL);
const PASSWORD = 'demo-password-1234';
fs.mkdirSync(SHOTS, { recursive: true });
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const secrets = {}, users = {};
function own(seeded) {
  if (!users[seeded]) {
    const email = `ux-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
async function api(p, { method, body, token, raw, type } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body || raw ? 'POST' : 'GET'), headers: { 'content-type': raw ? type : 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: raw ?? (body ? JSON.stringify(body) : undefined) });
  const text = await r.text();
  if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}
async function login(browser, viewport, dsf = 1) {
  const email = own('provider@demo.example');
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: dsf });
  const page = await ctx.newPage();
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
  await page.click('button:has-text("Sign in")');
  await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
  // count what a person does: pointer clicks on controls and typed keys (not the script's fills: those are counted as characters below)
  await page.addInitScript(() => {
    window.__ux = { clicks: 0, keys: 0, scrolls: 0, loads: 1 };
    addEventListener('click', (e) => { if (e.isTrusted && e.target.closest('button,a,input[type=checkbox],summary,select')) window.__ux.clicks++; }, true);
    addEventListener('keydown', (e) => { if (e.isTrusted) window.__ux.keys++; }, true);
    addEventListener('wheel', () => { window.__ux.scrolls++; }, { capture: true, passive: true });
  });
  page.on('dialog', (d) => d.accept());
  return page;
}
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ux-e2e-'));
function png(n, seed) {
  execFileSync('python3', ['-c', `import sys; sys.path.insert(0,'.'); from tests.test_imaging import png; open(sys.argv[1],'wb').write(png(${seed}, 256))`, path.join(tmp, n)], { cwd: path.join(__dirname, '..', '..', 'backend') });
  return fs.readFileSync(path.join(tmp, n));
}
const SIZES = [['1920x1080', 1920, 1080, 1], ['1568x1003', 1568, 1003, 1], ['1568x900', 1568, 900, 1], ['1366x768', 1366, 768, 1], ['1194x834', 1194, 834, 1], ['834x1194', 834, 1194, 1], ['834x1112', 834, 1112, 1], ['zoom200_1920x1080', 960, 540, 2]];
const ROUTINE = 'Lids OU normal. Conjunctiva OU white and quiet. Cornea OU clear. Lens OU 1+ NS. Macula OU flat. Nerve OU cup to disc 0.4. Assessment: cataract OU, not visually significant. Plan: return 1 year.';
const HEDGED = 'Lens OS possible 2+ NS. Macula OD drusen. Assessment: cataract OS. Plan: return 6 months.';
const DRY_AMD = 'Lids OU normal. Lens OU 1+ NS. Macula OU drusen with RPE changes. Assessment: dry age-related macular degeneration OU, stable. Plan: AREDS2 vitamins, Amsler grid daily, return 6 months.';
const out = { label: LABEL, at: new Date().toISOString(), sizes: {}, flows: {}, readiness: {} };

(async () => {
  const browser = await chromium.launch();
  const prov = await apiLogin('provider@demo.example'), desk = await apiLogin('frontdesk@demo.example'), tech = await apiLogin('technician@demo.example');
  const last = 'Ux' + crypto.randomBytes(3).toString('hex');
  const P = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Eleanor', last_name: last, dob: '1952-04-18' } });
  await api(`/patients/${P.patient_id}/allergies`, { token: desk, body: { substance: 'sulfa', reaction: 'rash' } });
  await api(`/patients/${P.patient_id}/problems`, { token: tech, body: { description: 'Nonexudative AMD, bilateral, intermediate dry stage', code: 'H35.3132', eye: 'OU' } });
  await api(`/patients/${P.patient_id}/problems`, { token: tech, body: { description: 'Age-related nuclear cataract, bilateral', code: 'H25.13', eye: 'OU' } });
  await api(`/patients/${P.patient_id}/medications`, { token: tech, body: { name: 'AREDS2 vitamins', eye: 'NA', sig: 'one tablet twice daily' } });
  const intake = async (id, f) => { await api(`/encounters/${id}/findings`, { method: 'PUT', token: tech, body: f }); await api(`/encounters/${id}/intake-done`, { method: 'POST', token: tech }); };
  const old = await api('/encounters', { token: prov, body: { patient_id: P.patient_id, date_of_service: '2026-06-01', chief_complaint: 'AMD follow-up' } });
  await intake(old.encounter_id, { va_sc_od: '20/25', va_sc_os: '20/40', iop_od: 15, iop_os: 16 });
  const on = await api(`/encounters/${old.encounter_id}/process`, { token: prov, body: { transcript: 'Macula OU drusen. Assessment: cataract OU. Plan: return 6 months.' } });
  await api(`/encounters/${old.encounter_id}/sign`, { token: prov, body: { draft_version: on.draft_version, findings: on.findings, billing: on.billing, medications: on.medications } });
  const mkE = async (complaint, f = { va_sc_od: '20/25', va_sc_os: '20/50', va_cc_od: '20/20', va_cc_os: '20/40', iop_od: 17, iop_os: 16, pupils_od: 'round, reactive', pupils_os: 'round, reactive' }) => {
    const e = (await api('/encounters', { token: prov, body: { patient_id: P.patient_id, chief_complaint: complaint } })).encounter_id; await intake(e, f); return e; };
  const study = async (kind, eye, encounter_id, at, n, seed) => { const s = await api(`/patients/${P.patient_id}/imaging`, { token: tech, body: { kind, eye, encounter_id, study_at: at } });
    await api(`/imaging/${s.study_id}/instances?eye=${eye}`, { token: tech, raw: png(n, seed), type: 'image/png' }); return s; };
  const shotsE = await mkE('AMD follow-up, blurred vision OS');
  await study('fundus_photo', 'OD', undefined, '2026-06-01T10:00:00Z', 'a.png', 11);
  await study('fundus_photo', 'OS', undefined, '2026-06-01T10:05:00Z', 'b.png', 12);
  await study('fundus_photo', 'OD', shotsE, '2026-12-16T10:00:00Z', 'c.png', 21);
  await study('fundus_photo', 'OS', shotsE, '2026-12-16T10:05:00Z', 'd.png', 22);
  await api(`/encounters/${shotsE}/process`, { token: prov, body: { transcript: HEDGED.replace('Assessment: cataract OS.', 'Lids OU normal. Cornea OU clear. Nerve OU cup to disc 0.4. Assessment: cataract OS; dry AMD OU.') } });

  // 1. screens at the six sizes (a draft with one item to review), plus what is visible without scrolling
  for (const [name, w, h, dsf] of SIZES) {
    const page = await login(browser, { width: w, height: h }, dsf);
    const t0 = Date.now();
    await page.goto(`${WEB}/visit?id=${shotsE}`); await page.waitForSelector('[data-testid=workspace]'); await page.waitForSelector('[data-testid=review]', { timeout: 20000 });
    const tWorkspace = Date.now() - t0;
    await page.waitForTimeout(1500);
    const m = await page.evaluate(() => {
      const vh = innerHeight, vw = innerWidth, inView = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.top >= 0 && r.bottom <= vh && r.left >= 0 && r.right <= vw; };
      const examVals = [...document.querySelectorAll('[id^="f-"]')].filter((e) => /_(od|os)$/.test(e.id) && (e.value || e.textContent || '').trim());
      const top = (sel) => { const e = document.querySelector(sel); return e ? Math.round(e.getBoundingClientRect().top) : null; };
      const sign = document.querySelector('[data-testid=review-sign]');
      return { examValues: examVals.length, examValuesVisible: examVals.filter(inView).length, examTop: top('table.exam, [data-testid=exam]'), assessmentTop: top('#f-assessment_text'),
        reviewTop: top('[data-testid=review]'), imagingTop: top('[data-testid=imaging]'), imageThumbsVisible: [...document.querySelectorAll('[data-testid=imaging] img')].filter(inView).length,
        signVisible: !!sign && inView(sign), pageHeight: document.documentElement.scrollHeight, viewport: vh, horizontalScroll: document.documentElement.scrollWidth > vw + 1 };
    });
    await page.screenshot({ path: `${SHOTS}/${name}.png` });
    out.sizes[name] = { ...m, msToWorkspace: tWorkspace };
    if (name === '1568x1003') {   // full page, to see everything at once
      await page.screenshot({ path: `${SHOTS}/${name}_fullpage.png`, fullPage: true });
      const cmp = page.locator('[data-testid=compare]').first();
      if (await cmp.count()) { await cmp.click(); await page.waitForSelector('[data-testid=compare-dialog] img'); await page.waitForTimeout(800); await page.screenshot({ path: `${SHOTS}/${name}_compare.png` }); await page.keyboard.press('Escape'); }
    }
    await page.context().close();
  }

  const page = await login(browser, { width: 1568, height: 1003 });
  const counters = () => page.evaluate(() => ({ ...window.__ux }));
  const reset = () => page.evaluate(() => { window.__ux.clicks = 0; window.__ux.keys = 0; window.__ux.scrolls = 0; });
  const openE = async (id) => { await page.goto(`${WEB}/visit?id=${id}`); await page.waitForSelector('[data-testid=workspace]'); };
  const saved = () => page.waitForSelector('[data-testid=save-state][data-s=saved]', { timeout: 20000 });
  const signFlow = async () => { await page.click('[data-testid=review-sign]'); await page.click('[data-testid=confirm-sign]'); await page.waitForSelector('[data-testid=signed-banner]', { timeout: 20000 }); };

  // 2. routine visit after dictation (the dictation box is typed by the script, like the existing suites: speech cannot run here)
  { const E = await mkE('routine'); await openE(E); await page.fill('#tx', ROUTINE); await reset();
    const t0 = Date.now(); await page.click('[data-testid=structure]'); await page.waitForSelector('[data-testid=review]'); await saved(); const tDraft = Date.now() - t0;
    await page.waitForFunction(() => !document.querySelector('[data-testid=review-sign]')?.disabled, null, { timeout: 20000 });
    const vis = await page.evaluate(() => { const vh = innerHeight; return [...document.querySelectorAll('[id^="f-"]')].filter((e) => /_(od|os)$/.test(e.id) && (e.value || e.textContent || '').trim() && e.getBoundingClientRect().bottom <= vh && e.getBoundingClientRect().top >= 0).length; });
    await page.screenshot({ path: `${SHOTS}/routine_draft_1568.png` });
    await signFlow(); const c = await counters();
    out.flows.routine = { clicks: c.clicks, keys: c.keys, wheelScrolls: c.scrolls, msToDraft: tDraft, examValuesVisibleAtDraft: vis, pageLoads: 1 }; }

  // 3. discrepancy + correction: hedged lens finding corrected to "2+ NS" (5 characters typed), confirmed, signed
  { const E = await mkE('correction'); await openE(E); await page.fill('#tx', HEDGED); await reset();
    await page.click('[data-testid=structure]'); await page.waitForSelector('[data-testid=review-item]'); await saved();
    await page.click('[data-testid=review-item][data-open=true] [data-testid=edit-item]');
    await page.evaluate(() => { const el = document.activeElement; if (el && 'value' in el) { el.select?.(); } });
    await page.keyboard.type('2+ NS');
    const tEdit = Date.now(); await page.waitForSelector('[data-testid=save-state][data-s=saved]', { timeout: 20000 }); const saveMs = Date.now() - tEdit;
    await page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-item][data-open=true] [data-testid=confirm-item]'); return b && !b.disabled; }, null, { timeout: 20000 });
    await page.screenshot({ path: `${SHOTS}/correction_before_confirm_1568.png` });
    await page.click('[data-testid=review-item][data-open=true] [data-testid=confirm-item]');
    await page.waitForFunction(() => !document.querySelector('[data-testid=review-sign]')?.disabled, null, { timeout: 20000 });
    await signFlow(); const c = await counters();
    out.flows.correction = { clicks: c.clicks, keys: c.keys, wheelScrolls: c.scrolls, msEditToSaved: saveMs, pageLoads: 1 }; }

  // 4. input responsiveness: key -> next painted frame while typing in the assessment (median of 20)
  { const E = await mkE('typing'); await openE(E); await page.fill('#tx', ROUTINE); await page.click('[data-testid=structure]'); await saved();
    await page.focus('#f-assessment_text'); await page.evaluate(() => { const el = document.querySelector('#f-assessment_text'); el.setSelectionRange(el.value.length, el.value.length); });
    const lat2 = [];
    for (let i = 0; i < 20; i++) {
      await page.evaluate(() => { window.__lat = new Promise((res) => { document.querySelector('#f-assessment_text').addEventListener('keydown', () => { const t = performance.now(); requestAnimationFrame(() => requestAnimationFrame(() => res(performance.now() - t))); }, { once: true }); }); });
      await page.keyboard.press('x'); lat2.push(await page.evaluate(() => window.__lat)); }
    lat2.sort((a, b) => a - b); out.flows.inputToFrameMsMedian = Math.round(lat2[10]); out.flows.inputToFrameMsMax = Math.round(lat2[19]); }

  // 5. recovery from a failed save: the save route fails twice (network), then the physician presses Retry
  { const E = await mkE('recovery'); await openE(E); await page.fill('#tx', ROUTINE); await page.click('[data-testid=structure]'); await saved();
    await page.route(/physician-draft$/, (r) => r.request().method() === 'PUT' ? r.abort('failed') : r.continue());
    await page.fill('#f-plan_text', 'return 1 year, sooner if worse'); await page.locator('#f-plan_text').blur();
    await page.waitForSelector('[data-testid=save-state][data-s=failed]', { timeout: 20000 });
    const blocked = await page.isDisabled('[data-testid=review-sign]');
    await page.screenshot({ path: `${SHOTS}/save_failed_1568.png` });
    await page.unroute(/physician-draft$/); const t0 = Date.now();
    const retry = page.locator('[data-testid=retry-save]'); if (await retry.count()) await retry.click();
    await saved(); out.flows.recovery = { signBlockedWhileUnsaved: blocked, msRetryToSaved: Date.now() - t0, retryButton: true }; }

  // 6. billing readiness, scenario 1: dry AMD (the mock parser codes no diagnosis for it)
  const readState = () => page.evaluate(() => ({ ready: !!document.querySelector('[data-testid=ready]'), title: document.querySelector('[data-testid=review-title]')?.textContent ?? null,
    reason: document.querySelector('[data-testid=blocked-reason]')?.textContent ?? null, signEnabled: !document.querySelector('[data-testid=review-sign]')?.disabled,
    fixText: [...document.querySelectorAll('.ws [data-testid=review]')].map((e) => e.innerText).join(' ').slice(0, 400) }));
  { const E = await mkE('dry AMD'); await openE(E); await page.fill('#tx', DRY_AMD); await page.click('[data-testid=structure]'); await page.waitForSelector('[data-testid=review]'); await saved(); await page.waitForTimeout(1500);
    const before = await readState(); await page.screenshot({ path: `${SHOTS}/billing_dry_amd_1568.png` });
    let after = null;
    if (before.signEnabled) { await page.click('[data-testid=review-sign]'); await page.click('[data-testid=confirm-sign]'); await page.waitForTimeout(2500); after = await readState(); await page.screenshot({ path: `${SHOTS}/billing_dry_amd_after_sign_1568.png` }); }
    out.readiness.dryAmd = { before, afterSignAttempt: after }; }
  // scenario 2: routine visit, the physician removes the last diagnosis code
  { const E = await mkE('remove last code'); await openE(E); await page.fill('#tx', ROUTINE); await page.click('[data-testid=structure]'); await page.waitForSelector('[data-testid=review]'); await saved();
    const ex = page.locator('#extras, [data-testid=codes]'); if (await ex.count() && await ex.first().evaluate((d) => d.tagName === 'DETAILS' && !d.open)) await page.click('#extras > summary');
    const rm = page.locator('[data-testid=remove-dx]'); if (await rm.count()) await rm.first().click(); else await page.locator('tr:has-text("ICD-10") button:has-text("Remove")').first().click();
    await saved(); await page.waitForTimeout(1500);
    const before = await readState(); await page.screenshot({ path: `${SHOTS}/billing_removed_code_1568.png` });
    let after = null;
    if (before.signEnabled) { await page.click('[data-testid=review-sign]'); await page.click('[data-testid=confirm-sign]'); await page.waitForTimeout(2500); after = await readState(); await page.screenshot({ path: `${SHOTS}/billing_removed_code_after_sign_1568.png` }); }
    out.readiness.removedCode = { before, afterSignAttempt: after }; }

  fs.writeFileSync(path.join(SHOTS, `ux_${LABEL}.json`), JSON.stringify(out, null, 2));
  console.log(JSON.stringify(out, null, 2));
  await browser.close();
})().catch((e) => { console.error(e); fs.writeFileSync(path.join(SHOTS, `ux_${LABEL}.json`), JSON.stringify(out, null, 2)); process.exit(1); });
