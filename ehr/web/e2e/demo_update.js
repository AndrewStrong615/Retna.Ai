// The public demo right after a new version was published: GitHub Pages lets a browser keep every page for ten minutes. With public/sw.js in control the
// browser must show the new page at once, still offline-capable, cut off from other sites, and through a redirect. No build needed. Run: node e2e/demo_update.js
const { chromium } = require('playwright');
const http = require('http'), fs = require('fs'), path = require('path');
const SW = fs.readFileSync(path.join(__dirname, '../public/sw.js'));
const check = (ok, what) => { if (!ok) throw new Error('FAILED: ' + what); console.log('ok   ' + what); };
let version = 'old', up = true, asked = 0;
const page = (w) => `<!doctype html><title>${w}</title><b>${version}</b><script>navigator.serviceWorker.register("/sw.js")</script>`;
const server = http.createServer((q, r) => {
  if (!up) return q.socket.destroy();
  const u = q.url.split('?')[0], kept = { 'cache-control': 'max-age=600', etag: `"${version}"` };
  if (u === '/sw.js') return r.writeHead(200, { 'content-type': 'text/javascript' }).end(SW);
  if (u === '/moved') return r.writeHead(301, { location: '/list' }).end();
  if (u !== '/' && u !== '/list') return r.writeHead(200, { 'content-type': 'application/json' }).end('{}');
  asked++;
  return q.headers['if-none-match'] === kept.etag ? r.writeHead(304, kept).end() : r.writeHead(200, { ...kept, 'content-type': 'text/html' }).end(page(u));
});
(async () => {
  await new Promise((f) => server.listen(0, f)); const B = `http://localhost:${server.address().port}`;
  const b = await chromium.launch(), p = await b.newPage(), says = () => p.innerText('b');
  try {
    await p.goto(B + '/list'); await p.evaluate(() => navigator.serviceWorker.ready); await p.waitForTimeout(300);
    await p.goto(B + '/list'); check(await p.evaluate(() => !!navigator.serviceWorker.controller), 'the helper script is in control');
    check(await says() === 'old' && await p.evaluate(() => crossOriginIsolated), 'the old version, cut off from other sites (the speech engine needs that)');
    version = 'new'; const n = asked;
    await p.goto(B + '/list'); check(await says() === 'new' && asked > n, 'a new version is published: the very next page is the new one, although the browser may keep the old one for ten minutes');
    await p.goto(B + '/moved?x=1'); check(await says() === 'new' && p.url() === B + '/list', 'a redirect still works');
    up = false; await p.goto(B + '/'); check(/old|new/.test(await says()), 'without a connection the start page still opens');
    console.log('ALL PASSED');
  } finally { await b.close(); server.close(); server.closeAllConnections(); }
})().catch((e) => { console.error(e); process.exit(1); });
