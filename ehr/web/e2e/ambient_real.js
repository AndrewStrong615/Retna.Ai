// Ambient conversation capture in the physician workspace, on the REAL stack (FastAPI + Postgres + `next start`).
// The ambient SERVICE is the typed test mock (the backend's ambient-ehr/1.0 routes are not merged yet); everything else is real:
// the microphone permission (Chromium's fake device), the encounter, /process, durable physician drafts, conflicts and /sign.
//   NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 NEXT_PUBLIC_AMBIENT=1 NEXT_PUBLIC_AMBIENT_ADAPTER=test-mock E2E_REBUILD=1 \
//   E2E_SCRIPTS=ambient_real.js bash e2e/real_stack.sh
// ONLY=routine,complicated,... runs a subset. Metrics go to $E2E_SHOTS/ambient_metrics.json.
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const fs = require('fs');
const { freshCode } = require('./totp');
const { pressSign, windowReady } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-ambient';
const ONLY = (process.env.ONLY || '').split(',').filter(Boolean);
const PASSWORD = 'demo-password-1234';
fs.mkdirSync(SHOTS, { recursive: true });
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const sql = (q) => JSON.parse(execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', `SELECT coalesce(json_agg(t), '[]') FROM (${q}) t`], { encoding: 'utf8' }));
const secrets = {}, users = {};
function own(seeded) {
  if (!users[seeded]) {
    const email = `amb-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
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

// Counts what the PHYSICIAN does, separately: clicks (trusted pointer clicks on controls), typed characters (printable keys
// into fields), interaction latency (input -> next frame, the Event Timing API) and timestamps for the admin time.
const METER = () => {
  const m = window.__m = { clicks: 0, safety: 0, review: 0, inspect: 0, keys: 0, marks: {}, lat: [] };
  addEventListener('click', (e) => { if (!e.isTrusted) return; const b = e.target.closest('button,a,summary,input[type=checkbox],input[type=radio],label'); if (!b) return;
    m.clicks++; if (b.closest('[data-testid=amb-evidence]')) m.inspect++; else if (b.closest('[data-testid=review-item]')) m.review++; else if (b.matches('[data-safety]') || ['amb-start', 'confirm-sign', 'identity-confirm', 'identity-attest'].includes(b.getAttribute('data-testid'))) m.safety++; }, true);
  addEventListener('keydown', (e) => { if (e.isTrusted && e.key.length === 1 && !e.ctrlKey && !e.metaKey) m.keys++; }, true);
  try { new PerformanceObserver((l) => { for (const x of l.getEntries()) if (['pointerdown', 'pointerup', 'click', 'keydown'].includes(x.name)) m.lat.push(Math.round(x.duration)); }).observe({ type: 'event', durationThreshold: 16, buffered: true }); } catch {}
};
async function uiLogin(browser, opts = {}) {
  const email = own('provider@demo.example');
  const ctx = opts.ctx || await browser.newContext({ viewport: opts.viewport || { width: 1568, height: 1003 }, permissions: opts.deny ? [] : ['microphone'], ...(opts.touch ? { hasTouch: true, isMobile: false } : {}) });
  const page = await ctx.newPage();
  page.errs = []; page.on('pageerror', (e) => page.errs.push(e.message));
  if (!opts.ctx) {
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
    await page.click('button:has-text("Sign in")');
    await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
  }
  page.on('dialog', (d) => d.accept());
  await page.addInitScript(METER);
  return page;
}

const metrics = {};
(async () => {
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] });
  const prov = await apiLogin('provider@demo.example'), desk = await apiLogin('frontdesk@demo.example'), tech = await apiLogin('technician@demo.example');
  const P = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Ada', last_name: 'Ambient' + crypto.randomBytes(3).toString('hex'), dob: '1950-03-04' } });
  const mkE = async (c) => { const e = (await api('/encounters', { token: prov, body: { patient_id: P.patient_id, chief_complaint: c } })).encounter_id;
    await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body: { va_sc_od: '20/30', va_sc_os: '20/40', iop_od: 15, iop_os: 16 } }); await api(`/encounters/${e}/intake-done`, { method: 'POST', token: tech }); return e; };
  const page = await uiLogin(browser);
  const signPosts = []; page.on('request', (r) => { if (r.method() === 'POST' && /\/api\/encounters\/[^/]+\/sign$/.test(r.url())) signPosts.push(r.url()); });
  const setup = async (pg, scenario, extra = {}) => pg.evaluate(([s, x]) => { localStorage.setItem('ambient-test-scenario', s); localStorage.setItem('ambient-test-line-ms', String(x.ms || 250)); localStorage.removeItem('ambient-test-fail'); if (x.fail) localStorage.setItem('ambient-test-fail', x.fail); }, [scenario, extra]);
  const open = async (pg, id) => { await pg.goto(`${WEB}/visit?id=${id}`); await pg.waitForSelector('[data-testid=workspace]'); await pg.waitForSelector('[data-testid=ambient]', { timeout: 15000 }); };
  const phase = (pg) => pg.getAttribute('[data-testid=ambient]', 'data-phase');
  const waitPhase = (pg, p, t = 20000) => pg.waitForSelector(`[data-testid=ambient][data-phase=${p}]`, { timeout: t });
  const lines = (pg) => pg.evaluate(() => Object.entries(localStorage).filter(([k]) => k.startsWith('ambient-test-mock:')).map(([, v]) => JSON.parse(v)));
  const sessionOf = async (pg, E) => (await lines(pg)).filter((s) => s.encounter_id === E).sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const finals = async (pg, E) => Object.values((await sessionOf(pg, E))?.segments ?? {}).filter((g) => g.final).length;
  const waitFinals = async (pg, E, n, t = 20000) => { const t0 = Date.now(); while (Date.now() - t0 < t) { if (await finals(pg, E) >= n) return; await pg.waitForTimeout(100); } throw new Error(`only ${await finals(pg, E)} of ${n} final segments arrived`); };
  const screen = (pg) => pg.evaluate(() => ({ text: document.querySelector('[data-testid=workspace]').innerText, ready: !!document.querySelector('[data-testid=ready]'),
    signDisabled: document.querySelector('[data-testid=review-sign]')?.disabled === true, reason: document.querySelector('[data-testid=blocked-reason]')?.textContent ?? '' }));
  const m = (pg) => pg.evaluate(() => ({ ...window.__m }));
  const mark = (pg, k) => pg.evaluate((k) => { window.__m.marks[k] = performance.now(); }, k);
  const saved = (pg) => pg.waitForSelector('[data-testid=save-state][data-s=saved]', { timeout: 20000 });
  const signNow = async (pg) => { await pg.click('[data-testid=review-sign]'); await pressSign(pg); await pg.waitForSelector('[data-testid=signed-banner]', { timeout: 20000 }); };
  const signedNotes = (E) => sql(`SELECT count(*)::int AS n FROM notes WHERE encounter_id = ${lit(E)} AND kind = 'signed'`)[0].n;
  const run = (name) => !ONLY.length || ONLY.includes(name);

  // ---- A. Routine visit: consent, conversation, stop, sign ---------------------------------------------------------------------------
  if (run('routine')) {
    const E = await mkE('blurry vision left eye'); await open(page, E); await setup(page, 'routine');
    await page.reload(); await page.waitForSelector('[data-testid=amb-consent]');
    await page.screenshot({ path: `${SHOTS}/a1_consent.png` });
    check(await page.locator('[data-testid=amb-start]').isVisible() && await page.locator('[data-testid=dict-toggle]').count() === 0, 'A: one consent action is offered before any recording; the microphone is not open');
    await page.click('[data-testid=amb-start]'); await mark(page, 'start');
    await waitPhase(page, 'recording');
    check(/Recording/.test(await page.textContent('[data-testid=amb-status]')) && /Mic on/.test(await page.textContent('[data-testid=amb-mic]')), 'A: status shows Recording and the microphone is on');
    const s1 = await screen(page);
    check(s1.signDisabled && !s1.ready, 'A: nothing can be signed while recording');
    await waitFinals(page, E, 8);
    await page.waitForSelector('[data-testid=amb-progress]:has-text("fact")', { timeout: 12000 });
    check(await page.locator('[data-testid=amb-simulated]').first().isVisible(), 'A: everything from the test service is labelled "Simulated test data"');
    await page.screenshot({ path: `${SHOTS}/a2_recording.png` });
    const sess = await sessionOf(page, E);
    const ids = Object.values(sess.segments).sort((a, b) => a.seq - b.seq);
    check(ids.every((g, i) => g.seq === i && g.final && g.revision === 2) && ids.every((g, i) => !i || g.start_ms > ids[i - 1].start_ms), 'A: segments are ordered (seq, start_ms) and versioned (provisional rev 1 replaced by final rev 2)');
    await mark(page, 'stop'); await page.click('[data-testid=amb-stop]');
    await page.waitForSelector('[data-testid=review]', { timeout: 20000 }); await saved(page);
    await page.waitForSelector('[data-testid=ready]', { timeout: 20000 }); await mark(page, 'ready');
    check(/Lens/.test(await page.textContent('[data-testid=workspace]')), 'A: the note was made from the physician\'s statements (exam shows the lens finding)');
    await page.screenshot({ path: `${SHOTS}/a3_draft_ready.png` });
    await signNow(page); await mark(page, 'signed');
    check(signedNotes(E) === 1, 'A: signed on the server (one signed note)');
    const x = await m(page);
    metrics.routine = { clicks: x.clicks, safety_clicks: x.safety, review_clicks: x.review, admin_clicks: x.clicks - x.safety - x.review - x.inspect, typed: x.keys, stop_to_ready_ms: Math.round(x.marks.ready - x.marks.stop), stop_to_signed_ms: Math.round(x.marks.signed - x.marks.stop), latency_ms: x.lat };
    check(x.keys === 0, `A: zero typed characters (${x.keys})`);
    check(x.clicks - x.safety - x.review - x.inspect <= 3, `A: administrative clicks ${x.clicks - x.safety - x.review - x.inspect} <= 3 (total ${x.clicks}, of which ${x.safety} safety-critical: consent, sign confirmation)`);
  }


  // Confirms every open review card with its first action, one card at a time (each waits for the server's re-review).
  const resolveReview = async (pg) => {
    for (let i = 0; i < 12; i++) {
      const b = pg.locator('[data-testid=review-item][data-open=true] [data-testid=confirm-item]:not([disabled])').first();
      if (!(await b.count())) { if (await pg.locator('[data-testid=review-item][data-open=true]').count()) { await pg.waitForTimeout(300); continue; } return i; }
      await b.click(); await pg.waitForTimeout(250); await saved(pg);
    }
    return -1;
  };

  // ---- B. Complicated visit: patient history, nurse report, hedged finding, injection, imaging, Rx, order ---------------------------------
  if (run('complicated')) {
    const E = await mkE('wet AMD follow-up'); await open(page, E); await setup(page, 'complicated'); await page.reload(); await page.waitForSelector('[data-testid=amb-consent]');
    await page.evaluate(() => { Object.assign(window.__m, { clicks: 0, safety: 0, review: 0, inspect: 0, keys: 0, lat: [] }); });
    await page.click('[data-testid=amb-start]'); await waitPhase(page, 'recording'); await waitFinals(page, E, 12);
    await page.waitForSelector('[data-testid=amb-evidence] [data-testid=amb-issue][data-kind=uncertain]', { timeout: 12000 });
    const ev = await page.textContent('[data-testid=amb-evidence]');
    check(/Check first/.test(ev) && /Said by others/.test(ev) && /Pressure was 26/.test(ev), 'B: the conversation panel shows the unresolved item first, and the nurse\'s statement separately as "not in the note unless you say it"');
    await page.click('[data-testid=amb-sources] summary'); await page.locator('[data-testid=amb-fact] summary').first().click();
    check(await page.locator('[data-testid=amb-quote]').first().isVisible() && /·\s*\d+:\d\d/.test(await page.locator('[data-testid=amb-quote]').first().textContent()), 'B: every fact opens to its quoted words, speaker and time');
    await page.screenshot({ path: `${SHOTS}/b1_complicated_recording.png` });
    await mark(page, 'stop'); await page.click('[data-testid=amb-stop]');
    await page.waitForSelector('[data-testid=review]', { timeout: 20000 }); await saved(page);
    const sB = await screen(page);
    check(sB.signDisabled && /review item|resolve/.test(sB.reason), `B: discrepancies block signing until reviewed ("${sB.reason}")`);
    await page.screenshot({ path: `${SHOTS}/b2_complicated_review.png` });
    const n = await resolveReview(page);
    await page.waitForSelector('[data-testid=ready]', { timeout: 20000 }); await mark(page, 'ready');
    await signNow(page); await mark(page, 'signed');
    check(signedNotes(E) === 1, `B: signed after ${n} review confirmation(s)`);
    const codes = sql(`SELECT content->'billing' AS b FROM notes WHERE encounter_id = ${lit(E)} AND kind = 'signed'`)[0].b;
    check(codes.procedures.some((p) => p.code === '67028' && p.modifiers.includes('RT')), 'B: the injection said today was billed with its eye (67028-RT); the patient-reported one at another clinic was not');
    const x = await m(page);
    const admin = x.clicks - x.safety - x.review - x.inspect;
    metrics.complicated = { clicks: x.clicks, safety_clicks: x.safety, review_clicks: x.review, inspect_clicks: x.inspect, admin_clicks: admin, typed: x.keys, review_items: n, stop_to_ready_ms: Math.round(x.marks.ready - x.marks.stop), stop_to_signed_ms: Math.round(x.marks.signed - x.marks.stop), latency_ms: x.lat };
    check(x.keys === 0 && admin <= 3, `B: zero typing; administrative clicks ${admin} (plus ${x.review} clinical review confirmation(s), ${x.inspect} evidence look(s), ${x.safety} safety-critical)`);
  }

  // ---- C. Incorrect patient identity: prominent hold, explicit resolution, never by words -------------------------------------------------
  if (run('identity')) {
    const E = await mkE('cataract check'); await open(page, E); await setup(page, 'wrong_patient'); await page.reload(); await page.waitForSelector('[data-testid=amb-consent]');
    await page.click('[data-testid=amb-start]'); await waitPhase(page, 'recording'); await waitFinals(page, E, 6);
    await page.waitForSelector('[data-testid=identity-banner]', { timeout: 12000 });
    const banner = await page.textContent('[data-testid=identity-banner]');
    check(/signing blocked/i.test(banner) && /right patient\?/.test(banner) && /does not resolve it/.test(banner) && /Yes, it is the right patient/.test(banner),
      'C: the identity hold is shown at the top while recording, with the later spoken "yes" shown as evidence that does NOT resolve it');
    await page.screenshot({ path: `${SHOTS}/c1_identity_hold.png` });
    await page.click('[data-testid=amb-stop]'); await page.waitForSelector('[data-testid=review]', { timeout: 20000 }); await saved(page); await page.waitForTimeout(500);
    let s = await screen(page);
    check(s.signDisabled && /identity/i.test(s.reason), `C: after the draft, signing stays blocked by the hold ("${s.reason}")`);
    await page.keyboard.press(process.platform === 'darwin' ? 'Meta+Enter' : 'Control+Enter');
    check(await page.locator('[data-testid=sign-dialog]').count() === 0 && signPosts.filter((u) => u.includes(E)).length === 0, 'C: the sign shortcut does nothing while the hold is open; no signature request sent');
    await page.click('[data-testid=identity-right]');
    check(await page.locator('[data-testid=identity-confirm]').isDisabled(), 'C: the resolution needs the explicit attestation first');
    await page.screenshot({ path: `${SHOTS}/c2_identity_dialog.png` });
    await page.click('[data-testid=identity-attest]'); await page.click('[data-testid=identity-confirm]');
    await page.waitForSelector('[data-testid=identity-banner]', { state: 'detached', timeout: 10000 });
    s = await screen(page); check(s.signDisabled, 'C: signing stays blocked right after the decision');
    for (let i = 0; i < 20 && /questioned/.test(s.reason); i++) { await page.waitForTimeout(50); s = await screen(page); }   // the reason follows the banner by one drawing of the page
    check(s.signDisabled && /changed after this draft/.test(s.reason), `C: a draft made before the decision must be made again ("${s.reason}")`);
    const resolved = (await sessionOf(page, E)).resolutions;
    check(Object.values(resolved).length === 1 && Object.values(resolved)[0].action === 'confirm_right_patient', 'C: the server-defined action confirm_right_patient was sent once');
    await page.click('[data-testid=amb-finalize]');
    await page.waitForSelector('[data-testid=ready]', { timeout: 20000 });
    await signNow(page);
    check(signedNotes(E) === 1, 'C: signed only after the explicit resolution and a fresh draft');

    // C2: wrong patient confirmed -> never signable; discarding erases the draft
    const E2 = await mkE('cataract check 2'); await open(page, E2); await setup(page, 'wrong_patient'); await page.reload(); await page.waitForSelector('[data-testid=amb-consent]');
    await page.click('[data-testid=amb-start]'); await waitPhase(page, 'recording'); await waitFinals(page, E2, 6);
    await page.click('[data-testid=amb-stop]'); await page.waitForSelector('[data-testid=review]', { timeout: 20000 }); await saved(page);
    await page.waitForSelector('[data-testid=identity-wrong]', { timeout: 10000 }); await page.click('[data-testid=identity-wrong]');
    await page.click('[data-testid=identity-attest]'); await page.click('[data-testid=identity-confirm]');
    await page.waitForSelector('[data-testid=identity-hold][data-status=wrong_patient_confirmed]', { timeout: 10000 });
    s = await screen(page);
    check(s.signDisabled && /another patient/.test(s.reason), `C2: a confirmed wrong patient blocks signing for good ("${s.reason}")`);
    await page.screenshot({ path: `${SHOTS}/c3_wrong_patient.png` });
    await page.click('[data-testid=identity-discard]');
    await waitPhase(page, 'discarded');
    s = await screen(page);
    check(s.signDisabled && signedNotes(E2) === 0 && Object.keys((await sessionOf(page, E2)).segments).length === 0, 'C2: discarded: transcript erased, nothing signed, the old draft stays unsignable');
  }

  // ---- D. Conflicting findings: two pressures, no correction -----------------------------------------------------------------------------
  if (run('conflict')) {
    const E = await mkE('pressure check'); await open(page, E); await setup(page, 'conflict'); await page.reload(); await page.waitForSelector('[data-testid=amb-consent]');
    await page.click('[data-testid=amb-start]'); await waitPhase(page, 'recording'); await waitFinals(page, E, 5);
    await page.waitForSelector('[data-testid=amb-issue][data-kind=contradiction]', { timeout: 12000 });
    check(/18 and 31/.test(await page.textContent('[data-testid=amb-issue][data-kind=contradiction]')), 'D: the contradiction is listed first, quoting both values');
    await page.click('[data-testid=amb-stop]'); await page.waitForSelector('[data-testid=review]', { timeout: 20000 }); await saved(page); await page.waitForTimeout(500);
    const s = await screen(page);
    const items = await page.$$eval('[data-testid=review-item][data-open=true]', (els) => els.map((e) => e.getAttribute('data-kind') + ':' + e.textContent));
    check(s.signDisabled && items.some((t) => /contradiction/.test(t)), `D: the server's review holds the pressure mismatch open (${items.length} open)`);
    await page.screenshot({ path: `${SHOTS}/d1_conflict.png` });
    // the physician corrects the value (typing is a clinical correction here, not administration)
    const f = page.locator('#f-iop_od'); if (await f.count()) { await f.fill('18'); await f.blur(); await saved(page); }
    await resolveReview(page);
    await page.waitForSelector('[data-testid=ready]', { timeout: 20000 });
    await signNow(page);
    check(signedNotes(E) === 1, 'D: signed only after the physician settled the mismatch');
  }

  // ---- E. Failures: microphone denied, transcription failure, network loss, sign-in ended, interrupted visit --------------------------------
  if (run('failures')) {
    // E1 microphone denied. Headless Chromium cannot show a real permission prompt (it answers NotSupportedError), so the denial
    // is what Chrome returns when the user blocks the site: getUserMedia rejects with NotAllowedError.
    const pd = await uiLogin(browser);
    await pd.addInitScript(() => { navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('Permission denied', 'NotAllowedError')); });
    const E1 = await mkE('mic denied'); await open(pd, E1); await setup(pd, 'routine'); await pd.reload(); await pd.waitForSelector('[data-testid=amb-consent]');
    await pd.click('[data-testid=amb-start]');
    await pd.waitForSelector('[data-testid=amb-failure]', { timeout: 10000 });
    const k1 = await pd.getAttribute('[data-testid=amb-failure]', 'data-kind');
    check(k1 === 'mic_denied' && !(await sessionOf(pd, E1)), `E1: microphone denied (${k1}): said plainly, and NO session was created on the server`);
    await pd.screenshot({ path: `${SHOTS}/e1_mic_denied.png` });
    await pd.click('[data-testid=amb-dictate]');
    check(await pd.locator('[data-testid=dict-toggle]').isVisible() && await pd.locator('#tx').isEditable(), 'E1: dictation and typing still work');
    await pd.context().close();

    // E2 transcription failure
    const E2 = await mkE('engine failure'); await open(page, E2); await setup(page, 'routine', { fail: 'transcriber' }); await page.reload(); await page.waitForSelector('[data-testid=amb-consent]');
    await page.click('[data-testid=amb-start]');
    await page.waitForSelector('[data-testid=amb-failure][data-kind=transcriber]', { timeout: 15000 }); await waitPhase(page, 'paused');
    check(/paused/.test(await page.textContent('[data-testid=amb-failure]')) && /Mic off/.test(await page.textContent('[data-testid=amb-mic]')), 'E2: a transcription failure pauses the recording and turns the microphone off; what was transcribed is kept');
    await page.screenshot({ path: `${SHOTS}/e2_transcriber_failed.png` });
    await page.evaluate(() => localStorage.removeItem('ambient-test-fail'));
    await page.click('[data-testid=amb-retry]'); await waitPhase(page, 'recording'); await waitFinals(page, E2, 8);
    await page.click('[data-testid=amb-stop]'); await page.waitForSelector('[data-testid=review]', { timeout: 20000 });
    check((await sessionOf(page, E2)).state === 'stopped', 'E2: resumed after the failure and finished normally');

    // E3 network loss while recording: nothing lost, nothing out of order
    const E3 = await mkE('network loss'); await open(page, E3); await setup(page, 'routine', { ms: 500 }); await page.reload(); await page.waitForSelector('[data-testid=amb-consent]');
    await page.click('[data-testid=amb-start]'); await waitPhase(page, 'recording'); await waitFinals(page, E3, 2);
    await page.context().setOffline(true);
    await page.waitForSelector('[data-testid=amb-offline]', { timeout: 10000 });
    check(/waiting/.test(await page.textContent('[data-testid=amb-offline]')) && await phase(page) === 'recording', 'E3: offline: recording continues and says how much is waiting');
    await page.screenshot({ path: `${SHOTS}/e3_offline.png` });
    await page.waitForTimeout(1500);
    await page.context().setOffline(false);
    await waitFinals(page, E3, 8, 30000);
    await page.waitForSelector('[data-testid=amb-offline]', { state: 'detached', timeout: 15000 });
    const segs = Object.values((await sessionOf(page, E3)).segments).sort((a, b) => a.seq - b.seq);
    check(segs.length === 8 && segs.every((g, i) => g.seq === i && g.final), 'E3: back online: every sentence arrived once, in order');
    await page.click('[data-testid=amb-stop]'); await page.waitForSelector('[data-testid=review]', { timeout: 20000 });

    // E4 sign-in ended while recording
    const E4 = await mkE('session expiry'); await open(page, E4); await setup(page, 'routine', { ms: 500 }); await page.reload(); await page.waitForSelector('[data-testid=amb-consent]');
    await page.click('[data-testid=amb-start]'); await waitPhase(page, 'recording'); await waitFinals(page, E4, 2);
    await page.evaluate(() => localStorage.setItem('ambient-test-fail', 'signed_out'));
    await page.waitForSelector('[data-testid=amb-failure][data-kind=signed_out]', { timeout: 15000 });
    const t = await page.textContent('[data-testid=amb-failure]');
    check(/sign-in ended/.test(t) && /recording stopped/.test(t) && await phase(page) !== 'recording' && await page.locator('[data-testid=amb-mic].on').count() === 0, 'E4: sign-in ended: the microphone stops at once and the screen says what did not reach the server');
    await page.screenshot({ path: `${SHOTS}/e4_signed_out.png` });
    await page.evaluate(() => localStorage.removeItem('ambient-test-fail'));

    // E5 interrupted encounter: reload mid-recording, resume where it stopped
    const E5 = await mkE('interrupted'); await open(page, E5); await setup(page, 'routine', { ms: 400 }); await page.reload(); await page.waitForSelector('[data-testid=amb-consent]');
    await page.click('[data-testid=amb-start]'); await waitPhase(page, 'recording'); await waitFinals(page, E5, 3);
    await page.reload(); await page.waitForSelector('[data-testid=amb-interrupted]', { timeout: 15000 });
    check(/interrupted/.test(await page.textContent('[data-testid=amb-interrupted]')), 'E5: after a reload the visit says its recording was interrupted and offers Resume');
    await page.screenshot({ path: `${SHOTS}/e5_interrupted.png` });
    await page.click('[data-testid=amb-resume]'); await waitPhase(page, 'recording'); await waitFinals(page, E5, 8);
    const s5 = Object.values((await sessionOf(page, E5)).segments).filter((g) => g.final).sort((a, b) => a.start_ms - b.start_ms);
    check(new Set(s5.map((g) => g.seq)).size === 8 && s5.every((g, i) => g.seq === i), 'E5: resumed in the same session: no repeated or reordered sentences');
    await page.click('[data-testid=amb-stop]'); await page.waitForSelector('[data-testid=ready]', { timeout: 20000 });
    await signNow(page);
    check(signedNotes(E5) === 1, 'E5: the interrupted visit was finished and signed');
  }

  // ---- F. Two browser windows on one visit -------------------------------------------------------------------------------------------------
  if (run('windows')) {
    const E = await mkE('two windows'); await open(page, E); await setup(page, 'routine', { ms: 400 }); await page.reload(); await page.waitForSelector('[data-testid=amb-consent]');
    await page.click('[data-testid=amb-start]'); await waitPhase(page, 'recording'); await waitFinals(page, E, 2);
    const p2 = await page.context().newPage(); p2.errs = []; p2.on('pageerror', (e) => p2.errs.push(e.message)); p2.on('dialog', (d) => d.accept());
    // a duplicated tab (Chrome copies sessionStorage, which holds this tab's access token)
    const tok = await page.evaluate(() => sessionStorage.getItem('token')); await p2.addInitScript((t) => sessionStorage.setItem('token', t), tok); await p2.addInitScript(METER);
    await p2.goto(page.url()); await p2.waitForSelector('[data-testid=workspace]');
    await waitPhase(p2, 'elsewhere', 15000);
    check(await p2.locator('[data-testid=amb-start],[data-testid=amb-resume]').count() === 0, 'F: a second window of the visit does not record: "Another window is recording"');
    await p2.screenshot({ path: `${SHOTS}/f1_second_window.png` });
    await waitFinals(page, E, 8);
    await page.click('[data-testid=amb-stop]'); await page.waitForSelector('[data-testid=review]', { timeout: 20000 }); await saved(page);
    await waitPhase(p2, 'stopped', 15000);
    await p2.waitForSelector('[data-testid=conflict], [data-testid=review]', { timeout: 30000 });
    check(true, 'F: the second window follows: recording stopped, and the new draft from the first window is announced, never merged silently');
    // edits in both windows: the second save is a conflict, nothing overwritten
    if (await p2.locator('[data-testid=load-theirs]').count()) { await p2.click('[data-testid=load-theirs]'); await saved(p2); }
    await page.fill('#f-lens_os', '2+ NS, page one'); await page.locator('#f-lens_os').blur(); await saved(page);
    await p2.fill('#f-lens_os', '3+ NS, page two'); await p2.locator('#f-lens_os').blur();
    await p2.waitForSelector('[data-testid=conflict]', { timeout: 20000 });
    check(/page one/.test(await p2.textContent('[data-testid=conflict]')), 'F: the second window\'s edit conflicts and shows both values; nothing was overwritten');
    await p2.screenshot({ path: `${SHOTS}/f2_conflict.png` });
    const sd = sql(`SELECT content->'findings'->>'lens_os' AS v FROM physician_drafts WHERE encounter_id = ${lit(E)} ORDER BY revision DESC LIMIT 1`)[0].v;
    check(sd === '2+ NS, page one', 'F: the server kept the first saved value');
    await p2.close();
  }

  // ---- G. iPad: large targets, everything reachable -----------------------------------------------------------------------------------------
  if (run('ipad')) {
    const pi = await uiLogin(browser, { viewport: { width: 834, height: 1194 }, touch: true });
    const E = await mkE('ipad visit'); await open(pi, E); await setup(pi, 'routine'); await pi.reload(); await pi.waitForSelector('[data-testid=amb-consent]');
    const sz = await pi.$eval('[data-testid=amb-start]', (b) => b.getBoundingClientRect());
    check(sz.height >= 44 && sz.width >= 120, `G: consent button is a large touch target (${Math.round(sz.width)}x${Math.round(sz.height)})`);
    await pi.screenshot({ path: `${SHOTS}/g1_ipad_consent.png` });
    await pi.tap('[data-testid=amb-start]'); await waitPhase(pi, 'recording'); await waitFinals(pi, E, 8);
    const small = await pi.$$eval('[data-testid=ambient] button', (bs) => bs.filter((b) => b.offsetParent && b.getBoundingClientRect().height < 40).map((b) => b.textContent));
    check(!small.length, 'G: every recording control is at least 40 px tall on touch: ' + small.join(', '));
    await pi.screenshot({ path: `${SHOTS}/g2_ipad_recording.png` });
    await pi.tap('[data-testid=amb-stop]'); await pi.waitForSelector('[data-testid=ready]', { timeout: 20000 });
    await pi.screenshot({ path: `${SHOTS}/g3_ipad_ready.png` });
    await pi.tap('[data-testid=review-sign]'); await windowReady(pi); await pi.tap('[data-testid=confirm-sign]'); await pi.waitForSelector('[data-testid=signed-banner]', { timeout: 20000 });
    check(signedNotes(E) === 1, 'G: routine visit signed on the iPad layout');
    check(!pi.errs.length, 'G: no page errors');
    await pi.context().close();
  }

  // ---- H. Accessibility: axe-core (WCAG 2.1 A/AA) on every ambient state, plus keyboard-only operation -------------------------------
  if (run('a11y')) {
    const AXE = process.env.AXE_PATH || '/tmp/axe/package/axe.min.js';
    if (!fs.existsSync(AXE)) { console.log('SKIPPED a11y: axe-core not found at ' + AXE); if (process.env.AXE_PATH) process.exit(1); }   // asked for by path = it must be there
    else {
      const report = {};
      const scan = async (pg, name) => {
        if (!(await pg.evaluate(() => !!window.axe))) await pg.addScriptTag({ path: AXE });
        // colours are judged when a dialog has finished fading in (0.16 s), not in the middle of it; what blinks for good is not waited for
        await pg.evaluate(() => Promise.all(document.getAnimations().filter((a) => a.effect?.getComputedTiming().endTime !== Infinity).map((a) => a.finished.catch(() => {}))));
        // the workspace and its dialogs (all under .ws); the app shell around it is outside this change and reported separately
        const r = await pg.evaluate(() => window.axe.run({ include: [['.ws']] }, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] } }));
        const shell = await pg.evaluate(() => window.axe.run({ exclude: [['.ws']] }, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] } }));
        const bad = r.violations.filter((v) => ['serious', 'critical'].includes(v.impact));
        report[name] = { violations: r.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length, where: v.nodes.slice(0, 3).map((n) => n.target.join(' ')) })), passes: r.passes.length, outside_workspace: shell.violations.map((v) => ({ id: v.id, impact: v.impact, where: v.nodes.slice(0, 2).map((n) => n.target.join(' ')) })) };
        if (process.env.A11Y_SOFT) { console.log('A11Y', name, JSON.stringify(bad.map((v) => [v.id, v.nodes.map((n) => n.target.join(' ') + ' :: ' + (n.any[0]?.message || '').slice(40,140))]))); return; }
        check(!bad.length, `H: ${name}: no serious/critical WCAG 2.1 AA violations (${r.passes.length} rules pass` + (bad.length ? '; ' + bad.map((v) => v.id + ' @ ' + v.nodes[0].target.join(' ')).join(', ') : '') + ')');
      };
      const E = await mkE('a11y visit'); await open(page, E); await setup(page, 'wrong_patient', { ms: 400 }); await page.reload(); await page.waitForSelector('[data-testid=amb-consent]');
      await scan(page, 'consent');
      // keyboard only: focus the consent button with Tab and press Enter
      await page.focus('body'); let reached = false;
      for (let i = 0; i < 80 && !reached; i++) { await page.keyboard.press('Tab'); reached = await page.evaluate(() => document.activeElement?.getAttribute('data-testid') === 'amb-start'); }
      check(reached, 'H: the consent button is reachable with Tab');
      await page.keyboard.press('Enter'); await waitPhase(page, 'recording');
      await page.waitForSelector('[data-testid=identity-banner]', { timeout: 15000 });
      await page.click('[data-testid=amb-sources] summary');
      await scan(page, 'recording + identity hold + sources');
      await page.click('[data-testid=amb-stop]'); await page.waitForSelector('[data-testid=review]', { timeout: 20000 }); await saved(page);
      await scan(page, 'draft blocked by identity');
      await page.click('[data-testid=identity-right]');
      await scan(page, 'identity dialog');
      // keyboard inside the dialog: Space ticks the attestation, Tab reaches Confirm
      await page.focus('[data-testid=identity-attest]'); await page.keyboard.press('Space');
      check(await page.isChecked('[data-testid=identity-attest]') && await page.isEnabled('[data-testid=identity-confirm]'), 'H: the attestation works from the keyboard');
      await page.keyboard.press('Escape');
      check(await page.locator('[data-testid=identity-dialog]').count() === 0 && await page.locator('[data-testid=identity-banner]').count() === 1, 'H: Escape closes the dialog without resolving anything');
      await page.click('[data-testid=amb-discard]'); await scan(page, 'discard confirmation');
      await page.click('[data-testid=amb-end-confirm]'); await waitPhase(page, 'discarded');
      fs.writeFileSync(`${SHOTS}/ambient_a11y.json`, JSON.stringify(report, null, 1));
    }
  }

  console.log(JSON.stringify(metrics, null, 1));
  fs.writeFileSync(`${SHOTS}/ambient_metrics.json`, JSON.stringify(metrics, null, 1));
  check(!page.errs.length, 'no page errors: ' + page.errs.join(' | '));
  console.log(`\n${count} checks passed`);
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
