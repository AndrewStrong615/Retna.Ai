// Public demo only: puts the server's own Python next to the page (public/engine/, not in git), so the demo makes its notes and asks its questions with
// backend/app itself (demo_engine/bridge.py). Python for the browser comes from node_modules/pyodide, pydantic from PyPI at the versions below, every file
// checked against its fingerprint. A build that cannot get them, or in which the server's code does not run in the browser's Python, fails.
import { createHash } from "node:crypto";
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url)), OUT = join(HERE, "public/engine"), KEEP = join(HERE, "node_modules/.cache/demo-engine"), APP = join(HERE, "../backend/app");
// The newest pydantic with a build for Pyodide's Python (there is none for the server's own version); tests/test_demo_engine.py and e2e/demo_visits.js hold the results against the server's.
const WHEELS = {
  "35/ea/a56b9fe5066f3537b7882f77e9c5dfb26d8c2eefdaed9b5fc73d57b4dc22/pydantic-2.14.1-py3-none-any.whl": "9195d967ec791692a04438115466764fb8b9a27b31f14a760437694f40d6b454",
  "10/08/21a3f237b264389f6219d053ee78fc1b5c2fd402c1b1cb2b6cb8b85f9834/pydantic_core-2.50.1-cp314-cp314-pyemscripten_2026_0_wasm32.whl": "99ba9bc2b8062ea0c326a990f7f00e6530c23579de66dd246e72c4cafef950a5",
  "99/91/8acff4f5e50511b911bbccb72b8628a49c68ce14148cd9f6431094859a90/annotated_types-0.8.0-py3-none-any.whl": "f072f4d804ea359e4eaf198b1af7a8b0943881a87f31bb764f8bf219bb9419e0",
  "de/0c/ea2544850a7c135e15033a5c7a8e7211136184b7ae63e2239d557c2b3019/typing_inspection-0.4.5-py3-none-any.whl": "bc210535442b39e1bf2805e0c7a17dfd6a4ace760c84c7f7d16245d23a6b1c39",
  "49/d3/b8441a820a491ddfc024b0b0cf0393375b75ea13866d9c66727e54c2fc80/typing_extensions-4.16.0-py3-none-any.whl": "481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8",
};
rmSync(OUT, { recursive: true, force: true });
if (process.env.NEXT_PUBLIC_DEMO !== "1") process.exit(0);

async function wheel(path, sum) {
  const at = join(KEEP, path.split("/").pop()), right = (b) => createHash("sha256").update(b).digest("hex") === sum;
  if (existsSync(at) && right(readFileSync(at))) return readFileSync(at);
  for (let go = 1; ; go++) try {
    const r = await fetch(`https://files.pythonhosted.org/packages/${path}`);
    if (!r.ok) throw new Error(`${r.status}`);
    const b = Buffer.from(await r.arrayBuffer());
    if (!right(b)) throw new Error("not the expected file");
    mkdirSync(KEEP, { recursive: true }); writeFileSync(at, b); return b;
  } catch (e) { if (go === 3) throw new Error(`demo engine: ${path} could not be fetched (${e.message})`); await new Promise((ok) => setTimeout(ok, 2000 * go)); }
}
const wheels = await Promise.all(Object.entries(WHEELS).map(([p, s]) => wheel(p, s)));
const { loadPyodide } = await import("pyodide");
const py = await loadPyodide();
py.runPython("import os; os.makedirs('/srv/app')");
for (const w of wheels) py.unpackArchive(new Uint8Array(w), "zip", { extractDir: "/srv" });
const add = (from, to) => { for (const f of readdirSync(from, { withFileTypes: true })) if (f.name !== "__pycache__") { if (f.isDirectory()) { py.FS.mkdir(`${to}/${f.name}`); add(join(from, f.name), `${to}/${f.name}`); } else py.FS.writeFile(`${to}/${f.name}`, readFileSync(join(from, f.name))); } };
add(APP, "/srv/app");
py.FS.writeFile("/srv/bridge.py", readFileSync(join(HERE, "demo_engine/bridge.py")));
// Compiled once here (the page would do it on every load), then tried: what cannot be imported here cannot be imported there.
py.runPython(`
import compileall, py_compile, sys, zipfile
assert compileall.compile_dir('/srv', quiet=1, legacy=True, ddir='/', invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
with zipfile.ZipFile('/server.zip', 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for folder, _, files in os.walk('/srv'):
        for f in sorted(files):
            if '__pycache__' not in folder and not f.endswith('.py') and '.dist-info' not in folder:
                z.write(os.path.join(folder, f), os.path.relpath(os.path.join(folder, f), '/srv'))
sys.path.insert(0, '/srv')
import bridge
`);
mkdirSync(OUT, { recursive: true });
writeFileSync(join(OUT, "server.zip"), py.FS.readFile("/server.zip"));
for (const f of ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"]) copyFileSync(join(HERE, "node_modules/pyodide", f), join(OUT, f));
copyFileSync(join(HERE, "demo_engine/worker.js"), join(OUT, "worker.js"));
console.log("demo engine: ready");
process.exit(0);   // Pyodide keeps the process open
