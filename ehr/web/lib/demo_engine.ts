// Public demo only: asks the server's own Python, which runs beside the page in a worker (demo_engine/worker.js). There is no second, simpler note maker
// behind it: where it cannot run, the demo says so.
type Answer = { answer?: any; rows?: [string, any][]; status?: number; detail?: any };
export type EngineState = "off" | "loading" | "ready" | "broken";
export const NOT_KEPT = "DEMO: this browser cannot keep the demo's data (its storage is full or switched off). Whatever you do is gone when you leave this page.";
export let kept = true;
export const notKept = (no: boolean) => { if (kept === no) { kept = !no; dispatchEvent(new Event("demo-engine")); } };
export const NOT_HERE = "The demo's note maker and checks could not be started in this browser. Reload the page; if that does not help, use a current Chrome, Edge, Firefox or Safari.";

let worker: Worker | null = null, n = 0;
const waiting = new Map<number, { ok: (a: Answer) => void; no: (e: Error) => void }>();
export let engineState: EngineState = "off";
const tell = (s: EngineState) => { engineState = s; dispatchEvent(new Event("demo-engine")); };

function broken(why: string) {
  console.warn("demo engine:", why);
  worker?.terminate(); worker = null; tell("broken");   // the next question starts it again
  for (const w of waiting.values()) w.no(Object.assign(new Error(NOT_HERE), { status: 503 }));
  waiting.clear();
}
/** Starts it, so that the first question does not wait for the download. */
export function warm() {
  if (worker) return;
  try {
    worker = new Worker(`${process.env.NEXT_PUBLIC_BASE_PATH ?? ""}/engine/worker.js`, { type: "module" });
    worker.onerror = (e) => broken(e.message);
    worker.onmessage = ({ data: d }) => {
      if (d.ready) return tell("ready");
      if (d.broken) return broken(d.broken);
      const w = waiting.get(d.id); waiting.delete(d.id);
      if (d.error) { console.warn("demo engine:", d.error); w?.no(Object.assign(new Error("The demo cannot do this step."), { status: 500 })); } else w?.ok(d.result);
    };
  } catch (e) { broken(String(e)); }
}
export function engine(name: string, visit: object, body: unknown): Promise<Answer> {
  warm();
  if (engineState !== "ready" && worker) tell("loading");   // somebody waits for it: the banner says so
  return new Promise((ok, no) => {
    waiting.set(++n, { ok, no });
    if (worker) worker.postMessage({ id: n, name, visit: JSON.stringify(visit), body: JSON.stringify(body ?? {}) }); else broken("not started");
  });
}
