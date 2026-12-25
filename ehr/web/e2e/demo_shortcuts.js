// Keyboard safety on the public demo build (NEXT_PUBLIC_DEMO=1 NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1, served at E2E_BASE).
// The defect it guards (found on the PR 82 build): with "Review & sign" open, J / K switched the screen to the next /
// previous patient behind the signing dialog. Now global shortcuts (J, K, N, /, Ctrl/Cmd K, 1-3) never act while a
// dialog is open, while typing, during signing, or (J / K / N) with unsaved edits. The dialog names the patient on screen.
// Run: node e2e/demo_shortcuts.js
const { chromium } = require('playwright');
const { noteSaved } = require('./visit');
const B = process.env.E2E_BASE || 'http://localhost:8765/Retna.Ai';
let fails = 0;
const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) fails++; };
(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', e => errs.push(e.message));
  page.on('dialog', d => d.dismiss());   // a "leave and lose edits?" question is answered NO
  page.setDefaultTimeout(8000);
  await page.goto(B + '/'); await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); }); await page.goto(B + '/');
  await page.fill('input[autocomplete=username]', 'provider@demo.example'); await page.fill('input[type=password]', 'x');
  await page.click('text=Continue'); await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")');
  await page.waitForSelector('.qlist');

  // a second patient through Walk-in (the reproduction steps of the report)
  await page.click('button:has-text("Walk-in")');
  await page.fill('input[aria-label="Search patients"]', 'Placeholder');
  await page.locator('button:has-text("Start visit")').first().click();
  await page.waitForSelector('[data-testid=workspace]');
  const url0 = page.url(), patient0 = await page.getAttribute('[data-testid=workspace]', 'data-patient');
  const name0 = (await page.locator('.crumb b').first().innerText()).trim();

  // typing J / K / N in the dictation box types letters, never switches patients
  await page.click('textarea'); await page.keyboard.type('jkn ');
  ok(page.url() === url0, 'J/K/N typed in the dictation box stay on the patient');
  await page.fill('textarea', 'Lids OU normal. Cornea OU clear. Assessment: dry eye syndrome OU. Plan: start artificial tears OU qid. Return 3 months.');
  await page.click('[data-testid=structure]');
  await page.waitForSelector('[data-testid=review-title]', { timeout: 30000 });
  for (let i = 0; i < 12 && await page.locator('button:has-text("Confirm as dictated"), button:has-text("Seen, keep it"), button:has-text("Confirm my correction")').count(); i++) {
    await page.locator('button:has-text("Confirm as dictated"), button:has-text("Seen, keep it"), button:has-text("Confirm my correction")').first().click({ timeout: 3000 }).catch(() => {}); await page.waitForTimeout(400);
  }
  await page.waitForSelector('[data-testid=ready]');

  // focus outside any field, then open the sign dialog with the keyboard
  await page.locator('.ws h1, .paper').first().click({ position: { x: 5, y: 5 } }).catch(() => {});
  await page.keyboard.press('Control+Enter');
  await page.waitForSelector('[data-testid=sign-dialog]');
  const dlgText = await page.locator('[data-testid=sign-dialog]').innerText();
  ok(dlgText.includes(name0), `sign dialog names the patient on screen (${name0})`);
  ok((await page.getAttribute('[data-testid=sign-dialog]', 'data-encounter')) === url0.split('id=')[1], 'sign dialog is bound to the encounter on screen');

  for (const k of ['k', 'j', 'n', 'K', 'J', '/', 'Control+k', 'Meta+k', '1', '2', '3', 'Control+Enter', 'Meta+Enter']) {
    await page.keyboard.press(k); await page.waitForTimeout(250);
    ok(page.url() === url0 && await page.locator('[data-testid=sign-dialog]').count() === 1 && await page.locator('.palette').count() === 0,
      `"${k}" with the sign dialog open: same patient, dialog still open, no search box`);
  }
  // focus inside the dialog moves on Tab and stays in it (focus trap)
  for (let i = 0; i < 6; i++) await page.keyboard.press('Tab');
  ok(await page.evaluate(() => !!document.activeElement?.closest('[data-testid=sign-dialog]')), 'Tab keeps focus inside the sign dialog');
  await page.keyboard.press('Escape');
  await page.waitForTimeout(200);
  ok(await page.locator('[data-testid=sign-dialog]').count() === 0, 'Escape closes the sign dialog');
  ok(page.url() === url0, 'still the same patient after Escape');
  ok(await page.getAttribute('[data-testid=workspace]', 'data-patient') === patient0, 'workspace patient unchanged');

  // with an edit made this moment (not saved yet), J / K do not leave the visit
  await page.locator('#f-assessment_text').fill('Dry eye syndrome OU, mild');
  await page.locator('.paper').first().click({ position: { x: 5, y: 5 } }).catch(() => {});
  await page.keyboard.press('k'); await page.waitForTimeout(400);
  ok(page.url() === url0, 'K with unsaved edits asks first and stays when the answer is no');

  // Tab to the dialog's Sign, then Enter, signs THIS visit (focus starts on the dialog; e2e/demo_sign_keys.js covers held keys)
  await page.keyboard.press('Control+Enter'); await page.waitForSelector('[data-testid=sign-dialog]');
  await page.waitForSelector('[data-testid=confirm-sign]:not([disabled])');
  await page.waitForTimeout(1000);   // a medication list that comes late moves the button: presses right after it do not count (signing window)
  await page.keyboard.press('Tab'); await page.keyboard.press('Enter');
  await page.waitForSelector('[data-testid=signed-banner], [data-testid=action-signed]');
  ok(page.url() === url0, 'Tab + Enter on Sign signs the visit on screen');
  // during and after signing, J / K still work as navigation only when nothing is open
  await page.locator('.paper').first().click({ position: { x: 5, y: 5 } }).catch(() => {});
  await page.keyboard.press('k'); await page.waitForTimeout(800);   // the walk-in is the day's last check-in: K = the one before
  ok(page.url() !== url0, 'K moves to another patient once the visit is signed and nothing is open');

  // the Ctrl K box: J / K typed in its box are letters
  await page.keyboard.press('Control+k'); await page.waitForSelector('.palette');
  const url1 = page.url();
  await page.keyboard.type('jk'); await page.waitForTimeout(300);
  ok(page.url() === url1 && (await page.inputValue('.palette input')) === 'jk', 'J/K typed in search are letters');
  await page.keyboard.press('Escape');
  ok(await page.locator('.palette').count() === 0, 'Escape closes search');
  // ---- iPad (touch): taps only. The sign bar never covers the field being edited; the sign dialog is tap-safe.
  const tctx = await browser.newContext({ viewport: { width: 1194, height: 834 }, hasTouch: true });
  const t = await tctx.newPage(); t.setDefaultTimeout(8000); t.on('pageerror', e => errs.push('touch ' + e.message)); t.on('dialog', d => d.dismiss());
  await t.goto(B + '/'); await t.evaluate(() => { localStorage.clear(); sessionStorage.clear(); }); await t.goto(B + '/');
  await t.fill('input[autocomplete=username]', 'provider@demo.example'); await t.fill('input[type=password]', 'x');
  await t.tap('text=Continue'); await t.fill('input[autocomplete=one-time-code]', '123456'); await t.tap('button:has-text("Sign in")');
  await t.waitForSelector('[data-testid=next-card]');
  const nextName = (await t.locator('[data-testid=next-card] h2 button').innerText()).trim();
  await t.tap('[data-testid=next-card] .nc-open');
  await t.waitForSelector('[data-testid=workspace]');
  ok((await t.locator('.crumb b').first().innerText()).trim() === nextName, `tap "Open visit" opens the patient on the card (${nextName})`);
  const turl = t.url();
  await t.tap('textarea'); await t.fill('textarea', 'Lids OU normal. Cornea OU clear. Lens OU clear. Macula OU flat. Assessment: primary open angle glaucoma OU, stable. Plan: continue latanoprost OU qHS. Return 3 months.');
  await t.tap('[data-testid=structure]'); await t.waitForSelector('[data-testid=review-title]', { timeout: 30000 });
  for (let i = 0; i < 10 && await t.locator('button:has-text("Confirm as dictated"), button:has-text("Seen, keep it")').count(); i++) { await t.locator('button:has-text("Confirm as dictated"), button:has-text("Seen, keep it")').first().tap().catch(() => {}); await t.waitForTimeout(300); }
  // the assessment box, focused and scrolled into view, is not under the floating sign bar
  await t.locator('#f-assessment_text').focus(); await t.waitForTimeout(300);
  const clash = await t.evaluate(() => { const a = document.querySelector('#f-assessment_text').getBoundingClientRect(), b = document.querySelector('[data-testid=actions]').getBoundingClientRect(); return a.bottom > b.top && a.top < b.bottom && a.right > b.left && a.left < b.right; });
  ok(!clash, 'focused assessment box is clear of the floating sign bar');
  await t.locator('.paper').first().tap({ position: { x: 4, y: 4 } }).catch(() => {});
  await noteSaved(t);
  await t.tap('[data-testid=review-sign]'); await t.waitForSelector('[data-testid=sign-dialog]');
  await t.tap('[data-testid=sign-dialog] button:has-text("Back to note")');
  ok(await t.locator('[data-testid=sign-dialog]').count() === 0 && t.url() === turl, 'tap "Back to note" closes the dialog, same patient');
  await t.tap('[data-testid=review-sign]'); await t.waitForSelector('[data-testid=confirm-sign]:not([disabled])'); await t.waitForTimeout(1000); await t.tap('[data-testid=confirm-sign]');
  await t.waitForSelector('[data-testid=signed-banner]');
  ok(t.url() === turl, 'tap Sign signs the visit on screen');
  await tctx.close();

  ok(errs.length === 0, 'no page errors ' + JSON.stringify(errs));
  await browser.close();
  console.log(fails ? `${fails} FAILED` : 'all passed');
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
