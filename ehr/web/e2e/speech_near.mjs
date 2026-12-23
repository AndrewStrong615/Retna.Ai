// Which real words would lib/speech/eyewords.ts write over? Run after every change of its word lists or limits, and add what is a real word to lib/speech/near.ts:
//   node --experimental-transform-types e2e/speech_near.mjs words.txt [more.txt ...]      (one word per line; about 3 minutes for 370,000 words)
// The lists are not in git. Used in 2026-12: the npm packages an-array-of-english-words, @cspell/dict-en_us, @cspell/dict-people-names, @cspell/dict-medicalterms and all words of the
// ICD-10-CM descriptions. speech_unit.mjs holds what this found.
import { readFileSync } from 'node:fs';
import { eyeWord } from '../lib/speech/eyewords.ts';
for (const f of process.argv.slice(2)) for (const w of new Set(readFileSync(f, 'utf8').split(/[^A-Za-z]+/))) { const x = eyeWord(w); if (x) console.log(w, '->', x); }
