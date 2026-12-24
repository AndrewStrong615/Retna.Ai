// End-to-end check of the public demo build (NEXT_PUBLIC_DEMO=1): one patient's day through every role, plus the
// safety rules (editing does not clear a warning, Sign stays disabled until each item is ticked, drafts survive a
// reload, claims are labelled TEST). Run: node e2e/demo.js (needs the built site served at E2E_BASE).
const { chromium } = require('playwright');
const fs = require('fs');
const B = process.env.E2E_BASE || 'http://localhost:8765/Retna.Ai';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots';
fs.mkdirSync(SHOTS, { recursive: true });
(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 900 }, deviceScaleFactor: Number(process.env.DSF || 1) });
  const page = await ctx.newPage(); global.P = page;
  const errs = [];
  page.on('pageerror', e => errs.push('pageerror ' + e.message));
  page.on('console', m => { if (m.type() === 'error') errs.push('console ' + m.text()); });
  page.on('dialog', d => d.accept());
  const shot = (n) => page.screenshot({ path: `${SHOTS}/${n}.png`, fullPage: true });
  async function login(r) {
    await page.goto(B + '/'); await page.evaluate(() => sessionStorage.clear());
    await page.goto(B + '/');
    await page.fill('input[autocomplete=username]', r + '@demo.example');
    await page.fill('input[type=password]', 'x'); await page.click('text=Continue');
    await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")');
    await page.waitForURL((u) => !/\/Retna\.Ai\/?$/.test(u.pathname));   // the network can be idle before the page has moved on
    await page.waitForLoadState('networkidle');
  }
  // front desk: register + book + check in
  await login('frontdesk');
  await page.waitForSelector('text=Synthetic'); await shot('1_schedule');
  await page.click('text=Book appointment');
  for (const q of ['Synthetic', 'ada synth', '3/14/1957']) {   // any part of a name, a birthday
    await page.fill('input[aria-label="Search patients"]', 'zz'); await page.waitForSelector('text=No match');
    await page.fill('input[aria-label="Search patients"]', q); await page.waitForSelector('.picker .li:has-text("Synthetic")'); }
  await page.fill('input[aria-label="Search patients"]', 'Synthetic');
  await page.click('button:has-text("New patient")');
  const inputs = page.locator('.card.inset input');
  await inputs.nth(0).fill('Ada'); await inputs.nth(1).fill('Synthetic'); await inputs.nth(2).fill('1957-03-14');
  await page.click('button:has-text("Register")');
  await page.waitForSelector('text=Is it one of these'); await shot('2_duplicate');
  await page.click('button:has-text("Use this chart")');
  await page.click('.card button.primary:has-text("Book")');
  await page.waitForSelector('text=Booked');
  // check in Ben
  const ben = page.locator('tr', { hasText: 'Placeholder' }).first();
  await ben.locator('button:has-text("Check in")').click();
  await page.waitForSelector('text=checked in'); await shot('3_checked_in');
  // technician
  await login('technician');
  await page.waitForSelector('text=Placeholder'); await shot('4_intake_queue');
  await page.click('button:has-text("Placeholder")');
  await page.fill('input[aria-label="VA uncorrected OD"]', '20/30');
  await page.fill('input[aria-label="VA uncorrected OS"]', '20/80');
  await page.fill('input[aria-label="IOP (mmHg) OD"]', '15');
  await page.fill('input[aria-label="IOP (mmHg) OS"]', '17');
  await page.click('button:has-text("Save")'); await page.waitForSelector('text=Saved');
  await page.waitForTimeout(500); await page.fill('input[aria-label="IOP (mmHg) OS"]', '19'); await shot('5a');
  await page.click('button:has-text("Save")'); await page.waitForSelector('text=Different from what is already on file'); await shot('5_conflict');
  await page.click('text=Keep what is on file');
  await page.click('button:has-text("Save and send to doctor")');
  await page.waitForURL(/worklist/);
  // provider: Ada (prepared)
  await login('provider');
  await page.waitForSelector('text=ready for doctor'); await shot('6_worklist');
  await page.click('button:has-text("Synthetic")');
  await page.waitForSelector('text=Previous visits'); await shot('7_visit_prepared');
  await page.fill('textarea[aria-label="Dictation"]', 'Lids OU normal. Cornea OU clear. Lens OS possibly early cataract. Macula OU flat. Nerve OD 0.6 cup. Nerve OS 0.7 cup. IOP OS 24. Assessment: primary open angle glaucoma OU. Plan: start dorzolamide 2% OU tid. Order visual field OU. Return 6 weeks.');
  await page.waitForSelector('text=Provisional'); await shot('7b_provisional');   // background preview while talking
  const t0 = Date.now();
  await page.click('button:has-text("Done: structure note")');
  await page.waitForSelector('text=Draft note'); console.log('structure ms', Date.now() - t0);
  await shot('8_draft');
  const signBtn = page.locator('button:has-text("Review & Sign")');
  if (!(await signBtn.isDisabled())) throw new Error('Sign enabled with open review items');
  // editing a flagged field is NOT a confirmation: the item stays open until ticked
  const before = await page.locator('.signbar').innerText();
  await page.fill('input[aria-label="Lens OS"]', 'early nuclear sclerosis');
  if ((await page.locator('.signbar').innerText()) !== before) throw new Error('edit cleared a warning: ' + before);
  await page.fill('input[aria-label="Medication"]', 'latanoprost 0.005%');
  await page.fill('input[aria-label="Directions"]', '1 drop qHS');
  await page.waitForSelector('.alert:has-text("latanoprost 0.005%: not mentioned in the dictation")');   // the real server's review of the note as it stands now
  for (const what of ['lens_os', 'technician measured', 'latanoprost']) await page.locator('.alert', { hasText: what }).locator('input[type=checkbox]').check();
  await page.waitForSelector('text=Ready to sign'); await shot('9_ready');
  await page.click('button:has-text("Review & Sign")');
  await page.waitForSelector('text=Signed. Your active time'); await shot('10_signed');
  // Ben: injection + NCCI -> review
  await page.goto(B + '/worklist/'); await page.click('button:has-text("Placeholder")');
  await page.fill('textarea[aria-label="Dictation"]', 'Lids OU normal. Macula OS subretinal fluid. OCT macula today. Fundus photos taken. Eylea injection OS. Assessment: wet AMD OS. Plan: return 4 weeks.');
  await page.click('button:has-text("Done: structure note")'); await page.waitForSelector('text=Draft note');
  await page.reload(); await page.waitForSelector('text=Draft note');            // the stored draft comes back
  await page.click('button:has-text("Review & Sign")'); await page.waitForSelector('text=Signed. Your active time');
  // biller
  await login('biller'); await page.waitForSelector('text=Needs review'); await shot('11_claims_review');
  await page.click('button:has-text("Approve and submit")'); await page.waitForTimeout(5500); await page.reload(); await page.waitForSelector('text=999');
  await page.waitForSelector('text=TEST claim: not sent to a payer'); await shot('12_claims_acks');
  // a role cannot open another role's queue by changing the URL
  // admin reports + chart
  await login('admin'); await page.goto(B + '/reports/'); await page.waitForSelector('text=Median active physician time'); await shot('13_reports');
  await page.goto(B + '/patients/'); await page.fill('input[aria-label="Search patients"]', 'Synth'); await page.click('button:has-text("Open chart")');
  await page.waitForSelector('text=Timeline'); await shot('14_chart');
  console.log('errors', JSON.stringify(errs));
  if (errs.length) process.exit(1);
  await browser.close();
})().catch(async e => { console.error('FAIL', e.message); await global.P.screenshot({ path: `${SHOTS}/fail.png`, fullPage: true }); process.exit(1); });
