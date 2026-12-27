// Today's scans beside the last ones, the dictated words as the read, one button for all of them. REAL stack (next start + FastAPI +
// PostgreSQL), workspace flag ON:  NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_REBUILD=1 E2E_SCRIPTS=scans_real.js bash e2e/real_stack.sh
// What it must prove: nothing is a read before the press; the words of one eye or scan never land on another; what was typed is never lost.
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { inMenu } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const PASSWORD = 'demo-password-1234';
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const sql = (q) => JSON.parse(execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', `SELECT coalesce(json_agg(t), '[]') FROM (${q}) t`], { encoding: 'utf8' }));
const secrets = {}, users = {};
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as treatments_real.js)
  if (!users[seeded]) {
    const email = `nc-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
async function api(p, { method, body, token, raw } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body || raw ? 'POST' : 'GET'), headers: { 'content-type': raw ? 'image/png' : 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: raw ?? (body ? JSON.stringify(body) : undefined) });
  const text = await r.text();
  if (!r.ok) throw Object.assign(new Error(`${p} -> ${r.status} ${text}`), { detail: text && JSON.parse(text).detail });
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}
async function signIn(browser, seeded) {
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage(); page.setDefaultTimeout(15000);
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
const picture = (seed) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0,'.'); from tests.test_imaging import png; sys.stdout.buffer.write(png(${seed}, 320))`], { cwd: require('path').join(__dirname, '..', '..', 'backend') });

