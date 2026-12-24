// Real-stack check: a dictated drug becomes a prescription with one press that shows the whole line (web/lib/encounter/model.addWays, backend/app/own_words.py).
//  1. a corneal ulcer: "Prescribe moxifloxacin, right eye: every hour around the clock" beside "plan text only", neither highlighted; the signed visit has the line;
//  2. the eye was not said: Right / Left / Both on the card, the button follows the choice; plan text only prescribes nothing;
//  3. "Continue ..." exactly as it stands on the chart: no question, and nothing is prescribed;
//  4. a treatment whose eye was not said: the card asks for it, the bar is not green before that, and the visit can be signed after one press.
//  5. no sure line: "Write the prescription" opens the words as medicine, eye and directions; the physician corrects them, one press files what the button says;
//  6. a drug left as plan text is one line in the signing window, which does not hold the signature; "Write it" opens the same form on the page.
// Synthetic patients only. Run: E2E_REBUILD=1 E2E_SCRIPTS=prescribe_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as missed_treatment_real.js)
  if (!users[seeded]) {
    const email = `rx-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const same = (a, b, msg) => check(JSON.stringify(a) === JSON.stringify(b), `${msg}: ${JSON.stringify(a)}`);
async function api(path, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + path, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${path} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example'), PROV = own('provider@demo.example');
  const visit = async (transcript, chart = []) => {
    const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Rita', last_name: 'Scripts' + crypto.randomBytes(3).toString('hex'), dob: '1951-04-02', insurance_payer_id: 'DEMO1', insurance_member_id: 'M7' } });
    for (const m of chart) await api(`/patients/${p.patient_id}/medications`, { token: tech, body: m });
    const E = (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id;
    await api(`/encounters/${E}/process`, { token: prov, body: { transcript } });
    return { P: p.patient_id, E };
  };
  const browser = await chromium.launch();
  let page;
  try {
    page = await (await browser.newContext({ viewport: { width: 1366, height: 900 }, deviceScaleFactor: 2 })).newPage(); const errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    const t = (id) => page.getByTestId(id), shot = (n) => page.screenshot({ path: `${SHOTS}/prescribe_${n}.png` });
    const item = (words) => page.locator('[data-testid=review-item][data-open=true]', { hasText: words }), press = (words, label) => item(words).getByRole('button', { name: label });
    const open = async (v, words) => { await page.goto(`${WEB}/visit?id=${v.E}`); check(await visitScreen(page) === 'workspace', 'the new visit screen'); if (!words) return; await item(words).waitFor();
      await item(words).locator('.acts button').first().waitFor(); };      // the answers come when the server has read the words, all at once
    const answers = (words) => item(words).locator('.acts button').allInnerTexts();
    const ready = () => page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; });
    const sign = async () => { const back = item('Follow-up'); if (await back.count()) { await back.getByTestId('add-dictated').click(); await back.waitFor({ state: 'detached' }); } await ready(); await t('review-sign').click(); await t('sign-dialog').waitFor(); await t('confirm-sign').click(); await t('signed-note').waitFor(); };
    const list = async (v) => (await api(`/patients/${v.P}`, { token: prov })).medications.map((m) => [m.name, m.eye, m.sig]);

    // ---- 1. an ulcer: the line, exactly as the button shows it
    const a = await visit('Cornea OD 2 mm central infiltrate with overlying defect. Assessment: corneal ulcer right eye. Plan: cultures taken. Moxifloxacin every hour right eye around the clock. No contact lens wear. Return tomorrow.');
    let release; const held = new Promise((f) => { release = f; });       // the server has not read the words yet: no answer stands there, so none can change under a finger
    await page.route('**/physician-draft**', async (r) => { if (r.request().method() === 'PUT') await held; await r.continue(); });
    await page.goto(`${WEB}/visit?id=${a.E}`); await item('Moxifloxacin').getByText('Reading the words').waitFor();
    check(await item('Moxifloxacin').locator('.acts button').count() === 0, 'no answers before the server has read the words'); release(); await item('Moxifloxacin').locator('.acts button').first().waitFor(); await page.unroute('**/physician-draft**');
    same((await answers('Moxifloxacin')).slice(0, 2), ['Prescribe moxifloxacin, right eye: every hour around the clock', 'Keep as plan text only'], 'the button says the whole line, beside keeping it as text (the plan holds the words already)');
    const looks = await item('Moxifloxacin').locator('.acts button').evaluateAll((all) => all.map((b) => getComputedStyle(b).backgroundColor));
    check(looks[0] === looks[1], 'neither answer is highlighted'); check(await item('Moxifloxacin').getByTestId('eye-pick').count() === 0, 'the eye was said: the card does not ask for it');
    await shot('1_ulcer'); await press('Moxifloxacin', /^Prescribe/).click(); await item('Moxifloxacin').waitFor({ state: 'detached' });
    await t('dx-offer').first().click(); await sign();
    same(await list(a), [['moxifloxacin', 'OD', 'every hour around the clock']], 'the signed visit prescribes it');

    // ---- 2. no eye was said
    const b = await visit('Assessment: iritis left eye. Prednisolone acetate every hour while awake. Cyclopentolate twice a day. Return in one week.');
    await open(b, 'Prednisolone');
    check((await answers('Prednisolone'))[0] === 'Prescribe prednisolone acetate: choose the eye first' && await press('Prednisolone', /^Prescribe/).isDisabled(), 'without an eye the button waits for it');
    await page.keyboard.press('1'); await page.waitForTimeout(400); check(await item('Prednisolone').count() === 1, 'key 1 does nothing before the eye is chosen');
    await item('Prednisolone').getByTestId('eye-pick').getByRole('button', { name: 'Left' }).click();
    check((await answers('Prednisolone'))[0] === 'Prescribe prednisolone acetate, left eye: every hour while awake', 'and follows the choice'); await shot('2_eye');
    await press('Prednisolone', /^Prescribe/).click(); await item('Prednisolone').waitFor({ state: 'detached' });
    check(await item('Cyclopentolate').getByTestId('eye-pick').locator('[aria-pressed=true]').count() === 0, 'the eye of one drug is not carried to the next');
    await item('Cyclopentolate').getByTestId('eye-pick').getByRole('button', { name: 'Left' }).click();
    await press('Cyclopentolate', 'Add to plan text only, left eye').click(); await item('Cyclopentolate').waitFor({ state: 'detached' });
    check(/Cyclopentolate twice a day, left eye/.test(await page.locator('#f-plan_text').inputValue()), 'plan text only: the words stand in the plan');
    await t('dx-offer').first().click(); await sign();
    same(await list(b), [['prednisolone acetate', 'OS', 'every hour while awake']], 'and only the other one is prescribed');

    // ---- 3. "continue" as it stands on the chart
    const words = 'Assessment: primary open angle glaucoma both eyes, stable. Plan: continue latanoprost at bedtime both eyes. Return in 6 months.', chart = [{ name: 'latanoprost', eye: 'OU', sig: 'at bedtime' }];
    const c = await visit(words, chart); await open(c); await t('note').waitFor(); await t('dx-offer').first().click(); await ready();
    check(await item('Latanoprost').count() === 0, 'the same drops as on the chart: nothing to ask'); await shot('3_continue'); await sign();
    same(await list(c), [['latanoprost', 'OU', 'at bedtime']], 'and the list is as it was');
    const d = await visit(words, [{ ...chart[0], eye: 'OD' }]); await open(d, 'Latanoprost'); check(true, 'another eye on the chart: it is asked about');

    // ---- 4. a treatment without its eye
    const e = await visit('Macula OS subretinal fluid. Assessment: wet macular degeneration left eye with active choroidal neovascularization. Plan: Eylea injected today, tolerated well. Return in four weeks.');
    await open(e, 'Eylea injected today');
    check(await press('Eylea injected', 'Intravitreal injection done today, eye to choose').count() === 1, 'the eye was not said with the injection');
    await press('Eylea injected', /done today/).click();
    const side = page.locator('[data-testid=review-item][data-open=true], [data-testid=requirement]', { hasText: '67028' }); await side.waitFor(); await t('dx-offer').first().click(); await page.waitForTimeout(2500);
    check(await t('review-sign').isDisabled() && await side.count() === 1 && await side.getByTestId('eye-pick').count() === 1, 'not ready to sign: one card asks for the eye'); await shot('4_side');
    await side.getByTestId('eye-pick').getByRole('button', { name: 'Left' }).click(); await sign();
    same((await api(`/patients/${e.P}`, { token: prov })).treatments.map((x) => [x.name, x.eye]), [['Intravitreal injection', 'OS']], 'one press later it is signed, with its eye');
    // ---- 5. no sure line: written from the words
    const f = await visit('Cornea OD 2 mm central infiltrate with overlying defect. Assessment: corneal ulcer right eye. Plan: Moxifloxacin every hour right eye, but she wants to think it over. No contact lens wear. Return tomorrow.');
    await open(f, 'Moxifloxacin');
    same((await answers('Moxifloxacin')).slice(0, 2), ['Write the prescription', 'Keep as plan text only'], 'an unsure line is offered for writing');
    const even = await item('Moxifloxacin').locator('.acts button').evaluateAll((all) => all.map((b) => getComputedStyle(b).backgroundColor)); check(new Set(even).size === 1, 'plan text only is not the highlighted answer');
    await press('Moxifloxacin', 'Write the prescription').click(); const form = t('write-rx'); await form.waitFor();
    check(/think it over/.test(await form.innerText()), 'what was said stands above the form'); check(await form.getByLabel('Directions').inputValue() === 'every hour, but she wants to think it over', 'nothing said was left out');
    await form.getByLabel('Directions').fill(''); check(await t('write-rx-file').isDisabled(), 'no directions, no prescription');
    await form.getByLabel('Directions').fill('every hour while awake'); check(await t('write-rx-file').innerText() === 'Prescribe moxifloxacin, right eye: every hour while awake', 'the button says what it files'); await shot('5_write');
    await t('write-rx-file').click(); await item('Moxifloxacin: a').waitFor({ state: 'detached' }); await t('dx-offer').first().click();
    await sign(); same(await list(f), [['moxifloxacin', 'OD', 'every hour while awake']], 'the signed visit prescribes what the physician wrote');

    // ---- 6. left as plan text: named in the signing window, holds nothing up
    const ulcer = 'Cornea OD 2 mm central infiltrate with overlying defect. Assessment: corneal ulcer right eye. Plan: Moxifloxacin every hour right eye around the clock. No contact lens wear. Return tomorrow.';
    for (const write of [true, false]) {
      const g = await visit(ulcer); await open(g, 'Moxifloxacin'); await press('Moxifloxacin', 'Keep as plan text only').click(); await t('dx-offer').first().click();
      const back = item('Follow-up'); if (await back.count()) await back.getByTestId('add-dictated').click();
      await ready(); await t('review-sign').click(); await t('not-prescribed').waitFor();
      check(/In the plan, not prescribed: “Moxifloxacin every hour right eye around the clock”/.test(await t('sign-dialog').innerText()), 'the signing window names the drug nobody prescribed'); check(await t('confirm-sign').isEnabled(), 'and does not hold the signature'); await shot('6_window');
      if (write) {
        await t('not-prescribed').getByRole('button').click(); await t('sign-dialog').waitFor({ state: 'detached' }); await t('write-rx').waitFor(); await shot('6_form');
        check(await t('write-rx').getByLabel('Directions').evaluate((e) => e === document.activeElement), 'the form is open on the page, the cursor in the directions');
        check(await t('review-sign').isDisabled() && /writing a prescription/.test(await page.locator('#sign-why').textContent()), 'a half written prescription cannot be lost by signing');
        await t('write-rx-file').click(); await ready(); await t('review-sign').click(); await t('sum-meds').waitFor(); await page.waitForTimeout(800); check(await t('not-prescribed').count() === 0, 'once written, the line is gone');
      }
      await page.waitForTimeout(800); await t('confirm-sign').click(); await t('signed-note').waitFor();
      same(await list(g), write ? [['moxifloxacin', 'OD', 'every hour around the clock']] : [], write ? 'written in two presses' : 'signed without it');
    }
    check(!errs.length, 'no page errors ' + errs.join(' | '));
    console.log('PASS prescribe_real');
  } catch (e) { await page?.screenshot({ path: `${SHOTS}/prescribe_failure.png`, fullPage: true }).catch(() => {}); throw e; }
  finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
