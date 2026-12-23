// Real-stack end-to-end check of the Imaging Center (Phase 2A): the real Next.js server (`next start`) forwarding
// /api/* to FastAPI on PostgreSQL, with the development (local folder) image store. Run it with e2e/real_stack.sh.
// Synthetic patients and made-up image files only. Checks:
//  1. a prior DICOM study (filed through the API) shows in the chart with its date and eye from the file;
//  2. a technician uploads a photo on the visit screen, stating the eye; it is stored for THIS visit and patient;
//  3. the provider sees this visit's study first and the prior one, opens both images (signed links) and reviews
//     them side by side, each labelled with its own eye and date, with no claim of an automated comparison;
//  4. the viewer shows the patient banner, the study facts and what the file did not state;
//  5. another patient's chart does not list it; another clinic gets 404 for the study, the image and its link;
//     a tampered link is refused; and every image view is in the audit log.
// Works on both visit screens (e2e/visit.js). On the new one a scan is added on the technician's page (the physician opens the same page with
// "Add scans"), and removed on the chart; the classic one does both on the visit itself.
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234';   // seed.DEMO_PASSWORD (synthetic accounts)
fs.mkdirSync(SHOTS, { recursive: true });

function check(ok, msg) { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); }
function sql(q) {   // read-only checks as the owner
  const out = execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c',
    `SELECT coalesce(json_agg(t), '[]') FROM (${q}) t`], { encoding: 'utf8' });
  return JSON.parse(out);
}
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const { freshCode } = require('./totp');
const { visitScreen } = require('./visit');
const secrets = {};
// Each run gets its own users (copies of the seeded accounts, own TOTP secret): earlier suites on the same database
// already enrolled the seeded accounts, and their secrets are not known here.
const users = {};
function own(seeded) {
  if (!users[seeded]) {
    const email = `img-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c',
      `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
       SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}

async function api(p, { method, body, token, raw, type, ok = true } = {}) {
  const r = await fetch(WEB + '/api' + p, {
    method: method || (body || raw ? 'POST' : 'GET'),
    headers: { 'content-type': raw ? type : 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) },
    body: raw ?? (body ? JSON.stringify(body) : undefined) });
  const text = await r.text();
  if (ok && !r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return ok ? (text ? JSON.parse(text) : null) : { status: r.status, text };
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  if (!r.mfa_enrolled) secrets[email] = (await api('/auth/mfa/enroll', { method: 'POST', token: r.pending_token })).secret;
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}
async function uiLogin(browser, seeded) {
  const email = own(seeded);
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
  page.on('dialog', (d) => d.accept(d.type() === 'prompt' ? 'wrong patient (e2e)' : undefined));
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', email);
  await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
  await page.click('button:has-text("Sign in")');
  await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
  return page;
}
// Synthetic files, made by the backend test helpers (pydicom / Pillow).
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'imaging-e2e-'));
function makeFiles(last, dob) {
  execFileSync('python3', ['-c', `
import sys; sys.path.insert(0, '.')
from tests.test_imaging import dcm, png
from pydicom.uid import generate_uid
u = generate_uid()   # both DICOM files belong to the same DICOM study
open(sys.argv[1], 'wb').write(dcm(image_lat='R', name=sys.argv[3] + '^Iris', dob=sys.argv[4], study=u))
open(sys.argv[2], 'wb').write(png(77, 64))
open(sys.argv[5], 'wb').write(dcm(image_lat='R', name=sys.argv[3] + '^Irene', dob=sys.argv[4], study=u))
open(sys.argv[6], 'wb').write(png(78, 64))
open(sys.argv[7], 'wb').write(png(79, 64))`,
  path.join(tmp, 'prior.dcm'), path.join(tmp, 'today.png'), last, dob, path.join(tmp, 'wrong_given.dcm'),
  path.join(tmp, 'late.png'), path.join(tmp, 'gone.png')],
  { cwd: path.join(__dirname, '..', '..', 'backend') });
}
const imgsLoaded = (page, scope) => page.$$eval(scope + ' img', (xs) => xs.map((x) => x.complete && x.naturalWidth > 0));

