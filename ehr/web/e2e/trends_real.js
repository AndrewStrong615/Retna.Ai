// The small line under each number at the door (lib/encounter/trend.ts), on the REAL stack, workspace flag ON (run by the flagged step of ehr-ci.yml):
// the direction of pressure and vision per eye from the signed visits, treatments marked, gaps left open, nothing to press.
//   NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_REBUILD=1 E2E_SCRIPTS=trends_real.js bash e2e/real_stack.sh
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

async function signIn(browser, seeded) {
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 }, timezoneId: 'UTC' })).newPage(); page.setDefaultTimeout(15000);
  page.on('pageerror', (e) => { throw e; });
  const email = own(seeded);
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
  await page.click('button:has-text("Sign in")');
  await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
  return page;
}

(async () => {
  const browser = await chromium.launch();
  const prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example');
  const ago = (days) => new Date(Date.now() - days * 864e5).toISOString().slice(0, 10);
  const patient = async (first) => (await api('/patients?confirm_new=true', { token: prov, body: { first_name: first, last_name: 'Trend' + crypto.randomBytes(3).toString('hex'), dob: '1944-02-02' } })).patient_id;
  // `onFile`: a value the entry refuses today and an older chart may still hold
  const visit = async (pid, days, findings, done = true, onFile = '', transcript = 'Cornea clear OU. Assessment: dry eye OU. Plan: tears.') => {
    const id = (await api('/encounters', { token: prov, body: { patient_id: pid, date_of_service: ago(days) } })).encounter_id;
    await api(`/encounters/${id}/findings`, { method: 'PUT', token: tech, body: findings });
    if (onFile) execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `UPDATE clinical_findings SET ${onFile} WHERE encounter_id = ${lit(id)}`]);
    if (done) {
      const n = await api(`/encounters/${id}/process`, { token: prov, body: { transcript } });
      await api(`/encounters/${id}/sign`, { token: prov, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) });
    }
    return id;
  };
  const shot = async (p, name) => { if (process.env.E2E_SHOTS) { require('fs').mkdirSync(process.env.E2E_SHOTS, { recursive: true }); await p.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png` }); } };
  const doc = await signIn(browser, 'provider@demo.example');
  const open = async (id) => { await doc.goto(`${WEB}/visit?id=${id}`); await doc.waitForSelector('[data-testid=strip]'); };
  // it reaches the physician at every size: nothing cut off, nothing on top of something else
  const everySize = async (who) => {
  for (const [name, w, h] of [['desktop', 1440, 900], ['ipad_landscape', 1180, 820], ['ipad_upright', 820, 1180], ['narrow', 700, 900], ['phone', 390, 844]]) {
    await doc.setViewportSize({ width: w, height: h }); await doc.waitForTimeout(200);
    const bad = await doc.locator('.eyecard').evaluateAll((cards) => cards.flatMap((c) => { const box = c.getBoundingClientRect(), t = [...c.querySelectorAll('.k, .v, small, .trend span, .goal > *')].filter((e) => e.textContent).map((e) => [e.textContent, e.getBoundingClientRect()]);
      return [...t.filter(([, r]) => r.left < box.left || r.right > box.right + 0.5 || r.bottom > box.bottom).map(([x]) => 'outside: ' + x),
        ...t.flatMap(([x, a], i) => t.slice(i + 1).filter(([, b]) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 2 && b.top < a.bottom - 2).map(([y]) => `${x} on ${y}`))]; }));
    check(bad.length === 0, `${who} ${name}: no number is cut off or covered ${bad.join('; ')}`);
    await shot(doc, `trend_${who}_${name}`);
  }
  await doc.setViewportSize({ width: 1440, height: 900 });
  };
  const line = (what, eye) => doc.locator(`[data-testid=trend-${what}-${eye}]`), say = (what, eye) => line(what, eye).getAttribute('aria-label'), n = (l, sel) => l.locator(sel).count();

  // ---- glaucoma: 17, 20, 24 in the right eye, the left one steady; a laser between two visits; one visit without the left eye
  const G = await patient('Gloria'), g = (days, od, os, va, done) => visit(G, days, { iop_od: od, ...(os && { iop_os: os }), va_cc_od: '20/25', ...(va && { va_cc_os: va }) }, done);
  await g(270, 17, 16, '20/30'); await g(180, 17, null, '20/30'); const amended = await g(90, 20, 16, '20/40 -2'); const now = await g(0, 24, 17, '20/50', false);
  await api(`/patients/${G}/treatments`, { token: tech, body: { name: 'Laser trabeculoplasty (SLT)', eye: 'OD', done_on: ago(120) } });
  await open(now);
  check(/^pressure, right eye: 17 \(.*\), 17 \(.*\), 20 \(.*\), 24 \(this visit\)\. Treatments: Laser trabeculoplasty \(SLT\) \(/.test(await say('pressure', 'od')), 'the right eye says 17, 17, 20, 24 and the laser');
  check(await n(line('pressure', 'od'), 'polyline') === 1 && await n(line('pressure', 'od'), '.given') === 1 && await n(line('pressure', 'os'), '.given') === 0, 'one line, the laser marked in the eye that had it only');
  check(/not measured/.test(await say('pressure', 'os')) && await n(line('pressure', 'os'), 'polyline') === 2 && await n(line('pressure', 'os'), '.pt') === 3, 'the visit without a left pressure is a gap');
  const ys = await line('pressure', 'od').locator('.pt').evaluateAll((all) => all.map((x) => x.getBoundingClientRect().top)), os = await line('pressure', 'os').locator('.pt').evaluateAll((all) => all.map((x) => x.getBoundingClientRect().top));
  check(ys[0] - ys[3] > 8 && Math.abs(os[0] - os[2]) < 4, 'up by 7 looks like a rise, up by 1 does not');
  check(/20\/30 .*20\/40 -2 .*20\/50 \(this visit\)/.test(await say('vision-cc', 'os')), 'vision has its own line, letters included');
  check(/Lines since .*treatment.*up is better/.test(await doc.locator('[data-testid=trend-key]').innerText()), 'one line of words explains them');
  check(!/hollow/.test(await doc.locator('[data-testid=trend-key]').innerText()), 'and only what is there');
  check(/\+4 from 20/.test(await doc.locator('[data-testid=strip]').innerText()), 'the change since the last visit still stands under the number');
  await everySize('glaucoma');
  // ---- a note amended after signing: its value is marked, not hidden
  await api(`/encounters/${amended}/amend`, { token: prov, body: { text: 'Pressure OD was 26, not 20.' } });
  await open(now);
  check(/20 \(.*, note amended later\)/.test(await say('pressure', 'od')) && await n(line('pressure', 'od'), '.pt.open') === 1 && /hollow dot/.test(await doc.locator('[data-testid=trend-key]').innerText()), 'a visit amended later is a hollow dot');
  // ---- the earlier visit, opened again, knows nothing of the later ones; two values are no line
  await open(amended); check(await n(doc, '.trend') === 3 && await n(line('pressure', 'os'), '.pt') === 0 && /, 20 \(this visit, note amended later\)/.test(await say('pressure', 'od')), 'an earlier visit is drawn as it stood then');

  // ---- target pressure and highest pressure (backend/app/pressure.py), for glaucoma only: the physician types the target once, their own signed words stand beside it
  const goal = (eye) => doc.locator(`[data-testid=goal-${eye}]`), quote = doc.locator('[data-testid=target-words]'), T = await patient('Tessa'), plan = (words) => `Cornea clear OU. Assessment: dry eye OU, ocular hypertension OU. Plan: ${words}`;
  await visit(T, 200, { iop_od: 31, iop_os: 22 }, true, '', plan('Target 18 OU. Tears.')); await visit(T, 100, { iop_od: 17, iop_os: 17 }, true, '', plan('IOP at target. Tears.'));
  const over = await visit(T, 0, { iop_od: 21, iop_os: 18 }, false); await open(over);
  check(await goal('od').count() + await quote.count() === 0, 'no glaucoma on the chart: nothing extra');
  await api(`/patients/${T}/problems`, { token: prov, body: { code: 'H40.053', description: 'Ocular hypertension, bilateral', eye: 'OU' } }); await open(over);
  check(/^Highest here 31 · .*\n?Set target$/.test(await goal('od').innerText()) && await doc.locator('.overv').count() === 0, 'before it is set nothing is compared; the highest pressure measured here is there');
  check(/^Note of .*: “.*Target 18 OU\./.test(await quote.innerText()) && await quote.locator('button').count() === 0, 'their own signed words stand below, and no number is offered');
  await everySize('target_words');
  const type = async (eye, n) => { await goal(eye).getByRole('button', { name: /target pressure/ }).click(); await goal(eye).locator('input').fill(n); };
  await type('od', '18'); await goal('od').getByRole('button', { name: 'Both eyes' }).click(); await doc.waitForSelector('.overv');
  check(/^Pressure above target 18, set .*\n?Highest here 31 · /.test(await goal('od').innerText()) && await doc.locator('.overv').count() === 1 && await quote.count() === 0, 'typed once for both eyes: the pressure above it is marked, the words are gone');
  check(/^Target pressure 18, set .*\n?Highest here 22 · /.test(await goal('os').innerText()) && !/Saved/.test(await goal('od').innerText()), 'exactly at the target is not above it');
  await everySize('target');
  // one eye, a slip refused, a number typed and not saved asked about, somebody else's change seen, taken away again
  await type('os', '45'); check(await goal('os').getByRole('button', { name: 'Save for left eye' }).isDisabled(), '45 cannot be a target');
  await everySize('target_typing');
  let asked = ''; doc.once('dialog', (d) => { asked = d.message(); d.dismiss(); }); await doc.getByRole('link', { name: 'Tasks' }).first().click(); await doc.waitForTimeout(300);
  check(/target pressure typed for the left eye is not saved/.test(asked) && await goal('os').locator('input').inputValue() === '45', 'leaving with a typed number asks first');
  await goal('os').locator('input').fill('15'); await doc.keyboard.press('Enter'); await doc.waitForFunction(() => document.querySelectorAll('.overv').length === 2);
  check(/^Pressure above target 15, set /.test(await goal('os').innerText()) && /^Pressure above target 18, set /.test(await goal('od').innerText()), 'typed for the left eye: the right eye keeps its own');
  await api(`/patients/${T}/iop-target`, { token: prov, body: { targets: { OD: 16 }, was: { OD: 18, OS: 15 } } });
  await type('od', '20'); await goal('od').getByRole('button', { name: 'Save for right eye' }).click(); await goal('od').getByRole('alert').waitFor();
  check(/target 16/.test(await goal('od').innerText()) && /changed meanwhile/.test(await goal('od').innerText()), 'set elsewhere meanwhile: said, and the newer one is shown instead of being overwritten');
  await goal('od').getByRole('button', { name: 'No target' }).click(); await doc.waitForFunction(() => document.querySelectorAll('.overv').length === 1);
  check(!/arget \d/.test(await goal('od').innerText()), 'a target can be taken away');
  await type('od', '18'); await goal('od').getByRole('button', { name: 'Both eyes' }).click(); await doc.waitForFunction(() => /target pressure 18/i.test(document.querySelector('[data-testid=goal-os]').innerText));
  await doc.goto(`${WEB}/patient?id=${T}`); await doc.waitForSelector('[data-testid=doctor-chart]');
  check(/^Target pressure 18, set /.test(await goal('od').innerText()) && await goal('od').getByRole('button').count() === 1, 'the chart shows it beside the last signed numbers, and it can be changed there');

  // ---- wet AMD: vision falls and comes back, injections marked at their visits, long values
  const A = await patient('Amos'), a = (days, va, iop, done) => visit(A, days, { va_sc_od: '20/100 -2', va_sc_os: va, va_cc_os: va, iop_od: 15, iop_os: iop }, done);
  for (const [d, va, iop] of [[196, '20/60', 15], [168, '20/400', 16], [140, '20/200', 38], [112, '20/100', 17], [84, '20/80 -2', 15], [56, '20/70', 16], [28, '20/60 +1', 15]]) {
    await a(d, va, iop); await api(`/patients/${A}/treatments`, { token: tech, body: { name: 'Intravitreal injection', drug: 'aflibercept (Eylea)', eye: 'OS', done_on: ago(d) } }); }
  await open(await a(0, 'CF 3 FT', 16, false));
  check(await n(line('pressure', 'os'), '.given') === 7 && await line('pressure', 'os').locator('.far').innerText() === '38', 'seven injections marked, and the peak of 38 has its number');
  check(/CF 3 FT \(this visit\)/.test(await say('vision-cc', 'os')) && await n(line('vision-sc', 'os'), 'svg') === 0 && await line('vision-sc', 'od').locator('.first').innerText() === 'sc 20/100', 'one line for vision: with correction where it was measured, otherwise without');
  await everySize('amd'); await doc.setViewportSize({ width: 1440, height: 900 });

  // ---- what a reviewer found (2026-12-22): a dangerous last value must be named when today is blank; a slip of the finger draws nothing; a corrected number carries its star
  const B = await patient('Bela'), b = (days, od, va, done) => visit(B, days, { ...(od != null && { iop_od: od }), iop_os: 15, va_sc_od: va }, done);
  const typo = await b(150, 61, '20/20'); await visit(B, 120, { iop_od: 16, iop_os: 15 }, true, "va_sc_od = '20/00'"); await b(90, 17, '20/40'); await b(60, 16, '20/40'); await b(30, 45, 'HM');
  await api(`/encounters/${typo}/amend`, { token: prov, body: { text: 'Pressure OD was 16, typing error.' } });
  await open(await visit(B, 0, { iop_os: 15 }, false));
  const strip = await doc.locator('[data-testid=strip]').innerText();
  check(/last 45 · /.test(strip) && /61\*/.test(strip) && /gap: not measured.*\*: note amended later/.test(await doc.locator('[data-testid=trend-key]').innerText()), 'not measured today: the last pressure is named, a number amended later has its star');
  check(!/NaN/.test(await doc.locator('[data-testid=strip]').innerHTML()) && await n(line('vision-sc', 'od'), '.pt:not(.open)') === 4 && /20\/00/.test(await say('vision-sc', 'od')) && /last HM · /.test(strip), 'an impossible vision is a gap, said in words');
  await everySize('today_blank'); await doc.setViewportSize({ width: 1440, height: 900 });

  // ---- the second reviewer's (2026-12-22): a corrected number has its star wherever it is printed, also without a line; vision blank today still says what it was; a bad day measured without glasses is not lost
  const C = await patient('Cora'), key = () => doc.locator('[data-testid=trend-key]').innerText();
  const slip = await visit(C, 30, { iop_od: 45, iop_os: 15, va_cc_od: '20/400', va_cc_os: '20/20' });
  await api(`/encounters/${slip}/amend`, { token: prov, body: { text: 'Pressure OD was 15, typing error.' } });
  await open(await visit(C, 0, { iop_os: 15 }, false));
  const blank = await doc.locator('[data-testid=strip]').innerText();
  check(/last 45\* · /.test(blank) && /vision cc[\s\S]*last 20\/400\* · [\s\S]*last 20\/20\* · /i.test(blank) && await n(doc, '.trend') === 0 && /^\*: note amended later$/.test(await key()), 'nothing measured today: the last numbers of both kinds, with their star, and what the star means');
  check(!/Pressure then/.test(await doc.locator('[data-testid=context]').innerText()), 'each number stands on the page once');
  await open(await visit(C, 0, { iop_od: 16, iop_os: 15, va_cc_od: '20/20' }, false));
  check(/-29 from 45\*/.test(await doc.locator('[data-testid=strip]').innerText()) && /was 20\/400\*/.test(await doc.locator('[data-testid=strip]').innerText()), 'and in the comparison');
  const D = await patient('Dora'), d = (days, more, done) => visit(D, days, { iop_od: 15, iop_os: 15, ...more }, done), cc = (od, os = '20/25') => ({ va_cc_od: od, va_cc_os: os });
  await d(200, cc('20/25')); await d(150, cc('20/25', '20/30')); await d(100, { va_sc_od: 'HM', va_sc_os: '20/60' }); await d(50, cc('20/30'));
  await d(20, cc('20/400', '20/25')); await d(10, cc('20/30'));
  await open(await d(0, cc('20/25', '20/25'), false));
  check(/20\/400\s*sc HM/.test(await line('vision-cc', 'od').innerText()) && /sc HM \(/.test(await say('vision-cc', 'od')) && await n(line('vision-cc', 'od'), 'polyline') === 2, 'the visit without glasses is a gap in the line that names hand motion');
  await everySize('without_glasses');
  await open(await d(0, { va_sc_os: '20/50' }, false));
  const right = doc.locator('.eyecard').first();
  check(/last cc 20\/30 · /.test(await right.innerText()) && /^cc 20\/25$/.test(await line('vision-cc', 'od').locator('.first').innerText()), 'only the left eye measured, without glasses: the right eye still shows its last vision and its line, and says with which');
  check(/was 20\/60 · [\s\S]*last cc 20\/25 · /.test(await doc.locator('.eyecard').nth(1).innerText()), 'and the left eye says that it was 20/25 with glasses last time');
  await everySize('one_eye');
  const F = await patient('Fay'), h = (days, more, done) => visit(F, days, { iop_od: 15, iop_os: 15, ...more }, done);
  await h(180, cc('20/25', '20/20')); await h(12, { va_sc_od: 'HM', va_sc_os: '20/25' }); const fay = await h(0, cc('20/25', '20/20'), false); await open(fay);
  check(/same · [\s\S]*last sc HM · /.test(await doc.locator('.eyecard').first().innerText()) && await n(doc, '[data-testid^=trend-vision]') === 0, 'too few values for a line: the loss measured without glasses twelve days ago is still named');
  await everySize('other_kind');
  const E = await patient('Elsa'), e = (days, os, done) => visit(E, days, { iop_od: 15, iop_os: 15, va_cc_od: '20/20', va_cc_os: os }, done);
  await e(300, '20/40'); await e(200, '20/40'); await e(10, '20/400'); await e(5, '20/40'); await open(await e(0, '20/40', false));
  check(await line('vision-cc', 'os').locator('.far.end').innerText() === '20/400', 'an extreme at the right edge has its number');
  await everySize('edge');

  // ---- a first visit has no line and no word about lines
  await open(await visit(await patient('Nora'), 0, { iop_od: 15, iop_os: 15 }, false));
  check(await n(doc, '.trend') === 0 && await n(doc, '[data-testid=trend-key]') === 0, 'a new patient sees no empty drawing');
  await browser.close();
  console.log(`${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
