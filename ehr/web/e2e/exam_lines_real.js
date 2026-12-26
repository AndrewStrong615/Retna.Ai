// Real-stack check: spoken exam findings the note maker did not file are filed with ONE press (backend/app/said_findings.lines).
//  1. the question shows each line it understood (structure, eye, words) and quotes what it could not place;
//  2. a line without a sure eye asks right / left / both, nothing is picked in advance, and it stays out until one is picked;
//  3. one press writes exactly the lines shown into empty fields, never over something that stands there; nothing is written without it;
//  4. "Write it yourself" opens the exam, not the assessment;
//  5. the signed note holds the words. Desktop, then an upright iPad.
// Synthetic patients only. Run: NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_REBUILD=1 E2E_SCRIPTS=exam_lines_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen, menuItems } = require('./visit');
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
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), PROV = own('provider@demo.example');
  const visit = async () => {
    const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Lina', last_name: 'Lines' + crypto.randomBytes(3).toString('hex'), dob: '1956-03-09', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' } });
    return (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id;
  };
  // as the speech engine writes it: misheard and without full stops where one belongs
  // (two eyes compete for the chamber, so it is asked; "both eyes" alone is chosen)
  const SAID = 'Antireure chamber deep and quiet both eyes, right eye. Lens 2 plus nuclear sclerosis both eyes. Macular right eye intermediate drusen, no fluid. Pterygium nasal. Optic nerve, 0.3 pink and shark both eyes. Assessment: dry macular degeneration both eyes. Plan: return in six months.';
  const browser = await chromium.launch();
  let page;
  try {
    for (const [name, viewport] of [['desktop', { width: 1366, height: 900 }], ['ipad', { width: 820, height: 1180 }]]) {
      console.log('--- ' + name);
      const ctx = await browser.newContext({ viewport, hasTouch: name === 'ipad', deviceScaleFactor: 2 });
      page = await ctx.newPage(); const errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
      await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
      await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
      const E = await visit(), t = (id) => page.getByTestId(id), field = (k) => page.locator('#f-' + k), val = async (k) => await field(k).count() ? field(k).inputValue() : '';
      const open = async () => { await page.goto(`${WEB}/visit?id=${E}`); check(await visitScreen(page) === 'workspace', 'the new visit screen'); await page.waitForSelector('#tx'); };
      const card = page.locator('[data-testid=review-item]', { hasText: 'Exam: said, not in the note yet' }), row = (s) => card.locator(`li[data-structure=${s}]`), file = card.getByTestId('file-lines');
      const steady = () => page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-item][data-open=true] [data-testid=confirm-item]'); return b && !b.disabled; });
      const shot = (n) => page.screenshot({ path: `${SHOTS}/lines_${n}_${name}.png`, fullPage: name === 'ipad' });
      await api(`/encounters/${E}/process`, { token: prov, body: { transcript: SAID } }); await open(); await t('note').waitFor(); await card.waitFor(); await steady();

      // ---- 1. what was understood
      check(/Macula\s*OD\s*intermediate drusen, no fluid/.test((await row('macula').innerText()).replace(/\s+/g, ' ')), 'a line: structure, eye and the words');
      check(/pink and shark/.test(await t('exam-rest').innerText()) && !/drusen/.test(await t('exam-rest').innerText()), 'what could not be placed is quoted, and only that');
      check(await val('macula_od') === '' && await t('review-sign').isDisabled(), 'nothing is in the exam yet, and the note cannot be signed');
      // ---- 2. the eye
      check(await row('conjunctiva').getByRole('button').count() === 3 && await card.locator('[aria-pressed=true]').count() === 0, 'a pterygium with no eye: right, left or both, none picked');
      check(await row('macula').getByRole('button').count() === 0, 'a line with a sure eye does not ask');
      const n0 = +(await file.innerText()).match(/Put (\d+)/)[1];
      await row('conjunctiva').getByRole('button', { name: 'Right' }).click(); await row('conjunctiva').getByRole('button', { name: 'Left' }).click();
      check(+(await file.innerText()).match(/Put (\d+)/)[1] === n0 + 1 && await row('conjunctiva').locator('[aria-pressed=true]').innerText() === 'Left', 'one eye at a time, and the button counts the line');
      check(await file.evaluate((b) => b === document.querySelector('[data-testid=review-item][data-open=true] .acts button')), 'the button that files is the first one');
      check((await card.locator('.acts button').allInnerTexts()).at(-1).startsWith('Leave it out'), '"Leave it out" is the last one');
      check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'nothing runs off the page');
      await shot('before');
      check(/both eyes/.test(await row('anterior_chamber').innerText()), 'where the eye is asked although one was said, the sentence stands there');
      // ---- 3. one press
      await file.click(); await page.waitForFunction(() => document.querySelector('#f-macula_od')?.value); await steady();
      check(await val('macula_od') === 'intermediate drusen, no fluid' && await val('conjunctiva_os') === 'Pterygium nasal', 'one press filed the lines as shown');
      check(await val('conjunctiva_od') === '' && await val('anterior_chamber_od') === '' && await val('lens_od') === '2 plus nuclear sclerosis', 'nothing for the other eye, nothing for the line whose eye was not picked, and what stood there is as it was');
      check(await card.locator('li').count() === 1 && /deep and quiet/.test(await row('anterior_chamber').innerText()) && await file.isDisabled(), 'the line left over is still asked about');
      check(!/drusen/.test((await t('unasked').allInnerTexts()).join(' ')), 'what was filed is not listed as "not in the note"');
      // typed meanwhile: never overwritten, and that eye is not offered any more
      await page.getByTestId('exam-menu').click(); await page.locator('#exam-all').click(); await field('anterior_chamber_od').fill('1+ cell'); await field('anterior_chamber_od').blur();
      await page.waitForFunction(() => { const b = [...document.querySelectorAll('li[data-structure=anterior_chamber] button')]; return b.length === 1 && b[0].textContent === 'Left' && !b[0].disabled; });
      check(await file.isDisabled() && /Choose the eye/.test(await file.innerText()), 'with nothing picked there is nothing to press');
      check(true, 'an eye that was typed in is not offered any more');
      await row('anterior_chamber').getByRole('button', { name: 'Left' }).click(); await file.click(); await page.waitForFunction(() => document.querySelector('#f-anterior_chamber_os')?.value); await steady();
      check(await val('anterior_chamber_od') === '1+ cell' && await val('anterior_chamber_os') === 'deep and quiet', 'the other eye was filed, the typed one stands');
      // ---- 4. the rest by hand
      await page.getByTestId('exam-menu').click(); await page.locator('#exam-all').click(); await card.getByTestId('edit-item').click(); await page.waitForTimeout(100);
      check((await menuItems(page, 'exam-menu')).some((x) => /every exam field/.test(x.text) && x.on === 'true') && await field('optic_nerve_od').count() === 1, '"Write it yourself" opens the whole exam');
      check(await page.evaluate(() => !/^f-/.test(document.activeElement?.id ?? '')), 'the cursor stands in no field while the eye is not known');
      for (const e of ['od', 'os']) { await field('optic_nerve_' + e).fill('0.3, pink and sharp'); await field('optic_nerve_' + e).blur(); }
      await steady().catch(() => {}); await shot('after');
      check(!/“Optic nerve”/.test((await t('unasked').allInnerTexts()).join(' ')), 'a structure that is filled in is not called missing');
      if (await card.count()) await card.getByTestId('confirm-item').click();
      await page.waitForFunction(() => !document.querySelector('[data-testid=review-item][data-open=true]')); await open(); await t('note').waitFor();
      check(await val('macula_od') === 'intermediate drusen, no fluid' && await val('conjunctiva_os') === 'Pterygium nasal', 'opened again: the same');
      // ---- 5. signed
      await t('dx-offer').first().click(); await page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; });
      await t('review-sign').click(); await t('confirm-sign').click(); await t('signed-note').waitFor();
      const f = JSON.parse(psql(`SELECT row_to_json(f) FROM clinical_findings f WHERE encounter_id = '${E}'`));
      check(f.macula_od === 'intermediate drusen, no fluid' && f.conjunctiva_os === 'Pterygium nasal' && !f.conjunctiva_od && !f.macula_os && f.anterior_chamber_od === '1+ cell', 'the signed exam holds exactly that');
      check(!errs.length, 'no page errors ' + errs.join(' | '));
      await ctx.close();
    }
    console.log('PASS exam_lines_real');
  } catch (e) { await page?.screenshot({ path: `${SHOTS}/exam_lines_failure.png`, fullPage: true }).catch(() => {}); throw e; }
  finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
