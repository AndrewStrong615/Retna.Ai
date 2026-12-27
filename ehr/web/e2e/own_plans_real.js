// Real-stack check of the doctor's own plans (backend/app/own_plans.py, components/encounter/MyPlans.tsx), built with NEXT_PUBLIC_ASSISTANT=1:
//  1. a doctor who never saved one sees nothing of it; 2. "save this plan as my dry eye plan" shows what is kept and what stays out, one press saves it, a name is never replaced unasked;
//  3. at another patient: never by itself; one card, the eye once, no drug that is on the list or that she is allergic to, today's words win; one press files exactly the ticked rows, once;
//  4. dictated only behind "Chart"; what changed between the look and the press is shown, not filed; 5. rename and delete.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=own_plans_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { assistant, inMenu, menuItems } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
// The microphone is Chromium's pretend one; only the speech model is replaced, by a worker that hears nothing until the test says what (window.__auto = false, then __hearAll).
const EARS = () => {
  window.__posts = []; window.__auto = true;
  window.Worker = class {
    constructor() { window.__ears = this; setTimeout(() => this.onmessage?.({ data: { type: 'ready' } }), 50); }
    postMessage(m) { if (!m.audio) return; if (window.__auto) setTimeout(() => window.__hear(m.id, ''), 20); else window.__posts.push(m.id); }
    terminate() {}
  };
  window.__hear = (id, text) => window.__ears.onmessage({ data: { type: 'text', id, text } });
  window.__hearAll = (text) => { const all = [...new Set(window.__posts)]; window.__posts = []; window.__auto = true; all.forEach((id, i) => window.__hear(id, i === all.length - 1 ? text : '')); };
};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `op-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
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
  const visit = async (first) => { const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: first, last_name: 'Ownplan' + crypto.randomBytes(3).toString('hex'), dob: '1956-03-09' } }); return { p: p.patient_id, e: (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id }; };
  const A = await visit('Orla'), B = await visit('Petra');
  await api(`/patients/${B.p}/allergies`, { token: prov, body: { substance: 'Erythromycin', reaction: 'rash' } }); await api(`/patients/${B.p}/medications`, { token: prov, body: { name: 'Restasis 0.05%', eye: 'OU', sig: 'twice a day' } });
  const copy = (e) => JSON.parse(psql(`SELECT content FROM physician_drafts WHERE encounter_id = '${e}' ORDER BY revision DESC LIMIT 1`) || 'null'), saved = () => psql(`SELECT name FROM own_plans o JOIN users u ON u.user_id = o.provider_id WHERE u.email = ${lit(PROV)} AND gone_at IS NULL ORDER BY name`).split('\n').filter(Boolean);
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] }), ctx = await browser.newContext({ viewport: { width: 1366, height: 900 }, permissions: ['microphone'], timezoneId: 'UTC' }); await ctx.addInitScript(EARS);
  const page = await ctx.newPage(), errs = [], asked = []; let stay = false; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => { asked.push(d.message()); return stay ? d.dismiss() : d.accept(); });
  const t = (id) => page.getByTestId(id), box = page.locator('#tx'), card = t('my-plan'), sign = t('review-sign'), shot = async (n) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${n}.png` }); } };
  const tell = async (words) => { await t('ask-box').fill(words); await t('ask-box').press('Enter'); await page.waitForTimeout(250); }, until = async (f) => { for (let i = 0; i < 60 && !f(); i++) await page.waitForTimeout(150); };
  const rows = async () => (await t('plan-rows').locator('li').evaluateAll((all) => all.map((x) => [x.querySelector('input').checked, x.innerText.replace(/\s+/g, ' ').trim()]))), flat = async (l) => (await l.innerText()).replace(/\s+/g, ' ');
  const open = async (e) => { await page.goto(`${WEB}/visit?id=${e}`); await t('dictation').waitFor(); await assistant(page, 'screen'); };
  const say = async (words) => { await page.waitForTimeout(500); await t('dict-toggle').click(); await page.waitForFunction(() => document.querySelector('[data-testid=dictation]').dataset.phase === 'recording'); await page.evaluate(() => { window.__auto = false; }); await page.waitForTimeout(1500); await t('dict-toggle').click();
    await page.waitForFunction(() => window.__posts.length > 0); await page.waitForTimeout(400); await page.evaluate((w) => window.__hearAll(w), words); await page.waitForFunction(() => !/recording|finalizing/.test(document.querySelector('[data-testid=dictation]').dataset.phase)); };
  const note = async (words) => { await box.fill(words); await t('structure').click(); await t('note').waitFor(); await page.locator('[data-testid=save-state][data-s=saved]').waitFor(); };
  try {
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));

    // ---- 1. a doctor without plans
    await open(A.e); check(await card.count() === 0 && !(await menuItems(page, 'assistant-menu')).some((x) => x.id === 'my-plans'), 'a doctor who never saved a plan sees nothing of it');
    await tell('my dry eye plan'); await t('plan-missing').waitFor(); check(/no plan called “dry eye”/.test(await flat(card)), 'asked for all the same: one line says so'); await t('plan-never').click();
    await tell('save this plan as my dry eye plan'); check(/Make the note first/.test(await flat(card)), 'without a note there is nothing to save'); await t('plan-never').click(); check(await card.count() === 0, 'and it goes away');

    // ---- 2. saved from a finished note
    await note('Punctate staining both eyes. Assessment: dry eye syndrome both eyes. Plan: warm compresses twice a day.');
    for (const words of ['start Restasis twice a day both eyes', 'start erythromycin ointment at bedtime both eyes', 'order an OCT of the nerve both eyes', 'return in 6 weeks']) { const was = JSON.stringify(copy(A.e)); await tell(words); await t('ready-add').click(); await until(() => JSON.stringify(copy(A.e)) !== was); }
    { const plan = page.locator('#f-plan_text'); await plan.fill(`${(await plan.inputValue()).replace(/\.?$/, '.')} Orla should call her daughter.`); await until(() => /daughter/.test(copy(A.e).findings.plan_text)); }
    await tell('save this plan as my usual dry eye plan'); await t('plan-rows').waitFor(); let r = await rows();
    check(r.length === 5 && r.every((x) => x[0]) && /Restasis/.test(r[0][1]) && r.some((x) => /OCT/i.test(x[1])) && r.some((x) => /6 weeks/.test(x[1])) && r.some((x) => /Warm compresses/i.test(x[1])) && !/right eye|both eyes/i.test(r.join()), 'exactly what would be kept, without an eye: ' + JSON.stringify(r));
    check(/Orla should call her daughter\.? “Orla” is a name of this patient/.test(await flat(t('plan-out'))) && await t('plan-name').inputValue() === 'dry eye', 'what is about this patient stays out, and says why: ' + await flat(t('plan-out'))); await shot('plan-save');
    check(await sign.isDisabled() || !await sign.isVisible(), 'an open card holds the signature'); stay = true; await page.locator('a[href*="/patient"]').first().click(); await page.waitForTimeout(700); stay = false; check(/not saved yet/.test(asked.at(-1) ?? '') && await card.count() === 1, 'leaving asks: ' + asked.at(-1));
    await t('plan-save').dblclick(); await until(() => saved().length); await card.waitFor({ state: 'detached' }); check(JSON.stringify(saved()) === '["dry eye"]' && /Saved as your own plan “dry eye”/.test(await t('sync-notice').innerText()), 'a double click saves it once');
    await tell('save this plan as my dry eye plan'); await t('plan-rows').locator('input').first().uncheck(); await t('plan-save').click(); await t('plan-replace').waitFor(); check(/You have a plan called “dry eye” already/.test(await flat(card)) && saved().length === 1, 'the same name is asked about'); await shot('plan-replace');
    await t('plan-never').click(); check((await api('/own-plans', { token: prov }))[0].rows.length === 5, 'nothing was replaced');
    check(await page.evaluate(() => document.activeElement?.dataset.testid) === 'ask-box', 'the cursor is back in the ask box, where no letter is a shortcut');
    await tell('save this plan as my red eye plan'); await t('plan-rows').waitFor(); await t('plan-rows').locator('input').first().uncheck(); await tell('my dry eye plan'); check(/closed and not saved/.test(await t('plan-note').innerText()), 'a card with ticks is not put away in silence'); await t('plan-never').click();
    await tell('save this plan as my red eye plan'); await t('plan-rows').waitFor(); await t('plan-rows').locator('input').first().uncheck(); await t('plan-save').click(); await card.waitFor({ state: 'detached' });
    { const red = (await api('/own-plans', { token: prov })).find((x) => x.name === 'red eye'); check(red?.rows.length === 4 && !/Restasis/.test(red.rows.join()), 'only the ticked rows are saved: ' + JSON.stringify(red?.rows));
      // the plan is deleted in another window while its card is open
      await tell('my red eye plan'); await t('plan-nothing').waitFor(); await api(`/own-plans/${red.plan_id}/remove`, { token: prov, body: {} }); await card.getByRole('button', { name: 'left eye' }).click(); await t('plan-missing').waitFor(); check(/no plan called “red eye”/.test(await flat(card)), 'a plan deleted elsewhere is said to be gone'); await t('plan-never').click(); }

    // ---- 3. another patient: nothing by itself, then one card, one press
    await open(B.e); await note('Punctate staining both eyes. Assessment: dry eye syndrome both eyes. Plan: she wants to wait with new tests.'); check(await card.count() === 0, 'never offered by itself, whatever the diagnosis');
    await tell('do my dry eye plan'); await t('plan-rows').waitFor(); r = await rows(); check(await t('plan-file').isDisabled() && /Choose the eye first/.test(await t('plan-file').innerText()), 'the eye is asked once');
    check(/Restasis.*On the medication list already/.test(await flat(t('plan-out'))) && /erythromycin.*allerg/i.test(await flat(t('plan-out'))) && !/Restasis|erythromycin/.test(r.join()), 'not offered: a drug on the list, a drug she is allergic to: ' + await flat(t('plan-out')));
    const test = r.find((x) => /OCT/i.test(x[1])); check(test && !test[0] && /Said today: “.*wait with new tests/.test(test[1]), 'what was said today wins, and is quoted: ' + JSON.stringify(test)); await shot('plan-use');
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); await card.scrollIntoViewIfNeeded(); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `fits a screen ${w} wide`); await shot('plan-use-' + w); } await page.setViewportSize({ width: 1366, height: 900 });
    for (const li of await t('plan-rows').locator('label').all()) await li.click(); await page.waitForTimeout(100); check((await rows()).every((x) => x[0]), 'all ticked by hand now: ' + JSON.stringify(await rows()));
    await api(`/patients/${B.p}/allergies`, { token: prov, body: { substance: 'Latex', reaction: 'rash' } });      // the chart changes, but nothing the card shows
    { let n = 0; await page.route('**/use-plan', (x) => (n++, x.abort())); await card.getByRole('button', { name: 'left eye' }).click(); await t('plan-file').click(); await card.locator('.bad').waitFor({ timeout: 40000 }); check(n > 1 && !copy(B.e).orders.length, 'no connection: nothing is filed, and it says so'); await page.unroute('**/use-plan'); }
    await card.getByRole('button', { name: 'right eye' }).click(); await card.getByRole('button', { name: 'left eye' }).click(); await t('plan-file').dblclick(); await until(() => copy(B.e).orders.length); await card.waitFor({ state: 'detached' }); await page.waitForTimeout(900); const c = copy(B.e);
    check(c.orders.length === 1 && c.orders[0].eye === 'OS' && /OCT/i.test(c.orders[0].title) && c.medications.length === 0 && /6 weeks/.test(c.follow_up) && (c.findings.plan_text.match(/Warm compresses/gi) ?? []).length === 1, 'one press files exactly the ticked rows, once: ' + JSON.stringify([c.orders, c.follow_up, c.findings.plan_text]));
    const items = (await t('review-item').allInnerTexts()).join(' | '); check(!/OCT|6 weeks|compresses/i.test(items), 'and nobody asks who dictated them: ' + items); await shot('plan-filed');
    await tell('my dry eye plan'); await t('plan-nothing').waitFor(); check(/In this note already/.test(await flat(t('plan-out'))), 'the same again has nothing to add'); await t('plan-never').click();
    // something changes between the look and the press
    await box.fill(await box.inputValue() + ' Macula flat both eyes.');
    // ---- 4. dictated: only behind "Chart", only a saved name
    const C = await visit('Quinn'); await open(C.e); await say('Cornea clear both eyes. My dry eye plan helped. Assessment: dry eye.'); check(await card.count() === 0 && /My dry eye plan helped/.test(await box.inputValue()), 'an ordinary sentence stays in the text');
    await say('Chart, my dry eye plan, both eyes.'); await t('plan-rows').waitFor(); check(!/my dry eye plan, both/i.test(await box.inputValue()) && await card.getByRole('button', { name: 'both eyes' }).getAttribute('aria-pressed') === 'true', 'dictated: one card with the eye that was said, no word of it in the text');
    check(await t('plan-file').count() === 0 && await t('plan-waits').count() === 1, 'before the note it only shows what it would do'); await t('structure').click(); await t('note').waitFor(); await t('plan-file').waitFor();
    // a change between the look and the press is shown, not filed
    await page.waitForTimeout(1200); await api(`/patients/${C.p}/allergies`, { token: prov, body: { substance: 'Cyclosporine', reaction: 'swelling' } }); await t('plan-file').click(); await t('plan-changed').waitFor(); check(/Restasis/.test(await flat(t('plan-out'))) && !/Restasis/.test((await rows()).join()) && !(copy(C.e)?.medications.length), 'an allergy written down meanwhile: the card shows it, nothing was filed'); await shot('plan-changed');
    await t('plan-file').click(); await until(() => copy(C.e)?.medications.length); check(copy(C.e).medications.map((m) => [m.name, m.eye]).join() === 'erythromycin ointment,OU', 'pressed again: what is allowed is filed: ' + JSON.stringify(copy(C.e).medications));

    // ---- 5. the small list
    await inMenu(page, 'assistant-menu', 'my-plans'); await t('plan-line').waitFor(); await t('plan-rename').click(); await t('plan-newname').fill('dry eye, step 1'); await card.getByRole('button', { name: 'Rename' }).last().click(); await until(() => saved()[0] === 'dry eye, step 1'); await page.waitForTimeout(400); check(saved()[0] === 'dry eye, step 1' && /dry eye, step 1/.test(await flat(card)), 'renamed'); await shot('plan-list');
    await t('plan-delete').click(); await t('plan-delete-yes').click(); await until(() => !saved().length); await page.getByText('You have saved no plan yet.').waitFor(); await t('plan-never').click(); check(!saved().length && !(await menuItems(page, 'assistant-menu')).some((x) => x.id === 'my-plans'), 'deleted, and gone from the menu');
    check(errs.length === 0, 'no page errors ' + errs.join(' | ')); console.log('my own plans: all checks passed');
  } catch (e) { await page.screenshot({ path: '/tmp/own-plans-failed.png', fullPage: true }).catch(() => {}); console.error('card:', await card.innerText().catch(() => ''), '\ntext:', await box.inputValue().catch(() => '')); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
