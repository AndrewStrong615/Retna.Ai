// The answer to "sign" is lost on the way back, on the REAL stack (e2e/real_stack.sh), on whichever visit page the build has: the screen asks
// the server what became of it and never says "not signed" about a visit that is signed.
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { pressSign } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const PASSWORD = 'demo-password-1234';
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const secrets = {}, users = {};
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


(async () => {
  const browser = await chromium.launch();
  const prov = await apiLogin('provider@demo.example');
  const last = 'Lost' + crypto.randomBytes(3).toString('hex');
  const P = await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Ada', last_name: last, dob: '1950-02-02' } });
  const visit = async (transcript = 'Lens OU 1+ NS. Assessment: cataract OU. Plan: return 1 year.') => {
    const E = (await api('/encounters', { token: prov, body: { patient_id: P.patient_id, chief_complaint: 'check' } })).encounter_id;
    await api(`/encounters/${E}/findings`, { method: 'PUT', token: prov, body: { va_cc_od: '20/25', va_cc_os: '20/30', iop_od: 14, iop_os: 15 } });
    await api(`/encounters/${E}/process`, { token: prov, body: { transcript } });
    return E;
  };
  const page = await (await browser.newContext({ viewport: { width: 1536, height: 900 } })).newPage(); page.setDefaultTimeout(20000);
  page.on('dialog', (d) => d.accept()); page.on('pageerror', (e) => { throw e; });
  const email = own('provider@demo.example');
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
  await page.click('button:has-text("Sign in")');
  await page.waitForURL((u) => !u.pathname.match(/^\/?$/));

  const sign = async () => {
    const b = page.locator('[data-testid=review-sign], button:has-text("Review & Sign")').first();
    for (let i = 0; i < 100 && !(await b.isEnabled()); i++) await sleep(100);
    await b.click();
    if (await page.locator('[data-testid=workspace]').count()) await pressSign(page);
  };
  const open = async (E) => { await page.goto(WEB + '/visit?id=' + E); await page.locator('[data-testid=review-sign], button:has-text("Review & Sign")').first().waitFor({ state: 'attached' }); await page.waitForTimeout(2500); };
  const text = () => page.innerText('body');
  const says = async (rx, msg) => { for (let i = 0; i < 150; i++) { if (rx.test(await text())) return check(true, msg); await sleep(100); } throw new Error('FAILED: ' + msg + '\n' + (await text()).slice(0, 3000)); };
  const status = async (E) => (await api(`/encounters/${E}`, { token: prov })).status;
  const claims = (E) => +execFileSync('psql', [OWNER, '-At', '-c', `SELECT count(*) FROM billing_claims WHERE encounter_id = ${lit(E)}`], { encoding: 'utf8' });

  // 00. a diagnosis the dictation denies is asked about, and one click takes the code off
  const G = await visit('Lens OU 1+ NS. No glaucoma OS. Assessment: cataract OU. Plan: return 1 year.'); await open(G);
  await says(/dictation does not state it plainly \("No glaucoma OS\."\)/, 'a glaucoma code made from "No glaucoma OS" is asked about');
  if (process.env.E2E_SHOT) await page.screenshot({ path: process.env.E2E_SHOT.replace('.png', '-dx.png') });
  await page.locator('[data-testid=drop-dx]').first().click();
  await page.locator('[data-testid=drop-dx]').waitFor({ state: 'detached' });
  await sign(); await says(/Signed\./, 'removed with one click, then signed');
  const coded = execFileSync('psql', [OWNER, '-At', '-c', `SELECT string_agg(code, ',') FROM problems WHERE encounter_id = ${lit(G)}`], { encoding: 'utf8' }).trim();
  check(coded === 'H25.13', 'and the problem list has the cataract, not the glaucoma');

  // 0. an allergy added at the front desk while the visit is open is seen on coming back to the window, before signing; the note stays
  const A = await visit(); await open(A);
  await page.locator('#f-assessment_text, label:has-text("Assessment") textarea').first().fill('cataract OU, typed here');
  await api(`/patients/${P.patient_id}/allergies`, { token: prov, body: { substance: 'Latexol' } });
  await page.waitForTimeout(3500); check(!/Latexol/.test(await text()), 'the open screen does not know yet');
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await says(/Allergy\W+Latexol/, 'coming back to the window shows the new allergy');
  check(await page.locator('#f-assessment_text, label:has-text("Assessment") textarea').first().inputValue() === 'cataract OU, typed here', 'and what was typed is still there');

  // 1. stored on the server, the answer never arrives
  await page.route(`**/api/encounters/${A}/sign`, async (r) => { await r.fetch(); await r.abort(); });
  if (await page.locator('[data-testid=strip]').count()) check(/vision cc\s*20\/25/i.test(await page.innerText('[data-testid=strip]')), 'vision measured with glasses only is in the header, under its own name');
  await sign();
  await says(/Signed\. The connection dropped before the answer/, 'signed, answer lost: the screen finds out that it is signed');
  if (process.env.E2E_SHOT) await page.screenshot({ path: process.env.E2E_SHOT });
  await page.waitForTimeout(6000);
  check(!/Not signed|not saved|another window/i.test(await text()), 'and nothing on it says otherwise, also later');
  check(await status(A) !== 'in-progress' && claims(A) === 1, 'one signature, one claim');
  check(/Vision with correction\s+20\/25\s+20\/30/.test(await text()) && /Eye pressure\s+14( mmHg)?\s+15/.test(await text()), 'the signed note shows vision and pressure');

  // 2. the request never reached the server
  const B = await visit(); await open(B);
  if (await page.locator('[data-testid=strip]').count()) check(/vision cc\s*20\/25\s*same/i.test(await page.innerText('[data-testid=strip]')), 'and compared with the same measurement of the last visit');
  await page.route(`**/api/encounters/${B}/sign`, (r) => r.abort());
  await sign();
  await says(/No signature on the server so far: the visit is still open there/, 'never arrived: not signed, and it says why');
  await page.unroute(`**/api/encounters/${B}/sign`);
  await sign(); await says(/Signed\./, 'signing again works'); check(claims(B) === 1, 'once');

  // 3. stored, and then nothing gets through at all
  const C = await visit(); await open(C);
  let down = false;   // the network goes down together with the signature
  await page.route('**/api/encounters/**', (r) => (down ? r.abort() : r.continue()));
  await page.route(`**/api/encounters/${C}/sign`, async (r) => { await r.fetch(); down = true; await r.abort(); }, { times: 1 });
  await sign();
  await says(/not known yet whether this visit was signed/, 'server unreachable: it says that it does not know');
  check(!/Not signed/.test(await text()), 'and does not claim "not signed"');
  if (process.env.E2E_SHOT) await page.screenshot({ path: process.env.E2E_SHOT.replace('.png', '-unknown.png') });
  // still offline: signing again does not claim "not signed" either; a correction typed now is not in the signed note
  await sign(); await page.waitForTimeout(2500);
  check(/not known yet whether this visit was signed/.test(await text()) && !/Not signed/.test(await text()), 'signing again while offline: still "not known"');
  await page.locator('#f-assessment_text, label:has-text("Assessment") textarea').first().fill('TYPED-AFTER-SIGNING');
  down = false;
  await says(/Signed\. The connection dropped before the answer/, 'back online: it finds out by itself');
  check(/does NOT hold what you changed afterwards.*TYPED-AFTER-SIGNING/s.test(await text()), 'the later correction is named, not dropped');
  check(claims(C) === 1, 'still one claim');

  // 4. a slow server: the first signature is stored late, so a look at the visit still said "open" when signing was pressed again
  const D = await visit(); await open(D);
  let lying = true, first = true;
  await page.route(`**/api/encounters/${D}`, async (r) => { const a = await r.fetch(), j = await a.json(); await r.fulfill({ response: a, json: lying ? { ...j, status: 'in-progress' } : j }); });
  await page.route(`**/api/encounters/${D}/sign`, async (r) => { if (!first) { lying = false; return r.continue(); } first = false; await r.fetch(); await r.abort(); });
  await page.route(`**/api/encounters/${D}/physician-draft`, (r) => { if (r.request().method() === 'PUT' && !first) lying = false; return r.continue(); });
  await sign(); await says(/No signature on the server so far/, 'slow server: nothing seen yet');
  await sign(); await says(/Signed\. The connection dropped before the answer/, 'signing again finds the late signature');
  await page.waitForTimeout(2000);
  check(!/Not signed|could not be saved|could not check/i.test(await text()) && claims(D) === 1, 'and nothing says "not signed"; one claim');
  await browser.close(); console.log(`${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
