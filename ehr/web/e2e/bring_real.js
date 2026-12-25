// Real-stack end-to-end check of bringing patients along (audit C18.2, migration 056): the administrator chooses files of an old system, sees how they were understood, answers what is
// asked, brings them in, a chart shows the entries with where they come from, and the import is taken back. Real screens (Next.js -> FastAPI -> PostgreSQL), invented patients.
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const crypto = require('crypto'), fs = require('fs');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
fs.mkdirSync(SHOTS, { recursive: true });
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const sql = (q) => execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
const tag = 'Quill' + Array.from(String(Date.now()).slice(-7), (d) => 'abcdefghij'[d]).join('');       // names have no numbers in them
const nr = Number(String(Date.now()).slice(-8));
const day = new Date(Date.now() + 30 * 864e5), D = `${day.getUTCMonth() + 1}/${day.getUTCDate()}/${day.getUTCFullYear()}`;
const csv = (name, text) => ({ name, mimeType: 'text/csv', buffer: Buffer.from(text, 'utf8') });
const PATIENTS = csv('patients.csv', `MRN,Last Name,First Name,DOB,Sex,Cell Phone,Insurance Name,Policy Number,Fax\n${nr},${tag},Zoë,3/14/1950,F,214-555-0101,Aetna,W1,555-1\n${nr + 1},${tag}ton,Kathy,5/20/1961,F,,Aetna,W2,\n${nr + 3},${tag}son,Kathy,6/21/1962,F,,Aetna,W3,\n${nr + 2},${tag}by,Ed,13/45/1950,M,,,,\n`);
const ALLERGIES = csv('allergies.csv', `MRN,Allergen,Reaction,Severity\n${nr},Penicillin,hives,severe\n${nr + 1},NKDA,,\n`);
const BOOKINGS = csv('bookings.csv', `MRN,Appointment Date,Time,Provider,Reason,Status\n${nr},${D},10:30 AM,Dr. Oldname,Pressure check,Left message\n${nr},12/13/2019,9:00 AM,Dr. Oldname,Check,Completed\n`);

