// Demo date rollover (NEXT_PUBLIC_DEMO=1 build served at E2E_BASE). The defect it guards: the demo made its sample
// appointments only when the browser first created the demo database, so coming back on another day showed an empty
// worklist. Now lib/demo.ts adds a clinic day once per local date, keeps everything made earlier, never duplicates.
// Uses Playwright's clock to move the browser's date. Run: node e2e/demo_rollover.js
const { chromium } = require('playwright');
const { pressSign } = require('./visit');
const B = process.env.E2E_BASE || 'http://localhost:8765/Retna.Ai';
let fails = 0;
const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) fails++; };
const DAY1 = new Date('2026-12-14T10:00:00'), DAY2 = new Date('2026-12-15T09:30:00'), DAY9 = new Date('2026-12-22T14:00:00');
(async () => {
  const browser = await browser_();
  async function browser_() { return chromium.launch(); }
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 900 } });
  await ctx.clock.install({ time: DAY1 });
  const page = await ctx.newPage(); page.setDefaultTimeout(8000);
  const errs = []; page.on('pageerror', e => errs.push(e.message));
  page.on('dialog', d => d.accept());
  const db = () => page.evaluate(() => JSON.parse(localStorage.getItem('aetheris-demo-v3')));
  const rows = async () => { await page.goto(B + '/worklist/'); await page.waitForSelector('[data-testid=wl-row], [data-testid=empty-day]'); return page.locator('[data-testid=wl-row]').count(); };
  await page.goto(B + '/'); await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); }); await page.goto(B + '/');
  await page.fill('input[autocomplete=username]', 'provider@demo.example'); await page.fill('input[type=password]', 'x');
  await page.click('text=Continue'); await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")');
  await page.waitForURL(/worklist/);

  const n1 = await rows();
  ok(n1 >= 8, `day 1: a full clinic (${n1} visits)`);
  const t = await page.innerText('.qlist');
  for (const r of ['glaucoma', 'wet AMD', 'diabetic', 'cataract evaluation', 'post-op', 'dry eye']) ok(t.toLowerCase().includes(r.toLowerCase()), `day 1 includes a ${r} visit`);
  ok(/waiting for intake/.test(t) && /signed/.test(t), 'day 1 has a visit waiting for intake and a signed one');
  const d1 = await db();
  ok(new Set(d1.patients.map(p => p.patient_id)).size === d1.patients.length && d1.patients.length >= 10, `${d1.patients.length} fictional patients, no duplicates`);

  // sign one visit on day 1 (Eve's dry eye is still in intake; Cleo is ready)
  await page.locator('[data-testid=wl-row]:has-text("Mockridge")').click();
  await page.waitForSelector('[data-testid=workspace]');
  const cleoEnc = page.url().split('id=')[1];
  await page.fill('textarea', 'Lids OU normal. Cornea OU clear. Macula OU flat, no edema. Assessment: type 2 diabetes without retinopathy. Plan: return 12 months.');
  await page.click('[data-testid=structure]'); await page.waitForSelector('[data-testid=review-title]', { timeout: 30000 });
  for (let i = 0; i < 10 && await page.locator('button:has-text("Confirm as dictated"), button:has-text("Seen, keep it")').count(); i++) { await page.locator('button:has-text("Confirm as dictated"), button:has-text("Seen, keep it")').first().click().catch(() => {}); await page.waitForTimeout(300); }
  await page.waitForSelector('[data-testid=ready]');
  await page.click('[data-testid=review-sign]'); await pressSign(page);
  await page.waitForSelector('[data-testid=signed-banner]');
  ok(true, 'day 1: a visit signed');

  // same day again: nothing added, nothing duplicated
  const before = await db();
  await page.reload(); const nAgain = await rows(); const again = await db();
  ok(nAgain === n1 && again.encounters.length === before.encounters.length && again.appointments.length === before.appointments.length, 'same day, reloaded: no second clinic, no duplicates');

  // next day
  await ctx.clock.setSystemTime(DAY2);
  const n2 = await rows(); const d2 = await db();
  ok(n2 >= 8, `day 2: a fresh clinic (${n2} visits)`);
  ok(d2.patients.length === d1.patients.length, 'day 2: same patients, none duplicated');
  ok(d2.encounters.some(e => e.encounter_id === cleoEnc && e.status === 'signed'), "day 1's signed visit is kept");
  ok(d2.meta.days.join() === '2026-12-14,2026-12-15', 'each day seeded once');
  await page.goto(B + '/patient/?id=p2'); await page.waitForLoadState('networkidle');
  ok((await page.innerText('[data-testid=visits]')).includes('Dec 14'), "day 1's visit shows in the patient's chart on day 2");
  await page.goto(B + '/visit/?id=' + cleoEnc); await page.waitForSelector('[data-testid=workspace]');
  ok(await page.locator('[data-testid=action-signed]').count() === 1, "day 1's signed note opens read-only on day 2");

  // a week later
  await ctx.clock.setSystemTime(DAY9);
  const n9 = await rows();
  ok(n9 >= 8, `a week later: a clinic again (${n9} visits)`);

  // a database from the PR 82 build (no meta) gains today's clinic and keeps its records
  // The open worklist's own requests (each waits 120 ms like a network call) re-seed the database as soon as they read it,
  // so the count of kept records is taken in the SAME synchronous step as the write. Reading it in a second evaluate was
  // the intermittent failure: a request landing in between had already added today's clinic (60 ms was enough).
  // Today's appointments are matched by LOCAL date, as the app does (not by the UTC prefix of starts_at).
  const kept = await page.evaluate(() => { const d = JSON.parse(localStorage.getItem('aetheris-demo-v3')); delete d.meta;
    const ymd = (x) => { const t = new Date(x); return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`; };
    d.appointments = d.appointments.filter(a => ymd(a.starts_at) !== '2026-12-22'); d.encounters = d.encounters.filter(e => e.date_of_service !== '2026-12-22');
    localStorage.setItem('aetheris-demo-v3', JSON.stringify(d)); return d.encounters.length; });
  const nOld = await rows(); const dOld = await db();
  ok(nOld >= 8 && dOld.encounters.length >= kept + 7 && dOld.encounters.some(e => e.encounter_id === cleoEnc) && dOld.meta.days.includes('2026-12-22'),
    `an older demo database (no day record) gets today's clinic, records kept (${kept} kept + ${dOld.encounters.length - kept} new)`);

  // reset: asks first, then a fresh clinic for today
  await page.click('.wlfoot button:has-text("Reset demo")');
  await page.waitForSelector('[data-testid=wl-row]');
  const dR = await db();
  ok(dR.meta.days.join() === '2026-12-22' && !dR.encounters.some(e => e.encounter_id === cleoEnc), 'reset: earlier work gone, one fresh day');
  ok(errs.length === 0, 'no page errors ' + JSON.stringify(errs));
  await browser.close();
  console.log(fails ? `${fails} FAILED` : 'all passed');
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
