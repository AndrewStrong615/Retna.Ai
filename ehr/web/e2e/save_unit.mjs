// lib/api.ts's save() against a made-up server on a lossy line, with a clock of its own (no browser, no server, a few seconds): thousands of random sequences of
// presses, compared with what the person was told. Run: node e2e/save_unit.mjs [first seed] [last seed]; one seed alone prints what happened.
// Promises checked: every press gets an answer; a press after "saved" is never answered with the older entry; of changes to one thing, the last one that was told
// "saved" stands; nothing is stored twice without a word; nothing that was stored is called "not saved".
import fs from "node:fs";
import ts from "typescript";

const js = ts.transpileModule(fs.readFileSync(new URL("../lib/api.ts", import.meta.url), "utf8"), { compilerOptions: { module: "CommonJS", target: "ES2022" } }).outputText;
const random = (s) => () => { s = (s + 0x6d2b79f5) | 0; let t = Math.imul(s ^ (s >>> 15), 1 | s); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };

function world(R) {
  let now = 1e12, ids = 0, bad = 0;
  const timers = new Map(), saves = new Map(), stored = [], stands = {};
  const later = (f, ms = 0) => { timers.set(++ids, { at: now + Math.max(0, ms), id: ids, f }); return ids; }, wait = (ms) => new Promise((r) => later(r, ms));
  class Clock extends Date { static now() { return now; } }
  // the server: one number is carried out once (backend/app/saves.py)
  async function serve(method, path, body, number) {
    const mine = path.startsWith("/saves/") ? path.split("/")[2] : number, what = mine === number ? method + path + JSON.stringify(body ?? null) : "";
    for (let t = 0; saves.has(mine) && !saves.get(mine).done; t += 100) { if (t >= 1000) return [503, { detail: { code: "still_saving", message: "still at work" } }]; await wait(100); }
    const was = saves.get(mine);
    if (!what) { if (!was) saves.set(mine, { what, done: true }); return [200, { saved: !!was?.what }]; }
    if (was) return was.what === what ? [200, was.answer] : [409, { detail: { code: was.what ? "save_number_reused" : "save_given_up", message: "given up" } }];
    const row = { what, done: false }; saves.set(mine, row);
    await wait(R() < 0.1 ? 3000 + R() * 20000 : 50 + R() * 300);
    stored.push({ id: stored.length + 1, method, path, c: body.c, at: now }); stands[path] = body.c;
    Object.assign(row, { done: true, answer: { id: stored.length } }); return [200, row.answer];
  }
  const fetch = (url, init) => new Promise((yes, no) => {
    let over = false; const end = (f) => () => { if (!over) { over = true; f(); } };
    init.signal?.addEventListener("abort", end(() => no(new DOMException("gave up", "AbortError"))));
    const lost = R() < bad, how = R(), lag = () => (bad && R() < 0.2 ? 1000 + R() * 12000 : 20 + R() * 200), cut = end(() => no(new TypeError("Failed to fetch")));
    if (lost && how < 0.4) return void (how < 0.25 || later(cut, 50));                          // it never arrives: silent, or refused at once
    later(async () => {
      const [status, answer] = await serve(init.method, url.replace(/^\/api/, ""), init.body && JSON.parse(init.body), init.headers["X-Aetheris-Save"]);
      if (!lost) later(end(() => yes(new Response(JSON.stringify(answer), { status }))), lag()); else if (how > 0.7) later(cut, 10);      // it arrives, its answer does not
    }, lag());
  });
  const module = { exports: {} }, store = { getItem: () => null, setItem() {}, removeItem() {} };
  const need = (n) => (n === "./keys" ? { askLeave: () => true, leaveAnyway() {}, wouldLose: () => false } : n === "./tablock" ? { exclusive: (_, f) => f({ left: async () => 15000 }) } : {});
  new Function("module", "exports", "require", "process", "setTimeout", "clearTimeout", "Date", "fetch", "window", "location", "sessionStorage", "localStorage", "dispatchEvent", "document", "Math", js)(
    module, module.exports, need, { env: {} }, later, (id) => timers.delete(id), Clock, fetch, {}, { pathname: "/x" }, store, store, () => {}, { documentElement: { dataset: {} } }, Object.assign(Object.create(Math), { random: R }));      // the same seed, the same story
  return { api: module.exports.api, stored, stands, now: () => now, line: (b) => { bad = b; },
    async run(ms) {
      const until = now + ms;
      for (;;) {
        for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r));      // everything that can go on without the clock
        const next = [...timers.values()].sort((a, b) => a.at - b.at || a.id - b.id)[0];
        if (!next || next.at > until) break;
        timers.delete(next.id); now = Math.max(now, next.at); next.f();
      }
      now = until;
    } };
}