(async () => {
  const desk = await apiLogin('frontdesk@demo.example');
  const tech = await apiLogin('technician@demo.example');
  const prov = await apiLogin('provider@demo.example');
  const other = await apiLogin('provider@other.example');
  const last = 'Imaging' + crypto.randomBytes(3).toString('hex');
  const A = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Iris', last_name: last, dob: '1961-07-04' } });
  const B = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Other', last_name: last + 'b', dob: '1970-01-01' } });
  makeFiles(last, '19610704');
  // 1. a prior study, filed under the patient (no visit), from a DICOM file that states its eye and date
  const prior = await api(`/patients/${A.patient_id}/imaging`, { token: tech, body: { kind: 'fundus_photo', eye: 'OD', description: 'outside photo' } });
  const pst = await api(`/imaging/${prior.study_id}/instances`, { token: tech, raw: fs.readFileSync(path.join(tmp, 'prior.dcm')), type: 'application/dicom' });
  check(pst.study_local.startsWith('2026-12-01T10:15') && pst.study_at === null && pst.instances[0].laterality === 'OD' && pst.instances[0].identity_check === 'match',
    'prior DICOM: date (device time, no zone guessed) and eye from the file, patient name and birth date match the chart');
  const enc = await api('/encounters', { token: prov, body: { patient_id: A.patient_id } });

  const browser = await chromium.launch();
  let page;
  try {
    // 2. the technician uploads today's photo and must say which eye it shows
    page = await uiLogin(browser, 'technician@demo.example');
    await page.goto(`${WEB}/visit?id=${enc.encounter_id}`);
    const isNew = await visitScreen(page) === 'workspace';
    if (isNew) {
      await page.locator('[data-testid=imaging] [data-testid=study]').first().waitFor();
      check(await page.locator('[data-testid=add-scans]').count() === 0, 'new screen: "Add scans" is for the physician; the technician works on the intake page');
      await page.goto(`${WEB}/intake?id=${enc.encounter_id}`);
    }
    await page.waitForSelector('text=Imaging · this visit and prior');
    await page.click('button:has-text("Add images")');
    await page.getByLabel('Type').selectOption('fundus_photo');
    await page.getByLabel('Study eye').selectOption('OS');
    await page.setInputFiles('input[type=file]', path.join(tmp, 'today.png'));
    check(await page.getByRole('button', { name: 'Upload', exact: true }).isDisabled(), 'a photo cannot be uploaded before its eye is chosen');
    await page.getByLabel('Which eye is this photo? (required)').selectOption('OS');
    await page.getByRole('button', { name: 'Upload', exact: true }).click();
    await page.waitForSelector('text=Image stored. It is not read until a provider records a read.');
    const today = sql(`SELECT s.study_id, s.patient_id, s.encounter_id, s.eye, s.interpretation, i.laterality, i.laterality_source,
      i.status, i.format FROM imaging_studies s JOIN imaging_instances i USING (study_id) WHERE s.encounter_id = ${lit(enc.encounter_id)}`);
    check(today.length === 1 && today[0].patient_id === A.patient_id && today[0].eye === 'OS' && today[0].laterality === 'OS'
      && today[0].laterality_source === 'uploader' && today[0].status === 'stored' && today[0].interpretation === null,
      'stored in PostgreSQL for this visit and patient, eye OS as stated, not read');
    await page.close();

    // 3. the provider reviews today's and the prior study side by side on the visit screen
    page = await uiLogin(browser, 'provider@demo.example');
    await page.goto(`${WEB}/visit?id=${enc.encounter_id}`);
    if (isNew) {
      const scan = page.getByTestId('scan'), old = page.locator('[data-testid=imaging] [data-testid=study]');
      await scan.waitFor(); await old.waitFor();
      check(await scan.count() === 1 && await old.count() === 1, 'two studies listed (this visit and the prior one)');
      const s = await scan.innerText(), o = await old.innerText();
      check(/OS · left eye/.test(s) && /This visit/i.test(s) && /No earlier Fundus photo of this eye/.test(s), "this visit's scan comes first, labelled OS; the other eye's photo is not offered as its earlier one");
      check(/OD · right eye/.test(o) && /not read/.test(o) && /Previous/i.test(o), 'the prior study is labelled OD, previous and not read');
      await page.waitForFunction(() => { const x = [...document.querySelectorAll('[data-testid=imaging] img')]; return x.length === 2 && x.every((i) => i.complete && i.naturalWidth > 0); });
      check(await page.locator('[data-testid=compare]').count() === 0, 'both images load through signed links; two different eyes are never offered side by side');
      await page.screenshot({ path: `${SHOTS}/imaging_visit_new.png`, fullPage: true });
    } else {
    await page.waitForSelector('text=Imaging · this visit and prior');
    const studies = page.locator('.imaging .study');
    check(await studies.count() === 2, 'two studies listed (this visit and the prior one)');
    check((await studies.nth(0).innerText()).includes('this visit') && (await studies.nth(0).innerText()).includes('OS · left eye'),
      'this visit\'s study comes first, labelled OS');
    check((await studies.nth(1).innerText()).includes('OD · right eye') && (await studies.nth(1).innerText()).includes('not read'),
      'the prior study is labelled OD and not read');
    for (let i = 0; i < 2; i++) await studies.nth(i).locator('button:has-text("Show images")').click();
    await page.waitForFunction(() => [...document.querySelectorAll('.imaging .study img')].length === 2
      && [...document.querySelectorAll('.imaging .study img')].every((x) => x.complete && x.naturalWidth > 0));
    check(true, 'both images load through signed links');
    for (const box of await page.locator('.imaging .study input[type=checkbox]').all()) await box.check();
    await page.waitForSelector('.compare');
    await page.waitForFunction(() => [...document.querySelectorAll('.compare img')].length === 2
      && [...document.querySelectorAll('.compare img')].every((x) => x.complete && x.naturalWidth > 0));
    const cmp = await page.locator('.compare').innerText();
    check(cmp.includes(last) && cmp.includes('There is no automated comparison or interpretation'), 'side-by-side view names the patient and claims no comparison');
    const heads = await page.locator('.compare .cmphead').allInnerTexts();
    check(heads.length === 2 && heads[0].includes('OD · right eye') && heads[0].includes('prior') && heads[1].includes('OS · left eye')
      && heads[1].includes('this visit'), 'oldest first, each image with its own eye and visit label');
    check((await imgsLoaded(page, '.compare')).every(Boolean), 'compare images rendered');
    await page.screenshot({ path: `${SHOTS}/imaging_compare.png`, fullPage: true });
    }

    // 4. the viewer: patient banner, study facts, what the file did not state
    await page.goto(`${WEB}/imaging?id=${prior.study_id}`);
    await page.waitForSelector('text=File metadata');
    await page.click('summary:has-text("Details")');   // the facts of the file are one press away, beside the picture
    const v = await page.innerText('body');
    check(v.includes(`${last}, Iris`) && v.includes('DOB 1961-07-04') && v.includes('SynthCam Model 1') && v.includes('none (filed under the patient)'),
      'viewer shows the patient banner and the study facts');
    await page.click('text=File metadata');
    check((await page.innerText('body')).includes('Not in the file:'), 'missing metadata is said, not hidden');
    await page.waitForFunction(() => [...document.querySelectorAll('.tile img')].every((x) => x.complete && x.naturalWidth > 0));
    await page.screenshot({ path: `${SHOTS}/imaging_viewer.png`, fullPage: true });

    // 5. other patient, other clinic, tampered link, audit
    const bList = await api(`/patients/${B.patient_id}/imaging`, { token: prov });
    check(bList.studies.length === 0, "another patient's chart lists none of these studies");
    const iid = pst.instances[0].instance_id;
    for (const [p, opts] of [[`/imaging/${prior.study_id}`, {}], [`/patients/${A.patient_id}/imaging`, {}],
      [`/imaging/instances/${iid}/links`, { method: 'POST' }]]) {
      const r = await api(p, { ...opts, token: other, ok: false });
      check(r.status === 404 && !r.text.includes(last), `other clinic: ${p.replace(/[0-9a-f-]{36}/g, '<id>')} -> 404, nothing disclosed`);
    }
    const links = await api(`/imaging/instances/${iid}/links`, { method: 'POST', token: prov });
    const bad = await fetch(WEB + '/api' + links.view_url.slice(0, -4) + 'AAAA');
    check(bad.status === 403, 'a tampered image link is refused');
    const good = await fetch(WEB + '/api' + links.view_url);
    check(good.status === 200 && good.headers.get('cache-control') === 'private, no-store', 'a valid link serves the image, not cached');
    const views = sql(`SELECT a.detail->>'part' AS part, u.email FROM audit_logs a JOIN users u USING (user_id)
      WHERE a.action = 'READ' AND a.table_name = 'imaging_instances' AND a.detail->>'via' = 'signed_link'
      AND a.record_id = ${lit(iid)}`);
    check(views.some((x) => x.email === own('provider@demo.example') && x.part === 'preview'), 'image views are in the audit log');

    // 6. identity: right family name and birth date but another given name is a mismatch, and nothing is stored
    const wrong = await api(`/imaging/${prior.study_id}/instances`, { token: tech, raw: fs.readFileSync(path.join(tmp, 'wrong_given.dcm')),
      type: 'application/dicom', ok: false });
    const wj = JSON.parse(wrong.text);
    check(wrong.status === 409 && wj.detail.code === 'identity_mismatch' && JSON.stringify(wj.detail.conflicts) === '["given_name"]'
      && !wrong.text.includes('Irene') && sql(`SELECT 1 FROM imaging_instances WHERE study_id = ${lit(prior.study_id)}`).length === 1,
      'a different given name is an identity mismatch (named, values not echoed); nothing stored');

    // 6b. the provider reads the prior study; then, in the browser, confirms the mismatching file with a reason.
    // The warning is for THAT file: choosing another file clears it. Storing it makes the earlier read out of date.
    const rev0 = (await api(`/imaging/${prior.study_id}`, { method: 'GET', token: prov })).image_revision;
    const rd = await api(`/imaging/${prior.study_id}`, { method: 'PUT', token: prov, body: { interpretation: 'Normal disc and macula (e2e)', image_revision: rev0 } });
    check(rd.interpretation === 'Normal disc and macula (e2e)', 'the prior study is read');
    await page.goto(`${WEB}/visit?id=${enc.encounter_id}`);
    const visitTab = page;
    if (isNew) {   // the physician adds a scan: the technician's page opens in its own tab, at the images, for this visit
      await page.locator('[data-testid=study]:has-text("Normal disc and macula (e2e)")').waitFor();
      await page.fill('#tx', 'Macula OU flat.');   // words that are not a note yet
      [page] = await Promise.all([page.waitForEvent('popup'), page.click('[data-testid=add-scans]')]);
      await page.waitForSelector('#images .imaging button:has-text("Add images")');
      check(page.url().includes(`/intake?id=${enc.encounter_id}`), '"Add scans" opens the page for adding scans to this visit, in a tab of its own');
      await page.waitForFunction(() => { const r = document.getElementById('images').getBoundingClientRect(); return r.top < innerHeight && r.bottom > 0; });
      check(true, 'and shows the images part of it');
    }
    await page.waitForSelector('text=Imaging · this visit and prior');
    await page.click('button:has-text("Add images")');
    await page.locator('.imaging .card.inset select').first().selectOption(prior.study_id);
    await page.setInputFiles('input[type=file]', path.join(tmp, 'wrong_given.dcm'));
    await page.getByRole('button', { name: 'Upload', exact: true }).click();
    await page.waitForSelector('text=does not exactly match this chart');
    const confirmBtn = page.getByRole('button', { name: /I checked: it is this patient's/ });
    check(await confirmBtn.isDisabled(), 'the confirmation needs a reason');
    await page.setInputFiles('input[type=file]', path.join(tmp, 'prior.dcm'));
    check(await page.locator('text=does not exactly match this chart').count() === 0, 'choosing another file clears the identity warning');
    await page.setInputFiles('input[type=file]', path.join(tmp, 'wrong_given.dcm'));
    await page.getByRole('button', { name: 'Upload', exact: true }).click();
    await page.waitForSelector('text=does not exactly match this chart');
    await page.getByLabel(/Why are you sure this file is this patient's/).fill('Checked with the device operator (e2e)');
    await confirmBtn.click();
    await page.waitForSelector('text=Image stored. It is not read until a provider records a read.');
    const conf = sql(`SELECT i.identity_check, a.detail->>'reason' AS reason FROM imaging_instances i JOIN audit_logs a
      ON a.record_id = i.instance_id::text AND a.detail ? 'identity_confirmed' WHERE i.study_id = ${lit(prior.study_id)}`);
    check(conf.length === 1 && conf[0].identity_check === 'mismatch_confirmed' && conf[0].reason === 'Checked with the device operator (e2e)',
      'stored as mismatch confirmed; the confirmation and its reason are in the audit log');
    if (isNew) {
      await page.close(); page = visitTab;
      await page.waitForTimeout(5100); await page.evaluate(() => window.dispatchEvent(new Event('focus')));   // coming back to the visit (lib/useReturn.ts)
      await page.locator('[data-testid=study]:has-text("read out of date: re-review needed")').waitFor();
      check(await page.inputValue('#tx') === 'Macula OU flat.', 'back on the visit the added picture is there (its read is out of date now), and the words typed before are kept');
      await page.fill('#tx', '');
    }
    await page.goto(`${WEB}/imaging?id=${prior.study_id}`);
    await page.waitForSelector('text=read out of date: re-review needed');
    check((await page.innerText('body')).includes('an image was added after the read'), 'the viewer says the read is out of date, and why');
    const typed = 'Normal disc and macula (e2e)';   // the same words as the first read: allowed for a new image set
    await page.getByLabel('Read', { exact: true }).fill(typed);
    // 6c. while the provider reads, the technician adds an image: the save is refused, the typed text stays, the
    // change is named, the images refresh, and saving needs an explicit re-review
    await api(`/imaging/${prior.study_id}/instances?eye=OD`, { token: tech, raw: fs.readFileSync(path.join(tmp, 'late.png')), type: 'image/png' });
    await page.click('button:has-text("Save read")');
    await page.waitForSelector('text=Your review was not saved');
    await page.locator('.tiles.big > div').nth(2).waitFor();   // the page names the change first, then reloads the images
    const stale = await page.innerText('body');
    check(stale.includes('Image added') && await page.getByLabel('Read', { exact: true }).inputValue() === typed
      && await page.locator('.tiles.big > div').count() === 3,
      'a save against changed images is refused: the change is named, the typed text kept, the new image shown');
    check(sql(`SELECT count(*) AS n FROM imaging_reads WHERE study_id = ${lit(prior.study_id)}`)[0].n === 1, 'nothing was recorded by the stale save');
    check(await page.locator('button:has-text("Save read")').isDisabled(), 'saving again needs the explicit re-review box');
    await page.getByLabel('I have reviewed the images as they are now').check();
    await page.click('button:has-text("Save read")');
    await page.waitForSelector('text=Read recorded.');
    const after = await page.innerText('body');
    const reads = sql(`SELECT interpretation, image_revision FROM imaging_reads WHERE study_id = ${lit(prior.study_id)} ORDER BY image_revision`);
    check(!after.includes('read out of date') && after.includes('Read history (2)') && reads.length === 2
      && reads[0].interpretation === typed && reads[1].interpretation === typed && +reads[1].image_revision > +reads[0].image_revision,
      'the same words recorded again after a real re-review: a separate review of the new image set; the first stays in the history');

    // 6d. every image of a read study removed: the provider closes it without a read, with a reason, and the visit can sign
    const lone = await api(`/patients/${A.patient_id}/imaging`, { token: tech, body: { kind: 'fundus_photo', eye: 'OS' } });
    const lst = await api(`/imaging/${lone.study_id}/instances?eye=OS`, { token: tech, raw: fs.readFileSync(path.join(tmp, 'gone.png')), type: 'image/png' });
    await api(`/imaging/${lone.study_id}`, { method: 'PUT', token: prov, body: { interpretation: 'Normal (e2e)', image_revision: lst.image_revision } });
    await api(`/imaging/instances/${lst.instances[0].instance_id}/remove`, { token: prov, body: { reason: 'wrong patient (e2e)' } });
    await page.goto(`${WEB}/imaging?id=${lone.study_id}`);
    await page.waitForSelector('text=No images left: close without a read');
    check(await page.locator('button:has-text("Save read")').count() === 0, 'with no image left there is no read form, only the resolution');
    await page.getByLabel('Reason for closing without a read').fill('Image filed to the wrong patient; none taken (e2e)');
    await page.click('button:has-text("Close study without a read")');
    await page.waitForSelector('text=Study closed without a read.');
    const lr = sql(`SELECT kind, interpretation, reason FROM imaging_reads WHERE study_id = ${lit(lone.study_id)} ORDER BY image_revision`);
    check(lr.length === 2 && lr[0].interpretation === 'Normal (e2e)' && lr[1].kind === 'no_images' && lr[1].interpretation === null
      && (await page.innerText('body')).includes('no images left: closed without a read'),
      'resolution recorded as its own event; the earlier read kept; no read made up');

    // 6d2. the same on the visit itself: signing is refused while such a read is out of date, so the visit must show which one it is
    if (isNew) {
      const ls = await api(`/patients/${A.patient_id}/imaging`, { token: tech, body: { kind: 'oct_nerve', eye: 'OD', encounter_id: enc.encounter_id } });
      const li = await api(`/imaging/${ls.study_id}/instances?eye=OD`, { token: tech, raw: fs.readFileSync(path.join(tmp, 'gone.png')), type: 'image/png' });
      await api(`/imaging/${ls.study_id}`, { method: 'PUT', token: prov, body: { interpretation: 'Thin (e2e)', image_revision: li.image_revision } });
      await api(`/imaging/instances/${li.instances[0].instance_id}/remove`, { token: prov, body: { reason: 'wrong patient (e2e)' } });
      const dn = await api(`/encounters/${enc.encounter_id}/process`, { token: prov, body: { transcript: 'Lens OU 1+ NS. Assessment: cataract OU. Plan: return 1 year.' } });
      const no = await api(`/encounters/${enc.encounter_id}/sign`, { token: prov, ok: false, body: { draft_version: dn.draft_version, ...Object.fromEntries(['findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, dn[k]])) } });
      check(no.status === 409 && /out of date/.test(no.text), 'the server refuses to sign while a read is out of date');
      await page.goto(`${WEB}/visit?id=${enc.encounter_id}`);
      const row = page.locator('[data-testid=study]:has-text("OCT nerve")');
      await row.waitFor();
      check(/read out of date: re-review needed/.test(await row.innerText()) && /cannot be signed until the physician closes this study/.test(await row.innerText()) && !/Thin \(e2e\)/.test(await row.innerText()),
        'the visit shows the scan that stands in the way although its picture is gone, says what to do, and does not show the old read as current');
      const [v] = await Promise.all([page.waitForEvent('popup'), row.locator('a:has-text("Open viewer")').click()]);
      await v.getByLabel('Reason for closing without a read').fill('Filed to the wrong patient (e2e)');
      await v.click('button:has-text("Close study without a read")'); await v.waitForSelector('text=Study closed without a read.'); await v.close();
      await page.goto(`${WEB}/visit?id=${enc.encounter_id}`); await page.getByTestId('scan').waitFor();
      check(await page.locator('[data-testid=study]:has-text("OCT nerve")').count() === 0, 'closed: it no longer stands in the way');
    }

    // 6e. "Read recorded." must not outrun the refresh: a slow refresh must not show a success over old data, and a failed refresh must not
    // look like a finished one (the page's own state, not only the database, is what the provider reads)
    for (const mode of ['slow', 'fail']) {
      const st = await api(`/patients/${A.patient_id}/imaging`, { token: tech, body: { kind: 'fundus_photo', eye: 'OD' } });
      await api(`/imaging/${st.study_id}/instances?eye=OD`, { token: tech, raw: fs.readFileSync(path.join(tmp, 'gone.png')), type: 'image/png' });
      await page.goto(`${WEB}/tasks`);   // nobody opened a visit for it: the physician's task list brings it up
      const row = page.getByTestId('unread-images').locator('.li', { hasText: `${last}, Iris` });
      check(await row.first().waitFor().then(() => row.count()) === 1, `${mode}: an unread image outside a visit is on the physician's list, a read one is not`);
      await page.locator('nav a[href*="/tasks"]', { hasText: /[1-9]/ }).first().waitFor();   // counted in the sidebar
      await page.screenshot({ path: `${SHOTS}/imaging_unread.png` });
      const tab = await page.context().newPage();   // a new tab starts without a token: the list must still come
      await tab.goto(`${WEB}/tasks`);
      await tab.getByTestId('unread-images').locator('.li', { hasText: `${last}, Iris` }).waitFor();
      await tab.close();
      await row.getByRole('button', { name: /^Read/ }).click();
      await page.waitForURL(new RegExp(`imaging.*${st.study_id}`));
      await page.getByLabel('Read', { exact: true }).waitFor();
      let hold = false;
      await page.route(`**/api/imaging/${st.study_id}`, async (route) => {
        if (hold && route.request().method() === 'GET') { if (mode === 'fail') return route.abort(); await new Promise((r) => setTimeout(r, 1500)); }
        return route.continue();
      });
      await page.getByLabel('Read', { exact: true }).fill(`Normal (e2e ${mode})`);
      hold = true;
      await page.click('button:has-text("Save read")');
      if (mode === 'slow') {
        await page.waitForSelector('text=Read recorded.', { timeout: 15000 });
        const t = await page.innerText('body');
        check(t.includes('Read history (1)') && t.includes(`Normal (e2e slow)`),
          'slow refresh: "Read recorded." appears only together with the refreshed read and history');
      } else {
        await page.waitForSelector('text=could not refresh', { timeout: 15000 });
        const t = await page.innerText('body');
        check(!t.includes('Read recorded.') && t.includes('Reload before saving again'),
          'failed refresh: the page says the save is stored but the page is out of date, not a plain success');
      }
      check(sql(`SELECT count(*) AS n FROM imaging_reads WHERE study_id = ${lit(st.study_id)}`)[0].n === 1, `${mode} refresh: exactly one read stored`);
      await page.unroute(`**/api/imaging/${st.study_id}`);
    }

    // 6f. a visit signed with images nobody read: the physician's list brings them up, and one late read can still be recorded
    const v2 = await api('/encounters', { token: prov, body: { patient_id: A.patient_id } });
    const un = await api(`/patients/${A.patient_id}/imaging`, { token: tech, body: { kind: 'oct_macula', eye: 'OS', encounter_id: v2.encounter_id } });
    await api(`/imaging/${un.study_id}/instances?eye=OS`, { token: tech, raw: fs.readFileSync(path.join(tmp, 'gone.png')), type: 'image/png' });
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c',
      `UPDATE encounters SET status = 'signed', signed_at = now(), signed_by = provider_id WHERE encounter_id = ${lit(v2.encounter_id)}`]);
    await page.goto(`${WEB}/tasks`);
    const left = page.getByTestId('unread-images').locator('.li', { hasText: 'signed without a read' });
    await left.waitFor();
    await page.screenshot({ path: `${SHOTS}/imaging_unread_signed.png` });
    await left.getByRole('button', { name: /^Read/ }).click();
    await page.waitForSelector('text=does not change the signed note');
    check(page.url().includes(`visit=${v2.encounter_id}`), 'a signed visit opens with all its unread scans on one page');
    await page.getByTestId('scan-text').fill('Drusen, no fluid (e2e late)');
    await page.click('button:has-text("Save 1 read")');   // enabled only once the picture is on the screen
    await page.getByTestId('scans-done').waitFor();
    check(await page.getByTestId('scan-text').count() === 0, 'late read recorded once; no second read is offered');
    await page.goto(`${WEB}/tasks`);
    await page.getByRole('heading', { name: 'Tasks', exact: true }).waitFor();
    await page.waitForLoadState('networkidle');
    check(await left.count() === 0, 'a read image of a signed visit leaves the list');
    await page.goto(`${WEB}/patient?id=${A.patient_id}`);
    await page.waitForSelector('[data-testid=visits] >> text=/read after signing, .*Drusen, no fluid/');
    const images = () => page.locator('[data-testid=fold-images] > summary').click(); await images();
    console.log('ok  the chart says the read came after signing');

    // 6g. that image turns out to be another patient's: the physician withdraws it from the signed visit
    const unIid = sql(`SELECT instance_id FROM imaging_instances WHERE study_id = ${lit(un.study_id)}`)[0].instance_id;
    const unl = await api(`/imaging/instances/${unIid}/links`, { method: 'POST', token: prov });
    const card = page.locator('.imaging .study').filter({ has: page.locator(`a[href*="${un.study_id}"]`) });
    await card.locator('button:has-text("Show images")').click();
    await card.getByRole('button', { name: 'Withdraw: filed in error' }).click();
    await page.waitForSelector('text=nobody can open this image any more');
    check((await card.innerText()).includes('wrong patient (e2e)') && await card.locator('img').count() === 0, 'withdrawn: the reason is shown, the picture is not');
    check((await fetch(WEB + '/api' + unl.view_url)).status === 404, "a withdrawn image's existing link no longer serves it");
    await page.screenshot({ path: `${SHOTS}/imaging_withdrawn.png` });
    await page.waitForFunction(() => !document.querySelector('main').textContent.includes('Drusen, no fluid'));   // the visits and the folded timeline beside it, without a reload
    await page.goto(`${WEB}/patient?id=${A.patient_id}`);
    await page.waitForSelector('[data-testid=visits] >> text=read out of date: re-review needed');
    check(!(await page.textContent('main')).includes('Drusen, no fluid'), "the chart no longer shows the wrong patient's read as this patient's");
    await page.goto(`${WEB}/imaging?id=${un.study_id}`);
    await page.waitForSelector('text=No images left: close without a read');
    await page.screenshot({ path: `${SHOTS}/imaging_withdrawn_viewer.png` });
    await page.getByLabel('Reason for closing without a read').fill("the only image was another patient's");
    await page.click('button:has-text("Close study without a read")');
    await page.waitForSelector('text=Study closed without a read.');
    await page.goto(`${WEB}/tasks`);
    await page.waitForSelector('text=Image withdrawn from a signed visit: check the note');
    console.log('ok  the physicians get a task to check the signed note');

    // 7. removal: the record keeps the row, the file is deleted from storage and that is confirmed, links stop working
    const todayIid = sql(`SELECT i.instance_id FROM imaging_instances i JOIN imaging_studies s USING (study_id)
      WHERE s.encounter_id = ${lit(enc.encounter_id)} AND i.status = 'stored'`)[0].instance_id;
    const tl = await api(`/imaging/instances/${todayIid}/links`, { method: 'POST', token: prov });
    const rm = await api(`/imaging/instances/${todayIid}/remove`, { token: prov, body: { reason: 'entered in error (e2e)' } });
    const jobs = sql(`SELECT status FROM imaging_object_cleanup WHERE instance_id = ${lit(todayIid)}`);
    check(rm.status === 'deleted' && rm.file_deletion === 'done' && jobs.length >= 1 && jobs.every((j) => j.status === 'done'),
      'removal: row kept as deleted, file deletion confirmed by the store and recorded');
    check((await fetch(WEB + '/api' + tl.view_url)).status === 404, "a removed image's existing link no longer serves it");
    if (isNew) {   // the visit no longer offers it for reading; the chart keeps the row
      await page.goto(`${WEB}/visit?id=${enc.encounter_id}`);
      await page.locator('[data-testid=imaging] [data-testid=study]').first().waitFor();
      check(await page.getByTestId('scan').count() === 0, 'the visit no longer offers the removed scan for reading');
    }
    await page.goto(isNew ? `${WEB}/patient?id=${A.patient_id}` : `${WEB}/visit?id=${enc.encounter_id}`);
    if (isNew) await images();
    await page.waitForSelector(isNew ? '.imaging .study' : 'text=Imaging · this visit and prior');
    const gone = page.locator('.imaging .study').filter({ has: page.locator(`a[href*="${sql(`SELECT study_id FROM imaging_instances WHERE instance_id = ${lit(todayIid)}`)[0].study_id}"]`) });
    if (!isNew) check((await page.locator('.imaging .study').nth(0).innerText()) === (await gone.innerText()), "this visit's study is still the first one");
    await gone.locator('button:has-text("Show images")').click();
    await page.waitForSelector('text=file deleted from storage');
    check((await gone.innerText()).includes('entered in error (e2e)'),
      'the page shows the removal, its reason and that the file was deleted from storage');
    console.log('imaging e2e passed');
  } catch (e) {
    if (page) await page.screenshot({ path: `${SHOTS}/imaging_failure.png`, fullPage: true }).catch(() => {});
    console.error(e); process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
