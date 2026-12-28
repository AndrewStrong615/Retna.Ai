// Real-stack check of "ask in your own words" (app/look_up.py), built with NEXT_PUBLIC_ASSISTANT=1:
//  1. a question typed into the box: the entries of this patient's record that hold its words, each with its day, a corrected note with its correction, and what was not searched;
//  2. a misheard word is read and said; what no entry holds is said of the words only; the box takes a question that has an answer of its own ("last pressure right eye") too;
//  3. the same question spoken in the middle of a dictation: answered, not in the dictated text; nothing is written or stored by asking.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=look_up_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const { assistant, assistantOpen, unfold } = require('./visit');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const CLIPS = { why: fs.readFileSync(`${__dirname}/speech/ask_why.ogg`).toString('base64') };
// The room: one microphone; `__say(name)` = the doctor speaks. Everything the PAGE plays is noted, and heard by the microphone as loud as `__echo` says.
const ROOM = (clips) => {
  window.__echo = 0; window.__played = [];
  let ctx, out, room;
  const open = () => { if (ctx) return; ctx = new AudioContext(); out = ctx.createMediaStreamDestination(); room = ctx.createGain(); room.connect(out);
    const n = ctx.createBufferSource(), b = ctx.createBuffer(1, ctx.sampleRate * 2, ctx.sampleRate), x = b.getChannelData(0); for (let i = 0; i < x.length; i++) x[i] = (Math.random() - 0.5) * 0.0012; n.buffer = b; n.loop = true; n.connect(out); play.call(n); };
  const play = AudioBufferSourceNode.prototype.start;
  AudioBufferSourceNode.prototype.start = function (when = 0, offset = 0, secs) {
    if (this.context !== ctx) {
      const wait = Math.max(0, when - this.context.currentTime); window.__played.push({ at: performance.now() + wait * 1000, secs });
      if (window.__echo && ctx) { const e = ctx.createBufferSource(), g = ctx.createGain(); g.gain.value = window.__echo; e.buffer = this.buffer; e.connect(g).connect(out); play.call(e, ctx.currentTime + wait + 0.06, offset, secs); }
    }
    return play.apply(this, arguments);
  };
  navigator.mediaDevices.getUserMedia = async () => { open(); return new MediaStream(out.stream.getAudioTracks().map((t) => t.clone())); };
  window.__say = async (name) => { open(); const s = ctx.createBufferSource(); s.buffer = await ctx.decodeAudioData(Uint8Array.from(atob(clips[name]), (c) => c.charCodeAt(0)).buffer); s.connect(room);
    const end = new Promise((done) => { s.onended = () => done(performance.now()); }); play.call(s); return end; };
};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `lu-${crypto.randomBytes(3).toString('hex')}-${seeded}`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
async function api(p, { method, body, token, raw } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body || raw ? 'POST' : 'GET'), headers: { 'content-type': raw ? 'image/png' : 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: raw ?? (body && JSON.stringify(body)) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded), r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example'), PROV = own('provider@demo.example'), ago = (n) => new Date(Date.now() - n * 864e5).toISOString().slice(0, 10);
  const P = (await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Wilma', last_name: 'Lookfor' + crypto.randomBytes(3).toString('hex'), dob: '1951-02-03' } })).patient_id;
  const visit = async (body, on) => { const e = (await api('/encounters', { token: prov, body: { patient_id: P, ...(on && { date_of_service: on }) } })).encounter_id; await api(`/encounters/${e}/findings`, { method: 'PUT', token: tech, body }); return e; };
  const signed = async (e, transcript, extra = {}) => { const n = await api(`/encounters/${e}/process`, { token: prov, body: { transcript } }); await api(`/encounters/${e}/sign`, { token: prov, body: { ...Object.fromEntries(['draft_version', 'findings', 'billing', 'medications', 'follow_up', 'orders'].map((k) => [k, n[k]])), ...extra } }); };
  const first = await visit({ iop_od: 24, iop_os: 23 }, ago(200)); await signed(first, 'Macula drusen both eyes. Assessment: cataract OU. Plan: observe. Return in 3 months.');
  const med = await api(`/patients/${P}/medications`, { token: tech, body: { name: 'timolol 0.5%', sig: '1 drop twice daily', eye: 'OU' } });
  await api(`/medications/${med.med_id}/stop`, { token: prov, body: { reason: 'burning' } });
  const second = await visit({ iop_od: 18, iop_os: 17 }, ago(60)); await signed(second, 'Macula flat both eyes. Assessment: cataract OU, timolol burned. Plan: stay off timolol. Return in 2 months.');
  await api(`/encounters/${second}/amend`, { token: prov, body: { text: 'Timolol burned in the LEFT eye only.' } });
  const E = await visit({ iop_od: 17, iop_os: 16 });
  const browser = await chromium.launch({ proxy: { server: 'http://127.0.0.1:9', bypass: 'localhost' }, args: ['--autoplay-policy=no-user-gesture-required'] });
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, permissions: ['microphone'], timezoneId: 'UTC' })).newPage(), errs = [], writes = [], urls = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
  page.on('request', (r) => { urls.push(r.url()); if (r.method() !== 'GET' && !/\/auth\//.test(r.url())) writes.push(new URL(r.url()).pathname); });
  const shot = async (name) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${name}.png` }); } };
  try {
    await page.addInitScript(ROOM, CLIPS);
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    await page.goto(`${WEB}/visit?id=${E}`); await page.getByTestId('dictation').waitFor(); check(!(await page.getByTestId('ask-box').count()), 'off until this device switches it on'); await assistant(page, 'screen');
    const found = page.getByTestId('found'), box = page.getByTestId('ask-box');
    const ask = async (q) => { await box.fill(q); await box.press('Enter'); await page.waitForFunction((q) => document.querySelector('[data-testid=found]')?.dataset.asked.includes(q), q); await unfold(page); return found.innerText(); }, lines = async () => (await page.getByTestId('answer').allInnerTexts()).join(' // ');

    let t = await ask('why did she stop timolol?'); await shot('look_up');
    check(/timolol 0\.5%, 1 drop twice daily/i.test(t) && /Stopped on .*: burning/.test(t), 'the line of the list with the day and the reason it was stopped');
    check(/stay off timolol\. Return in 2 months/i.test(t) && /Corrected .*: Timolol burned in the LEFT eye only/.test(t), 'the whole plan that names it, and its correction');
    check(/2 signed visits since .*Not searched: pictures, the text of letters, bills, today's note/s.test(t), 'and what was searched');
    t = await ask('is she on timelol'); check(/Read “timelol” as “timolol”/.test(t), 'a misspelled drug is read, and the page says so');
    t = await ask('is she on tim all all'); check(/may be a misheard drug/.test(t), 'a drug that was misheard: ' + t.split('\n')[1]); await page.getByTestId('meant').getByRole('button', { name: 'timolol' }).click(); await page.waitForFunction(() => /^is she on timolol/.test(document.querySelector('[data-testid=found]')?.dataset.asked) && document.querySelector('[data-testid=found-row]')); check(!(await page.getByTestId('meant').count()), 'and one press asks with its name');
    t = await ask('does she smoke'); check(/No entry holds “smoke”\./.test(await lines()) && /That says nothing about the patient/.test(t) && !(await page.getByTestId('found-row').count()) && /latanoprost|none on the list/.test(await page.getByTestId('at-hand').innerText()), 'what no entry holds is said of the words only');
    t = await ask('was the vision ever worse than 20/40'); check(/“worse than 20\/40” was not looked at/.test(t), 'a limit that is not compared is said, never left out in silence');
    const worked = page.getByTestId('worked'); t = await ask('was the pressure ever above 20'); check(/1 of 2 pressures of signed visits: 24 \(/.test(await worked.innerText()) && !/was not looked at/.test(t) && /Today, not counted: pressure 17/.test(await worked.innerText()), 'above a number: counted over the signed visits, today named beside it');
    t = await ask('what was the pressure when timolol was stopped?'); t = await worked.innerText(); await shot('worked_out'); check(/timolol 0\.5%: off the list/.test(t) && /Before: 18\* \(/.test(t) && /After: not measured at a signed visit/.test(t) && /Today, not counted: pressure 17/.test(t) && /corrected later/.test(t), 'the pressures before and after a drop came off the list, each with its day: ' + t.replace(/\n+/g, ' | ').slice(0, 300));
    // before a prescription: the same check as when it is prescribed, and what the chart says about earlier use (app/may_have.py)
    const may = page.getByTestId('may'); t = await ask('can she take Diamox?'); check(/No allergies recorded\. That is not the same as no known allergies/.test(await may.innerText()) && /No line of the medication list and no treatment on file holds it/.test(await may.innerText()), 'an empty allergy list is said before anything else: ' + (await may.innerText()).slice(0, 90));
    await api(`/patients/${P}/allergies`, { token: prov, body: { substance: 'sulfa', reaction: 'hives' } }); await api(`/patients/${P}/problems`, { token: prov, body: { description: 'Asthma' } });
    t = await ask('is Cosopt ok for her?'); t = await may.innerText(); await shot('may_have'); check(await page.getByTestId('may-stop').count() === 2 && /Warning: Cosopt: documented allergy to sulfa/.test(t) && /Asthma/.test(t) && /timolol 0\.5%.*Taken off: burning/s.test(t) && /compared allergies \(sulfa\) and problems \(Asthma/.test(t) === false && !/\b(safe|yes)\b/i.test(t), 'a drug of two parts: both warnings, and that one part was taken off for burning');
    t = await ask('can she take ketorolac in the left eye?'); t = await may.innerText(); check(/Asked for the left eye\. Earlier use is shown for both\./.test(t) && /The label check compared allergies \(sulfa\)/.test(t) && !(await page.getByTestId('may-stop').count()), 'no warning is said as what was compared: ' + t.replace(/\n+/g, ' | ').slice(0, 260));
    t = await ask('which pressure drops are left?'); check(await page.getByTestId('may-row').count() === 9 && /timolol, levobunolol, carteolol with Asthma/.test(await may.innerText()) && /it is no advice/.test(t), 'every kind of pressure drop, with what speaks against it'); await shot('may_kinds');
    await page.getByTestId('may-row').filter({ hasText: 'Beta blockers' }).getByRole('button', { name: 'Show these entries' }).click(); await page.waitForFunction(() => document.querySelectorAll('[data-testid=may-row]').length === 1); check(/Beta blockers/.test(await may.innerText()) && /stay off timolol/i.test(await found.innerText()), 'one press shows the notes that name one of them');
    t = await ask('which pressure drops are left?');
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `the kinds fit a screen ${w} wide`); await shot(`may_kinds_${w}`); } await page.setViewportSize({ width: 1440, height: 1000 });
    // everyday questions about a kind of entry (app/kinds.py)
    const kind = page.getByTestId('kind');
    t = await ask('which drops were stopped?'); check(/^Came off the medication list, with the reason written then/.test(await kind.innerText()) && /timolol 0\.5%.*burning/s.test(await kind.innerText()), 'what came off the list, with the reason: ' + (await kind.innerText()).replace(/\n+/g, ' | ').slice(0, 260)); await shot('kind_stopped');
    t = await ask('next appointment?'); check(/Return visit, not booked/.test(await kind.innerText()) && (await page.getByTestId('kind-none').innerText()) === 'No booking ahead.', 'what is ahead: ' + (await kind.innerText()).replace(/\n+/g, ' | ').slice(0, 260));
    t = await ask('can I dilate her?'); check(/does not say that dilating is safe/.test(t) && !/\byes\b/i.test(await kind.innerText()), 'before dilating drops: what is written, never "yes"');
    t = await ask('how long since the surgery?'); check(/^Operations, lasers and injections on file/.test(await kind.innerText()), 'operations with the days since: ' + (await kind.innerText()).replace(/\n+/g, ' | ').slice(0, 260));
    t = await ask('what did she complain about last time?'); check(/^Why they came.*No reason is written down at a visit, and no phone call\./s.test(await kind.innerText()), 'why they came, on a chart without a reason: ' + (await kind.innerText()).replace(/\n+/g, ' | ').slice(0, 260)); await shot('kind_reasons');
    for (const q of ['when was the last refill?', 'what did we bill last time?', 'did the letter go out?']) { t = await ask(q); check(/^(?:Refills and prescriptions|Codes of the signed|Letters to other)/.test(await kind.innerText()), `${q} ${(await kind.innerText()).replace(/\n+/g, ' | ').slice(0, 200)}`); }
    t = await ask('did we do what I planned?'); check(/^The plan of .*Whether a line of the plan was done is not worked out here/s.test(await kind.innerText()), 'the last plan and what came since: ' + (await kind.innerText()).replace(/\n+/g, ' | ').slice(0, 300)); await shot('kind_planned');
    for (const [q, want] of [['is she phakic?', /lens/i], ['how is her optic nerve?', /optic nerve/i], ['is she compliant?', /What was not told to the clinic is not in this record/], ['was the biopsy done?', /no entry (?:here )?speaks of a biopsy/i]]) { t = await ask(q); check(want.test(await kind.innerText()), `${q} ${(await kind.innerText()).replace(/\n+/g, ' | ').slice(0, 240)}`); }
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `it fits a screen ${w} wide`); } await page.setViewportSize({ width: 1440, height: 1000 });
    // small questions about the person (app/who.py)
    t = await ask('who saw her last?'); check(/^Last signed visit: .*ago\), Demo Provider/.test(await page.getByTestId('who-asked').innerText()) && await page.getByTestId('who-row').count() === 8 && !/Searched:|Please ask with a word/.test(t), 'who saw the patient last: ' + (await page.getByTestId('who').innerText()).replace(/\n+/g, ' | ')); await shot('who');
    // the whole record on one page, and what still stands open (app/story.py)
    await assistantOpen(page); await page.getByTestId('story-open-button').click(); const story = page.getByTestId('story'); await story.waitFor(); t = await story.innerText(); await shot('story');
    check(/2 signed visits here/.test(t) && /sulfa \(hives\)/.test(t) && /timolol 0\.5%.*Came off: burning/s.test(await page.getByTestId('story-OD').innerText()) && /Pressure: 24 \(.*18\* \(/.test(await page.getByTestId('story-OD').innerText()) && /Asthma/.test(await page.getByTestId('story-rest').innerText()) && /corrected later/.test(t), 'one press: each eye, what was done and why it was stopped: ' + t.replace(/\n+/g, ' | ').slice(0, 500));
    check(!/Searched:|Please ask with a word/.test(await found.innerText()) && /^Allergies: sulfa \(hives\)\. \/\/ Problems: .*was corrected on .*Timolol burned in the LEFT eye only.*Today, not signed yet: right eye pressure 17; left eye pressure 16\./s.test(await lines()) && (await lines()).split(' // ').length <= 8, 'and it begins with a few lines, a corrected note with its correction: ' + await lines());
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `the story fits a screen ${w} wide`); await shot(`story_${w}`); } await page.setViewportSize({ width: 1440, height: 1000 });
    await assistantOpen(page); await page.getByTestId('still-open-button').click(); await page.waitForFunction(() => /what is still open/.test(document.querySelector('[data-testid=found]')?.dataset.asked) && document.querySelector('[data-testid=story-open]')); await unfold(page); t = await story.innerText(); await shot('still_open'); check(/Return visit, not booked: due /.test(t) && !/Pressure:/.test(t), 'what is still open, alone: ' + t.replace(/\n+/g, ' | ').slice(0, 300));
    // what has a day since the last visit, since a treatment, in a stretch of time (app/since.py)
    const since = page.getByTestId('since'); await assistantOpen(page); await page.getByTestId('since-button').click(); await since.waitFor(); t = await since.innerText(); await shot('since');
    check(/^Since the last signed visit here, /.test(t) && /Pressure: 18\* at that visit, 24 the time before/.test(await page.getByTestId('since-OD').innerText()) && /Today, not signed yet: pressure 17/.test(await page.getByTestId('since-OD').innerText()) && /New allergy on the list: sulfa \(hives\)/.test(t) && /New on the problem list: Asthma/.test(t) && /corrected/.test(t) && !/\b(better|worse|improved|no change)\b/i.test(t), 'one press: what changed since the last visit, each with its day: ' + t.replace(/\n+/g, ' | ').slice(0, 700));
    check(!/Searched:|Please ask with a word|Only since/.test(await found.innerText()) && /since the last signed visit here/.test(await page.getByTestId('answer').first().innerText()), 'the answer line says since when');
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `what changed fits a screen ${w} wide`); await shot(`since_${w}`); } await page.setViewportSize({ width: 1440, height: 1000 });
    await ask('What changed since we started timolol?'); t = await since.innerText(); check(/^Since timolol 0\.5%.*on the list since /.test(t) && await page.locator('[data-testid=since-rows] li').count() > 3, 'since a drop was put on the list: ' + t.split('\n')[0]);
    t = await ask('What happened in the last two years?'); check(/What the signed notes of that time say/i.test(t) && await page.getByTestId('found-visit').count() === 2 && /Corrected/.test(t) && !/^On the chart$/im.test(t), 'a stretch of time: its entries, and below them the notes in their own words: ' + t.replace(/\n+/g, ' | ').slice(0, 1500));
    t = await ask('What happened in 2009?'); check(/No entry of these lists has a day in that time/.test(t), 'a time with nothing in it says so');
    t = await ask('Summarize the last three visits'); await shot('last_visits'); check(/The last 2 signed visits of 2, newest first\. There are no more\. Without the boxes of the exam\./.test(t) && await page.getByTestId('found-visit').count() === 2 && /Assessment/.test(t) && /Corrected/.test(t) && !/Searched:/.test(t), 'the last visits as they were written, with what was corrected');
    t = await ask('Everything about the right eye'); check(/The left eye is not shown/.test(t) && !(await page.getByTestId('story-OS').count()), 'one eye alone, and the page says so'); await page.getByTestId('story-only').getByRole('button').click(); await page.getByTestId('story-OS').waitFor(); check(true, 'one press shows both');
    t = await ask('pressure 6 months ago'); check(/Only from .* to /.test(t) && /24/.test(t) && !/\b18\b/.test(t), 'a stretch of time, with its days');
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `fits a screen ${w} wide`); await shot(`look_up_${w}`); }
    await page.setViewportSize({ width: 1440, height: 1000 }); await page.keyboard.press('Escape'); check(!(await found.count()), 'Escape closes it');
    // the answer first: one line that counts or quotes, and the entries it rests on behind one press (app/short_answer.py)
    const put = async (q) => { await box.fill(q); await box.press('Enter'); await page.waitForFunction((q) => document.querySelector('[data-testid=found]')?.dataset.asked.includes(q), q); return lines(); }, more = page.getByTestId('found-more');
    t = await put('why did she stop timolol?'); await shot('answer_first'); check(/^Timolol 0\.5%, both eyes, stopped .*: “burning”\./.test(t), 'why a drop was stopped, in one line: ' + t);
    check(await more.getAttribute('open') === null && !(await page.getByTestId('found-row').first().isVisible()) && /^Show where this stands/.test(await more.innerText()), 'the entries stand folded below it'); await more.locator('summary').first().click(); check(await page.getByTestId('found-row').first().isVisible() && /Stopped on/.test(await found.innerText()), 'and one press shows them');
    t = await put('was the pressure ever above 20'); check(/^(?:Both|Right|Left).*1 of 2/.test(t) && await more.getAttribute('open') === null, 'the next question is folded again: ' + t);
    t = await put('why is the pressure up today?'); check(/^Today, not signed yet: right eye 17; left eye 16\..*24, 18.*Timolol burned in the LEFT eye only/s.test(t), 'numbers of a corrected note stand with their correction, and the numbers of today are named: ' + t);
    t = await put('what did the macula look like last time?'); check(/^Macula, .*“flat”.*was corrected on/s.test(t), 'the box of the last exam, quoted'); t = await put('macula over time'); check(await page.getByTestId('over-boxes').count() === 1 && /flat/.test(await page.getByTestId('over-boxes').innerText()) && /corrected/i.test(await page.getByTestId('over-boxes').innerText()) && await more.getAttribute('open') === null, 'one box of the exam over the visits: ' + t + ' | ' + (await found.innerText()).replace(/\n+/g, ' | ').slice(0, 300)); await shot('answer_boxes');
    t = await put('is the eyelid swelling normal?'); check(!/normal/i.test(t), 'a question nobody here can answer gets no line of its own: ' + t);
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `the answer fits a screen ${w} wide`); await shot(`answer_first_${w}`); } await page.setViewportSize({ width: 1440, height: 1000 });
    { const other = async (r) => { const a = await r.fetch(), d = await a.json(); if (d.context) d.context.mixed_up = true; await r.fulfill({ response: a, json: d }); }, chart = (u) => /\/encounters\/[0-9a-f-]{36}$/.test(u.pathname), again = async () => { await page.waitForTimeout(5100); await page.evaluate(() => window.dispatchEvent(new Event('focus'))); await page.waitForTimeout(1200); };
      await page.keyboard.press('Escape'); await page.route(chart, other); await again(); t = await put('why did she stop timolol?'); check(!/burning/.test(t) && !(await more.count()) && await page.getByTestId('found-row').first().isVisible(), 'a chart two people may share gets no line on top, only its entries: ' + t); await page.keyboard.press('Escape'); await page.unroute(chart, other); await again(); }
    await box.fill('last pressure right eye'); await box.press('Enter'); await page.waitForFunction(() => /Right eye: 17 today, 18 on/.test(document.querySelector('[data-testid=answer]')?.textContent)); check(true, 'a question with an answer of its own is answered in the box, too');
    check(await box.inputValue() === '' && await page.locator('#tx').inputValue() === '', 'the box is empty again, and nothing of it is in the dictation');
    // no answer from the server: said, and asked again by a press
    await page.route('**/look-up', (r) => r.abort()); await box.fill('any allergies to penicillin'); await box.press('Enter'); await page.waitForFunction(() => /not|again|try/i.test(document.querySelector('[data-testid=answer]')?.textContent) && !/Looking/.test(document.querySelector('[data-testid=answer]')?.textContent), null, { timeout: 40000 });
    console.log('    without an answer: ' + (await page.getByTestId('answer').first().innerText())); check(!(await found.count()) || !/No entry/.test(await found.innerText()), 'no answer is never "no entry"'); await page.unroute('**/look-up');

    // one eye over the years, drawn from the same record (app/over_time.py)
    await page.route('**/over-time', (r) => r.abort()); await box.fill('pressure history'); await box.press('Enter'); await page.waitForFunction(() => /Could not be loaded/.test(document.querySelector('[data-testid=answer]')?.textContent), null, { timeout: 60000 }); check(!(await page.getByTestId('over-time').count()), 'no answer draws nothing, and says so'); await page.unroute('**/over-time');
    await page.keyboard.press('Escape'); await assistantOpen(page); await page.getByTestId('over-open').click(); const over = page.getByTestId('over-time'); await over.waitFor(); await shot('over_time'); t = await page.getByTestId('over-OD').innerText();
    check(await page.getByTestId('over-OD').locator('.pt').count() === 3 && (await page.getByTestId('over-OD').getByRole('img').getAttribute('aria-label')).includes('24 (') && /17 \(today\)/.test(await page.getByTestId('over-OD').getByRole('img').getAttribute('aria-label')), 'all pressures of the right eye, today with them');
    check(/timolol 0\.5% .* to .*burning/.test(t) && /24/.test(t) && (await page.getByTestId('over-row').allInnerTexts()).some((x) => /Off the list: timolol 0\.5% \(burning\)/.test(x)) && /18\*/.test(t) && /corrected later/.test(t), 'the drop with its days and the reason, and a corrected note marked');
    // turned to the patient: the whole screen, their own numbers, and nothing of the page behind it
    const faces = async (w, h) => { await page.setViewportSize({ width: w, height: h }); await page.waitForTimeout(200);
      check(await page.evaluate(() => { const d = document.querySelector('[data-testid=for-patient]'); for (let x = 3; x < innerWidth; x += 40) for (let y = 3; y < innerHeight; y += 40) if (!d.contains(document.elementFromPoint(x, y))) return false; return getComputedStyle(d).backgroundColor === 'rgb(255, 255, 255)' && d.scrollWidth <= d.clientWidth; }), `nothing of the page is seen or can be pressed behind it (${w} wide)`); await shot(`for_patient_${w}`); };
    await page.getByTestId('show-patient').click(); const facing = page.getByTestId('for-patient'); await facing.waitFor(); t = await facing.innerText(); console.log('    for the patient: ' + t.replace(/\n+/g, ' | '));
    check(/Right eye\s+Eye pressure: 17\s+today/.test(t) && await page.getByTestId('pt-OD').locator('.pt').count() === 3 && !/timolol|burning|glaucoma|Examplewood/i.test(t), 'the patient reads the own numbers, no drug and no name');
    for (const [w, h] of [[1440, 900], [834, 1112], [390, 844]]) await faces(w, h); await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByTestId('pt-vision').click(); check(/Vision, with/.test(await facing.innerText()), 'and the vision'); await page.keyboard.press('Escape'); check(!(await facing.count()) && await over.count() === 1, 'Escape goes back to the doctor\'s page, with the record still open');
    await box.fill('show the patient the pressure, left eye'); await box.press('Enter'); await facing.waitFor(); check(await page.getByTestId('pt-OS').count() === 1 && !(await page.getByTestId('pt-OD').count()), 'asked for in one go, one eye'); await page.getByTestId('pt-back').click();
    // what the doctor chose on their own page is what the patient sees; a double tap on "Back to the chart" presses nothing behind it
    await box.fill('pressure history'); await box.press('Enter'); await over.waitFor(); await page.getByTestId('over-vision').click(); await page.getByTestId('show-patient').click(); check(/Vision, with/.test(await facing.innerText()), 'the vision the doctor was looking at');
    { const b = await page.getByTestId('pt-back').boundingBox(); await page.evaluate(() => { window.__hits = 0; document.addEventListener('click', (e) => { if (!e.target.closest('[data-testid=for-patient]') && !e.target.classList.contains('shield')) window.__hits++; }, true); }); await page.mouse.dblclick(b.x + b.width / 2, b.y + b.height / 2); check(!(await facing.count()) && await page.evaluate(() => window.__hits) === 0, 'the second tap of a double tap presses nothing on the doctor\'s page'); await page.waitForTimeout(700); check(!(await page.locator('.shield').count()), 'and then the page works again'); }
    // the chart turns out to be doubtful while the patient looks: an empty page, never the doctor's
    await page.getByTestId('show-patient').click(); const mixed = async (r) => { const a = await r.fetch(), d = await a.json(); if (d.context) d.context.mixed_up = true; await r.fulfill({ response: a, json: d }); }, chart = (u) => /\/encounters\/[0-9a-f-]{36}$/.test(u.pathname);
    await page.route(chart, mixed); await page.waitForTimeout(5100); await page.evaluate(() => window.dispatchEvent(new Event('focus'))); await page.getByTestId('pt-blank').waitFor(); await shot('for_patient_blank'); await page.getByTestId('pt-back').click(); check(!(await page.getByTestId('show-patient').count()), 'a doubtful chart cannot be turned to the patient');
    await box.fill('show the patient'); await box.press('Enter'); await page.getByText('Not shown to the patient.').waitFor(); check(!(await facing.count()), 'and asking says why'); await page.unroute(chart, mixed); await page.waitForTimeout(5100); await page.evaluate(() => window.dispatchEvent(new Event('focus'))); await page.getByTestId('show-patient').waitFor();
    await box.fill('pressure history'); await box.press('Enter'); await over.waitFor();
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `the drawing fits a screen ${w} wide`); await shot(`over_time_${w}`); }
    await page.setViewportSize({ width: 1440, height: 1000 }); await box.fill('vision history left eye'); await box.press('Enter'); await page.getByTestId('over-OS').waitFor(); check(!(await page.getByTestId('over-OD').count()) && /Vision/.test(await page.getByTestId('over-OS').innerText()), 'one eye when one was asked for'); await page.keyboard.press('Escape');

    // spoken, in the middle of a dictation
    const mic = page.getByTestId('dict-toggle'); await mic.click(); await page.waitForFunction(() => document.querySelector('[data-testid=dictation]').dataset.phase === 'recording', null, { timeout: 90000 }); await page.waitForTimeout(1200);
    await page.evaluate(() => window.__say('why')); await page.waitForFunction(() => /Stopped on/.test(document.querySelector('[data-testid=found]')?.textContent) || document.querySelector('[data-testid=meant] button'), null, { timeout: 40000 }).catch(() => {});
    if (await page.getByTestId('meant').count()) { console.log('    misheard: ' + (await page.getByTestId('meant').innerText())); await page.getByTestId('meant').getByRole('button', { name: 'timolol' }).click(); }
    await page.waitForFunction(() => /Stopped on/.test(document.querySelector('[data-testid=found]')?.textContent), null, { timeout: 40000 }).catch(async () => { throw new Error('FAILED: the spoken question. Text: ' + await page.locator('#tx').inputValue() + ' | ' + (await page.getByTestId('assistant').innerText().catch(() => ''))); });
    console.log('    heard: ' + (await found.innerText()).split('\n')[0]); await mic.click(); await page.waitForFunction(() => !/recording|finalizing|loading/.test(document.querySelector('[data-testid=dictation]').dataset.phase), null, { timeout: 60000 }); await page.waitForTimeout(500);
    check(!(await page.getByTestId('not-understood').count()), 'a question that was answered is not called "not answered"');
    check(!/chart|timolol|stop/i.test(await page.locator('#tx').inputValue()), 'the spoken question is answered and not in the text: ' + await page.locator('#tx').inputValue());
    check(!writes.some((x) => !/look-up$|listen$|said-meds$|\/whose$|spoken-words|links$|telemetry|scan|check-meds|medication-list|assistant-kept|\/draft/.test(x)), 'asking wrote nothing: ' + [...new Set(writes)].join(', '));
    check(!urls.some((u) => /timolol|smoke|penicillin/i.test(u)), 'and no question stands in an address');
    check(!errs.length, 'no page errors ' + errs.join('; ')); console.log('ALL PASSED');
  } catch (e) { await shot('look_up_failed'); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e.message); process.exit(1); });
