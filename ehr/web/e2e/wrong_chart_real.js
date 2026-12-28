// Real-stack check of words dictated into the wrong chart (backend/app/wrong_chart.py, components/encounter/WrongChart.tsx), built with NEXT_PUBLIC_ASSISTANT=1 (only part 6 needs it):
// 1. somebody else is named: one question, no note, one press moves the words; 2. "Yes" is remembered; 3. a note that was made goes with them, what was entered is named;
// 4. only the words from a sentence on; 5. a lost answer leaves them in exactly one chart; 6. told to the assistant.
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=wrong_chart_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { assistant } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
// The microphone is Chromium's pretend one; only the speech model is replaced, by a worker that hears nothing until the test says what (window.__auto = false, then __hearAll).
const EARS = () => {
  window.__posts = []; window.__auto = true;
  window.Worker = class {
    constructor() { window.__ears = this; setTimeout(() => this.onmessage?.({ data: { type: 'ready' } }), 50); }
    postMessage(m) { if (!m.audio) return; if (window.__auto) setTimeout(() => window.__hear(m.id, ''), 20); else window.__posts.push(m.id); }
    terminate() {}
  };
  window.__hear = (id, text) => window.__ears.onmessage({ data: { type: 'text', id, text } });
  window.__hearAll = (text) => { const all = [...new Set(window.__posts)]; window.__posts = []; window.__auto = true; all.forEach((id, i) => window.__hear(id, i === all.length - 1 ? text : '')); };
};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `wc-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const psql = (q) => execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
async function api(path, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + path, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${path} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), PROV = own('provider@demo.example'), tag = crypto.randomBytes(3).toString('hex').replace(/\d/g, (d) => 'ghijklmnop'[d]);
  const visit = async (first, last, dob) => { const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: first, last_name: last, dob } }); return { p: p.patient_id, e: (await api('/encounters', { token: prov, body: { patient_id: p.patient_id } })).encounter_id, last }; };
  const kept = (v) => api(`/encounters/${v.e}/spoken-words`, { token: prov }), chart = (v) => api(`/encounters/${v.e}`, { token: prov }), notes = (v) => psql(`SELECT kind FROM notes WHERE encounter_id = '${v.e}' ORDER BY version`);
  // a tail of its own: two names with the same tail may be one name heard wrong, and then nothing is asked
  const G = 'Garcia' + tag.replace(/./g, (c) => 'qrstuvwxyz'[c.charCodeAt(0) % 10]), SAID = `This is Mrs. ${G}, a 45 year old woman with keratoconus, here for her contact lens check. Cornea OD inferior thinning, OS clear. Assessment: keratoconus right eye. Plan: rigid lens fitting, return in 3 months.`;
  const OWN = 'Lens OU clear. Macula OU flat. Assessment: dry eye both eyes. Plan: artificial tears four times a day both eyes, return in 6 months.';
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] }), ctx = await browser.newContext({ viewport: { width: 1366, height: 900 }, permissions: ['microphone'], timezoneId: 'UTC' }); await ctx.addInitScript(EARS);
  const page = await ctx.newPage(), errs = [], asked = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => { asked.push(d.message()); return d.accept(); });
  const t = (id) => page.getByTestId(id), box = page.locator('#tx'), card = t('wrong-chart'), shot = async (n) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${n}.png`, fullPage: false }); } };
  const flat = async (l) => (await l.innerText()).replace(/\s+/g, ' ').trim(), open = async (v) => { await page.goto(`${WEB}/visit?id=${v.e}`); await t('dictation').waitFor(); }, at = (v) => page.waitForURL((u) => u.searchParams.get('id') === v.e);
  const quiet = async (ms = 1600) => { await page.waitForTimeout(ms); return (await card.count()) === 0; }, made = () => page.waitForResponse((r) => r.url().endsWith('/process')), row = (v) => t('chart-to').filter({ hasText: v.last });
  await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));

  // 1. the evidence of the audit: Otto's chart is open, and somebody else is dictated into it
  const otto = await visit('Otto', 'Miller' + tag, '1951-02-03'), maria = await visit('Maria', G, '1981-05-05'), nora = await visit('Nora', 'Quill' + tag, '1990-01-01');
  await open(otto); await box.fill(OWN); check(await quiet(), 'nothing is asked about an ordinary dictation');
  await box.fill(SAID); await card.waitFor();
  const q = await flat(card); check(q.includes('Is this the right chart?') && q.includes(`Mrs. ${G}`) && q.includes('45 year old') && q.includes('This is Otto Miller'), 'the question quotes what was said and names the patient of this chart');
  check(await t('structure').isDisabled(), 'no note can be made while it is open'); await shot('1_question');
  await t('chart-move').click(); await t('chart-visits').waitFor();
  const rows = await t('chart-to').allInnerTexts(); check(rows[0].includes(G) && rows.some((r) => r.includes('Quill' + tag)) && !(await flat(t('chart-visits'))).includes('Miller' + tag), 'the visits of today, the patient who was named first, this one not among them');
  check(await page.locator('[data-testid=chart-visits] [aria-pressed=true]').count() === 0, 'nobody is chosen'); await shot('2_list');
  await row(maria).click(); await at(maria); await t('dictation').waitFor(); await page.waitForFunction(() => document.querySelector('#tx')?.value);
  check(await box.inputValue() === SAID, 'one press: the words stand whole in the other visit'); check((await kept(otto)).words === '' && notes(otto) === '', 'and nowhere in the first one');
  check(await quiet(), 'there they fit: nothing is asked'); check(asked.length === 0, 'and nobody was asked about unsaved words'); await shot('3_there');
  const first = made(); await t('structure').click(); check((await first).status() === 200, 'the note is made there');
  await page.waitForTimeout(500);

  // 2. right behind the last word: the server refuses, the page asks, and "Yes" makes the note that was wanted, once and for good
  await open(otto); await box.fill('She is a 45 year old woman. She takes tamsulosin. ' + OWN); const refused = made(); await t('structure').click();
  check((await refused).status() === 409 && notes(otto) === '', 'pressed before the page had asked: the server makes no note'); await card.waitFor();
  check((await t('gen-failed').count()) === 0, 'that is a question, not a failure');
  await page.waitForTimeout(2500); check((await t('takes').count()) === 0, 'nothing of these words is offered for this chart’s medication list while it is open'); const again = made(); await t('chart-yes').click(); check((await again).status() === 200, 'after "Yes, this is Otto" the note is made by itself');
  await card.waitFor({ state: 'detached' }); await t('takes-row').waitFor(); check(true, 'afterwards it is'); await page.waitForTimeout(500); await page.reload(); await t('dictation').waitFor(); check(await quiet(2500), 'and it is not asked again after a reload');

  // 3. a note was made already, something was entered meanwhile: named, never touched, one press each
  const ann = await visit('Anna', 'Berg' + tag, '1950-01-01'); await open(ann); await box.fill(SAID.replace(`Mrs. ${G}, a 45 year old woman with keratoconus`, 'a patient')); const m = made(); await t('structure').click(); check((await m).status() === 200, 'a note is made in the wrong chart');
  await api(`/patients/${ann.p}/allergies`, { token: prov, body: { substance: 'Sulfa', reaction: 'rash' } });
  await box.focus(); await box.press('End'); await page.keyboard.press('Control+End'); await page.keyboard.type(' This is the wrong patient.'); await card.waitFor(); await t('chart-move').click(); await t('chart-entered').waitFor();
  check((await flat(card)).includes('The note that was made here goes away') && (await flat(t('chart-entered'))).includes('Allergy: Sulfa'), 'the list says that the note goes, and what was entered meanwhile'); await shot('4_note_and_entered');
  await t('chart-entered').getByRole('button', { name: 'Take off' }).click(); await t('chart-entered').waitFor({ state: 'detached' });
  check(psql(`SELECT count(*) FROM allergies WHERE patient_id = '${ann.p}' AND removed_at IS NULL`) === '0', 'its button takes the allergy off');
  await row(nora).click(); await at(nora); await t('dictation').waitFor(); await page.waitForFunction(() => document.querySelector('#tx')?.value.includes('inferior thinning'));
  check(notes(ann) === 'moved' && !(await chart(ann)).notes.some((n) => n.kind !== 'moved' && n.kind), 'the note is not shown in the first chart any more'); check(await quiet(2500), '"wrong patient" is not asked about again where the words belong');
  await open(ann); await page.waitForTimeout(800); await shot('6_again'); check(await box.inputValue() === '' && (await t('structure').count()) === 0 && !(await page.locator('body').innerText()).includes('inferior thinning'), 'opened again, the first visit has no words and no note');

  // 4. words of this patient first, somebody else's behind them: the doctor says which go
  const carl = await visit('Carl', 'Dorn' + tag, '1948-06-06'); await open(carl); const LATER = SAID.replace('inferior thinning', 'inferior steepening'); await box.fill(OWN + ' ' + LATER); await card.waitFor(); await t('chart-move').click(); await t('chart-from').waitFor();
  check(await row(maria).isDisabled(), 'which words go is asked first'); await shot('5_which_words'); await t('chart-from').click(); await row(maria).click(); await at(maria);
  check((await kept(carl)).words === OWN && (await kept(maria)).words.endsWith(LATER), 'only the words from there on go, the others stay');

  // ... also when nobody is named: "Next patient." is enough, and words behind it are not taken along unseen
  const cora = await visit('Cora', 'Dahl' + tag, '1949-06-06'); await open(cora); await box.fill(OWN + ' Next patient. Discs OU cup to disc 0.8. Assessment: glaucoma both eyes.'); await card.waitFor(); await t('chart-move').click(); await t('chart-from').waitFor();
  check((await t('chart-from').innerText()).includes('Next patient') && await row(nora).isDisabled(), '"Next patient." in the middle: which words go is asked');
  const two = await ctx.newPage(); await two.goto(`${WEB}/visit?id=${cora.e}`); await two.getByTestId('dictation').waitFor(); await two.waitForFunction(() => document.querySelector('#tx')?.value.includes('cup to disc'));      // the same visit in a second window
  await t('chart-from').click(); await row(nora).click(); await at(nora); check((await kept(cora)).words === OWN, 'and the first patient’s stay');
  await two.locator('#tx').press('Control+End'); await two.keyboard.type(' Lids normal.'); await two.waitForTimeout(4000);
  check((await kept(cora)).words === OWN && (await two.getByTestId('wrong-chart').innerText()).includes('moved from here to another visit'), 'a second window that still shows them does not bring them back: it asks');
  await two.close();

  // 5. the answer gets lost: nothing is saved here meanwhile, and the words end up in exactly one chart
  const dora = await visit('Dora', 'Eck' + tag, '1955-05-05'); await open(dora); await box.fill('This is the wrong chart. Lens OD clear.'); await card.waitFor(); await t('chart-move').click(); await row(nora).waitFor();
  const before = (await kept(nora)).words; let lose = true;
  await page.route('**/encounters/*/move', async (r) => { if (!lose) return r.continue(); await r.fetch().catch(() => {}); await r.abort(); });
  await row(nora).click(); await page.waitForTimeout(1500); check((await kept(dora)).words === '' && (await kept(nora)).words !== before, 'the server moved them, the page does not know'); lose = false;
  await at(nora); check((await kept(nora)).words.split('Lens OD clear.').length === 2 && (await kept(dora)).words === '', 'the same press is asked again and is not carried out twice'); await page.unroute('**/encounters/*/move');
  // ... and a connection that is gone for good, then "Leave them here"
  const emil = await visit('Emil', 'Falk' + tag, '1956-05-05'); await open(emil); await box.fill('Wrong chart. Lens OS clear.'); await card.waitFor(); await t('chart-move').click(); await row(nora).waitFor();
  await page.route('**/encounters/*/move', (r) => r.abort()); await row(nora).click(); await t('chart-err').waitFor({ timeout: 40000 }); check(await box.getAttribute('readonly') !== null, 'nobody knows: the words are held as they are');
  await page.unroute('**/encounters/*/move'); await t('chart-stay').click(); await page.waitForFunction(() => !document.querySelector('[data-testid=chart-err]')); check((await kept(emil)).words.includes('Lens OS clear.') && !(await kept(nora)).words.includes('Lens OS clear.'), '"Leave them here" finds out first, and the words stay in one place');

  // 6. told to the assistant, and with it dictated
  const fred = await visit('Fred', 'Gast' + tag, '1957-05-05'); await open(fred); await box.fill(OWN); await assistant(page, 'screen');
  await t('ask-box').fill(`Move this note to Nora Quill${tag}`); await t('ask-box').press('Enter'); await t('chart-visits').waitFor(); await shot('7_told'); check((await t('chart-to').first().innerText()).includes('Quill' + tag), '"Move this note to Nora ..." opens the list with that visit first');
  await t('chart-stay').click(); await card.waitFor({ state: 'detached' }); await t('ask-box').fill('move this to Zebulon Xanthopoulos'); await t('ask-box').press('Enter'); await t('chart-missing').waitFor(); check((await flat(t('chart-missing'))).includes('Zebulon Xanthopoulos'), 'somebody without an open visit: the page says so'); await t('chart-stay').click();
  for (const words of ['wrong patient', 'I dictated this in the wrong chart']) { await t('ask-box').fill(words); await t('ask-box').press('Enter'); await t('chart-visits').waitFor(); await t('chart-stay').click(); await card.waitFor({ state: 'detached' }); }
  check(await box.inputValue() === OWN, 'asking and staying changes nothing');
  // 7. a note was made and the box emptied: the page does not promise that the note goes along, one press brings its words back
  const gina = await visit('Gina', 'Hahn' + tag, '1958-05-05'); await open(gina); await box.fill('Lens OU 2+ nuclear sclerosis. Assessment: cataract both eyes.'); const g = made(); await t('structure').click(); check((await g).status() === 200, 'a note is made');
  await page.waitForTimeout(500); await box.fill('Pupils round.'); await assistant(page, 'screen'); await t('ask-box').fill('wrong patient'); await t('ask-box').press('Enter'); await t('chart-other-note').waitFor();
  check((await t('chart-note').count()) === 0 && (await flat(t('chart-other-note'))).includes('so it stays'), 'a note made of other words stays, and the list says so'); await shot('8_other_note');
  await t('chart-note-words').click(); await t('chart-note').waitFor(); check((await box.inputValue()).startsWith('Lens OU 2+') && (await box.inputValue()).endsWith('Pupils round.'), 'one press: the words of the note stand in the box, in front of the others');
  await row(nora).click(); await at(nora); check((await kept(nora)).words.includes('Pupils round.') && notes(gina) === 'moved', 'and all of them go together, with the note');
  // 8. this patient's own sentence was cut out of the box and stands in the note alone: it is named before the press and stays here
  const hugo = await visit('Hugo', 'Iser' + tag, '1959-05-05'), HERS = 'Discs OU cup to disc 0.8. Assessment: glaucoma both eyes.'; await open(hugo); await box.fill('Allergic to sulfa. ' + HERS); const u = made(); await t('structure').click(); check((await u).status() === 200, 'a note of both people');
  await page.waitForTimeout(500); await box.fill(HERS + ' This is the wrong patient.'); await card.waitFor(); await t('chart-move').click(); await t('chart-visits').waitFor(); if (await t('chart-all').count()) await t('chart-all').click();
  await t('chart-whose-note').waitFor(); { const q = await flat(t('chart-whose-note')); check(q.includes('Only in the note: “Allergic to sulfa.”') && q.includes('glaucoma both eyes') && await row(nora).isDisabled(), 'whose the note is, is asked with what only it holds; nothing can be moved before'); }
  await shot('9_whose_note'); await t('chart-note-mine').click(); check(!(await t('chart-note').count()) && await row(nora).isEnabled(), 'his: it stays'); await t('chart-note-both').click(); await t('chart-note').waitFor(); await shot('10_both');
  await row(nora).click(); await at(nora); check((await kept(hugo)).words === 'Allergic to sulfa.' && (await kept(nora)).words.includes(HERS), 'it stays here as words, the others went');
  check(errs.length === 0, `no script errors ${errs.join(' | ')}`);
  await browser.close(); console.log('wrong_chart_real: all passed');
})().catch((e) => { console.error(e); process.exit(1); });
