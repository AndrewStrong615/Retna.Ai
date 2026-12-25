// Signing needs its own deliberate press (public demo build: NEXT_PUBLIC_DEMO=1 NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1, at E2E_BASE).
// The defect it guards (independent review of PR 83): with focus on "Review & sign", HOLDING Enter opened the dialog
// with the first keydown and the auto-repeated keydowns pressed the dialog's focused Sign button: signed without a
// separate confirmation. Playwright's keyboard.down on a key that is already down sends a real repeated keydown
// (repeat: true), the same as a held key. After every attempt the encounter must still be unsigned in the demo's store.
// Run: node e2e/demo_sign_keys.js   (E2E_SIZES="1536x864,834x1194" by default)
const { chromium } = require('playwright');
const { noteSaved } = require('./visit');
const B = process.env.E2E_BASE || 'http://localhost:8765/Retna.Ai';
const SIZES = (process.env.E2E_SIZES || '1536x864,834x1194').split(',').map((s) => s.split('x').map(Number));
let fails = 0;
const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) fails++; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function run(browser, [W, H]) {
  const tag = `${W}x${H}`;
  const ctx = await browser.newContext({ viewport: { width: W, height: H } });
  const page = await ctx.newPage(); page.setDefaultTimeout(8000);
  const errs = []; page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.dismiss());
  await page.goto(B + '/'); await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); }); await page.goto(B + '/');
  await page.fill('input[autocomplete=username]', 'provider@demo.example'); await page.fill('input[type=password]', 'x');
  await page.click('text=Continue'); await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")');
  await page.waitForSelector('.qlist');
  await page.click('button:has-text("Walk-in")');
  await page.fill('input[aria-label="Search patients"]', 'Placeholder');
  await page.locator('button:has-text("Start visit")').first().click();
  await page.waitForSelector('[data-testid=workspace]');
  const id = page.url().split('id=')[1];
  await page.fill('textarea', 'Lids OU normal. Cornea OU clear. Assessment: dry eye syndrome OU. Plan: start artificial tears OU qid. Return 3 months.');
  await page.click('[data-testid=structure]'); await page.waitForSelector('[data-testid=review-title]', { timeout: 30000 });
  for (let i = 0; i < 12 && await page.locator('button:has-text("Confirm as dictated"), button:has-text("Seen, keep it"), button:has-text("Confirm my correction")').count(); i++) {
    await page.locator('button:has-text("Confirm as dictated"), button:has-text("Seen, keep it"), button:has-text("Confirm my correction")').first().click({ timeout: 3000 }).catch(() => {}); await sleep(400);
  }
  await noteSaved(page);

  // the demo's own store: encounter status and how many signed note versions exist
  const state = () => page.evaluate((id) => {
    const db = JSON.parse(localStorage.getItem('aetheris-demo-v3') || '{}');
    return { status: db.encounters?.find((e) => e.encounter_id === id)?.status, signed: (db.notes || []).filter((n) => n.encounter_id === id && n.kind === 'signed').length };
  }, id);
  const dialog = () => page.locator('[data-testid=sign-dialog]').count();
  const focusIsSign = () => page.evaluate(() => document.activeElement?.getAttribute('data-testid') === 'confirm-sign');
  const unsigned = async (what) => { await sleep(600); const s = await state(); ok(s.status !== 'signed' && s.signed === 0, `${tag} ${what}: still unsigned (status ${s.status})`); };
  const close = async () => { if (await dialog()) { await page.keyboard.press('Escape'); await sleep(250); } };
  const holdOn = async (sel, key, n = 12, mods = []) => {
    await page.locator(sel).focus();
    for (const m of mods) await page.keyboard.down(m);
    for (let i = 0; i < n; i++) { await page.keyboard.down(key); await sleep(35); }   // first keydown, then n-1 repeats
    await page.keyboard.up(key); for (const m of mods) await page.keyboard.up(m);
  };

  // 1. held Enter on "Review & sign": opens the dialog, never signs; focus starts on the dialog, not on Sign
  await holdOn('[data-testid=review-sign]', 'Enter');
  ok(await dialog() === 1, `${tag} held Enter on Review & sign opens the dialog`);
  ok(!(await focusIsSign()) && await page.evaluate(() => document.activeElement?.getAttribute('role') === 'dialog'), `${tag} focus starts on the dialog itself, not on Sign`);
  await unsigned('held Enter on Review & sign');
  // keep holding Enter inside the open dialog
  for (let i = 0; i < 10; i++) { await page.keyboard.down('Enter'); await sleep(35); } await page.keyboard.up('Enter');
  await unsigned('Enter held again inside the dialog');
  // 2. held Enter, then Tab to Sign while still holding: the repeats that reach Sign do not press it
  await close();
  await page.locator('[data-testid=review-sign]').focus();
  await page.keyboard.down('Enter'); await page.waitForSelector('[data-testid=sign-dialog]'); await sleep(100);
  await page.keyboard.press('Tab');
  ok(await focusIsSign(), `${tag} Tab from the dialog reaches Sign first`);
  for (let i = 0; i < 10; i++) { await page.keyboard.down('Enter'); await sleep(35); } await page.keyboard.up('Enter');
  await unsigned('Enter held from before, Tab onto Sign, repeats');
  // 3. held Ctrl+Enter and Cmd+Enter (the open-dialog shortcut)
  for (const mod of ['Control', 'Meta']) {
    await close(); await page.locator('.paper').first().click({ position: { x: 4, y: 4 } }).catch(() => {});
    await page.keyboard.down(mod); for (let i = 0; i < 12; i++) { await page.keyboard.down('Enter'); await sleep(35); }
    await page.keyboard.up('Enter'); await page.keyboard.up(mod);
    ok(await dialog() === 1, `${tag} held ${mod}+Enter opens the dialog once`);
    await unsigned(`held ${mod}+Enter`);
    // the same combination with Sign focused does not confirm
    await page.keyboard.press('Tab'); await page.keyboard.press(`${mod}+Enter`);
    await unsigned(`${mod}+Enter with Sign focused`);
  }
  // 4. Space: pressed on Review & sign opens; held Space never signs
  await close();
  await page.locator('[data-testid=review-sign]').focus(); await page.keyboard.press(' ');
  ok(await dialog() === 1, `${tag} Space on Review & sign opens the dialog`);
  for (let i = 0; i < 10; i++) { await page.keyboard.down(' '); await sleep(35); } await page.keyboard.up(' ');
  await unsigned('Space held in the dialog');
  await close(); await holdOn('[data-testid=review-sign]', ' ');
  await unsigned('Space held on Review & sign');
  // Space pressed down on the dialog, Tab onto Sign while held, released there: not a press of Sign
  await close(); await page.click('[data-testid=review-sign]'); await page.waitForSelector('[data-testid=sign-dialog]');
  await page.keyboard.down(' '); await page.keyboard.press('Tab');
  for (let i = 0; i < 5; i++) { await page.keyboard.down(' '); await sleep(35); }
  ok(await focusIsSign(), `${tag} (Space still held, focus now on Sign)`);
  await page.keyboard.up(' ');
  await unsigned('Space held from before, released on Sign');
  // 5. rapid separate Enter presses, and a double click on Review & sign
  await close();
  await page.locator('[data-testid=review-sign]').focus();
  for (let i = 0; i < 6; i++) await page.keyboard.press('Enter');
  await unsigned('six quick Enter presses');
  await close();
  await page.dblclick('[data-testid=review-sign]');
  await unsigned('double click on Review & sign');   // the second click lands on Sign (disabled) or the backdrop (closes)
  // 5b. timing must not change what keys do (review round 3: Tab at 125 ms, Tab 375 ms later, Enter signed, while the same
  // keys from 500 ms cancelled). Tab, Tab, Enter = Sign, then Back to note = cancel, at every start time.
  for (const t0 of [0, 60, 125, 250, 375, 500, 900]) {
    await close();
    await page.click('[data-testid=review-sign]'); await page.waitForSelector('[data-testid=sign-dialog]');
    await sleep(t0); await page.keyboard.press('Tab'); await sleep(375); await page.keyboard.press('Tab'); await page.keyboard.press('Enter');
    await sleep(300);
    ok(await dialog() === 0, `${tag} Tab at ${t0} ms, Tab, Enter: Back to note closed the dialog`);
    await unsigned(`Tab at ${t0} ms, Tab 375 ms later, Enter`);
  }
  for (const t0 of [0, 125, 500]) {
    await page.click('[data-testid=review-sign]'); await page.waitForSelector('[data-testid=sign-dialog]');
    await sleep(t0); await page.keyboard.press('Tab');
    ok(await focusIsSign(), `${tag} first Tab at ${t0} ms lands on Sign`);
    await page.keyboard.press('Escape'); await sleep(200);
  }
  await unsigned('Tab timing checks');
  // 6. cancellation: Escape and "Back to note" close without signing; the same patient stays on screen
  await page.click('[data-testid=review-sign]'); await page.waitForSelector('[data-testid=sign-dialog]');
  await page.keyboard.press('Escape'); await sleep(250);
  ok(await dialog() === 0 && page.url().endsWith(id), `${tag} Escape closes the dialog, same visit`);
  await page.click('[data-testid=review-sign]'); await page.click('[data-testid=sign-dialog] button:has-text("Back to note")');
  ok(await dialog() === 0, `${tag} Back to note closes the dialog`);
  await page.click('[data-testid=review-sign]'); await page.keyboard.press('Tab'); await page.keyboard.press('Tab'); await page.keyboard.press('Enter');
  ok(await dialog() === 0, `${tag} Tab, Tab, Enter = Back to note by keyboard`);
  await unsigned('every cancellation');
  // 7. J / K still never switch patients while the dialog is open
  await page.click('[data-testid=review-sign]'); await page.keyboard.press('k'); await page.keyboard.press('j'); await sleep(300);
  ok(page.url().endsWith(id) && await dialog() === 1, `${tag} J / K with the dialog open: same patient`);
  // 8. the deliberate confirmation works, with no waiting: Tab to Sign, then Enter (wide) or Space (narrow); taps: demo_shortcuts.js
  await page.keyboard.press('Tab'); ok(await focusIsSign(), `${tag} Tab reaches Sign`);
  await page.keyboard.press(W >= 1200 ? 'Enter' : ' ');
  await page.waitForSelector('[data-testid=signed-banner], [data-testid=action-signed]');
  await sleep(400);
  const s = await state();
  ok(s.status === 'signed' && s.signed === 1, `${tag} deliberate ${W >= 1200 ? 'Tab + Enter' : 'Tab + Space'} signs once (status ${s.status}, signed versions ${s.signed})`);
  ok(page.url().endsWith(id), `${tag} the visit signed is the one on screen`);
  ok(errs.length === 0, `${tag} no page errors ${JSON.stringify(errs)}`);
  await ctx.close();
}

(async () => {
  const browser = await chromium.launch();
  for (const size of SIZES) await run(browser, size);
  await browser.close();
  console.log(fails ? `${fails} FAILED` : 'all passed');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
