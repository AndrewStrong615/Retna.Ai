// The honest part of dictation without a browser and without the speech model: where speech is cut, that a passage without words is noticed, heard again and
// otherwise reported, and which misheard words are taken for a drug name. node --experimental-transform-types e2e/speech_unit.mjs
import { readFileSync } from 'node:fs';
import { cutAt, cutNow, faintLevel, FPS, FRAME, lastPause, levels, nobody, pauseAt, RATE, speechLevel, spoken } from '../lib/speech/cut.ts';
import { align } from '../lib/speech/engine.ts';
import { echoes, hear, keepsWords, loops } from '../lib/speech/hear.ts';
import { DRUGS, findNames, sound as key, alike } from '../lib/speech/names.ts';
import { eyeWord, eyeWords } from '../lib/speech/eyewords.ts';
import { NEAR } from '../lib/speech/near.ts';
import { WORDS as ENGLISH } from '../lib/speech/words.ts';
import { fill, mark, MISSING, placeKey, placeOf, put, questions } from '../lib/speech/open.ts';
import { wordList } from '../lib/speech/prompt.ts';
import { tidy } from '../lib/speech/tidy.ts';
import { loadWords, unknown } from '../lib/speech/unknown.ts';
let n = 0; const check = (ok, msg) => { if (!ok) { console.error('FAILED: ' + msg); process.exit(1); } n++; };
const eq = (a, b, msg) => check(JSON.stringify(a) === JSON.stringify(b), `${msg}: ${JSON.stringify(a)} instead of ${JSON.stringify(b)}`);

// ---- cutting. A sound track from [seconds, loudness] pairs
const track = (...parts) => parts.flatMap(([s, v]) => Array.from({ length: Math.round(s * FPS) }, (_, i) => v * (1 + 0.1 * Math.sin(i))));
const talk = (s) => track(...Array.from({ length: Math.round(s / 0.5) }, () => [[0.44, 0.1], [0.06, 0.004]]).flat());   // words with tiny gaps, no pause
const limit = speechLevel([...talk(20), ...track([4, 0.001])]);
check(limit > 0.0015 && limit < 0.03, 'speech is told from a quiet room: ' + limit);
eq(cutAt(talk(16), limit), 0, 'nobody is cut off in the middle of speech after 16 seconds');
{ const lv = [...talk(9), ...track([0.5, 0.001]), ...talk(3)], c = cutAt(lv, limit); check(c > 9 * FPS && c < 9.5 * FPS, 'the cut lies in the pause: ' + c / FPS); }
{ const lv = [...talk(8), ...track([0.4, 0.001]), ...talk(3), ...track([0.8, 0.001]), ...talk(2)], c = cutAt(lv, limit) / FPS; check(c > 11.4 && c < 12.2, 'the longest pause is taken: ' + c); }
eq(cutAt([...talk(7.5), ...track([0.5, 0.001]), ...talk(2)], limit), 0, 'a short piece waits for more');
{ const lv = [...talk(5), ...track([1.2, 0.001])], c = cutAt(lv, limit) / FPS; check(c > 5.3 && c < 5.7, 'who stops speaking for a moment gets the words at once: ' + c); }
{ const lv = talk(27.5), c = cutAt(lv, limit); check(c > 12 * FPS && c < 27 * FPS && lv[c] < 0.01, 'without any pause: at a gap between two words, never beyond what the model can hear'); }
{ const lv = track([28, 0.1]); check(cutAt(lv, 0.03) > 0, 'even without any gap the piece ends before 30 seconds'); }
for (const noise of [0.0005, 0.003, 0.01, 0.03]) {   // speech over the noise of a room: speech never counts as silence
  const room = (s) => s.map((v) => Math.hypot(v, noise)), l = speechLevel([...room(talk(20)), ...room(track([5, 0]))]);
  check(spoken(room(talk(10)), l) > 8, `speech over noise ${noise} is speech`); check(spoken(room(track([5, 0])), l) < 0.3, `noise ${noise} alone is not`);
}
eq(spoken(track([8, 0.02]), speechLevel(track([8, 0.02]))), 0, 'eight seconds of a fan: nobody speaks');
check(spoken(track([0.3, 0.05]), speechLevel(track([0.3, 0.05]))) > 0.2, 'one short word right after Start is speech');
check(spoken(talk(5).map((v) => v * 0.05), speechLevel(talk(5).map((v) => v * 0.05))) > 3.5, 'a very quiet voice is heard');
{ const lv = [...talk(6), ...track([0.4, 0.001]), ...talk(1)]; const p = lastPause(lv, limit); check(Math.abs(p / FPS - 6.2) < 0.1 && pauseAt(lv, limit, p) >= 0.4 && pauseAt(lv, limit, 100) < 0.2, 'the last pause is found'); eq(lastPause(talk(5), limit), 0, 'none where there is none'); }
// A voice that goes low (turned to the microscope): it is no pause and no silence
for (const drop of [0.2, 0.1, 0.07]) { const low = talk(4).map((v) => (v > 0.01 ? v * drop : v * 0.2)), all = [...talk(8), ...track([0.5, 0.0008]), ...low, ...track([0.5, 0.0008]), ...talk(3)].map((v) => Math.max(v, 0.0008)), l = speechLevel(all), f = faintLevel(all);
  check(!nobody(low, l, f) && f <= l, `low voice (${drop}) is somebody`); const c = cutNow(all, l, f) / FPS; check(c === 0 || (c > 8 && c < 8.6) || (c > 12.4 && c < 13.1), `and is not cut in two: ${c}`); }
check(nobody(track([6, 0.001]), 0.008, faintLevel([...talk(20), ...track([6, 0.001])])), 'a quiet room is nobody');
{ const x = new Float32Array(FRAME * 3).fill(0.5); eq(levels(x).map((v) => +v.toFixed(3)), [0.5, 0.5, 0.5], 'loudness'); }

