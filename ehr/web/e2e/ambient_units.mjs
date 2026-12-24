// Fast checks (no browser, no server) of two pure pieces of the ambient screen, with a pretend microphone and speech worker:
//   node --experimental-transform-types e2e/ambient_units.mjs
// 1. lib/ambient/transcriber.ts: no words are lost or change speaker when the label changes, on Stop, or when the worker fails.
// 2. lib/encounter/model.ts addDictated: an eye is filled in only when the words name exactly one.
import assert from "node:assert/strict";
import { WhisperTranscriber } from "../lib/ambient/transcriber.ts";
import { addDictated, addLabel, addWays, asksEye, dropDiagnosis, newerChart, planEnough, saidAll, writeRx } from "../lib/encounter/model.ts";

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
  "\"Remove\" on a diagnosis question takes off exactly the code it names"() {
    const n = { billing: { icd10_codes: [{ code: "H25.12", eye: "OS" }, { code: "H40.1120", eye: "OS" }, { code: "E11.9", eye: "NA" }] } };
    const left = (field) => dropDiagnosis(n, { field })?.note.billing.icd10_codes.map((d) => d.code);
    assert.deepEqual(left("diagnoses[h40.1120-os#1]"), ["H25.12", "E11.9"]);
    assert.deepEqual(left("diagnoses[e11.9-na#1]"), ["H25.12", "H40.1120"]);
    for (const f of ["diagnoses[h40.1120-od#1]", "diagnoses[h40.1120-os#2]", "lens_os", null]) assert.equal(left(f), undefined);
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
    assert.deepEqual(missing.map((o) => [o.title, o.eye]), [["Order OCT OD. Also OS", "OS"]]);
    assert.deepEqual(two.map((o) => [o.title, o.eye]), [["OCT of the right eye", "OD"], ["OCT of the left eye", "OS"]]);
  },
  "a lost prescription becomes a prescription line; a stopped or switched one stays words in the plan"() {
    const item = (said, what = "a prescription") => [{ findings: { plan_text: "Observe." }, orders: [], medications: [], follow_up: null },
      { kind: "uncertain", field: "medications[timolol]", code: "not_in_draft", message: `Timolol: ${what} was dictated (${said}) but is not in the draft` }];
    const add = (...a) => addDictated(...item(...a)), label = (...a) => addLabel(...item(...a));
    assert.equal(label('"Start timolol twice a day in the left eye."'), "Prescribe timolol, left eye: “Start timolol twice a day in the left eye.”");
    assert.equal(label('"Start timolol twice a day."'), "Prescribe timolol, no eye given: “Start timolol twice a day.”");
    assert.equal(label('"Stop timolol."', "a stopped medication"), "Add to plan text only");
    assert.equal(label('"Switch timolol to brimonidine twice a day."', "a medication"), "Add to plan text only");
    let n = add('"Start timolol twice a day in the left eye."');
    assert.deepEqual(n.medications, [{ name: "timolol", eye: "OS", sig: "Start timolol twice a day in the left eye." }]);
    assert.equal(n.findings.plan_text, "Observe.");
    assert.equal(add('"Start timolol twice a day."').medications[0].eye, "NA");
    for (const x of [add('"Stop timolol."', "a stopped medication"), add('"Switch timolol to brimonidine twice a day."', "a medication")]) {
      assert.equal(x.medications.length, 0); assert.match(x.findings.plan_text, /^Observe; .*timolol/);
    }
  },
  "a prescription written from the dictated words: the button says exactly what it files, and waits for a name, an eye and directions"() {
    const note = { findings: { plan_text: "Observe" }, orders: [], medications: [{ name: "a", eye: "OD", sig: "b" }] }, row = { name: " moxifloxacin ", eye: "NA", sig: "every hour\n around the clock ", words: "", said: "", pick: true };
    assert.deepEqual(writeRx(note, [row]), { label: "Prescribe: choose the eye first", note: null });
    const done = writeRx(note, [{ ...row, eye: "OD", pick: false }]);
    assert.equal(done.label, "Prescribe moxifloxacin, right eye: every hour around the clock");
    assert.deepEqual(done.note, { ...note, medications: [...note.medications, { name: "moxifloxacin", eye: "OD", sig: "every hour around the clock" }] });
    assert.equal(writeRx(note, [{ ...row, pick: false }]).label, "Prescribe moxifloxacin: every hour around the clock");      // a tablet
    for (const x of [{ name: " " }, { sig: "" }]) assert.equal(writeRx(note, [{ ...row, pick: false, ...x }]).note, null);
    // the advice of the same sentence goes into the plan, and the button says so
    const said = "Moxifloxacin every hour right eye but only if she can, shield at night.", item = { kind: "uncertain", field: "medications[moxifloxacin]", code: "not_in_draft", message: `X: a medication was dictated ("${said}") but is not in the draft`, write: [{ ...row, also: "shield at night" }] };
    const both = writeRx(note, [{ ...row, eye: "OD", pick: false }], item);
    assert.match(both.label, /in the plan: “shield at night”$/); assert.match(both.note.findings.plan_text, /^Observe; shield at night\.?$/i);
  },
  "a drug the server read: one button prescribes exactly the line it shows, the other files plan text, and an eye that was not said is asked for"() {
    const note = (plan_text = "") => ({ findings: { plan_text }, orders: [], medications: [], follow_up: null, billing: { procedures: [], icd10_codes: [], diagnostics: [], visit_code: {} } });
    const it = (said, rx, own) => ({ kind: "uncertain", field: "medications[x]", code: "not_in_draft", message: `X: a medication was dictated ("${said}") but is not in the draft`, rx: rx && [{ words: "", keeps: false, oral: false, also: "", ...rx }], own: [{ words: said, eye: "NA", also: "", ...own }] });
    const labels = (...a) => addWays(...a).map((w) => w.label);
    const moxi = it("Moxifloxacin every hour right eye around the clock.", { name: "moxifloxacin", eye: "OD", sig: "every hour around the clock" });
    assert.deepEqual(labels(note(), moxi), ["Prescribe moxifloxacin, right eye: every hour around the clock", "Add to plan text only"]);
    assert.deepEqual(addWays(note(), moxi)[0].note, { ...note(), medications: [{ name: "moxifloxacin", eye: "OD", sig: "every hour around the clock" }] });
    assert.deepEqual(addWays(note(), moxi)[1].note, note("Moxifloxacin every hour right eye around the clock."));
    assert.equal(asksEye(moxi), false);
    // the plan holds the words already: prescribe them, or keep them as text
    assert.deepEqual([labels(note("Moxifloxacin every hour right eye around the clock."), moxi), planEnough(note("Moxifloxacin every hour right eye around the clock."), moxi)], [["Prescribe moxifloxacin, right eye: every hour around the clock"], true]);
    // no eye said: Right / Left / Both on the card; the label and the line follow the pick; a tablet has no eye
    const pred = it("Prednisolone four times a day.", { name: "prednisolone", eye: "NA", sig: "four times a day" });
    assert.equal(asksEye(pred), true); assert.equal(labels(note(), pred)[0], "Prescribe prednisolone: choose the eye first"); assert.deepEqual(addWays(note(), pred).map((x) => !!x.wait), [true, false]);
    assert.equal(!!addWays(note(), pred, "", "OS")[0].wait, false);
    // a picked eye goes into the plan with the words, and the plan then holds them
    const text = addWays(note(), pred, "", "OS")[1];
    assert.deepEqual([text.label, text.note.findings.plan_text], ["Add to plan text only, left eye", "Prednisolone four times a day, left eye."]); assert.equal(planEnough(text.note, pred), true);
    // a server that reads the lines and sent none was not sure: only the words are offered
    const unsure = it("Start timolol twice a day right eye.", undefined, { eye: "OD" });
    assert.deepEqual(labels(note(), unsure), ["Add to plan text only"]); assert.equal(addWays(note(), unsure)[0].note.medications.length, 0);
    assert.equal(labels(note(), pred, "", "OS")[0], "Prescribe prednisolone, left eye: four times a day"); assert.equal(addWays(note(), pred, "", "OS")[0].note.medications[0].eye, "OS");
    const doxy = it("Doxycycline 100 mg twice a day.", { name: "doxycycline 100 mg", eye: "NA", sig: "twice a day", oral: true });
    assert.equal(asksEye(doxy), false); assert.equal(labels(note(), doxy, "", "OS")[0], "Prescribe doxycycline 100 mg: twice a day");
    // advice of the same sentence that nobody else asks about goes into the plan with either press, once, and the button says so
    const tears = it("Artificial tears four times a day both eyes, warm compresses twice a day.", { name: "artificial tears", eye: "OU", sig: "four times a day", also: "warm compresses twice a day" });
    const [a, b] = addWays(note("Observe."), tears);
    assert.equal(a.label, "Prescribe artificial tears, both eyes: four times a day · in the plan: “warm compresses twice a day”"); assert.equal(a.note.findings.plan_text, "Observe; warm compresses twice a day.");
    assert.deepEqual([b.label, b.note.findings.plan_text], ["Add to plan text only", "Observe; Artificial tears four times a day both eyes, warm compresses twice a day."]);
    assert.equal(labels(note("Artificial tears four times a day both eyes, warm compresses twice a day."), tears)[0], "Prescribe artificial tears, both eyes: four times a day");
    // the plan holds the item's words but not the advice: not "enough" yet, and only what is missing is added
    const half = note("Artificial tears four times a day both eyes.");
    const own = { ...tears, own: [{ words: "Artificial tears four times a day both eyes", eye: "OU", also: "warm compresses twice a day" }] };
    assert.equal(planEnough(half, own), false); assert.equal(addWays(half, own)[1].note.findings.plan_text, "Artificial tears four times a day both eyes; warm compresses twice a day.");
    assert.equal(planEnough(addWays(half, own)[1].note, own), true);
    // two drugs of one sentence bring the same advice: it is written once, also when one of them brings more
    const two = it("x", { name: "moxifloxacin", eye: "OD", sig: "every hour", also: "warm compresses twice a day, call if worse or vision drops" });
    assert.equal(addWays(half.findings && addWays(half, own)[1].note, two)[0].note.findings.plan_text, "Artificial tears four times a day both eyes; warm compresses twice a day; call if worse or vision drops.");
    assert.equal(addWays(note("Redness, pain or vision loss discussed."), it("x", { name: "moxifloxacin", eye: "OD", sig: "every hour", also: "call if there is redness, pain or vision loss" }))[0].note.findings.plan_text, "Redness, pain or vision loss discussed; call if there is redness, pain or vision loss.");
    // speech without full stops: only the item's own words
    const long = it("She had an episode in the right eye, cornea OS clear, assessment, uveitis, plan, cyclopentolate twice a day left eye, labs.", undefined, { words: "cyclopentolate twice a day left eye", eye: "OS" });
    assert.deepEqual([labels(note(), long), addWays(note(), long)[0].note.findings.plan_text], [["Add to plan text only"], "cyclopentolate twice a day left eye"]);
    const labs = { ...long, field: "orders[blood tests]", own: [{ words: "labs", eye: "NA" }] };
    assert.deepEqual(addDictated(note(), labs).orders, [{ kind: "test", title: "labs", eye: "NA" }]);
  },
  "a treatment beside another one: the eye in its own words, unless something behind it may correct it"() {
    const said = "Panretinal laser completed in the left eye today, 800 spots, and Avastin injected in the right eye, both tolerated well.";
    const n = { findings: {}, orders: [], medications: [], billing: { procedures: [] } }, i = { kind: "uncertain", field: "procedures[intravitreal injection]", code: "not_in_draft", message: `X: a procedure was dictated ("${said}") but is not in the draft`, own: [{ words: "Avastin injected in the right eye, both tolerated well.", eye: "OD" }] };
    assert.equal(asksEye(i), false); assert.ok(addWays(n, i, said).some((w) => w.label === "Intravitreal injection done today, right eye"));
    for (const after of [" Correction, left eye.", " Sorry, the other eye.", " Left eye."]) assert.equal(asksEye(i, said + after), true, after);
    assert.equal(asksEye({ ...i, own: undefined }, said), true);
    assert.equal(asksEye({ ...i, message: i.message.replace("800 spots", "sorry, right eye") }, said), true);
    const [w] = addWays(n, { ...i, own: undefined }, said, "OS"); assert.match(w.label, /left eye$/);
  },
  "a treatment the draft missed: done today or still to be done, each button says exactly what it files"() {
    const note = (over = {}) => ({ findings: { plan_text: "" }, orders: [], medications: [], follow_up: null, billing: { visit_code: {}, procedures: [], diagnostics: [], icd10_codes: [] }, ...over });
    const it = (said, name = "intravitreal injection") => ({ kind: "uncertain", field: `procedures[${name}]`, code: "not_in_draft", message: `X: a procedure was dictated (${said}) but is not in the draft` });
    const labels = (said, name, n = note()) => addWays(n, it(`"${said}"`, name)).map((w) => w.label);
    const DONE = "Intravitreal injection done today, right eye", LATER = "To be done: order, right eye";
    // what each press files, and nothing else
    const [done, later] = addWays(note(), it('"Plan: Avastin right eye today."'));
    assert.deepEqual([done.label, later.label], [DONE, LATER]);
    assert.deepEqual(done.note, note({ billing: { ...note().billing, procedures: [{ code: "67028", description: "Intravitreal injection", modifiers: ["RT"] }] } }));
    assert.deepEqual(later.note, note({ orders: [{ kind: "procedure", title: "Avastin right eye today", eye: "OD" }] }));
    // the words only decide which one stands first: both are always there
    for (const said of ["Avastin injected right eye.", "Eylea OD today, return 4 weeks.", "Plan, Avastin OD today, schedule a visual field.", "Eylea given in the right eye today."]) assert.deepEqual(labels(said), [DONE, LATER], said);
    for (const said of ["Plan: Avastin right eye.", "Avastin right eye next week.", "Will inject the right eye.", "OCT done today, Avastin right eye next week."]) assert.deepEqual(labels(said), [LATER, DONE], said);
    // "done" stands first only when nothing in its own part of the sentence is unknown and nothing around it speaks against it
    const first = (said, name, t) => { const [w] = addWays(note(), it(`"${said}"`, name), t); return /^To be/.test(w.label) ? "later" : "done"; };
    for (const [said, name] of [["Avastin right eye today."], ["Injection given right eye."], ["Eylea 2 mg injected right eye today, lid speculum placed, betadine, tolerated well."], ["YAG capsulotomy performed right eye today.", "YAG capsulotomy"], ["Cataract surgery right eye done today.", "cataract surgery"]]) assert.equal(first(said, name), "done", said);
    for (const [said, after] of [["Eylea today right eye, but she has a stye, so next week instead."], ["Eylea injection today right eye, blood pressure too high, will reschedule."], ["Eylea OD today, needle phobia, observed instead."], ["Eylea today right eye, consent pending."], ["Eylea today right eye.", " Patient declined."],
      ["Eylea injection today right eye.", " We did not do it because of the stye."], ["Eylea injection right eye today.", " Rescheduled because of blepharitis."], ["Eylea injected right eye, doing well today."], ["Avastin given right eye, returns today with less fluid."], ["Interval history: Avastin given left eye."]])
      assert.equal(first(said, undefined, "Wet AMD. " + said + (after ?? "")), "later", said);
    for (const [said, name] of [["Consent signed today for cataract surgery right eye.", "cataract surgery"], ["Discussed cataract surgery left eye today, she wants to proceed.", "cataract surgery"], ["Cataract surgery right eye done yesterday, vision 20/40 today.", "cataract surgery"],
      ["Biometry done today for cataract surgery left eye.", "cataract surgery"], ["YAG capsulotomy left eye approved today by insurance.", "YAG capsulotomy"], ["Focal laser discussed today right eye.", "laser photocoagulation"], ["Holding Eylea today right eye because the macula is dry."],
      ["Avastin today cancelled because of the conjunctivitis right eye."], ["Dr. Lee injected Avastin right eye last Friday, today no pain."], ["Eylea right eye: today she is at week 8, macula dry, observe."], ["Avastin right eye."], ["We will inject the right eye today."]]) assert.equal(first(said, name), "later", said);
    // an eye corrected in the next sentence, or a patient who left, is no eye
    for (const [said, after, want] of [["Eylea in the right eye today.", " Correction, left eye. Return in 6 weeks.", "eye to choose"], ["Eylea in the right eye today.", " Oops, the left eye.", "eye to choose"], ["Eylea in the right eye today.", " Left.", "eye to choose"],
      ["Eylea in the right eye today.", " That should be left eye.", "eye to choose"], ["Eylea in the right eye today.", " Tolerated well. Sorry, left eye.", "eye to choose"], ["Eylea in the right eye today.", " I said right, it was left.", "eye to choose"], ["Eylea in the right eye today.", " My mistake, left eye.", "eye to choose"], ["Eylea in the right eye today.", " That was left eye.", "eye to choose"], ...["Wait, left eye.", "Actually, left eye.", "Excuse me, left eye.", "That's left eye.", "It's the left eye.", "No wait, we did the left eye.", "Um, no, left eye today.", "Tolerated well. No wait, left.", "Tolerated well. Left eye, not right.", "I got that backwards, left eye."].map((x) => ["Eylea in the right eye today.", " " + x, "eye to choose"]),
      ["Eylea in both eyes today.", " Only the right eye.", "eye to choose"], ["Eylea in the right eye today.", " Left eye cornea clear.", "right eye"], ["Eylea in the right eye today.", " The left, not the right.", "eye to choose"],
      ["Eylea in the right eye today.", " Left eye stable.", "right eye"], ["Eylea in the right eye today.", " Observe left eye.", "right eye"], ["Eylea in the right eye today.", " Left eye is stable and dry, no treatment needed there.", "right eye"], ["Eylea given today, patient left in good condition.", "", "eye to choose"], ["Eylea right eye today, she left with her daughter.", "", "right eye"]])
      assert.equal(addWays(note(), it(`"${said}"`), "Wet AMD. " + said + after)[0].label, "Intravitreal injection done today, " + want, said + after);
    // the code: the drug wins over the lid speculum and the numbing, a retinal tear is no focal laser, "YAG" is not always a capsulotomy
    const slt = "SLT right eye today, left eye next month.", did = addWays(note(), { ...it(`"${slt}"`, "selective laser trabeculoplasty"), own: [{ words: slt, eye: "OD" }] }).find((w) => /done today/.test(w.label));
    assert.match(did.label, /right eye · in the plan: “SLT right eye today, left eye next month/); assert.match(did.note.findings.plan_text, /left eye next month/);      // the other eye's date is not lost with the code
    const what = (said, name) => addWays(note(), it(`"${said}"`, name)).map((w) => w.label).find((l) => !/^To be/.test(l)).split(" done today")[0];
    for (const [said, name, want] of [["Avastin given right eye today after subconjunctival lidocaine.", , "Intravitreal injection"], ["CNV lesion left eye active, Eylea today.", , "Intravitreal injection"], ["Avastin injected into the subconjunctival space right eye today.", , "Subconjunctival injection"], ["Focal laser photocoagulation performed left eye today, prior PRP.", "laser photocoagulation", "Focal laser"], ["Intracameral injection of moxifloxacin today.", , "Done today: add to plan text only"], ["Insulin injection this morning.", , "Done today: add to plan text only"],
      ["Laser retinopexy around the focal retinal tear left eye done today.", "laser photocoagulation", "Done today: add to plan text only"], ["YAG peripheral iridotomy right eye done today.", "YAG capsulotomy", "Laser iridotomy (YAG)"], ["YAG laser vitreolysis today.", "YAG capsulotomy", "Done today: add to plan text only"]]) assert.equal(what(said, name), want, said);
    // no sure eye: none is filled in, the code list asks for it
    assert.deepEqual(addWays(note(), it('"Avastin today, right eye, sorry, left eye."'))[0], { label: "Intravitreal injection done today, eye to choose", note: note({ billing: { ...note().billing, procedures: [{ code: "67028", description: "Intravitreal injection", modifiers: [] }] } }) });
    // the item's own name decides what was done, not another treatment in the same sentence
    assert.equal(labels("Wet AMD OS, prior cataract surgery OU, inject today.")[0], "Intravitreal injection done today, eye to choose");
    assert.equal(labels("SLT right eye done today.", "selective laser trabeculoplasty")[0], "Laser trabeculoplasty (SLT) done today, right eye");
    assert.equal(labels("PRP right eye done today.", "laser photocoagulation")[0], "Panretinal laser (PRP) done today, right eye");
    // nothing we have a code for: the words go into the plan, never a wrong code
    for (const [said, name] of [["Kenalog injected into the right lower lid today."], ["Laser retinopexy right eye done today.", "laser photocoagulation"], ["Foreign body removed right eye today.", "foreign body removal"]]) assert.deepEqual(labels(said, name), ["Done today: add to plan text only", LATER], said);
    // a code that stands there already is not filed twice
    const has = note({ billing: { ...note().billing, procedures: [{ code: "67028", description: "Intravitreal injection", modifiers: ["RT"] }] } });
    assert.equal(addWays(has, it('"Avastin right eye today."'))[0].note.billing.procedures.length, 1);
    // one item, two sentences: one eye today, the other later
    const two = addWays(note(), it('"Avastin right eye today." and "Avastin left eye next week."'))[0];
    assert.equal(two.label, `${DONE} · To be done: order, left eye`);
    assert.deepEqual([two.note.billing.procedures.length, two.note.orders.map((o) => o.eye)], [1, ["OS"]]);
  },
  "a sentence the plan holds is not written a second time, and an order carries no heading"() {
    const n = (plan_text) => ({ findings: { plan_text }, orders: [], medications: [], follow_up: null, billing: { procedures: [] } });
    const stop = { kind: "uncertain", field: "medications[timolol]", code: "not_in_draft", message: 'Timolol: a stopped medication was dictated ("Plan: Stop timolol.") but is not in the draft' };
    assert.equal(addDictated(n("Observe."), stop).findings.plan_text, "Observe; Stop timolol.");
    assert.equal(addDictated(n("Stop timolol; return in 3 months."), stop), null); assert.equal(planEnough(n("Stop timolol; return in 3 months."), stop), true);
    for (const plan of ["", "Do not stop timolol.", "Stop timolol 0.25% only.", "Stop. Timolol.", "Refused\nStop timolol.", "Stop timolol?"]) assert.equal(planEnough(n(plan), stop), false, plan);
    assert.equal(planEnough(n("Stop timolol 0.5%; tears."), { ...stop, message: stop.message.replace("Plan: Stop timolol.", "Assessment, dry eye, plan, stop timolol 0.5%.") }), true);
    // what stood in front of a spoken ", plan," is not in the plan
    for (const said of ["Assessment: glaucoma both eyes. Stop timolol both eyes, plan, visual field and recheck.", "Assessment, glaucoma, stop timolol, plan, visual field and recheck.", "Stop the Cosopt, plan, visual field and recheck."]) assert.equal(planEnough(n("visual field and recheck."), { ...stop, message: stop.message.replace("Plan: Stop timolol.", said) }), false, said);
    const order = { ...stop, field: "orders[oct]", message: 'Oct: an order was dictated ("Plan: OCT macula both eyes.") but is not in the draft' };
    assert.deepEqual(addDictated(n("OCT macula both eyes."), order).orders, [{ kind: "imaging", title: "OCT macula both eyes", eye: "OU" }]);
    assert.equal(planEnough(n("OCT macula both eyes."), order), false);      // an order is work for somebody: the plan alone is not enough
  },
  "why the patient came is no advice for the plan": () => {
    const note = { findings: { plan_text: "" }, orders: [], medications: [], follow_up: null, billing: { procedures: [], icd10_codes: [], diagnostics: [], visit_code: {} } };
    const slt = (also) => ({ kind: "uncertain", field: "procedures[slt]", code: "not_in_draft", message: 'SLT: a procedure was dictated ("SLT performed left eye today.") but is not in the draft', own: [{ words: "SLT performed left eye today", eye: "OS", also }] });
    for (const why of ["Here for laser", "here for her injection", "She is here today for a YAG laser"]) assert.deepEqual([addWays(note, slt(why))[0].label, addWays(note, slt(why))[0].note.findings.plan_text], ["Laser trabeculoplasty (SLT) done today, left eye", ""], why);
    assert.equal(addWays(note, slt("Here for laser, call if worse"))[0].note.findings.plan_text, "call if worse.");
    for (const keep of ["fellow eye next month, here for a second injection", "Back for laser right eye in two weeks", "call if here for laser alone", "Here for laser counseling on driving", "return here for laser"]) assert.equal(addWays(note, slt(keep))[0].note.findings.plan_text, keep + ".", keep);
  },
  "a pause in the middle of the exam is not the end of the visit": () => {
    const no = ["She is here with a new diagnosis of glaucoma from her optometrist. No plan yet.", "No change since the last plan was made. Vision stable.", "Assessment: cataract both eyes.", "Cornea clear both eyes. Plan, return in a year.",
      "At the last visit, assessment glaucoma, plan, continue latanoprost. Today she feels fine.", "Per her last note, assessment: glaucoma. Plan: start latanoprost.", "ER visit yesterday: diagnosis corneal abrasion, plan: patch.", "Assessment, dry eye. Macula flat both eyes.", "Her insurance changed, plan does not cover Eylea."];
    const yes = ["Lens clear both eyes. Assessment, dry eye. Plan, tears, return in a year.", "Macula flat both eyes, assessment, dry eye, tears, return in one year", "Nerves look healthy in both eyes. Assessment is mild retinopathy both eyes. Plan: return in a year."];
    for (const t of no) assert.equal(saidAll(t), false, t);
    for (const t of yes) assert.equal(saidAll(t), true, t);
  },
  "a ticked follow-up stays visible when another visit completed it": () => {
    const chart = (...ids) => ({ context: { recalls: ids.map((recall_id) => ({ recall_id })), allergies: [] } }), ids = (e) => e.context.recalls.map((r) => r.recall_id);
    assert.deepEqual(ids(newerChart(chart("a", "b"), chart("c"), new Set(["a"]))), ["c", "a"]);   // b was not ticked: gone
    assert.deepEqual(ids(newerChart(chart("a"), chart("a"), new Set(["a"]))), ["a"]);
    assert.deepEqual(ids(newerChart(null, chart("a"), null)), ["a"]);
  },
};
let bad = 0;
for (const [name, f] of Object.entries(tests)) {
  try { await f(); console.log("ok  ", name); } catch (e) { bad++; console.log("FAIL", name, "\n", e.message); }
}
process.exit(bad ? 1 : 0);
