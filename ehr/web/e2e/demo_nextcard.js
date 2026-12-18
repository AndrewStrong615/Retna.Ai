// The worklist's "Next" card on the public demo build (NEXT_PUBLIC_DEMO=1, served at E2E_BASE), with a SECOND TAB changing the
// clinic's data (the demo backend lives in localStorage, shared by both tabs, like two screens on one server).
// Defects it guards (independent review of PR 83, round 3):
//  1. when the next patient changed on an automatic refresh, the card drew the PREVIOUS patient's VA / IOP / allergies under
//     the NEW patient's name for at least one render. A MutationObserver records every state the card ever showed; none may
//     pair a name with another patient's clinical details.
//  2. when the same visit stayed next, its clinical details were never fetched again (an allergy added in another tab was
//     still missing after 22.5 s). Now it must appear within one refresh (10 s), or at once when the tab regains focus.
// Run: node e2e/demo_nextcard.js
const { chromium } = require('playwright');
const B = process.env.E2E_BASE || 'http://localhost:8765/Retna.Ai';
let fails = 0;
const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) fails++; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const KEY = 'aetheris-demo-v2';

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1536, height: 864 } });
  const a = await ctx.newPage(); a.setDefaultTimeout(8000);
  const errs = []; a.on('pageerror', (e) => errs.push(e.message));
  await a.goto(B + '/'); await a.evaluate(() => { localStorage.clear(); sessionStorage.clear(); }); await a.goto(B + '/');
  await a.fill('input[autocomplete=username]', 'provider@demo.example'); await a.fill('input[type=password]', 'x');
  await a.click('text=Continue'); await a.fill('input[autocomplete=one-time-code]', '123456'); await a.click('button:has-text("Sign in")');
  await a.waitForSelector('[data-testid=next-card] .nc-facts .fact');
  // record every state the card shows: the name and the allergy text, as committed to the page
  await a.evaluate(() => {
    window.__cardStates = [];
    const snap = () => { const c = document.querySelector('[data-testid=next-card]'); if (!c) return;
      const name = c.querySelector('h2 button')?.textContent?.trim(); const al = [...c.querySelectorAll('.fact')].map((x) => x.textContent.trim()).find((t) => /^Allergy|No allergies/.test(t)) ?? null;
      const last = window.__cardStates[window.__cardStates.length - 1]; if (!last || last.name !== name || last.al !== al) window.__cardStates.push({ name, al, t: Date.now() }); };
    snap(); new MutationObserver(snap).observe(document.body, { subtree: true, childList: true, characterData: true });
  });
  const name0 = (await a.locator('[data-testid=next-card] h2 button').innerText()).trim();

  // a second tab (same browser, same data) signs the visit that is next on tab A
  const b = await ctx.newPage();
  await b.goto(B + '/');   // same origin = same localStorage (the demo's database); sign-in is per tab and not needed here
  const db = (p) => p.evaluate((k) => JSON.parse(localStorage.getItem(k)), KEY);
  const write = (p, f) => p.evaluate(([k, src]) => { const d = JSON.parse(localStorage.getItem(k)); (0, eval)(src)(d); localStorage.setItem(k, JSON.stringify(d)); }, [KEY, f]);
  const d0 = await db(b);
  const pid0 = d0.patients.find((p) => `${p.last_name}, ${p.first_name}` === name0).patient_id;
  const enc0 = d0.encounters.find((e) => e.patient_id === pid0 && e.status !== 'signed' && e.status !== 'billed');
  await write(b, `(d) => Object.assign(d.encounters.find((e) => e.encounter_id === ${JSON.stringify(enc0.encounter_id)}), { status: 'signed', signed_at: new Date().toISOString() })`);
  await a.bringToFront();
  await a.waitForFunction((n) => { const x = document.querySelector('[data-testid=next-card] h2 button'); return x && x.textContent.trim() !== n; }, name0, { timeout: 15000 });
  await a.waitForSelector('[data-testid=next-card] .nc-facts .fact');
  await sleep(500);
  const name1 = (await a.locator('[data-testid=next-card] h2 button').innerText()).trim();
  ok(name1 !== name0, `the next patient changed after tab B signed ${name0} (now ${name1})`);

  // every recorded state: the allergy text belongs to the patient named in that state
  const d1 = await db(a);
  const allergyText = (name) => { const p = d1.patients.find((x) => `${x.last_name}, ${x.first_name}` === name); const l = d1.allergies.filter((x) => x.patient_id === p.patient_id).map((x) => x.substance);
    return l.length ? 'Allergy · ' + l.join(', ') : 'No allergies recorded'; };
  const states = await a.evaluate(() => window.__cardStates);
  const bad = states.filter((s) => s.al != null && s.al !== allergyText(s.name));
  ok(bad.length === 0, `no render paired a name with another patient's allergies (${states.length} states seen${bad.length ? ': ' + JSON.stringify(bad) : ''})`);

  // tab B adds an allergy for the patient who is now next; tab A shows it within one refresh, without a reload
  const pid1 = d1.patients.find((p) => `${p.last_name}, ${p.first_name}` === name1).patient_id;
  await b.bringToFront();
  await write(b, `(d) => d.allergies.push({ allergy_id: 'al-test-1', patient_id: ${JSON.stringify(pid1)}, substance: 'latex', reaction: 'hives', severity: 'moderate', source: 'test', recorded_at: new Date().toISOString() })`);
  const t0 = Date.now();
  await a.evaluate(() => window.dispatchEvent(new Event('blur')));   // tab A is in the background; only its timer can refresh it
  const seen = await a.waitForFunction(() => /latex/.test(document.querySelector('[data-testid=next-card] .nc-facts')?.textContent ?? ''), null, { timeout: 12500 }).then(() => true, () => false);
  ok(seen, `allergy added in tab B shows on tab A's Next card without a reload (${((Date.now() - t0) / 1000).toFixed(1)} s, limit 12.5 s)`);
  // focus brings it at once: tab B adds another, tab A regains focus
  await write(b, `(d) => d.allergies.push({ allergy_id: 'al-test-2', patient_id: ${JSON.stringify(pid1)}, substance: 'iodine contrast', reaction: 'rash', severity: 'mild', source: 'test', recorded_at: new Date().toISOString() })`);
  const t1 = Date.now();
  await a.bringToFront(); await a.evaluate(() => window.dispatchEvent(new Event('focus')));
  const seen2 = await a.waitForFunction(() => /iodine contrast/.test(document.querySelector('[data-testid=next-card] .nc-facts')?.textContent ?? ''), null, { timeout: 3000 }).then(() => true, () => false);
  ok(seen2, `returning to tab A shows the newer allergy at once (${((Date.now() - t1) / 1000).toFixed(1)} s)`);
  const states2 = (await a.evaluate(() => window.__cardStates)).filter((s) => s.al != null && s.name !== name1 && s.name !== name0);
  ok(states2.length === 0, 'the card never showed a third patient before round 2');
  // timing variations: tab B signs the next visit at different points of tab A's 10 s refresh cycle, three more times
  for (const [k, wait] of [[2, 0], [3, 3300], [4, 7100]].map((x) => x)) {
    const nm = (await a.locator('[data-testid=next-card] h2 button').innerText()).trim();
    await sleep(wait);
    const tk = await a.evaluate(() => Date.now());
    const dk = await db(b); const pk = dk.patients.find((p) => `${p.last_name}, ${p.first_name}` === nm).patient_id;
    const ek = dk.encounters.find((e) => e.patient_id === pk && e.status !== 'signed' && e.status !== 'billed');
    await write(b, `(d) => Object.assign(d.encounters.find((e) => e.encounter_id === ${JSON.stringify(ek.encounter_id)}), { status: 'signed', signed_at: new Date().toISOString() })`);
    const moved = await a.waitForFunction((n) => { const x = document.querySelector('[data-testid=next-card] h2 button'); return !x || x.textContent.trim() !== n; }, nm, { timeout: 15000 }).then(() => true, () => false);
    await sleep(800);
    const dd = await db(a);
    const alOf = (name) => { const p = dd.patients.find((x) => `${x.last_name}, ${x.first_name}` === name); const l = dd.allergies.filter((x) => x.patient_id === p.patient_id).map((x) => x.substance); return l.length ? 'Allergy · ' + l.join(', ') : 'No allergies recorded'; };
    const badk = (await a.evaluate(() => window.__cardStates)).filter((s) => s.t >= tk && s.name && s.al != null && s.al !== alOf(s.name));
    ok(moved && badk.length === 0, `round ${k} (signed ${wait} ms into the cycle): next moved on from ${nm}, no mismatched render${badk.length ? ' ' + JSON.stringify(badk) : ''}`);
  }
  ok(errs.length === 0, 'no page errors ' + JSON.stringify(errs));
  await browser.close();
  console.log(fails ? `${fails} FAILED` : 'all passed');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