const told = (m) => (/did arrive after all|arrived when you saved/.test(m) ? "arrived" : /nothing new was sent/.test(m) ? "not sent" : /not known yet/.test(m) ? "not known" : m);
async function one(seed, print) {
  const R = random(seed), w = world(R), method = seed % 2 ? "POST" : "PUT", P = [], F = [], start = w.now(), contents = ["a", "b", "c"].slice(0, 1 + Math.floor(R() * 3));
  for (let i = 0, n = 3 + Math.floor(R() * 6); i < n; i++) {
    w.line([0, 0, 0.5, 0.9, 1][Math.floor(R() * 5)]);
    const p = { i, c: contents[Math.floor(R() * contents.length)], path: R() < 0.12 ? "/other" : "/r", at: w.now() }; P.push(p);
    w.api(p.path, { method, body: { c: p.c } }).then((r) => Object.assign(p, { said: "saved", id: r.id, t: w.now() }), (x) => Object.assign(p, { said: told(x.message), t: w.now() }));
    await w.run([50, 500, 2500, 9000, 30000, 70000, 200000][Math.floor(R() * 7)] * (0.5 + R()));
  }
  w.line(0); await w.run(1e6);
  for (const p of P) {
    if (!["saved", "arrived", "not known", "not sent"].includes(p.said)) F.push(`press ${p.i} was told: ${p.said}`);
    for (const o of P) if (o.i < p.i && o.said === "saved" && p.said === "saved" && o.t < p.at && o.id === p.id) F.push(`press ${p.i} was answered with what press ${o.i} had saved`);
  }
  for (const path of ["/r", "/other"]) {
    const L = P.filter((p) => p.path === path), rows = w.stored.filter((x) => x.path === path), last = L.at(-1);
    if (method === "PUT" && last?.said === "saved" && w.stands[path] !== last.c) F.push(`${path}: the last press ${last.c} was told "saved", ${w.stands[path]} stands`);
    // every entry belongs to a press that was told "saved", or somebody was told that it is not known, or that it did arrive
    const known = new Set(L.map((p) => p.id)), unsaid = rows.filter((x) => !known.has(x.id)).length, said = L.filter((p) => ["not known", "arrived"].includes(p.said)).length;
    if (unsaid > said) F.push(`${path}: ${unsaid} stored without a word`);
  }
  if (print) { for (const p of P) console.log(method, p.path, p.c, "pressed", Math.round(p.at - start), "told", p.said, "at", Math.round(p.t - start), p.id ?? ""); console.log(w.stored.map((x) => `${x.id} ${x.path} ${x.c} @${Math.round(x.at - start)}`).join("\n")); }
  return F;
}

process.on("unhandledRejection", (e) => { console.error(e); process.exit(1); });
const from = +(process.argv[2] ?? 0), to = +(process.argv[3] ?? from + (process.argv[2] ? 1 : 4000)), bad = [];
for (let s = from; s < to; s++) for (const f of await one(s, to - from === 1)) bad.push(`seed ${s}: ${f}`);
if (bad.length) { console.error(bad.slice(0, 20).join("\n")); console.error(`FAILED: ${bad.length} broken promises in ${to - from} sequences`); process.exit(1); }
console.log(`PASS save_unit: ${to - from} random sequences of presses on a lossy line`);
