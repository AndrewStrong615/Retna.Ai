// Real-stack check: glasses measurements (backend/app/refraction.py) are in the signed note or asked about, never gone.
//  1. said plainly: never into the note by itself, one press files the lines shown;  2. last time stands beside them;  3. an impossible number is refused by name, a number changed by hand is asked about;
//  4. words without usable numbers go into the plan;  5. the technician types them, the signed note holds them;  6. the doctor refines them with one press. Desktop, then an upright iPad.
// Synthetic patients only. Run: NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_REBUILD=1 E2E_SCRIPTS=refraction_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen, pressSign } = require('./visit');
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
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example'), PROV = own('provider@demo.example'), TECH = own('technician@demo.example');
  const PLAN = ' Cornea clear both eyes. Assessment: nuclear sclerotic cataract both eyes. Plan: return 1 year.';
  const browser = await chromium.launch();
  let page;
  try {
    for (const [name, viewport] of [['desktop', { width: 1366, height: 900 }], ['ipad', { width: 820, height: 1180 }]]) {
      console.log('--- ' + name);
      const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Gil', last_name: 'Glasses' + crypto.randomBytes(3).toString('hex'), dob: '1956-03-09', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' } });
      const visit = async (transcript) => { const e = (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id; if (transcript) await api(`/encounters/${e}/process`, { token: prov, body: { transcript } }); return e; };
      const ctx = async (who) => { const c = await browser.newContext({ viewport, hasTouch: name === 'ipad', deviceScaleFactor: 2 }); page = await c.newPage(); page.errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => page.errs.push(e.message)); page.on('dialog', (d) => d.accept());
        await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', who); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
        await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[who])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/)); return c; };
      let c = await ctx(PROV);
      const t = (id) => page.getByTestId(id), field = (k) => page.locator('#f-' + k), card = () => page.locator('[data-testid=review-item][data-open=true]', { hasText: 'Glasses numbers: ' });
      const open = async (e) => { await page.goto(`${WEB}/visit?id=${e}`); check(await visitScreen(page) === 'workspace', 'the new visit screen'); await t('note').waitFor(); };
      const steady = () => page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-item][data-open=true] [data-testid=confirm-item]'); return b && !b.disabled; });
      const shot = (n) => page.screenshot({ path: `${SHOTS}/glasses_${n}_${name}.png`, fullPage: name === 'ipad' });
      const signIt = async (look) => { await t('dx-offer').first().click(); await page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; }); await t('review-sign').click(); if (look) await look(); await pressSign(page); await t('signed-note').waitFor(); };
      const shown = (text) => t('signed-note').getByText(text, { exact: true }).waitFor();   // the record is read again after Sign
      const onFile = (e) => JSON.parse(psql(`SELECT json_build_array(refraction_od, refraction_os) FROM clinical_findings WHERE encounter_id = '${e}'`));

      // ---- 1. said plainly: never into the note by itself, one press files exactly what is shown
      let E = await visit('Costco numbers. Manifest refraction right eye minus 2.25 minus 0.50 axis 90 20/20, left eye minus 1.75 sphere 20/20. Add plus 2.00. Left only got to 20/40.' + PLAN); await open(E); await card().waitFor(); await steady();
      check(await field('refraction_od').count() === 0 && /-2\.25 -0\.50 x 090 add \+2\.00 20\/20/.test(await card().innerText()), 'nothing stands in the note yet, the card shows the line');
      check(/Costco numbers/.test(await card().innerText()) && /also said: "Left only got to 20\/40\."/.test(await card().innerText()), 'with the words around it'); await shot('asked_plain');
      await card().getByTestId('file-lines').click(); await page.waitForFunction(() => !document.querySelector('[data-testid=review-item][data-open=true]'));
      check(await field('refraction_od').inputValue() === '-2.25 -0.50 x 090 add +2.00 20/20' && await field('refraction_os').inputValue() === '-1.75 sphere add +2.00 20/20', 'one press: both eyes stand in the note, with the add');
      await shot('filed');
      const q = t('glasses-question'), yes = t('glasses-write'), none = t('glasses-none');
      await signIt(async () => {      // asked with the numbers, never answered in advance
        await q.waitFor(); check(/-2\.25 -0\.50 x 090 add \+2\.00/.test(await q.innerText()) && await yes.getAttribute('aria-pressed') === 'false' && await none.getAttribute('aria-pressed') === 'false', 'the signing window asks whether to write the prescription, with its numbers, and nothing is chosen');
        await page.waitForTimeout(800); const y = async () => (await t('confirm-sign').boundingBox()).y, at = await y(); check(/No answer/.test(await t('asks-left').innerText()), 'left open, staff will ask');
        await none.click(); await yes.click(); check(await yes.getAttribute('aria-pressed') === 'true' && await none.getAttribute('aria-pressed') === 'false' && await y() === at, 'one press answers, and nothing moved');
        await t('glasses-bill').click(); await page.waitForFunction(() => /92015/.test(document.querySelector('[data-testid=sum-codes]').innerText)); check(await y() === at, 'the refraction code is added only by a press'); await shot('sign'); });
      await shown('-2.25 -0.50 x 090 add +2.00 20/20'); check(true, 'the signed note shows them');
      check((await onFile(E))[1] === '-1.75 sphere add +2.00 20/20', 'and they are on file');
      const rx = t('signed-glasses'), sheet = t('rx-sheet'); check(/92015/.test(await t('signed-codes').innerText()), 'the claim holds 92015');
      await rx.getByText('-1.75 sphere add +2.00').waitFor(); await rx.scrollIntoViewIfNeeded(); await shot('signed');
      await page.goto(`${WEB}/summary?id=${E}`); await sheet.waitFor();
      check(/-2\.25\s+-0\.50\s+090\s+none\s+\+2\.00/.test(await sheet.innerText()) && /signed electronically by/.test(await sheet.innerText()) && await t('rx-slip').isVisible(), 'the page the front desk prints holds the prescription and the slip the patient signs');
      check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'nothing runs off the page'); await sheet.scrollIntoViewIfNeeded(); await shot('sheet');
      await page.evaluate(() => { window.print = () => {}; }); await page.getByRole('button', { name: 'Print', exact: true }).click(); await t('printed').getByText('Last printed').waitFor();
      if (name === 'desktop') { const pdf = await page.pdf({ path: `${SHOTS}/glasses_printed.pdf`, format: 'Letter', preferCSSPageSize: true }); check((pdf.toString('latin1').match(/\/Type\s*\/Page\b/g) ?? []).length === 2, 'on paper: the take-home page, then the prescription on a sheet of its own'); }
      // a correction of the note holds it until the physician has said that it still stands; other numbers replace it
      await page.goto(`${WEB}/visit?id=${E}`); await rx.waitFor(); await page.getByLabel('Amendment').fill('Right and left eye were swapped.'); await page.getByRole('button', { name: 'Add amendment' }).click(); await t('glasses-held').waitFor(); await shot('held');
      await page.goto(`${WEB}/summary?id=${E}`); await t('tell').waitFor(); check(await sheet.count() === 0 && /glasses prescription/.test(await t('tell').innerText()), 'a corrected note: the prescription does not print, and the front desk hears why');
      await page.goto(`${WEB}/visit?id=${E}`); await t('glasses-held').getByRole('button', { name: 'Still right' }).click(); await t('glasses-held').waitFor({ state: 'detached' });
      await t('glasses-correct').click(); await page.getByLabel('Glasses OD').fill('-1.75 -0.5'); await page.getByLabel('Reason').fill('eyes swapped'); await page.getByRole('button', { name: 'Save the prescription' }).click(); await rx.getByRole('alert').getByText(/axis/).waitFor(); check(await page.getByLabel('Glasses OD').inputValue() === '-1.75 -0.5', 'a cylinder without its axis is refused, and the words stay');
      await page.getByLabel('Glasses OD').fill('-1.75 add +2.00'); await page.getByLabel('Glasses OS').fill('-2.25 -0.50 x 90 add +2.00'); await page.getByRole('button', { name: 'Save the prescription' }).click(); await rx.getByText(/-2\.25 -0\.50 x 090 add \+2\.00/).waitFor(); await t('glasses-correct').waitFor(); await shot('corrected');
      await page.goto(`${WEB}/summary?id=${E}`); await sheet.waitFor(); check(/\(OS\)\s+-2\.25/.test(await sheet.innerText()) && await t('out-of-date').isVisible(), 'the corrected one prints, and the paper given before is out of date'); check(await t('rx-moved').isVisible(), 'the page says that older numbers in the words of the doctor do not count');

      // ---- 2. not sure whose numbers: one press files what is shown
      E = await visit('Right eye minus 2.50 minus 0.50 axis 90. Left eye minus 1.75.' + PLAN); await open(E); await card().waitFor(); await steady();
      check(/-2\.50 -0\.50 x 090/.test(await card().innerText()) && /-1\.75 sphere/.test(await card().innerText()) && await t('review-sign').isDisabled(), 'the question shows both lines, and the note cannot be signed');
      check(await t('glasses-od').count() === 0 || /Last time: -1\.75/.test(await t('glasses-od').innerText()), 'last time stands beside them');
      check((await card().locator('.acts button').allInnerTexts()).at(-1).startsWith('Leave it out'), '"Leave it out" is the last button');
      await shot('asked'); await card().getByTestId('file-lines').click(); await page.waitForFunction(() => document.querySelector('#f-refraction_os')?.value);
      await page.waitForFunction(() => !document.querySelector('[data-testid=review-item][data-open=true]'));
      check(await field('refraction_od').inputValue() === '-2.50 -0.50 x 090' && /Last time: -1\.75 sphere add \+2\.00 .*corrected after signing/.test(await t('glasses-od').innerText()), 'one press filed them; below stands last time, as it was corrected');
      check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'nothing runs off the page');
      await shot('pressed');
      // ---- 3. an impossible number cannot be signed
      await field('refraction_od').fill('-2.50 -0.50 x 190'); await field('refraction_od').blur(); await page.getByText('axis 190: an axis is 1 to 180').waitFor();
      check(await t('review-sign').isDisabled(), 'axis 190 is refused by name'); await shot('impossible');
      await field('refraction_od').fill('-2.5 -.5x19'); await field('refraction_od').blur();
      await page.getByTestId('glasses-otherwise').waitFor(); await steady(); check(/the note says something else/.test(await card().innerText()) && /-2\.50 -0\.50 x 019/.test(await t('glasses-otherwise').innerText()), 'another axis than the dictated one is asked about'); await shot('otherwise');
      check((await card().getByTestId('confirm-item').innerText()).startsWith('Keep the note as it is'), 'the button says what it does'); await card().getByTestId('confirm-item').click(); await signIt();
      check((await onFile(E))[0] === '-2.50 -0.50 x 019', 'corrected and signed, in the one written form');

      // ---- 4. words that hold no usable numbers go into the plan, or are left out
      E = await visit('Refraction right eye minus 2.25 minus 0.50 axis 190.' + PLAN); await open(E); await card().waitFor(); await steady();
      check(/axis 190: an axis is 1 to 180/.test(await card().innerText()) && await card().getByTestId('file-lines').count() === 0, 'what is wrong is said, and there is nothing to file');
      await card().getByTestId('words-into-plan').click(); await page.waitForFunction(() => /axis 190/.test(document.querySelector('#f-plan_text').value) && !document.querySelector('[data-testid=review-item][data-open=true]'));
      check(true, 'the words are in the plan, and the question is over');
      check(!page.errs.length, 'no page errors ' + page.errs.join(' | ')); await c.close();

      // ---- 5. the technician
      E = await visit(); c = await ctx(TECH); await page.goto(`${WEB}/intake?id=${E}`);
      const box = (e) => page.getByLabel(`Glasses (refraction) ${e}`); await box('OD').fill('-2.75 -0.50'); await box('OS').fill('-1.75'); await page.getByRole('button', { name: 'Save', exact: true }).click();
      await page.getByText(/needs its axis/).waitFor(); check(await box('OD').inputValue() === '-2.75 -0.50', 'a cylinder without its axis is refused by name, and stays in the box'); await shot('intake');
      await box('OD').fill('-2.75 -0.50 x 95'); await page.getByRole('button', { name: 'Save', exact: true }).click(); await page.waitForFunction(() => [...document.querySelectorAll('input')].some((i) => i.value === '-2.75 -0.50 x 095'));
      check((await onFile(E)).join() === '-2.75 -0.50 x 095,-1.75 sphere', 'saved in the one written form');
      check(!page.errs.length, 'no page errors ' + page.errs.join(' | ')); await c.close();
      await api(`/encounters/${E}/process`, { token: prov, body: { transcript: PLAN.trim() } }); c = await ctx(PROV); await open(E);
      check(/Technician today: -2\.75 -0\.50 x 095/.test(await t('glasses-od').innerText()), 'the doctor sees the technician’s numbers'); await shot('technician');
      await signIt(async () => { await t('glasses-question').waitFor(); check(/As the technician measured it/.test(await t('glasses-question').innerText()), 'it says that they are the technician\u2019s numbers'); });
      check(/No glasses prescription was written/.test(await t('signed-glasses').innerText()), 'the signed note says that there is none');
      await t('glasses-none-needed').click(); await t('glasses-none-needed').waitFor({ state: 'detached' }); check(/No glasses prescription is needed/.test(await page.getByTestId('signed-note').innerText()), 'left open at signing, answered on the signed note');
      await shown('-2.75 -0.50 x 095'); check(true, 'and they are in the signed note');
      // ---- 6. the doctor refines them: one press, and it says what it replaces
      E = await visit(); await api(`/encounters/${E}/findings`, { method: 'PUT', token: tech, body: { refraction_od: '-2.75', refraction_os: '-1.75' } });
      await api(`/encounters/${E}/process`, { token: prov, body: { transcript: 'MRx OD -3.00 OS -1.75.' + PLAN } }); await open(E); await card().waitFor(); await steady();
      check(/-3\.00 sphere\s+instead of -2\.75 sphere/.test(await card().innerText()) && !/-1\.75 sphere/.test(await card().locator('.xlines .what').first().innerText().then((x) => x.split('“')[0])), 'the line says what it stands instead of, and the eye that agrees is not asked about'); await shot('refined');
      await card().getByTestId('file-lines').click(); await page.waitForFunction(() => !document.querySelector('[data-testid=review-item][data-open=true]')); await signIt();
      check((await onFile(E)).join() === '-3.00 sphere,-1.75 sphere', 'signed with the doctor’s numbers'); check(!page.errs.length, 'no page errors ' + page.errs.join(' | ')); await c.close();
    }
    console.log('PASS refraction_real');
  } catch (e) { await page?.screenshot({ path: `${SHOTS}/refraction_failure.png`, fullPage: true }).catch(() => {}); throw e; }
  finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
