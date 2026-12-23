// The honest part of dictation without a browser and without the speech model: where speech is cut, that a passage without words is noticed, heard again and
// otherwise reported, and which misheard words are taken for a drug name. node --experimental-transform-types e2e/speech_unit.mjs
import { readFileSync } from 'node:fs';
import { cutAt, FPS, FRAME, lastPause, levels, pauseAt, RATE, speechLevel, spoken } from '../lib/speech/cut.ts';
import { align } from '../lib/speech/engine.ts';
import { echoes, hear, loops } from '../lib/speech/hear.ts';
import { DRUGS, findNames } from '../lib/speech/names.ts';
import { mark, MISSING, put, questions } from '../lib/speech/open.ts';
import { wordList } from '../lib/speech/prompt.ts';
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
{ const list = wordList([]), words = list.split(' ').slice(6, 30).join(' '), m = model(say(words, 0, 10), say(WORDS, 0, 10)), h = await hear(m, ten, list, 0.01); eq(h.text, WORDS, 'the word list never gets into the text'); check(echoes(words, list) && !echoes(WORDS, list), 'echo'); }
check(loops('flat both eyes flat both eyes flat both eyes flat both eyes') && loops('the the the the the the the') && !loops('no cells, no flare, no hypopyon, no synechiae') && !loops('four times a day in the right eye, two times a day in the left eye'), 'a model that is stuck');
for (const s of ['Thank you.', 'you', ' Thanks for watching!', '[BLANK_AUDIO]', 'Sighs.']) { const h = await hear(model(say(s, 0, 0.6)), sound([0.6, 0.3]), '', 0.01); eq([h.text, h.lost], ['', []], 'a cough is not a word: ' + s); }
{ const m = model(say('Lens', 0, 1)), h = await hear(m, ten, 'list', 0.01, false); eq([m.calls.length, h.lost.length], [1, 1], 'a preview is heard once and says what it misses'); }
{ const rows = Array.from({ length: 5 }, (_, t) => Array.from({ length: 5 }, () => Float32Array.from({ length: 100 }, (_, f) => (Math.floor(f / 20) === t ? 1 : 0.01)))); eq(align(rows, 100).map((x) => Math.round(x * 5)), [0, 2, 4, 6, 8], 'each word gets its moment'); }

// ---- names
const find = (t, chart = []) => findNames(t, chart).map((p) => [p.heard, p.options[0], p.known]);
eq(find('Continue Latin operas at bedtime both eyes.', ['Latanoprost 0.005%']), [['Latin operas', 'latanoprost', true]], 'a name on the chart');
eq(find('Continue Latin operas at bedtime both eyes.'), [['Latin operas', 'latanoprost', false]], 'not on the chart: asked');
eq(find('Continue latanoprost at bedtime, stop Timolol.'), [], 'a right name is left alone');
{ const [p] = findNames('Start dorzol four times a day.', []); check(p.options.includes('Durezol') && p.options.includes('dorzolamide') && !p.known, 'two drugs that sound alike: both are offered'); }
{ const t = 'Addorzolomide three times a day right eye.', [p] = findNames(t, []); eq(put(t, p, p.options[0]), 'Add dorzolamide three times a day right eye.', 'the word before it is not swallowed'); }
for (const chart of [[], DRUGS]) for (const v of JSON.parse(readFileSync(new URL('../../backend/tests/whole_visits.json', import.meta.url), 'utf8'))) {
  const t = v.say ?? v.transcript ?? v.dictated; check(typeof t === 'string', 'whole_visits.json has its text'); eq(find(t, chart), [], 'no question on a correct visit'); }
check(wordList(['Xalatan', 'latanoprost 0.005%']).endsWith('latanoprost, Xalatan.'), 'the names on the chart stand last');

// ---- open questions in the text
{ const m = mark(new Date(2026, 0, 5, 9, 4, 7).getTime()), m2 = mark(0); check(MISSING.test(m) && m !== m2 && m.includes('09:04:07'), 'each mark is its own: ' + m + m2);
  const t = `Lens clear. ${m} Start dorzol daily.`, q = questions(t, [], new Set()); eq(q.map((x) => x.kind), ['missing', 'name'], 'both are asked'); eq(put(t, q[0], ''), 'Lens clear. Start dorzol daily.', 'nothing was missing');
  eq(questions(t, [], new Set(['dorzol'])).length, 1, '"leave as it is" counts'); eq(questions(put(t, q[0], 'Macula flat.'), [], new Set(['dorzol'])), [], 'typing the words answers it'); eq(put(`Lens clear ${m}.`, questions(`Lens clear ${m}.`, [], new Set())[0], ''), 'Lens clear.', 'before a full stop'); }
console.log(`ok  ${n} checks of dictated speech`);