// ---- hearing. Sound: `s` seconds of tone; the pretend model answers from a list
const sound = (...parts) => { const out = []; for (const [s, v] of parts) for (let i = 0; i < s * RATE; i++) out.push(v * Math.sin(i * 0.3)); return new Float32Array(out); };
const say = (text, from, to) => text.split(/(?= )|(?=[.,])/).map((t, i, a) => ({ text: t, at: from + ((to - from) * i) / a.length }));
const model = (...answers) => { const calls = []; const f = async (audio, prompt) => { calls.push({ secs: audio.length / RATE, prompt }); const a = answers.shift(); return typeof a === 'function' ? a(audio) : { tokens: a, full: false }; }; f.calls = calls; return f; };
const ten = sound([10, 0.3]), WORDS = 'the lens has two plus nuclear sclerosis right eye and the macula is flat in both eyes today';
{ const m = model(say(WORDS, 0, 10)), h = await hear(m, ten, 'list', 0.01); eq([h.text, h.lost, m.calls.length], [WORDS, [], 1], 'a good piece is heard once'); }
{ const m = model(say('Thank', 0, 0.2), say(WORDS, 0, 10)), h = await hear(m, ten, 'list', 0.01); eq([h.text, h.lost, m.calls.map((c) => c.prompt)], [WORDS, [], ['list', '']], 'a dropped passage is heard again without the word list'); }
{ const a = say('the lens is clear and', 0, 5), fill = (t) => (x) => ({ tokens: say(t, 0, x.length / RATE), full: false }), m = model(a, a, fill('the lens is clear and'), fill(' the macula is flat in both eyes')), h = await hear(m, ten, 'list', 0.01);
  eq([h.text, h.lost], ['the lens is clear and the macula is flat in both eyes', []], 'then in halves'); }
{ const a = say('Lens clear. Macula flat.', 0, 3), gone = async (x) => ({ tokens: x.length > 8 * RATE ? a : [], full: false }), m = model(...Array(20).fill(gone)), h = await hear(m, ten, 'list', 0.01);
  check(h.lost.length === 1 && h.lost[0].at === h.text.length && h.lost[0].to > 9 && m.calls.length < 16, 'what stays without words is reported, at its place: ' + JSON.stringify(h)); }
{ const t = [...say('Lens clear', 0, 2), { text: '.', at: 2 }, ...say(' Plan stop timolol', 3, 6)], m = model(...Array(20).fill(async (x) => ({ tokens: x.length > 5.9 * RATE ? t : [], full: false }))), h = await hear(m, sound([6, 0.3]), '', 0.01);
  check(h.lost.length === 1 && h.text.slice(0, h.lost[0].at) === 'Lens clear.', 'one second of speech on a full stop is a lost sentence: ' + JSON.stringify(h)); }
{ const t = [...say('Lens clear', 0, 2), { text: '.', at: 2 }, ...say(' Macula flat', 4, 6)], m = model(t), h = await hear(m, sound([2.2, 0.3], [1.8, 0], [2, 0.3]), 'list', 0.01); eq([h.lost, m.calls.length], [[], 1], 'a pause is not a lost sentence'); }
// "Left eye.", three seconds, "The macula is flat.": the model wrote only the second sentence, and nobody was told (19 of 408 recordings)
{ const rest = say(' macula is flat with no hemorrhage.', 5.1, 7.6), A = [{ text: ' The', at: 0 }, ...rest], FLAT = 'The macula is flat with no hemorrhage.', x = sound([1, 0], [0.6, 0.3], [3.4, 0], [2.5, 0.3]);
  const piece = async (whole, alone, y = x, final = true) => { let calls = 0; const h = await hear(async (a, p) => { calls++; const t = a.length === y.length ? whole : alone; return { tokens: typeof t === 'string' ? (t ? say(' ' + t, 0.8, 1.3) : []) : t, full: false }; }, y, 'list', 0.01, final); return [h.text, h.lost.map((l) => l.at), calls, h.doubt]; };
  eq(await piece(A, '', x, false), [FLAT, [], 1, true], 'a preview notices that words standing alone are gone');
  eq((await piece(A, 'Left eye.')).slice(0, 3), ['Left eye. ' + FLAT, [], 2], 'they are heard by themselves and put back, with one more pass');
  for (const t of ['Bap, bap.', 'You can see the video.', 'BAM!', 'Thank you.', '']) eq((await piece(A, t)).slice(0, 2), [FLAT, []], `a cough is no word: "${t}"`);
  for (const t of ['No.', 'Stop.', 'Lefthi eye.', 'Cronia clear.']) eq((await piece(A, t)).slice(0, 2), [FLAT, [0]], `not sure enough to be written, too much to be passed over: "${t}"`);
  const long = sound([1, 0], [0.9, 0.3], [3.1, 0], [2.5, 0.3]); eq((await piece(A, '', long)).slice(0, 2), [FLAT, [0]], 'almost a second of speech without a word is told');
  const both = [...say(' Left eye.', 1, 1.6), { text: ' The', at: 4.9 }, ...rest]; eq(await piece(both, 'x'), ['Left eye. ' + FLAT, [], 1, false], 'words that are there are not heard twice');
  const plan = [{ text: ' Plan', at: 0 }, { text: ' The', at: 3.2 }, ...rest]; for (const t of ['Plan.', 'Planned.']) eq((await piece(plan, t)).slice(0, 2), ['Plan ' + FLAT, []], 'a word at an odd moment is neither doubled nor replaced: ' + t);
  const comma = [{ text: ' Vitreous', at: 0 }, { text: ',', at: 4.9 }, ...say(' clear and macula flat today.', 5.45, 7.6)]; eq((await piece(comma, 'Left eye.')).slice(0, 2), ['Left eye. Vitreous, clear and macula flat today.', []], 'also before a word with a comma');
  const stop = [{ text: ' No', at: 0 }, { text: '.', at: 4.9 }, { text: ' The', at: 5.05 }, ...rest]; eq((await piece(stop, 'x'))[2], 1, 'a late full stop is no lost word');
  // at the end and in the middle of a piece
  const tail = sound([2.5, 0.3], [2, 0], [0.4, 0.3], [0.5, 0]); eq((await piece(say(' The macula is flat with no hemorrhage.', 0, 2.8), 'Left eye.', tail)).slice(0, 2), [FLAT + ' Left eye.', []], 'words alone at the end');
  const mid = sound([2.5, 0.3], [1.5, 0], [0.4, 0.3], [1.7, 0], [2, 0.3]), M = [...say(' The macula is flat with no hemorrhage.', 0, 2.8), ...say(' Lens clear today.', 6.1, 8.1)];
  for (const t of ['Left eye.', 'No.', '15.', 'O.S.', 'Discontinue.', 'Latanaprost.', 'Negative.']) eq((await piece(M, t, mid)).slice(0, 2), [FLAT + ' Lens clear today.', [FLAT.length]], 'in the middle nobody can say which finding it belongs to: a mark with its sound: ' + t);
  eq((await piece(M, 'Are you in pain?', mid)).slice(0, 2), [FLAT + ' Lens clear today.', []], 'a question to the patient is nothing missing');
  // "Left eye, right eye, the macula ...", all there, with "eye" at an odd moment: written twice by the first version
  const odd = [...say(' Left eye,', 0, 1.4), { text: ' right', at: 2 }, { text: ' eye', at: 5 }, { text: ',', at: 5.2 }, ...say(' the macula is flat.', 5.3, 7.5)], three = sound([1, 0], [0.4, 0.3], [2, 0], [0.4, 0.3], [1.5, 0], [2.2, 0.3]); eq((await piece(odd, 'Right eye.', three)).slice(0, 2), ['Left eye, right eye, the macula is flat.', []], 'words on both sides of the place are there');
  const lids = [...say(' Lids clear.', 0, 1.2), ...say(' Macula flat today.', 5.3, 7)], two = sound([1.2, 0.3], [1.5, 0], [0.6, 0.3], [1.9, 0], [1.6, 0.3]); eq((await piece(lids, 'Lens clear.', two))[1], [11], 'sounding alike is not the same');
  const os = [{ text: ' OS', at: 0 }, { text: ' The', at: 4.75 }, ...say(' macula is flat.', 4.9, 6.5)], order = sound([1, 0], [0.2, 0.3], [1.5, 0], [0.7, 0.3], [1.3, 0], [1.9, 0.3]); eq((await piece(os, 'Cornea clear.', order))[0], 'OS The macula is flat.', 'never written in front of what was said earlier'); }
{ const list = wordList([]), words = list.split(' ').slice(6, 30).join(' '), m = model(say(words, 0, 10), say(WORDS, 0, 10)), h = await hear(m, ten, list, 0.01); eq(h.text, WORDS, 'the word list never gets into the text'); check(echoes(words, list) && !echoes(WORDS, list), 'echo'); }
check(loops('flat both eyes flat both eyes flat both eyes flat both eyes') && loops('the the the the the the the') && !loops('no cells, no flare, no hypopyon, no synechiae') && !loops('four times a day in the right eye, two times a day in the left eye'), 'a model that is stuck');
for (const s of ['Thank you.', 'you', ' Thanks for watching!', '[BLANK_AUDIO]', 'Sighs.']) { const h = await hear(model(say(s, 0, 0.6)), sound([0.6, 0.3]), '', 0.01); eq([h.text, h.lost], ['', []], 'a cough is not a word: ' + s); }
{ const m = model(say('Lens', 0, 1)), h = await hear(m, ten, 'list', 0.01, false); eq([m.calls.length, h.lost.length], [1, 1], 'a preview is heard once and says what it misses'); }
// Numbers: a few signs, many words. Never cut, never lost by hearing again
{ const t = say('Thickness from 290 to', 0, 3), m = model([...t, { text: ' 415', at: 3 }, ...say(' microns', 4.6, 5.6)]), h = await hear(m, sound([5.5, 0.3]), 'list', 0.01); eq([h.text, h.lost, m.calls.length], ['Thickness from 290 to 415 microns', [], 1], '"four hundred and fifteen" takes its time'); }
check(keepsWords('from 290 to 415 microns', 'from 290 to 415 microns and more') && !keepsWords('to 415 microns', 'to 450. 15 microns') && keepsWords('1,340 spots', '1340 spots') && !keepsWords('20/40 and 20/40', '20/40'), 'numbers kept');
check(!keepsWords('Stop timolol left eye. Lens clear.', 'The lens is clear and the macula is flat') && !keepsWords('no tear', 'a tear') && keepsWords('Stop timolol left eye.', 'Please stop timolol in the left eye. Macula flat.'), 'orders, sides, "no" and drugs kept');
for (const [a, b] of [['Discontinue timolol left eye.', 'timolol left eye. Lens clear.'], ["Don't use timolol.", 'use timolol.'], ['Avoid atropine.', 'atropine.'], ['Cannot take timolol', 'take timolol'], ['Allergic to sulfa', 'sulfa'], ['stopped timolol', 'timolol'], ['four times a day', 'a day'], ['Recheck in two weeks.', 'Lens clear.']]) check(!keepsWords(a, b), 'may not go missing: ' + a);
check(keepsWords('The macula is flat, recheck in two weeks', 'And the macular is flat. Recheck in 2 weeks. Lens clear.'), 'the same words written a little differently');
{ const A = say(' Stop timolol left eye. Lens clear.', 0, 2.2), B = say(' The lens is clear and the macula is flat', 0, 3.9), h = await hear(async (a, p) => ({ full: false, tokens: p ? A : B }), sound([3.9, 0.3]), 'list', 0.01); eq([h.text, h.lost.length], ['Stop timolol left eye. Lens clear.', 1], 'a second hearing does not wipe out an order; the hole is told'); }
{ const h = await hear(model(...Array(20).fill(async () => ({ tokens: say(' Stop timolol.', 0, 0.9), full: false }))), sound([1.1, 0.012]), '', 0.02, true, 0.005); eq(h.text, 'Stop timolol.', 'two words in a low voice are kept'); }
{ const a = [...say('fell to 415', 0, 3)], f = (x) => ({ tokens: x.length > 8 * RATE ? a : say(' fell to 450 15 microns today and so on', 0, x.length / RATE), full: false }), h = await hear(model(...Array(20).fill(async (x) => f(x))), ten, 'list', 0.01);
  check(h.text === 'fell to 415' && h.lost.length === 1, 'a second hearing that breaks a number is not taken; the gap is told: ' + JSON.stringify(h)); }
