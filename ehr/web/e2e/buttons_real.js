// Real-stack check: a button looks like a button. On every page, for every role, on a laptop and on a tablet, nothing that can be pressed is bare or underlined
// text: every <button> has a border or a fill, and a link that DOES something ("Open viewer", "Add scans") is drawn like a button (a.btn). Left as they are:
// the menu, tabs, rows of a list and names that open a chart. On a tablet a small button is at least 40 px high.
// Then the visit with a drafted note, its questions and the signing window. Synthetic patients only.
// Run: E2E_REBUILD=1 E2E_SCRIPTS=buttons_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const psql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
function own(role) {   // a fresh copy of a seeded account with a known TOTP secret
  if (!users[role]) {
    const email = `btn-${crypto.randomBytes(3).toString('hex')}-${role}@demo.example`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    psql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
    users[role] = email; secrets[email] = secret;
  }
  return users[role];
}
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
async function api(path, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + path, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${path} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
const apiLogin = async (role) => { const email = own(role), r = await api('/auth/login', { body: { email, password: PASSWORD } }); return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token; };

// what on this page can be pressed and does not look like it
const plain = (touch) => {
  const seen = (e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && e.getBoundingClientRect().width > 0, clear = (c) => c === 'transparent' || /^rgba\(.*, 0\)$/.test(c);
  const bare = (s) => (parseFloat(s.borderTopWidth) === 0 || clear(s.borderTopColor)) && clear(s.backgroundColor) && s.backgroundImage === 'none' && s.boxShadow === 'none';
  const NAV = '.side, [role=tab], .palette, .nmlink, .nc-name, [role=option]', ROW = '.tabs > button, button.li, a.li, .dxrow';   // a row of a list is the button itself: buttons inside a row are checked
  const DOES = /^(open|add|edit|show|hide|read|use|mark|print|download|remove|withdraw|correct|book|cancel|close|change|go to|back to|try|save|check|start|stop|note|prices|chart|full chart|look)\b/i;
  return [...document.querySelectorAll('button, a')].filter(seen).filter((e) => !e.closest(NAV) && !e.matches(ROW)).map((e) => {
    const s = getComputedStyle(e), text = (e.innerText.trim() || e.getAttribute('aria-label') || '').replace(/\s+/g, ' ').slice(0, 60), acts = e.tagName === 'BUTTON' || e.classList.contains('btn');
    const why = acts && bare(s) ? 'no border and no fill' : acts && s.textDecorationLine.includes('underline') ? 'underlined' : !acts && bare(s) && DOES.test(text) && !e.closest('.crumb') ? 'a link that acts, drawn as text'
      : touch && e.matches('button.link, a.btn, .mini, .acts button') && e.getBoundingClientRect().height < 39.5 ? `only ${Math.round(e.getBoundingClientRect().height)} px high` : '';
    const next = acts && e.nextElementSibling?.matches('button, a.btn') && seen(e.nextElementSibling) && e.nextElementSibling, a = e.getBoundingClientRect(), b = next && next.getBoundingClientRect();
    const glued = b && b.top < a.bottom && b.bottom > a.top && b.left - a.right < 3 && b.left >= a.left || b && b.top >= a.bottom && b.top - a.bottom < 2;
    return (why || glued) && `"${text}" (${e.tagName.toLowerCase()}.${e.className}): ${why || 'it touches the next button'}`; }).filter(Boolean);
};

(async () => {
  const desk = await apiLogin('frontdesk'), prov = await apiLogin('provider');
  const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Bea', last_name: 'Button' + crypto.randomBytes(3).toString('hex'), dob: '1948-07-19', insurance_payer_id: 'DEMO1', insurance_member_id: 'M7' } }), P = p.patient_id;
  const Q = (await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Bea', last_name: p.last_name, dob: '1948-07-19', insurance_payer_id: 'AETNA' } })).patient_id;      // a second chart of the same person
  await api(`/patients/${P}/allergies`, { token: prov, body: { substance: 'sulfa', reaction: 'rash' } });
  await api(`/patients/${P}/medications`, { token: prov, body: { name: 'latanoprost 0.005% both eyes at bedtime' } });
  const visit = async (transcript) => { const E = (await api('/encounters', { token: prov, body: { patient_id: P } })).encounter_id; if (transcript) await api(`/encounters/${E}/process`, { token: prov, body: { transcript } }); return E; };
  const NOTE = 'Cornea clear both eyes. Eylea or Avastin right eye today. Done without complication. Macular edema right eye. Assessment: wet macular degeneration right eye. Plan: stop latanoprost. Return in 4 weeks.';
  const drafts = { laptop: await visit(NOTE), tablet: await visit(NOTE) }, empty = await visit();
  const signed = psql(`SELECT encounter_id FROM encounters JOIN users u ON u.user_id = provider_id WHERE u.email = 'provider@demo.example' AND status IN ('signed', 'billed') ORDER BY encounters.created_at DESC LIMIT 1`);
  const PAGES = { provider: ['/worklist', '/tasks', '/patients', `/patient?id=${P}`, `/visit?id=${empty}`, `/visit?id=${empty}&view=classic`, `/visit?id=${drafts.laptop}&view=classic`, ...(signed ? [`/visit?id=${signed}`, `/summary?id=${signed}`] : []), '/sessions'],
    technician: ['/worklist', `/intake?id=${empty}`, `/patient?id=${P}`, '/tasks'], frontdesk: ['/schedule', '/patients', '/tasks', `/patient?id=${P}`, `/join?a=${P}&b=${Q}`, `/record?id=${P}`, '/balances', `/statement?id=${P}`], biller: ['/claims', '/claims/prices', '/tasks', '/balances', `/patient?id=${P}`], admin: ['/staff', '/bring', '/reports', '/balances', `/patient?id=${P}`] };
  const browser = await chromium.launch(), found = [];   // every page is looked at before the script says what is wrong
  try {
    for (const [size, width, height, touch] of [['laptop', 1366, 900, false], ['tablet', 834, 1194, true]]) await Promise.all(Object.entries(PAGES).map(async ([role, pages]) => {
      const ctx = await browser.newContext({ viewport: { width, height }, hasTouch: touch, isMobile: touch }), page = await ctx.newPage(), errs = [];
      page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
      await page.goto(WEB + '/'); const at = async (name) => { const l = await page.evaluate(plain, touch); if (l.length) await page.screenshot({ path: `${SHOTS}/buttons_${role}_${size}.png`, fullPage: true }).catch(() => {}); console.log(`${l.length ? 'BAD' : 'ok '} ${role}, ${size}, ${name}`); l.forEach((x) => found.push(`${role}, ${size}, ${name}: ${x}`)); };
      await page.fill('input[autocomplete=username]', own(role)); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
      await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[own(role)])); await at('sign-in'); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
      const go = async (url) => { await page.goto(WEB + url); await page.waitForLoadState('networkidle'); await page.evaluate(() => document.querySelectorAll('details').forEach((d) => { d.open = true; })); await page.waitForTimeout(250);
        const words = await page.locator('body').innerText(); check(words.length > 200 && !/not found|cannot reach/i.test(words), `${role}, ${size}: ${url.split('?')[0]} opened`); };
      for (const url of pages) { await go(url); await at(url.replace(/[0-9a-f-]{30,}/, '…')); }
      if (role === 'provider') {   // the note, its questions, and the signing window
        await go(`/visit?id=${drafts[size]}`);
        if (await visitScreen(page) === 'workspace') {
          await page.locator('[data-testid=review-item][data-open=true]').first().waitFor(); await at('a drafted note with its questions');
          for (const id of ['add-dictated', 'confirm-item', 'dx-offer']) for (let n = 0; n < 6; n++) { const all = page.locator('[data-testid=review-item][data-open=true], .dxpick').getByTestId(id), done = all.filter({ hasText: 'done today' }), b = await done.count() ? done : all; if (!await b.count() || (id === 'dx-offer' && n)) break; await b.first().click(); await page.waitForTimeout(150); }
          await page.getByText('Named in the dictation:').waitFor(); await at('the drugs that were named');
          await page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; }); await page.getByTestId('review-sign').click(); await page.getByTestId('sign-dialog').waitFor(); await page.waitForTimeout(1200);
          await page.screenshot({ path: `${SHOTS}/buttons_signing_${size}.png` }); await at('the signing window');
        }
      }
      check(!errs.length, `${role}, ${size}: no page error ${errs.join('; ')}`); await ctx.close();
    }));
  } finally { await browser.close(); }
  check(!found.length, `every button on every page looks like one${found.map((x) => '\n    ' + x).join('')}`);
})().catch((e) => { console.error(e.message || e); process.exit(1); });
