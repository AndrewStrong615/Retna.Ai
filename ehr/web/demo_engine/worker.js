// Runs the server's own Python for the public demo, next to the page (lib/demo_engine.ts asks, demo_engine/bridge.py answers). Everything it loads
// lies beside it (demo_files.mjs); nothing that is typed leaves the browser.
import { loadPyodide } from "./pyodide.mjs";

const ready = (async () => {
  const [py, zip] = await Promise.all([loadPyodide(), fetch(new URL("server.zip", import.meta.url), { cache: "no-cache" }).then((r) => { if (!r.ok) throw new Error(`server.zip: ${r.status}`); return r.arrayBuffer(); })]);
  py.unpackArchive(zip, "zip", { extractDir: "/srv" });
  py.runPython("import sys; sys.path.insert(0, '/srv')");
  return py.pyimport("bridge").call;
})();
ready.then(() => postMessage({ ready: true }), (e) => postMessage({ broken: String(e) }));
onmessage = async ({ data: { id, name, visit, body } }) => {
  try { postMessage({ id, result: JSON.parse((await ready)(name, visit, body)) }); } catch (e) { postMessage({ id, error: String(e) }); }
};
