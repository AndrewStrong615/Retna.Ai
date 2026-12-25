// Technician intake on the REAL stack (next start + FastAPI + PostgreSQL; run by e2e/real_stack.sh): what is typed is never lost
// or silently changed. Before 2026-12-22, adding an allergy blanked every unsaved measurement, "16 ta" in the pressure box was
// saved as "no pressure" (with "Saved" on screen), and "20/25-2" was refused with a raw error.
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');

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
  const tech = await apiLogin('technician@demo.example'), doc = await apiLogin('provider@demo.example');
  const last = 'Intake' + crypto.randomBytes(3).toString('hex');
  const P = await api('/patients?confirm_new=true', { token: doc, body: { first_name: 'Ines', last_name: last, dob: '1950-02-02' } });
  const E = (await api('/encounters', { token: doc, body: { patient_id: P.patient_id, chief_complaint: 'AMD follow-up' } })).encounter_id;
  // an earlier visit ordered a test nobody has done yet
  const E0 = (await api('/encounters', { token: doc, body: { patient_id: P.patient_id } })).encounter_id;
  const n0 = await api(`/encounters/${E0}/process`, { token: doc, body: { transcript: 'Lens OS 2+ NS. Assessment: cataract OS. Plan: observe. Order visual field OU.' } });
  await api(`/encounters/${E0}/sign`, { token: doc, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n0[k]])) });
  const file = async () => (await api(`/encounters/${E}`, { token: doc })).findings ?? {};

  const page = await (await browser.newContext({ viewport: { width: 1536, height: 864 } })).newPage(); page.setDefaultTimeout(15000);
  page.on('pageerror', (e) => { throw e; });
  let asked = 0; page.on('dialog', (d) => { if (d.type() === 'prompt') return d.accept('typed on the wrong patient'); asked++; return d.dismiss().catch(() => {}); });   // "leave site?" -> stay
  const email = own('technician@demo.example');
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
  await page.click('button:has-text("Sign in")');
  await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
  await page.goto(`${WEB}/intake?id=${E}`);
  const box = (l) => page.locator(`[aria-label="${l}"]`), save = () => page.click('button:text-is("Save") >> nth=0');
  const allergy = page.locator('section:has(h3:text-is("Allergies"))'), shown = (t) => page.waitForSelector(`:text(${JSON.stringify(t)}):not(.savenote)`);   // the page's own word: the notice about an earlier save stays for 5 s

  await box('Reason for visit').fill('Flashes in the left eye since Friday');
  await page.click('button:has-text("Dilating drops given now")'); await box('Fields (confrontation) OS').fill('full');
  await box('VA corrected OD').fill('20/25-2'); await box('VA corrected OS').fill('cf 3ft');
  await box('IOP (mmHg) OD').fill('16 mmHg'); await box('IOP (mmHg) OS').fill('18');
  await shown('None recorded: ask the patient.');
  await allergy.locator('button.link').first().click(); await box('Substance (e.g. sulfa)').fill('NKDA'); await allergy.locator('button.primary').click();
  await shown('if the patient has none, use the button'); await allergy.locator('button.link').first().click();
  await page.click('button:has-text("Patient says: no known allergies")'); await shown('No known allergies: asked');
  check((await api(`/encounters/${E}`, { token: doc })).context.asked.allergies.known_none && !(await allergy.locator('.chip.bad').count()),
    'no known allergies: recorded as asked, never as an allergy called "NKDA"');
  await allergy.locator('button.link').first().click(); await box('Substance (e.g. sulfa)').fill('sulfa');
  await page.click('button:has-text("Save and send to doctor")'); await shown('Not sent yet');
  check(!(await api(`/encounters/${E}`, { token: doc })).intake_done_at, 'an allergy typed but not saved holds the hand-over');
  let f = await file();
  check(f.va_cc_od === '20/25 -2' && f.va_cc_os === 'CF 3 FT' && f.iop_od === 16 && f.iop_os === 18, 'letters missed, distance and "16 mmHg" are kept: ' + JSON.stringify([f.va_cc_od, f.va_cc_os, f.iop_od, f.iop_os]));

  const cc = async () => (await api(`/encounters/${E}`, { token: doc })).chief_complaint;
  check(await cc() === 'Flashes in the left eye since Friday' && f.visual_fields_os === 'full' && Math.abs(Date.now() - new Date(f.dilation_time)) < 120000, 'the reason in the patient\'s words, confrontation fields and the time of the drops reach the physician');

  await box('Pupils OD').fill('PERRL'); await box('IOP (mmHg) OS').fill('19');
  await allergy.locator('button.primary').click(); await page.waitForSelector('.chip:has-text("sulfa")'); await sleep(500);
  check(await box('Pupils OD').inputValue() === 'PERRL' && await box('IOP (mmHg) OS').inputValue() === '19', 'adding an allergy keeps the measurements typed and not saved yet');
  await page.evaluate(() => { location.href = '/worklist'; }); await sleep(700);
  check(asked === 1 && page.url().includes('/intake'), 'leaving with unsaved measurements asks first');

  await save(); await shown('Different from what is already on file');
  await page.click('button:has-text("Replace with my values")'); await shown('Saved');
  await box('IOP (mmHg) OD').fill('1b'); await save(); await shown('Not saved yet');
  f = await file();
  check(f.iop_od === 16 && f.iop_os === 19 && await box('IOP (mmHg) OD').inputValue() === '1b', 'a pressure that is not a number is refused by name and the one on file stays');
  check((await page.locator('text=Not saved yet').innerText()).includes('IOP (mmHg) OD "1b"'), 'the message names the box');

  await box('IOP (mmHg) OD').fill('17'); await save(); await page.click('button:has-text("Keep what is on file")');
  check(await box('IOP (mmHg) OD').inputValue() === '16', 'keeping the value on file puts it back');

  // a colleague changes a value meanwhile: the answer to a conflict covers only what was shown
  await box('IOP (mmHg) OS').fill('30'); await api(`/encounters/${E}/findings`, { method: 'PUT', token: doc, body: { pupils_os: 'APD' } });
  await save(); await shown('Different from what is already on file'); await box('Pupils OS').fill('normal');
  await api(`/encounters/${E}/findings`, { method: 'PUT', token: doc, body: { iop_os: 28, replaces: { iop_os: '19' } } });   // changed once more
  await page.click('button:has-text("Replace with my values")'); await shown('on file 28');
  check((await file()).iop_os === 28 && !(await page.locator('text={"conflicts"').count()), 'replacing asks again when the value on file is another one by now');
  await page.click('button:has-text("Replace with my values")'); await shown('on file APD');
  f = await file(); check(f.iop_os === 30 && f.pupils_os === 'APD', 'a value typed after the question is asked about on its own');
  await page.click('button:has-text("Keep what is on file")'); await shown('Saved');
  await box('IOP (mmHg) OS').fill(''); await save(); await shown('nothing (emptied)');
  check((await file()).iop_os === 30, 'emptying a value on file asks too'); await page.click('button:has-text("Keep what is on file")'); await shown('Saved');

  // slow network: the reload after an allergy answers after a later save, and a box is typed into while a save is under way
  let slow = 1; await page.route(`**/api/encounters/${E}`, async (r) => { if (slow-- > 0) { const a = await r.fetch(); await sleep(2500); await r.fulfill({ response: a }).catch(() => {}); } else await r.continue(); });
  await page.route(`**/api/encounters/${E}/findings`, async (r) => { await sleep(500); await r.continue(); });
  await allergy.locator('button.link').first().click(); await box('Substance (e.g. sulfa)').fill('penicillin'); await allergy.locator('button.primary').click(); await sleep(400);
  await box('EOM').fill('full OU'); await save(); await sleep(150);
  check(await box('EOM').isDisabled(), 'nothing can be typed while a save is under way'); await shown('Saved'); await sleep(2600);
  check(await box('EOM').inputValue() === 'full OU', 'a late answer never blanks a box');
  await page.unroute(`**/api/encounters/${E}`); await page.unroute(`**/api/encounters/${E}/findings`);

  // the server stored the value but its answer was lost: emptying the box afterwards must not pass for "nothing to save"
  await page.route(`**/api/encounters/${E}/findings`, async (r) => { await r.fetch(); await r.abort(); }, { times: 1 });
  await box('VA uncorrected OS').fill('20/60'); await save(); await sleep(800); await box('VA uncorrected OS').fill('');
  await page.click('button:has-text("Save and send to doctor")'); await shown('on file 20/60');
  check((await file()).va_sc_os === '20/60', 'a value whose save was never answered is asked about'); await page.click('button:has-text("Keep what is on file")'); await shown('Saved');

  await allergy.locator('.item:has-text("penicillin") button').click(); await allergy.locator('.item:has-text("penicillin")').waitFor({ state: 'detached' });
  check((await api(`/encounters/${E}`, { token: doc })).context.allergies.map((x) => x.substance).join() === 'sulfa', 'an allergy entered by mistake comes off the list, the others stay');

  // someone else changed the reason meanwhile
  await api(`/encounters/${E}/findings`, { method: 'PUT', token: doc, body: { chief_complaint: 'Flashes OS, urgent', replaces: { chief_complaint: await cc() } } });
  await box('Reason for visit').fill('Flashes');
  await allergy.locator('button.link').first().click(); await box('Substance (e.g. sulfa)').fill('latex'); await allergy.locator('button.primary').click();   // reloads the visit
  await page.waitForSelector('.chip:has-text("latex")'); await sleep(500); await save(); await shown('on file Flashes OS, urgent');
  check(await cc() === 'Flashes OS, urgent', 'a reason changed by someone else is never overwritten unseen'); await page.click('button:has-text("Keep what is on file")'); await shown('Saved');
  await page.click('button:has-text("Not given")'); await save(); await shown('nothing (emptied)'); await page.click('button:has-text("Replace with my values")'); await shown('Saved');
  const drops = (await file()).dilation_time, givenNow = await page.locator('button:has-text("Dilating drops given now")').count();
  check(drops == null && givenNow === 1, 'drops marked by mistake can be taken back' + (drops == null && givenNow === 1 ? '' : ` (on file: ${drops}; button: ${givenNow}; the page: ${(await page.innerText('main')).replace(/\s+/g, ' ').slice(0, 900)})`));

  // today's test, ordered last time, is filed on today's visit without leaving the page
  await shown('Orders still open from earlier visits'); check(await page.isVisible('.callout:has-text("isual field")'), 'an order still open from an earlier visit is shown while the patient is here');
  const im = page.locator('.imaging'); await im.locator('button:has-text("Add images")').click();
  await page.click('button:has-text("Save and send to doctor")'); await shown('images below are not uploaded');
  check(!(await api(`/encounters/${E}`, { token: doc })).intake_done_at, 'an upload not finished holds the hand-over');
  await im.locator('label:has-text("Type") select').selectOption('visual_field'); await im.locator('label:has-text("Study eye") select').selectOption('OU');
  const png = Buffer.from(await page.evaluate(() => { const c = document.createElement('canvas'); c.width = c.height = 64; c.getContext('2d').fillRect(9, 9, 30, 30); return c.toDataURL('image/png').split(',')[1]; }), 'base64');
  await im.locator('input[type=file]').setInputFiles({ name: 'vf.png', mimeType: 'image/png', buffer: png });
  await im.locator('label:has-text("Which eye") select').selectOption('OU'); await im.locator('button:text-is("Upload")').click(); await shown('Image stored');
  const [st] = (await api(`/patients/${P.patient_id}/imaging`, { token: doc })).studies;
  check(st.encounter_id === E && Date.now() - new Date(st.study_at) < 120000, 'the image belongs to this visit and carries its date');
  asked = 0;
  await page.click('button:has-text("Save and send to doctor")'); await page.waitForURL(/worklist/);
  check(asked === 0 && (await api(`/encounters/${E}`, { token: doc })).intake_done_at, 'handed over without a needless question');
  await browser.close();
  console.log(`PASS intake_real (${count} checks)`);
})().catch((e) => { console.error(e); process.exit(1); });
