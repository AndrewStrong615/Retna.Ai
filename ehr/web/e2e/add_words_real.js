// Real-stack check of the new visit screen: a sentence said after the note was made is ADDED to it (backend/app/additions.py).
//  1. two presses for one forgotten sentence: speak, then add; what it brought is marked as new;
//  2. corrections and answers stay, also after the page is opened again;
//  3. a sentence that contradicts the note: both values stand there, nothing is overwritten, one press takes the new one and answers the question;
//  4. words that point back ("sorry, the left eye") are asked about in their own words;
//  5. a server that fails, and an answer that gets lost: nothing is lost and nothing is added twice;
//  6. the signed note holds the correction and the added order. Desktop, then an upright iPad.
// Synthetic patients only. Run: NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_REBUILD=1 E2E_SCRIPTS=add_words_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
// The microphone is Chromium's pretend one; only the speech model is replaced, by a worker that answers when the test says so (window.__hear).
const EARS = () => {
  window.__posts = []; window.__mics = [];
  const real = navigator.mediaDevices?.getUserMedia.bind(navigator.mediaDevices);
  if (real) navigator.mediaDevices.getUserMedia = async (c) => { const s = await real(c); window.__mics.push(s); return s; };
  window.__micOn = () => window.__mics.some((s) => s.getTracks().some((t) => t.readyState === 'live'));
  window.Worker = class {
    constructor() { window.__ears = this; }
    postMessage(m) { if (m.audio) window.__posts.push(m.id); }
    terminate() { this.gone = true; }
  };
  window.__ready = () => window.__ears.onmessage({ data: { type: 'ready' } });
  window.__hear = (id, text) => window.__ears.onmessage({ data: { type: 'text', id, text } });
  window.__hearAll = (text) => { const all = [...new Set(window.__posts)]; all.forEach((id, i) => window.__hear(id, i === all.length - 1 ? text : '')); };   // the engine answers every piece: on a slow machine there are two
};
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
    const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Ada', last_name: 'Added' + crypto.randomBytes(3).toString('hex'), dob: '1956-03-09', insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' } });
    return (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id;
  };
  const FIRST = 'Cornea OU clear. Lens OS possibly 2+ NS. Macula OD drusen. Start timolol OD twice daily. Assessment: cataract OS. Plan: return 6 months.';
  const notes = (e) => +psql(`SELECT count(*) FROM notes WHERE encounter_id = '${e}' AND kind = 'ai_draft'`);
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] });
  let page;
  try {
    for (const [name, viewport] of [['desktop', { width: 1366, height: 900 }], ['ipad', { width: 820, height: 1180 }]]) {
      console.log('--- ' + name);
      const ctx = await browser.newContext({ viewport, permissions: ['microphone'], hasTouch: name === 'ipad' }); await ctx.addInitScript(EARS);
      page = await ctx.newPage(); const errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
      await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
      await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
      const E = await visit(), open = async () => { await page.goto(`${WEB}/visit?id=${E}`); check(await visitScreen(page) === 'workspace', 'the new visit screen'); };
      const t = (id) => page.getByTestId(id), box = page.locator('#tx'), add = t('more-add'), sign = t('review-sign'), item = (text) => page.locator('[data-testid=review-item]', { hasText: text });
      const signable = () => page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; });
      const say = async (words) => { await box.fill((await box.inputValue()) + ' ' + words); await add.waitFor(); };
      const added = async (n) => { for (let i = 0; i < 60 && notes(E) < n; i++) await page.waitForTimeout(150); await page.waitForFunction((v) => document.querySelector('[data-testid=review]')?.textContent.includes('v' + v), n); };
      const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1);
      const shot = (n) => page.screenshot({ path: `${SHOTS}/add_${n}_${name}.png`, fullPage: true });

      // the note, one correction, one answer
      await open(); await box.fill(FIRST); await t('structure').click(); await t('note').waitFor();
      await page.locator('#f-macula_od').fill('Few hard drusen'); await item('Lens OS').getByTestId('confirm-item').click(); await signable();
      check(await add.count() === 0, 'everything said is in the note: nothing to add');

      // ---- 1. speak, then add
      let presses = 0; const press = async (l) => { presses++; await l.click(); };
      await press(t('dict-toggle')); await page.waitForFunction(() => window.__micOn()); await page.evaluate(() => window.__ready()); await page.waitForTimeout(1500);
      await add.waitFor(); check(await t('more-out').count() === 0, 'while speaking the button to add is there already');
      await press(add); await page.waitForFunction(() => window.__posts.length > 0 && !window.__micOn() && document.querySelector('#f-macula_od').disabled); await page.waitForTimeout(500);
      check(/Adding/.test(await add.innerText()) && await add.isDisabled(), 'waiting for the last words: the note cannot be changed meanwhile');
      check(notes(E) === 1, 'and nothing is added before they are there');
      await page.evaluate(() => window.__hearAll('Also refer her to low vision services.')); await added(2);
      check(presses === 2, 'two presses for one forgotten sentence');
      await signable();
      check(/Added to the note:.*low vision/i.test(await t('added').innerText()) && await t('requirement').count() === 0, 'what it brought is named, and nothing else is asked');
      // ---- 2. corrections and answers stay
      check(await page.locator('#f-macula_od').inputValue() === 'Few hard drusen', 'the correction is still there');
      check(await item('Lens OS').getAttribute('data-state') === 'confirmed', 'and the answer');
      check(/low vision/i.test(await box.inputValue()) && /drusen/.test(await box.inputValue()), 'the box holds the whole dictation');
      await say('Vitreous OU clear.'); await add.click(); await added(3); await signable();
      check(await page.locator('td:has(#f-vitreous_od) .newtag').count() === 1 && await page.locator('td:has(#f-cornea_od) .newtag').count() === 0, 'an added finding is marked as new, the others are not');
      await shot('new'); await open(); await t('note').waitFor(); await signable();
      check(await page.locator('#f-macula_od').inputValue() === 'Few hard drusen' && await item('Lens OS').getAttribute('data-state') === 'confirmed' && await add.count() === 0, 'opened again: the same');

      // ---- 3. contradictions
      await say('Lens OS 3+ NS.'); await add.click(); await added(4);
      const both = item('3+ NS'); await both.waitFor(); await page.waitForFunction(() => !document.querySelector('[data-testid=use-new]')?.disabled);
      check(/2\+ NS/.test(await both.innerText()) && /2\+ NS/.test(await page.locator('#f-lens_os').inputValue()) && await sign.isDisabled(), 'both values stand there, the note is not changed, and it cannot be signed');
      check(await page.locator('[data-testid=review-item][data-open=true]').count() === 1, 'one contradiction, one question');
      await shot('contradiction'); check(await fits(), 'nothing runs off the page');
      await t('use-new').click(); await signable();
      check(await page.locator('#f-lens_os').inputValue() === '3+ NS' && await page.locator('[data-testid=review-item][data-open=true]').count() === 0, 'one press takes the new value and answers the question');
      // Undo takes back what the press changed, not only the answer
      await t('undo-confirm').last().click(); await page.waitForFunction(() => { const b = document.querySelector('[data-testid=use-new]'); return b && !b.disabled; });
      check(/2\+ NS/.test(await page.locator('#f-lens_os').inputValue()) && await sign.isDisabled(), 'Undo puts the earlier value back and the question is open again');
      await t('use-new').click(); await signable(); check(await page.locator('#f-lens_os').inputValue() === '3+ NS', 'and it can be taken again');
      await say('Start timolol OD once daily.'); await add.click(); await added(5); await item('once daily').waitFor();
      check(/Keep/.test(await t('confirm-item').first().innerText()) && await t('keep-both').count() === 1, 'a drug with other directions: the new one, both, or as it is');
      await t('use-new').click(); await signable();
      const saved = () => JSON.parse(psql(`SELECT content FROM physician_drafts WHERE encounter_id = '${E}' ORDER BY revision DESC LIMIT 1`));
      check(saved().medications.length === 1 && /once daily/.test(saved().medications[0].sig), 'the new directions replaced the old line');

      // ---- 4. words that point back
      await say('Sorry, the left eye.'); await add.click(); await added(6); const doubt = item('Sorry, the left eye.'); await doubt.waitFor();
      check(await sign.isDisabled() && await doubt.getByTestId('use-new').count() === 0, '"sorry, the left eye" is asked about, nothing is guessed');
      await doubt.getByTestId('confirm-item').click(); await signable();

      // a new interval stands in the follow-up field and in the plan: both values are shown, and one press changes both places
      await say('Return 3 months.'); await add.click(); await added(7); await t('both-values').waitFor(); await page.waitForFunction(() => !document.querySelector('[data-testid=use-new]')?.disabled);
      check(/6 months.*said: .*3 months/is.test(await t('both-values').innerText()) && /6 months/.test(await t('plan-says').innerText()) && /6 months/.test(await page.locator('#fu').inputValue()), 'another return visit: both values, and what the plan says');
      await shot('followup'); await t('use-new').click(); await signable();
      check(/3 months/.test(await page.locator('#fu').inputValue()) && /3 months/.test(await page.locator('#f-plan_text').inputValue()) && !/6 months/.test(await page.locator('#f-plan_text').inputValue()), 'the follow-up and the plan both say 3 months');
      // a longer sentence of the plan is never rewritten: the card quotes it, and the question stays until the physician has settled it
      const LONG = 'Return 3 months with a field and dilation.', plan = page.locator('#f-plan_text'), fu = page.locator('#fu');
      await plan.fill(LONG); await say('Return 4 months.'); await add.click(); await added(8); await t('plan-says').waitFor();
      check(/The plan still says: “Return 3 months with a field and dilation”/.test(await t('plan-says').innerText()) && await t('edit-plan').count() === 1, 'a longer sentence: the card says what the plan still says');
      await page.waitForFunction(() => !document.querySelector('[data-testid=use-new]')?.disabled); await t('use-new').click(); await page.waitForTimeout(1500);
      check(await plan.inputValue() === LONG && /4 months/.test(await fu.inputValue()) && await sign.isDisabled(), 'the follow-up is new; the sentence is left to the physician, and it cannot be signed over');
      await plan.fill('Return 4 months with a field and dilation.'); await item('Follow-up').last().getByTestId('confirm-item').click(); await signable();
      // nothing new is only said when nothing came and nothing is asked
      await say('Cornea OU clear.'); await add.click(); await added(9); await signable(); check(/says it already/.test(await t('added').innerText()), 'said twice: the note says it already');

      await page.locator('#f-cornea_od').fill('2+ SPK'); check(await t('added').count() === 0, 'and that is not said any more once the note was edited'); await signable();
      // "stop the drops" in the plan would not stop the prescription: it is not offered; the lists are. A line changed by hand is not called by its old name
      await say('Stop the drops.'); await add.click(); await added(10); await item('Stop the drops').waitFor();
      check(await item('Stop the drops').getByTestId('into-plan').count() === 0 && await item('Stop the drops').getByTestId('open-lists').count() === 1, 'words that change something are never only put into the plan');
      await item('Stop the drops').getByTestId('open-lists').click(); check(await page.getByLabel('Directions').first().isVisible(), 'the prescriptions open');
      await item('Stop the drops').getByTestId('confirm-item').click(); await signable();
      await say('Start timolol OD three times daily.'); await add.click(); await added(11); await item('three times daily').last().waitFor(); await page.getByLabel('Directions').first().fill('four times daily'); await page.waitForTimeout(1500);
      check(await t('use-new').count() === 0 && !/Keep “timolol/.test(await t('review').innerText()), 'the old directions are gone: no button names them');
      const settle = async () => { for (let i = 0; i < 4; i++) { await page.waitForTimeout(1200); const o = page.locator('[data-testid=review-item][data-open=true]'); if (await o.count()) await o.first().getByTestId('confirm-item').click(); } await signable(); };
      await settle(); await page.getByLabel('Directions').first().fill('OD once daily'); await page.waitForTimeout(1500);
      check(await t('use-new').count() === 0 && await t('keep-both').count() === 0, 'another question about that line does not get the buttons of an earlier one'); await settle();

      // ---- 5. failures
      await page.route('**/add-words', (r) => r.fulfill({ status: 502, contentType: 'application/json', body: JSON.stringify({ detail: { scribe_error: 'refused', message: 'The AI service refused.', retryable: false } }) }));
      await say('Order visual field OU.'); await add.click(); await t('add-error').waitFor(); await page.unroute('**/add-words');
      check(/visual field/i.test(await box.inputValue()) && await page.locator('#f-lens_os').inputValue() === '3+ NS' && await page.locator('#f-lens_os').isEnabled() && notes(E) === 11 && await sign.isDisabled(), 'a server that fails: the note, the words and the question stay');
      let lost = 0; await page.route('**/add-words', async (r) => { if (lost++) return r.continue(); await r.fetch(); await r.abort(); });
      await add.click(); await added(12); await signable(); await page.unroute('**/add-words');
      check(lost === 2 && notes(E) === 12 && saved().orders.filter((o) => /visual field/i.test(o.title)).length === 1, 'an answer that got lost is asked for again: the order is there once');

      // every answer lost: the words arrived all the same, and the note with them is loaded by itself, with the corrections
      await page.route('**/add-words', async (r) => { await r.fetch(); await r.abort(); });
      // while it is loaded (slowly here) nothing can be typed into the note that is about to be replaced
      const slow = (u) => u.pathname.endsWith(`/encounters/${E}`); await page.route(slow, async (r) => { await new Promise((ok) => setTimeout(ok, 2500)); await r.continue().catch(() => {}); });
      await say('Iris OU normal.'); await add.click(); await t('add-error').waitFor();
      await page.waitForFunction(() => document.querySelector('#f-lens_od').disabled, null, { timeout: 40000 }); check(true, 'locked while the note with the words is loaded');
      await page.waitForFunction(() => /answer had got lost/.test(document.body.innerText), null, { timeout: 40000 }); await page.unroute('**/add-words'); await page.unroute(slow);
      check(await page.locator('#f-lens_od').isEnabled(), 'and open again afterwards');
      check(/normal/.test(await page.locator('#f-iris_od').inputValue()) && await page.locator('#f-macula_od').inputValue() === 'Few hard drusen' && notes(E) === 13 && !/Re-enter/.test(await page.locator('body').innerText()), 'all answers lost: the note with the words is loaded, corrections and all');
      await signable();
      // speaking, but nothing is heard
      await t('dict-toggle').click(); await page.waitForFunction(() => window.__micOn()); await page.evaluate(() => window.__ready()); await page.waitForTimeout(1500); await add.waitFor(); const posts = await page.evaluate(() => window.__posts.length);
      await add.click(); await page.waitForFunction((n) => window.__posts.length > n || !window.__micOn(), posts); await page.waitForTimeout(500); await page.evaluate(() => window.__posts.length && window.__hearAll(''));
      await page.waitForFunction(() => /No new words were heard/.test(document.body.innerText)); check(notes(E) === 13, 'nothing heard: it says so and adds nothing'); await signable();

      // ---- the way back stays: starting over, and leaving words out
      await say('Uses a cane.'); check(await t('more-again').isEnabled() && await t('more-out').isEnabled(), 'making the note again and leaving the words out are still there');
      await t('more-out').click(); await signable();

      // ---- 6. signed
      await sign.click(); await t('confirm-sign').click(); await t('signed-note').waitFor();
      const f = JSON.parse(psql(`SELECT row_to_json(f) FROM clinical_findings f WHERE encounter_id = '${E}'`));
      check(f.macula_od === 'Few hard drusen' && f.lens_os === '3+ NS' && /clear/.test(f.vitreous_od), 'the signed note holds the correction, the new value and the added finding');
      check(psql(`SELECT count(*) FROM tasks WHERE encounter_id = '${E}' AND title ILIKE '%low vision%'`) === '1', 'and the referral is a task for the staff');
      check(!errs.length, 'no page errors ' + errs.join(' | '));
      await ctx.close();
    }
    console.log('PASS add_words_real');
  } catch (e) { await page?.screenshot({ path: `${SHOTS}/add_words_failure.png`, fullPage: true }).catch(() => {}); throw e; }
  finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
