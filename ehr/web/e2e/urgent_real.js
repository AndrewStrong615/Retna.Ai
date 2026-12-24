// Urgent measurements on the REAL stack (audit C11.2; server rule in backend/app/urgent.py). A pressure of 58 used to stand at place 11 of 15:
//  U1  the technician hears of it when the box is left, before anything is saved; a normal pressure says nothing
//  U2  "Save and send" stays once if the news was not on the screen long enough to be read, then goes
//  U3  the doctor's list: the patient stands first, also while the technician still has them, with the reason; N opens them
//  U4  on another visit the sidebar card (wide) or the bar above the page (iPad upright) says so
//  U5  the visit marks the number; "Noted" puts the patient back in line, the reason stays; another urgent value is news again
//  U6  another doctor's urgent patient stands on top with that doctor's name but is not this doctor's "next"
//  U8  a visit that is already open hears of it by itself, and never keeps an old number
//  U9  the words the patient came with (audit C16.2): booked and checked in by the desk, "sudden loss of vision" and a doctor's "come today" stand first for the technician and the doctor until the
//      doctor has begun; "red eye" keeps its place, in colour
//  U7  before dilating drops: narrow angles and an allergy to the drops are said, the button still works
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { pressSign, visitScreen } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS;
const PASSWORD = 'demo-password-1234';
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const secrets = {};
function person(role, name) {   // a fresh account of the demo clinic with a known second factor
  const email = `ur-${crypto.randomBytes(3).toString('hex')}@demo.example`;
  secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
    SELECT clinic_id, ${lit(email)}, ${lit(name)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`]);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text();
  if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
const login = async (email) => {
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
};

(async () => {
  const browser = await chromium.launch(), errs = [];
  async function open(email, viewport = { width: 1440, height: 900 }) {
    const page = await (await browser.newContext({ viewport, deviceScaleFactor: SHOTS ? 2 : 1 })).newPage(); page.setDefaultTimeout(15000);
    page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
    await page.click('button:has-text("Sign in")');
    await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    return page;
  }
  const shot = async (page, name) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };
  const doc = person('provider', 'Dr. Lena Hart'), doc2 = person('provider', 'Dr. Omar Kim'), tec = person('technician', 'Tess Technician'), desk = person('frontdesk', 'Fred Desk');
  const T = { doc: await login(doc), doc2: await login(doc2), tec: await login(tec), desk: await login(desk) };
  const tag = crypto.randomBytes(3).toString('hex');
  async function visit(last, reason, who = 'doc', values, send = true) {
    const p = await api('/patients?confirm_new=true', { token: T.desk, body: { first_name: 'Test', last_name: last + tag, dob: '1958-04-04' } });
    const e = (await api('/encounters', { token: T[who], body: { patient_id: p.patient_id, chief_complaint: reason } })).encounter_id;
    if (values) await api(`/encounters/${e}/findings`, { method: 'PUT', token: T.tec, body: values });
    if (values && send) await api(`/encounters/${e}/intake-done`, { method: 'POST', token: T.tec });
    return { p: p.patient_id, e };
  }
  const usual = { va_sc_od: '20/25', va_sc_os: '20/25', iop_od: 15, iop_os: 16 };
  const first = await visit('Early', 'Diabetic eye exam', 'doc', usual);
  await visit('Later', 'Cataract check', 'doc', usual);
  const paula = await visit('Urgent', 'Headache, blurry since last night');

  // U1, U2: the technician
  const t = await open(tec);
  await t.goto(WEB + '/intake?id=' + paula.e);
  const box = (name) => t.getByLabel(name, { exact: true });
  await box('IOP (mmHg) OS').fill('16'); await box('VA uncorrected OS').fill('20/25');
  await t.waitForTimeout(600);
  check(await t.locator('[data-testid=urgent]').count() === 0, 'U1: ordinary numbers say nothing');
  await box('IOP (mmHg) OD').fill('58'); await box('VA uncorrected OD').focus();
  await t.waitForSelector('[data-testid=urgent]');
  check(/Urgent: pressure 58 right eye/.test(await t.locator('[data-testid=urgent]').innerText()), 'U1: the technician hears of 58 when the box is left');
  check((await api('/encounters/' + paula.e, { token: T.tec })).findings === null, 'U1: nothing was saved by asking');
  check(/pressure 58 right eye/.test(await t.locator('[data-testid=before-drops]').innerText()), 'U1: and to ask before dilating drops');
  await shot(t, '1_technician');
  await box('IOP (mmHg) OD').fill('18');
  check(await t.locator('[data-testid=urgent], [data-testid=before-drops]').count() === 0, 'U1: another number typed: nothing is said about the old one any more');
  await box('VA uncorrected OD').focus(); await box('IOP (mmHg) OS').fill('16 ta'); await box('IOP (mmHg) OD').fill('85'); await box('VA uncorrected OD').focus();
  await t.waitForSelector('[data-testid=urgent]:has-text("pressure 85 right eye")');
  check(true, 'U1: a box that cannot be read does not silence the others, and 85 counts');
  await t.setViewportSize({ width: 390, height: 844 }); await t.evaluate(() => scrollTo(0, 0)); await t.waitForTimeout(300);
  const low = await t.locator('[data-testid=urgent]').boundingBox(), bar = await t.locator('.side').boundingBox();
  check(low.y > 0 && low.y + low.height <= bar.y, 'U1: on a phone it stands above the menu bar, without scrolling ' + JSON.stringify([low, bar]));
  await shot(t, '1b_phone');
  const hidden = [];
  for (let i = 0; i < 9; i++) {   // on with Tab: the box being typed in is never under the red line
    await t.keyboard.press('Tab'); await t.waitForTimeout(80);
    const over = await t.evaluate(() => { const a = document.activeElement, r = a.getBoundingClientRect(), x = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return a.tagName === 'INPUT' && x?.closest('[data-testid=urgent]') ? a.getAttribute('aria-label') : null; });
    if (over) hidden.push(over);
  }
  check(!hidden.length, 'U1: and never covers the box that is typed in next ' + JSON.stringify(hidden));
  await t.setViewportSize({ width: 1440, height: 900 });
  await box('IOP (mmHg) OS').fill('16');
  // a slow answer about the right eye counts although the left one is being typed already
  await box('IOP (mmHg) OD').fill('18'); await box('VA uncorrected OD').focus(); await t.waitForTimeout(500);
  await t.route('**/urgent-check', async (r) => { await new Promise((ok) => setTimeout(ok, 700)); await r.continue(); });
  await box('IOP (mmHg) OD').fill('57'); await box('IOP (mmHg) OS').click(); await box('IOP (mmHg) OS').fill('17');
  await t.waitForSelector('[data-testid=urgent]:has-text("pressure 57 right eye")');
  check(true, 'U1: a late answer still counts for the number that was not touched since');
  await t.unroute('**/urgent-check');
  // the line must not push a button away between press and release
  await box('IOP (mmHg) OD').fill('18'); await box('VA uncorrected OD').focus(); await t.waitForTimeout(500);
  await box('IOP (mmHg) OD').fill('58');
  const drop = await t.locator('button:has-text("Dilating drops given now")').boundingBox();
  await t.mouse.move(drop.x + 20, drop.y + drop.height / 2); await t.mouse.down(); await t.waitForTimeout(250); await t.mouse.up();
  await t.waitForSelector('button:has-text("Not given")');
  await t.waitForSelector('[data-testid=before-drops]:has-text("Drops were given. Tell the doctor")');
  check(true, 'U1: a press on "Dilating drops given now" right after 58 is not lost');
  await t.click('button:has-text("Not given")');
  await box('IOP (mmHg) OD').fill('18'); await box('IOP (mmHg) OS').fill('16'); await box('VA uncorrected OD').focus(); await t.waitForTimeout(500);
  await box('VA uncorrected OD').fill('HM'); await box('IOP (mmHg) OD').fill('58');
  await t.click('button:has-text("Save and send to doctor")');   // straight from the box
  await t.waitForSelector('.msg.bad:has-text("not sent yet")');
  check(/pressure 58 right eye/.test(await t.locator('.msg.bad').innerText()) && !(await api('/encounters/' + paula.e, { token: T.tec })).intake_done_at, 'U2: saved, but the page stays until the technician has read it');

  // U3: the doctor's list, while the technician still has the patient
  const d = await open(doc);
  if (!d.url().includes('/worklist')) await d.goto(WEB + '/worklist');
  await d.waitForSelector('[data-testid=nc-urgent]');
  const rows = d.locator('[data-testid=wl-row]');
  check((await rows.first().innerText()).includes('Urgent' + tag) && /pressure 58 right eye/.test(await rows.first().innerText()), 'U3: first on the list, with the reason');
  check(/still with the technician/i.test(await d.locator('[data-testid=next-card]').innerText()), 'U3: the card says who has the patient');
  await d.waitForSelector('[data-testid=next-card] .nc-facts[data-encounter]');
  await shot(d, '2_worklist');
  await t.waitForTimeout(1600);
  await t.click('button:has-text("Save and send to doctor")'); await t.waitForURL(/worklist/);
  check(!!(await api('/encounters/' + paula.e, { token: T.tec })).intake_done_at, 'U2: the second press sends');

  // U4: from another visit
  await d.goto(WEB + '/visit?id=' + first.e); const screen = await visitScreen(d);
  await d.waitForSelector('[data-testid=side-next].urg');
  check(/pressure 58 right eye/.test(await d.locator('[data-testid=side-next]').innerText()), 'U4: the sidebar says it on another visit');
  check(!(await d.locator('[data-testid=urgent-bar]').isVisible()), 'U4: and only once');
  await d.setViewportSize({ width: 820, height: 1180 });
  check(await d.locator('[data-testid=urgent-bar]').isVisible(), 'U4: on an upright iPad the bar above the page says it');
  await shot(d, '3_ipad_other_visit');
  await d.setViewportSize({ width: 1440, height: 900 });

  // U3: N opens the patient
  await d.goto(WEB + '/worklist'); await d.waitForSelector('[data-testid=nc-urgent]');
  await d.keyboard.press('n'); await d.waitForURL((u) => u.href.includes('/visit?id=' + paula.e)); await visitScreen(d);
  check(true, 'U3: N opens the urgent patient');

  // U5: the open page hears of it by itself
  await d.waitForSelector('[data-testid=urgent]');
  check(/pressure 58 right eye/.test(await d.locator('[data-testid=urgent]').innerText()), 'U5: the visit says it');
  if (screen === 'workspace') {
    check(await d.locator('[data-testid=strip] b.urgv').count() === 2, 'U5: the two numbers are marked (58 and HM)');
    await shot(d, '4_visit');
    await d.click('[data-testid=urgent] button:has-text("Noted")');
    await d.waitForSelector('[data-testid=urgent].noted');
    await d.goto(WEB + '/worklist'); await d.waitForSelector('[data-testid=wl-row]');
    check(await d.locator('[data-testid=nc-urgent], .grp.urg').count() === 0, 'U5: noted: nobody stands above the others any more');
    check(/pressure 58 right eye/.test(await d.locator(`[data-testid=wl-row]:has-text("Urgent${tag}")`).innerText()), 'U5: the reason stays on the list');
    await api(`/encounters/${paula.e}/findings?confirm=true`, { method: 'PUT', token: T.tec, body: { iop_od: 61 } });
    await d.evaluate(() => window.dispatchEvent(new Event('focus')));
    await d.waitForSelector('[data-testid=nc-urgent]:has-text("pressure 61")');
    check(true, 'U5: 61 later is news again');
    await api(`/encounters/${paula.e}/urgent-noted`, { token: T.doc, body: { seen: (await api('/encounters/' + paula.e, { token: T.doc })).urgent.reasons.map((r) => r.text) } });
  }

  // U8: the doctor already has the visit open when the pressure is saved; and a number changed under an open page
  const open8 = await visit('Openpage', 'Blurry');
  await d.goto(WEB + '/visit?id=' + open8.e); await visitScreen(d); await d.waitForTimeout(800);
  check(await d.locator('[data-testid=urgent]').count() === 0, 'U8: nothing measured yet');
  await api(`/encounters/${open8.e}/findings`, { method: 'PUT', token: T.tec, body: { iop_od: 58, iop_os: 15 } });
  await d.waitForSelector('[data-testid=urgent]:has-text("pressure 58 right eye")', { timeout: 26000 });
  check(true, 'U8: the open visit says it within one round of the list');
  await api(`/encounters/${open8.e}/findings?confirm=true`, { method: 'PUT', token: T.tec, body: { iop_od: 71 } });
  await d.click('[data-testid=urgent] button:has-text("Noted")');
  await d.waitForSelector('[data-testid=urgent]:has-text("pressure 71 right eye")');
  check(await d.locator('[data-testid=urgent] button:has-text("Noted")').count() === 1, 'U8: "Noted" on the old number shows the new one instead');
  await d.click('[data-testid=urgent] button:has-text("Noted")'); await d.waitForSelector('[data-testid=urgent].noted:has-text("noted by Dr. Lena Hart")');
  check(true, 'U8: noted, with the name');
  // signed in another window: the page does not read the chart again and again
  let reads = 0; const read = (r) => { if (r.method() === 'GET' && r.url().endsWith('/encounters/' + open8.e)) reads++; };
  await api(`/encounters/${open8.e}/findings?confirm=true`, { method: 'PUT', token: T.tec, body: { iop_od: 75 } });
  await d.waitForSelector('[data-testid=urgent]:has-text("pressure 75 right eye")', { timeout: 26000 });
  execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = ${lit(open8.e)}`]);
  d.on("request", read); await d.waitForTimeout(22000); d.off("request", read);
  check(reads === 0, 'U8: a visit signed elsewhere is not read again and again: ' + reads);

  // U6: another doctor's
  const other = await visit('Other', 'Red eye', 'doc2', { iop_od: 44, iop_os: 15 });
  if (screen === 'workspace') {
    await d.goto(WEB + '/worklist');
    await d.waitForSelector(`.grp.urg ~ [data-testid=wl-row]:has-text("Other${tag}"), [data-testid=wl-row]:has-text("Other${tag}"):has-text("Dr. Omar Kim")`);
    check((await rows.first().innerText()).includes('Dr. Omar Kim'), "U6: another doctor's urgent patient stands on top with that doctor's name");
    check(!(await d.locator('[data-testid=next-card]').innerText()).includes('Other' + tag), "U6: but is not this doctor's next");
    await shot(d, '5_other_doctor');
    await d.goto(WEB + '/visit?id=' + other.e); await d.waitForSelector('[data-testid=urgent]:has-text("Dr. Omar Kim")');
    check(await d.locator('[data-testid=urgent] button').count() === 0, 'U6: and only that doctor can note it');
  }

  // U7
  const drops = await visit('Drops', 'Diabetic eye exam');
  await api(`/patients/${drops.p}/problems`, { token: T.tec, body: { description: 'Narrow angles', eye: 'OU' } });
  await api(`/patients/${drops.p}/allergies`, { token: T.tec, body: { substance: 'Tropicamide' } });
  await t.goto(WEB + '/intake?id=' + drops.e);
  await t.waitForSelector('[data-testid=before-drops]');
  const say = await t.locator('[data-testid=before-drops]').innerText();
  check(/Ask the doctor before dilating drops: Problem list: Narrow angles · Allergy to Tropicamide/.test(say), 'U7: narrow angles and the allergy are said before the drops');
  await t.locator('[data-testid=before-drops]').scrollIntoViewIfNeeded(); await shot(t, '6_drops');
  await t.click('button:has-text("Dilating drops given now")');
  check(/Drops were given. Tell the doctor/.test(await t.locator('[data-testid=before-drops]').innerText()), 'U7: it does not refuse, and says whom to tell');

  // U9: two routine patients were checked in before them
  const uid = (await api('/auth/me', { token: T.doc })).user_id;
  const checkIn = async (last, reason, phone) => {
    const p = await api('/patients?confirm_new=true', { token: T.desk, body: { first_name: 'Test', last_name: last + tag, dob: '1961-06-06', phone: '555-0142' } });
    if (phone) await api(`/calls/${(await api(`/patients/${p.patient_id}/calls`, { token: T.desk, body: { call_id: crypto.randomUUID(), said: phone } })).call_id}/answer`, { token: T.doc, body: { answer: 'today' } });
    const now = new Date(), end = new Date(now); end.setUTCHours(23, 59, 0, 0);
    const a = await api('/appointments?confirm_second=true', { token: T.desk, body: { patient_id: p.patient_id, provider_id: uid, starts_at: new Date(Math.min(+now + 6e5, +end)).toISOString(), reason } });
    return (await api(`/appointments/${a.appointment_id}/check-in`, { method: 'POST', token: T.desk })).encounter.encounter_id;
  };
  await checkIn('Routine', 'Glaucoma follow-up'); await checkIn('Redeye', 'red eye since yesterday');
  const curtain = await checkIn('Curtain', 'sudden loss of vision left eye an hour ago, like a curtain'), called = await checkIn('Called', 'eye feels odd', 'eye feels odd since the weekend');
  const names = async (page) => (await page.locator('[data-testid=wl-row] .who b').allInnerTexts()).map((x) => x.split(',')[0].replace(tag, ''));
  await t.goto(WEB + '/worklist'); await t.waitForSelector('[data-testid=nc-urgent]');
  check((await names(t)).slice(0, 2).join() === 'Curtain,Called' && /Urgent/i.test(await t.locator('.grp').first().innerText()), 'U9: both stand on top of the technician\'s list ' + JSON.stringify((await names(t)).slice(0, 8)));
  check(/loss of vision, a curtain or shadow/.test(await t.locator('[data-testid=next-card]').innerText()), 'U9: with the reason, and as the next one for intake');
  const red9 = t.locator(`[data-testid=wl-row]:has-text("Redeye${tag}")`);
  check(await red9.locator('[data-testid=worry]').innerText() === 'red eye since yesterday' && await red9.locator('[data-testid=urgent-why]').count() === 0, 'U9: "red eye" keeps its place and stands in colour');
  check(await t.locator(`[data-testid=wl-row]:has-text("Routine${tag}") [data-testid=worry]`).count() === 0, 'U9: a routine reason has no colour');
  await shot(t, '7_technician_words');
  await t.goto(WEB + '/intake?id=' + drops.e); await t.waitForSelector('[data-testid=side-next].urg');
  check((await t.locator('[data-testid=side-next]').innerText()).includes('Curtain' + tag), 'U9: the technician sees it beside another intake too');
  await t.keyboard.press('Escape'); await t.goto(WEB + '/worklist'); await t.waitForSelector('[data-testid=nc-urgent]'); await t.keyboard.press('n');
  await t.waitForURL((u) => u.href.includes('/intake?id=' + curtain)); await t.waitForSelector('[data-testid=urgent-words]');
  check(/Urgent: loss of vision/.test(await t.locator('[data-testid=urgent-words]').innerText()) && await t.locator('[data-testid=urgent]').count() === 0, 'U9: N opens the intake, which says it; nothing about a measurement');
  await shot(t, '8_intake_words');
  await d.goto(WEB + '/worklist'); await d.waitForSelector('[data-testid=nc-urgent]');
  const mine = (await names(d)).filter((x) => x !== 'Other');
  check(mine.slice(0, 2).join() === 'Curtain,Called', 'U9: and on top of the doctor\'s list ' + JSON.stringify(mine.slice(0, 8)));
  check(/Dr\. Lena Hart said "come today"/.test(await d.locator(`[data-testid=wl-row]:has-text("Called${tag}")`).innerText()), 'U9: "come today" says who said it');
  await shot(d, '9_doctor_words');
  if (screen === 'workspace') {
    await d.goto(WEB + '/visit?id=' + called); await d.click('[data-testid=urgent] button:has-text("Noted")'); await d.waitForSelector('[data-testid=urgent].noted:has-text("noted by Dr. Lena Hart")');
    check(true, 'U9: "Noted" works before anything was measured');
    await t.goto(WEB + '/worklist'); await t.waitForSelector('[data-testid=nc-urgent]');
    check((await names(t)).slice(0, 2).join() === 'Curtain,Called', 'U9: and does not send the patient back in the technician\'s queue');
  }
  // weak words from the phone move nobody, but the visit and the intake still show them
  const p9 = await api('/patients?confirm_new=true', { token: T.desk, body: { first_name: 'Test', last_name: 'Quiet' + tag, dob: '1950-02-02' } });
  const weak = await api(`/patients/${p9.patient_id}/calls`, { token: T.desk, body: { call_id: crypto.randomUUID(), said: 'red eye, sticky' } });
  const quiet = (await api('/encounters', { token: T.doc, body: { patient_id: p9.patient_id, chief_complaint: 'Glaucoma follow-up' } })).encounter_id;
  for (const [page, path] of [[t, '/intake?id='], [d, '/visit?id=']]) {
    await page.goto(WEB + path + quiet);
    check(/on the phone: "red eye, sticky"/.test(await page.locator('[data-testid=told]').innerText()), 'U9: weak words from the phone stand on ' + path);
  }
  if (screen === 'workspace') {   // after signing, "next" is the urgent patient, though intake is not done and others are ready
    await d.locator('[data-testid=dictation] textarea').fill('Cornea clear OU. Assessment: cataract OU. Plan: return in 1 year.'); await d.click('[data-testid=structure]'); await d.waitForSelector('[data-testid=note]');
    await d.waitForSelector('[data-testid=review-sign]:not([disabled])').catch(async () => { throw new Error('cannot sign: ' + (await d.locator('main').innerText()).slice(0, 3000)); });
    await d.click('[data-testid=review-sign]'); await pressSign(d); await d.waitForSelector('[data-testid=signed-banner]');
    check(await d.locator(`button:has-text("Open next: Curtain${tag}")`).count() === 1 || await d.waitForSelector(`button:has-text("Open next: Curtain${tag}")`), 'U9: after signing, the next patient is the urgent one');
    await shot(d, '10_next_after_signing');
  }
  await api(`/encounters/${curtain}/process`, { token: T.doc, body: { transcript: 'Retinal detachment left eye. Assessment: retinal detachment left eye.' } });
  await d.goto(WEB + '/worklist'); await d.waitForSelector('[data-testid=wl-row]');
  check(await d.locator(`[data-testid=wl-row]:has-text("Curtain${tag}") [data-testid=urgent-why]`).count() === 0, 'U9: once the doctor has a note, the words stand in it');
  // leave no open call behind: the next script of the group starts from an empty list
  for (const x of await api('/tasks', { token: T.desk })) if (x.kind === 'call' && x.last_name === 'Called' + tag) await api(`/tasks/${x.task_id}/done`, { token: T.desk, body: { outcome: 'done', resolution: 'Patient told' } });
  await api(`/calls/${weak.call_id}/answer`, { token: T.doc, body: { answer: 'spoke' } });
  check(errs.length === 0, 'no page errors ' + JSON.stringify(errs));
  await browser.close();
  console.log(`urgent measurements real-stack e2e: all ${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
