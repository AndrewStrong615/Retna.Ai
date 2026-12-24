// Speaking into the PUBLIC DEMO on an ordinary home line: a recorded, invented visit (e2e/speech/long.ogg) is the microphone, the speech files come in slowly, and no other website
// can be reached. Reported 2026-12-24: "it kept giving me weird percentages and never inputting anything" (100, 0, 43, 100 ... for 43 seconds, no word about the wait, and after Stop
// the box looked finished and empty). 1. one percentage that only rises, with words about the wait, also after Stop; 2. what was said meanwhile is written down; 3. every file is
// fetched once, and never again on the next page; 4. a microphone that gives no sound is said too; 5. an update of the demo keeps them. Run: E2E_BASE=<the demo's address> node e2e/demo_voice.js
const { chromium } = require('playwright');
const fs = require('fs'), http = require('http');
const SITE = new URL(process.env.E2E_BASE || 'http://localhost:8765/Retna.Ai'), RATE = 3e6;   // bytes a second for the speech files: about 30 seconds in all
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const MIC = (b64) => { navigator.mediaDevices.getUserMedia = async () => {
  const ctx = new AudioContext(), out = ctx.createMediaStreamDestination(), src = ctx.createBufferSource(); if (sessionStorage.muted) return out.stream;
  src.buffer = await ctx.decodeAudioData(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)).buffer);
  src.connect(out); src.start(); return out.stream; }; };

(async () => {
  const asked = []; let update = ''; let line = 0;   // the time at which the slow line is free again: all files share it
  const slow = http.createServer(async (q, s) => {
    const r = await fetch(SITE.origin + q.url, { redirect: 'manual' }), body = Buffer.concat([Buffer.from(await r.arrayBuffer()), Buffer.from(q.url.endsWith('/sw.js') ? update : '')]), speech = q.url.includes('/speech/');
    const head = Object.fromEntries([...r.headers].filter(([k]) => /content-type|location/.test(k)));
    if (head.location) head.location = head.location.replace(SITE.origin, '');
    s.writeHead(r.status, { ...head, 'content-length': body.length }); if (speech) asked.push(q.url);
    for (let i = 0; i < body.length && !s.destroyed; i += 65536) {
      if (speech) { line = Math.max(line, Date.now()) + 65536 / RATE * 1000; await new Promise((ok) => setTimeout(ok, line - Date.now())); }
      s.write(body.subarray(i, i + 65536));
    }
    s.end();
  });
  await new Promise((ok) => slow.listen(0, ok));
  const B = `http://localhost:${slow.address().port}${SITE.pathname.replace(/\/$/, '')}`;
  const browser = await chromium.launch({ proxy: { server: 'http://127.0.0.1:9', bypass: 'localhost' }, args: ['--autoplay-policy=no-user-gesture-required'] });
  const page = await (await browser.newContext({ viewport: { width: 1366, height: 900 }, permissions: ['microphone'] })).newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
  try {
    await page.addInitScript(MIC, fs.readFileSync(__dirname + '/speech/long.ogg').toString('base64'));
    await page.goto(B + '/'); await page.fill('input[autocomplete=username]', 'provider@demo.example'); await page.fill('input[type=password]', 'x'); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")'); await page.waitForURL(/worklist/);
    await page.locator('button:has-text("Synthetic")').first().click();
    const mic = page.getByTestId('dict-toggle'), wait = page.getByTestId('speech-loading'), box = page.locator('#tx'); await mic.waitFor();
    check(await page.evaluate(() => crossOriginIsolated), 'the demo may use more than one processor core for speech');
    await page.evaluate(() => { window.__seen = []; new MutationObserver(() => { const t = document.querySelector('[data-testid=speech-loading]')?.innerText; if (t && t !== window.__seen.at(-1)) window.__seen.push(t); }).observe(document.body, { subtree: true, childList: true, characterData: true }); });
    await mic.click(); await page.waitForTimeout(18000);
    check(/Getting speech ready: \d+%.*Keep talking/s.test(await wait.innerText()), 'while the files come in the page says so, and that talking is not lost');
    await mic.click();
    check(/What you said is kept.*Stay on this page/s.test(await wait.innerText()), 'after Stop it still says that the words are coming');
    await wait.waitFor({ state: 'detached', timeout: 90000 });
    await page.waitForFunction(() => /left eye[^]*(lashes|cornea)/i.test(document.querySelector('#tx').value), null, { timeout: 90000 });
    check(true, 'what was said before the files were there is written down: ' + (await box.inputValue()).slice(0, 90));
    const seen = (await page.evaluate(() => window.__seen)).map((t) => +(t.match(/(\d+)%/)?.[1] ?? NaN)).filter((n) => !Number.isNaN(n));
    check(seen.length > 20 && seen.every((n, i) => !i || n >= seen[i - 1]) && seen.at(-1) >= 95, `one percentage that only rises (${seen.length} steps, last ${seen.at(-1)})`);
    const big = asked.filter((u) => /\.(onnx|wasm)$/.test(u));
    check(big.length === 3 && new Set(big).size === 3, 'every big file was fetched once');
    check(!await page.getByTestId('speech-silent').count(), 'nobody was told that nothing is heard');
    const before = asked.length; await page.evaluate(() => { sessionStorage.muted = '1'; }); await page.reload(); await mic.waitFor(); await mic.click(); await page.locator('.rec-state', { hasText: 'Recording' }).waitFor({ timeout: 60000 });
    check(!asked.slice(before).some((u) => /\.(onnx|wasm)$/.test(u)), 'the next page takes them from this device');
    await page.getByTestId('speech-silent').waitFor({ timeout: 25000 }); check(true, 'a microphone without any sound: the page says that it hears nothing');
    // the next version of the demo: its service worker takes over when the last page is closed
    update = '\n// next version'; await page.evaluate(async () => { const r = await navigator.serviceWorker.getRegistration(); await r.update(); while (!r.waiting) await new Promise((ok) => setTimeout(ok, 100)); });
    const next = await page.context().newPage(); await page.close(); await next.goto('about:blank'); await next.goto(B + '/');
    await next.evaluate(async () => { let r; do { await new Promise((ok) => setTimeout(ok, 100)); r = await navigator.serviceWorker.getRegistration(); } while (r.waiting || r.active?.state !== 'activated'); });
    check(await next.evaluate(async () => { const c = await caches.open('transformers-cache'); return (await c.keys()).filter((q) => /\.onnx$/.test(q.url)).length; }) === 2, 'an update of the demo keeps the speech files');
    check(!errs.length, 'no script errors ' + errs.join(' | '));
  } catch (e) { const S = process.env.E2E_SHOTS || '/tmp/shots'; fs.mkdirSync(S, { recursive: true }); await page.screenshot({ path: S + '/demo_voice.png' }).catch(() => {}); console.log((await page.evaluate(() => window.__seen).catch(() => null) || []).slice(-12)); throw e; }
  finally { await browser.close(); slow.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
