// The visit assistant in the PUBLIC DEMO (built with NEXT_PUBLIC_ASSISTANT=1), as a visitor meets it: on Nora's visit, whose chart was made for it (lib/demo.ts, seedNora).
//  1. what is new since the last visit stands there before a word is said; 2. a question that is pressed is answered on the screen and by the recorded voice, without a microphone;
//  3. the ready dictation: every difference from the chart is one line, and a line goes away once the text says what the chart says; 4. the same question spoken; 5. the note is made and
//  what is still open stands in the signing window; 6. Omar's injection check; scans that the demo does not have are said to be missing; 7. "Off" keeps it silent, also after a reload;
//  8. a browser that opened the demo today before Nora existed gets her, and keeps what it made. What the lines must say is held against the server in backend/tests/test_demo_assistant.py.
// Run: node e2e/demo_assistant.js (site served at E2E_BASE, default :8765/Retna.Ai)
const { chromium } = require('playwright');
const { assistant, assistantOpen, micOff, menuItems, inMenu, unfold } = require('./visit');
const fs = require('fs');
const B = process.env.E2E_BASE || 'http://localhost:8765/Retna.Ai', SHOTS = process.env.E2E_SHOTS || '/tmp/shots';
fs.mkdirSync(SHOTS, { recursive: true });
const ok = (c, m) => { if (!c) throw new Error('FAILED: ' + m); console.log('ok  ' + m); };
const ROOM = (clip) => {      // a microphone that hears a recording when `__say()` is called, and a note of everything the page plays
  window.__played = []; let ctx, out; const play = AudioBufferSourceNode.prototype.start;
  AudioBufferSourceNode.prototype.start = function (when, offset, secs) { if (this.context !== ctx) window.__played.push(secs); return play.apply(this, arguments); };
  const open = () => { if (ctx) return; ctx = new AudioContext(); out = ctx.createMediaStreamDestination();
    const n = ctx.createBufferSource(), b = ctx.createBuffer(1, ctx.sampleRate * 2, ctx.sampleRate), x = b.getChannelData(0); for (let i = 0; i < x.length; i++) x[i] = (Math.random() - 0.5) * 0.0012; n.buffer = b; n.loop = true; const g = ctx.createGain(); window.__room = g.gain; n.connect(g); g.connect(out); play.call(n); };   // a quiet room; __room.value = 0: noise suppression leaves nothing of it
  navigator.mediaDevices.getUserMedia = async () => { open(); return new MediaStream(out.stream.getAudioTracks().map((t) => t.clone())); };
  window.__say = async (secs) => { open(); const s = ctx.createBufferSource(); s.buffer = await ctx.decodeAudioData(Uint8Array.from(atob(clip), (c) => c.charCodeAt(0)).buffer); s.connect(out); s.onended = () => { window.__said = performance.now(); }; play.call(s, 0, 0, secs ?? 60); };
};
(async () => {
  const browser = await chromium.launch({ args: ['--autoplay-policy=user-gesture-required'] }), errs = [];
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 1000 }, permissions: ['microphone'], deviceScaleFactor: Number(process.env.DSF || 1) });
  await ctx.addInitScript(ROOM, fs.readFileSync(__dirname + '/speech/ask_pressure.ogg').toString('base64'));
  const page = await ctx.newPage(); page.setDefaultTimeout(30000);
  page.on('pageerror', (e) => errs.push(e.message)); page.on('response', (r) => { if (r.status() >= 400) errs.push(`${r.status()} ${r.url()}`); }); page.on('dialog', (d) => d.accept());
  const box = page.locator('#tx'), answers = () => page.getByTestId('answer').allInnerTexts(), facts = () => page.getByTestId('fact').allInnerTexts(), played = () => page.evaluate(() => window.__played.length);
  const signIn = async (p) => { await p.goto(B + '/'); await p.fill('input[autocomplete=username]', 'provider@demo.example'); await p.fill('input[type=password]', 'x'); await p.click('button:has-text("Continue")');
    await p.fill('input[autocomplete=one-time-code]', '123456'); await p.click('button:has-text("Sign in")'); await p.waitForURL(/worklist/); };
  const open = async (name) => { await page.goto(B + '/worklist/'); await page.locator(`button:has-text("${name}")`).first().click(); await page.waitForURL(/\/visit\//); await box.waitFor(); };
  const examples = async (p) => { await assistantOpen(p); if (!await p.getByTestId('ask-by-press').isVisible()) await p.locator('.askdrop summary:has-text("More examples")').click(); };
  const press = async (q) => { await examples(page); await page.getByTestId('ask-by-press').getByRole('button', { name: q, exact: true }).click(); };
  const answered = (rx) => page.waitForFunction((s) => new RegExp(s, 'i').test([...document.querySelectorAll('[data-testid=answer]')].map((x) => x.innerText).join(' ')), rx.source);
  try {
    await signIn(page);

    // a browser that opened the demo today, before this patient existed
    await page.evaluate(() => { const k = Object.keys(localStorage).find((x) => x.startsWith('aetheris-demo-v')), d = JSON.parse(localStorage[k]); for (const t in d) if (Array.isArray(d[t])) d[t] = d[t].filter((x) => x.patient_id !== 'p10');
      d.patients.find((x) => x.patient_id === 'p0').phone = '214-555-9999'; localStorage[k] = JSON.stringify(d); window.__visits = d.encounters.length; });
    const visits = await page.evaluate(() => window.__visits);
    ok(/Nora Examplewood/.test(await page.locator('[data-testid=assistant-hint]').innerText()), 'the day says where to try it');
    await open('Examplewood');
    ok(await page.evaluate((n) => { const d = JSON.parse(localStorage[Object.keys(localStorage).find((x) => x.startsWith('aetheris-demo-v'))]); return d.encounters.length === n + 4 && d.patients.find((x) => x.patient_id === 'p0').phone === '214-555-9999' && d.meta.days.length === 1; }, visits),
      'a demo that was opened before gets the new patient once, and keeps what was made in it');

    ok(await page.getByTestId('assistant').getAttribute('data-mode') === 'off' && !await page.getByTestId('ask-box').count(), 'it waits behind one button'); await page.screenshot({ path: SHOTS + '/demo_assistant_0.png' }); ok(await page.locator('main button:has-text("Start")').count() === 1, 'one button to start'); await page.getByTestId('assistant-on').click(); await page.getByTestId('ask-box').waitFor(); await page.locator('.rec-state', { hasText: 'Recording' }).waitFor({ timeout: 90000 });
    await page.keyboard.type('kla'); ok(await page.getByTestId('ask-box').inputValue() === 'kla', 'who just types, asks: no letter is a shortcut'); await page.getByTestId('ask-box').fill(''); await page.keyboard.press('Escape');
    ok(/^Stop/.test(await page.getByTestId('dict-toggle').innerText()), 'the same press opened the one microphone: what is said is written, what is asked is answered'); await page.screenshot({ path: SHOTS + '/demo_assistant_live.png' }); await micOff(page);
    ok(!await page.getByTestId('ask-drop').count(), 'turned on, it covers nothing'); const size = page.viewportSize();
    { const n = await page.locator('main button:visible').count(); ok(n <= 5, `and the page stays quiet: ${n} buttons`); await page.getByTestId('ask-box').click(); ok(await page.getByTestId('since-button').isVisible() && await page.getByTestId('still-open-button').isVisible(), 'the questions to press come with a press on the line'); await page.keyboard.press('Escape'); ok(!await page.getByTestId('ask-drop').count() && !await page.getByTestId('since-button').count(), 'and go with Escape'); }
    { // the press that takes the cursor out of the dictated words must hit what it was meant for: the box may not shrink under it
      const menu = page.locator('[data-menu]'), at = () => page.evaluate(() => document.activeElement.dataset.testid);
      await page.click('#tx'); await page.getByTestId('visit-menu').click(); ok(await menu.count() === 1, 'a press from the dictation box lands where it was meant'); await page.keyboard.press('Escape');
      const dots = page.getByTestId('assistant-menu'); await dots.focus(); for (let i = 0; i < 3; i++) await page.keyboard.down('Enter'); await page.keyboard.up('Enter');
      ok(await menu.count() === 1 && await page.getByTestId('assistant').getAttribute('data-mode') === 'aloud', 'Enter held a little too long opens the menu and changes nothing in it');
      ok(await page.getByRole('img', { name: /the patient hears them/ }).isVisible(), 'the line shows that answers are read aloud'); await page.keyboard.press('Escape');
      await page.getByTestId('ask-box').click(); await page.getByTestId('still-open-button').click(); await page.getByTestId('record-sheet').waitFor(); ok(await at() === 'ask-box', 'after a question that was pressed the cursor is in the box: the next letter is no shortcut'); await page.keyboard.press('Escape'); await page.keyboard.press('Escape');
      await page.setViewportSize({ width: 683, height: 384 }); await page.getByTestId('ask-box').fill('her last'); await page.keyboard.press('Escape'); await page.evaluate(() => scrollTo(0, 700)); await inMenu(page, 'assistant-menu', 'ask-voice'); await page.waitForFunction(() => document.querySelector('[data-testid=assistant]').dataset.asking === 'hearing', null, { timeout: 60000 }); await page.evaluate(() => scrollTo(0, 700)); await page.waitForTimeout(200);
      const seen = (s) => page.locator(s).evaluate((e) => { const r = e.getBoundingClientRect(); return r.top >= 0 && e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); });
      ok(await seen('.hearnow') && await seen('[data-testid=ask-never]'), 'an open microphone is said in the line, with the way to close it, at 200% zoom too'); await page.getByTestId('ask-never').click(); await page.getByTestId('ask-box').fill(''); await page.keyboard.press('Escape'); await page.setViewportSize(size); await page.evaluate(() => scrollTo(0, 0)); }
    const recap = page.getByTestId('recap'); await recap.waitFor({ timeout: 60000 });
    const lines = await recap.innerText();
    ok(/Pressure 28, was 16 .*prednisolone acetate 1% \(steroid\) added/.test(lines) && /Appointment missed/.test(lines) && /hydroxychloroquine 200 mg on the medication list at least since/.test(lines), 'what is new since her last visit stands there before a word is said');
    ok(await page.getByTestId('assistant').getAttribute('data-mode') === 'aloud' && (await menuItems(page, 'assistant-menu')).some((x) => x.id === 'assistant-sound' && x.on === 'true'), 'one press turned it on, and answers are read aloud');
    await page.screenshot({ path: SHOTS + '/demo_assistant_1.png' });

    await press('Last pressure, right eye?'); await answered(/\b16\b/);
    await page.waitForFunction(() => window.__played.length > 0, null, { timeout: 15000 });
    ok(await played() > 0, 'a question that is pressed is answered aloud, without a microphone: ' + (await answers()).join(' '));
    ok(await box.inputValue() === '' && !await page.getByTestId('not-asked').count(), 'it leaves nothing in the dictation');
    let n = await played(); await press('Allergies?'); await answered(/penicillin/);
    ok(await played() > n, 'allergies stand on the screen: ' + (await answers()).join(' '));
    await page.getByTestId('ask-box').fill('Why was timolol stopped?'); await page.keyboard.press('Enter'); await page.getByTestId('found-more').waitFor();      // in own words: her record is searched in this browser
    ok(/^Timolol 0\.5%.* stopped .*“burning/.test((await answers()).join(' // ')), 'the answer first, in one line: ' + (await answers()).join(' // ')); await unfold(page); await page.getByTestId('found-row').first().waitFor();
    ok(/timolol 0.5%.*Stopped on .*burning/s.test(await page.getByTestId('found').innerText()), 'a question in own words shows the entry of the list'); await page.keyboard.press('Escape'); await page.getByTestId('found').waitFor({ state: 'detached' });
    await page.getByTestId('ask-box').fill('What was the pressure when timolol was stopped?'); await page.keyboard.press('Enter'); await page.getByTestId('worked').waitFor({ state: 'attached' }); await unfold(page); ok(/timolol 0.5%: off the list.*That day: 17.*After: 16/s.test(await page.getByTestId('worked').innerText()), 'worked out of her own numbers'); await page.keyboard.press('Escape'); await page.getByTestId('found').waitFor({ state: 'detached' });
    await page.getByTestId('ask-box').fill('pressure history'); await page.keyboard.press('Enter'); await page.getByTestId('over-drop').first().waitFor(); ok(/prednisolone acetate 1% \(steroid\).*then 28/s.test(await page.getByTestId('over-OD').innerText()), 'her pressures over the years, with the drops beside them'); await page.keyboard.press('Escape');
    await press('Show the patient the pressure'); await page.getByTestId('for-patient').waitFor(); { const t = await page.getByTestId('for-patient').innerText(); ok(/Right eye.*Eye pressure: \d+ .*Left eye/s.test(t) && !/Examplewood|timolol|DEMO/i.test(t), 'turned to the patient: ' + t.replace(/\n+/g, ' | ').slice(0, 260)); }
    if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/demo_patient.png` }); await page.getByTestId('pt-back').click(); await page.getByTestId('record-close').click();
    await press('Can she take Diamox?'); await page.getByTestId('may-row').waitFor({ timeout: 30000 }); { const t = await page.getByTestId('may').innerText(); ok(/^Diamox \(acetazolamide\)/m.test(t) && /penicillin/.test(t) && !/\b(yes|safe)\b/i.test(t), 'before a prescription: what was compared, and no "yes": ' + t.replace(/\n+/g, ' | ').slice(0, 260)); }
    if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/demo_may.png` }); await page.getByTestId('record-close').click();
    await page.getByTestId('ask-box').fill('Who saw her last?'); await page.keyboard.press('Enter'); await page.getByTestId('who').waitFor(); { const t = await page.getByTestId('who').innerText(); ok(/^Last signed visit: .* ago\), Dr\. Demo Provider/.test(t) && /Age: \d+ years/.test(t), 'who the patient is, the asked line first: ' + t.replace(/\n+/g, ' | ').slice(0, 260)); } await page.getByTestId('record-close').click();
    for (const [q, want] of [['When is her next appointment?', /No booking ahead.*Missed appointment/s], ['What drops has she failed?', /Came off the medication list.*timolol 0\.5%.*burning/s], ['Can I dilate her?', /no narrow angle on the problem list.*does not say that dilating is safe/s], ['Did she call?', /No phone call is written down/], ['How long since the surgery?', /Artificial lens after cataract surgery/], ['What did she complain about last time?', /Reason of today's visit.*Reason for the visit/s], ['Did we do what I planned?', /The plan of .*continue latanoprost.*Whether a line of the plan was done is not worked out here/s], ['Is she phakic?', /artificial lens/i], ['How is her optic nerve?', /Optic nerve, right eye/], ['Is she compliant?', /Missed appointment.*What was not told to the clinic is not in this record/s], ['Was the biopsy done?', /no entry (?:here )?speaks of a biopsy/i], ['Did the letter go out?', /no letter is on the front desk's list/]]) {      // everyday questions, about a kind of entry
      await page.getByTestId('ask-box').fill(q); await page.keyboard.press('Enter'); await page.getByTestId('kind').waitFor({ state: 'attached' }); await unfold(page); const t = await page.getByTestId('kind').innerText(); ok(want.test(t), `${q} ${t.replace(/\n+/g, ' | ').slice(0, 260)}`); await page.getByTestId('record-close').click(); }
    for (const [q, want] of [['Which patients are on Plaquenil?', /^\d+ patients? of yours/], ['Who is above their target pressure?', /^0 patients of yours/], ['Which patients live in Dallas?', /no list of the clinic/]]) {      // over all patients of the demo, counted by the server's own code: only the count, and never this patient's record
      await page.getByTestId('ask-box').fill(q); await page.keyboard.press('Enter'); const s = page.getByTestId('clinic-sheet'); await s.waitFor(); await page.waitForFunction(() => !/Loading…/.test(document.querySelector('[data-testid=clinic-sheet]').innerText)); const t = (await answers()).join(' ');
      ok(want.test(t) && !await s.getByTestId('clinic-row').count() && !await page.getByTestId('record-sheet').count(), `${q} ${t}`); if (/Plaquenil/.test(q)) { await s.getByTestId('clinic-names').click(); ok(/Examplewood/.test(await s.innerText()) && /hydroxychloroquine/i.test(await s.innerText()), 'one press: who, and the line of the list'); await page.screenshot({ path: SHOTS + '/demo_all.png' }); } await page.getByTestId('clinic-close').click(); }
    await page.getByTestId('ask-box').fill('Does she smoke?'); await page.keyboard.press('Enter'); await page.getByTestId('at-hand').waitFor(); ok(/penicillin/.test(await page.getByTestId('at-hand').innerText()) && /says nothing about the patient/.test(await page.getByTestId('found-missing').innerText()), 'words that stand nowhere: said so, with the lists of the chart'); await page.getByTestId('record-close').click();
    await page.getByTestId('ask-box').fill('Remind me to give her samples before she goes'); await page.keyboard.press('Enter'); await page.getByTestId('reminder').waitFor(); ok(/give her samples before she goes/.test(await page.getByTestId('reminder').innerText()), 'a reminder in her doctor\'s words'); await page.keyboard.press('Escape'); await page.getByTestId('reminder-done').click(); ok(!(await page.getByTestId('reminder').count()), 'done: gone'); await assistantOpen(page);
    { const drop = page.getByTestId('ask-drop'), put = async (q) => { await page.getByTestId('ask-box').fill(q); await page.keyboard.press('Enter'); };      // typed or asked by a press, without "chart" in front
      await put('Is there an APD in the right eye?'); await page.getByTestId('kind-today').waitFor(); await put('And the left eye?'); await page.locator('[data-testid=found][data-asked="Is there an APD in the left eye?"] [data-testid=kind-today]').waitFor().catch(() => {}); ok(/Is there an APD in the left eye\?/.test(await drop.innerText()), 'the same question for the other eye');
      await put('How is her macula today?'); await page.locator('[data-testid=kind-today]:has-text("vitreous")').waitFor(); ok(/Today, not signed yet: nothing is written for the vitreous, macula, vessels or periphery/.test(await drop.innerText()), 'the back of the eye, today named apart'); await page.getByTestId('record-close').click(); }
    await page.getByTestId('ask-box').fill('Why is she here?'); await page.keyboard.press('Enter'); await page.getByTestId('answer').first().waitFor(); { const t = (await page.getByTestId('answer').allInnerTexts()).join(' | '); ok(/Reason for this visit: .*Pressure: right eye 28/.test(t), 'why is she here: ' + t); }
    await assistantOpen(page); await page.getByTestId('story-open-button').click(); await page.getByTestId('story').waitFor(); { const t = await page.getByTestId('story').innerText(); ok(/timolol 0\.5%.*Came off: burning/s.test(t) && /penicillin/.test(t) && /hydroxychloroquine/.test(t) && /missed/.test(t), 'her whole record on one page: ' + t.replace(/\n+/g, ' | ').slice(0, 400)); }
    if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/demo_story.png` }); await page.getByTestId('record-close').click();
    await assistantOpen(page); await page.getByTestId('still-open-button').click(); await page.getByTestId('story-open').waitFor(); ok(!await page.getByTestId('story-OD').count(), 'what is still open: ' + (await page.getByTestId('story-open').innerText()).replace(/\n+/g, ' | ').slice(0, 200)); await page.getByTestId('record-close').click();
    await assistantOpen(page); await page.getByTestId('since-button').click(); await page.getByTestId('since').waitFor(); { const t = await page.getByTestId('since').innerText(); ok(/^Since the last signed visit here, /.test(t) && /prednisolone/.test(t) && /Missed appointment/.test(t), 'what changed since the last visit: ' + t.replace(/\n+/g, ' | ').slice(0, 500)); }
    if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/demo_since.png` }); await page.getByTestId('record-close').click();
    await press('Why was timolol stopped?'); await page.waitForFunction(() => /Stopped on .*: /.test(document.querySelector('[data-testid=record-sheet]')?.textContent ?? '')); ok(true, 'why a drop was stopped, by a press'); await page.getByTestId('record-close').click();
    await press('Last visit?'); await page.getByTestId('record-sheet').waitFor(); ok(/continue latanoprost/.test(await page.getByTestId('record-sheet').innerText()), 'the last visit opens'); await page.getByTestId('record-close').click();

    {   // the assistant goes with the doctor: the same box on her chart, and a reminder that is there again
      const visit = page.url(); await page.getByTestId('ask-box').fill('Remind me to call her daughter'); await page.keyboard.press('Enter'); await page.getByTestId('reminder').waitFor(); await page.keyboard.press('Escape'); await page.waitForTimeout(1500);
      const chart = page; await chart.goto(`${B}/patient/?id=${await page.evaluate(() => { const d = JSON.parse(Object.keys(localStorage).map((k) => localStorage.getItem(k)).find((v) => v.includes('"patients"'))); return d.patients.find((p) => p.last_name === 'Examplewood').patient_id; })}`);
      await chart.getByTestId('ask-chart-box').fill('Why was timolol stopped?'); await chart.getByTestId('ask-chart-box').press('Enter'); await chart.getByTestId('found').waitFor(); await unfold(chart); await chart.getByTestId('found-row').first().waitFor(); ok(/Stopped on .*burning/s.test(await chart.getByTestId('found').innerText()), 'the same question on her chart');
      await page.goto(visit); await page.getByTestId('reminder').waitFor(); ok(/call her daughter/.test(await page.getByTestId('reminder').innerText()), 'the reminder is there again after the visit was left'); await page.getByTestId('reminder-done').click();
    }
    await page.getByTestId('ready-dictations').click(); await page.locator('[role=menuitem]:has-text("For the assistant")').click();
    await page.waitForFunction(() => document.querySelectorAll('[data-testid=fact]').length >= 3, null, { timeout: 60000 });
    const said = (await facts()).join('\n');
    ok(/Left eye, lens.*implant/s.test(said) && /Allergies.*penicillin/s.test(said) && /timolol 0.5%.*burning/s.test(said), 'the ready dictation: every difference from the chart is one line');
    await page.screenshot({ path: SHOTS + '/demo_assistant_2.png' });
    await box.fill((await box.inputValue()).replace('No known allergies.', 'Allergic to penicillin.'));
    await page.waitForFunction(() => ![...document.querySelectorAll('[data-testid=fact]')].some((x) => /Allergies/.test(x.innerText)), null, { timeout: 30000 });
    ok((await facts()).length === 2, 'a line goes away once the text says what the chart says');

    // dictated right after a pressed question was answered aloud, in a room without a sound: words, and no "words missing" (the answer had ended before the microphone opened)
    { const text = await box.inputValue(); n = await played(); await press('Allergies?'); await page.waitForFunction((k) => window.__played.length > k, n, { timeout: 15000 }); await page.waitForTimeout(3000);
      await page.evaluate(() => { document.querySelector('[data-testid=dict-toggle]').click(); setTimeout(() => { window.__room.value = 0; window.__say(1.55); }, 60); });      // "Lens clear both eyes." and not the question behind it
      await page.waitForFunction((t) => document.querySelector('#tx').value.length > t.length, text, { timeout: 90000 }); const got = (await box.inputValue()).slice(text.length);
      ok(/lens clear both eyes/i.test(got), 'what is dictated right after an answer stands there in words:' + got);
      await page.getByTestId('dict-toggle').click(); await page.waitForFunction(() => !/recording|finalizing|loading/.test(document.querySelector('[data-testid=dictation]').dataset.phase), null, { timeout: 60000 }); await page.waitForTimeout(500);
      await page.evaluate(() => { window.__room.value = 1; }); await box.fill(text); }

    // spoken: the real speech model (half a second after every Stop: Start pressed sooner is taken for a double click)
    // An answer that comes more than six seconds after the question is not said aloud (useDictation.ts): on a slow machine it is asked again, and the silence must have had that reason.
    // Some machines at GitHub are always too slow (7.2 s five times in a row). From the third time on the page's clock runs at half speed, so that the voice itself is tried there as well.
    const text = await box.inputValue();
    for (let turn = 1; ; turn++) {
    if (turn === 3) await page.evaluate(() => { const real = Date.now.bind(Date), from = real(); window.__clock = Date.now; Date.now = () => from + (real() - from) / 2; });
    n = await played(); const before = (await answers()).join(' ');
    await page.getByTestId('dict-toggle').click(); await page.locator('.rec-state', { hasText: 'Recording' }).waitFor({ timeout: 60000 });
    await page.waitForTimeout(1000); await page.evaluate(() => { window.__said = undefined; void window.__say(); }); await page.waitForFunction((b) => { const t = [...document.querySelectorAll('[data-testid=answer]')].map((x) => x.innerText).join(' '); return t !== b && /\b1[56]\b/.test(t); }, before, { timeout: 90000 }); const late = await page.evaluate(() => performance.now() - (window.__said ?? performance.now()));
    // On a slow machine the speech model is not always sure when it heard a word; then a mark with its sound stands beside the words (lib/speech/hear.ts). None of them is missing.
    await page.waitForFunction((t) => document.querySelector('#tx').value.startsWith(t) && /lens clear both eyes/i.test(document.querySelector('#tx').value.slice(t.length).replace(/ ?\[words missing [\d:]+\]/g, '')), text, { timeout: 60000 });   // the recording says a finding first, then the question
    const added = (await box.inputValue()).slice(text.length); if (!/^\s*lens clear both eyes\.?\s*$/i.test(added)) console.log('    heard besides: ' + added);
    ok(!/chart|pressure/i.test(added), 'the same question spoken: answered, and only the finding before it is in the text: ' + (await answers()).join(' ')); for (let k = 0; k < 50 && await played() <= n; k++) await page.waitForTimeout(100);      // the voice begins a moment after the words
    if (await played() > n) break;
    ok(late > 4500 && turn < 5, `silent, because the answer came late, ${(late / 1000).toFixed(1)} s after the recording`);
    await page.getByTestId('dict-toggle').click(); await page.waitForFunction(() => !/recording|finalizing|loading/.test(document.querySelector('[data-testid=dictation]').dataset.phase), null, { timeout: 60000 }); await page.waitForTimeout(500); await box.fill(text); await press('Allergies?'); await answered(/penicillin/);
    }
    ok(await played() > n, 'and aloud'); await page.evaluate(() => { if (window.__clock) Date.now = window.__clock; });
    await page.getByTestId('dict-toggle').click(); await page.waitForFunction(() => !/recording|finalizing|loading/.test(document.querySelector('[data-testid=dictation]').dataset.phase), null, { timeout: 60000 }); await page.waitForTimeout(500);

    // the click of the microphone can come out as "You can see the video." (known, CLAUDE.md). A sentence nobody understands beside "start timolol" keeps the line about timolol away on purpose, so it is taken out here as a physician would
    await box.fill(text + ' Lens clear both eyes.');
    await page.locator('button:has-text("Make the note"), button:has-text("Structure")').first().click();
    await page.locator('[data-testid=fact], [data-testid=leaving]').first().waitFor({ timeout: 60000 });
    await page.waitForFunction(() => /Return visit/.test([...document.querySelectorAll('[data-testid=leaving]')].map((x) => x.innerText).join(' ')), null, { timeout: 60000 });
    ok(true, 'once there is a note, what is still open is said: no return visit');
    ok(/timolol 0.5%.*burning/s.test((await facts()).join(' ')), 'and the drug that burned is still named while the plan says to start it');
    await page.screenshot({ path: SHOTS + '/demo_assistant_3.png', fullPage: true });

    // the page takes the cursor to a question or a field: a record in front of it makes room, so that nothing is changed unseen
    for (const [w, h] of [[1440, 900], [834, 1112]]) {
      await page.setViewportSize({ width: w, height: h }); await page.getByTestId('ask-box').fill('pressure history'); await page.getByTestId('ask-box').press('Enter'); await page.getByTestId('over-drop').first().waitFor();
      await page.locator('button:has-text("Go to first")').click(); await page.waitForTimeout(900);
      ok(await page.evaluate(() => { const t = document.activeElement, r = t.getBoundingClientRect(), at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return t !== document.body && (t.contains(at) || at.contains(t)); }), `${w} wide: "Go to first" goes to something that can be seen`);
    }
    const seen = (sel) => page.evaluate((sel) => { const e = document.querySelector(sel), r = e.getBoundingClientRect(), at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !!at && (e.contains(at) || at.contains(e)) && r.top >= 0 && r.bottom <= innerHeight; }, sel);
    for (const [w, h] of [[1440, 1000], [1024, 768], [834, 1112], [390, 844]]) {      // an open answer: what differs from the chart can still be read
      await page.setViewportSize({ width: w, height: h }); await page.evaluate(() => scrollTo(0, 0)); await page.getByTestId('ask-box').fill('last pressure'); await page.getByTestId('ask-box').press('Enter'); await page.getByTestId('ask-drop').waitFor(); await page.waitForTimeout(200);
      ok(await seen('[data-testid=fact] b') && await seen('[data-testid=fact-seen]') && await seen('[data-testid=dict-toggle]'), `${w} wide, beside an answer: the difference from the chart, its button and the microphone are in sight`); await page.keyboard.press('Escape'); await page.keyboard.press('Escape');
    }
    // an answer comes down over a field somebody is typing in: the first letter puts it away
    await page.setViewportSize({ width: 1440, height: 1000 }); { const f = page.locator('.paper textarea:not([disabled]), .paper input:not([disabled])').first(); await page.getByTestId('ask-box').fill('pressure history'); await page.evaluate(() => scrollTo(0, 0)); await f.focus(); await page.evaluate(() => document.querySelector('.askbar').requestSubmit()); await page.getByTestId('over-drop').first().waitFor(); const v = await f.inputValue(); await page.keyboard.type('x');
      ok(await f.evaluate((e) => { const r = e.getBoundingClientRect(), at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return e === at || e.contains(at); }), 'the field under an answer is in sight as soon as something is typed'); await f.fill(v); await page.keyboard.press('Escape'); }
    // one button: a double click is one press, and it is always in sight
    { const mic = page.getByTestId('dict-toggle'), rec = () => page.evaluate(() => /recording|loading/.test(document.querySelector('[data-testid=dictation]').dataset.phase)); await mic.dblclick(); await page.waitForTimeout(700); ok(await rec(), 'a double click starts it once');
      for (const [w, h] of [[1440, 1000], [1280, 480], [834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); await page.evaluate(() => scrollTo(0, document.body.scrollHeight)); await page.waitForTimeout(300); ok(await seen('[data-testid=dict-toggle]') && /^Stop/.test(await mic.innerText()) && await page.locator('[data-testid=dock-mic]').count() === 0, `${w} x ${h}, scrolled down: Stop is in sight, and it is the only microphone`); }
      await page.setViewportSize({ width: 1440, height: 1000 }); await micOff(page); await page.waitForTimeout(500); }
    await page.getByTestId('assistant-menu').click(); await page.getByTestId('assistant-off').dblclick(); await page.waitForTimeout(700); ok(await page.getByTestId('assistant').getAttribute('data-mode') === 'off' && !/^Stop/.test(await page.getByTestId('dict-toggle').innerText()) && await page.evaluate(() => document.activeElement?.dataset.testid === 'assistant-on'), 'a double click on Turn off turns it off, starts nothing, and the cursor stands on the way back');
    await page.setViewportSize({ width: 1440, height: 1000 });
    await assistant(page, 'off'); await page.getByTestId('asked-before').locator('summary').click(); ok(await page.getByTestId('not-asked').count() > 0, 'turned off: words that were taken for a question can still be put back');
    await assistant(page, 'aloud');

    await open('Testwell'); await assistantOpen(page); await page.getByTestId('injection-check').click();
    const sheet = await page.getByTestId('record-sheet').innerText();
    ok(/povidone-iodine/.test(sheet) && /faricimab/.test(sheet) && /Right eye/.test(sheet), 'Omar: the injection check');
    await page.getByTestId('record-close').click();
    await press('Last injection?'); await answered(/faricimab|Vabysmo/);
    await assistant(page, 'off'); ok(!await page.getByTestId('ask-by-press').count(), 'Off takes everything away');
    await page.reload(); await box.waitFor(); await page.waitForTimeout(800);
    ok(await page.getByTestId('assistant').getAttribute('data-mode') === 'off' && !await page.getByTestId('recap').count(), 'and it stays off on this device');

    // the voice on a slow line, in a browser without the page's own helper (it would fetch the file past this script): the answer does not wait for it, and it is never said into a dictation
    const slow = await (await browser.newContext({ permissions: ['microphone'], serviceWorkers: 'block' })).newPage(); slow.setDefaultTimeout(60000); await slow.addInitScript(ROOM, fs.readFileSync(__dirname + '/speech/ask_pressure.ogg').toString('base64'));
    let asked = 0; await slow.route('**/voice.mp3', async (r) => { asked++; await new Promise((f) => setTimeout(f, 3000)); await r.continue(); });
    await signIn(slow); await slow.locator('button:has-text("Examplewood")').first().click(); await slow.locator('#tx').waitFor(); await slow.getByTestId('assistant-on').click(); await micOff(slow);
    const ask = async () => { await examples(slow); await slow.getByTestId('ask-by-press').locator('button:has-text("Last pressure")').click(); }, spoken = () => slow.evaluate(() => window.__played.length), t0 = Date.now();
    await ask(); await slow.getByTestId('answer').first().waitFor(); ok(Date.now() - t0 < 2000 && asked === 1 && !await spoken(), 'a slow line: the answer stands there before its voice is loaded');
    await slow.waitForFunction(() => window.__played.length > 0); ok(true, 'and is said when the voice comes');
    await slow.reload(); await slow.locator('#tx').waitFor(); await ask(); await slow.getByTestId('answer').first().waitFor(); await slow.getByTestId('dict-toggle').click(); await slow.waitForTimeout(5000);
    ok(asked === 2 && !await spoken(), 'somebody began to dictate meanwhile: it is not said into that');
    ok(!errs.length, 'no script errors ' + errs.join(' | '));
  } catch (e) { await page.screenshot({ path: SHOTS + '/demo_assistant_failed.png', fullPage: true }).catch(() => {}); console.log((await page.locator('main').innerText().catch(() => '')).slice(0, 2500)); console.log('dictated: ' + await box.inputValue({ timeout: 2000 }).catch(() => '')); throw e; }
  finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