// a fresh copy of a seeded account with a known secret: other scripts on the same database have signed in with the seeded ones already
const secrets = {};
function own(role) {
  const email = `bring-${crypto.randomBytes(3).toString('hex')}-${role}@demo.example`;
  secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, '${email}', full_name, role, password_hash, '${secrets[email]}', true FROM users WHERE email = '${role}@demo.example'`);
  return email;
}

(async () => {
  const browser = await chromium.launch();
  const open = async () => (await browser.newContext({ viewport: { width: 1200, height: 900 }, acceptDownloads: true })).newPage();
  async function signIn(p, email) {
    await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', email); await p.fill('input[type=password]', 'demo-password-1234'); await p.click('button:has-text("Continue")');
    await p.waitForSelector('input[autocomplete=one-time-code]');
    await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email])); await p.click('button:has-text("Sign in")'); await p.waitForURL((u) => u.pathname !== '/');
  }
  const p = await open(), shot = (name) => p.screenshot({ path: `${SHOTS}/bring-${name}.png`, fullPage: true });
  const idle = () => p.waitForFunction(() => !document.querySelector('[data-testid=busy]') && document.querySelector('[data-testid=sum]'));
  try {
    sql(`INSERT INTO patients (clinic_id, first_name, last_name, dob, sex) SELECT clinic_id, 'Katherine', v.n, v.d::date, 'F' FROM users, (VALUES ('${tag}ton', '1961-05-20'), ('${tag}son', '1962-06-21')) v(n, d) WHERE email = 'admin@demo.example'`);
    await signIn(p, own('admin'));
    await p.click('nav a:has-text("Staff")');
    await p.click('a:has-text("Bring patients from an old system")');
    await p.waitForSelector('[data-testid=drop]'); await shot('1-empty');

    // reading the files is no save: its answer lost, one press reads them again, and nobody says that something "arrived after all"
    await p.route('**/api/bring-over/look', async (r) => { await r.fetch(); await r.abort(); }, { times: 1 });
    await p.setInputFiles('.drop input', [PATIENTS, ALLERGIES, BOOKINGS]); await p.click('.bring .bad button:has-text("Try again")'); await idle(); await shot('2-understood');
    const card = (name) => p.locator('[data-testid=file]', { has: p.locator(`h2:text-is("${name}")`) });
    check(/4 rows: 1 new, 2 waiting for your answer, 1 stays behind/.test(await card('patients.csv').textContent()), 'every row of the file is counted in one place');
    check(/Birthday\s*Mar 14, 1950/.test(await card('patients.csv').locator('[data-testid=first]').textContent()), 'the first rows stand there as they were understood, the month in words');
    check(/Row 5: birthday "13\/45\/1950"/.test(await card('patients.csv').locator('[data-testid=bad]').textContent()), 'a row that cannot be read is named with its reason');
    check(/Fax \(1 row\)/.test(await card('patients.csv').locator('[data-testid=unused]').textContent()), 'a column without a place here is named, not dropped in silence');
    check(sql(`SELECT count(*) FROM patients WHERE last_name LIKE '${tag}%'`) === '2', 'nothing is stored by looking');

    const [down] = await Promise.all([p.waitForEvent('download'), card('patients.csv').locator('[data-testid=left]').click()]);
    const text = fs.readFileSync(await down.path(), 'utf8');
    check(text.includes('13/45/1950') && text.includes('Why it was not brought in'), 'the rows that stay behind come back as a file with the reason');

    await p.fill('[data-testid=payers] input', '60054'); await p.click('[data-testid=payers] button'); await idle();
    await p.selectOption('[data-testid=doctors] select', { label: 'Demo Provider' }).catch(async () => p.selectOption('[data-testid=doctors] select', { index: 1 })); await idle();
    check(/“Left message”/.test(await p.textContent('[data-testid=words]')), 'a word of the old system nobody can be sure of is asked about, once');
    await p.selectOption('[data-testid=words] select', { label: 'The booking stands' }); await idle();
    check(/may be here already/.test(await p.textContent('[data-testid=same]')), 'a patient who may be here already is asked about');
    // the next patient slides under the finger: the second press of a double click answers nothing
    await p.waitForTimeout(800);
    await p.locator('[data-testid=same] button:has-text("Same person as Katherine")').first().dblclick(); await idle(); await p.waitForTimeout(800);
    check((await p.locator('[data-testid=same] button:has-text("Same person as Katherine")').count()) === 1 && /Your answers \(1\)/.test(await p.textContent('.bring')), 'a double press answers for one patient only, and the answer can be read again');
    await p.click('[data-testid=same] button:has-text("Same person as Katherine")'); await idle(); await shot('3-answered');
    check(/Your answers \(2\)/.test(await p.textContent('.bring')), 'both answers stand there');
    // a payer ID that was typed and not confirmed is not forgotten
    await p.fill('[data-testid=payers] input', '60055'); await p.click('[data-testid=bring]'); await p.waitForSelector('text=The payer IDs you typed are used now'); await idle();
    check(sql(`SELECT count(*) FROM patients WHERE last_name LIKE '${tag}%'`) === '2', 'a typed payer ID is used first, nothing comes in before it is looked at again');
    check(/This brings in 1 new patient, 1 booking, 1 allergy/.test(await p.textContent('[data-testid=sum]')), 'the numbers stand beside the button');
    check((await p.locator('[data-testid=sum] .warn').count()) === 0, 'no question is open any more');

    // the answer to the press is lost: it is looked at again, and nothing comes in twice
    await p.route('**/api/bring-over', async (r) => { if (r.request().method() !== 'POST') return r.fallback(); await r.fetch(); await r.abort(); }, { times: 1 });
    await p.click('[data-testid=bring]'); await p.waitForSelector('text=did not answer in time'); await idle(); await shot('4-lost-answer');
    check(/Nothing new in these files/.test(await p.textContent('[data-testid=sum]')) && await p.isDisabled('[data-testid=bring]'), 'after a lost answer the page says that everything has arrived');
    check(sql(`SELECT insurance_payer_id FROM patients WHERE last_name = '${tag}'`) === '60055', 'with the payer ID typed last');
    check(sql(`SELECT count(*) FROM patients WHERE last_name LIKE '${tag}%'`) === '3', 'one new chart, and the two that were here');

    const doc = await open(); await signIn(doc, own('provider'));
    await doc.goto(`${WEB}/patient?id=${sql(`SELECT patient_id FROM patients WHERE last_name = '${tag}'`)}`);
    await doc.waitForSelector('text=Penicillin');
    check(true, 'the chart shows the allergy');
    await doc.screenshot({ path: `${SHOTS}/bring-5-chart.png`, fullPage: true });

    p.once('dialog', (d) => d.accept());
    await p.reload(); await p.waitForSelector('[data-testid=past]');
    await p.locator('[data-testid=past] button:has-text("Take back")').first().click();
    await p.fill('[data-testid=take-back] input', 'wrong file'); await p.screenshot({ path: `${SHOTS}/bring-6-take-back.png` }); await p.click('[data-testid=take-back] button.primary');
    await p.waitForSelector('text=Taken back.');
    check(sql(`SELECT count(*) FROM patients WHERE last_name LIKE '${tag}%'`) === '2' && sql(`SELECT count(*) FROM allergies WHERE substance = 'Penicillin' AND source = 'old system'`) === '0', 'taken back: only the charts that were here before are left');
    await shot('7-end');
    console.log('bring_real: all checks passed');
  } catch (x) { console.log((await p.locator('.bring').textContent().catch(() => '')).slice(0, 1500)); await shot('failed').catch(() => {}); throw x; } finally { await browser.close(); }
})().catch((x) => { console.error(x); process.exit(1); });