(async () => {
  const browser = await chromium.launch();
  const prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example');
  const last = 'Scan' + crypto.randomBytes(3).toString('hex');
  const P = (await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Ola', last_name: last, dob: '1944-02-02' } })).patient_id;
  let seed = 20;
  const scan = async (kind, eye, encounter_id, at) => {
    const s = await api(`/patients/${P}/imaging`, { token: tech, body: { kind, eye, encounter_id, study_at: at ?? new Date().toISOString() } });
    await api(`/imaging/${s.study_id}/instances?eye=${eye}`, { token: tech, raw: picture(seed += 7) }); return s.study_id;
  };
  const visit = async () => (await api('/encounters', { token: prov, body: { patient_id: P } })).encounter_id;
  const reads = (ids) => Object.fromEntries(sql(`SELECT study_id, interpretation FROM imaging_studies WHERE interpretation IS NOT NULL AND study_id IN (${ids.map(lit)})`).map((r) => [r.study_id, r.interpretation]));
  const shot = async (p, name) => { if (process.env.E2E_SHOTS) { require('fs').mkdirSync(process.env.E2E_SHOTS, { recursive: true }); await p.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png`, fullPage: true }); } };
  const oldR = await scan('oct_macula', 'OD', undefined, '2026-06-01T10:00:00Z'); await scan('oct_macula', 'OS', undefined, '2026-03-01T10:00:00Z');
  await scan('oct_macula', 'OS', undefined, '2026-09-01T10:00:00Z');

  const page = await signIn(browser, 'provider@demo.example');
  const card = (p, id) => p.locator(`[data-testid=scan][data-study="${id}"]`);
  const box = (p, id) => card(p, id).getByTestId('scan-text');
  const requests = new Map();   // the last requests of each page, for when a picture is missing
  const pictures = (p, id) => p.waitForFunction((x) => { const i = [...document.querySelectorAll(`[data-study="${x}"] img`)]; return i.length && i.every((k) => k.complete && k.naturalWidth > 0); }, id)
    .catch(async (e) => { throw new Error(`the pictures of scan ${id} did not come: ${e.message}\nThe imaging card: ${await p.getByTestId('imaging').innerHTML({ timeout: 1000 }).catch(() => 'not there')}\nThe last requests:\n${(requests.get(p) ?? []).slice(-40).join('\n')}`); });
  const listen = (p) => { const l = []; requests.set(p, l); const t0 = Date.now(), at = () => `${((Date.now() - t0) / 1000).toFixed(1)} s`;
    p.on('request', (r) => r.url().includes('/api/') && l.push(`${at()} -> ${r.method()} ${r.url()}`)); p.on('response', (r) => r.url().includes('/api/') && l.push(`${at()} ${r.status()} ${r.url()}`)); p.on('requestfailed', (r) => l.push(`${at()} failed (${r.failure()?.errorText}) ${r.url()}`)); return p; };
  listen(page);
  const save = (p) => p.getByTestId('save-reads');
  const dictate = async (p, text) => { await p.locator('[data-testid=dictation] textarea').fill(text); await p.click('[data-testid=structure]'); await p.waitForSelector('[data-testid=note]'); };

  // ---- 1. an injection visit: three scans, one press
  const E1 = await visit();
  const mR = await scan('oct_macula', 'OD', E1), mL = await scan('oct_macula', 'OS', E1), fL = await scan('fundus_photo', 'OS', E1), all = [mR, mL, fL];
  await page.goto(`${WEB}/visit?id=${E1}`);
  await pictures(page, mL);
  check(await page.getByTestId('scan').count() === 3 && await box(page, mL).inputValue() === '' && await save(page).isDisabled(), 'before anything is said: three scans, empty boxes, nothing to save');
  check(/Mar|Sep/.test(await card(page, mL).getByTestId('scan-prior').innerText()) && (await card(page, mL).getByTestId('scan-prior').innerText()).includes('Sep') && await card(page, mL).locator('img').count() === 2, 'beside the LAST earlier scan of the same eye, not an older one');
  const folded = page.getByTestId('earlier-scans');
  check(/Earlier scans \(1\) · 1 not read/.test(await folded.innerText()), 'a last scan that already stands beside today\'s is not listed a second time: folded, and said to be unread');
  check(await page.locator('[data-testid=series]:visible').count() === 1 && (await page.locator('[data-testid=series]:visible').innerText()).includes('OS'), 'an older one that stands nowhere else stays in sight');
  check((await card(page, fL).innerText()).includes('No earlier Fundus photo of this eye.'), 'no earlier one: it says so');
  await dictate(page, 'Macula OS trace subretinal fluid. Macula OD drusen. OCT macula right eye dry, few drusen. OCT macula left eye trace subretinal fluid, less than last time. Injected Eylea OS today. Assessment: wet AMD OS. Plan: return in 4 weeks.');
  await page.waitForFunction((x) => /subretinal/.test(document.querySelector(`[data-study="${x}"] textarea`)?.value ?? ''), mL);
  const l = await box(page, mL).inputValue(), r = await box(page, mR).inputValue();
  check(/trace subretinal fluid, less than last time/i.test(l) && !/drusen/i.test(l) && /drusen/i.test(r) && !/fluid/i.test(r), "each eye's words stand under its own scan only");
  check(await box(page, fL).inputValue() === '' && /From your macula exam/.test(await card(page, fL).innerText()), 'the photo nobody spoke about is empty; the exam words are only a button');
  check((await page.getByTestId('scan').first().getAttribute('data-study')) !== mR, 'the treated eye comes first');
  check(Object.keys(reads(all)).length === 0, 'and nothing at all is recorded as a read yet');
  await shot(page, 'scans_1_visit');
  await card(page, fL).locator('button.offer', { hasText: 'macula' }).click();
  check((await save(page).innerText()) === 'Save 3 reads', 'the button says how many');
  await save(page).click();
  await page.getByText('3 reads saved.').waitFor();
  const got = reads(all);
  check(got[mL] === l && got[mR] === r && /subretinal/.test(got[fL]), 'one press: exactly the words on the screen, each on its own scan');
  check(await page.getByTestId('scan').count() === 0, 'and the boxes are gone');

  // ---- 2. the physician's corrections win, typed words are never replaced
  const E2 = await visit();
  const nR = await scan('oct_macula', 'OD', E2), nL = await scan('oct_macula', 'OS', E2);
  await page.goto(`${WEB}/visit?id=${E2}`); await pictures(page, nL);
  await box(page, nR).fill('typed before dictating');
  await dictate(page, 'Macula OS trace fluid. OCT macula today, right eye dry, left eye trace fluid. Assessment: wet AMD OS.');
  await page.waitForFunction((x) => /trace fluid/.test(document.querySelector(`[data-study="${x}"] textarea`)?.value ?? ''), nL);
  check(await box(page, nR).inputValue() === 'typed before dictating', 'typed words stay when the dictated ones arrive');
  await page.locator('[data-testid=exam] textarea[aria-label*="Macula"][aria-label*="OS"], [data-testid=exam] input[aria-label*="Macula"][aria-label*="OS"]').first().fill('dry, no fluid');
  await page.waitForFunction((x) => document.querySelector(`[data-study="${x}"] textarea`)?.value === '', nL);
  await card(page, nL).getByText('The macula finding was changed after dictating').waitFor();   // the box is also empty for a moment while the words load again
  check(/The macula finding was changed after dictating/.test(await card(page, nL).innerText()), 'the finding was corrected in the note: the old dictated words are no longer filled in');
  // the technician adds a picture while the physician is reading
  await box(page, nL).fill('Dry, no fluid (typed)');
  await api(`/imaging/${nL}/instances?eye=OS`, { token: tech, raw: picture(301) });
  await save(page).click();
  await page.getByText('1 read saved.').waitFor();
  check(!reads([nL])[nL] && await box(page, nL).inputValue() === 'Dry, no fluid (typed)' && /pictures of this scan changed/.test(await card(page, nL).innerText()), 'pictures changed meanwhile: not saved, said so, the words are kept');
  await pictures(page, nL);
  check(await save(page).isDisabled(), 'and it cannot be saved before the new pictures were looked at');
  await page.click('button:has-text("I looked at the new pictures")');
  await save(page).click(); await page.waitForFunction(() => !document.querySelector('[data-testid=scan]'));
  check(reads([nL])[nL] === 'Dry, no fluid (typed)', 'then it is');

  // ---- 3. a picture that does not load cannot be read here
  const E3 = await visit();
  const qR = await scan('oct_macula', 'OD', E3), qL = await scan('oct_macula', 'OS', E3);
  await page.route('**/api/imaging/content/**', (x) => x.abort());
  await page.goto(`${WEB}/visit?id=${E3}`); await card(page, qR).waitFor();
  await box(page, qR).fill('Dry');
  const noPic = card(page, qR).getByText('This picture could not be loaded.');
  await noPic.nth(1).waitFor();   // each of the two pictures gives up in its own time
  await page.getByText('A picture could not be loaded').waitFor();
  check(await save(page).isDisabled() && await noPic.count() === 2, 'words but no picture on the screen: it says so, and the button stays off');
  await page.unroute('**/api/imaging/content/**');
  for (let k = 0; k < 2; k++) await card(page, qR).getByRole('button', { name: 'Try again' }).first().click();
  await pictures(page, qR);
  check(await box(page, qR).inputValue() === 'Dry' && !(await save(page).isDisabled()), '"Try again" brings the pictures, and the words are still there');

  // ---- 3b. things that change while the physician is reading
  const back = async (p) => { await p.waitForTimeout(5100); await p.evaluate(() => window.dispatchEvent(new Event('focus'))); };      // coming back to the window (lib/useReturn.ts)
  await api(`/imaging/${qR}/instances?eye=OD`, { token: tech, raw: picture(311) });
  await back(page);
  await card(page, qR).getByText('changed while you were reading').waitFor();
  await card(page, qR).getByTestId('scan-today').locator('img').nth(1).waitFor();   // the new picture's link is fetched after the list
  check(await card(page, qR).getByTestId('scan-today').locator('img').count() === 2 && await save(page).isDisabled() && await box(page, qR).inputValue() === 'Dry', 'a picture came in and the page refreshed by itself: the words wait until the new picture was looked at');
  await pictures(page, qR); await page.click('button:has-text("I looked at the new pictures")');
  check(!(await save(page).isDisabled()), 'and can be saved after that');
  await page.route('**/api/patients/*/imaging', (x) => x.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"down"}' }));
  await back(page); await page.getByTestId('imaging').getByRole('alert').first().waitFor();
  check(await box(page, qR).inputValue() === 'Dry', 'a refresh that fails takes nothing away');
  await page.unroute('**/api/patients/*/imaging');
  // somebody else records a read meanwhile: refused, and the typed words are shown, not dropped
  const other = await apiLogin('provider@demo.example');
  await api(`/imaging/${qR}`, { method: 'PUT', token: other, body: { interpretation: 'read elsewhere', image_revision: (await api(`/imaging/${qR}`, { token: other })).image_revision } });
  await save(page).click(); await page.getByTestId('scan-lost').waitFor();
  check(/OCT macula OD: Not saved/.test(await page.getByTestId('scan-lost').innerText()) && /“Dry”/.test(await page.getByTestId('scan-lost').innerText()) && reads([qR])[qR] === 'read elsewhere', 'read elsewhere meanwhile: refused, with the name of the scan and the words that were typed');

  // typed, read elsewhere, and the page refreshed by itself before anybody pressed: the words are shown too
  await box(page, qL).fill('Trace fluid, typed');
  await api(`/imaging/${qL}`, { method: 'PUT', token: other, body: { interpretation: 'also elsewhere', image_revision: (await api(`/imaging/${qL}`, { token: other })).image_revision } });
  await back(page); await page.getByTestId('scan-lost').filter({ hasText: 'OS' }).waitFor();
  check(/Not saved: a read was recorded meanwhile[^]*“Trace fluid, typed”/.test(await page.getByTestId('scan-lost').filter({ hasText: 'OS' }).innerText()), 'read elsewhere before the press: the typed words are still on the page');
  // the J / K keys ask before typed words are lost
  await page.locator('h1').first().click();
  const keyAsked = new Promise((ok) => page.once('dialog', (x) => { ok(x.message()); void x.dismiss(); }));
  await page.keyboard.press('k');
  check(/not saved/.test(await Promise.race([keyAsked, page.waitForTimeout(3000).then(() => 'nothing asked')])) && page.url().includes(E3), 'K to the previous patient asks first');
  for (const b of await page.getByTestId('scan-lost').getByRole('button', { name: 'OK' }).all()) await page.getByTestId('scan-lost').getByRole('button', { name: 'OK' }).first().click();

  // ---- 3d. dictated again with the opposite result: the first words can never be saved
  const E7 = await visit();
  const zL = await scan('oct_macula', 'OS', E7);
  await page.goto(`${WEB}/visit?id=${E7}`); await pictures(page, zL);
  await dictate(page, 'OCT macula left eye trace fluid. Assessment: wet AMD OS.');
  await page.waitForFunction((x) => /trace fluid/.test(document.querySelector(`[data-study="${x}"] textarea`)?.value ?? ''), zL);
  await page.route('**/scan-words', async (x) => { await new Promise((ok) => setTimeout(ok, 2500)); await x.continue(); });
  const t2 = page.locator('[data-testid=dictation] textarea'); await t2.fill('OCT macula left eye dry. Assessment: wet AMD OS.');
  await page.click('[data-testid=structure]');
  await page.waitForFunction((x) => document.querySelector(`[data-study="${x}"] textarea`)?.value === '' && document.querySelector('[data-testid=save-reads]').disabled, zL, { timeout: 2000 });
  check(true, 'while the note is made again the old words are gone and nothing can be saved');
  await page.waitForFunction((x) => /dry/.test(document.querySelector(`[data-study="${x}"] textarea`)?.value ?? ''), zL);
  await page.unroute('**/scan-words');
  // a save that failed does not turn dictated words into typed ones: the next dictation still replaces them
  const again = async (text) => { await t2.fill(text); await page.click('[data-testid=structure]'); };
  await page.route(`**/api/imaging/${zL}`, (x) => x.request().method() === 'PUT' ? x.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"boom"}' }) : x.continue());
  await save(page).click(); await card(page, zL).getByText('the server had a problem').waitFor();
  await page.unroute(`**/api/imaging/${zL}`);
  await again('OCT macula left eye trace edema. Assessment: wet AMD OS.');
  await page.waitForFunction((x) => /trace edema/.test(document.querySelector(`[data-study="${x}"] textarea`)?.value ?? ''), zL);
  check(true, 'a failed save, then dictated again: the new words stand in the box');
  await page.route('**/process', (x) => x.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"down"}' }));
  await again('OCT macula left eye dry. Assessment: wet AMD OS.');
  await page.getByText('is not the one the note was made from').waitFor();
  check(await box(page, zL).inputValue() === '' && await save(page).isDisabled(), 'the note could not be made again: the old words cannot be saved');
  await page.unroute('**/process');
  await t2.fill('OCT macula left eye trace edema. Assessment: wet AMD OS.');
  await page.waitForFunction((x) => /trace edema/.test(document.querySelector(`[data-study="${x}"] textarea`)?.value ?? ''), zL);
  check(true, 'and they are back once the dictation is the one of the note again');
  // another window made the note again: this window's words are refused by the server
  await api(`/encounters/${E7}/process`, { token: prov, body: { transcript: 'OCT macula left eye cystoid edema. Assessment: wet AMD OS.' } });
  await save(page).click(); await card(page, zL).getByText('says something else about this scan now').waitFor();
  check(!reads([zL])[zL] && await box(page, zL).inputValue() === '', 'made again in another window: refused, nothing recorded, and the old words are gone');
  await box(page, zL).fill('typed');
  await again('OCT macula left eye dry. Assessment: wet AMD OS.');      // that note is another window's: it is looked at first, never replaced unseen
  await page.getByTestId('load-theirs').click(); await page.getByTestId('conflict').waitFor({ state: 'detached' });
  await again('OCT macula left eye dry. Assessment: wet AMD OS.');
  await card(page, zL).locator('button.offer', { hasText: 'dry' }).waitFor();
  check(await box(page, zL).inputValue() === 'typed', 'typed words stay, and what was dictated is offered beside them');
  await card(page, zL).locator('button.offer', { hasText: 'OCT macula left eye dry' }).click();
  check(await card(page, zL).locator('button.offer', { hasText: 'You typed' }).count() === 1, 'pressing it keeps the typed words as a button');
  // the server saves, and its answer is lost on the way
  await page.route(`**/api/imaging/${zL}`, async (x) => { if (x.request().method() !== 'PUT') return x.continue(); await x.fetch(); await x.abort(); });
  await save(page).click(); await page.getByText('1 read saved.').waitFor();
  check(/dry/.test(reads([zL])[zL]) && await page.getByTestId('scan-lost').count() === 0, 'saved, but the answer was lost: the page asks the server and says saved');
  await page.unroute(`**/api/imaging/${zL}`);

  // ---- 3e. the signing window says what is not read, and leads there
  // a finding corrected in another window: the words that stood here by themselves are not taken any more
  const E11 = await visit(), wL = await scan('oct_macula', 'OS', E11);
  await page.goto(`${WEB}/visit?id=${E11}`); await pictures(page, wL);
  await dictate(page, 'Macula OS trace fluid. OCT macula left eye trace fluid. Assessment: wet AMD OS.');
  await page.waitForFunction((x) => /trace fluid/.test(document.querySelector(`[data-study="${x}"] textarea`)?.value ?? ''), wL);
  let w11 = null;      // this window saves its own copy first
  while (!(w11 = (await api(`/encounters/${E11}/physician-draft`, { token: prov })).working)) await page.waitForTimeout(300);
  await api(`/encounters/${E11}/physician-draft`, { method: 'PUT', token: prov, body: { source_draft_version: w11.source_draft_version, expected_revision: w11.revision, request_id: crypto.randomUUID(),
    content: { ...w11.content, findings: { ...w11.content.findings, macula_os: 'dry, no fluid' } } } });
  await save(page).click(); await card(page, wL).getByText('says something else about this scan now').waitFor();
  check(!reads([wL])[wL], 'a finding corrected in another window: the old words are refused');
  await page.waitForFunction((x) => document.querySelector(`[data-study="${x}"] textarea`)?.value === '', wL);
  check(true, 'and they no longer stand in the box');
  // typed words that a button replaced, and then somebody else reads the scan
  await box(page, wL).fill('my own typed read'); await card(page, wL).locator('button.offer', { hasText: 'OCT macula left eye trace fluid' }).click();
  await api(`/imaging/${wL}`, { method: 'PUT', token: prov, body: { interpretation: 'elsewhere', image_revision: (await api(`/imaging/${wL}`, { token: prov })).image_revision } });
  await back(page); await page.getByTestId('scan-lost').waitFor();
  check(/my own typed read/.test(await page.getByTestId('scan-lost').innerText()), 'read elsewhere: the typed words that a button had replaced are still shown');
  await page.getByTestId('scan-lost').getByRole('button').click();
  // words picked with a button, and then the finding is corrected on this page: they are chosen again
  const E13 = await visit(), pL = await scan('oct_macula', 'OS', E13);
  await page.goto(`${WEB}/visit?id=${E13}`); await pictures(page, pL);
  await dictate(page, 'Macula OS trace fluid. OCT macula left eye trace fluid, quite jumpy. Assessment: wet AMD OS.');
  await card(page, pL).locator('button.offer', { hasText: 'quite jumpy' }).click(); check(/quite jumpy/.test(await box(page, pL).inputValue()), 'words the server is not sure about: one press puts them in the box');
  await page.fill('#f-macula_os', 'dry, no fluid'); await card(page, pL).getByText('was changed after you picked').waitFor();
  check(await box(page, pL).inputValue() === '' && await save(page).isDisabled(), 'the finding corrected after that press: the words are gone from the box and it says why');
  // the read is saved, the connection drops before any answer, and then the physician types more: those words are never dropped
  await box(page, pL).fill('first words');
  const down = /\/api\/(imaging\/|patients\/[^/]+\/imaging|encounters\/[^/]+\/scan-words)/, drop = async (x) => { if (x.request().method() === 'PUT') await x.fetch(); await x.abort(); };
  await page.route(down, drop); await save(page).click(); await card(page, pL).getByText('not known whether this read was saved').waitFor();
  await page.waitForFunction((x) => !document.querySelector(`[data-study="${x}"] textarea`).disabled, pL); await page.unroute(down, drop);   // the page has asked again and given up: still no answer
  await box(page, pL).fill('first words, and a new small PED'); await back(page); await page.getByTestId('scan-lost').waitFor();
  check(reads([pL])[pL] === 'first words' && /new small PED/.test(await page.getByTestId('scan-lost').innerText()), 'typed after a lost answer: the read on file is the first one, and the later words are shown as not saved');
  await page.getByTestId('scan-lost').getByRole('button').click();
  // a server that never answers must not lock the boxes for good: started here, looked at below
  const E12 = await visit(), hL = await scan('oct_macula', 'OS', E12), slow = await page.context().newPage(); slow.setDefaultTimeout(45000);
  await slow.goto(`${WEB}/visit?id=${E12}`); await pictures(slow, hL); await box(slow, hL).fill('typed read');
  await slow.route(`**/api/imaging/${hL}`, () => {}); await save(slow).click();
  // the first note is on the server, but its answer never came, and the dictation was corrected since
  const E10 = await visit(), lL = await scan('oct_macula', 'OS', E10);
  await page.goto(`${WEB}/visit?id=${E10}`); await pictures(page, lL);
  await page.route('**/process', async (x) => { await x.fetch(); await x.abort(); });
  await page.locator('[data-testid=dictation] textarea').fill('OCT macula left eye trace fluid.'); await page.click('[data-testid=structure]');
  await page.locator('[data-testid=dictation] textarea').fill('OCT macula left eye dry.');
  await back(page); await page.waitForTimeout(800);
  check(await box(page, lL).inputValue() === '' && await save(page).isDisabled(), 'a note this page never got: its words are not offered against the corrected dictation');
  await page.unroute('**/process');
  await page.locator('[data-testid=dictation] textarea').fill('');
  const E9 = await visit(), cL = await scan('oct_macula', 'OS', E9);
  await page.goto(`${WEB}/visit?id=${E9}`); await pictures(page, cL);
  await box(page, cL).fill('typed'); await inMenu(page, 'visit-menu', 'cancel-open');
  check(/not saved will be lost/.test(await page.getByTestId('cancel-visit').innerText()), 'cancelling the visit says that typed words are lost');
  await box(page, cL).fill('');
  const E8 = await visit();
  const sL = await scan('oct_macula', 'OS', E8);
  await page.goto(`${WEB}/visit?id=${E8}`); await pictures(page, sL);
  await dictate(page, 'Cornea clear OU. Assessment: dry eye syndrome OU. Plan: artificial tears OU. Return in 6 months.');
  await page.click('[data-testid=review-sign]'); await page.getByTestId('scan-hint').waitFor();
  check(/1 scan of this visit is not read yet/.test(await page.getByTestId('scan-hint').innerText()), 'the signing window says that a scan is not read');
  await page.getByTestId('scan-hint').getByRole('button').click();
  check(await page.getByTestId('sign-dialog').count() === 0 && await card(page, sL).isVisible(), 'and one press leads to it');

  // the words do not come in time: the window opens without them after a few seconds and never says that nothing was said
  {
  const E = await visit(), s = await scan('oct_macula', 'OS', E), sign = page.getByTestId('sign-dialog');
  await page.goto(`${WEB}/visit?id=${E}`); await pictures(page, s);
  let late; const arrives = new Promise((ok) => { late = ok; });
  await page.route('**/scan-words', async (x) => { await arrives; await x.continue().catch(() => {}); });
  await dictate(page, 'OCT macula left eye trace fluid. Assessment: wet AMD OS. Plan: return in 4 weeks.');
  for (const c of await page.locator('[data-testid=review-item][data-open=true] [data-testid=confirm-item]').all()) await c.click();
  await page.locator('[data-testid=review-sign]:not([disabled])').click(); await page.getByTestId('scan-hint').waitFor();
  const says = () => sign.getByTestId('sign-scan').innerText();
  check(/could not be used when this window opened/.test(await says()) && await page.locator('[data-testid=confirm-sign][aria-disabled=false]').count() === 1, 'words that do not come in time: said so, and signing is possible');
  const came = page.waitForResponse((r) => r.url().endsWith('/scan-words')); late(); await came; await page.waitForTimeout(500);
  check(/could not be used when this window opened/.test(await says()), 'and when they come later the window does not claim that nothing was said');
  await page.click('[data-testid=sign-back]'); await page.unroute('**/scan-words');
  await page.locator('[data-testid=review-sign]:not([disabled])').click(); await page.getByTestId('scan-hint').waitFor();
  check(/trace fluid/.test(await says()), 'opened again, it has them'); await page.click('[data-testid=sign-back]');
  // opening reads the chart again, and that can fetch the words anew: the list of medications must not draw the window in the middle of it
  const later = (ms) => async (x) => { await new Promise((k) => setTimeout(k, ms)); await x.continue().catch(() => {}); }, box1 = page.locator('[data-testid=dictation] textarea');
  const confirmAll = async () => { for (const c of await page.locator('[data-testid=review-item][data-open=true] [data-testid=confirm-item]').all()) await c.click(); };
  const chart = (u) => u.pathname === `/api/encounters/${E}`;
  await page.route(chart, (x) => x.abort());                    // the chart that comes with the new note is lost: the page still counts one note
  await dictate(page, 'OCT macula left eye trace fluid, stable. Assessment: wet AMD OS. Plan: return in 4 weeks.');
  await page.waitForFunction(() => /stable/.test(document.querySelector('[data-testid=scan-text]')?.value ?? '')); await confirmAll();
  await page.unroute(chart); let again = 0; await page.route('**/scan-words', async (x) => { again++; await later(1500)(x); }); await page.route('**/medication-list', later(600));
  await page.locator('[data-testid=review-sign]:not([disabled])').click(); await page.getByTestId('scan-hint').waitFor();
  check(again === 1 && /trace fluid, stable/.test(await says()), 'words fetched again while the window opens: it waits for them too');
  await page.click('[data-testid=sign-back]'); await page.unroute('**/scan-words'); await page.unroute('**/medication-list');
  // the words of one note could not be loaded; those of the next one are only slow
  await page.route('**/scan-words', (x) => x.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"down"}' }));
  await dictate(page, 'OCT macula left eye trace fluid, better. Assessment: wet AMD OS. Plan: return in 4 weeks.');
  await page.waitForSelector('text=Your dictated words could not be loaded'); await page.unroute('**/scan-words'); await page.route('**/scan-words', later(3000));
  await box1.fill('OCT macula left eye trace fluid, much better. Assessment: wet AMD OS. Plan: return in 4 weeks.'); const made = page.waitForResponse((r) => r.url().endsWith('/process')); await page.click('[data-testid=structure]'); await made; await confirmAll();
  await page.locator('[data-testid=review-sign]:not([disabled])').click(); await page.getByTestId('scan-hint').waitFor();
  check(/much better/.test(await says()), 'an earlier failure does not end the wait'); await page.click('[data-testid=sign-back]'); await page.unroute('**/scan-words');
  // the page never learned about its scans: the window says so, and a Sign pressed early does not go through unseen
  await page.route('**/scan-words', () => {}); await page.reload(); await page.waitForSelector('[data-testid=note]'); await confirmAll();
  await page.locator('[data-testid=review-sign]:not([disabled])').click(); await page.getByTestId('confirm-sign').click({ force: true }); await page.getByTestId('scan-hint').waitFor();     // force: pressed before the window is ready
  await page.waitForTimeout(500);
  check(/not known whether one is still unread/.test(await page.getByTestId('scan-hint').innerText()) && (await api(`/encounters/${E}`, { token: prov })).status !== 'signed', 'scans that never came: said so, and nothing is signed by a press made before that');
  await page.click('[data-testid=sign-back]'); await page.unroute('**/scan-words');
  // a scan filed after the page was opened, and the answer that would tell of it never comes: what the page knew before the note does not count
  const F = await visit(); await page.goto(`${WEB}/visit?id=${F}`); await page.waitForSelector('[data-testid=dictation]'); await page.waitForLoadState('networkidle');
  await scan('oct_macula', 'OS', F); await page.route('**/scan-words', () => {});
  await dictate(page, 'Cornea clear OU. Assessment: dry eye syndrome OU. Plan: artificial tears OU. Return in 6 months.'); await confirmAll();
  await page.locator('[data-testid=review-sign]:not([disabled])').click(); await page.getByTestId('confirm-sign').click({ force: true }); await page.getByTestId('scan-hint').waitFor(); await page.waitForTimeout(500);
  check(/not known whether one is still unread/.test(await page.getByTestId('scan-hint').innerText()) && (await api(`/encounters/${F}`, { token: prov })).status !== 'signed', 'a scan the page never heard of: the same');
  await page.unroute('**/scan-words');
  }

  // ---- 3d. the scans are read in the signing window: small pictures, the words beside them, one press for all, nothing before it
  {
  const E20 = await visit(), sign = page.getByTestId('sign-dialog'), row1 = (id) => sign.locator(`[data-testid=sign-scan][data-study="${id}"]`), readAll = page.getByTestId('save-reads-here');
  const wR = await scan('oct_macula', 'OD', E20), wL = await scan('oct_macula', 'OS', E20), wP = await scan('fundus_photo', 'OS', E20), wN = await scan('oct_nerve', 'OD', E20), four = [wR, wL, wP, wN];
  execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO recalls (clinic_id, patient_id, due_on, reason) SELECT clinic_id, patient_id, current_date - 3, r FROM patients, unnest(ARRAY['OCT and injection', 'glaucoma check']) r WHERE patient_id = ${lit(P)}`]);
  const recall = () => Object.fromEntries(sql(`SELECT reason, status FROM recalls WHERE patient_id = ${lit(P)} AND reason IN ('OCT and injection', 'glaucoma check')`).map((x) => [x.reason, x.status]));
  const openSign = async () => { await page.locator('[data-testid=review-sign]:not([disabled])').click(); await sign.waitFor(); await page.getByTestId('scan-hint').waitFor(); };
  await page.goto(`${WEB}/visit?id=${E20}`); await pictures(page, wL);
  // the OCT of the left eye is described; about the photo and the right eye's OCT nothing certain is said; nobody mentions the nerve
  // the words are 2.5 s behind the note: the window, opened at once, waits for them. Before, it said for good that nothing was said about any scan.
  const slowly = (ms) => page.route('**/scan-words', async (x) => { await new Promise((k) => setTimeout(k, ms)); await x.continue().catch(() => {}); });
  await slowly(2500);
  await dictate(page, 'Macula OS trace fluid. OCT macula left eye trace fluid, less than last time. OCT macula stable. Assessment: wet AMD OS. Plan: return in 4 weeks.');
  for (const c of await page.locator('[data-testid=review-item][data-open=true] [data-testid=confirm-item]').all()) await c.click();
  await openSign(); await page.unroute('**/scan-words'); await page.waitForFunction((ids) => ids.every((x) => { const i = document.querySelector(`[data-testid=sign-scan][data-study="${x}"] img`); return i?.complete && i.naturalWidth > 0; }), [wR, wL, wP]);
  check(/^4 scans of this visit are not read yet/.test(await page.getByTestId('scan-hint').innerText()) && await sign.getByTestId('sign-scan').count() === 4, 'every unread scan stands in the signing window');
  check(Object.keys(reads(four)).length === 0 && await sign.locator('[data-testid=scanask] [aria-pressed=true], [data-testid=sign-scan] [aria-pressed=true]').count() === 0, 'nothing is read and nothing is chosen by opening it');
  check(await row1(wN).getAttribute('data-need') === 'words' && await row1(wN).locator('img').count() === 0 && /Nothing was said about this scan/.test(await row1(wN).innerText()), 'a scan nobody spoke about has no words and says that it stays unread');
  const needy = []; for (const id of four) if (await row1(id).getAttribute('data-need') === 'choice') needy.push(id);
  check(needy.includes(wL) && needy.includes(wR), 'words that could be about either eye are only buttons');
  check(await row1(wP).getAttribute('data-need') === 'choice' && /From your macula exam/.test(await row1(wP).innerText()) && await readAll.isDisabled(), 'an exam finding is only a button too, with where it comes from: nothing can be saved yet');
  await page.keyboard.press('Tab'); check(await page.evaluate(() => document.activeElement.dataset.testid) === 'confirm-sign', 'Sign is still the first Tab stop');
  const place = () => sign.evaluate((x) => { const at = (e) => e.getBoundingClientRect().top - x.querySelector('[data-testid=scan-hint]').getBoundingClientRect().top; return [...x.querySelectorAll('button:not(.signrow button)')].map(at).concat(x.scrollHeight); }), y0 = await place();
  await page.waitForTimeout(800);   // a window that came late ignores presses for 0.7 s (tested below)
  const offers = row1(wL).locator('button.offer'); const chosen = offers.filter({ hasText: 'less than last time' }).first();
  await chosen.dblclick(); check(await chosen.getAttribute('aria-pressed') === 'true' && await readAll.innerText() === 'These are my reads (1 of 4)', 'one press chooses the words, a double press is one press, and the button counts what it will save');
  const typedWords = (await chosen.innerText()).split('\n').pop().trim();
  const photo = row1(wP).locator('button.offer').first(); await photo.click(); const two = await readAll.innerText(); await photo.click();
  check(/2 of 4/.test(two) && await readAll.innerText() === 'These are my reads (1 of 4)', 'pressed again, a choice is taken back');
  const y1 = await place(); check(y1.length === y0.length && y1.every((y, i) => Math.abs(y - y0[i]) < 2), 'none of this moves a button');
  await shot(page, 'scans_4_sign_window');
  // the technician adds a picture to a scan that is waiting in the window: it is not taken with the picture nobody has seen
  await readAll.click(); await page.waitForFunction((x) => document.querySelector(`[data-testid=sign-scan][data-study="${x}"]`)?.dataset.need === 'read', wL);
  check(reads(four)[wL] === typedWords && Object.keys(reads(four)).length === 1, 'the press records exactly the words on the screen, and only for the scans it named');
  check(/✓ Read/.test(await row1(wL).innerText()) && await sign.getByTestId('sign-scan').count() === 4 && /^3 scans/.test(await page.getByTestId('scan-hint').innerText()), 'a scan that is read keeps its place, and the line counts the rest');
  await api(`/imaging/${wP}/instances?eye=OS`, { token: tech, raw: picture(611) });
  check(await page.evaluate(() => document.activeElement.dataset.testid) === 'save-reads-here', 'the button keeps the focus after the save, so the keyboard goes on working');
  await photo.click(); await readAll.click();
  await row1(wP).getByText('changed. Go back to the page').waitFor();
  check(!reads(four)[wP] && await readAll.isDisabled(), 'a picture was added meanwhile: not saved, said so');
  // the follow-up that is due: one press, or it stays with the front desk
  const dueQ = (name) => sign.locator('[data-testid=due-question]', { hasText: name });
  check(await dueQ('OCT and injection').count() === 1 && await dueQ('glaucoma check').count() === 1 && await sign.locator('[data-testid=due-done][aria-pressed=true]').count() === 0, 'a due follow-up nobody ticked is asked about, not answered');
  await dueQ('OCT and injection').getByTestId('due-done').click(); await dueQ('glaucoma check').getByTestId('due-done').click(); await dueQ('glaucoma check').getByTestId('due-done').click();
  check(await dueQ('glaucoma check').getByTestId('due-done').getAttribute('aria-pressed') === 'false', 'pressed again, the answer is taken back');
  // Escape closes the window from inside the scans, and what was chosen there is not kept as a read
  await row1(wP).getByRole('link').focus(); await page.keyboard.press('Escape'); await sign.waitFor({ state: 'detached' });
  await openSign(); check(await sign.getByTestId('sign-scan').count() === 3 && await dueQ('glaucoma check').count() === 1 && await dueQ('OCT and injection').count() === 0, 'opened again: only what is still open is asked');
  // Sign waits while reads are on their way
  await pictures(page, wP); await page.waitForFunction((x) => document.querySelector(`[data-testid=sign-scan][data-study="${x}"] img`)?.naturalWidth > 0, wP);
  let letGo; const held = new Promise((ok) => { letGo = ok; });
  await page.route(`**/api/imaging/${wP}`, async (x) => { if (x.request().method() === 'PUT') await held; await x.continue().catch(() => {}); });
  await photo.click(); await readAll.click(); await page.waitForFunction(() => document.querySelector('[data-testid=confirm-sign]')?.disabled);
  check(await readAll.innerText() === 'Saving…', 'while reads are being saved, Sign waits'); letGo();
  await page.locator('[data-testid=confirm-sign]:not([disabled])').waitFor(); await page.unroute(`**/api/imaging/${wP}`);
  check(/trace fluid/.test(reads(four)[wP]), 'then the photo is read too');
  await page.click('[data-testid=confirm-sign]'); await page.waitForSelector('[data-testid=action-signed]');
  check(JSON.stringify(recall()) === JSON.stringify({ 'OCT and injection': 'done', 'glaucoma check': 'due' }) || recall()['OCT and injection'] === 'done' && recall()['glaucoma check'] === 'due', 'only the follow-up that was answered is closed');
  check(!reads(four)[wN] && !reads(four)[wR], 'and the scans without an answer are still unread');
  for (const x of [wN, wR]) await api(`/imaging/${x}`, { method: 'PUT', token: prov, body: { interpretation: 'normal', image_revision: (await api(`/imaging/${x}`, { token: prov })).image_revision } });

  // words chosen in the window are saved by Sign too, which says how many; a scan of both eyes is one line, never closed with one eye's words
  const E21 = await visit(), xR = await scan('oct_macula', 'OD', E21), xL = await scan('oct_macula', 'OS', E21), xU = await scan('fundus_photo', 'OU', E21), three = [xR, xL, xU];
  await page.goto(`${WEB}/visit?id=${E21}`); await pictures(page, xL);
  await dictate(page, 'Macula OD drusen. Macula OS trace fluid. OCT macula done today both eyes. Assessment: wet AMD OS. Plan: return in 4 weeks.');
  for (const c of await page.locator('[data-testid=review-item][data-open=true] [data-testid=confirm-item]').all()) await c.click();
  await openSign(); const signIt = page.getByTestId('confirm-sign');
  check(await readAll.isDisabled() && await sign.locator('[data-testid=sign-scan] [aria-pressed=true]').count() === 0 && !/read/.test(await signIt.innerText()), 'exam findings are never chosen by themselves');
  check(await row1(xU).getAttribute('data-need') === 'words' && /shows both eyes/.test(await row1(xU).innerText()) && await row1(xU).locator('button').count() === 0, 'a scan of both eyes is read on the page');
  await row1(xR).locator('button.offer').first().click(); await row1(xL).locator('button.offer').first().click();
  await signIt.getByText('Sign and save 2 reads').waitFor(); check(Object.keys(reads(three)).length === 0, 'Sign says what it will save, and nothing is saved yet');
  // one of them is refused: nothing is signed
  await page.route(`**/api/imaging/${xL}`, (x) => x.request().method() === 'PUT' ? x.fulfill({ status: 409, contentType: 'application/json', body: '{"detail":"refused for the test"}' }) : x.continue());
  await signIt.click(); await row1(xL).getByText('refused for the test').waitFor(); await page.locator('[data-testid=confirm-sign]:not([disabled])').waitFor(); await page.waitForTimeout(400);
  check(await sign.isVisible() && /drusen/.test(reads(three)[xR]) && !reads(three)[xL] && sql(`SELECT status FROM encounters WHERE encounter_id = ${lit(E21)}`)[0].status !== 'signed', 'a read that is refused stops the signature and says so');
  // something else is pressed while Sign saves a read: that signature is over, the read is kept
  const status = (E) => sql(`SELECT status FROM encounters WHERE encounter_id = ${lit(E)}`)[0].status;
  const hold = async (id) => { let go; const until = new Promise((ok) => { go = ok; }); await page.unroute(`**/api/imaging/${id}`); await page.route(`**/api/imaging/${id}`, async (x) => { if (x.request().method() === 'PUT') await until; await x.continue().catch(() => {}); }); return go; };
  let go = await hold(xL);
  await signIt.getByText('Sign and save 1 read').waitFor(); await signIt.click(); await readAll.getByText('Saving').waitFor(); await page.getByTestId('sum-words').click(); go();
  await row1(xL).getByText('✓ Read').waitFor(); await page.waitForTimeout(700);
  check(/something was changed after Sign/.test(await page.getByTestId('not-signed').innerText()) && await sign.isVisible() && status(E21) !== 'signed', 'pressed something after Sign: the read is saved, the note is not signed and it says so');
  await page.unroute(`**/api/imaging/${xL}`); await page.keyboard.press('Escape'); await sign.waitFor({ state: 'detached' });
  // a medication list that comes late brings buttons under a finger that is already on its way: that press does nothing, the next one does
  await page.route('**/medication-list', async (x) => { await new Promise((ok) => setTimeout(ok, 900)); await x.continue(); });
  await page.locator('[data-testid=review-sign]:not([disabled])').click(); await sign.waitFor(); await page.getByTestId('scan-hint').waitFor(); const wordsBtn = page.getByTestId('sum-words');
  await wordsBtn.dispatchEvent('click', { detail: 1 }); const early = await wordsBtn.getAttribute('aria-expanded'); await page.waitForTimeout(800); await wordsBtn.click();
  check(early === 'false' && await wordsBtn.getAttribute('aria-expanded') === 'true', 'a press in the moment the questions appear does nothing');
  await page.unroute('**/medication-list'); await signIt.click(); await page.waitForSelector('[data-testid=action-signed]');
  check(!reads(three)[xU], 'the scan of both eyes stays unread');
  await api(`/imaging/${xU}`, { method: 'PUT', token: prov, body: { interpretation: 'normal', image_revision: (await api(`/imaging/${xU}`, { token: prov })).image_revision } });

  // the first thing done after Sign is a drug name typed or pasted: that signature is over, and not a letter of the name is lost; pressing chosen words does the same
  const E23 = await visit(), tR = await scan('oct_macula', 'OD', E23), tL = await scan('oct_macula', 'OS', E23), duo = [tR, tL];
  await page.goto(`${WEB}/visit?id=${E23}`); await pictures(page, tL);
  await dictate(page, 'Macula OD drusen. Macula OS trace fluid. OCT macula done today both eyes. Intravitreal injection OS performed today. Assessment: wet AMD OS. Plan: return in 4 weeks.');
  for (const c of await page.locator('[data-testid=review-item][data-open=true] [data-testid=confirm-item]').all()) await c.click();
  await openSign(); const drugIn = sign.locator('[data-testid^=ask-drug] input'), choices = sign.locator('[data-testid=sign-scan] button.offer'); check(await drugIn.count() === 1, 'an injection whose drug nobody named has an empty field');
  for (const enter of ['paste', 'type']) {
    if (enter === 'paste') { await choices.nth(0).click(); await signIt.getByText('Sign and save 1 read').waitFor(); } else { await sign.locator('[data-need=choice] button.offer').first().click(); await signIt.getByText('Sign and save 1 read').waitFor(); }
    const open = duo.filter((x) => !reads(duo)[x]), gos = []; for (const x of open) gos.push(await hold(x));
    await signIt.click(); await readAll.getByText('Saving').waitFor(); await drugIn.focus(); await page.keyboard.press('Control+A');
    if (enter === 'paste') await page.keyboard.insertText('Vabysmo'); else await page.keyboard.type('Eylea HD');
    gos.forEach((g) => g()); await page.getByTestId('not-signed').waitFor(); await page.waitForTimeout(600);
    check(await drugIn.inputValue() === (enter === 'paste' ? 'Vabysmo' : 'Eylea HD') && status(E23) !== 'signed', `a drug ${enter === 'paste' ? 'pasted' : 'typed'} right after Sign: every letter is there and nothing is signed`);
    for (const x of duo) await page.unroute(`**/api/imaging/${x}`);
  }
  await page.locator('[data-testid=confirm-sign]:not([disabled])').click(); await page.waitForSelector('[data-testid=action-signed]');
  check(sql(`SELECT drug FROM treatments WHERE encounter_id = ${lit(E23)}`)[0].drug === 'Eylea HD', 'signed again, the injection has its drug');

  // the window is closed while Sign saves the first of two reads: what was not sent yet is not sent. Then Sign saves the rest and signs.
  const E22 = await visit(), vR = await scan('oct_macula', 'OD', E22), vL = await scan('oct_macula', 'OS', E22), vP = await scan('fundus_photo', 'OS', E22), pair = [vR, vL, vP];
  await page.goto(`${WEB}/visit?id=${E22}`); await pictures(page, vL);
  await dictate(page, 'Macula OD drusen. Macula OS trace fluid. OCT macula done today both eyes. Assessment: wet AMD OS. Plan: return in 4 weeks.');
  for (const c of await page.locator('[data-testid=review-item][data-open=true] [data-testid=confirm-item]').all()) await c.click();
  const offered = () => sign.locator('[data-testid=sign-scan][data-need=choice] button.offer[aria-pressed=false]');
  await openSign(); while (await offered().count()) await offered().first().click();
  const holdAll = async () => { const g = []; for (const x of pair) g.push(await hold(x)); return () => g.forEach((f) => f()); };
  let free = await holdAll(); await signIt.getByText('Sign and save 3 reads').waitFor(); await signIt.click(); await readAll.getByText('Saving').waitFor();
  await sign.locator('button.offer').first().click({ force: true }); await page.waitForTimeout(100); free(); await page.waitForTimeout(1500);
  check(Object.keys(reads(pair)).length === 1 && status(E22) !== 'signed', 'chosen words pressed again meanwhile: nothing is signed and the other reads are never sent');
  await page.getByTestId('not-signed').waitFor(); free = await holdAll(); await signIt.getByText('Sign and save 2 reads').waitFor(); await signIt.click(); await readAll.getByText('Saving').waitFor();
  await page.keyboard.press('Escape'); await sign.waitFor({ state: 'detached' }); free(); await page.waitForTimeout(1500);
  check(Object.keys(reads(pair)).length === 2 && status(E22) !== 'signed', 'closed meanwhile: nothing is signed and the last read is never sent');
  for (const x of pair) await page.unroute(`**/api/imaging/${x}`);
  await page.locator('[data-testid=review-sign]:not([disabled])').waitFor(); 
  await page.route('**/api/imaging/content/**', (x) => x.abort()); await openSign(); await offered().first().click(); await signIt.getByText('Sign and save 1 read').waitFor(); await signIt.click();
  check(/cannot be saved, because its picture/.test(await page.getByTestId('not-signed').innerText()) && status(E22) !== 'signed', 'chosen words without their picture on the screen: not signed, and it says why');
  await page.unroute('**/api/imaging/content/**'); await page.keyboard.press('Escape'); await sign.waitFor({ state: 'detached' });
  await openSign(); await offered().first().click();
  await signIt.getByText('Sign and save 1 read').waitFor(); await signIt.click(); await page.waitForSelector('[data-testid=action-signed]');
  check(/drusen/.test(reads(pair)[vR]) && /trace fluid/.test(reads(pair)[vL]) && /trace fluid/.test(reads(pair)[vP]) && status(E22) === 'signed', 'Sign saves the read that was chosen, for its own eye, and signs');
  }

  // ---- 3c. one study with a picture of each eye: every picture says its eye, beside the last picture of that eye
  const E6 = await visit();
  const both = (await api(`/patients/${P}/imaging`, { token: tech, body: { kind: 'oct_macula', eye: 'OU', encounter_id: E6, study_at: new Date().toISOString() } })).study_id;
  for (const eye of ['OS', 'OD']) await api(`/imaging/${both}/instances?eye=${eye}`, { token: tech, raw: picture(eye === 'OD' ? 321 : 331) });
  await page.goto(`${WEB}/visit?id=${E6}`); await pictures(page, both);
  const pairs = await card(page, both).locator('.pair').allInnerTexts();
  check(pairs.length === 2 && /right eye[^]*This visit[^]*right eye/.test(pairs[0]) && !/left eye/.test(pairs[0]) && /left eye[^]*This visit[^]*left eye/.test(pairs[1]) && !/right eye/.test(pairs[1]), 'filed for both eyes: right beside right, left beside left, each named');
  await box(page, both).fill('typed and not saved');
  const asked = new Promise((ok) => page.once('dialog', (x) => { ok(x.type()); void x.dismiss(); }));
  await page.reload({ timeout: 3000 }).catch(() => {});
  check(await asked === 'beforeunload' && await box(page, both).inputValue() === 'typed and not saved', 'leaving with typed words that are not saved: the browser asks first');
  await box(page, both).fill('');

  // ---- 4. signed without reading them: one row on Tasks, one page, one press
  const E4 = await visit();
  const tR = await scan('oct_macula', 'OD', E4), tL = await scan('oct_macula', 'OS', E4);
  const d = await api(`/encounters/${E4}/process`, { token: prov, body: { transcript: 'OCT macula today, right eye dry, left eye trace fluid. Assessment: wet AMD OS.' } });
  const body = { draft_version: d.draft_version, findings: d.findings, billing: d.billing, orders: d.orders, medications: d.medications, follow_up: d.follow_up };
  await api(`/encounters/${E4}/sign`, { token: prov, body }).catch((x) => api(`/encounters/${E4}/sign`, { token: prov, body: { ...body, acknowledgements: x.detail.review.items.filter((i) => i.actions.includes('confirm')).map((i) => ({ item_id: i.item_id, fingerprint: i.fingerprint })) } }));
  await page.goto(`${WEB}/tasks`);
  const row = page.getByTestId('unread-images').locator('.li', { hasText: last }).filter({ hasText: 'one visit' });
  await row.waitFor();
  check(await row.count() === 1 && /2 scans of one visit/.test(await row.innerText()), 'two scans of one signed visit are one row');
  await shot(page, 'scans_2_tasks');
  await row.getByRole('button', { name: /^Read/ }).click();
  await page.waitForURL(new RegExp(`visit=${E4}`));
  await pictures(page, tR); await pictures(page, tL);
  check(await box(page, tR).inputValue() === 'Right eye dry' && await box(page, tL).inputValue() === 'Left eye trace fluid' && (await page.innerText('body')).includes(last) && (await page.innerText('body')).includes('does not change the signed note'), 'with the patient, both pairs and the dictated words');
  await shot(page, 'scans_3_visit_page');
  await save(page).click();
  await page.getByTestId('scans-done').waitFor();
  check(reads([tR])[tR] === 'Right eye dry' && reads([tL])[tL] === 'Left eye trace fluid', 'one press records both');
  await page.goto(`${WEB}/tasks`); await page.getByRole('heading', { name: 'Tasks', exact: true }).waitFor(); await page.waitForLoadState('networkidle');
  check(await row.count() === 0, 'and the row is gone');

  // ---- 5. the classic visit screen leads to the same page
  await page.goto(`${WEB}/visit?id=${E6}&view=classic`);
  const [tab] = await Promise.all([page.context().waitForEvent('page'), page.click("text=Read today's scan beside the last one")]);
  await pictures(tab, both);
  check(tab.url().includes(`visit=${E6}`) && await card(tab, both).locator('img').count() === 4, 'the classic screen opens it too');
  await card(slow, hL).getByText('not known whether this read was saved').waitFor();
  await slow.waitForFunction(() => !document.querySelector('[data-testid=save-reads]').disabled);
  check(await box(slow, hL).inputValue() === 'typed read', 'no answer at all: the page says so, the words stay and it can be pressed again');
  check(oldR && sql(`SELECT count(*) AS n FROM imaging_reads r JOIN imaging_studies s USING (study_id) WHERE s.patient_id = ${lit(P)}`)[0].n === 24, 'reads recorded in all: 3 + 2 + 2 + 1 + 2 + 1 + 1, and 12 in the signing window, none by itself');

  // ---- 6. a second picture of last time that does not stand beside today's is not folded away; an old scan keeps its own day on the chart
  { const E20 = await visit(), ou = await api(`/patients/${P}/imaging`, { token: tech, body: { kind: 'visual_field', eye: 'OU', study_at: '2026-10-01T10:00:00Z' } });
  for (const eye of ['OD', 'OS']) await api(`/imaging/${ou.study_id}/instances?eye=${eye}`, { token: tech, raw: picture(seed += 7) });
  const vR = await scan('visual_field', 'OD', E20); await scan('oct_nerve', 'OS', E20, '2021-03-05T12:00:00Z');
  await page.goto(`${WEB}/visit?id=${E20}`); await pictures(page, vR);
  check(await card(page, vR).getByTestId('scan-prior').locator('img').count() === 1 && await page.locator('[data-testid=series]:visible', { hasText: 'Visual field' }).count() === 1, "last time's other eye, never read and not beside today's scan, stays in sight");
  await page.goto(`${WEB}/patient?id=${P}`);
  check(/OCT nerve OS taken Mar 5, 2021/.test((await page.getByTestId('visits').innerText()).replace(/\s+/g, ' ')), 'an old scan filed on a visit says when it was taken'); }
  console.log(`\n${count} checks passed`);
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
