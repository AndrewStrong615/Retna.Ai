// Real-stack check of today's exam beside the last one (backend/app/exam_beside.py, lib/encounter/examBeside.ts, components/encounter/ExamBeside.tsx), built with NEXT_PUBLIC_ASSISTANT=1:
//  1. assistant off: nothing about it on the page; without a note nothing is compared, the reason is said and the earlier words stand alone;
//  2. with a note: what differs, the same words, only then, only today, each in its own words, with the correction of the earlier note; one closed line below the exam, which goes when the words are equal;
//  3. one structure, one eye; "what changed since the last visit?" begins with it; a chart that may hold two people is not compared; it writes nothing.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=exam_beside_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { assistant, unfold } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `eb-${crypto.randomBytes(3).toString('hex')}-${seeded}`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded), r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const prov = await apiLogin('provider@demo.example'), PROV = own('provider@demo.example'), ago = (n) => new Date(Date.now() - n * 864e5).toISOString().slice(0, 10);
  const P = (await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Bea', last_name: 'Beside' + crypto.randomBytes(3).toString('hex'), dob: '1951-02-03' } })).patient_id;
  const visit = async (on) => (await api('/encounters', { token: prov, body: { patient_id: P, ...(on && { date_of_service: on }) } })).encounter_id;
  const signed = async (e, transcript) => { const n = await api(`/encounters/${e}/process`, { token: prov, body: { transcript } }); await api(`/encounters/${e}/sign`, { token: prov, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'medications', 'follow_up', 'orders'].map((k) => [k, n[k]])) }); };
  const first = await visit(ago(200)); await signed(first, 'Optic nerve right eye 0.6. Optic nerve left eye 0.5. Assessment: cataract OU. Plan: observe. Return in 4 months.');
  const last = await visit(ago(60)); await signed(last, 'Cornea clear both eyes. Lens right eye 2+ nuclear sclerosis. Lens left eye PCIOL. Macula right eye dry. Macula left eye drusen. Periphery flat both eyes. Assessment: cataract OD. Plan: observe. Return in 2 months.');
  await api(`/encounters/${last}/amend`, { token: prov, body: { text: 'The drusen were in the right eye.' } });
  const E = await visit();
  const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: process.env.E2E_SHOTS ? 2 : 1, permissions: ['microphone'], timezoneId: 'UTC' })).newPage(), errs = [], writes = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept()); page.on('request', (r) => { if (r.method() !== 'GET') writes.push(new URL(r.url()).pathname.replace(/[0-9a-f-]{36}/, '*')); });
  const t = (id) => /^beside/.test(id) ? page.getByTestId('found').getByTestId(id) : page.getByTestId(id), flat = async (id) => (await t(id).first().innerText()).replace(/\s+/g, ' ').trim(), shot = async (n) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${n}.png` }); } };
  const box = page.locator('#tx'), ask = async (q) => { await t('ask-box').fill(q); await t('ask-box').press('Enter'); await page.waitForFunction((q) => document.querySelector('[data-testid=found]')?.dataset.asked.includes(q), q); await page.waitForTimeout(200); };
  const line = async () => (await t('answer').allInnerTexts()).join(' // ').replace(/\s+/g, ' ');
  const day = (n) => { const d = new Date(Date.now() - n * 864e5), y = d.getUTCFullYear(); return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', ...(y !== new Date().getUTCFullYear() && { year: 'numeric' }), timeZone: 'UTC' }); };
  try {
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    await page.goto(`${WEB}/visit?id=${E}`); await t('dictation').waitFor(); await assistant(page, 'screen');

    // ---- 1. no note yet
    await ask('compare the exam with last time'); check(/no note/.test(await flat('beside-why')) && /described on/.test(await flat('exam-beside')) && /PCIOL/.test(await flat('beside-before')) && !await t('beside-differ').count(), 'without a note only the earlier words: ' + (await flat('exam-beside')).slice(0, 200)); await page.keyboard.press('Escape');

    // ---- 2. with a note
    await box.fill('Cornea clear both eyes. Lens right eye 2+ nuclear sclerosis. Lens left eye pseudophakic. Macula right eye trace subretinal fluid. Macula left eye drusen. Optic nerve right eye 0.7. Assessment: cataract OD. Plan: observe. Return in 2 months.');
    await t('structure').click(); await t('note').waitFor(); await t('exam-differs').waitFor();
    check(await t('exam-differs').getAttribute('open') === null && await flat('exam-differs') === `2 findings read differently than on ${day(60)}, in a note that was corrected later`, 'one closed line: ' + await flat('exam-differs')); await t('exam-differs').scrollIntoViewIfNeeded(); await shot('beside-line');
    await t('exam-differs').locator('summary').click(); check(/The drusen were in the right eye/.test(await flat('exam-differs')) && /PCIOL pseudophakic/.test(await flat('exam-differs')), 'opened, it has the correction and both sides'); await shot('beside-line-open'); await t('exam-differs').locator('summary').click();
    const bar = await t('sign-bar').innerText().catch(() => ''); check(!/differently/.test(bar), 'it is not among what holds the signature');
    writes.length = 0; await ask('compare the exam with last time'); await shot('beside-answer');
    check(/Lens OS PCIOL pseudophakic/.test(await flat('beside-differ')) && /Macula OD dry trace subretinal fluid/.test(await flat('beside-differ')) && await t('beside-differ').locator('tbody tr').count() === 2, 'what differs, in both words: ' + await flat('beside-differ'));
    check(/Cornea, both eyes: clear/.test(await flat('beside-same')) && /Lens, right eye: 2\+ nuclear sclerosis/.test(await flat('beside-same')) && /Macula, left eye: drusen/.test(await flat('beside-same')) && !/pseudophakic/.test(await flat('beside-same')), 'the same words: ' + await flat('beside-same'));
    check(/Periphery, both eyes: flat/.test(await flat('beside-before')) && /Optic nerve, right eye: 0\.7/.test(await flat('beside-today')) && /The drusen were in the right eye/.test(await flat('beside-corrected')), 'only then, only today, and the correction');
    check(!/\b(better|worse|improved|stable|progress\w*)\b/i.test(await flat('exam-beside')) && /on the screen/i.test(await line()), 'no judgement: ' + await line()); check(writes.every((w) => /\/(look-up|listen|correct)$/.test(w)), 'it stores nothing (routes that only look something up): ' + [...new Set(writes)]);
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `it fits a screen ${w} wide`); await shot(`beside-${w}`); } await page.setViewportSize({ width: 1440, height: 1000 });

    // ---- 3. one structure, one eye, the other way in
    await ask('compare the nerve with last time'); check(/0\.6/.test(await flat('exam-beside')) && new RegExp(day(200)).test(await flat('exam-beside')) && /0\.7/.test(await flat('beside-differ')) && /left eye: 0\.5/.test(await flat('beside-before')) && /drusen were in the right eye/.test(await flat('beside-corrected')) && !/Lens|Cornea/.test(await flat('exam-beside')), 'the newest visit that described it, with its day: ' + await flat('exam-beside'));
    await ask('what is different about the left eye'); await unfold(page); check(await t('since').count() === 1 && /PCIOL/.test(await flat('beside-differ')) && !/\bOD\b|right eye:/.test(await flat('beside-differ') + await flat('beside-same')), 'one eye alone: ' + await flat('exam-beside'));
    await ask('what changed since the last visit'); await unfold(page); check(await t('since').count() === 1 && await t('exam-beside').count() === 1 && /PCIOL/.test(await flat('beside-differ')), '"what changed" begins with the exam and has its rows below'); await shot('beside-since'); await page.keyboard.press('Escape');

    // ---- a chart that may hold two people; and equal words
    const other = async (r) => { const a = await r.fetch(), d = await a.json(); if (d.context) d.context.mixed_up = true; await r.fulfill({ response: a, json: d }); }, chart = (u) => /\/encounters\/[0-9a-f-]{36}$/.test(u.pathname), again = async () => { await page.waitForTimeout(5100); await page.evaluate(() => window.dispatchEvent(new Event('focus'))); await page.waitForTimeout(1200); };
    await page.route(chart, other); await again(); check(await t('exam-differs').count() === 0, 'a chart two people shared: no line'); await ask('compare the exam with last time'); check(/not laid beside/.test(await flat('beside-why')) && !await t('beside-differ').count(), 'and no comparison, said so: ' + await flat('beside-why')); await page.keyboard.press('Escape'); await page.unroute(chart, other); await again();
    await t('exam-differs').waitFor(); for (const [f, v] of [['lens_os', 'PCIOL'], ['macula_od', 'Dry.']]) { const el = page.locator(`[data-field="${f}"], #f-${f}, [name="${f}"]`).first(); await el.fill(v); await el.blur(); }
    await t('exam-differs').waitFor({ state: 'detached' }); check(true, 'the words are equal: no line'); await assistant(page, 'off');
    check(!errs.length, 'no page errors ' + errs.join(' | ')); console.log('exam beside: all checks passed');
  } catch (e) { await page.screenshot({ path: '/tmp/beside-failed.png', fullPage: true }).catch(() => {}); console.error('line:', await line().catch(() => ''), errs); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
