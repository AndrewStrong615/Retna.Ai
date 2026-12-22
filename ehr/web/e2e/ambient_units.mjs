// Fast checks (no browser, no server) of two pure pieces of the ambient screen, with a pretend microphone and speech worker:
//   node --experimental-transform-types e2e/ambient_units.mjs
// 1. lib/ambient/transcriber.ts: no words are lost or change speaker when the label changes, on Stop, or when the worker fails.
// 2. lib/encounter/model.ts addDictated: an eye is filled in only when the words name exactly one.
import assert from "node:assert/strict";
import { WhisperTranscriber } from "../lib/ambient/transcriber.ts";
import { addDictated } from "../lib/encounter/model.ts";

let mic, tick, worker, answer = () => "";
globalThis.window = { setInterval: (f) => { tick = f; return 1; } };
globalThis.clearInterval = () => {};
globalThis.AudioContext = class {
  sampleRate = 16000; destination = {};
  createScriptProcessor() { mic = { connect() {}, disconnect() {} }; return mic; }
  createMediaStreamSource() { return { connect() {} }; }
  async close() {}
};
globalThis.Worker = class {
  constructor() { worker = this; }
  postMessage(m) { if (m.audio) setTimeout(() => { const r = answer(m.audio); this.onmessage?.({ data: r === null ? { type: "error", message: "boom" } : { type: "text", id: m.id, text: r } }); }, 5); }
  terminate() {}
};
const stream = { getTracks: () => [] };
const say = (secs) => mic.onaudioprocess({ inputBuffer: { getChannelData: () => new Float32Array(16000 * secs) } });
const settle = () => new Promise((r) => setTimeout(r, 20));
async function begin(who) {
  const label = { now: who }, out = [];
  const t = new WhisperTranscriber("w", () => label.now);
  await t.start(stream, (s) => out.push(s), () => {});
  return { t, out, finals: () => out.filter((s) => s.final), label: (x) => { label.now = x; t.cut(); } };
}

const tests = {
  async "Stop right after a label change keeps the previous speaker's last words"() {
    answer = () => "start timolol twice a day";
    const r = await begin("physician");
    say(5); r.label("patient"); say(0.3); await r.t.flush();
    assert.deepEqual(r.finals().map((s) => [s.speaker, s.text]), [["physician", "start timolol twice a day"]]);
  },
  async "a failed speech worker: the words already shown become final under their own speaker"() {
    answer = () => "come back in two weeks";
    const r = await begin("physician");
    say(5); tick(); await settle();
    answer = () => null; say(1); tick(); await settle();          // the worker dies on the next pass
    await r.t.flush();
    assert.deepEqual(r.finals().map((s) => [s.speaker, s.text, s.end_ms]), [["physician", "come back in two weeks", 5000]]);
    answer = () => "my eye hurts"; r.label("patient"); r.t.resume(stream); say(3); await r.t.flush();
    assert.deepEqual(r.finals().slice(1).map((s) => [s.speaker, s.text, s.start_ms]), [["patient", "my eye hurts", 6000]]);
    assert.equal(new Set(r.finals().map((s) => s.id)).size, 2);
  },
  async "an empty last pass keeps the words shown, with the time they cover"() {
    answer = () => "lens is clear"; const r = await begin("physician");
    say(4); tick(); await settle(); say(4); answer = () => ""; await r.t.flush();
    assert.deepEqual(r.finals().map((s) => [s.text, s.start_ms, s.end_ms]), [["lens is clear", 0, 4000]]);
  },
  async "choosing the label that is already on does not split a sentence"() {
    answer = () => "one sentence"; const r = await begin("physician");
    say(3); r.label("physician"); say(3); await r.t.flush();
    assert.equal(r.finals().length, 1);
  },
  "an eye is filled in only when the words name exactly one"() {
    const eye = (said, field = "orders[oct]") => addDictated({ findings: {}, orders: [], follow_up: null },
      { kind: "uncertain", field, code: "not_in_draft", message: `Oct: an order was dictated ("${said}") but is not in the draft` }).orders[0].eye;
    for (const [said, want] of [["Get an OCT of the left macula.", "OS"], ["OCT of the right eye today.", "OD"], ["OCT both eyes.", "OU"], ["Let's get an OCT right away.", "NA"],
      ["Get an OCT of the left macula right away.", "OS"], ["Order the OCT of the right eye, sorry, left eye.", "NA"],
      ["Start timolol in the right eye and get an OCT of the left macula.", "NA"], ["We will schedule laser right after your left eye heals.", "OS"],
      ["Laser on the right before the left.", "NA"], ["On the right there is a tear, laser it.", "OD"]])
      assert.equal(eye(said), want, said);
    const two = addDictated({ findings: {}, orders: [], follow_up: null }, { kind: "uncertain", field: "orders[oct]", code: "not_in_draft",
      message: 'Oct: an order was dictated ("OCT of the right eye." and "OCT of the left eye.") but is not in the draft' }).orders;
    const missing = addDictated({ findings: {}, orders: [], follow_up: null }, { kind: "uncertain", field: "orders[oct]", code: "not_in_draft",
      message: 'Oct: an order for the left eye was dictated ("Order OCT OD. Also OS.") but is not in the draft' }).orders;
    assert.deepEqual(missing.map((o) => [o.title, o.eye]), [["Order OCT OD. Also OS.", "OS"]]);
    assert.deepEqual(two.map((o) => [o.title, o.eye]), [["OCT of the right eye.", "OD"], ["OCT of the left eye.", "OS"]]);
  },
};
let bad = 0;
for (const [name, f] of Object.entries(tests)) {
  try { await f(); console.log("ok  ", name); } catch (e) { bad++; console.log("FAIL", name, "\n", e.message); }
}
process.exit(bad ? 1 : 0);