// Short or quiet speech without words
for (const secs of [0.9, 1.25, 3]) for (const t of ['', 'Thank you.']) { const h = await hear(model(...Array(20).fill(async () => ({ tokens: t ? say(t, 0, 0.3) : [], full: false }))), sound([secs, 0.3]), '', 0.01); check(h.lost.length === 1 && !h.text, `${secs} s of speech and "${t}": told`); }
{ const h = await hear(model(...Array(20).fill(async () => ({ tokens: say(' Thank you very much.', 0, 0.9), full: false }))), sound([1, 0.3]), '', 0.01); eq([h.text, h.lost], ['', []], 'thanks to the patient: nothing is missing'); }
{ const x = sound([3, 0.3], [4, 0.012]), h = await hear(model(...Array(20).fill(async (a) => ({ tokens: a.length > 6 * RATE ? say('Lens clear in both eyes', 0, 3) : [], full: false }))), x, '', 0.02, true, 0.005); check(h.lost.length === 1, 'four seconds in a low voice without words are told: ' + JSON.stringify(h)); }
{ const m = model(say(' Vabysmo, Vabysmo,', 0, 2), []), h = await hear(m, sound([0.6, 0.3]), 'Vabysmo, latanoprost', 0.01); eq([h.text, m.calls.length], ['', 2], 'nothing but words of the list: heard again without it'); }
{ let calls = 0; await hear(async () => { calls++; return { tokens: [], full: false }; }, sound([25, 0.3]), 'list', 0.01); check(calls <= 10, 'a piece is not heard for ever: ' + calls); }
{ const t = [...say('Lens clear', 0, 2), { text: '.', at: 2 }, ...say(' Return one year', 2.6, 4)], h = await hear(model(t), sound([4, 0.3]), 'list', 0.01, false); eq([h.lost, h.doubt], [[], true], 'a preview says when it would listen again'); }
{ const rows = Array.from({ length: 5 }, (_, t) => Array.from({ length: 5 }, () => Float32Array.from({ length: 100 }, (_, f) => (Math.floor(f / 20) === t ? 1 : 0.01)))); eq(align(rows, 100).map((x) => Math.round(x * 5)), [0, 2, 4, 6, 8], 'each word gets its moment'); }

