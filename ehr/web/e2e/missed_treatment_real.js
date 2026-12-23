// Real-stack check: a treatment the note maker missed is filed as what it was (web/lib/encounter/model.addWays).
//  1. "Avastin right eye today": the first button says "Intravitreal injection done today, right eye". One press files the procedure; the signing window
//     asks for the drug; the signed visit has the treatment and the claim line, and no order waits for an injection that was already given;
//  2. a planned laser stands as "To be done" first and becomes an order, without the heading "Plan:" and without the full stop;
//  3. words the plan holds already are not written a second time: "Keep as plan text only" answers the question.
// Synthetic patients only. Run: NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_REBUILD=1 E2E_SCRIPTS=missed_treatment_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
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
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const psql = (q) => execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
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
  const visit = async (transcript) => {
    const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Mara', last_name: 'Missed' + crypto.randomBytes(3).toString('hex'), dob: '1951-04-02', insurance_payer_id: 'DEMO1', insurance_member_id: 'M7' } });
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
    const t = (id) => page.getByTestId(id), shot = (n) => page.screenshot({ path: `${SHOTS}/missed_${n}.png` });
    const item = (words) => page.locator('[data-testid=review-item][data-open=true]', { hasText: words }), add = (words) => item(words).getByTestId('add-dictated');
    const open = async (E, words) => { await page.goto(`${WEB}/visit?id=${E}`); check(await visitScreen(page) === 'workspace', 'the new visit screen'); await item(words).waitFor(); await add(words).first().or(item(words).getByTestId('confirm-item')).first().waitFor(); };
    const sign = async () => {
      await page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; });
      await t('review-sign').click(); await t('sign-dialog').waitFor();
    };
    const tasks = async (P) => (await api('/tasks', { token: tech })).filter((x) => x.patient_id === P).map((x) => x.title);

    // ---- 1. given today
    const a = await visit('Vision 20/50 right eye. Assessment: wet macular degeneration right eye with active choroidal neovascularization. Plan: Avastin right eye today. Done without complication. Return in four weeks.');
    await open(a.E, 'Avastin right eye today');
    check(JSON.stringify(await add('Avastin right eye today').allInnerTexts()) === JSON.stringify(['Intravitreal injection done today, right eye', 'To be done: order, right eye']), 'both answers, each says exactly what it files, "done" first');
    const looks = await add('Avastin right eye today').evaluateAll((all) => all.map((b) => getComputedStyle(b).backgroundColor));
    check(looks[0] === looks[1], 'neither answer is highlighted');
    await shot('1_question'); await add('Avastin right eye today').first().click();
    await item('Avastin right eye today').waitFor({ state: 'detached' });
    check(true, 'one press answers the question');
    await t('dx-offer').first().click();
    await sign(); const drug = t('ask-drug-OD').locator('button', { hasText: 'bevacizumab' }); await drug.waitFor(); await shot('2_signing');
    check(true, 'the signing window asks which drug was given'); await drug.click(); await t('confirm-sign').click(); await t('signed-note').waitFor(); await shot('3_signed');
    const given = (await api(`/patients/${a.P}`, { token: prov })).treatments.map((x) => `${x.name} ${x.eye} ${x.drug}`);
    check(given.length === 1 && /^Intravitreal injection OD bevacizumab/.test(given[0]), 'the treatment history has the injection: ' + given.join());
    check(/67028/.test(psql(`SELECT string_agg(c::text, ' ') FROM billing_claims c WHERE encounter_id = '${a.E}'`)), 'the claim has the procedure');
    check(!(await tasks(a.P)).some((x) => /avastin|inject|drug/i.test(x)), 'no task waits for an injection that was already given');

    // ---- 2. planned
    const b = await visit('Assessment: posterior capsular opacification left eye. Plan: YAG capsulotomy left eye next week. Return in 2 months.');
    await open(b.E, 'YAG capsulotomy left eye next week').catch(async (e) => { console.log(await t('note').innerText()); throw e; });
    check(JSON.stringify(await add('YAG').allInnerTexts()) === JSON.stringify(['To be done: order, left eye', 'YAG capsulotomy done today, left eye']), 'planned words: "To be done" stands first');
    await add('YAG').first().click(); await item('YAG').waitFor({ state: 'detached' });
    await t('dx-offer').first().click();
    await sign(); await t('confirm-sign').click(); await t('signed-note').waitFor();
    check((await tasks(b.P)).includes('YAG capsulotomy left eye next week'), 'the order has neither "Plan:" nor a full stop');
    check(!(await api(`/patients/${b.P}`, { token: prov })).treatments.length, 'and nothing is in the treatment history');

    // ---- 3. the plan says it already
    const c = await visit('Assessment: dry eye both eyes. Plan: punctal plugs placed both lower lids today. Return in 3 months.');
    await open(c.E, 'punctal plugs'); const plan = () => page.locator('#f-plan_text').inputValue(), before = await plan(), keep = item('punctal plugs').getByTestId('confirm-item');
    check(/punctal plugs placed/.test(before) && await keep.innerText() === 'Keep as plan text only' && await add('punctal plugs').count() === 1, 'the plan holds the words: keep them, or make an order');
    await shot('4_plan'); await keep.click(); await item('punctal plugs').waitFor({ state: 'detached' });
    check(await plan() === before, 'nothing was written a second time');
    check(!errs.length, 'no page errors ' + errs.join(' | '));
    console.log('PASS missed_treatment_real');
  } catch (e) { await page?.screenshot({ path: `${SHOTS}/missed_failure.png`, fullPage: true }).catch(() => {}); throw e; }
  finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
