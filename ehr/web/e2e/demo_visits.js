// The public demo must do what the server does. The 38 whole visits of backend/tests/whole_visits.json go through the demo in the browser: every note, question,
// drug warning and code it stores must equal what backend/app itself answers here (python3 with pydantic; test_demo_engine.py holds that against the real API).
// Then the three ready dictations, the price list, a browser that keeps nothing and one in which the note maker cannot start. Run: node e2e/demo_visits.js (built demo served at E2E_BASE)
const { chromium } = require('playwright');
const { spawnSync } = require('child_process');
const fs = require('fs'), path = require('path');
const { noteSaved } = require('./visit');
const B = process.env.E2E_BASE || 'http://localhost:8765/Retna.Ai', SHOTS = process.env.E2E_SHOTS || '/tmp/shots', BACKEND = path.join(__dirname, '../../backend');
fs.mkdirSync(SHOTS, { recursive: true });
const V = JSON.parse(fs.readFileSync(path.join(BACKEND, 'tests/whole_visits.json'), 'utf8'));
let fails = 0;
const ok = (c, what) => { console.log((c ? 'ok   ' : 'FAIL ') + what); if (!c) fails++; };
const sorted = (v) => (Array.isArray(v) ? v.map(sorted) : v && typeof v === 'object' ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, sorted(v[k])])) : v);
const chart = (v, pid) => ({
  medications: (v.chart.medications || []).map(([name, eye, sig], i) => ({ med_id: `00000000-0000-4000-8000-0000000000${10 + i}`, patient_id: pid, name, eye, sig, status: 'active', recorded_at: '2026-01-05T12:00:00Z' })),
  problems: (v.chart.problems || []).map(([code, description, eye], i) => ({ problem_id: `p${i}`, patient_id: pid, code, description, eye, status: 'active', recorded_at: '2026-01-05T12:00:00Z' })),
  allergies: (v.chart.allergies || []).map((substance, i) => ({ allergy_id: `a${i}`, patient_id: pid, substance, reaction: null, recorded_at: '2026-01-05T12:00:00Z' })) });

// the server's own answers
const today = new Date().toLocaleDateString('sv'), who = { first_name: 'Vera', last_name: 'Visitor', dob: '1957-03-14' };
const py = spawnSync('python3', ['-c', 'import json, sys\nimport bridge\nprint(json.dumps([json.loads(bridge.call("process", json.dumps(v), json.dumps(b))) for v, b in json.load(sys.stdin)]))'], { encoding: 'utf8', maxBuffer: 1e9,
  env: { ...process.env, PYTHONPATH: [path.join(__dirname, '../demo_engine'), BACKEND].join(':'), PYTHONDONTWRITEBYTECODE: '1' },
  input: JSON.stringify(V.map((v, i) => [{ today, user: 'u-provider', encounter: { encounter_id: 'e' + i, patient_id: 'v' + i, provider_id: 'u-provider', date_of_service: today, status: 'in-progress', chief_complaint: v.name, ...who },
    patient: who, corrections: [], findings: v.base, ...chart(v, 'v' + i), recalls: [], ai_draft: null, last_version: 0, working: null }, { transcript: v.say }])) });
if (py.status) { console.error(py.stderr); process.exit(1); }
const want = JSON.parse(py.stdout).map((a) => a.rows[0][1].content);

const signIn = async (p, who = 'provider') => {
  p.setDefaultTimeout(30000); p.on('dialog', (d) => d.accept());
  await p.goto(B + '/'); await p.fill('input[autocomplete=username]', who + '@demo.example'); await p.fill('input[type=password]', 'x'); await p.click('text=Continue');
  await p.fill('input[autocomplete=one-time-code]', '123456'); await p.click('button:has-text("Sign in")'); await p.waitForSelector('nav');
};
const add = (p, v, i) => p.evaluate(([v, i, who, rows, day]) => {
  const K = 'aetheris-demo-v3', d = JSON.parse(localStorage.getItem(K)), now = new Date().toISOString();
  d.patients.push({ ...d.patients[0], patient_id: 'v' + i, ...who });
  for (const k of ['medications', 'problems', 'allergies']) d[k].push(...rows[k]);
  d.encounters.push({ encounter_id: 'e' + i, patient_id: 'v' + i, provider_id: 'u-provider', date_of_service: day, status: 'in-progress', chief_complaint: v.name, created_at: now, intake_done_at: now });
  d.findings['e' + i] = { ...v.base }; localStorage.setItem(K, JSON.stringify(d));
}, [v, i, who, chart(v, 'v' + i), today]);
const draft = (p, id) => p.evaluate((id) => JSON.parse(localStorage.getItem('aetheris-demo-v3')).notes.filter((n) => n.encounter_id === id && n.kind === 'ai_draft').pop()?.content, id);