// ---- names
const find = (t, chart = []) => findNames(t, chart).map((p) => [p.heard, p.options[0], p.known]);
eq(find('Continue latanaprost at bedtime both eyes.', ['Latanoprost 0.005%']), [['latanaprost', 'latanoprost', true]], 'a name on the chart');
eq(find('Continue Latin operas at bedtime both eyes.'), [['Latin operas', 'latanoprost', false]], 'not on the chart: asked');
eq(find('Continue latanoprost at bedtime, stop Timolol.'), [], 'a right name is left alone');
{ const [p] = findNames('Start dorzol four times a day.', []); check(p.options.includes('Durezol') && p.options.includes('dorzolamide') && !p.known, 'two drugs that sound alike: both are offered'); }
{ const t = 'Addorzolomide three times a day right eye.', [p] = findNames(t, []); eq(put(t, p, p.options[0]), 'Add dorzolamide three times a day right eye.', 'the word before it is not swallowed'); }
for (const chart of [[], DRUGS]) for (const v of JSON.parse(readFileSync(new URL('../../backend/tests/whole_visits.json', import.meta.url), 'utf8'))) {
  const t = v.say ?? v.transcript ?? v.dictated; check(typeof t === 'string', 'whole_visits.json has its text'); eq(find(t, chart), [], 'no question on a correct visit'); }
check(wordList(['Xalatan', 'latanoprost 0.005%']).endsWith('latanoprost, Xalatan.'), 'the names on the chart stand last');

// Written without asking: never over another drug, an ordinary word, a person, or a name that only stands inside another one. Each of these went wrong once (review, 2026-12-23).
for (const [t, c] of [['She takes atenolol 50 milligrams once daily.', 'Timolol 0.5%'], ['Takes fluconazole daily.', 'voriconazole'], ['Continue Flarex twice a day.', 'Flomax'], ['Uses Ciloxan drops.', 'cephalexin'], ['Allergic to codeine, morphine and latex.', 'Lotemax'],
  ['On clindamycin three times a day.', 'gentamicin'], ['Continue loratadine daily.', 'olopatadine'], ['Cornea clear, 1 plus cell in the anterior chamber.', 'Acular'], ['Lens clear, 20/20.', 'Acular'], ['The dose is above 5 milligrams per kilogram.', 'Beovu'],
  ['Cover test shows a 12 prism diopter esotropia.', 'Cequa'], ['There is a 2.5 millimeter infiltrate.', 'Durezol'], ['Glasses with polycarbonate lenses.', 'pilocarpine'], ['Third attack this year.', 'Yutiq'], ['Doctor Avasthi reviewed the angiogram.', 'Avastin'],
  ['Entropion of the left lower lid.', 'atropine'], ['Shorten the interval to six weeks.', 'Xalatan'], ['Continue Refresh four times a day.', 'Rhopressa']]) eq([find(t), find(t, [c])], [[], []], 'left alone: ' + t);
// Written alone: only a slip of the pen. These were all written once, over a drug nobody said (third review); now they are asked about at most.
for (const [t, c] of [['Pain after surgery, given Demerol once.', 'Timolol 0.5%'], ['Takes Vibramycin twice a day.', 'tobramycin'], ['Takes zileuton for asthma.', 'Xalatan'], ['On proguanil for travel.', 'Plaquenil'], ['Start cipro floxasin 500 mg twice a day.', 'Ofloxacin 0.3%'], ['Start cipro ofloxasin 500 mg.', 'Ofloxacin 0.3%'],
  ['Start levo, ofloxasin drops.', 'Ofloxacin 0.3%'], ['Start tobra dexamethazone four times a day.', 'dexamethasone'], ['Start latanoprostin bunod nightly.', 'latanoprost'], ['On Celestone by mouth.', 'azelastine'], ['He is on cycloserine and linezolid.', 'Cyclosporine'], ['Start more ofloxasin.', 'Ofloxacin'], ['Injected Elia in the right eye.', 'Eylea'], ['Continue tim a lol twice daily.', 'timolol']]) eq(fill(t, [c], new Set()).wrote, [], 'not written: ' + t);
