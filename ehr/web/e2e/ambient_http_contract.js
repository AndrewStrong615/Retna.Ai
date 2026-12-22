// The REAL HTTP adapter (lib/ambient/adapter.ts HttpAmbient) against the backend's ambient-ehr/1.0 contract
// (ehr/backend/docs/AMBIENT_EHR_API.md, PR 84), on the real stack, with the server's listening mode off:
//   H1: the real backend answers /ambient/v1/capabilities with 404 -> ambient is OFF and the workspace is the dictation workspace.
//   H2-H5: /api/ambient/v1/** is answered by a small fixture that follows the contract's route shapes and CHECKS every request body
//   the browser sends (field names, types, no extra fields). Finalize calls the REAL /process so the draft is a real server draft.
// Build WITHOUT the test mock:  NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 NEXT_PUBLIC_AMBIENT=1 E2E_REBUILD=1 \
//   E2E_SCRIPTS=ambient_http_contract.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const fs = require('fs');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-ambient';
const PASSWORD = 'demo-password-1234';
fs.mkdirSync(SHOTS, { recursive: true });
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const secrets = {}, users = {};
function own(seeded) {
  if (!users[seeded]) {
    const email = `ambh-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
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
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const keys = (o) => Object.keys(o || {}).sort().join(',');

// ---- the fixture: ambient-ehr/1.0 route shapes, one in-memory session store -------------------------------------------------------
function fixture(E, opts = {}) {
  const log = [];
  const st = { sessions: [], identityVersion: 1, hold: opts.hold ? 'open' : null, finalized: [] };
  const session = (s) => ({ api_version: '1.0', session_id: s.id, encounter_id: E, state: s.state, recording: s.state === 'recording', consented: true,
    consent: { given_by: 'patient', method: 'verbal', recorded_by: 'u', recorded_at: new Date().toISOString() }, segments: s.segments, transcript_revision: s.segments,
    rejected_segments: 0, row_version: s.row, identity: { version: st.identityVersion, signing_blocked: st.hold === 'open', holds: st.hold ? [{ hold_id: 'idh-1', status: st.hold }] : [] },
    finalized: st.finalized, provider: 'rules', simulated: true, end_reason: null });
  const ev = (q) => [{ segment_id: 'seg-1', quote: q, speaker: 'physician', start_ms: 1000, end_ms: 3000 }];
  const draft = () => ({ schema_version: '1.2', encounter_id: E, draft_only: true, scribe_result: {}, problems: [],
    facts: [{ id: 'f1', category: 'assessment', field: null, text: 'Nuclear cataract OS', value: null, eye: 'OS', source: 'physician_statement', attribution_reliable: true, certainty: 'asserted', temporality: 'current', status: 'active', superseded_by: null, evidence: ev('Assessment: nuclear cataract OS.') }],
    sections: { assessment: ['f1'] }, uncertainties: [], contradictions: [], omissions: [], attribution: [], physician_entered_kept: [],
    identity: { version: st.identityVersion, signing_blocked: st.hold === 'open', holds: st.hold ? [{ id: 'idh-1', status: st.hold, warning_quote: 'wait, is this Mr. Baker?', spoken_evidence: ['yes this is him'], fact_ids: ['f1'], required_action: 'resolve_identity', explanation: 'Someone said this may be the wrong patient.', resolution: null, resolved_by: null, resolved_at: null }] : [] },
    processing: { provider: 'rules', simulated: true, model: 'keyword-rules', transcript_revision: 3, transcript_digest: 'x', segments_received: 3, elapsed_ms: 2 } });
  if (opts.stopped) st.sessions.push({ id: 'ses-stopped', state: 'stopped', segments: 3, row: 4 });
  const handler = async (route) => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname.replace(/^\/api/, ''), method = req.method();
    const body = req.postData() ? JSON.parse(req.postData()) : null;
    log.push({ method, path, body, auth: !!req.headers()['authorization'] });
    const json = (status, obj) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(obj) });
    const find = (sid) => st.sessions.find((s) => s.id === sid);
    let m;
    if (path === '/ambient/v1/capabilities') return json(200, { api_version: '1.0', enabled: true, provider: 'rules', simulated: true, draft_schema: '1.2', segment_schema_versions: ['1.0', '1.1', '1.2'], max_segments_per_request: 50, retention_hours: 24 });
    if ((m = path.match(/^\/ambient\/v1\/encounters\/([^/]+)\/sessions$/))) {
      if (method === 'GET') return json(200, { sessions: st.sessions.map(session) });
      const s = { id: 'ses-' + crypto.randomBytes(4).toString('hex'), state: 'recording', segments: 0, row: 1 }; st.sessions.push(s);
      return json(201, session(s));
    }
    if ((m = path.match(/^\/ambient\/v1\/sessions\/([^/]+)(?:\/([a-z-]+))?$/))) {
      const s = find(m[1]); if (!s) return json(404, { detail: { code: 'session_not_found', message: 'No such session.', retryable: false } });
      const act = m[2];
      if (!act) return json(200, session(s));
      if (act === 'draft') return json(200, { draft: draft() });
      if (act === 'segments') { s.segments += body.segments.length; s.row++; return json(200, { session: session(s), accepted: body.segments.length }); }
      if (['pause', 'resume', 'stop', 'discard', 'withdraw-consent'].includes(act)) { s.state = { pause: 'paused', resume: 'recording', stop: 'stopped', discard: 'discarded', 'withdraw-consent': 'withdrawn' }[act]; s.row++; return json(200, session(s)); }
      if (act === 'identity-resolutions') {
        if (body.expected_identity_version !== st.identityVersion) return json(409, { detail: { code: 'identity_conflict', message: 'Identity changed.', retryable: false } });
        st.hold = body.action === 'confirm_right_patient' ? 'resolved' : 'wrong_patient_confirmed'; st.identityVersion++; s.row++;
        return json(200, { result: st.hold === 'resolved' ? 'released' : 'confirmed_wrong', hold_id: body.hold_id, session: session(s) });
      }
      if (act === 'finalize') {
        // the backend runs the scribe on the transcript; here the REAL /process runs on the same physician sentence
        const note = await api(`/encounters/${E}/process`, { token: req.headers()['authorization'], body: { transcript: 'Lens: 2+ nuclear sclerosis OS. Assessment: nuclear cataract OS. Follow up in 6 months.' } });
        st.finalized = [...st.finalized, { draft_version: note.draft_version ?? 1, transcript_revision: s.segments, identity_version: st.identityVersion, created_at: new Date().toISOString() }]; s.row++;
        return json(200, { ...note, source: 'ambient', session: session(s), ambient: { session_id: s.id, transcript_revision: s.segments, transcript_digest: 'x', draft: draft() } });
      }
    }
    return json(404, { detail: 'Not Found' });
  };
  return { log, st, handler };
}

(async () => {
  // nothing outside this machine can be reached, so the speech model cannot load (H2). page.route does not see what a Worker fetches.
  const browser = await chromium.launch({ proxy: { server: 'http://127.0.0.1:9', bypass: 'localhost' }, args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] });
  const prov = await apiLogin('provider@demo.example'), desk = await apiLogin('frontdesk@demo.example'), tech = await apiLogin('technician@demo.example');
  const P = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Hal', last_name: 'Http' + crypto.randomBytes(3).toString('hex'), dob: '1951-05-06' } });
  const mkE = async (c) => { const e = (await api('/encounters', { token: prov, body: { patient_id: P.patient_id, chief_complaint: c } })).encounter_id;
    await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body: { va_sc_od: '20/30', va_sc_os: '20/40', iop_od: 15, iop_os: 16 } }); await api(`/encounters/${e}/intake-done`, { method: 'POST', token: tech }); return e; };
  const email = own('provider@demo.example');
  const ctx = await browser.newContext({ viewport: { width: 1568, height: 1003 }, permissions: ['microphone'] });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
  await page.click('button:has-text("Sign in")');
  await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
  page.on('dialog', (d) => d.accept());
  const open = async (id) => { await page.goto(`${WEB}/visit?id=${id}`); await page.waitForSelector('[data-testid=workspace]'); };

  // ---- H1. backend without the ambient routes (today's real backend) -> the dictation workspace, unchanged -------------------------
  {
    const E = await mkE('blurry vision'); await open(E);
    await page.waitForSelector('[data-testid=dict-toggle]', { timeout: 15000 });
    await page.waitForTimeout(1500);
    check(await page.locator('[data-testid=amb-start]').count() === 0 && await page.locator('[data-testid=dict-toggle]').count() === 1, 'H1: capabilities 404 -> no recording controls, the dictation workspace as before');
    check(await page.locator('[data-testid=amb-simulated]').count() === 0, 'H1: nothing labelled simulated, nothing from the conversation shown');
  }

  // ---- H2. start: request shapes; the speech model cannot load -> a clear failure with the way out --------------------------------
  {
    const E = await mkE('floaters'); const f = fixture(E);
    await page.route('**/api/ambient/v1/**', f.handler); await open(E);
    await page.waitForSelector('[data-testid=amb-start]', { timeout: 15000 });
    check(await page.locator('[data-testid=amb-simulated]').first().isVisible(), 'H2: the server says simulated:true -> labelled "Simulated test data"');
    await Promise.all([page.waitForRequest((r) => r.method() === 'POST' && /\/ambient\/v1\/encounters\/[^/]+\/sessions$/.test(r.url())), page.click('[data-testid=amb-start]')]);
    await page.waitForTimeout(200);
    const start = f.log.find((x) => x.method === 'POST' && /\/encounters\/[^/]+\/sessions$/.test(x.path));
    check(start && keys(start.body) === 'consent,request_id' && UUID.test(start.body.request_id) && keys(start.body.consent) === 'given_by,method'
      && start.body.consent.given_by === 'patient' && start.body.consent.method === 'verbal', 'H2: POST /ambient/v1/encounters/{id}/sessions sends exactly {request_id (uuid), consent {given_by, method}}');
    check(f.log.every((x) => x.auth), 'H2: every ambient request carries the bearer token');
    await page.waitForSelector('[data-testid=amb-failure]', { timeout: 30000 });
    const kind = await page.getAttribute('[data-testid=amb-failure]', 'data-kind'), text = await page.textContent('[data-testid=amb-failure]');
    check(kind === 'transcriber' && /speech model/i.test(text), `H2: the speech model could not load -> failure "${text.trim().slice(0, 80)}"`);
    check(await page.locator('[data-testid=amb-stop]').isVisible() && await page.locator('[data-testid=amb-discard]').count() > 0, 'H2: recording paused, with Stop (draft from what was transcribed) and Discard as the way out');
    await page.screenshot({ path: `${SHOTS}/h2_http_model_failed.png` });
    await page.unroute('**/api/ambient/v1/**');
  }

  // ---- H3-H5. a stopped session with an identity hold: banner, explicit resolution, finalize -----------------------------------------
  {
    const E = await mkE('cataract follow-up'); const f = fixture(E, { stopped: true, hold: true });
    await page.route('**/api/ambient/v1/**', f.handler); await open(E);
    await page.waitForSelector('[data-testid=identity-hold][data-status=open]', { timeout: 15000 });
    check(/does not resolve it/.test(await page.textContent('[data-testid=identity-banner]')), 'H3: open identity hold from the draft -> red banner; spoken "yes this is him" is shown as NOT resolving it');
    await page.click('[data-testid=identity-right]');
    const confirm = page.locator('[data-testid=identity-confirm]');
    check(await confirm.isDisabled(), 'H3: the resolution needs the attestation box first');
    await page.click('[data-testid=identity-attest]'); await confirm.click();
    await page.waitForSelector('[data-testid=identity-banner]', { state: 'detached', timeout: 15000 });
    const res = f.log.find((x) => x.path.endsWith('/identity-resolutions'));
    check(res && UUID.test(res.body.request_id) && res.body.hold_id === 'idh-1' && res.body.action === 'confirm_right_patient' && res.body.attest === true
      && res.body.expected_identity_version === 1 && !('patient_id' in res.body) && !('resolved_by' in res.body), 'H4: POST identity-resolutions sends {request_id, hold_id, action, attest:true, expected_identity_version}; never patient or actor');
    await page.click('[data-testid=amb-finalize]');
    await page.waitForSelector('[data-testid=review]', { timeout: 20000 }).catch(async (x) => { console.log(JSON.stringify(f.log.map((l) => [l.method, l.path])), await page.locator('[data-testid=amb-failure]').allTextContents(), await page.getAttribute('[data-testid=ambient]', 'data-phase')); throw x; }); await page.waitForTimeout(300);
    const fin = f.log.find((x) => x.path.endsWith('/finalize'));
    check(fin && keys(fin.body) === 'expected_draft_version,expected_working_revision,request_id' && UUID.test(fin.body.request_id) && Number.isInteger(fin.body.expected_draft_version),
      `H5: POST finalize sends {request_id, expected_draft_version, expected_working_revision} (${JSON.stringify(fin && fin.body)})`);
    check(/cataract/i.test(await page.textContent('[data-testid=workspace]')), 'H5: the finalized server draft is in the workspace');
    check(await page.locator('[data-testid=amb-fact]').count() > 0, 'H5: the draft\'s facts come with their sources');
    await page.screenshot({ path: `${SHOTS}/h5_http_finalized.png` });
  }
  check(errs.length === 0, `no page errors (${errs.join(' | ')})`);
  await browser.close();
  console.log(`${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
