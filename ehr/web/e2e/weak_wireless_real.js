// Real-stack check of weak wireless: a read that got no answer is asked again by itself and the page ends up complete; what still fails says so in plain words with
// "Try again", which loads that part only; a save is sent again only as the same save; an answer like "not found" is asked once; every try of one read carries the same number, so
// that the access log counts one look at the chart. Synthetic patients only.
// Run: E2E_REBUILD=1 E2E_SCRIPTS=weak_wireless_real.js bash e2e/real_stack.sh        ONLY=/tasks,rules: these parts alone (rules = what follows the pages). EACH=1: also every request by itself (slow; for a person)
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234';
const secrets = {}, lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const psql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
function own(role) {   // a fresh copy of a seeded account with a known TOTP secret
  const email = `weak-${crypto.randomBytes(3).toString('hex')}-${role}@demo.example`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  psql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled, npi)
    SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true, npi FROM users WHERE email = ${lit(role + '@demo.example')}`);
  secrets[email] = secret; return email;
}
async function api(p, { method, body, token, raw } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body || raw ? 'POST' : 'GET'), headers: { 'content-type': raw ? 'image/png' : 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: raw ?? (body ? JSON.stringify(body) : undefined) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
const signInApi = async (email) => { const r = await api('/auth/login', { body: { email, password: PASSWORD } }); return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token; };
const picture = (seed) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0,'.'); from tests.test_imaging import png; sys.stdout.buffer.write(png(${seed}, 320))`], { cwd: require('path').join(__dirname, '..', '..', 'backend') });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const isApi = (u) => new URL(u).pathname.startsWith('/api/');
// what is loaded, as api() sees it: the sign-in check has its own screen, pictures are fetched by the browser itself
const isRead = (r) => !!r.headers()['x-aetheris-read'] && !/\/api\/auth\/me$/.test(new URL(r.url()).pathname);
const where = (r) => { const u = new URL(r.url()); return `${r.method()} ${u.pathname.slice(4)}${u.search}`; };