for (const t of ['She lives with Elia, her daughter.', 'He came with Ilia today.', 'Lens clear, cortical changes.', 'On examination the lid is ptotic.', 'Mean deviation of minus 6.', 'He is on dialysis three times a week.', 'On Zestril and Amaryl daily.', 'Add plus one for reading.', 'Taper the topical steroids over a month.', 'Using lubricant ointment at night.', 'Switched to a combination of dorzolamide and timolol.', 'He is on a beta blocker for his heart.', 'Start a prostaglandin analog at bedtime.', 'Start a carbonic anhydrase inhibitor.', 'Add an alpha agonist twice daily.', 'Start a rho kinase inhibitor nightly.', 'Gave subtenon Kenalog.', 'Start doxycycline for rosacea twice daily.', 'Hi Leah, today we look at your eyes.']) eq(find(t), [], 'not asked: ' + t);
for (const t of ['Injected I Leah in the right eye.', 'Continue high lea injections every eight weeks.', 'Repeat Aylia in six weeks.']) eq(find(t).map((p) => p[1]), ['Eylea'], 'asked: ' + t);
eq(find('Continue hydroxy chloroquine 200 mg.').map((p) => p[1]), ['hydroxychloroquine'], 'a name written apart');
for (const [t, c] of [['Start ofloxasin drops four times a day.', 'Ciprofloxacin 500 mg'], ['Start acyclovere 400 mg.', 'valacyclovir 1 g'], ['On klendamycin three times a day.', 'gentamicin'], ['Allergic to keflux.', 'Ocuflox'], ['She is a carrier of the gene.', 'Acular']]) check(find(t, [c]).every((p) => !p[2]), 'not written, asked at most: ' + t);
{ let wrong = 0, right = 0;   // two drugs on the chart, one of them misspelled: the other one is never written
  for (const a of DRUGS) for (const b of DRUGS) if (a !== b && a.length > 6 && alike(key(a), key(b)) > 0.55) for (let i = 2; i < a.length - 1; i += 2) { const heard = a.slice(0, i) + a.slice(i + 1); if (DRUGS.some((d) => d.toLowerCase() === heard.toLowerCase())) continue;
    for (const p of findNames(`Continue ${heard} twice a day.`, [a, b])) if (p.known) { if (p.options[0] === a) right++; else wrong++; } }
  check(wrong === 0 && right > 200, `two alike on one chart: ${right} right, ${wrong} wrong`); }
eq(find('Continue latanaprost out of the fridge.', ['latanoprost'])[0]?.[0], 'latanaprost', 'the word after it is not swallowed');
eq(find('Injected Eilia in the left eye.'), [['Eilia', 'Eylea', false]], 'a very short name');
check(!/Xiidra/.test(wordList(['Xiidra 5%'])), 'the model is not told a name that it would write for "she"');
{ const t0 = performance.now(); await import('../lib/speech/names.ts?again'); const ms = performance.now() - t0; check(ms < 1000, `every page that dictates loads this: ${Math.round(ms)} ms (it once took 3.7 s)`); }
{ const t0 = performance.now(), t = 'The cornea is clear and the macula is flat in both eyes today with a stable field. '.repeat(20); findNames(t, ['timolol']); const t1 = performance.now(); findNames(t + 'x', ['timolol']); check(performance.now() - t1 < 60, 'fast enough for every key press: ' + [t1 - t0, performance.now() - t1].map(Math.round)); }