(async () => {
  const browser = await chromium.launch(), got = [], shown = [], errs = [];
  const lane = async (n, of) => {
    const p = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage(); p.on('pageerror', (e) => errs.push(e.message));
    await signIn(p);
    for (let i = n; i < V.length; i += of) {
      await add(p, V[i], i); await p.goto(`${B}/visit/?id=e${i}`);
      await p.fill('#tx', V[i].say); await p.click('[data-testid=structure]'); await p.waitForSelector('[data-testid=review-title]');
      got[i] = await draft(p, 'e' + i); shown[i] = await p.locator('[data-testid=review-item]').count();
    }
  };
  const extras = async () => {
    const p = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage(); p.on('pageerror', (e) => errs.push(e.message));
    await p.goto(B + '/'); ok((await p.innerText('[data-testid=left-out]')).includes('Not in this demo: scans'), 'the sign-in page says what the demo leaves out');
    await signIn(p);
    for (let i = 0; i < 3; i++) await add(p, { name: 'ready', base: { iop_od: 15, iop_os: 15 }, chart: {} }, 100 + i);
    const ready = async (i) => {
      await p.goto(`${B}/visit/?id=e${100 + i}`); await p.getByTestId('ready-dictations').click(); await p.locator('[data-menu] [role=menuitem]').nth(i).click(); await p.click('[data-testid=structure]'); await p.waitForSelector('[data-testid=review-title]'); return draft(p, 'e' + (100 + i));
    };
    const dry = await ready(0);
    ok(!dry.review.length && !dry.alerts.length && dry.medications.length === 1 && dry.billing.icd10_codes[0]?.code === 'H04.123', 'ready dictation 1: a complete note without a question');
    ok(!await p.locator('[data-testid=ready-dictations]').count(), 'the ready dictations are gone once there is a note');
    await noteSaved(p); await p.click('[data-testid=review-sign]'); await p.waitForSelector('[data-testid=confirm-sign]:not([disabled])'); await p.waitForTimeout(1000); await p.click('[data-testid=confirm-sign]'); await p.waitForSelector('[data-testid=signed-banner]');
    const after = await p.evaluate(() => { const d = JSON.parse(localStorage.getItem('aetheris-demo-v3')); return { meds: d.medications.filter((m) => m.patient_id === 'v100').length, rx: d.tasks.filter((t) => t.patient_id === 'v100' && t.kind === 'rx').length, back: d.recalls.filter((r) => r.patient_id === 'v100').length, claim: d.claims.find((c) => c.encounter_id === 'e100')?.clearinghouse_status }; });
    ok(JSON.stringify(after) === '{"meds":1,"rx":1,"back":1,"claim":"queued"}', 'and signing it makes the prescription, its task, the return visit and the claim ' + JSON.stringify(after));
    const shot = await ready(1);
    ok(!shot.review.length && shot.billing.procedures[0]?.code === '67028' && shot.billing.procedures[0].modifiers[0] === 'RT' && shot.drugs_heard[0]?.includes('Eylea'), 'ready dictation 2: an injection of the right eye, the drug offered');
    const trap = await ready(2);
    ok(trap.review.some((r) => r.kind === 'contradiction' && r.field === 'cornea_os') && trap.alerts.some((a) => a.severity === 'stop' && /dorzolamide/.test(a.message)), 'ready dictation 3: both mistakes are found');
    ok(!await p.locator('[data-testid=ready]').count(), 'and the note cannot be signed yet'); await p.screenshot({ path: `${SHOTS}/demo_trap.png` });

    // the price list: asks the server's code without a visit
    const desk = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage(); desk.on('pageerror', (e) => errs.push(e.message));
    await signIn(desk, 'admin'); await desk.goto(B + '/claims/prices/'); await desk.waitForSelector('tr:has-text("92014"):has-text("sample price")'); ok(await desk.locator('tbody tr').count() > 15, 'the price list opens (it needs the note maker, but no visit)');

    // a browser that keeps nothing: said so, and the page neither reloads itself nor reads for ever
    const full = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage(); full.on('pageerror', (e) => errs.push(e.message));
    await signIn(full); await add(full, { name: 'full', base: {}, chart: { allergies: ['sulfa'] } }, 200);
    await full.addInitScript(() => { window.tries = 0; const set = Storage.prototype.setItem; Storage.prototype.setItem = function (k, v) { if (k.startsWith('aetheris-demo-')) { window.tries++; throw new DOMException('full', 'QuotaExceededError'); } set.call(this, k, v); }; });
    await full.goto(`${B}/visit/?id=e200`); await full.fill('#tx', V[0].say); await full.click('[data-testid=structure]'); await full.waitForSelector('[data-testid=review-title]');
    // the note's last writes come up to a second after its title: let them end, then not one more may follow
    await full.waitForTimeout(1500); const tries = await full.evaluate(() => window.tries); await full.waitForTimeout(1500);
    ok((await full.innerText('body')).includes("this browser cannot keep the demo's data") && tries < 20 && await full.evaluate(() => window.tries) === tries, 'storage that is full: said so, the note is made all the same, nothing runs in a circle ' + tries);

    // saved edits are there at once when the page is opened again, also in a browser in which the note maker does not start: said so, nothing made up, the words stay
    await add(p, { name: 'edited', base: { iop_od: 15, iop_os: 15 }, chart: {} }, 104); await p.goto(`${B}/visit/?id=e104`); await p.fill('#tx', V[0].say); await p.click('[data-testid=structure]'); await p.waitForSelector('[data-testid=review-title]');
    const plan = p.locator('#f-plan_text'); await plan.fill('Observe, my own words.');
    await p.waitForFunction(() => JSON.parse(localStorage.getItem('aetheris-demo-v3')).drafts?.some((d) => d.encounter_id === 'e104' && JSON.stringify(d.content).includes('my own words')));
    const again = async () => { await p.goto(`${B}/visit/?id=e104`); return await plan.waitFor({ timeout: 2500 }).then(() => plan.inputValue(), () => 'no note yet') === 'Observe, my own words.' && !await p.locator('[data-testid=ready-dictations]').count(); };
    ok(await again(), 'a visit opened again shows the note with the saved edits, before the note maker has started');
    // and one in which it does not start at all
    await p.addInitScript(() => { const W = window.Worker; window.Worker = function (u, o) { if (!String(u).includes('/engine/')) return new W(u, o); const w = { postMessage() {}, terminate() {} }; setTimeout(() => w.onerror({ message: 'blocked by the test' }), 300); return w; }; });
    ok(await again(), 'and without the note maker as well');
    await add(p, { name: 'no engine', base: {}, chart: {} }, 103); await p.goto(`${B}/visit/?id=e103`);
    await p.fill('#tx', V[0].say); await p.click('[data-testid=structure]'); await p.waitForSelector('[data-testid=gen-failed]');
    ok((await p.innerText('[data-testid=gen-failed]')).includes('could not be started in this browser') && !await draft(p, 'e103') && await p.inputValue('#tx') === V[0].say, 'without the note maker: the demo says so, makes no note and keeps the words');
    await p.waitForSelector('text=This chart was not checked'); ok(!(await p.innerText('body')).includes('is loading the checks'), 'and the chart line says that nothing was checked');
  };
  await Promise.all([lane(0, 3), lane(1, 3), lane(2, 3), extras()]);
  let same = 0;
  V.forEach((v, i) => {
    const strip = ({ structuring_ms, ...c }) => JSON.stringify(sorted(c)), a = strip(got[i] ?? {}), b = strip(want[i]);
    if (a === b) same++; else { let k = 0; while (a[k] === b[k]) k++; ok(false, `${v.name}: the demo differs from the server\n  demo   ...${a.slice(Math.max(0, k - 80), k + 160)}\n  server ...${b.slice(Math.max(0, k - 80), k + 160)}`); }
  });
  ok(same === V.length, `${same} of ${V.length} visits: the demo's note, questions, warnings and codes are the server's`);
  const filled = (c) => Object.entries(c?.findings ?? {}).filter(([k, x]) => x && !/_text$/.test(k)).length, sum = (f) => V.reduce((n, _, i) => n + f(i), 0);
  ok(sum((i) => filled(got[i])) >= 216, `exam findings filed: ${sum((i) => filled(got[i]))}, the server ${sum((i) => filled(want[i]))}`);
  ok(V.every((_, i) => !want[i].review.some((r) => r.kind !== 'missing') || shown[i]), `questions on the screen: ${sum((i) => shown[i])}`);
  ok(!errs.length, 'no page errors ' + JSON.stringify(errs));
  await browser.close(); console.log(fails ? `${fails} FAILED` : 'all passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
