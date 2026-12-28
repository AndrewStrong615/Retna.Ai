// A patient's phone call reaches the doctor and the answer comes back, on the REAL stack (audit C14.1; server in backend/app/calls.py):
//  P1  the desk types the call: worrying words say "Tell the doctor now" before anything is saved; sent, it stands under the box with its age
//  P2  the doctor, on another page, sees it in the sidebar (wide) or in the bar above the page (iPad upright); Tasks shows it first with all they need
//  P3  "Come today" is one press; the card becomes one line with "Change"; the desk sees whom to call in red, and cannot close it without a booking
//  P4  a refill is the line on the list; a drug warning is shown and has to be pressed past by name
//  P5  another doctor was faster: the press does nothing and says so; "I will call" keeps the call open
//  P6  a worrying reason of a new booking reaches the doctor the same way
//  P8  while a doctor types nothing moves: a new call waits behind "Show", typed words survive it; a refill leaves only with a button that names it
//  P9  no answer from the server: sent again by itself or by hand, and it is still one call and one answer
//  P10 the desk decides with one press whether a call can wait; words that are known to be bad win; nothing is cut off; the desk hears the answer without a reload
//  P11 a refill stands until the doctor takes it back; an answer can be changed from the chart after a reload; a list never changes under an open form
//  P12 third review: words with "The booking is fine" reach the desk; a double tap on Back sends nothing; an answer whose reply was lost is found by the page itself; somebody else's newer answer can be
//      changed at the second press; the answered line says what became of the refill; a call that comes while the chart is open; the keyboard keeps its place; nothing under the iPad's bar
//  P13 calls and bookings know of each other: "Book" on a "come today" opens the form filled in and ends the task; a reason nobody has a word for gets two buttons; who has checked in is off the list
//  P7  typed words are asked about before leaving; a call on the wrong chart is taken off
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const SHOTS = process.env.E2E_SHOTS;
const PASSWORD = 'demo-password-1234';
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const secrets = {};
function person(role, name) {   // a fresh account of the demo clinic with a known second factor
  const email = `ca-${crypto.randomBytes(3).toString('hex')}@demo.example`;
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
const all = [];
const ago = (days) => new Date(Date.now() - days * 864e5).toISOString().slice(0, 10);

(async () => {
  const browser = await chromium.launch(), errs = [];
  async function open(email, viewport = { width: 1440, height: 900 }) {
    const page = await (await browser.newContext({ viewport, deviceScaleFactor: SHOTS ? 2 : 1 })).newPage(); page.setDefaultTimeout(15000);
    all.push(page); page.asked = []; page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => { page.asked.push(d.message()); return d.accept(); });
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
    await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
    await page.click('button:has-text("Sign in")');
    await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    return page;
  }
  const shot = async (page, name, fullPage = false) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage }); };
  const doc = person('provider', 'Dr. Lena Hart'), doc2 = person('provider', 'Dr. Omar Kim'), tec = person('technician', 'Tess Technician'), desk = person('frontdesk', 'Fred Desk');
  const T = { doc: await login(doc), doc2: await login(doc2), tec: await login(tec), desk: await login(desk) };
  const tag = crypto.randomBytes(2).toString('hex');
  const patient = async (first, last, more = {}) => (await api('/patients?confirm_new=true', { token: T.desk, body: { first_name: first, last_name: last + tag, dob: '1951-04-04', phone: '555-0142', ...more } })).patient_id;
  const call = async (pid, said) => (await api(`/patients/${pid}/calls`, { token: T.desk, body: { call_id: crypto.randomUUID(), said } })).call_id;

  // a patient with a signed visit, an injection two days ago, drops and an allergy
  const ada = await patient('Ada', 'Winters');
  await api(`/patients/${ada}/medications`, { token: T.desk, body: { name: 'latanoprost 0.005%', eye: 'OU', sig: 'at bedtime' } });
  await api(`/patients/${ada}/medications`, { token: T.desk, body: { name: 'timolol 0.5%', eye: 'OU', sig: 'twice a day' } });
  await api(`/patients/${ada}/allergies`, { token: T.desk, body: { substance: 'sulfa' } });
  await api(`/patients/${ada}/treatments`, { token: T.tec, body: { name: 'Intravitreal injection', drug: 'aflibercept (Eylea)', eye: 'OD', done_on: ago(2) } });
  await api(`/patients/${ada}/problems`, { token: T.tec, body: { description: 'Asthma', code: 'J45.909' } });

  // P1
  const D = await open(desk), P = await open(doc);
  await D.goto(`${WEB}/patient?id=${ada}`);
  const box = D.getByTestId('take-call');
  await box.getByLabel('What do they say?').fill('needs more drops');
  await D.waitForTimeout(700);
  check(await D.getByTestId('tell-now').count() === 0, 'P1 ordinary words say nothing');
  await box.getByLabel('What do they say?').fill('Right eye very painful and red since last night, cannot see');
  await D.getByTestId('tell-now').waitFor();
  check((await D.getByTestId('tell-now').innerText()) === 'Tell the doctor now: pain, loss of vision, red or bleeding, treated 2 days ago', 'P1 worrying words say so while they are typed');
  check((await api('/calls', { token: T.doc })).every((c) => c.patient_id !== ada), 'P1 typing saves nothing');
  await shot(D, '1_desk_typing');
  await box.getByRole('button', { name: 'Send to the doctor' }).click();
  await D.getByTestId('waiting-call').waitFor();
  check((await D.getByTestId('waiting-call').innerText()).includes('No doctor has answered yet'), 'P1 the open call stands under the box');
  await shot(D, '2_desk_sent');

  // P2
  await P.goto(`${WEB}/patients`);
  const side = P.getByTestId('side-call');
  await side.waitFor();
  check((await side.innerText()).includes('Winters' + tag) && (await side.innerText()).toLowerCase().includes('patient called'), 'P2 the sidebar says it on any page');
  await shot(P, '3_doctor_sidebar');
  await P.setViewportSize({ width: 820, height: 1180 });
  check(await P.getByTestId('call-bar').isVisible(), 'P2 iPad upright: the bar above the page');
  await P.setViewportSize({ width: 1440, height: 900 });
  await side.click();
  const card = (name) => P.getByTestId('call').filter({ hasText: name + tag });
  await card('Winters').waitFor();
  const t = await card('Winters').innerText();
  for (const x of ['555-0142', '2 days ago: Intravitreal injection, aflibercept (Eylea) OD', 'latanoprost 0.005% OU at bedtime', 'sulfa', 'pain', 'treated 2 days ago', 'none signed here']) check(t.includes(x), `P2 beside the call: ${x}`);
  await shot(P, '4_doctor_tasks');

  // P3
  await P.waitForTimeout(800);
  await P.getByRole('button', { name: `Come today: Ada Winters${tag}` }).click();
  await P.getByTestId('answered-call').waitFor();
  check((await P.getByTestId('answered-call').innerText()).includes('come today'), 'P3 one press answers, and it can be changed');
  await D.goto(`${WEB}/patients`);
  await D.getByTestId('side-call').waitFor();
  check((await D.getByTestId('side-call').innerText()).includes('come today'), 'P3 the desk hears whom to call');
  await D.getByTestId('side-call').click();
  await D.getByRole('button', { name: 'Patient told… Call the patient: come today' }).first().click();
  await shot(D, '5_desk_task');
  check(await D.getByLabel('What did you tell them?').inputValue() === 'Patient told', 'P3 the usual answer stands there already');
  await D.locator('form').getByRole('button', { name: 'Patient told' }).click();
  await D.getByText('the patient has no appointment ahead').waitFor();
  check(true, 'P3 without a booking it cannot be closed as done');
  await D.getByRole('button', { name: 'Try again later… Call the patient: come today' }).first().click();
  const again = D.getByLabel(/^Check again on/);
  check(await again.inputValue() === await again.getAttribute('max'), 'P3 "come today" can be put off to later today only');
  await D.getByRole('button', { name: 'Back', exact: true }).click();
  // change: a slip of the finger
  await P.getByRole('button', { name: /Change the answer for Ada/ }).click();
  await card('Winters').waitFor();
  check((await card('Winters').innerText()).includes('Your answer until now: come today') && await P.getByRole('button', { name: /^Leave the answer as it is/ }).isVisible(), 'P3 changing shows the old answer and can be left');
  await card('Winters').getByLabel('A line for the patient, if you like').fill('Bring your drops.');
  await P.waitForTimeout(800);   // a press right after the list has changed is refused, with a word
  await P.getByRole('button', { name: `Come this week: Ada Winters${tag}` }).click();
  await P.getByTestId('answered-call').filter({ hasText: 'come this week' }).waitFor();
  const mine = (await api('/tasks', { token: T.desk })).filter((x) => x.patient_id === ada && x.kind === 'call');
  await D.getByText('Call the patient: come this week').first().waitFor({ timeout: 25000 });
  check(await D.getByText('Call the patient: come today').count() === 0, 'P3 the desk page brings itself up to date');
  check(mine.length === 1 && mine[0].title === 'Call the patient: come this week' && mine[0].detail.includes('Bring your drops.'), 'P3 the new answer takes the place of the old one at the desk');

  // P4
  await call(ada, 'I need more of my drops');
  await P.goto(`${WEB}/patient?id=${ada}`);
  await P.getByTestId('calls').waitFor();
  await P.waitForTimeout(800);
  await shot(P, '6_doctor_chart');
  await P.getByRole('button', { name: /^Refill…/ }).click();
  check(await P.getByRole('button', { name: /^Come today/ }).count() === 0, 'P8 with the refill list open only a button that names the refill sends anything');
  await P.getByRole('checkbox', { name: 'timolol 0.5% OU twice a day' }).check();
  check((await P.getByTestId('call').innerText()).includes('Asthma') && await P.getByRole('button', { name: /^Refill in spite of the warning: timolol 0.5% OU twice a day: / }).isVisible(), 'P4 the drug check speaks beside the line');
  await shot(P, '7_refill_warning');
  await P.getByRole('checkbox', { name: 'timolol 0.5% OU twice a day' }).uncheck();
  await P.getByRole('checkbox', { name: 'latanoprost 0.005% OU at bedtime' }).check();
  await P.waitForTimeout(800);
  await P.getByRole('button', { name: /^Order latanoprost 0.005% OU at bedtime: / }).click();
  await P.getByTestId('answered-call').waitFor();
  const rx = (await api('/tasks', { token: T.tec })).filter((x) => x.patient_id === ada && x.kind === 'rx');
  check(rx.length === 1 && rx[0].title === 'Refill not sent electronically: latanoprost 0.005% OU at bedtime', 'P4 the refill is exactly the line on the list');
  await P.getByTestId('call-history').getByText('Refill: latanoprost').waitFor();
  check((await P.getByTestId('call-history').innerText()).includes('Refill: latanoprost 0.005% OU at bedtime'), 'P4 the call and its answer stand on the chart');
  // P11: ordered stands, seen from the next call too, until it is taken back by a press
  await P.reload();
  await P.getByTestId('call-history').waitFor();
  await P.getByRole('button', { name: 'Change the answer to “I need more of my drops”' }).click();
  await P.getByTestId('call').filter({ hasText: 'Your answer until now: refill ordered' }).waitFor();
  check(await P.getByRole('button', { name: /^Leave the answer as it is/ }).isVisible(), 'P11 after a reload the answer can still be changed, from the chart');
  await P.waitForTimeout(800);
  await P.getByRole('button', { name: /^Come this week: / }).click();
  await P.getByTestId('answered-call').filter({ hasText: 'come this week' }).waitFor();
  check((await api('/tasks', { token: T.tec })).filter((x) => x.patient_id === ada && x.kind === 'rx').length === 1, 'P11 another answer does not take the refill away');
  await call(ada, 'and when do I come');
  await P.goto(`${WEB}/patient?id=${ada}`);
  await P.getByTestId('ordered').waitFor();
  check((await P.getByTestId('ordered').innerText()).includes('latanoprost 0.005% OU at bedtime, not called in yet'), 'P11 the next call shows the refill that is ordered');
  await P.waitForTimeout(800);
  await shot(P, '11_refill_ordered');
  await P.getByRole('button', { name: /^Take it back: latanoprost/ }).click();
  await P.getByTestId('ordered').waitFor({ state: 'detached' });
  check((await api('/tasks', { token: T.tec })).filter((x) => x.patient_id === ada && x.kind === 'rx').length === 0, 'P11 taken back with one press');

  // P5
  const ben = await patient('Ben', 'Olsen'), b = await call(ben, 'new floaters today');
  await P.goto(`${WEB}/tasks`);
  await card('Olsen').waitFor();
  await P.waitForTimeout(800);
  await api(`/calls/${b}/answer`, { token: T.doc2, body: { answer: 'week' } });
  await P.getByRole('button', { name: `Come today: Ben Olsen${tag}` }).click();
  await P.getByText('Dr. Omar Kim has answered this call meanwhile').waitFor();
  await card('Olsen').waitFor({ state: 'detached' });
  check(await P.getByText('has answered this call meanwhile').isVisible(), 'P5 another doctor was faster: said, and nothing sent twice');
  const cy = await patient('Cy', 'Marsh'), k = await call(cy, 'flashes since noon');
  await P.goto(`${WEB}/tasks`);
  await card('Marsh').waitFor();
  await P.waitForTimeout(800);
  await P.getByRole('button', { name: `I will call: Cy Marsh${tag}` }).click();
  await P.getByRole('button', { name: `I have spoken with them: Cy Marsh${tag}` }).waitFor();
  check((await api('/calls', { token: T.desk })).some((c) => c.call_id === k), 'P5 "I will call" keeps the call open');
  await card('Marsh').getByLabel('A line for the patient, if you like').fill('Old floater.');
  await P.waitForTimeout(800);
  await P.getByRole('button', { name: `I have spoken with them: Cy Marsh${tag}` }).click();
  await P.getByTestId('answered-call').filter({ hasText: 'Marsh' }).waitFor().catch(async (x) => { console.log('the page showed: ' + (await P.innerText('main')).replace(/\s+/g, ' ').slice(0, 1500)); throw x; });
  check(!(await api('/calls', { token: T.desk })).some((c) => c.call_id === k), 'P5 spoken: it is over');

  // P6
  const dee = await patient('Dee', 'Novak'), provider = (await api('/providers', { token: T.desk })).find((x) => x.full_name === 'Dr. Lena Hart').user_id;
  await api('/appointments', { token: T.desk, body: { patient_id: dee, provider_id: provider, starts_at: new Date(Date.now() + 3 * 864e5).toISOString(), reason: 'sudden loss of vision left eye' } });
  await P.goto(`${WEB}/tasks`);
  await card('Novak').waitFor();
  check((await card('Novak').innerText()).includes('booked for') && await P.getByRole('button', { name: `The booking is fine: Dee Novak${tag}` }).isVisible(), 'P6 the reason of a booking reaches the doctor');
  await P.setViewportSize({ width: 820, height: 1180 });
  await shot(P, '8_ipad_tasks');
  check(await P.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'P6 nothing sticks out on an iPad');
  await P.setViewportSize({ width: 1440, height: 900 });

  // P8
  await P.goto(`${WEB}/tasks`);
  await card('Novak').waitFor();
  await P.waitForTimeout(800);
  await card('Novak').getByLabel('A line for the patient, if you like').fill('Come at two');
  const top = (await card('Novak').boundingBox()).y;
  const eve = await patient('Eve', 'Abbott'), e1 = await call(eve, 'sudden loss of vision');
  await P.evaluate(() => dispatchEvent(new Event('focus')));      // what happens every 20 seconds
  const bar = P.getByTestId('new-calls');
  await bar.waitFor();
  check((await card('Novak').boundingBox()).y === top, 'P8 the news stands at the bottom and pushes nothing away');
  check((await bar.innerText()).includes('New urgent call: Abbott' + tag) && await card('Abbott').count() === 0, 'P8 a new urgent call is said, and nothing moves under the doctor');
  await shot(P, '9_new_call_while_typing');
  await bar.getByRole('button', { name: 'Show' }).click();
  await card('Abbott').waitFor();
  check(await card('Novak').getByLabel('A line for the patient, if you like').inputValue() === 'Come at two' && top > 0, 'P8 the typed words are still there');
  await P.waitForTimeout(800);

  // P9: the answer arrives, the reply is lost, three times
  let cut = 0;
  await P.route('**/api/calls/*/answer', async (r) => { await r.fetch(); cut++; await r.abort(); });
  await P.getByRole('button', { name: `Come today: Eve Abbott${tag}` }).click();
  await P.getByText('it is not known yet whether this arrived').waitFor();
  check(cut === 2, 'P9 it is sent again by itself first');
  P.asked.length = 0;
  await P.getByRole('link', { name: 'Patients' }).first().click();
  await P.waitForURL((u) => u.pathname === '/patients');
  check(P.asked.length === 1 && P.asked[0].includes('not known yet whether your answer'), 'P9 leaving before it is known asks');
  await P.unroute('**/api/calls/*/answer');
  // the same, and then the doctor corrects it instead: the first one had arrived
  const gil = await patient('Gil', 'Sorel'), g1 = await call(gil, 'sudden loss of vision');
  await P.goto(`${WEB}/tasks`);
  await card('Sorel').waitFor();
  await P.waitForTimeout(800);
  await P.route('**/api/calls/*/answer', async (r) => { await r.fetch(); await r.abort(); });
  await P.getByRole('button', { name: `Come this week: Gil Sorel${tag}` }).click();
  await P.getByText('it is not known yet whether this arrived').waitFor();
  await P.unroute('**/api/calls/*/answer');
  await P.getByRole('button', { name: `Come today: Gil Sorel${tag}` }).click();
  await P.getByTestId('answered-call').filter({ hasText: 'Sorel' }).waitFor();
  const gils = (await api('/tasks', { token: T.desk })).filter((x) => x.patient_id === gil && x.kind === 'call');
  check(gils.length === 1 && gils[0].title === 'Call the patient: come today', 'P9 corrected after a lost reply: the last press counts');
  await P.getByTestId('answered-call').filter({ hasText: 'Sorel' }).waitFor();
  check((await api('/tasks', { token: T.desk })).filter((x) => x.patient_id === eve && x.kind === 'call').length === 1, 'P9 twice sent, one answer');
  check(await P.evaluate(() => document.activeElement?.dataset.testid) === 'answered-call', 'P9 the keyboard goes on from the answered line');
  const fay = await patient('Fay', 'Quill');
  await D.goto(`${WEB}/patient?id=${fay}`);
  const said = D.getByTestId('take-call').getByLabel('What do they say?'), wait = D.getByRole('button', { name: /^Can wait/ }), eye = D.getByRole('button', { name: 'Eye problem: put it first' });
  await said.fill('something about the left one');
  await D.waitForTimeout(600);
  check(await wait.isVisible() && await eye.isVisible() && await D.getByTestId('tell-now').count() === 0, 'P10 words the app does not know: the desk says which it is');
  await shot(D, '10_which');
  await eye.click();
  await D.getByTestId('waiting-call').waitFor();
  const f1 = (await api(`/calls?patient_id=${fay}`, { token: T.desk }))[0];
  check(f1.first && (await D.getByTestId('waiting-call').innerText()).includes('eye problem'), 'P10 "Eye problem" goes first');
  await api(`/calls/${f1.call_id}/answer`, { token: T.doc2, body: { answer: 'line', words: 'Use the drops twice.' } });
  await D.evaluate(() => dispatchEvent(new Event('focus')));
  await D.getByTestId('told-call').waitFor();
  check((await D.getByTestId('told-call').innerText()).includes('Dr. Omar Kim has answered: “Use the drops twice.”'), 'P10 the desk sees the answer on the page it is on');
  await said.fill('needs a new appointment');
  await wait.click();
  await D.getByText("On the doctors' list.").waitFor();
  const f2 = (await api(`/calls?patient_id=${fay}`, { token: T.desk }))[0];
  check(!f2.first, 'P10 "Can wait" does not go first');
  await api(`/calls/${f2.call_id}/answer`, { token: T.doc2, body: { answer: 'week' } });
  await D.route('**/calls/check', (r) => r.abort());
  await said.fill('cannot see since noon');   // the look while typing fails: the press alone must not make it wait
  await D.waitForTimeout(500);
  await wait.click();
  await D.getByText(/Put first because of: loss of vision/).waitFor();
  await D.unroute('**/calls/check');
  check(true, 'P10 bad words win over "Can wait", and the page says so');
  await api(`/calls/${(await api(`/calls?patient_id=${fay}`, { token: T.desk }))[0].call_id}/answer`, { token: T.doc2, body: { answer: 'today' } });
  await said.fill('a'.repeat(520));
  check(await D.getByText('Too long by 20 letters').isVisible() && await eye.isDisabled(), 'P10 a long text is said to be too long, never cut');
  await D.reload();
  await D.route('**/api/patients/*/calls', async (r) => { await r.fetch(); await r.abort(); });
  await D.getByTestId('take-call').getByLabel('What do they say?').fill('sees flashes');
  await D.getByRole('button', { name: 'Send to the doctor' }).click();
  await D.getByTestId('waiting-call').waitFor();
  await D.getByText("On top of the doctors' lists now").waitFor();
  check((await api(`/calls?patient_id=${fay}`, { token: T.desk })).filter((c) => c.said === 'sees flashes').length === 1 && await D.getByTestId('take-call').getByLabel('What do they say?').inputValue() === '', 'P9 the desk: every reply lost, still one call, and the page finds out that it arrived');
  await D.unroute('**/api/patients/*/calls');

  // P11: the desk's open form keeps its place and its words
  await D.goto(`${WEB}/tasks`);
  await D.getByRole('button', { name: `Patient told… Call the patient: come today, Gil Sorel${tag}` }).click();
  const form = D.locator('form').filter({ hasText: `Gil Sorel${tag}` });
  check(await form.isVisible(), 'P11 the form names the patient');
  await form.getByLabel(/What did you tell them/).fill('told the son, two o clock');
  const at = (await form.boundingBox()).y;
  await api(`/calls/${g1}/answer`, { token: T.doc, body: { answer: 'week', was: (await api(`/patients/${gil}`, { token: T.doc })).calls.find((c) => c.call_id === g1).answer_id } });
  await D.evaluate(() => dispatchEvent(new Event('focus')));
  await D.getByText('The tasks have changed').waitFor();
  check((await form.boundingBox()).y === at && await form.getByLabel(/What did you tell them/).inputValue() === 'told the son, two o clock', 'P11 a newer list waits while a form is open');
  await form.getByRole('button', { name: 'Patient told' }).click();
  await D.getByText('You had written: “told the son, two o clock”').waitFor();
  check((await api('/tasks', { token: T.desk })).some((x) => x.patient_id === gil && x.title === 'Call the patient: come this week'), 'P11 the old answer is not closed as told, the new one stands, the words are not lost');

  // P7
  await D.goto(`${WEB}/patient?id=${dee}`);
  await D.getByTestId('take-call').getByLabel('What do they say?').fill('eye pain');
  D.asked.length = 0;
  await D.getByRole('link', { name: 'Patients' }).first().click();
  await D.waitForURL((u) => u.pathname === '/patients');
  check(D.asked.length === 1 && D.asked[0].includes('not sent to the doctor yet'), 'P7 leaving with a typed call asks once');
  await D.goto(`${WEB}/patient?id=${dee}`);
  await D.getByRole('button', { name: 'Not this patient…' }).click();
  await D.getByLabel('Why does this call not belong here?').fill('booked for her sister');
  await D.getByRole('button', { name: 'Take it off' }).click();
  await D.getByTestId('waiting-call').waitFor({ state: 'detached' });
  check((await D.getByTestId('call-history').innerText()).includes('booked for her sister'), 'P7 taken off, and it stays on file with the reason');

  // P12
  const answered = P.getByTestId('answered-call'), line = (n) => card(n).getByLabel('A line for the patient, if you like'), settle = () => P.waitForTimeout(800), keyboard = (where) => P.waitForFunction((w) => !!document.activeElement?.closest(w), where, { timeout: 5000 }).then(() => true, () => false);
  const deskCalls = async (pid) => (await api('/tasks', { token: T.desk })).filter((x) => x.patient_id === pid && x.kind === 'call');
  const hal = await patient('Hal', 'Imber'), med = await api(`/patients/${hal}/medications`, { token: T.desk, body: { name: 'latanoprost 0.005%', eye: 'OU', sig: 'at bedtime' } });
  await api(`/patients/${hal}/medications`, { token: T.desk, body: { name: 'dorzolamide 2%', eye: 'OU', sig: 'twice a day' } });
  await P.goto(`${WEB}/patient?id=${hal}`);
  await P.getByTestId('doctor-chart').waitFor();
  await P.waitForTimeout(500);
  await call(hal, 'out of drops, eye itches');
  await P.evaluate(() => dispatchEvent(new Event('focus')));
  const one = P.getByTestId('call');
  await one.waitFor();
  check(true, 'P12 a call that comes while the chart of a patient without calls is open appears there');
  await settle();
  await P.getByRole('button', { name: /^Refill…/ }).click();
  await settle();
  await P.getByRole('button', { name: /^Back, no refill/ }).dblclick();
  await settle();
  check((await api(`/calls?patient_id=${hal}`, { token: T.doc })).length === 1 && (await deskCalls(hal)).length === 0, 'P12 a double tap on Back sends nothing');
  await P.getByRole('button', { name: /^Refill…/ }).click();
  await P.getByRole('checkbox', { name: 'latanoprost 0.005% OU at bedtime' }).check();
  await settle();
  await P.getByRole('button', { name: /, and come this week: / }).click();
  await answered.waitFor();
  check((await answered.innerText()).includes('come this week, refill ordered: latanoprost 0.005% OU at bedtime. The front desk tells the patient.'), 'P12 the answered line names the refill');
  await P.getByRole('button', { name: 'Change the answer for Hal Imber' + tag }).click();
  await one.waitFor();
  check((await one.innerText()).includes('Medicines') && (await one.innerText()).includes('dorzolamide 2% OU twice a day'), 'P12 changing an answer shows the medicines again');
  await settle();
  await P.getByRole('button', { name: /^Take it back: latanoprost/ }).click();
  await P.getByTestId('ordered').waitFor({ state: 'detached' });
  check(await keyboard('[data-testid=call]'), 'P12 after "Take it back" the keyboard is still on the card');
  await P.getByRole('button', { name: /^Leave the answer as it is/ }).click();
  check((await answered.innerText()).includes('come this week, this refill does not go out any more: latanoprost'), 'P12 and the answered line promises nothing any more');
  check((await deskCalls(hal)).some((t) => t.title === 'Tell the patient: the refill does not come'), 'P12 the desk hears it');
  // somebody else changes the answer while this doctor changes it too
  await P.getByRole('button', { name: 'Change the answer for Hal Imber' + tag }).click();
  await one.waitFor();
  const h1 = (await api(`/patients/${hal}`, { token: T.doc })).calls[0];
  await api(`/calls/${h1.call_id}/answer`, { token: T.doc2, body: { answer: 'line', words: 'Use tears.', was: h1.answer_id } });
  await settle();
  await P.getByRole('button', { name: /^Come today: Hal/ }).click();
  await one.getByText("Dr. Omar Kim's answer until now").waitFor();
  check(await one.getByRole('alert').filter({ hasText: 'has answered this call meanwhile' }).isVisible(), 'P12 changed by another doctor meanwhile: refused, and the card shows whose answer stands');
  await settle();
  await P.getByRole('button', { name: /^Come today: Hal/ }).click();
  await answered.filter({ hasText: 'come today' }).waitFor();
  check(true, 'P12 the second press answers what is there now');
  // the green line follows what becomes of its call
  const lia = await patient('Lia', 'Marek'); await api(`/patients/${lia}/medications`, { token: T.desk, body: { name: 'timolol 0.5%', eye: 'OU', sig: 'daily' } });
  const l1 = await call(lia, 'drops are empty');
  await P.goto(`${WEB}/tasks`);
  await card('Marek').waitFor();
  await settle();
  await P.route('**/api/calls/*/answer', async (r) => { await r.fetch(); await r.abort(); });
  await P.getByRole('button', { name: `Refill timolol 0.5% OU daily: Lia Marek${tag}` }).click();
  await P.getByText('If the refill has arrived, it stands until you take it back.').waitFor();
  await P.unroute('**/api/calls/*/answer');
  await P.getByRole('button', { name: `Come this week: Lia Marek${tag}` }).click();
  await answered.filter({ hasText: 'come this week, refill ordered: timolol 0.5% OU daily' }).waitFor();
  check(true, 'P12 corrected after a lost reply: the line names the refill that goes out all the same');
  const H = await open(tec);   // another technician is on the phone with the pharmacy: the form is open when the asthma is written down
  await H.goto(`${WEB}/tasks`);
  await H.locator('.qlist .li').filter({ hasText: `Marek${tag}` }).getByRole('button', { name: /^Done… Refill not sent electronically/ }).first().click();
  await H.locator('form input').first().fill('called in, CVS');
  await api(`/patients/${lia}/problems`, { token: T.tec, body: { description: 'Asthma', code: 'J45.909' } });
  await P.getByRole('button', { name: `Change the answer for Lia Marek${tag}` }).click();
  await P.getByTestId('ordered').filter({ hasText: 'bronchospasm' }).waitFor();
  const X = await open(tec);
  await X.goto(`${WEB}/tasks`);
  const warned = X.getByTestId('wait').filter({ hasText: 'bronchospasm' });
  await warned.waitFor();
  check((await warned.innerText()).startsWith('WAIT, ask the doctor before it is called in.'), 'P12 asthma written down after the order: said beside the refill, and to the technician who is to call it in');
  await shot(X, '14_technician_wait');
  await H.evaluate(() => dispatchEvent(new Event('focus')));
  await H.getByTestId('new-calls').filter({ hasText: 'WAIT, ask the doctor before it is called in.' }).filter({ hasText: 'bronchospasm' }).waitFor({ timeout: 40000 });
  check(await H.locator('form input').first().inputValue() === 'called in, CVS', 'P12 the asthma is written down while a technician closes the refill: the open form says WAIT, and keeps what was typed');
  await shot(H, '15_technician_wait_form');
  await P.getByRole('button', { name: /^Leave the answer as it is/ }).click();
  const l2 = (await api(`/calls?call_id=${l1}`, { token: T.doc }))[0];
  await api(`/calls/${l1}/answer`, { token: T.doc2, body: { answer: 'line', words: 'Use tears.', was: l2.answer_id } });
  await P.evaluate(() => dispatchEvent(new Event('focus')));
  await answered.filter({ hasText: 'Marek' }).waitFor({ state: 'detached' });
  check(true, 'P12 answered anew by another doctor: the old green line goes');
  // one refill, two calls: called in, the line of the second still says that it goes out
  const mia = await patient('Mia', 'Ostberg'); await api(`/patients/${mia}/medications`, { token: T.desk, body: { name: 'timolol 0.5%', eye: 'OU', sig: 'daily' } });
  const m1 = await call(mia, 'drops are empty'); await call(mia, 'when can I fetch my drops');
  await P.goto(`${WEB}/tasks`);
  await card('Ostberg').first().waitFor();
  const mm = (await api(`/calls?call_id=${m1}`, { token: T.doc2 }))[0].beside.medicines[0];
  await api(`/calls/${m1}/answer`, { token: T.doc2, body: { answer: 'refill', refills: [{ med_id: mm.med_id, line: mm.line }] } });
  await settle();
  await card('Ostberg').filter({ hasText: 'when can I fetch' }).getByRole('button', { name: /^Refill timolol/ }).click();
  await answered.filter({ hasText: 'Ostberg' }).waitFor();
  const mt = (await api('/tasks', { token: T.tec })).find((t) => t.patient_id === mia && t.title.startsWith('Refill'));
  await api(`/tasks/${mt.task_id}/done`, { token: T.tec, body: { resolution: 'called in, CVS' } });
  const looked = P.waitForResponse((r) => r.url().includes('calls?call_id='));
  await P.evaluate(() => dispatchEvent(new Event('focus')));
  await looked; await settle();
  check(/refill ordered: timolol/.test(await answered.filter({ hasText: 'Ostberg' }).innerText()), 'P12 called in under another call: the line does not say that it does not go out');
  // a take-back without a reply does not hold the list for good
  const ned = await patient('Ned', 'Palm'); await api(`/patients/${ned}/medications`, { token: T.desk, body: { name: 'timolol 0.5%', eye: 'OU', sig: 'daily' } });
  const n1 = await call(ned, 'drops are empty'), nm = (await api(`/calls?call_id=${n1}`, { token: T.doc2 }))[0].beside.medicines[0];
  await api(`/calls/${n1}/answer`, { token: T.doc2, body: { answer: 'refill', refills: [{ med_id: nm.med_id, line: nm.line }] } });
  await call(ned, 'and the glasses');
  await P.goto(`${WEB}/tasks`);
  await card('Palm').waitFor();
  await settle();
  await P.route('**/take-back', async (r) => { await r.fetch(); await r.abort(); });
  await card('Palm').getByRole('button', { name: /^Take it back/ }).click();
  await card('Palm').getByText('No answer from the server. If the refill still stands here').waitFor();
  await P.unroute('**/take-back');
  await card('Palm').getByRole('button', { name: /^Take it back/ }).waitFor({ state: 'detached' });   // the page looks it up right after the message
  check(await card('Palm').getByRole('button', { name: /^Take it back/ }).count() === 0, 'P12 taken back, the reply was lost: the card shows what the server knows');
  await call(await patient('Ole', 'Quade'), 'flashes since noon');
  await P.evaluate(() => dispatchEvent(new Event('focus')));
  await card('Quade').waitFor();
  check(true, 'P12 and new calls come onto the list');
  // the answer arrived, the reply did not, and the desk could not reach the patient: the card starts anew, the words stay and are asked about
  const ray = await patient('Ray', 'Sund'), r1 = await call(ray, 'flashes since noon');
  await P.goto(`${WEB}/tasks`);
  await line('Sund').fill('Bring the papers.');
  await settle();
  await P.route('**/api/calls/*/answer', async (r) => { await r.fetch(); await r.abort(); });
  await P.getByRole('button', { name: `Send only this line: Ray Sund${tag}` }).click();
  for (let k = 0; k < 40 && !(await deskCalls(ray)).length; k++) await P.waitForTimeout(100);
  await api(`/tasks/${(await deskCalls(ray))[0].task_id}/done`, { token: T.desk, body: { outcome: 'not-done', resolution: 'wrong number' } });
  await card('Sund').getByText('Asked again.').waitFor({ timeout: 30000 });
  await P.unroute('**/api/calls/*/answer');
  check(await card('Sund').getByText('not known yet whether this arrived').count() === 0 && await line('Sund').inputValue() === 'Bring the papers.', 'P12 arrived and asked again since: the old message is gone, the words are still there');
  P.asked.length = 0;
  await P.getByRole('link', { name: 'Patients' }).first().click();
  await P.waitForURL((u) => u.pathname === '/patients');
  check(P.asked.length === 1 && /not sent yet/.test(P.asked[0]), 'P12 and they are asked about before leaving');
  // a slow look at the green lines does not take away a newer one
  const sam = await patient('Sam', 'Tveit'); await call(sam, 'flashes since noon');
  await P.goto(`${WEB}/tasks`);
  await card('Tveit').waitFor();
  await settle();
  await P.getByRole('button', { name: `Come this week: Sam Tveit${tag}` }).click();
  await answered.filter({ hasText: 'Tveit' }).waitFor();
  let slow; const held = new Promise((go) => { slow = go; });
  await P.route(/calls\?call_id=/, async (r) => { if (!r.request().headers()['x-aetheris-background']) return r.continue(); const x = await r.fetch(); slow(); await new Promise((go) => setTimeout(go, 3500)); await r.fulfill({ response: x }); });
  await P.evaluate(() => dispatchEvent(new Event('focus')));
  await held;
  await P.getByRole('button', { name: `Change the answer for Sam Tveit${tag}` }).click();
  await card('Tveit').waitFor(); await settle();
  await P.getByRole('button', { name: `Come today: Sam Tveit${tag}` }).click();
  await answered.filter({ hasText: 'come today' }).filter({ hasText: 'Tveit' }).waitFor();
  await P.waitForTimeout(4000);
  check(await answered.filter({ hasText: 'come today' }).filter({ hasText: 'Tveit' }).count() === 1, 'P12 a slow look at the older answer leaves the new line alone');
  await P.unroute(/calls\?call_id=/);
  // the booking is fine, with a line
  const ivy = await patient('Ivy', 'Jarl');
  await api('/appointments', { token: T.desk, body: { patient_id: ivy, provider_id: provider, starts_at: new Date(Date.now() + 2 * 864e5).toISOString(), reason: 'sudden loss of vision right eye' } });
  await P.goto(`${WEB}/tasks`);
  await line('Jarl').fill('Stop the drops until then.');
  await settle();
  await P.getByRole('button', { name: `The booking is fine: Ivy Jarl${tag}` }).click();
  await answered.filter({ hasText: 'Jarl' }).waitFor();
  check((await deskCalls(ivy))[0].detail.includes('Stop the drops until then.') && (await answered.filter({ hasText: 'Jarl' }).innerText()).includes('The front desk tells the patient'), 'P12 words with "The booking is fine" reach the desk');
  // every reply lost: the page finds out by itself, and is not frozen
  const jo = await patient('Jo', 'Kettle'); await call(jo, 'flashes since noon');
  await P.goto(`${WEB}/tasks`);
  await line('Kettle').fill('Bring somebody who drives.');
  await settle();
  await P.route('**/api/calls/*/answer', async (r) => { await r.fetch(); await r.abort(); });
  await P.getByRole('button', { name: `Come today: Jo Kettle${tag}` }).click();
  await answered.filter({ hasText: 'Kettle' }).waitFor({ timeout: 25000 });
  check((await answered.filter({ hasText: 'Kettle' }).innerText()).includes('come today, “Bring somebody who drives.”'), 'P12 a lost reply: the page asks the server and finds the answer there');
  await P.unroute('**/api/calls/*/answer');
  P.asked.length = 0;
  await P.getByRole('link', { name: 'Patients' }).first().click();
  await P.waitForURL((u) => u.pathname === '/patients');
  check(P.asked.length === 0, 'P12 and nothing asks about it when leaving');
  // the same, but it never arrived and somebody else answers
  const kay = await patient('Kay', 'Lund'), k1 = await call(kay, 'flashes since noon');
  await P.goto(`${WEB}/tasks`);
  await line('Lund').fill('My words');
  await settle();
  await P.route('**/api/calls/*/answer', (r) => r.abort());
  await P.getByRole('button', { name: `Come today: Kay Lund${tag}` }).click();
  await P.getByText('it is not known yet whether this arrived').waitFor();
  check(await keyboard('[data-testid=call]'), 'P12 no answer from the server: the keyboard stays on the card');
  await P.unroute('**/api/calls/*/answer');
  await api(`/calls/${k1}/answer`, { token: T.doc2, body: { answer: 'week' } });
  await P.getByText('your answer did not arrive. Dr. Omar Kim has answered this call meanwhile (come this week). You had written: “My words”').waitFor({ timeout: 25000 });
  check(await card('Lund').count() === 0, 'P12 it had not arrived: said with the words, and the card goes');
  // "I will call" keeps the keyboard; many answered lines fold; a list that cannot be read is no failure of the answer
  for (const n of ['Moss', 'Nye', 'Orr']) await call(await patient('Lee', n), 'flashes since noon');
  await P.goto(`${WEB}/tasks`);
  await card('Orr').waitFor();
  await settle();
  await P.getByRole('button', { name: `I will call: Lee Moss${tag}` }).focus();
  await P.keyboard.press('Enter');
  await P.getByRole('button', { name: `I have spoken with them: Lee Moss${tag}` }).waitFor();
  check(await keyboard('[data-testid=calls]'), 'P12 after "I will call" the keyboard is still in the calls');
  await P.route('**/api/tasks', (r) => r.fulfill({ status: 500, body: '{}' }));
  for (const [n, b] of [['Moss', 'I have spoken with them'], ['Nye', 'Come today'], ['Orr', 'Come today']]) {
    // a list that arrives late (a slow machine) makes the page refuse the press, on purpose; then it asks for another one, and so does this
    const refused = card(n).getByText('so nothing was sent. Check the name and press again.');
    const press = async () => { await settle(); await P.getByRole('button', { name: `${b}: Lee ${n}${tag}` }).click(); };
    await press();
    const said = await Promise.race([refused.waitFor().then(() => true, () => false), card(n).waitFor({ state: 'detached' }).then(() => false, () => false)]);
    if (said) await press();
    await card(n).waitFor({ state: 'detached' });
  }
  await P.getByText('Could not refresh the tasks').waitFor();
  check(await P.getByText('1 more answered just now').isVisible() && await answered.filter({ hasText: 'Orr' }).isVisible(), 'P12 older answered lines fold away; a list that cannot be read again is said by itself');
  await P.unroute('**/api/tasks');
  await P.setViewportSize({ width: 820, height: 1180 });
  await P.goto(`${WEB}/tasks`);
  await call(kay, 'pain now');
  await card('Lund').waitFor({ timeout: 25000 });
  await line('Lund').fill('x');
  await call(jo, 'pain now');
  await P.evaluate(() => dispatchEvent(new Event('focus')));
  await bar.waitFor();
  const nb = await bar.boundingBox(), nav = await P.locator('.side').boundingBox();
  check(nb.y + nb.height <= nav.y, 'P12 iPad: the news stands above the menu');
  await shot(P, '12_ipad_news');
  await P.setViewportSize({ width: 1440, height: 900 });
  // the desk
  const pia = await patient('Pia', 'Quist');
  await D.goto(`${WEB}/patient?id=${pia}`);
  const pbox = D.getByTestId('take-call').getByLabel('What do they say?');
  await pbox.fill('w'.repeat(200) + ' eye pain');
  await pbox.press('Enter');
  await D.getByTestId('waiting-call').waitFor();
  await D.waitForTimeout(300);
  check(await D.evaluate(() => document.documentElement.scrollWidth <= innerWidth) && await pbox.evaluate((e) => e === document.activeElement), 'P12 a word without end sticks out nowhere, and the cursor is back in the box');
  await D.getByRole('button', { name: 'Not this patient…' }).click();
  await D.getByLabel('Why does this call not belong here?').fill('twice');
  const q1 = (await api(`/calls?patient_id=${pia}`, { token: T.desk }))[0].call_id;
  await api(`/calls/${q1}/answer`, { token: T.doc2, body: { answer: 'today' } });
  await D.getByRole('button', { name: 'Take it off' }).click();
  await D.getByText('this call was not taken off. a doctor has answered this call already').waitFor();
  check(true, 'P12 taking off a call a doctor has just answered is refused out loud');
  await call(pia, 'pain again');
  await D.goto(`${WEB}/tasks`);
  await D.getByRole('heading', { name: 'Calls that wait for a doctor' }).waitFor();
  check((await D.getByRole('button', { name: `Patient told… Call the patient: come today, Pia Quist${tag}` }).boundingBox()).y < (await D.getByRole('heading', { name: 'Calls that wait for a doctor' }).boundingBox()).y, "P12 the desk's own urgent tasks stand above the calls that wait for a doctor");
  await shot(D, '13_desk_tasks');

  // P13
  {
  // These steps book for today, at whatever hour the script runs: after closing time no free time is left (the form says so, or goes on to the next day), and the desk types one.
  let ahead = 5;      // minutes: every booking gets a time of its own
  const today = async () => {
    const at = D.locator('input[type=datetime-local]');
    await D.getByTestId('booked-then').filter({ hasNotText: 'Looking for' }).waitFor();
    const soon = await at.evaluate((e, minutes) => {
      const now = new Date(), day = now.toLocaleDateString('en-CA'), t = new Date(now.getTime() + minutes * 6e4);
      return e.value.slice(0, 10) === day && new Date(e.value) > now ? '' : `${day}T${t.toLocaleDateString('en-CA') === day ? t.toTimeString().slice(0, 5) : '23:59'}`;
    }, ahead += 5);
    if (soon) await at.fill(soon);
  };

  const rosa = await patient('Rosa', 'Vega'), c13 = await call(rosa, 'eye pain since this morning');
  await api(`/calls/${c13}/answer`, { token: T.doc2, body: { answer: 'today' } });
  await D.goto(`${WEB}/tasks`);
  const toBook = D.getByRole('button', { name: `Book Vega${tag}, Rosa` });
  await toBook.click();
  const why = D.getByLabel('Reason', { exact: true }), bookIt = D.locator('.card button.primary:text-is("Book")');
  await why.waitFor();
  await D.waitForFunction(() => { const b = [...document.querySelectorAll('.card button.primary')].find((x) => x.textContent === 'Book'); return b && !b.disabled; });
  check(D.url() === `${WEB}/schedule` && await D.getByRole('heading', { name: `Vega${tag}, Rosa` }).isVisible() && await why.inputValue() === 'eye pain since this morning'
    && (await D.getByLabel('Provider').locator('option:checked').innerText()).includes('Omar Kim') && (await D.locator('input[type=datetime-local]').inputValue()).slice(0, 10) === ago(0),
    'P13 "Book" on a "come today" call: patient, doctor, today and their words stand there; no number stays in the address');
  await shot(D, '14_book_from_call');
  await today();
  await bookIt.click();
  await D.locator('.msg', { hasText: 'The task to call them is closed.' }).waitFor();
  check((await api('/calls', { token: T.doc })).every((c) => c.call_id !== c13 || c.state !== 'waiting'), 'P13 one press books; the call is answered');
  await D.goto(`${WEB}/tasks`);
  await D.getByRole('heading', { name: 'Tasks' }).first().waitFor(); await D.waitForTimeout(600);
  check(await toBook.count() === 0, 'P13 the task to call them is gone with the booking');

  const sol = await patient('Sol', 'Hale'), who13 = async () => (await api('/calls', { token: T.doc })).find((c) => c.patient_id === sol);
  const openForm = async (pid, name) => {
    await D.goto(`${WEB}/schedule`);
    await D.click('button:has-text("+ Book appointment")');
    await D.locator('.picker input').first().fill(name);
    await D.locator('.picker .li', { hasText: name }).click();
    await why.waitFor();
    if (!await D.getByLabel('Provider').inputValue()) await D.getByLabel('Provider').selectOption({ index: 1 });
    await today();
  };
  const odd = D.getByRole('button', { name: 'Eye problem: put it first' }), later = D.getByRole('button', { name: 'Can wait (refill, booking, papers)' });
  await openForm(sol, 'Hale' + tag);
  await why.fill('glaucoma follow-up'); await D.waitForTimeout(900);
  check(await odd.count() === 0 && await bookIt.isVisible(), 'P13 an ordinary reason asks nothing');
  await why.fill('half of it is gone'); await odd.waitFor();
  check(await later.isVisible() && await bookIt.count() === 0, 'P13 a reason nobody has a word for gets the two buttons');
  await shot(D, '15_booking_reason_asked');
  await later.click(); await D.locator('.msg', { hasText: 'Booked Hale' }).waitFor();
  check(!await who13(), 'P13 "Can wait" books and calls nobody');
  const ofSol = async () => (await api(`/appointments?day=${ago(0)}`, { token: T.desk })).filter((a) => a.patient_id === sol).map((a) => a.appointment_id), calm = await ofSol();      // told apart by id: in the last minutes of a day both bookings stand at 23:59
  await openForm(sol, 'Hale' + tag);
  await why.fill('half of it is gone');
  await odd.click();
  await D.getByRole('button', { name: 'Book a second appointment' }).click();
  await D.locator('.msg', { hasText: 'The doctors see it now' }).waitFor();
  check((await who13())?.first && (await who13()).starts_at, 'P13 "Eye problem" stands first on the doctors\' list, also when a second booking was asked about');
  await D.route('**/calls/check', (r) => r.abort());
  await openForm(sol, 'Hale' + tag);
  await why.fill('annual exam'); await bookIt.click(); await odd.waitFor();
  check(true, 'P13 the check does not answer: it asks');
  await D.unroute('**/calls/check');
  // the same words of another patient, picked before the page asked again
  const ann = await patient('Ann', 'Birch'), ben = await patient('Ben', 'Croft');
  await api(`/patients/${ann}/treatments`, { token: T.tec, body: { name: 'Intravitreal injection', drug: 'aflibercept (Eylea)', eye: 'OD', done_on: ago(1) } });
  await openForm(ann, 'Birch' + tag);
  await why.fill('blurry vision'); await D.waitForTimeout(900);
  check(await odd.count() === 0, 'P13 treated yesterday: "blurry vision" goes to the doctors without a question');
  await D.getByRole('button', { name: 'Back', exact: true }).click();
  await D.locator('.picker input').first().fill('Croft' + tag); await D.locator('.picker .li', { hasText: 'Croft' + tag }).click();
  await why.fill('blurry vision'); await odd.waitFor();
  check(true, 'P13 the next patient with the same words is asked about');
  // a call that opens slowly does not take the place of what the desk has begun
  const cal = await patient('Cal', 'Drew'), c14 = await call(cal, 'eye pain');
  await api(`/calls/${c14}/answer`, { token: T.doc2, body: { answer: 'today' } });
  await D.goto(`${WEB}/tasks`);
  await D.route('**/api/calls?brief=true&call_id=*', async (r) => { await new Promise((ok) => setTimeout(ok, 2500)); await r.continue(); });
  await D.getByRole('button', { name: `Book Drew${tag}, Cal` }).click();
  await D.click('button:has-text("+ Book appointment")');
  await D.locator('.picker input').first().fill('Hale' + tag); await D.locator('.picker .li', { hasText: 'Hale' + tag }).click();
  await why.fill('glaucoma follow-up');
  await D.getByText('was slow to open, and you have started something else').waitFor();
  check(await D.getByRole('heading', { name: `Hale${tag}, Sol` }).isVisible() && await why.inputValue() === 'glaucoma follow-up', 'P13 a slow call leaves the form that is open alone');
  await D.unroute('**/api/calls?brief=true&call_id=*');
  // worse news typed into the form of a call: the page says what the server did
  await D.goto(`${WEB}/tasks`);
  await D.getByRole('button', { name: `Book Drew${tag}, Cal` }).click(); await why.waitFor();
  await today();
  await why.fill('half of it is gone now'); await odd.click();
  await D.locator('.msg', { hasText: 'The doctors see it now' }).waitFor();
  check((await api('/calls', { token: T.doc })).some((c) => c.patient_id === cal && c.said === 'half of it is gone now'), 'P13 worse news typed into the form of a call stands on the doctors\' list');
  // she is here: a visit, no longer a call; the patient who phoned stands above everybody with a booking today
  const nell = await patient('Nell', 'Nash');
  await call(nell, 'eye pain');
  let l13 = (await api('/calls', { token: T.doc })).map((c) => c.patient_id);
  check(l13.indexOf(nell) < l13.indexOf(sol), 'P13 who is on the phone stands above who is booked for today');
  await api(`/appointments/${(await ofSol()).find((a) => !calm.includes(a))}/check-in`, { token: T.desk, body: {} });
  await P.goto(`${WEB}/tasks`); await card('Nash').waitFor();
  check(await card('Hale').count() === 0, 'P13 checked in: off the list of calls');
  await shot(P, '16_doctor_list');
  }

  check(errs.length === 0, 'no page errors: ' + errs.join(' | '));
  await browser.close();
  console.log(`\n${count} checks passed`);
})().catch(async (e) => { console.error(e); if (SHOTS) for (const [n, p] of all.entries()) await p.screenshot({ path: `${SHOTS}/failed_${n}.png`, fullPage: true }).catch(() => {}); process.exit(1); });