// ---- open questions in the text
{ const m = mark(new Date(2026, 0, 5, 9, 4, 7).getTime()), m2 = mark(0); check(MISSING.test(m) && m !== m2 && m.includes('09:04:07'), 'each mark is its own: ' + m + m2);
  const t = `Lens clear. ${m} Start dorzol daily.`, q = questions(t, [], new Set()); eq(q.map((x) => x.kind), ['missing', 'name'], 'both are asked'); eq(put(t, q[0], ''), 'Lens clear. Start dorzol daily.', 'nothing was missing');
  const left = new Set([placeKey(t, q[1].start, q[1].end)]);
  eq(questions(t, [], left).length, 1, '"leave as it is" counts'); eq(questions(put(t, q[0], 'Macula flat.'), [], left), [], 'typing the words answers it'); eq(put(`Lens clear ${m}.`, questions(`Lens clear ${m}.`, [], new Set())[0], ''), 'Lens clear.', 'before a full stop'); }
{ const f = fill('Stop latanaprost right eye. Continue latanoprost left eye.', ['latanoprost'], new Set()); eq([f.text, f.wrote.length], ['Stop latanoprost right eye. Continue latanoprost left eye.', 1], 'written from the chart');
  eq(placeOf(`Lens clear. ${f.text}`, f.wrote[0]), 17, 'its own place, not the same name later'); eq(placeOf('Stop it. Continue latanoprost left eye.', f.wrote[0]), -1, 'the first one was taken out by hand: the other one was never misheard'); eq(placeOf('Stop latanoprost OD. Then latanoprost OS.', f.wrote[0]), -1, 'nobody can say which'); eq(placeOf('Lens clear.', f.wrote[0]), null, 'gone');
  eq(fill('Stop latanaprost.', ['latanoprost'], new Set([placeKey('Stop latanaprost.', 5, 16)])).wrote, [], 'once put back it is not written again'); }
{ const t = 'On Eilia now. Injected Eilia in the right eye.', q = questions(t, [], new Set()); eq(q.length, 2, 'two places'); eq(questions(t, [], new Set([placeKey(t, q[0].start, q[0].end)])).map((x) => x.start), [q[1].start], '"leave as it is" is about one place, not about the word everywhere'); }
for (const t of [`Continue dorzolamite ${mark(0)} Lens clear.`, `Lens clear. ${mark(0)} dorzolamite twice a day.`]) { const q = questions(t, [], new Set()).find((x) => x.kind === 'name'); eq(questions(t, [], new Set([placeKey(t, q.start, q.end)])).map((x) => x.kind), ['missing'], '"leave as it is" beside a mark'); }
{ const m = mark(0), t = `OD 20/40, ${m}, OS 20/25`; eq(put(t, questions(t, [], new Set())[0], ''), 'OD 20/40, OS 20/25', 'between two commas'); }
for (const t of ['Lens clear. [words missing 09:04:07 Macula flat.', 'Lens clear. words missing 09:04:07] Macula flat.', '[words missing 9:04:07]']) eq(questions(t, [], new Set()).map((q) => q.kind), ['missing'], 'half a mark is still a question: ' + t);
eq(questions('He notices words missing when he reads.', [], new Set()), [], 'the same words in a sentence are none');
// ---- the form of what was heard (tidy.ts). Left: written by the speech engine
for (const [heard, want] of [
  ['pressure today 14 right, 15 left, angles open, cornea clear OU, lens 1 plus an SOU, optic nervo d.6 cup.', 'pressure today 14 right, 15 left, angles open, cornea clear OU, lens 1 plus an SOU, optic nervo d 0.6 cup.'],
  ['Lensod3 plus nuclear sclerosis, OS2 plus nuclear sclerosis, macula flat both eyes, nerves healthy, .3 both eyes, assessment, visually significant cataract, right eye.', 'Lens OD 3 plus nuclear sclerosis, OS 2 plus nuclear sclerosis, macula flat both eyes, nerves healthy, 0.3 both eyes. Assessment: visually significant cataract, right eye.'],
  ['ACOD trace cell, IOLOD well centered, macula flat both eyes, assessment.', 'AC OD trace cell, IOL OD well centered, macula flat both eyes. Assessment:'], ['Cornea-O-S hazy, vision O-D 20/40', 'Cornea OS hazy, vision OD 20/40'], ['Pressure OD14, OS15.', 'Pressure OD 14, OS 15.'],
  ['Optic nerve point, 3-pink, and sharp both eyes.', 'Optic nerve 0.3-pink, and sharp both eyes.'], ['nerve-point-three both eyes', 'nerve 0.3 both eyes'], ['Cup to disc point 6 right, zero point seven left.', 'Cup to disc 0.6 right, 0.7 left.'],
  ['optic nerve OD.8 with inferior notch, OS.5.', 'optic nerve OD 0.8 with inferior notch, OS 0.5.'], ['OS-0.7 cup', 'OS 0.7 cup'], ['discs.2 both eyes', 'discs 0.2 both eyes'], ['Start timolol.5% every morning', 'Start timolol 0.5% every morning'],
  ['Cornea clear both eyes, impression, blepharitis, both eyes, plan. Lid scrubs.', 'Cornea clear both eyes. Impression: blepharitis, both eyes. Plan: Lid scrubs.'], ['Nerves pink, no glaucoma, assessment, ocular hypertension both eyes.', 'Nerves pink, no glaucoma. Assessment: ocular hypertension both eyes.'],
  ['Start brimonidine.2% and cyclosporine .05 percent', 'Start brimonidine 0.2% and cyclosporine 0.05 percent'],
  ['Assessment, stable, [words missing 09:14:07], plan, continue timolol.', 'Assessment: stable, [words missing 09:14:07]. Plan: continue timolol.'],
]) { eq(tidy(heard), want, 'tidied'); eq(tidy(want), want, 'tidy stays tidy'); }
for (const s of [   // could mean something else: as heard
  'at that point 3 weeks ago the nerve was fine', 'the nerve looks fine, at this point 2 drops a day', 'nerve point three five', 'disc point 3 mm away', 'nerve point, 2 cotton wool spots', 'OD-2.50 plus 1.25 axis 90', 'OS -0.75', 'minus 2 .25', 'Pressure OD.15', '20/30 plus 2',
  'macula flat OS.2 plus sclerosis', 'Nerves normal, return OU.6, months', 'Her last A1C7.1', 'Stable.3 months', 'healed.90%', 'Lidos cream applied', 'Discos and ACOs',
  'We went over the assessment, plan, and risks.', 'Discussed the diagnosis, plan, follow-up.', 'no change in the plan, continue drops', 'If the pressure is up, plan, laser.', 'Depending on the OCT, plan, inject or observe.', 'On the last visit, impression, early cataract.', 'plan. She agrees.', 'plan, OCT macula both eyes and drops.', 'No change to findings, assessment, plan. Pressure 14 right.',
  'Right eye, impression, wet macular degeneration, plan, inject Eylea today, left eye, impression, dry macular degeneration, plan, observe.', 'Glaucoma, right eye, plan, SLT, left eye, plan, visual field.', 'Left eye, plan, laser trabeculoplasty.', 'Both eyes, plan, SLT.', 'Right eye, corneal ulcer 3 mm, plan, refer to cornea.', 'Right eye has a corneal ulcer, plan, refer to cornea. Left eye has dry eye.', 'Okay, left eye, angle narrow, plan, laser iridotomy.',
  'Alright, left eye, macula scar, assessment, wet macular degeneration. Right eye, macula flat.', 'Lens OD 3 plus, OS 2 plus, macula flat both eyes, plan, refer to cornea, right eye normal.', 'Angle narrow left eye, plan, laser iridotomy right away.', 'Macula edema both eyes, plan, Eylea injection today.', 'Macula hole left eye, plan, vitrectomy right after the holidays.', 'Dry eye left eye, plan, start both drops.', 'Corneal ulcer left eye, lens clear both eyes, plan,', 'the angle is narrow, plan, laser iridotomy.', 'Corneal ulcer right eye, correction, impression, corneal ulcer left eye.', 'OCT macula right eye, no, plan, OCT macula left eye.',
  'Per Dr. Jones, macula edema right eye, plan, inject Eylea right eye', 'As long as the cornea stays clear, plan, taper prednisolone.', 'At the next visit, OCT macula, plan, injection left eye.', 'The optometrist\'s note, cornea infiltrate, impression, corneal ulcer right eye.',
  'Lens clear both eyes. In 3 months, plan, visual field and OCT nerve both eyes.', 'Cornea clear, family history, assessment, glaucoma in the mother.', 'Cornea hazy. Rule out, assessment, corneal ulcer right eye', 'Cornea clear. Should the pressure rise, plan, SLT',
  'Start dorzolamide.2% three times a day both eyes.', 'Start dorzolamide .2% three times a day', 'prednisolone.1%', 'Xiidra.5% twice a day', 'Start homatropine.5% twice a day', 'vancomycin.5% every hour', 'She stopped latanoprost.50% of doses were missed.', 'timolol.90% of the time', 'timolol.5% of the time',
  'Nerves 0.4 both eyes, cataract OD.2, OS.3.', 'Disc edema OD.2, OS.3.', 'Cup 0.4 OU, IOP OD.8', 'Pressure is .14 right', 'Vision right .20/40', 'drops .4 times a day', 'Lens .2 to 3 plus',
  // a full stop in here would give a finding to the other eye, or cut off an order, an exception or a doubt
  'Right eye, cornea clear, macula flat, left eye, cornea hazy, macula edema.', 'Order OCT, macula both eyes', 'Normal both eyes except, macula drusen right eye', 'No corneal scar, lens opacity both eyes, or edema', 'Possible lens OD opacity, macula OD edema', 'Lens clear right eye, sorry, lens clear left eye',
  'Pressure 18 right, 19 left, cornea clear both eyes, nerve 0.3, sorry, 28 right.', 'Pressure 14 right, 15 left, cornea clear, on recheck 15 right.', 'Pressure 14 right, 15 left, lids normal at the last visit',
]) eq(tidy(s), s, 'left alone');
eq(tidy('Retina tear at 2 o\'clock, plan, laser retinopexy today.', true), 'Retina tear at 2 o\'clock, plan, laser retinopexy today.', 'the piece before it ("vitreous OS hemorrhage,") may hold the eye');
eq(tidy('Retina flat. Macula dry, plan, observe.', true), 'Retina flat. Macula dry. Plan: observe.', 'but only for its first sentence');
{ // Never another word, value, eye or drug, on every invented sentence of the project, also as the engine might write them
  const bare = (s) => s.toLowerCase().replace(/\b(zero|one|two|three|four|five|six|seven|eight|nine)\b/g, (w) => 'zero one two three four five six seven eight nine'.split(' ').indexOf(w)).replace(/\bplus\b/g, '+').replace(/\.(?!\d)/g, ' ')
    .replace(/-(?=0?\.\d cup)|-(?!\d|\.)/g, ' ').replace(/\bpoint\b/g, '§').replace(/[\s,:]+/g, '').replace(/0?§/g, '.').replace(/(?<!\d)0(?=\.)/g, '');
  const ends = (s) => s.replace(/\b(assessment|impression|plan)[.:,]/gi, '$1').replace(/0?\.\d|point,?[ -]\d/g, '').split(/[.;?!](?= |$)/).length;
  const all = new Set(), walk = (x) => { if (typeof x === 'string') all.add(x.replace(/\s+/g, ' ').trim()); else if (x && typeof x === 'object') Object.values(x).forEach(walk); };
  for (const f of ['whole_visits', 'coverage_floor', 'scan_sentences']) walk(JSON.parse(readFileSync(new URL(`../../backend/tests/${f}.json`, import.meta.url))));
  let changed = 0;
  for (const s of all) for (const x of [s, s.replace(/[.;:] (?=[A-Z])/g, ', ').replace(/(\d)\+/g, '$1 plus').replace(/\b0\.(\d)/g, 'point $1'), s.replace(/\b0\.(\d)/g, '.$1').replace(/ (O[DSU]) (?=\d)/g, ' $1').replace(/ (?=O[DSU]\b)/g, '')]) {
    const t = tidy(x); changed += +(t !== x); eq(bare(t), bare(x), 'only the form of "' + x + '"'); eq(ends(t.replace(/\. (?=(Assessment|Impression|Plan):)/g, ', ')), ends(x.replace(/[.;] (?=(Assessment|Impression|Plan)[,.:])/gi, ', ')), 'a new sentence only before a heading: ' + x); eq(tidy(t), t, 'twice the same');
  }
  check(all.size > 1500 && changed > 300, `sentences read: ${all.size}, tidied: ${changed}`);
}
// ---- misheard eye words (eyewords.ts). Left: written by the speech engine for several voices
const eye = (t) => fill(t, [], new Set()).text;
for (const [heard, want] of [['Antirior chamber deep, intermediate dreusen both eyes.', 'Anterior chamber deep, intermediate drusen both eyes.'], ['few microanerisms, no edimer', 'few microaneurysms, no edema'], ['2 plus cholorets', '2 plus collarettes'], ['Caratoconus, neobascularization', 'Keratoconus, neovascularization'],
  ['hypopion and sineresis', 'hypopyon and syneresis'], ['interetinal fluid', 'intraretinal fluid'], ['blephritis, uvetes, chalazian', 'blepharitis, uveitis, chalazion'], ['anterior chamber hosterior', 'anterior chamber posterior'], ['Vitreous clear. Macula flap both eyes.', 'Vitreous clear. Macula flat both eyes.'], ['Macula flap. Lens clear', 'Macula flat. Lens clear'],
  ['corny clear both eyes', 'cornea clear both eyes'], ['Conjunctiva quite both eyes. Cornea clear', 'Conjunctiva quiet both eyes. Cornea clear'], ['AC deep and quite, lens clear', 'AC deep and quiet, lens clear'], ['Vitrius clear', 'Vitreous clear'], ['without retinal tier', 'without retinal tear'], ['Interior chamber deep', 'Anterior chamber deep'], ['conjunctive a clear', 'conjunctiva clear'], ['the ansler grid', 'the Amsler grid']]) eq(eye(heard), want, 'eye word');
