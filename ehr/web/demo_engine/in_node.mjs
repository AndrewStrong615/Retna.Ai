// The public demo's backend (lib/demo.ts with bridge.py) without a browser, for backend/tests/test_demo_engine.py: one request per line on stdin,
// [role, method, path, body], one answer per line on stdout, {status, json}. DEMO_PYTHON answers in place of Pyodide.
// node --experimental-transform-types demo_engine/in_node.mjs
import { spawn } from "node:child_process";
import { registerHooks } from "node:module";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
const here = (p) => fileURLToPath(new URL(p, import.meta.url));
registerHooks({ resolve: (s, c, next) => next(s.startsWith("@/") ? new URL(`../${s.slice(2)}.ts`, import.meta.url).href : s.startsWith(".") && !/\.\w+$/.test(s) ? s + ".ts" : s, c) });   // as the web app's imports
const soon = setTimeout; globalThis.setTimeout = (f) => soon(f, 0);   // the demo waits a little to feel like a network

const kept = {};
globalThis.localStorage = globalThis.sessionStorage = { getItem: (k) => kept[k] ?? null, setItem: (k, v) => { kept[k] = String(v); }, removeItem: (k) => { delete kept[k]; } };
globalThis.window = globalThis; globalThis.addEventListener = globalThis.dispatchEvent = () => {};
globalThis.Worker = class {
  constructor() {
    this.py = spawn(process.env.DEMO_PYTHON ?? "python3", ["-u", "-c", `
import json, sys, traceback
import bridge
for line in sys.stdin:
    d = json.loads(line)
    try: print(json.dumps({"id": d["id"], "result": json.loads(bridge.call(d["name"], d["visit"], d["body"]))}))
    except Exception as e: traceback.print_exc(); print(json.dumps({"id": d["id"], "error": repr(e)}))
`], { env: { ...process.env, PYTHONPATH: [here("."), here("../../backend")].join(":") }, stdio: ["pipe", "pipe", "inherit"] });
    createInterface({ input: this.py.stdout }).on("line", (l) => this.onmessage({ data: JSON.parse(l) }));
  }
  postMessage(m) { this.py.stdin.write(JSON.stringify(m) + "\n"); }
  terminate() { this.py.kill(); }
};
const { demoApi, KEY } = await import("../lib/demo.ts");
for await (const line of createInterface({ input: process.stdin })) {
  const asked = JSON.parse(line), out = await Promise.all((Array.isArray(asked[0]) ? asked : [asked]).map(answer));   // a list of calls: all at the same moment
  console.log(JSON.stringify(Array.isArray(asked[0]) ? out : out[0]));
}
process.exit(0);
async function answer([role, method, path, body]) {
  if (role === "store") { if (body) kept[KEY] = JSON.stringify(body); return { status: 200, json: JSON.parse(kept[KEY] ?? "null") }; }      // what this browser keeps, read or put there: a chart with a past
  const auth = `Bearer e30.${btoa(JSON.stringify({ sub: "u-" + role, role })).replace(/=+$/, "")}.demo`;
  try { return { status: 200, json: (await demoApi(path, method, body, auth)) ?? null }; } catch (e) { return { status: e.status ?? 599, json: { detail: e.detail ?? e.stack } }; }
}
