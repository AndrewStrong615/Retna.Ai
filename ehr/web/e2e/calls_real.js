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
  await P.getByTestId('answered-call').filter({ hasText: 'Marsh' }).waitFor();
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
  check(cut === 3, 'P9 it is sent again by itself first');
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
  check((await api('/tasks', { token: T.desk })).filter((x) => x.patient_id === eve && x.kind === 'call').length === 1, 'P9 three times sent, one answer');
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

  check(errs.length === 0, 'no page errors: ' + errs.join(' | '));
  await browser.close();
  console.log(`\n${count} checks passed`);
})().catch(async (e) => { console.error(e); if (SHOTS) for (const [n, p] of all.entries()) await p.screenshot({ path: `${SHOTS}/failed_${n}.png`, fullPage: true }).catch(() => {}); process.exit(1); });
