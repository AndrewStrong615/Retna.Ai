// Real-stack check of a correction said about the finished note (backend/app/corrections.py, lib/encounter/useCorrections.ts, components/encounter/Corrections.tsx) and of questions
// about today's note (lib/assistant/note.ts), built with NEXT_PUBLIC_ASSISTANT=1:
//  1. dictated after the note, assistant off: a row with before and after, nothing changes without its press; the press changes the box and the plan's sentence, takes the words out of the text and
//     raises no question of its own; Undo brings all of it back;
//  2. typed and asked by a press at the assistant: the same row; "Leave the note as it is"; "undo that"; what is no whole known correction is what it was before;
//  3. two that fit are two rows; a row nobody pressed holds nothing back;
//  4. the five questions of the audit are answered from today's note first, and "no entry holds" never stands above words of today.
//  5. a new note made after corrections (backend/app/kept.py) holds them: nothing old comes back without a question, up to the signed record;
//  6. words added later that name the old value ask with both values, the press decides, and "Take it out" answers the question about the order it takes out.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=correct_note_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { assistant, pressSign } = require('./visit');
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
    const email = `do-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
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

const WORDS = 'Cornea clear both eyes. Optic nerve right eye 0.7. Optic nerve left eye 0.6. Macula flat both eyes. Assessment: primary open angle glaucoma both eyes, mild, stable. Plan: start timolol twice a day both eyes. Order OCT optic nerve both eyes. Order visual field both eyes. Return in 4 months.';

(async () => {
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), PROV = own('provider@demo.example');
  const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Cora', last_name: 'Correct' + crypto.randomBytes(3).toString('hex'), dob: '1953-04-11' } });
  const visit = async () => (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id; let E = await visit();
  const copy = () => { const c = psql(`SELECT content FROM physician_drafts WHERE encounter_id = '${E}' ORDER BY revision DESC LIMIT 1`); return c ? JSON.parse(c) : null; }, notes = () => +psql(`SELECT count(*) FROM notes WHERE encounter_id = '${E}' AND kind = 'ai_draft'`);
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] }), ctx = await browser.newContext({ viewport: { width: 1366, height: 900 }, deviceScaleFactor: process.env.E2E_SHOTS ? 2 : 1, permissions: ['microphone'], timezoneId: 'UTC' }); await ctx.addInitScript(EARS);
  const page = await ctx.newPage(), errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
  const t = (id) => page.getByTestId(id), box = page.locator('#tx'), row = t('fix'), shot = async (n) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${n}.png` }); } };
  const text = () => box.inputValue(), rows = async () => (await row.allInnerTexts()).map((x) => x.replace(/\s+/g, ' ').trim()), items = async () => (await page.locator('[data-testid=review-item][data-open=true]').allInnerTexts()).map((x) => x.replace(/\s+/g, ' '));
  const until = async (f, msg) => { for (let i = 0; i < 80; i++) { if (await f()) return; await page.waitForTimeout(150); } throw new Error('FAILED waiting: ' + msg + ' ' + JSON.stringify(await rows().catch(() => ''))); };
  const saved = () => page.locator('[data-testid=save-state][data-s=saved]').waitFor(), tell = async (words) => { await t('ask-box').fill(words); await t('ask-box').press('Enter'); await page.waitForTimeout(500); };
  const lost = async (words) => { await box.fill((await text() + ' ' + words).trim()); };
  try {
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    await page.goto(`${WEB}/visit?id=${E}`); await t('dictation').waitFor();
    await box.fill(WORDS); await t('structure').click(); await t('note').waitFor(); await page.waitForTimeout(1500);

    // ---- 1. said after the note, the assistant is off
    const asked = await items(), n0 = notes();
    await lost('Cancel the OCT.'); await row.waitFor(); check(/Take out the order: .*OCT optic nerve both eyes In the plan: .*OCT optic nerve both eyes comes out/.test((await rows())[0]), 'before and after, with the plan sentence: ' + await rows()); await shot('correct-row');
    check(/OCT/.test(JSON.stringify((copy() ?? { orders: ['OCT'] }).orders)), 'nothing changes without the press');
    await row.getByTestId('fix-press').dblclick(); await t('corrected').waitFor(); await saved(); await until(() => copy() && !/OCT/.test(JSON.stringify(copy().orders)), 'the order is out');
    check(!/OCT/.test(copy().findings.plan_text) && /visual field/.test(copy().findings.plan_text) && copy().billing.diagnostics.length === 0 && copy().orders.length === 1, 'the order and its sentence in the plan are out, nothing else, and no code came: ' + copy().findings.plan_text);
    check(!/Cancel the OCT/.test(await text()) && notes() === n0, 'its words are carried out: they left the text, and no new draft was made'); await until(async () => (await items()).length <= asked.length, 'no question of its own'); await shot('correct-done');
    await t('correct-undo').click(); await until(() => /OCT/.test(JSON.stringify(copy().orders)), 'undone'); check(/OCT/.test(copy().findings.plan_text) && /Cancel the OCT\./.test(await text()), 'Undo brings back the order, the sentence and the words'); await row.waitFor();
    await box.fill((await text()).replace(' Cancel the OCT.', '')); await until(async () => await row.count() === 0, 'words gone, row gone');
    await lost('Take out the timolol.'); await row.waitFor(); check(/timolol/i.test((await rows())[0]), 'a drug: ' + await rows()); await row.getByTestId('fix-press').click(); await until(() => !/timolol/i.test(copy().findings.plan_text), 'the drug is out of the plan');
    await until(async () => !(await items()).some((x) => /timolol/i.test(x)), 'and no question about it is left'); check(copy().medications.length === 0, 'nothing is prescribed');

    // ---- 2. at the assistant
    await assistant(page, 'screen'); await page.waitForTimeout(300);
    await tell('Return in 3 months instead'); await row.waitFor(); check(/Follow-up: Return in 4 months → Return in 3 months In the plan: Return in 4 months → Return in 3 months/.test((await rows())[0]) && await t('ask-drop').count() === 0, 'typed: the row, no panel over it: ' + await rows()); await shot('correct-typed');
    check(/4 months/.test(copy().follow_up), 'and nothing is changed yet'); await t('fix-away').click(); await until(async () => await row.count() === 0, 'put away'); check(/4 months/.test(copy().follow_up), 'left as it is');
    await tell('Return in 3 months instead'); await row.getByTestId('fix-press').click(); await until(() => /3 months/.test(copy().follow_up), 'changed'); check(/Return in 3 months/.test(copy().findings.plan_text) && !/4 months/.test(copy().findings.plan_text), 'the plan says it, too'); await page.waitForTimeout(800); check(!(await items()).some((x) => /months/.test(x)), 'nobody asks who said 3 months: ' + (await items()).join(' | '));
    await tell('undo that'); await until(() => /4 months/.test(copy().follow_up), '"undo that"');
    await until(async () => await row.count() === 1, 'the row is back'); await t('fix-away').click();
    await tell('The right optic nerve is 0.6, not 0.7'); await row.getByTestId('fix-press').click(); await until(() => copy().findings.optic_nerve_od === '0.6', 'the cup'); check(copy().findings.optic_nerve_os === '0.6' && copy().findings.macula_od === 'flat', 'one box, one eye');
    await tell('Make it moderate, not mild'); await row.getByTestId('fix-press').click(); await until(() => /moderate/.test(copy().findings.assessment_text), 'the stage'); check(!/mild/.test(copy().findings.assessment_text), 'the old one is gone');
    await tell('Macula left eye has drusen, sorry'); await row.getByTestId('fix-press').click(); await until(() => copy().findings.macula_os === 'drusen', 'the macula'); check(copy().findings.macula_od === 'flat', 'of that eye only');
    const was = JSON.stringify(copy()); await tell('stop timolol'); await page.waitForTimeout(600); check(await row.count() === 0 && JSON.stringify(copy()) === was, '"stop timolol" is no correction of the note');
    await tell('take out the drops'); await page.waitForTimeout(600); check(await row.count() === 0 && JSON.stringify(copy()) === was, 'nor is anything that is not sure');

    // ---- 3. two that fit; and a row holds nothing back
    await t('ready').first().waitFor({ timeout: 800 }).catch(() => {}); for (const b of await t('ready-away').all()) await b.click().catch(() => {});
    await tell('order an OCT of the macula, right eye'); await t('ready-add').click(); await until(() => copy().orders.filter((o) => /OCT/.test(o.title)).length === 2, 'two OCTs'); await tell('cancel the OCT'); await until(async () => await row.count() === 2, 'two rows'); await shot('correct-two');
    const bar = await t('sign-bar').innerText().catch(() => ''); check(!/correction/i.test(bar), 'the row is not among what holds the signature'); await row.filter({ hasText: /macula/i }).getByTestId('fix-press').click(); await until(() => copy().orders.filter((o) => /OCT/.test(o.title)).length === 1, 'one is out'); check(/nerve/.test(copy().orders.find((o) => /OCT/.test(o.title)).title), 'the one that was pressed');

    // ---- 4. questions about today's note
    const today = async (q) => { await tell(q); await until(async () => (await t('answer-today').count()) + (await t('answer').count()) > 0, q); await page.waitForTimeout(500); return ((await t('answer-today').allInnerTexts())[0] ?? (await t('answer').allInnerTexts()).join(' ')).replace(/\s+/g, ' '); };
    let a = await today('What did I order today?'); check(/^Ordered today, 2 lines in the note: .*OCT optic nerve both eyes.*visual field both eyes/i.test(a), a); check(!/No entry/.test(await t('ask-drop').innerText()), 'and no "no entry holds" under it'); await shot('today-ordered');
    a = await today('Did I say anything about the left macula?'); check(/^Macula, left eye: drusen/.test(a), a); a = await today('What have I prescribed today?'); check(/^No prescription stands in today’s note\. The plan says/.test(a), a);
    a = await today('What is the follow-up?'); check(/^Today’s follow-up: Return in 4 months/.test(a), a);
    a = await today('What is left before I can sign?'); const open = await items(); check((!open.length && /Nothing known|diagnosis/i.test(a)) || /to resolve before signing/.test(a), 'the same list as the bar: ' + a); await shot('today-open');
    a = await today('Any drusen?'); check(await t('answer-today').count() === 0 || /^In today’s note, macula, left eye: drusen/.test(a), 'words no signed entry holds: today first: ' + a);

    // ---- 5. the note is made again after corrections (backend/app/kept.py): sessions f2 and i of the audit
    const begin = async (words) => { E = await visit(); await page.goto(`${WEB}/visit?id=${E}`); await t('dictation').waitFor(); await box.fill(words); await t('structure').click(); await t('note').waitFor(); await page.waitForTimeout(1200); };
    const press = async (words, done) => { await tell(words); await row.first().waitFor(); await row.first().getByTestId('fix-press').click(); await until(async () => copy() && done(copy()), words); await saved(); };
    const remake = async () => { const n = notes(); await inMenuOrBar(); await t('confirm-restructure').waitFor(); const said = await t('your-changes').innerText(); await shot('again-asks'); await t('confirm-restructure').click(); await until(() => notes() === n + 1, 'a new note'); await page.waitForTimeout(1200); return said.replace(/\s+/g, ' '); };
    const inMenuOrBar = async () => { if (await t('more-again').count()) await t('more-again').click(); else { await box.click(); await t('structure').click(); } };
    const drops = () => (copy().medications ?? []).map((m) => `${m.name} ${m.eye}`).join('; ');
    const VISIT = 'Cornea clear both eyes. Macula flat both eyes. Assessment: primary open angle glaucoma both eyes, mild, stable. Plan: observe. Start timolol 0.5% twice daily both eyes. Order OCT optic nerve both eyes. Order visual field both eyes. Return in 4 months.';
    await begin(VISIT);
    await press('Timolol left eye only', (c) => c.medications[0]?.eye === 'OS'); await press('Take out the visual field', (c) => c.orders.length === 1); await press('Return in 6 months instead', (c) => /6 months/.test(c.follow_up));
    await lost('Pupils round and reactive both eyes.'); let said = await remake();
    check(/timolol/.test(said) && /left eye/.test(said) && /visual field/i.test(said) && /6 months/.test(said) && /keeps these/.test(said), 'the warning names every change and says that they stay: ' + said);
    check(/timolol[^;]* OS$/.test(drops()) && !/visual field/i.test(JSON.stringify(copy().orders)) && copy().orders.length === 1 && /6 months/.test(copy().follow_up) && /round/.test(JSON.stringify(copy().findings)), 'made again: left eye, no visual field, 6 months, and the new finding: ' + drops() + ' | ' + copy().follow_up);
    check(!/4 months|visual field/i.test(copy().findings.plan_text ?? ''), 'and no old value in the plan: ' + copy().findings.plan_text); await shot('again-kept');
    // words that name the old eye again: one question, and it holds the signature
    await lost('Timolol both eyes twice daily.'); await remake();
    const q = page.locator('[data-testid=review-item][data-open=true]', { hasText: 'You had ' }); await q.first().waitFor(); check(await q.count() === 1 && /timolol[^"]*left eye/.test(await q.innerText()) && /Put it back/.test(await q.innerText()), 'the drug said again with the other eye: one question, about the drug alone: ' + (await q.innerText()).replace(/\s+/g, ' ')); await shot('again-question');
    check(!await t('review-sign').isVisible().catch(() => false) || await t('review-sign').isDisabled(), 'and nothing is signed over it');
    await q.locator('button:has-text("Put it back")').click(); await until(() => /timolol[^;]* OS$/.test(drops()), 'my change stands again: ' + drops()); await saved();
    for (let i = 0; i < 20 && (await items()).length; i++) { const it = page.locator('[data-testid=review-item][data-open=true]').first(); console.log('    still asked: ' + (await it.innerText()).replace(/\s+/g, ' ').slice(0, 200)); check(!/visual field|4 months/i.test(await it.innerText()), 'not about what was corrected'); await it.locator('button:has-text("Confirm"), button:has-text("Keep"), button:has-text("Leave it out")').first().click(); await page.waitForTimeout(700); }
    await t('dx-offer').first().click(); await page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; }); await t('review-sign').click(); await pressSign(page); await t('signed-note').waitFor();
    check(psql(`SELECT string_agg(name || ' ' || eye, '; ') FROM medications WHERE encounter_id = '${E}'`).match(/timolol/gi).length === 1 && / OS$/.test(psql(`SELECT string_agg(name || ' ' || eye, '; ') FROM medications WHERE encounter_id = '${E}'`)), 'signed: timolol, left eye');
    check(psql(`SELECT count(*) FROM tasks WHERE encounter_id = '${E}' AND title ILIKE '%visual field%'`) === '0', 'no visual field is ordered');
    check(+psql(`SELECT due_on - current_date FROM recalls WHERE encounter_id = '${E}'`) > 170, 'and the return visit is in 6 months: ' + psql(`SELECT due_on - current_date FROM recalls WHERE encounter_id = '${E}'`));

    check(errs.length === 0, 'no page errors ' + errs.join(' | '));
    console.log('correct the note: all checks passed');
  } catch (e) { await page.screenshot({ path: '/tmp/correct-failed.png', fullPage: true }).catch(() => {}); console.error('rows:', await rows().catch(() => ''), '\ntext:', await text().catch(() => ''), '\nitems:', await items().catch(() => ''), '\nnote:', await t('assistant-note').innerText({ timeout: 300 }).catch(() => ''), errs); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