(async () => {
  const mails = Object.fromEntries(['provider', 'technician', 'frontdesk', 'biller', 'admin'].map((r) => [r, own(r)]));
  const token = {}; for (const r of ['provider', 'technician', 'frontdesk']) token[r] = await signInApi(mails[r]);
  const last = 'Weak' + crypto.randomBytes(3).toString('hex');
  const person = async (first, x = {}) => (await api('/patients?confirm_new=true', { token: token.frontdesk, body: { first_name: first, last_name: last, dob: '1950-01-02', phone: '214-555-0133', insurance_payer_id: 'DEMO1', insurance_member_id: 'M1', primary_care_name: 'Dr. Ina Kern', ...x } })).patient_id;
  const anna = await person('Anna'), bert = await person('Bert', { dob: '1961-03-04' });
  await api(`/patients/${anna}/allergies`, { token: token.technician, body: { substance: 'sulfa' } });
  const visit = async (id) => (await api('/encounters', { token: token.provider, body: { patient_id: id } })).encounter_id;
  const scan = async (id, encounter_id, seed) => { const s = await api(`/patients/${id}/imaging`, { token: token.technician, body: { kind: 'oct_macula', eye: 'OD', encounter_id, study_at: new Date().toISOString() } });
    await api(`/imaging/${s.study_id}/instances?eye=OD`, { token: token.technician, raw: picture(seed) }); return s.study_id; };
  const signed = await visit(anna); await scan(anna, signed, 41);
  const n = await api(`/encounters/${signed}/process`, { token: token.provider, body: { transcript: 'Lens OS 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: letter to primary care, work note for two days. Return 4 weeks.' } });
  await api(`/encounters/${signed}/sign`, { token: token.provider, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) });
  const open = await visit(anna), study = await scan(anna, open, 55);
  await api(`/encounters/${open}/findings`, { method: 'PUT', token: token.technician, body: { iop_od: 15, iop_os: 16 } });
  const doctor = psql(`SELECT user_id FROM users WHERE email = ${lit(mails.provider)}`);
  await api('/appointments', { token: token.frontdesk, body: { patient_id: bert, provider_id: doctor, starts_at: `${new Date().toISOString().slice(0, 10)}T23:30:00Z`, reason: 'pressure check' } });
  const letter = psql(`SELECT letter_id FROM letters WHERE patient_id = '${anna}' LIMIT 1`);
  const paper = psql(`SELECT paper_id FROM papers WHERE patient_id = '${anna}' LIMIT 1`);
  if (!letter || !paper) throw new Error('no letter was written: the test data are not what this script expects');

  const browser = await chromium.launch();
  let line = Promise.resolve();      // one after the other: a code works once, and each sign-in of one person waits for the next
  const sign = (role) => (line = line.then(() => signIn(role)));
  const signIn = async (role) => {
    const ctx = await browser.newContext({ viewport: { width: 1366, height: 1000 }, timezoneId: 'UTC' }), page = await ctx.newPage(); page.setDefaultTimeout(20000);
    page.on('pageerror', (x) => { throw x; }); await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', mails[role]); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mails[role]])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => u.pathname !== '/');
    return page;
  };
  // the page's words without what changes with the clock
  const words = async (page) => (await page.locator('body').innerText()).replace(/\d+ (min|h|hours?|minutes?)( \d+ min)?( ago)?|just now|\d+:\d\d( [AP]M)?/gi, '#').replace(/\s+/g, ' ');
  const settled = async (page, still = 2500) => { let was = '', since = Date.now(); const end = Date.now() + 30000;
    for (;;) { const now = await words(page); if (now !== was) { was = now; since = Date.now(); } else if (Date.now() - since > still) return now; if (Date.now() > end) throw new Error('the page never comes to rest: ' + now.slice(0, 300)); await sleep(150); } };
  const differs = (a, b) => { const part = (x) => x.split(/(?<=[.:·])\s/); const A = part(a), B = part(b); return `gone: ${A.filter((x) => !B.includes(x)).join(' | ').slice(0, 500)}\nnew: ${B.filter((x) => !A.includes(x)).join(' | ').slice(0, 500)}`; };
  const becomes = async (page, want, ms) => { const end = Date.now() + ms; let got; do { got = await words(page); if (got === want) return ''; await sleep(200); } while (Date.now() < end); return differs(want, got); };
  const plan = {
    provider: ['/worklist', '/tasks', `/visit?id=${open}`, `/visit?id=${signed}`, `/patient?id=${anna}`, `/imaging?visit=${open}`, `/imaging?id=${study}`, '/sessions'],
    technician: ['/worklist', `/intake?id=${open}`, '/tasks', `/patient?id=${anna}`],
    frontdesk: ['/schedule', '/tasks', '/patients', `/patient?id=${anna}`, '/balances', `/statement?id=${anna}`, `/letter?id=${letter}`, `/paper?id=${paper}`, `/summary?id=${signed}`, `/record?id=${anna}`, `/join?a=${anna}&b=${bert}`],
    biller: ['/claims', '/claims/prices', '/tasks'],
    admin: ['/balances', '/claims', '/staff', '/bring', '/reports', `/patient?id=${anna}`],
  };
  const answers = [['a server fault', (r) => r.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"Internal Server Error"}' })], ['no connection', (r) => r.abort('connectionfailed')],
    ['an answer cut off', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: '[{"patient_id":"' })], ['an empty answer of a gateway', (r) => r.fulfill({ status: 502, contentType: 'text/html', body: '<html>Bad Gateway</html>' })]];
  const press = /^(Try again|Retry)$/, only = process.env.ONLY?.split(','), wrong = [];
  let kind = 0;
  const tour = async (role, pages) => {
    const page = await sign(role);
    for (const at of pages.filter((x) => !only || only.some((o) => x.startsWith(o)))) {
      const name = `${role} ${at.replace(/=[0-9a-f-]{36}/g, '=…')}`, go = () => page.goto(WEB + at);
      const urls = new Set(), note = (r) => isApi(r.url()) && isRead(r) && urls.add(where(r));
      page.on('request', note); await go(); const base = await settled(page); page.off('request', note);
      if (/Try again(?! later)|could not/i.test(base)) throw new Error(`${name}: not whole to begin with: ${base.slice(0, 600)}`);
      // 1. every read of the page fails once
      const [why, fail] = answers[kind++ % answers.length], tries = new Map();
      const once = (r) => { const q = r.request(); if (!isRead(q)) return r.fallback(); const id = q.headers()['x-aetheris-read'], n = (tries.get(id)?.n ?? 0) + 1; tries.set(id, { n, u: where(q) }); return n === 1 ? fail(r) : r.fallback(); };
      await page.route('**/api/**', once); await go(); const d1 = await becomes(page, base, 15000); await page.unroute('**/api/**', once);
      if (d1) wrong.push(`${name}: each read failed once (${why}), and the page did not become whole:\n${d1}`); else check(true, `${name}: every read failed once (${why}), ${tries.size} of them, and the page is whole`);
      // 2. nothing comes back: said, nothing "Loading" for ever; then the wireless is back and the buttons bring everything, without a reload
      const down = (r) => (isRead(r.request()) ? fail(r) : r.fallback());
      await page.route('**/api/**', down); await go(); await sleep(4500); const t = await settled(page, 1500); await page.unroute('**/api/**', down);
      const buttons = page.getByRole('button', { name: press });
      if (!await buttons.count()) wrong.push(`${name}: nothing loads, and there is no "Try again": ${t.slice(0, 500)}`);
      if (/Loading/.test(t)) wrong.push(`${name}: nothing loads, and it still says "Loading": ${t.slice(0, 500)}`);
      const none = /No (tasks|claims|images|visits|patients|letters|allergies|medications|problems)\b[^.]*\.|Every follow-up is booked|Nothing owed|none on file/i.exec(t);
      if (none) wrong.push(`${name}: nothing loads, and it says there is nothing: "${none[0]}"`);
      if (/Internal Server|Bad Gateway|JSON|Failed to fetch|undefined/.test(t)) wrong.push(`${name}: words of a machine: ${t.slice(0, 500)}`);
      let pressed = 0, d2 = 'x'; const end = Date.now() + 25000;
      while (Date.now() < end && (d2 = await becomes(page, base, 1500))) if (await buttons.count()) { await buttons.first().click({ timeout: 2000 }).catch(() => {}); pressed++; }
      if (d2) wrong.push(`${name}: after ${pressed} presses the page is not whole:\n${d2}`); else check(true, `${name}: nothing came: it says so; ${pressed} press${pressed === 1 ? '' : 'es'} and it is whole`);
      if (process.env.EACH) for (const u of urls) {      // one request never answers: is it said, or silently missing?
        const one = (r) => (where(r.request()) === u ? fail(r) : r.fallback()); await page.route('**/api/**', one); await go(); await sleep(3500); const x = await settled(page, 1500); await page.unroute('**/api/**', one);
        console.log(`${name}  ${u.replace(/[0-9a-f-]{36}/g, '…')}  ${x === base ? 'NOTHING MISSING' : /Try again|Retry/.test(x) ? 'said' : 'SILENT ' + differs(base, x)}`); }
    }
    await page.context().close();
  };
  await Promise.all(Object.keys(plan).flatMap((role) => { const all = plan[role], half = all.length > 6 ? Math.ceil(all.length / 2) : all.length; return [all.slice(0, half), all.slice(half)].filter((p) => p.length).map((p) => tour(role, p)); }));
  if (wrong.length) throw new Error(`FAILED:\n${wrong.join('\n\n')}`);

  // ---------- what is asked again and what is not ----------
  if (!only || only.includes('rules')) {
    const page = await sign('frontdesk'), log = []; let act = (r) => r.fallback();
    await page.route('**/api/**', (r) => { const q = r.request(), h = q.headers(); log.push({ what: where(q), number: h['x-aetheris-read'], save: h['x-aetheris-save'], background: h['x-aetheris-background'] }); return act(r, q); });
    const of = (re) => log.filter((x) => re.test(x.what)), at = async (path) => { await page.goto('about:blank'); log.length = 0; await page.goto(WEB + path); };
    const chart = new RegExp(`^GET /patients/${anna}$`);
    for (const status of [403, 404, 409, 422]) {
      act = (r, q) => (chart.test(where(q)) ? r.fulfill({ status, contentType: 'application/json', body: '{"detail":"That is the answer."}' }) : r.fallback());
      await at(`/patient?id=${anna}`); await page.getByText('That is the answer.').first().waitFor(); await sleep(3500);
      check(of(chart).length === 1, `${status} is an answer: asked once, and its words are shown`);
    }
    act = (r, q) => (chart.test(where(q)) && of(chart).length < 3 ? r.abort() : r.fallback());
    await at(`/patient?id=${anna}`); await page.getByTestId('take-call').waitFor();
    const three = of(chart).slice(0, 3).map((x) => x.number);
    check(/^[0-9a-f]{16}$/.test(three[0]) && new Set(three).size === 1, 'three tries of one read carry one number');
    check(new Set(log.filter((x) => x.number && !chart.test(x.what)).map((x) => x.number)).size === new Set(log.filter((x) => !chart.test(x.what) && x.number)).size, 'and every other read its own');
    // a poll stays a poll: it must not keep an unattended screen signed in
    act = (r, q) => (/^GET \/tasks$/.test(where(q)) && q.headers()['x-aetheris-background'] ? r.abort() : r.fallback());
    log.length = 0; const end = Date.now() + 45000; while (of(/^GET \/tasks$/).filter((x) => x.background).length < 3 && Date.now() < end) await sleep(300);
    const polls = of(/^GET \/tasks$/).filter((x) => x.background), first = polls.filter((x) => x.number === polls[0].number);
    check(first.length === 3 && first.every((x) => x.background === '1'), 'a request in the background that is asked again stays one in the background');
    act = (r) => r.fallback();
    // a save without an answer is sent again, always with its own one number, by which the server stores it once (lost_saves_real.js: the ones that did arrive)
    const paid = () => psql(`SELECT count(*) FROM patient_payments WHERE patient_id = '${anna}'`); let n = 0;
    for (const [why, lose] of [['no connection', (r) => r.abort()], ['a server fault', (r) => r.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"Internal Server Error"}' })]]) {
      await at(`/patient?id=${anna}`); await page.getByRole('button', { name: 'Record payment' }).click(); const form = page.getByTestId('payment-form'); await form.locator('input').first().fill('5.00');
      const save = new RegExp(`^POST /patients/${anna}/payments$`); act = (r, q) => (save.test(where(q)) ? lose(r) : r.fallback());
      await form.locator('button.primary').click(); await page.locator('[data-testid=account] [role=alert]').first().waitFor(); await sleep(4000);
      const sent = of(save), numbers = new Set(sent.map((x) => x.save));
      check(sent.length === 4 && numbers.size === 1 && /^[0-9a-f]{32}$/.test(sent[0].save) && !sent[0].number, `a payment that got no answer (${why}) is sent four times, each time as the same save`);
      check(paid() === String(n), 'and none of these arrived');
      act = (r) => r.fallback(); await form.locator('button.primary').click(); await form.waitFor({ state: 'detached' }); await sleep(500);
      check(paid() === String(++n) && of(save).length === 5 && of(save)[4].save === sent[0].save, 'pressed again when the connection is back: still the same save, recorded once');
    }
    // the search only looks something up, although it is a POST
    let lost = 0; act = (r, q) => (/^POST \/patients\/search$/.test(where(q)) && lost++ < 1 ? r.abort() : r.fallback());
    await at('/patients'); await page.getByLabel('Search patients').fill(last); await page.locator('.picker').getByText('Bert').first().waitFor();
    check(of(/^POST \/patients\/search$/).length >= 2, 'a search that got no answer is asked again');
    act = (r, q) => (chart.test(where(q)) ? r.abort() : r.fallback()); await at(`/patient?id=${anna}`); await page.getByTestId('try-again').first().waitFor();
    check(/The chart could not be loaded\. The server did not answer\. Check the wireless connection\. Try again/.test(await page.getByTestId('try-again').first().innerText()), 'plain words: what is missing, why, and "Try again"');
    act = (r) => r.fallback(); await page.getByTestId('try-again').first().getByRole('button').click(); await page.getByTestId('take-call').waitFor();
    // "Try again" while a form is open: what is being typed stays, and the newer list waits for "Show"
    await at('/tasks'); const wait = page.getByRole('button', { name: /^(Waiting|Try again later)…/ }).first(), what = page.locator('form input[maxlength="500"]'); await wait.click();
    act = (r, q) => (/^GET \/tasks$/.test(where(q)) ? r.abort() : r.fallback());
    await what.fill('left a message'); await page.getByRole('button', { name: /^Keep/ }).click(); const stale = page.getByTestId('try-again').filter({ hasText: 'Could not refresh the tasks' }); await stale.waitFor();
    await wait.click(); await what.fill('macular hole, surgery next week');
    act = (r, q) => (/^GET \/tasks$/.test(where(q)) ? r.fulfill({ json: [] }) : r.fallback());   // somebody else has closed it meanwhile
    await stale.getByRole('button').click(); await stale.waitFor({ state: 'detached' });
    check(await what.inputValue() === 'macular hole, surgery next week', '"Try again" beside an open form: what is typed stays');
    await page.getByRole('button', { name: 'Show', exact: true }).click(); check((await page.innerText('main')).includes('You had written: “macular hole, surgery next week”'), 'and it is named when the newer list is shown');
    act = (r) => r.fallback();
    await page.context().close();

    // ---------- the scans of a visit whose list hangs: before, "Loading…" for good ----------
    const doc = await sign('provider'); let hung = 0;
    const list = new RegExp(`^GET /patients/${anna}/imaging$`); await doc.route('**/api/**', (r) => (list.test(where(r.request())) && hung++ < 1 ? undefined : r.fallback()));
    const t0 = Date.now(); await doc.goto(`${WEB}/visit?id=${open}`);
    await doc.waitForFunction((id) => { const i = [...document.querySelectorAll(`[data-study="${id}"] img`)]; return i.length && i.every((k) => k.complete && k.naturalWidth > 0); }, study, { timeout: 25000 });
    check(Date.now() - t0 > 7500 && hung >= 2, `the list of scans never answered: given up and asked again, the picture is there after ${Math.round((Date.now() - t0) / 1000)} s`);
    // ---------- a connection that swallows everything: also a list that is read again every few seconds says so ----------
    const quiet = await doc.context().newPage(); await quiet.goto(WEB + '/worklist'); await quiet.getByText('Good', { exact: false }).first().waitFor(); await settled(quiet);
    const calls = await doc.context().newPage(); await calls.goto(WEB + '/tasks'); await settled(calls); const t1 = Date.now();
    await Promise.all([quiet, calls].map((p, k) => p.route('**/api/**', (r) => ((k ? /^GET \/calls/ : /^GET \/encounters/).test(where(r.request())) ? undefined : r.fallback()))));
    await Promise.all([quiet.getByText("Today's list may be out of date.").waitFor({ timeout: 45000 }), calls.getByText(/Could not (refresh the|check for patients') calls/).waitFor({ timeout: 45000 })]);
    check(true, `the worklist and the calls say so after ${Math.round((Date.now() - t1) / 1000)} s of silence`);
    await doc.context().close();
  }
  await browser.close();
  console.log(`all ${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
