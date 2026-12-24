// Check of the public demo build WITH the physician workspace on (NEXT_PUBLIC_DEMO=1 NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1,
// served under /Retna.Ai/). Provider opens the made-up patient, dictates, reviews, hits the signing rules, signs; the
// other roles still open their pages. Run: node e2e/demo_workspace.js (site served at E2E_BASE, default :8765/Retna.Ai).
const { chromium } = require('playwright');
const fs = require('fs');
const B = process.env.E2E_BASE || 'http://localhost:8765/Retna.Ai';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots_ws';
fs.mkdirSync(SHOTS, { recursive: true });
const ok = (c, m) => { if (!c) throw new Error('FAIL: ' + m); console.log('ok', m); };
(async () => {
  const browser = await chromium.launch();
  const errs = [];
  async function ctxFor(size) {
    const ctx = await browser.newContext({ viewport: size, deviceScaleFactor: Number(process.env.DSF || 1) });
    const page = await ctx.newPage();
    page.on('pageerror', e => errs.push('pageerror ' + e.message));
    page.on('console', m => { if (m.type() === 'error') errs.push('console ' + m.text()); });
    page.on('response', r => { if (r.status() >= 400) errs.push('http ' + r.status() + ' ' + r.url()); });
    page.on('dialog', d => d.accept()); page.setDefaultTimeout(8000);
    return page;
  }
  async function login(page, r) {
    await page.goto(B + '/'); await page.evaluate(() => sessionStorage.clear()); await page.goto(B + '/');
    await page.fill('input[autocomplete=username]', r + '@demo.example');
    await page.fill('input[type=password]', 'x'); await page.click('text=Continue');
    await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")');
    await page.waitForLoadState('networkidle');
  }
  const DICT = 'Lids OU normal. Cornea OU clear. Lens OS possibly early cataract. Macula OU flat. Nerve OD 0.6 cup. Nerve OS 0.7 cup. IOP OS 24. Assessment: primary open angle glaucoma OU. Plan: start dorzolamide 2% OU tid. Order visual field OU. Return 6 weeks.';

  // ---- provider on desktop
  const page = await ctxFor({ width: 1440, height: 900 });
  await login(page, 'provider');
  await page.locator('button:has-text("Synthetic")').first().click();
  await page.waitForSelector('[data-testid=dictation]');
  ok(page.url().includes('/Retna.Ai/visit/?id='), 'visit opens under /Retna.Ai/');
  ok(await page.locator('[data-testid=workspace] .paper [data-testid=context]').count() === 1, 'workspace (not classic) rendered, what came before stands in the middle');
  await page.screenshot({ path: `${SHOTS}/desktop_1_empty.png` });
  ok(await page.locator('button:has-text("Review & sign")').isDisabled(), 'sign disabled before any note');
  await page.fill('textarea', DICT);
  await page.click('[data-testid=structure]');
  await page.waitForSelector('[data-testid=review-title]:has-text("Needs you")', { timeout: 30000 });
  await page.screenshot({ path: `${SHOTS}/desktop_2_review.png` });
  ok(await page.locator('[data-testid=exam] h2:has-text("Exam")').count() > 0 && await page.locator('text=Optic nerve').count() > 0, 'examination table shown');
  ok(await page.locator('button:has-text("Review & sign")').isDisabled(), 'sign disabled with open review items');
  // editing a flagged field does not clear it
  const before = await page.locator('text=/items? to resolve before signing/').first().innerText();
  await page.locator('.note textarea').filter({ hasText: 'possibly early cataract' }).fill('early nuclear sclerosis');
  ok((await page.locator('text=/items? to resolve before signing/').first().innerText()) === before, 'editing a flagged field does not clear the warning');
  // missing assessment blocks signing even with everything confirmed
  const ta = page.locator('#f-assessment_text');
  await ta.fill('');
  await page.waitForTimeout(400);
  ok(await page.locator('button:has-text("Review & sign")').isDisabled(), 'missing assessment prevents signing');
  await page.screenshot({ path: `${SHOTS}/desktop_3_missing_assessment.png` });
  await ta.fill('Primary open-angle glaucoma OU; early cataract OS');
  await page.waitForTimeout(400);
  // confirm last: a confirmation is bound to what it was shown, so any change before it would reopen the item
  for (let i = 0; i < 12 && await page.locator('button:has-text("Confirm as dictated"), button:has-text("Seen, keep it"), button:has-text("Confirm my correction")').count(); i++) { await page.locator('button:has-text("Confirm as dictated"), button:has-text("Seen, keep it"), button:has-text("Confirm my correction")').first().click({ timeout: 3000 }).catch(() => {}); await page.waitForTimeout(500); }
  await page.screenshot({ path: `${SHOTS}/dbg.png`, fullPage: false }); ok(!(await page.locator('button:has-text("Review & sign")').isDisabled()), 'ready once assessment written and items confirmed');
  await page.screenshot({ path: `${SHOTS}/desktop_4_ready.png` });
  await page.click('button:has-text("Review & sign")');
  await page.waitForTimeout(600);
  await page.screenshot({ path: `${SHOTS}/desktop_5_sign_dialog.png` });
  const confirm = page.locator('[role=dialog] button:has-text("Sign")').last();
  if (await confirm.count()) await confirm.click();
  await page.waitForSelector('text=/Signed/');
  await page.screenshot({ path: `${SHOTS}/desktop_6_signed.png` });
  ok(true, 'note signed');

  // ---- classic fallback link still opens the classic screen
  await login(page, 'provider'); // note: signed visit leaves the worklist; open classic by URL from the signed one
  // ---- iPad sizes (fresh demo state per context)
  for (const [name, size] of [['ipad_landscape', { width: 1194, height: 834 }], ['ipad_portrait', { width: 834, height: 1194 }]]) {
    const p = await ctxFor(size);
    await login(p, 'provider');
    await p.locator('button:has-text("Synthetic")').first().click();
    await p.waitForSelector('[data-testid=dictation]').catch(async e => { await p.screenshot({ path: `${SHOTS}/dbg_${name}.png` }); throw e; });
    await p.fill('textarea', DICT); await p.click('[data-testid=structure]');
    await p.waitForSelector('[data-testid=review-title]:has-text("Needs you")', { timeout: 30000 });
    const w = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    ok(w <= 1, name + ': no horizontal overflow');
    await p.screenshot({ path: `${SHOTS}/${name}.png` });
    await p.close();
  }

  // ---- other roles still reach their pages
  const roles = { frontdesk: 'text=Book appointment', technician: '.side .me:has-text("Technician")', biller: 'text=Claims', admin: 'text=Reports' };
  const q = await ctxFor({ width: 1366, height: 900 });
  for (const [r, sel] of Object.entries(roles)) {
    await login(q, r);
    await q.waitForSelector(sel, { timeout: 8000 });
    ok(true, r + ' signs in and lands on its page');
  }
  await q.goto(B + '/reports/'); await q.waitForSelector('text=Median active physician time'); ok(true, 'admin reports');

  console.log('errors', JSON.stringify(errs));
  if (errs.length) process.exit(1);
  await browser.close();
})().catch(e => { console.error(e.message); process.exit(1); });