for (const t of [   // something else may be meant or hidden: as heard
  'nomeculopathy', 'nomakulopathy', 'noneovascularization', 'nogotata', 'corneod clear', 'maculos dry', 'maculou flat', 'peripheralod', 'a hole, maculon', 'macularon', 'glaucomos', 'lensod', 'immacular', 'conjunctivatrace injection', 'esotropa', 'isotropia', 'hipertropia', 'ectropian', 'manproliferative', 'uritis', 'eberretnal',
  'macroanerism', 'retinaskisis', 'retinitus', 'scleritus', 'episcleritus', 'conjunctivis quiet', 'papilitis', 'choroiditus',
  'Macula flap closed after the peel.', 'Lifted the macular flap in surgery', 'The conjunctiva is quite injected.', 'Deep and quite narrow', 'The LASIK flap is clear.', 'corners of the lids', 'cornet player', 'Doctor Carney called', 'Doctor Cornia called', 'She saw Cornia yesterday', 'a tier two drug', 'interior decorator', 'heart disease and exudates',
  // found by a reviewer: the opposite, another word, a hidden eye or word, a sentence that goes on after a pause, a real flap, names
  'Good retinal retachment left eye.', 'vitreous atachment', 'Right cornea scar, corneos clear.', 'Exudateos trace', 'The conjunctiva is quite', 'Conjunctiva is quite, um, injected.', 'AC deep and quite, quite inflamed', 'ILM peel with macular flap OD.',
  'Peripherio, D-flat', 'Corneose clear', 'Corneo S clear', 'Conjunctival hiphemia, no discharge', 'Conjunctival hyphremia', 'Enferior chamber', 'Enterior rectus recession', 'Surgical iridetomy', 'Optic nerve glycoma on MRI', 'Deratitis on the lids',
  'Macula flap in the right eye.', 'Interior chambers of the heart', 'Hole closed. Macula flap both eyes.', 'Doctor Corny is clear on this.', 'heart exudates on echo', 'Giant papils right upper lid.', 'Papuls on both upper lids.', 'Seborrheic keratotis right lower lid', 'Perimery done today', 'Cacification of the cornea', 'Regenaration',
  'She had corana virus in March', 'The retinahole is sealed.', 'peripherno', 'glaucomno', 'Edelma is here with her daughter.', 'Referred by John Schurmer.',
  'retinol cream', 'No attachment of the vitreous', 'Uses Ciloxan', 'Start ketorolak', 'the regeneration of the nerve', 'visuals', 'critical', "cornia's"]) eq(eyeWords(t), [], 'left alone: ' + t);
for (const s of [...NEAR, ...ENGLISH, ...DRUGS]) eq(eyeWord(s), null, 'a real word is never written over');
for (const f of ['whole_visits', 'coverage_floor', 'scan_sentences']) { const walk = (x) => { if (typeof x === 'string') eq(eyeWords(x), [], 'nothing to correct in typed text: ' + x); else if (x && typeof x === 'object') Object.values(x).forEach(walk); }; walk(JSON.parse(readFileSync(new URL(`../../backend/tests/${f}.json`, import.meta.url)))); }
{ // never a number, an eye, a "no" or a drug: only the one word changes, and "Put back" gives the text back
  const t = 'No dreusen OD, 2 plus antirior cell OS, no edimer. Continue latanaprost, right eye.', f = fill(t, ['latanoprost'], new Set()); eq(f.text, 'No drusen OD, 2 plus anterior cell OS, no edema. Continue latanoprost, right eye.', 'words only'); eq(f.wrote.map((w) => w.eye), [true, true, true, false], 'eye words and drugs are told apart');
  let x = f.text; for (const w of f.wrote) { const at = placeOf(x, w); check(at >= 0, 'found after its neighbour was put back: ' + w.name); x = put(x, { start: at, end: at + w.name.length }, w.heard); } eq(x, t, 'all put back');
  { const g = fill('Right eye: use timolal twice a day. Left eye: use timolol twice a day.', ['timolol'], new Set()).wrote[0];
    eq(placeOf('Right eye: use timolol once a day. Left eye: use timolol twice a day.', g), -1, 'edited beside it: never the other eye'); eq(placeOf('Left eye: use timolol twice a day.', g), -1, 'its sentence is gone: never the other eye'); }
  eq(fill('Intermediate dreusen both eyes.', [], new Set([placeKey('Intermediate dreusen both eyes.', 13, 20)])).wrote, [], 'once put back it is not written again'); }
for (const [a, b] of [['Lidsnormal, conjunctivatrace injection, nomacular edema', 'Lids normal, conjunctiva trace injection, no macular edema'], ['conjunctivaOS quiet, Nogutata, wetmacular degeneration', 'conjunctiva OS quiet, Nogutata, wet macular degeneration']]) eq(tidy(a), b, 'two words run together');
{ const t0 = performance.now(); eyeWords('zzcornia vlachomat dreusenic '.repeat(400)); const t1 = performance.now(); check(t1 - t0 < 3000, 'a long passage of unknown words: ' + Math.round(t1 - t0)); }
// ---- words that are no words (unknown.ts): named, never changed. Left: written by the speech engine
const list = await loadWords(), odd = (t) => unknown(t, list).map((u) => u.word);
for (const [t, want] of [['Lid scrubs twice daily, earthermice and ointment at bedtime.', ['earthermice']], ['Itchaklirin two weeks. Vitreous clear, Horifery flat.', ['Itchaklirin', 'Horifery']], ['Vetryus clear, vetryus clear', ['Vetryus', 'vetryus']], ['Subretinol fluid, preretail hemorrhage', ['Subretinol', 'preretail']], ['Doctor recommended earthermice ointment', ['earthermice']], ['Few hemeridges', ['hemeridges']],
  ['Referred by Dr. Whitcombe, her daughter Adeyemi drives. Seen in Schaumburg by Nakamura.', []], ['Whitcombe says the drops burn', []], ['Adeyemi is a 62-year-old man. Kowalski has cataracts. Whitaker, 54, called.', []], ["The patient's drops, both eyes' lids, he hasn't, o'clock", []], ['BRVO OD, PVDs, dCDR, mmHg, iStent, 20/25-2, q4h', []], ['nonperfused, superotemporally, subepithelial, midperiphery', []],
  ['No DR. Papiledema on the right.', ['Papiledema']], ['Moderate DR with Drussen in both eyes', ['Drussen']], ['History of MS. Uveites left eye', ['Uveites']], ['His doctor stopped Brimonadine', ['Brimonadine']], ['Possible Endopthalmitis, urgent. Melanomma is suspected.', ['Endopthalmitis', 'Melanomma']],
  ['Papiledema has been stable. Earthermice was stopped.', ['Papiledema', 'Earthermice']], ['1) Earthermice at night\n- Horifery flat', ['Earthermice', 'Horifery']], ['Arterior chamber deep, wessels normal', ['Arterior', 'wessels']], ['Mrs. Hernández, Dr. Rodríguez and Müller cells', []], ['Dr. John Drewson. Kowalczyk will drive. Nguyen drives her home.', []],
  ['', []]]) eq(odd(t), want, 'words that are none in: ' + t);
{ const t = 'Lens clear, earthermice and'; eq(unknown(t, list), [{ word: 'earthermice', start: 12 }], 'and where the word stands'); }
for (const f of ['whole_visits', 'scan_sentences', 'diagnosis_sentences']) { const walk = (x) => { if (typeof x === 'string') eq(odd(x), [], 'nothing is named in correct text: ' + x); else if (x && typeof x === 'object') Object.values(x).forEach(walk); }; walk(JSON.parse(readFileSync(new URL(`../../backend/tests/${f}.json`, import.meta.url)))); }
check(!/^import .*an-array-of-english-words/m.test(readFileSync(new URL('../lib/speech/unknown.ts', import.meta.url), 'utf8')), 'the 3 MB list never comes with a page');
// ---- glasses measurements: their words are no misheard drugs, and nothing in them is rewritten
for (const t of ['MRx OD -2.25 -0.50 x 090 20/20, OS plano sphere 20/20, add +2.50 OU.', 'Manifest refraction, right eye minus 2.25 minus 0.50 axis 90, left eye minus 1.75 sphere, add plus 2.50.', 'Wet refraction OD plus 3.50 spherical, balance lens OS, vertex 12, bifocals, new axis 90, myopic.', 'Final Rx OD -2.25 DS, OS -1.75 -0.50 x 85 20/20 J1+, prism 2 base out.']) {
  eq([tidy(t), findNames(t), eyeWords(t), unknown(t, list)], [t, [], [], []], 'glasses: ' + t); }
check(findNames('Injected sphere right eye.')[0]?.options.includes('Syfovre'), 'after "injected" a sphere may still be Syfovre');
console.log(`ok  ${n} checks of dictated speech`);
