// The assistant beside the doctor without a browser: what counts as a question, what is answered (and what is only shown), and how its own voice is told from
// the doctor's. node --experimental-transform-types e2e/assistant_unit.mjs
import { readFileSync, readdirSync } from 'node:fs';
import { acuity, agoClips, answer, dateClips, heardSoFar, shortClips } from '../lib/assistant/answer.ts';
import { allPassed, asksIn, bare, endsAsking, eyeAlone, freely, hangs, other, passed, plainly, plainPassed, questions, read, replied, unclear, valueFirst, without } from '../lib/assistant/ask.ts';
import { judge, norm, own } from '../lib/assistant/own.ts';
import { ended, gap, heard, joined, otherEye } from '../lib/assistant/press.ts';
import { scansFor } from '../lib/assistant/records.ts';
import { reminder } from '../lib/assistant/remind.ts';
const CLIPS = JSON.parse(readFileSync(new URL('../lib/assistant/clips.json', import.meta.url)));
let n = 0, bad = 0; const eq = (a, b, msg) => { n++; if (JSON.stringify(a) !== JSON.stringify(b)) { bad++; console.error(`FAILED ${msg}: ${JSON.stringify(a)} instead of ${JSON.stringify(b)}`); } };

// ---- a question
const asks = (t, what, eye = null) => { const q = questions(t); eq(q.map((x) => [x.what, x.eye]), [[what, eye]], t); };
for (const [t, w, e] of [
  ['Chart, last pressure right eye?', 'pressure', 'OD'], ['Chart last pressure, right eye.', 'pressure', 'OD'], ['Char, what was the last pressure in the right eye?', 'pressure', 'OD'], ['Charred, last pressure, rate I.', 'pressure', 'OD'],
  ['Hey chart, last IOP OS?', 'pressure', 'OS'], ['Chart, pressures?', 'pressure'], ['Chart. Last pressure. Right eye.', 'pressure', 'OD'], ['chart, what is the eye pressure in both eyes', 'pressure', 'OU'],
  ['Chart, show the pressure history.', 'pressures'], ['Chart, pressure history right eye?', 'pressures', 'OD'], ['Chart, IOP over time left eye?', 'pressures', 'OS'], ['Chart, all pressures?', 'pressures'], ['Chart, pressure trend, both eyes?', 'pressures', 'OU'], ['Chart, how has the pressure been?', 'pressures'], ['Chart, vision history left eye?', 'visions', 'OS'], ['Chart, show me the graph of the pressures.', 'pressures'], ['Chart, eye pressures over the years?', 'pressures'], ['Chart, how is the pressure trending?', 'pressures'], ['Chart, what have the pressures been, right eye?', 'pressures', 'OD'], ['Chart, intraocular pressure history?', 'pressures'], ['Chart, visual acuities over time?', 'visions'], ['Chart, past pressures?', 'pressures'], ['Chart, previous pressures left eye?', 'pressures', 'OS'], ['Chart, pressure readings over time?', 'pressures'], ['Chart, plot the pressures.', 'pressures'], ['Chart, how has the vision changed?', 'visions'], ['Chart, previous pressure right eye?', 'pressure', 'OD'], ['Chart show the pressure history.', 'pressures'], ['Chart, show me the pressure over the years.', 'pressures'], ['Chart, show the pressure curve, left eye.', 'pressures', 'OS'], ['Chart, show the history of pressures.', 'pressures'], ['Records reviewed. Chart, show the vision history.', 'visions'],
  ['Chart, highest pressure left eye?', 'highest', 'OS'], ['Chart, what was the highest pressure?', 'highest'], ['Chart, Tmax?', 'highest'], ['Chart, target pressure?', 'target'], ["Chart, what's the target pressure right eye?", 'target', 'OD'], ['Chart, last vision?', 'vision'],
  ['Chart, visual acuity left eye?', 'vision', 'OS'], ['Chart, last injection left eye?', 'injection', 'OS'], ['Chart, when was the last injection in the left eye?', 'injection', 'OS'], ['Chart, corneal thickness?', 'thickness'], ['Chart, pachymetry right eye?', 'thickness', 'OD'],
  ['Chart, any allergies?', 'allergies'], ['Chart, what is the patient allergic to?', 'allergies'], ['Chart, medications?', 'medicines'], ['Chart, show me the medication list.', 'medicines'], ['Chart, what drops?', null],
  ['Chart, CCT?', 'thickness'], ['Chart, injection check, left eye?', 'before', 'OS'], ['Chart, show the injection check.', 'before'], ['Chart, pre-injection check right eye?', 'before', 'OD'], ['Chart, uh, last pressure right eye?', 'pressure', 'OD'], ['Chart, med list?', 'medicines'], ['Chart, what is he taking?', 'medicines'], ['Chart, any drug allergies?', 'allergies'], ['Chart, when was she last seen?', 'visit'], ['Chart, how thick is the cornea?', 'thickness'], ['Chart, one more time.', 'repeat'], ['Chart, stop talking.', 'close'], ['Chart, how many weeks since the last injection left eye?', 'injection', 'OS'], ['Chart, date of last injection?', 'injection'], ['Chart, last VA?', 'vision'], ['Chart, pressure today right eye?', 'pressure', 'OD'], ['Chart, IOP right?', 'pressure', 'OD'], ['Chart, what drops is she on?', 'medicines'], ['Chart, does she have any allergies?', 'allergies'], ['Chart, last Eylea?', 'injection'],
  ['Chart, how long since the last injection?', 'injection'], ['Chart, RNFL?', 'oct'], ['Chart, what about the left eye?', 'same', 'OS'], ['Chart, and the left eye?', 'same', 'OS'], ['Chart, what am I missing?', 'missing'], ['Chart, optic nerve OCT.', 'oct'], ['Chart, close the OCT.', 'close'], ['Chart, find the last OCT.', 'oct'], ['Chart, list medications.', 'medicines'],
  ['Charge, last pressure?', 'pressure'], ['Shark, last pressure right eye?', 'pressure', 'OD'], ['Cornea clear right eye, chart, last pressure right eye?', 'pressure', 'OD'], ['Chart, what is missing?', 'missing'], ["Chart, what's still missing?", 'missing'], ['Chart, what is left?', 'missing'], ['Chart, repeat.', 'repeat'], ['Chart, say that again.', 'repeat'], ['Chart, close.', 'close'], ['Charque close.', 'close'], ['Chart, close it.', 'close'],
  ['Chart, open the last OCT, left eye.', 'oct', 'OS'], ['Chart, show me the last OCT of the right eye.', 'oct', 'OD'], ['Chart, pull up the last visual field.', 'field'], ['Chart, open the fundus photo right eye.', 'photo', 'OD'], ['Chart, open the last visit.', 'visit'],
  ['Chart, show me the last note.', 'visit'], ['Chart, what was the last plan?', 'visit'], ['Chart, show the last exam.', 'exam'], ['Chart, show treatments.', 'treatments'], ['Chart, open the outside report.', 'report'],
  ['Chart, last pressure? Right eye.', 'pressure', 'OD'], ['Chart, last pressure. Both eyes.', 'pressure', 'OU'], ['Lens clear both eyes. Chart, last pressure right eye?', 'pressure', 'OD'], ['lens clear both eyes, chart, last pressure right eye?', 'pressure', 'OD'],
]) if (w) asks(t, w, e ?? null);
// what is said to a colleague, dictated or not understood is no question, and stays word for word
for (const t of ['Chart reviewed.', 'Chart, pressure 18 right eye.', 'Chart shows a pressure of 22.', 'Charts were reviewed with the patient.', 'I looked at the chart, last pressure right eye was 18.', 'Chart, last pressure right eye. 18.', 'Chart, last pressure right eye, 18.',
  'Chart, pressure history of glaucoma.', 'Home tonometry four times a day. Chart all pressures.', 'Chart the pressures over time.', 'Diurnal testing. Chart the pressure curve.', 'Chart, pressure curve both eyes.', 'Chart, history of eye pressure left eye.', 'Chart, prior history of pressure, right eye.', 'Chart, a history of eye pressure.', 'Chart, vision course.', 'Chart pressure history.', 'Follow with home tonometry. Chart IOP trend.', 'Recheck in 4 months. Chart pressures over time.', 'Get old records. Chart prior pressures.', 'Chart, have the pressure done.', 'Chart, have her vision done.', 'Chart that vision over time.', 'Records reviewed. Chart, vision history.', 'Chart all pressures.', 'Chart left eye pressure over time.', 'Chart her pressure over time.', 'Chart, pressure 18 over time.', 'Chart, vision over time worse.', 'Chart, how has the pressure been since the laser, better.', 'Chart, last pressure right eye was fine.', 'The eye chart, right eye 20/40.', 'Eye chart. 20/40 right eye.', 'Chart, right eye left eye pressure?', 'Chart, stop timolol.', 'Chart, stop the injection.', 'Chart open. Time out.', 'Chart is open. Time out.', 'Chart and time out.', 'Chart, time out.', 'Chart open before the injection.', 'Chart, before the injection.', 'Chart and pre-injection checklist.', 'Consent signed, chart open, time out.', 'Charge last injection check.', 'Charge any pre-injection check.', 'Charge injection check.', 'Chart open. Injection check.', 'Consent signed, chart, injection check.', 'Chart, before the injection pressure was 18.', 'Chart, time out of the office.', 'Chart, injection checked.', 'Chart, check the injection.', 'Chart, before injection left eye betadine.', 'Chart, allergies to sulfa.', 'Chart, allergic to penicillin.', 'Chart, medications: timolol.', 'Chart, injection given today left eye.',
  'Chart, vision worse left eye.', 'Chart, no allergies.', 'Chart, exam normal.', 'Chart, retina right eye?', 'Chart.', 'Pressure right eye?', 'Chart, plan surgery.', 'Chart, last visit in March.', 'Chart, close the punctum.', 'Chart, close follow up.', 'Chart, repeat the visual field.', 'Chart, repeat OCT left eye.', 'Chart, field loss left eye.',
  'Uncharted, last pressure?', 'Chart, left eye.', 'Chart, open angle glaucoma.', 'Chart, open globe.', 'Chart, treatment stopped.', 'Chart, last injection left eye, Avastin.', 'Chart, pictures taken today.',
  // a review of 2026-12-25: words said behind it, a heading, a list of papers, "right" and "left" that are no eyes
  'Right eye. Lids normal. Chart, last pressure? Left eye. Cornea ulcer.', 'Chart, last pressure? Left eye. Cornea ulcer.', 'Chart, last pressure. Right eye 18, left eye 20.', 'Chart, last pressure right eye. High teens.', 'Chart, last pressure right eye. It was 18.', 'Chart, last vision right eye. HM.',
  'Reviewed: chart, allergies. Sulfa. Penicillin.', 'Chart, current medications. Latanoprost at bedtime both eyes.', 'Chart, OCT right eye. Fluid.', 'Chart, visual field left eye. Superior defect.', 'Chart, injection left eye. Done without complication.', 'Chart, assessment. Cataract both eyes.', 'Chart, plan. Return in 6 months.',
  'Reviewed old records, chart, medications.', 'Reviewed old records, chart, images.', 'Reviewed old records, chart, last visit.', 'Old records requested, chart missing.', 'Chart open.', 'Lid burn right eye, charred left.', 'A/C deep, chart, quiet.', 'Chart, last pressure right eye? Sorry, left eye.', 'Chart, last pressure right eye? Left eye?',
  'Compared to, chart, last OCT.', 'Chart, left?', 'Chart, right.', 'Shark bite left eye.', 'Chart, last pressure O.D. O.S.?', 'Chart, is that the right OCT?', 'Chart, are there injections left?', 'Chart, any drops left?'])
  { eq(questions(t).length, 0, 'no question: ' + t); }
// any other question ("free"): only what can be nothing else. The rest stays in the text
for (const [t, q] of [['Chart, why did she stop timolol?', 'why did she stop timolol?'], ['Cornea clear both eyes. Hey chart, when did the flashes start?', 'when did the flashes start?'], ['Chart. Has she ever had a retinal tear?', 'Has she ever had a retinal tear?'], ['Chart, and did she tolerate brimonidine?', 'and did she tolerate brimonidine?'],
  ['Chart, how many injections did she have in the left eye?', 'how many injections did she have in the left eye?'], ['Chart, tell me about her surgery?', 'tell me about her surgery?']]) {
  const f = freely(t); eq([f?.what, bare(f?.words ?? '')], ['free', q], t); eq(without(t, f ? [f] : []), t.startsWith('Cornea') ? 'Cornea clear both eyes.' : '', 'only the question is taken out: ' + t); eq(endsAsking(t), true, 'answered at the pause: ' + t); }
for (const t of ['Chart, why did she stop timolol.', 'Chart, timolol?', 'Chart, no change?', 'Chart, was the pressure 28?', 'Chart, why did she stop timolol? Cornea clear.', 'The chart, why did she stop timolol?', 'Eye chart, how far can she read?', 'Reviewed the chart, is the cornea clear?', 'Chart, cornea clear?', 'Charge, why did she stop timolol?',
  'Chart, stop timolol?', 'Chart, last pressure right eye?', 'Chart, right eye is red?', 'Chart, patient asks why?', 'Chart, she wonders when to stop?', 'Why did she stop timolol?', 'Chart, is it?', 'Chart, why? Left eye.'])
  eq(freely(t), null, 'stays in the text: ' + t);
// what a reviewer dictated (or told the patient) that sounds like a question: none of it may leave the text
for (const t of `Chart, any drops left?
Chart, is it possible glaucoma suspect versus ocular hypertension?
Chart, has cataract right eye greater than left, needs surgery?
Chart, has corneal abrasion right eye, bandage lens placed?
Chart, has new hemorrhage in the left macula?
Chart, does have a horseshoe tear superotemporal right eye?
Chart, was reviewed, no diabetes, no hypertension?
Chart, was reviewed with the patient today?
Chart is notable for prior retinal detachment repair left eye?
Chart is consistent with angle closure glaucoma both eyes?
Chart shows prior laser right eye?
Chart, was seen by retina, no treatment needed?
Chart, is allergic to penicillin, hives?
Chart, has a history of retinal detachment left eye?
Chart, is on timolol twice a day both eyes?
Chart, is pseudophakic both eyes, posterior capsule open?
Chart, are both lenses clear, macula flat both eyes?
Chart, who is a glaucoma patient with uncontrolled pressure right eye?
Chart, when she looks to the left she has double vision?
Chart, when the drops ran out the pressure went up, restart latanoprost?
Chart, which showed a scar in the right macula, was reviewed?
Chart, where the scar is, there is subretinal fluid, right eye?
Chart, what looks like a melanoma in the left eye, refer to oncology?
Chart, how the flashes began is unclear, retina flat both eyes?
Chart, any worsening, return immediately, else in six months?
Chart, any new flashes or floaters, call us right away?
Chart, does not want surgery, prefers drops?
Chart, did not tolerate brimonidine, stop it today?
Chart, did well after surgery, stop prednisolone?
Chart, have her return in six weeks for pressure check?
Chart, have the patient start latanoprost at bedtime both eyes?
Chart, do OCT macula both eyes today?
Chart, do a visual field next visit?
Chart, do not dilate, narrow angles?
Chart, please do the injection left eye today?
Chart, was stable, continue latanoprost both eyes?
Chart, were normal, cornea clear, lens clear both eyes?
Chart, had cataract surgery right eye in twenty twenty?
Chart, has twenty forty vision in the right eye?
Chart, was pressure eighteen right eye, twenty left eye?
Chart, is pressure eighteen right eye?
Chart, are pressures sixteen and seventeen?
Chart, tell me if you see flashes, start aspirin?
Chart, find out the A1c from primary care?
Chart, look up the old records, request from Dr. Kim?
Chart, tell me about flashes, retinal tear right eye, laser today?
Chart, how about we stop the timolol and start dorzolamide?
Chart, why don't we stop the timolol and start latanoprost?
Chart, what do you think about doing the laser on the left eye today?
Chart, when can you come back, three months?
Chart, does the left eye hurt when you look at the light?
Chart, do you have any flashes or floaters?
Chart, are you using your drops every night?
Chart, have you had any pain in the right eye?
Chart, did you bring your glasses?
Chart. Have you had any pain in the right eye?
Reviewed the chart. Chart, any pain in the left eye, any flashes?
Look at the chart. Are you able to read the bottom line?
Look at the eye chart. Can you read the letters?
Read the chart. What is the smallest line you can see?
Read the chart. Is it clearer with the left eye?
Chart. What is the smallest line you can read?
Cover your left eye. Chart, what is the lowest line you can read?
Okay chart, which is better, first or second?
Chart, which is clearer, lens one or lens two?
Chart, is the left one blurrier?
Chart, how is the reading vision with these glasses?
Right eye cornea clear.
Chart and any corneal staining, right eye, with fluorescein?
Chart so was the pressure eighteen right eye?
Chart: any new hemorrhage inferior left disc, field stable?
Chart was updated, stop timolol, start latanoprost both eyes?
Chart is up to date, assessment, dry eye both eyes, plan, artificial tears?
Chart has penicillin allergy listed, patient says sulfa?
Chart was reviewed, assessment, primary open angle glaucoma both eyes?
Chart is open, consent signed, time out, left eye?
Chart is reviewed, medications updated, any allergies none?
Chart does say she had a stroke last spring?
Chart was wrong, she is not on timolol, right?
Chart is correct, right?
Chart has her on Eliquis, right?
Chart, did well with the first eye, wants the second eye done?
Chart, did not show for the last two visits?
Chart, did see the retina specialist last month?
Chart, did have a fall on Sunday?
Chart, did notice a shadow in the left eye?
Chart, did respond to the injection, continue monthly?
Chart, did complain of glare at night?
Chart, did poorly on the visual field test?
Chart, did stop the timolol on her own?
Chart, did use her drops this morning?
Chart, did tolerate the laser well right eye?
Chart, did have pain after the last injection left eye?
Chart, did bring her glasses today?
Chart, did require suture removal right eye?
Chart, did lose vision in the left eye after surgery?
Chart, when did the pain start, two days ago?
Chart, what was a small tear is now sealed?
Chart, what was a hemorrhage in the left macula has cleared?
Chart, what were drusen are now geographic atrophy right eye?
Chart, when was seen in the emergency room, had a corneal abrasion?
Chart, when was last seen the pressure was high?
Chart, what happened to the left eye was a chemical burn?
Chart, what happened is that she fell and hit the right eye?
Chart, what happened was a retinal tear in the left eye?
Chart, how did the surgery go was discussed with the patient?
Chart, who did the surgery wants a letter?
Chart, whose mother has glaucoma is worried?
Chart, why she stopped the drops is not clear?
Chart, why did she stop is not clear to me?
Chart, does she understand the risks of surgery, she agrees?
Chart, can she see the light with the right eye?
Chart, will she need surgery on the left eye?
Chart, is she allergic to betadine, use chlorhexidine?
Chart, do we need consent for the left eye?
Chart, do we inject today?
Chart, do we treat the left eye as well?
Chart, do we laser the tear in the left eye today?
Chart, do we operate on the right eye first?
Chart, do we need an OCT of the macula today?
Chart, do we refer her to retina?
Chart, do we order an MRI of the orbits?
Chart, do we taper the prednisolone?
Chart, do we stop timolol in the left eye?
Chart, do we restart latanoprost?
Chart, do we repeat the visual field in three months?
Chart, do we observe the nevus in the left eye?
Chart, how many drops a day in the right eye?
Chart, how many fingers am I holding up?
Chart, how many fingers is she seeing with the left eye?
Chart, what are the cells doing in the left eye?
Chart, how is the pressure today in the right eye?
Chart, how are the discs, pink and healthy both eyes?
Chart, how does the lens look, cloudy in the left eye?
Chart, how does the left cornea look today?
Chart, where is the tear, superotemporal in the left eye?
Chart, where is the scar in the right macula?
Chart, where does it hurt?
Chart, what is she allergic to, sulfa?
Chart, what is she here for, blurred vision left eye?
Chart, tell me how it started?
Chart, tell me what the vision is like in the left eye?
Chart, tell me where the pain is?
Chart, tell me when it hurts?
Chart, tell me if this hurts?
Chart, tell me which is better?
Chart, tell me what is the lowest line that is clear?
Chart, tell me when the light goes away?
Chart, find out if the insurance covers Eylea for the left eye?
Chart, find out when the last A1c was drawn?
Chart, find out what drops the outside doctor gave her?
Chart, look up which drops are covered?
Chart, look up if there are samples of Rocklatan?
Chart, was the left eye treated today without complication?
Chart, did resolve with artificial tears?
Chart, did fail two pressure drops in the right eye?
Chart, did hit her head and lost vision in the left eye?
Chart, how many has she missed is unknown?
Chart. What were you doing when it happened?
Reviewed the chart. Why did she stop the drops?
Put it in the chart. When is she coming back?
Hand me the chart. Who is she seeing next?
Close the chart. How is she getting home?`.split('\n')) eq(freely(t), null, 'dictated, stays in the text: ' + t);
for (const t of ['Chart, how far apart were the injections?', 'Chart, how far apart are her Eylea injections in the right eye?', 'Chart, was the pressure ever above 30?', 'Chart, what was the pressure when timolol was stopped?', 'Chart, what was the vision when we started Eylea?', 'Chart, what did Dr. Patel say?', 'Chart, what happened with brimonidine?', 'Chart, what was the pressure in 2024?', 'Chart, how many injections did she have in the last 2 years?', 'Chart, did the laser work?', 'Chart, when was the left cataract surgery?', 'Chart, why was timolol stopped?', "Chart, why didn't she tolerate brimonidine?"]) {
  const f = freely('Lens clear. ' + t); eq(f?.words, t, 'a question: ' + t); eq(without('Lens clear. ' + t, f ? [f] : []), 'Lens clear.', 'taken out whole: ' + t); }
for (const t of ['Chart, can she take Diamox?', 'Chart, can he use timolol?', 'Chart, could she tolerate Combigan in the left eye?', 'Chart, which pressure drops are left?', 'Chart, which glaucoma medications has she not tried?']) {
  const f = freely('Lens clear. ' + t); eq(f?.words, t, 'a question: ' + t); eq(without('Lens clear. ' + t, f ? [f] : []), 'Lens clear.', 'taken out whole: ' + t); }
for (const t of ['Can she take Diamox?', 'Chart, could she have GCA?', 'Chart, could she have macular edema in the left eye?', 'Chart, can she have surgery Friday?', 'Chart, can she use contacts?', 'Chart, can she take Diamox Friday?', 'Chart, can he have cataract surgery?', 'Chart, can she take Diamox twice a day with food and water?', 'Chart, can she take Diamox.', 'She can take Diamox.', 'Chart, which pressure drops are left out?', 'Chart, she can take Diamox?', 'Chart, can she take 250?']) eq(freely(t), null, 'stays in the text: ' + t);
for (const t of ['Chart, what was the pressure when we started 28?', 'Chart, what was the pressure when she stopped eighteen?', 'Chart, was the pressure ever eighteen?', 'Chart, was the pressure above 30?', 'Chart, was the pressure ever above 30, start timolol?', 'Chart, was the pressure eighteen?', "Chart, why don't we stop the timolol?", 'Chart, is the left one blurrier?', 'Chart, did the pressure of twenty two worry you?']) { eq(freely(t), null, 'stays: ' + t); eq(unclear(t), t, 'and the page says so: ' + t); }
{ const t = 'Cornea clear OD. Chart, last pressure right eye?', q = questions(t); eq(without(t, q), 'Cornea clear OD.', 'the question is taken out, nothing else'); }
eq(endsAsking('Cornea clear OD. Chart, last pressure right eye? Lens 2+ NS OD.'), false, 'words follow'); eq(passed('Cornea clear OD. Chart, last pressure right eye? Lens 2+ NS OD.')?.words, 'Chart, last pressure right eye?', 'and it can still be answered by a press'); eq(passed('Lens clear. Chart, last pressure right eye?'), null, 'a question');
eq(without('Cornea clear OD, chart, last pressure right eye?', questions('Cornea clear OD, chart, last pressure right eye?')), 'Cornea clear OD', 'no comma is left behind');
eq(without('Chart, last vision? Chart, last pressure?', questions('Chart, last vision? Chart, last pressure?')), '', 'two questions');
eq(endsAsking('Lens clear. Chart, last pressure right eye?'), true, 'ends with a question');
eq(unclear('Lens clear. Chart, what is the meaning of this?'), 'Chart, what is the meaning of this?', 'not understood is told');
eq(unclear('Chart, last pressure right eye?'), null, 'understood'); eq(unclear('Chart reviewed. Lens clear.'), null, 'no question at all');
eq(read(''), null, 'nothing');
for (const t of ['Charge OCT both eyes.', 'Charge visual field.', 'Charge fundus photos.', 'Charge injection left eye.', 'Charge Avastin injection left eye.', 'Charge pachymetry.', 'Charge laser right eye.', 'Charge eye exam.', 'Charge the last OCT.', 'Charge a scan.', 'Chart, had laser right eye.', 'Chart, had an injection left eye.', 'Chart, Avastin injection left eye.', 'Chart, she is on drops.',
  'Chart. She is using her drops.', "Chart, she's allergic.", 'Chart, get OCT left eye.', 'Chart, do OCT left eye.', 'Chart, check pressure right eye.']) eq(questions(t).length, 0, 'told or ordered, not asked: ' + t);
for (const t of ['Chart, get OCT left eye.', 'Chart, check pressure right eye.', 'Chart.', 'Reviewed old records, chart, medications.', 'Chart, is she allergic to sulfa?', 'Chart, any drops left?', 'Chart, blood pressure?', 'Lens clear. Chart, how is she?']) eq(!!unclear(t), true, 'told: ' + t);
{ const h = (before, t) => hangs(before, t, questions(t)[0]); for (const b of ["I reviewed the patient's", 'Reviewed the outside.', 'She brought her old', 'I looked at the']) eq(h(b, 'chart, medications.'), true, 'a sentence that goes on: ' + b); for (const b of ['', 'Lens clear both eyes.', 'Lens clear both eyes', 'Vessels normal [words missing 10:11:12]']) eq(h(b, 'chart, medications.'), false, 'none: ' + b); eq(h('I reviewed the', 'Lens clear. Chart, medications?'), false, 'a sentence of its own'); }
const kindOf = (t) => (/ago/.test(t) ? 'injection' : /\d\/\d|HM|CF|[Cc]ount/.test(t) ? 'vision' : 'pressure');
for (const t of ['18 today.', '18.', 'Right eye 18, left eye 20.', 'High teens.', 'Around 18.', 'It was 18.', 'Today 18', 'Left eye 20.', 'HM.', '20/40 with correction.', '18 on November 3rd.', 'Eighteen.', 'It is 18 in the right eye.', 'Count fingers.']) eq(valueFirst(t, kindOf(t)), true, 'a value: ' + t);
for (const t of ['2+ cell left eye.', '3 plus nuclear sclerosis.', 'Cornea clear.', 'Right eye. Cornea clear.', 'Return in 6 months.', '1 week follow up.', 'Right eye cornea clear 18.', '4 clock hours of synechiae.', 'Today she sees better.']) eq(valueFirst(t), false, 'no bare value: ' + t);
eq(valueFirst('20/40.', 'oct'), false, 'an OCT is no label of a number'); eq(valueFirst('20/40.', 'vision', 'Vision OD.'), false, 'it has a label'); eq(valueFirst('18.', 'pressure', 'Pressure OD'), false, 'it has a label'); eq(valueFirst('18.', 'pressure', 'Lens clear.'), true, 'none');
for (const t of ["It's 18.", '16 to 18.', 'Below 15.', 'Eight.', '18, stable.', '18 right, 20 left.', 'Low 20s.', '545 microns.', '20/40 minus 2.', '20/40 -2.', 'CF at 3 feet.', '6 weeks ago.', 'Eighteen today.']) eq(valueFirst(t, kindOf(t)), true, 'a value: ' + t);
for (const b of ['Cornea clear, right eye.', 'Assessment: dry eye.', 'Continue timolol left eye.', 'OCT reviewed.', 'Reviewed.', 'See note.', 'Cornea clear right eye']) eq(hangs(b, 'Chart, last pressure?', questions('Chart, last pressure?')[0]), false, 'a sentence that has ended: ' + b);
for (const t of ['18 in the right.', 'Right 18, left 20.', 'Right is 18.', 'Still 18.', 'Down to 14.', '28, elevated.', '18 by applanation.', '18 this morning.', 'OK 18 today.', 'Uh, 18.', '18 for both.', '18 millimeters.']) eq(valueFirst(t), true, 'a pressure: ' + t);
for (const t of ['20/40+2.', '20/40 pinhole 20/25.', 'Still 20/40.', 'Twenty two hundred.', 'CF at 3 feet.', '20/40 minus 2.']) { eq(valueFirst(t, 'vision'), true, 'a vision: ' + t); eq(valueFirst(t, 'pressure'), false, 'no pressure: ' + t); }
for (const t of ['0.3 cup to disc.', '0.5.', '3.5 mm pupils.', '1. Cataract both eyes. 2. Dry eye.', '2 plus.', 'Right eye 2 plus.', 'In both eyes 2 plus.', '2 weeks ago.', '2+ cell.', '3 plus NS.', 'Trace flare.']) eq(valueFirst(t), false, 'no pressure: ' + t);
eq(valueFirst('6 weeks ago.', 'injection'), true, 'when it was');
for (const b of ['Here for blurry vision.', 'No change in vision OD.', 'Glaucoma suspect with high pressure.', 'At target.', 'Drops to lower the pressure.', 'Pressure right eye.', 'Vision OS.']) eq(valueFirst('24.', 'pressure', b, 'OS'), true, 'no label of this value: ' + b);
eq(valueFirst('24.', 'pressure', 'Lens clear. Pressure left eye.', 'OS'), false, 'its own label');
eq(eyeAlone('Left eye.'), 'Left eye.', 'an eye alone'); eq(eyeAlone('OD'), 'OD', 'an eye alone'); eq(eyeAlone('Left eye cornea clear.'), null, 'a finding'); eq(eyeAlone('Left.'), null, 'no eye');

// ---- a reminder: the doctor's own words, for this visit only. "|" in front of the words that are kept.
for (const [t, want] of [['Remind me to check the angle again.', 'check the angle again'], ['Chart, remind me to call Dr. Kim', 'call Dr. Kim'], ["Don't let me forget to ask about her driving", 'ask about her driving'], ['Don\u2019t let me forget the drops', 'the drops'], ["Don't let me forget about the plugs", 'the plugs'], ["Don't forget to give her samples", 'give her samples'],
  ['Can you remind me before she leaves to recheck the pressure, left eye?', 'before she leaves to recheck the pressure, left eye'], ['Remind me not to dilate the left eye', 'not to dilate the left eye'], ['Remind me never to use timolol on her', 'never to use timolol on her'], ['Remind me after dilation to look at the periphery', 'after dilation to look at the periphery'], ['Remind me when I sign to add the code', 'when I sign to add the code'],
  ['Remind me when she comes back from imaging to check the pressure', 'when she comes back from imaging to check the pressure'], ['Remind me about the plugs before she leaves', 'the plugs before she leaves'], ['Remind me before she leaves about the plugs', 'before she leaves about the plugs'], ['Remind me I need to do gonio', 'I need to do gonio'], ['Remind me she needs a refill', 'she needs a refill'], ['Remind me: check the angle', 'check the angle'], ['Set a reminder to call the lab', 'call the lab'], ['Um, just remind me to check the lids', 'check the lids'], ['Wait. Remind me to check the lids', 'check the lids'],
  ['Okay, please remind me that her sister has glaucoma', 'her sister has glaucoma'], ['Remind me also to check the lids', 'check the lids'], ['Remind me today to call her', 'today to call her'], ['remind me to tell her to come back in two weeks', 'tell her to come back in two weeks'],
  ['Before she leaves, remind me to check the angle.', 'before she leaves, check the angle'], ['In ten minutes remind me to check the pressure', 'in ten minutes, check the pressure'], ['Hm, remind me to check the lids', 'check the lids'], ['When she is dilated, please remind me to look at the periphery', 'when she is dilated, look at the periphery'],
  // these ask for the record
  ...['Remind me about the laser', 'Remind me again about her allergies', 'Remind me please about the laser', 'Remind me of her history', 'Remind me what the pressure was', 'Remind me in what year she had the surgery', 'Remind me to which doctor we sent her?', 'Remind me when she had the laser', 'Remind me when she is back on the schedule', 'Remind me that drug she could not tolerate', 'Remind me her last pressure', 'Remind me the plan', 'Remind me why we stopped timolol', 'Remind me if she ever had a laser', 'Remind me which eye had the injection',
  // and these nothing of the kind
  'Remind me to', 'Remind me', 'I will remind her to use the drops', 'She reminded me to check it', 'Patient reminded to use drops', 'Reminder letter sent', 'Please remind her to come back'].map((x) => [x, null])]) eq(reminder(t)?.text ?? null, want, 'a reminder: ' + t);
// nothing here rings: where the words name a time, the answer says so first, and keeps them all the same
for (const t of ['tomorrow to call her', 'in ten minutes to check the pressure', 'in 10 minutes to check the pressure', 'at 3 to call', 'at 10 to call', 'at 17:00 to call', 'at half past two to call', 'to call her on the 14th', 'to call in January', 'to check it at every visit', 'to call later this week', 'at the next visit to do a field', 'to do a field at the next visit', 'to call her tomorrow morning', 'to call her on Monday', 'to check the culture in two days please', 'to check it in an hour', 'to check it in a bit', 'to call the lab at noon', 'to call the lab this afternoon', 'to dilate her when she\u2019s back', 'to repeat the field at the follow-up']) { const r = reminder('Remind me ' + t); eq(!!r?.timed && r.text.length > 5, true, 'kept, and it says that nothing rings: ' + t); }
for (const t of ['to check the angle again', 'at the end of the visit to look at the right lid', 'to order the MRI', 'to look in the right eye again']) eq(reminder('Remind me ' + t)?.timed, false, 'no time in it: ' + t);
// while somebody dictates: every sentence of its own, and what may be a finding behind a comma stands in the text as well
for (const [t, words, rest] of [['Remind me to check gonio. Lens clear both eyes.', ['Remind me to check gonio.'], 'Lens clear both eyes.'], ['Remind me to check gonio, lens clear both eyes.', ['Remind me to check gonio, lens clear both eyes.'], 'lens clear both eyes.'], ['Remind me to check gonio, left eye.', ['Remind me to check gonio, left eye.'], ''], ['Remind me to check gonio, left eye, lens 2 plus.', ['Remind me to check gonio, left eye, lens 2 plus.'], 'left eye, lens 2 plus.'],
  ['Remind me to call Dr. Kim. Cornea clear.', ['Remind me to call Dr. Kim.'], 'Cornea clear.'], ['Lens clear. Remind me to check gonio.', ['Remind me to check gonio.'], 'Lens clear.'], ['Pressure 28 right eye. Um, remind me to check the lids.', ['Um, remind me to check the lids.'], 'Pressure 28 right eye.'], ['Denies flashes. Remind me not to dilate her.', ['Remind me not to dilate her.'], 'Denies flashes.'],
  ['Remind me to check gonio, her pressure is 28 right eye.', null, 'her pressure is 28 right eye.'], ['Remind me to check gonio, on the right a small papilloma.', null, 'on the right a small papilloma.'], ['Remind me to call her - cornea clear both eyes.', null, 'cornea clear both eyes.'], ['Can you remind me to check the angle, lens clear both eyes?', null, 'lens clear both eyes?'], ['Remind me to call her, but the left eye hurts.', null, 'but the left eye hurts.'], ['Remind me to check it, after dilation 34 and 16.', null, 'after dilation 34 and 16.'], ['Remind me not to dilate her, narrow angles both eyes.', null, 'narrow angles both eyes.'],
  ['Remind me to check the angle, right eye, sorry, left eye.', null, ''], ['Remind me to check the angle, before she leaves.', null, ''], ['Remind me to check gonio. Remind me to call Dr. Kim.', ['Remind me to check gonio.', 'Remind me to call Dr. Kim.'], ''], ['What was the last pressure? Remind me to recheck it.', ['What was the last pressure?', 'Remind me to recheck it.'], ''], ['Remind me to check gonio. Last pressure?', ['Remind me to check gonio.', 'Last pressure?'], ''], ['Remind me to check gonio. Left eye.', ['Remind me to check gonio. Left eye.'], ''],
  ['Remind me. To check the angle. Lens clear.', ['Remind me. To check the angle.'], 'Lens clear.'], ['Remind me to. Check the angle.', ['Remind me to. Check the angle.'], ''], ['Remind me. Lens clear.', ['Remind me.'], 'Lens clear.'],
  // said right behind it, with no question mark: dictated, however much it sounds like a question
  ...['Had cataract surgery both eyes.', 'Last pressure was 22 right eye.', 'Has a scar on the left cornea.', 'Is using timolol twice a day.', 'Was treated with Avastin left eye.', 'Latest OCT shows fluid left eye.', 'Does not see well at night.', 'Check pressure in 2 weeks.', 'Start prednisolone left eye. Last pressure was 22.'].map((f) => ['Remind me to check gonio. ' + f, ['Remind me to check gonio.'], f]),
  // no comma, or behind it words of no list
  ...['Remind me to check gonio lens clear both eyes.', 'Remind me to check gonio and the cornea is clear in both eyes.', 'Remind me to call her daughter pressure 28 right eye.'].map((f) => [f, [f], f]), ...['with rubeosis.', 'of note a nevus temporally.', 'since yesterday blurry.', 'now redness and discharge.', 'but no shingles rash.', 'for the last month blurry.'].map((f) => ['Remind me to check gonio, ' + f, null, f]),
  ['Remind me to. Lens clear both eyes.', ['Remind me to.'], 'Lens clear both eyes.'], ['Reminder: refill Cosopt.', null, ''], ['Remind me, please, to check the angle.', null, ''], ['Remind me, before she leaves, to check the angle.', null, ''], ['Remind me to call her, and give her the drops.', null, ''],
  ['Lens clear. Before she leaves, remind me to check the angle.', ['Before she leaves, remind me to check the angle.'], 'Lens clear.'], ['Lens clear, remind me to check the angle.', ['remind me to check the angle.'], 'Lens clear.'],
  ['Last pressure? No, remind me to check the lids.', ['Last pressure?', 'No, remind me to check the lids.'], ''], ['Remind me to check the angle. No cells.', ['Remind me to check the angle.'], 'No cells.'], ['Remind me tomorrow to call her.', ['Remind me tomorrow to call her.'], '']]) {
  const h = heard(t, true); if (words) eq(h.asks.map((x) => x.words), words, 'reminder and dictation: ' + t); eq(h.rest, rest, 'and in the text: ' + t); if (!/^Remind me( to)?\. Lens/.test(t)) eq(h.asks.some((x) => x.what === 'remind'), true, t); }
{ const text = (t, live) => heard(t, live).asks.filter((x) => x.what === 'remind').map((x) => reminder(x.ask)?.text ?? null);
  eq(text('Remind me to check the angle. No, the lids.', true), ['check the angle. No, the lids'], 'a correction stands with it'); eq(text('Remind me to check the angle. Never mind.', true), [null], 'taken back'); for (const x of ['No, forget it.', 'Never mind that.', 'Cancel the reminder.', 'Scratch that.']) { eq(text('Remind me to check the angle. ' + x, true), [null], 'taken back: ' + x); eq(heard('Remind me to check the angle. ' + x, true).rest, '', 'and not in the text'); } eq(text('Remind me to check gonio. And the plugs.', false), ['check gonio. And the plugs'], 'nothing is dictated: a remark belongs to it'); eq(text('Cornea clear. Remind me to recheck the pressure.', false), ['recheck the pressure'], 'typed behind something else'); }
// random: findings, questions and reminders in any order; every sentence is where it belongs, none is lost
{ const F = ['Lens 2 plus NS right eye.', 'No cells.', 'Vision 20/40 left eye.', 'Denies flashes.', 'Had a laser both eyes.', 'Last pressure was 22.', 'Pressure 28 right eye.', 'Macula flat both eyes.'], R = ['Remind me to check the angle.', 'Remind me not to dilate her.', "Don't let me forget the plugs.", 'Um, remind me to call Dr. Kim.', 'Can you remind me to give her samples?', 'Remind me when I sign to add the code.', 'Remind me tomorrow to call the lab.'];
  let seed = 7; const pick = (a) => a[(seed = (seed * 48271) % 2147483647) % a.length];
  for (let i = 0; i < 600; i++) { const mix = Array.from({ length: 2 + (i % 4) }, () => pick([F, R])).map((k) => [k, pick(k)]); if (!mix.some(([k]) => k === R)) continue;
    const h = heard(mix.map(([, x]) => x).join(' '), true); eq([h.asks.map((x) => x.words), h.rest], [mix.filter(([k]) => k === R).map(([, x]) => x), mix.filter(([k]) => k === F).map(([, x]) => x).join(' ')], 'random: ' + mix.map(([, x]) => x).join(' ')); }
  for (const r of R) for (const f of F) for (const sep of [', ', ' - ', '; ']) { const h = heard(r.replace(/[.?]$/, sep) + f, true); eq(h.rest, f, 'behind "' + sep + '": ' + r + f); eq(h.asks[0].words.includes(f), true, 'and in the reminder'); } }
for (const t of ['Chart, remind me to check the angle.', 'Remind me to check the angle.', 'Lens clear. Remind me to check the angle.']) eq(questions(t).length + (freely(t) ? 1 : 0), 0, 'never taken out of a dictation by itself: ' + t);
for (const t of ['Chart, remind me to check the angle.', 'Chart, don\u2019t let me forget the plugs.', 'Chart, can you remind me not to dilate her.', 'Chart, remind me to give timolol 0.5% samples.', 'Chart, remind me to check the 1.5 mm nevus left eye.', 'Chart, remind me to call her at 4 p.m. about the MRI.', 'Chart, remind me to call Dr. Kim.']) eq(unclear('Lens clear. ' + t), t, 'but the page offers it: ' + t);

// ---- an answer
const say = (a) => a.say.map((c) => { if (!CLIPS[c]) { bad++; console.error('no such clip: ' + c); return '??'; } return CLIPS[c].text; }).join(' ');
const visit = (day, f, amended = false) => ({ encounter_id: day, date_of_service: day, amended, ...f });
const base = (o = {}, ctx = {}) => ({ encounter_id: 'now', date_of_service: '2026-12-22', findings: {}, ...o, context: { trend: [visit('2026-11-03', { iop_od: 18, iop_os: 16, va_cc_od: '20/25 -2', va_sc_os: 'CF 3 FT' }), visit('2025-06-21', { iop_od: 20, iop_os: 21 })], treatments: [], allergies: [], medications: [], previous: [], asked: {}, pressure: null, ...ctx } });
const all = { assessment: true, plan: true, back: true }, ask = (what, eye, enc, heard = all) => answer({ what, eye }, enc, heard, (d) => d);
const said = (what, eye, enc, want, msg, heard) => eq(say(ask(what, eye, enc, heard)), want, msg);
said('pressure', 'OD', base(), 'Pressure. Right eye. eighteen on November third', 'the last signed one, with eye and date');
said('pressure', null, base({ findings: { iop_od: 17, iop_os: 15 } }), 'Pressure. Right eye. seventeen today. eighteen on November third Left eye. fifteen today. sixteen on November third', 'no eye said: both, each by its name');
said('pressure', 'OD', base({}, { trend: [visit('2025-06-21', { iop_od: 20 })] }), 'Pressure. Right eye. twenty on June twenty-first twenty twenty-five', 'another year is said');
said('pressure', 'OD', base({}, { trend: [visit('2026-11-03', { iop_od: 18 }, true)] }), 'Pressure. Right eye. Please look at the screen.', 'a corrected note is not read out');
said('pressure', 'OD', base({ findings: { iop_od: 17 } }, { trend: [visit('2026-11-03', { iop_od: 18 }, true)] }), 'Pressure. Right eye. Please look at the screen.', 'nor half of it');
said('pressure', 'OD', base({}, { trend: [] }), 'Pressure. Right eye. Nothing on file.', 'nothing');
said('pressure', 'OD', base({ findings: { iop_od: 17.5 } }, { trend: [] }), 'Pressure. Right eye. Please look at the screen.', 'a decimal');
said('pressure', 'OD', base({ findings: { iop_od: 17 } }), 'Pressure. Right eye. Please look at the screen.', "today's note says something else than the technician", { ...all, noted: { iop_od: 27 } });
said('pressure', 'OD', base({}, { mixed_up: { task_id: 1 } }), 'Please look at the screen.', 'a chart two people shared');
said('pressure', 'OD', base({}, { newer_visit: '2026-12-23' }), 'Please look at the screen.', 'an older visit');
said('vision', 'OD', base(), 'Vision. Right eye. twenty twenty-five minus two with correction on November third', 'letters missed, and how it was measured');
said('vision', 'OS', base(), 'Vision. Left eye. Please look at the screen.', 'counting fingers is not said in front of the patient');
const goal = (o = {}) => ({ OD: { target: { mmhg: 16, on: '2026-05-02', by: 'x' }, highest: { mmhg: 31, on: '2024-02-10', amended: false } }, OS: { target: null, highest: { mmhg: 24, on: '2024-02-10', amended: true } }, words: [], tests: [], ...o });
said('target', 'OD', base({}, { pressure: goal() }), 'Target. Right eye. sixteen on May second', 'target'); said('target', 'OS', base({}, { pressure: goal() }), 'Target. Left eye. Nothing on file.', 'no target');
said('target', 'OD', base({}, { pressure: goal({ words: [{ said: 'Target now 12.', on: '2026-11-03' }] }) }), 'Target. Right eye. Please look at the screen.', 'newer words about the target');
said('target', 'OD', base(), 'Nothing on file.', 'no glaucoma'); said('target', 'OS', base({}, { pressure: goal({ words: [{ said: 'Target 14 OS.', on: '2026-11-03' }] }) }), 'Target. Left eye. Please look at the screen.', 'a target only in the words of a note');
said('highest', 'OD', base(), 'Please look at the screen.', 'no glaucoma: only the visits on the page are known'); eq(ask('highest', 'OD', base({ findings: { iop_od: 34 } }, { trend: [visit('2025-01-01', { iop_od: 38 })] })).lines[0], 'Right eye: 38 on 2025-01-01', 'and shown');
said('highest', 'OD', base({ findings: { iop_od: 14 } }, { pressure: goal() }), 'Highest. Right eye. Please look at the screen.', "a higher one in today's note", { ...all, noted: { iop_od: 44 } }); said('highest', 'OD', base({ findings: { iop_od: 44 } }, { pressure: goal() }), 'Highest. Right eye. Please look at the screen.', 'the note corrected it', { ...all, noted: { iop_od: 14 } });
said('pressure', 'OD', base({}, { trend: Array.from({ length: 8 }, (_, i) => visit(`2026-0${i + 1}-01`, { va_cc_od: '20/20' })) }), 'Pressure. Right eye. Please look at the screen.', 'not at the last 8 visits: there may be an older one');
said('pressure', 'OD', base({}, { trend: [visit('2005-06-21', { iop_od: 20 })] }), 'Pressure. Right eye. Please look at the screen.', '2005 is not said'); said('pressure', 'OD', base({}, { other_charts: [{ patient_id: 'x' }] }), 'Please look at the screen.', 'a second chart');
 said('highest', 'OD', base({}, { pressure: goal() }), 'Highest. Right eye. thirty-one on February tenth twenty twenty-four', 'highest');
said('highest', 'OD', base({ findings: { iop_od: 34 } }, { pressure: goal() }), 'Highest. Right eye. thirty-four today.', 'today is higher'); said('highest', 'OS', base({}, { pressure: goal() }), 'Highest. Left eye. Please look at the screen.', 'highest from a corrected note');
const shot = (eye, on, drug, o = {}) => ({ treatment_id: eye + on + drug, code: '67028', name: 'Intravitreal injection', eye, drug, done_on: on, encounter_id: on, ...o });
said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-11-10', 'aflibercept 2 mg (Eylea)'), shot('OS', '2026-10-01', 'bevacizumab (Avastin)')] }), 'Last injection. Left eye. Eylea. November tenth six weeks ago.', 'the last one of that eye');
said('before', 'OS', base({ findings: { iop_os: 15 } }, { treatments: [shot('OS', '2026-11-10', 'aflibercept 2 mg (Eylea)')], allergies: [{ substance: 'Povidone-iodine', reaction: 'rash' }] }), 'Last injection. Left eye. Eylea. November tenth six weeks ago. Please look at the screen.', 'before an injection: the last one, then always the screen');
eq(ask('before', 'OS', base({ findings: { iop_os: 15 } }, { treatments: [shot('OS', '2026-11-10', 'aflibercept 2 mg (Eylea)')], allergies: [{ substance: 'Povidone-iodine', reaction: 'rash' }] })).lines,
  ['Allergy: Povidone-iodine (rash)', 'Left eye: aflibercept 2 mg (Eylea), 2026-11-10 (6 weeks before this visit)', 'Pressure, left eye: 15 today, 16 on 2026-11-03'], 'and what it shows');
eq(answer({ what: 'before', eye: null, quiet: true }, base({}, { treatments: [shot('OS', '2026-11-10', null)] }), {}, String).say, ['look'], 'asked which eye is next: the last eye is not said, it would sound like the answer');
said('before', 'OS', base({}, { treatments: [shot('OS', '2026-11-10', null)] }), 'Last injection. Left eye. Please look at the screen.', 'said once'); said('before', 'OD', base({}, { mixed_up: { task_id: 1 } }), 'Please look at the screen.', 'a chart two people shared');
eq(ask('before', 'OS', base({ findings: { iop_os: 34 } }, { mixed_up: { task_id: 1 }, allergies: [{ substance: 'Povidone-iodine', reaction: 'anaphylaxis' }] })).lines,
  ['Allergy: Povidone-iodine (anaphylaxis)', 'This chart may hold entries of another person. Please read it on the page.', 'Pressure today, left eye: 34'], 'and nothing on file is hidden there');
said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-12-22', 'faricimab')] }), 'Last injection. Left eye. faricimab. December twenty-second', 'earlier the same day: no "zero days"');
said('injection', 'OD', base({}, { treatments: [shot('OS', '2026-11-10', 'faricimab (Vabysmo)')] }), 'Last injection. Right eye. Nothing on file.', 'the other eye had one');
said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-11-10', 'aflibercept-abzv')] }), 'Last injection. Left eye. Please look at the screen.', 'a drug the voice does not know');
said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-11-10', null)] }), 'Last injection. Left eye. Please look at the screen.', 'no drug recorded');
said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-11-10', 'aflibercept 8 mg (Eylea HD)')] }), 'Last injection. Left eye. Eylea, H D. November tenth six weeks ago.', 'another strength is another drug');
said('injection', 'OD', base({}, { treatments: [shot('OD', '2026-11-10', 'faricimab'), shot('NA', '2026-12-01', 'faricimab')] }), 'Last injection. Right eye. Please look at the screen.', 'a later one whose eye nobody recorded');
said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-11-25', 'faricimab')] }), 'Last injection. Left eye. faricimab. November twenty-fifth', '27 days are not three weeks'); eq(ask('injection', 'OS', base({}, { treatments: [shot('OS', '2026-11-25', 'faricimab')] })).lines, ['Left eye: faricimab, 2026-11-25 (3 weeks 6 days before this visit)'], 'to the day on the screen');
said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-11-10', null, { name: 'Avastin OS', code: null })] }), 'Last injection. Left eye. Please look at the screen.', 'typed in under a name of its own'); said('injection', 'OS', base({}, { treatments: [shot('OS', '2026-12-01', null, { name: 'IVT Eylea', code: null }), shot('OS', '2026-11-10', 'faricimab')] }), 'Last injection. Left eye. Please look at the screen.', 'and later than the last known one');
said('allergies', null, base({}, { allergies: [{ substance: 'Sulfa' }] }), 'Please look at the screen.', 'allergies are shown'); said('allergies', null, base(), 'Please look at the screen.', 'an empty list is not "none"');
said('allergies', null, base({}, { asked: { allergies: { known_none: true, asked_on: '2026-12-22' } } }), 'Please look at the screen.', 'asked, and none: shown with its day, never said'); eq(ask('allergies', null, base({}, { asked: { allergies: { known_none: true, asked_on: '2023-12-22' } } })).lines, ['No known allergies, asked 2023-12-22'], 'with its day'); said('allergies', null, base({}, { asked: { allergies: { known_none: true, asked_on: '2026-12-22' } } }), 'Please look at the screen.', 'an allergy was spoken of today', { ...all, allergy: true });
said('thickness', null, base({}, { pressure: goal({ tests: [{ said: 'Pachymetry 520 right, 515 left.', on: '2026-05-02' }] }) }), 'Please look at the screen.', 'thickness is only shown');
said('visit', null, base({}, { previous: [{ date_of_service: '2026-11-03' }] }), 'It is on the screen.', 'last visit'); said('visit', null, base(), 'Nothing on file.', 'no visit');
said('missing', null, base(), 'Not heard yet. Plan. Return visit.', 'what is missing', { assessment: true, plan: false, back: false }); said('missing', null, base(), 'Please look at the screen.', 'never said that all is there');
{ const h = heardSoFar('Lens clear. Assessment: cataract. Plan: observe.'); eq([h.assessment, h.plan, h.back], [true, true, false], 'heard so far'); eq(heardSoFar('Return in 6 months.').back, true, 'return'); }
for (const t of ['Here for glaucoma follow up. No plan to change insurance. Impression tonometry not done.', 'Diagnosis of diabetes in 2010. Artificial tears needed. Insurance plan changed.']) { const h = heardSoFar(t); eq([h.assessment, h.plan, h.back], [false, false, false], 'mentions are no headings: ' + t); }
for (const t of ['RTC 6 months', 'See in six months.', 'Come back in a week.']) eq(heardSoFar(t).back, true, t);
{ const h = heardSoFar('Assessment, cataract. Plan, observe.', { findings: {}, follow_up: '' }); eq([h.assessment, h.plan], [false, false], 'a note with empty boxes'); }
for (const t of ['Patient gets hives from penicillin', 'Anaphylaxis to Keflex last year', 'Cannot take sulfa, rash', 'Reaction to sulfa', "She can't tolerate brimonidine"]) eq(heardSoFar(t).allergy, true, t); eq(heardSoFar('Pupils reactive.').allergy, false, 'pupils');
eq(acuity('20/20'), ['n20', 'n20'], 'acuity'); for (const v of ['HM', 'LP', '20/23', 'CF', '20/40+2', null, '']) eq(acuity(v), null, 'not said: ' + v);
eq(dateClips('2025-01-01', '2026-01-01'), ['m1', 'd1', 'n20', 'n25'], 'year'); eq(agoClips(1), ['n1', 'day_ago'], 'one day'); eq(agoClips(200), [], 'only what is exact');
for (let d = 0; d < 800; d++) for (const c of agoClips(d)) if (!CLIPS[c]) eq(c, 'a clip', 'days ago ' + d);
for (let v = 0; v < 100; v++) if (CLIPS['n' + v]?.text === undefined) eq(v, 'a clip', 'number');

// ---- scans
const st = (id, kind, at, eyes, status = 'stored') => ({ study_id: id, kind, eye: 'OU', study_at: at, study_local: null, created_at: at, instances: eyes.map((e, i) => ({ instance_id: id + i, status, laterality: e })) });
const S = [st('a', 'oct_macula', '2026-01-01T10:00:00Z', ['OD', 'OS']), st('b', 'oct_macula', '2026-06-01T10:00:00Z', ['OD']), st('c', 'oct_macula', '2026-08-01T10:00:00Z', ['OD'], 'withdrawn'), st('d', 'fundus_photo', '2026-08-01T10:00:00Z', ['OS']), st('e', 'oct_nerve', '2026-03-01T10:00:00Z', ['NA'])];
eq(scansFor(S, 'oct', 'OD').map((x) => x.s.study_id + x.eye), ['bOD', 'aOD', 'eNA'], 'newest first, never a withdrawn one or the other eye; one without an eye under its own name'); eq(scansFor(S, 'oct', 'OS').map((x) => x.s.study_id + x.eye), ['aOS', 'eNA'], 'left'); eq(scansFor(S, 'field', null), [], 'none');
eq(scansFor([{ ...st('old', 'oct_macula', null, ['OD']), created_at: '2026-12-22T10:00:00Z' }, st('new', 'oct_macula', '2026-11-22T10:00:00Z', ['OD'])], 'oct', 'OD').map((x) => x.s.study_id), ['new', 'old'], 'one without a date is not the newest');

// ---- its own voice
const A = 'Pressure. Right eye. eighteen on November third';
for (const h of ['Pressure, right eye, 18 on November 3rd.', 'Right eye. 18 on November 3.', 'Ride eye 18', 'write I. Eighteen.', 'November 3rd', '']) eq(own(A, h), true, 'the answer itself: ' + h);
for (const h of ['Right eye 18 on November 3rd. Lens clear.', 'left eye 18', 'Pressure right eye 19', 'cornea clear', 'right eye 18 no', 'eye right', 'Right eye 18 on November 3rd 18', 'Stop timolol.', 'right eye 81']) eq(own(A, h), false, 'somebody else: ' + h);
eq(own('Vision. Right eye. twenty twenty-five', '20 25'), true, 'digits run together'); eq(own('Last injection. Left eye. Eylea. November tenth six weeks ago.', 'Last injection left eye Eylea November 10th 6 weeks ago.'), true, 'injection');
eq(norm('twenty twenty-five'), ['2025'], 'numbers'); eq(own('Last injection. Left eye. Eylea, H D. October thirtieth', 'Last injection, left eye, ilea HD, October 30s.'), true, 'as the engine writes it');
{ const doctor = Array.from({ length: 500 }, (_, i) => (i % 3 ? 0.08 : 0.001)), low = doctor.map((x) => x * 0.1), full = 'Pressure. Right eye. 18 on November 3rd.';
  for (const floor of [0.001, 0.005, 0.01, 0.014]) {      // the room by itself; the doctor at 0.1
    const at = (n, x) => Array.from({ length: n }, (_, i) => (i % 5 ? x : floor)), usual = at(500, 0.1), N = 'Pressure. Right eye. 17 today. Left eye. 19 today. Nothing on file.', is = (heard, voice, then, want) => eq(judge(N, heard, false, [...at(200, voice), ...at(100, then)], usual, 200), want, `room ${floor}, voice ${voice}, then ${then}: ${heard}`);
    for (const h of ['Right eye 17. Corneal ulcer.', 'Nothing on file. Cornea clear.', 'Left eye. Corneal ulcer.', '70 today. Corneal ulcer.', 'File. Corneal ulcer.', 'Right eye 17 today.']) is(h, 0.022, 0.1, 'keep');
    is(N, 0.022, floor, 'drop'); for (const h of ['Right eye 17 today.', 'Pressure right eye 17.']) { is(h, 0.018, 0.03, 'keep'); is(h, floor, 0.1, 'keep'); is(h, floor, 0.025, 'keep'); }
    for (const h of ['Left eye.', '18.', 'Corneal ulcer.', 'Right eye 18.']) { is(h, floor, 0.1, 'write'); is(h, floor, 0.03, 'write'); }
  }
  eq(judge(A, '', false, low, doctor), 'drop', 'nothing was heard'); eq(judge(A, '', false, doctor, doctor), 'keep', 'loud, and the engine has no words for it'); eq(judge(A, full, false, low, doctor), 'drop', 'a trace of the voice'); eq(judge(A, 'Right eye.', false, low, doctor), 'keep', 'two words of it are as likely the doctor, in a low voice');
  { const quiet = Array(200).fill(0.001), soft = doctor.map((x) => x * 0.2); for (const h of ['Right eye.', '18.', 'Right eye 18.', 'Corneal ulcer.']) eq(judge(A, h, false, [...quiet, ...soft], doctor, 200), 'write', 'said softly after a voice that is not heard: ' + h);
    const faint = doctor.map((x) => x * 0.1); eq(judge(A, 'November 3rd. Corneal ulcer.', false, [...faint, ...doctor], doctor, faint.length), 'keep', 'the end of a faint voice, and the doctor'); } eq(judge(A, full, false, doctor, doctor), 'mute', 'as loud as a person: somebody may have spoken over it');
  eq(judge(A, 'Lens clear.', false, doctor, doctor), 'keep', 'the doctor'); eq(judge(A, 'Lens clear.', false, low, doctor), 'keep', 'the doctor, in a low voice'); eq(judge(A, 'right eye', true, low, doctor), 'keep', 'speech without words');
  const long = [...low, ...low], two = long.map((x, i) => (i > 300 && i < 340 ? 0.08 : x)); eq(judge(A, 'Right eye.', false, two, doctor), 'keep', 'two words of the answer said by the doctor over a long answer'); eq(judge(A, 'Right eye.', false, doctor, doctor), 'keep', 'and that does not turn the voice off');
  const then = [...low, ...doctor]; eq(judge(A, 'Lens clear both eyes.', false, then, doctor, low.length), 'write', 'said after a voice the microphone does not hear'); eq(judge(A, 'Right eye.', false, then, doctor, low.length), 'keep', 'words that the answer had, after a trace of it'); eq(judge(A, 'Lens clear both eyes.', false, then, doctor, low.length + 40), 'keep', 'begun while it spoke'); eq(judge(A, 'Eighteen on November 3rd lens clear.', false, then, doctor, low.length), 'keep', 'an echo that comes late'); eq(judge(A, '', true, low, doctor), 'keep', 'speech without any word');
  eq(judge(A, full + ' Lens clear.', false, doctor, doctor), 'mute', 'both'); }
// ---- asked by press: no "chart" needed; what was asked, and what the doctor dictated behind it
for (const [t, q, rest] of [['Can she take timolol, allergic to sulfa.', 'Can she take timolol', 'allergic to sulfa.'], ['Can she take timolol, no asthma.', 'Can she take timolol', 'no asthma.'], ['Can she take Diamox, wheezes at night.', 'Can she take Diamox', 'wheezes at night.'], ['Which pressure drops are left, discussed surgery.', 'Which pressure drops are left', 'discussed surgery.'],
  ['Can she take timolol, left eye?', 'Can she take timolol, left eye?', ''], ['Can she take timolol, sorry, Diamox.', 'Can she take timolol, sorry, Diamox.', ''], ['Can she take timolol, right?', 'Can she take timolol, right?', ''], ['Can she take timolol, with her asthma?', 'Can she take timolol, with her asthma?', ''],
  ['Last pressure? Can we start timolol both eyes?', 'Last pressure?', 'Can we start timolol both eyes?'], ['Last pressure right eye? Can she come back in two weeks?', 'Last pressure right eye?', 'Can she come back in two weeks?']]) { const h = heard(t, true); eq([h.asks.map((x) => x.words).join('|'), h.rest], [q, rest], 'said behind a whole question it is dictated: ' + t); }
{ const h = (t, live = true) => { const { asks, rest } = heard(t, live); return [asks.map((q) => [q.what, q.eye, q.words]), rest]; };
  for (const [t, want, rest = ''] of [
    ['Last pressure right eye?', [['pressure', 'OD', 'Last pressure right eye?']]], ['Last pressure. Right eye.', [['pressure', 'OD', 'Last pressure. Right eye.']]], ['Chart, last pressure, right eye.', [['pressure', 'OD', 'Chart, last pressure, right eye.']]],
    ['Show me the last OCT of the left eye.', [['oct', 'OS', 'Show me the last OCT of the left eye.']]], ['Why was timolol stopped?', [['free', null, 'Why was timolol stopped?']]], ['timolol', [['free', null, 'timolol']]], ['Any history of uveitis', [['free', null, 'Any history of uveitis']]],
    ['Last pressure? Last vision left eye?', [['pressure', null, 'Last pressure?'], ['vision', 'OS', 'Last vision left eye?']]], ['Last pressure right eye? Why was timolol stopped?', [['pressure', 'OD', 'Last pressure right eye?'], ['free', null, 'Why was timolol stopped?']]],
    ['She had a laser in March. When was that?', [['free', null, 'She had a laser in March. When was that?']]], ['When did she see Dr. Kim?', [['free', null, 'When did she see Dr. Kim?']]], ['Was the pressure ever above 30.5?', [['free', null, 'Was the pressure ever above 30.5?']]],
    ['Last pressure right eye? Cornea clear left eye.', [['pressure', 'OD', 'Last pressure right eye?']], 'Cornea clear left eye.'], ['Why was timolol stopped? Lens clear both eyes. Macula flat.', [['free', null, 'Why was timolol stopped?']], 'Lens clear both eyes. Macula flat.'],
    ['Last pressure, right eye, cornea clear in the left eye.', [['pressure', 'OD', 'Last pressure, right eye']], 'cornea clear in the left eye.'], ['Last vision, plan, tears.', [['vision', null, 'Last vision']], 'plan, tears.'], ['Any cataract, glaucoma or diabetes?', [['free', null, 'Any cataract, glaucoma or diabetes?']]],
    ...[['What drops does he take?', 'medicines'], ['Which drops is she using?', 'medicines'], ['When was she last here?', 'visit'], ['What did we decide last time?', 'visit'], ['What did the exam show last time?', 'exam'], ['Any lasers?', 'treatments'], ['What treatments has she had?', 'treatments'], ['Any surgeries?', 'free'], ['What procedures has she had?', 'free'], ['Highest pressure ever?', 'highest'],
      ['Last pressure right eye and left eye.', 'pressure', 'OU'], ['Has she had surgery in the left eye?', 'free'], ['What happened in March?', 'free'], ['When was the cataract surgery?', 'free'], ['What was the best vision?', 'free']].map(([t, w, e = null]) => [t, [[w, e, t]]]),
    ['Last pressure right eye. 18 today. No cells.', [['pressure', 'OD', 'Last pressure right eye.']], '18 today. No cells.'], ['', []], ['Um.', []], ['So, uh', []], ['You', []]]) eq(h(t), [want, rest], 'asked by press: ' + t);
  eq(h('Last pressure right eye? Cornea clear left eye.', false), [[['pressure', 'OD', 'Last pressure right eye? Cornea clear left eye.']], ''], 'nothing is being dictated: every word is shown with the question');
  // what is said behind a question: a correction or its eye belongs to it, the eye of a finding to the finding
  for (const [t, want, rest = ''] of [
    ...[['Last pressure right eye. Sorry, left eye.', 'pressure', 'OS'], ['Last pressure right eye. No, left eye.', 'pressure', 'OS'], ['Last pressure, right eye, I mean left eye.', 'pressure', 'OS'], ['Last pressure right eye. Left eye, sorry.', 'pressure', 'OS'], ['Last pressure right eye. Left eye.', 'pressure', null], ['Last pressure. No, last vision.', 'vision', null],
      ['Last pressure right eye. And the left eye.', 'pressure', null], ['Last pressure right eye? Thank you.', 'pressure', 'OD'], ['Last vision left eye, thank you.', 'vision', 'OS'], ['Okay, last pressure right eye.', 'pressure', 'OD'], ["Let's see the last OCT left eye.", 'oct', 'OS'], ['Last pressure right eye. Never mind.', 'pressure', 'OD']].map(([t, w, e]) => [t, [[w, e, t]]]),
    ['Last pressure? Left eye. Corneal ulcer.', [['pressure', null, 'Last pressure?']], 'Left eye. Corneal ulcer.'], ['Last pressure, left eye, corneal ulcer.', [['pressure', null, 'Last pressure']], 'left eye, corneal ulcer.'], ['Why was timolol stopped. Left eye. Corneal ulcer.', [['free', null, 'Why was timolol stopped.']], 'Left eye. Corneal ulcer.'],
    ['Why was timolol stopped. Cornea clear left eye.', [['free', null, 'Why was timolol stopped.']], 'Cornea clear left eye.'], ['Right eye. Cornea clear. Last pressure left eye?', [['pressure', 'OS', 'Last pressure left eye?']], 'Right eye. Cornea clear.'], ['Drusen. Last pressure left eye?', [['pressure', 'OS', 'Last pressure left eye?']], 'Drusen.'],
    ...['Has trace cell left eye.', 'Open angles both eyes.', 'Repeat OCT in three months.', 'Did not tolerate timolol. Stop timolol.', 'Subretinal fluid left eye.', 'Is stable.', 'Was dilated.', 'Do OCT macula left eye.', 'Close follow-up in one week.', 'Patient reports pain. Cornea clear.', 'And lens clear.'].map((r) => ['Last pressure? ' + r, [['pressure', null, 'Last pressure?']], r]),
    ...['trace cell left eye.', 'subretinal fluid left eye.', 'no cells.', 'two plus NS both eyes.', 'IOL centered.', 'clear cornea.', 'guttata both eyes.', 'corneal ulcer in the left eye.'].map((r) => ['Last pressure right eye, ' + r, [['pressure', 'OD', 'Last pressure right eye']], r]),
    ['Last vision? Cornea clear left eye. When was the last laser?', [['vision', null, 'Last vision?'], ['treatments', null, 'When was the last laser?']], 'Cornea clear left eye.'], ['Thank you.', []]]) eq(h(t), [want, rest], 'behind a question by press: ' + t);
  // while dictating one sentence is the question, whatever else sounds like one
  for (const [t, asks, rest] of [
    ['Remind me why we stopped Combigan. Start timolol left eye. Return in one week.', ['Remind me why we stopped Combigan.'], 'Start timolol left eye. Return in one week.'], ['Problem list. Start timolol left eye.', ['Problem list.'], 'Start timolol left eye.'], ['Pull up the field from last year. Cup to disc 0.8 left eye.', ['Pull up the field from last year.'], 'Cup to disc 0.8 left eye.'],
    ['Latest A1c. Start timolol twice a day both eyes. Pressure 18 right eye, 21 left eye.', ['Latest A1c.'], 'Start timolol twice a day both eyes. Pressure 18 right eye, 21 left eye.'], ['Remind me why we stopped Combigan. Corneal ulcer left eye. Any allergies?', ['Remind me why we stopped Combigan.', 'Any allergies?'], 'Corneal ulcer left eye.'],
    ['Epiretinal membrane left eye. When was the last injection?', ['When was the last injection?'], 'Epiretinal membrane left eye.'], ['Pressure 18 right eye. Corneal abrasion left eye. When was the last laser?', ['When was the last laser?'], 'Pressure 18 right eye. Corneal abrasion left eye.'], ['She had a laser in March. When was that? Lens clear.', ['She had a laser in March. When was that?'], 'Lens clear.'],
    ...['Has a corneal ulcer.', 'Open angle glaucoma.', 'Had cataract surgery.', 'Is injected.', 'Did not dilate.', 'Latest edema is worse.', 'Previous trabeculectomy.'].map((f) => ['Last pressure? Left eye. ' + f, ['Last pressure?'], 'Left eye. ' + f]), ['Last pressure? Left eye. Any new floaters? Retinal tear.', ['Last pressure?', 'Any new floaters?'], 'Left eye. Retinal tear.'],
    ...['Eye.', 'Right eye.', 'Bedtime.', 'Daily.', 'Timolol.', '18.'].map((f) => [f + ' Last pressure left eye?', ['Last pressure left eye?'], f]), ['Left eye. Last pressure?', ['Last pressure?'], 'Left eye.'],
    ...['PCIOL centered left eye.', '2+ NS left eye.', 'no RAPD.', 'PVD left eye.', 'blepharitis.', 'dry eye both eyes.', 'pupils round and reactive.', 'Eylea injection left eye today.', '18.', 'she has pain.', 'follow up in one week.'].map((f) => ['Last pressure right eye, ' + f, ['Last pressure right eye'], f]), ['Last pressure right eye; lens clear.', ['Last pressure right eye'], 'lens clear.'],
    ...['Vision 20/40 right eye.', 'dry eye syndrome both eyes.', 'he says the drops burn.', 'no new floaters.'].map((f) => ['Why was timolol stopped, ' + f, ['Why was timolol stopped'], f]), ['What was the pressure, left eye.', ['What was the pressure, left eye.'], ''], ['What was the pressure in March, the left eye.', ['What was the pressure in March, the left eye.'], ''], ['Why was timolol stopped, corneal ulcer left eye.', ['Why was timolol stopped'], 'corneal ulcer left eye.'], ['Why was timolol stopped, left eye, corneal ulcer.', ['Why was timolol stopped'], 'left eye, corneal ulcer.'], ['Highest pressure left eye, PCIOL centered left eye. Chalazion left upper lid.', ['Highest pressure left eye'], 'PCIOL centered left eye. Chalazion left upper lid.'],
    ['Last pressure right eye? Stop. Timolol both eyes.', ['Last pressure right eye?'], 'Stop. Timolol both eyes.'], ['Last pressure right eye? Never mind.', ['Last pressure right eye? Never mind.'], ''], ['Last pressure right eye. Sorry. Left eye.', ['Last pressure right eye. Sorry. Left eye.'], ''], ['Wait. Last pressure left eye?', ['Wait. Last pressure left eye?'], ''], ['Hold on. When was the last injection?', ['Hold on. When was the last injection?'], ''], ['No. Last pressure left eye?', ['Last pressure left eye?'], 'No.'], ['Last vision, with glasses.', ['Last vision, with glasses.'], ''],
    ['Why was timolol b.i.d. stopped?', ['Why was timolol b.i.d. stopped?'], ''], ["What did St. Mary's say about the retina?", ["What did St. Mary's say about the retina?"], ''], ['What was the pressure approx. a year ago?', ['What was the pressure approx. a year ago?'], ''], ['What did Dr. Kim say? Lens clear O.D. Cornea clear.', ['What did Dr. Kim say?'], 'Lens clear O.D. Cornea clear.'], ['Corneal ulcer left eye.', [], 'Corneal ulcer left eye.']]) { const r = heard(t, true); eq([r.asks.map((q) => q.words), r.rest], [asks, rest], 'one sentence is the question: ' + t); }
  // speech without words: its mark stays in the text wherever it stands, unless it stands within the words of the question
  { const g = gap(0); for (const [t, rest] of [[`Last pressure right eye? Lens clear left eye. ${g} Any allergies? Macula flat left eye.`, `Lens clear left eye. ${g} Macula flat left eye.`], [`Last pressure right eye? ${g} Thank you.`, g], [`Last pressure right eye? Um. Lens clear. ${g} Thank you. Macula flat.`, `Lens clear. ${g} Macula flat.`], [`Last pressure right eye? Dr. Kim saw drusen. ${g} Macula flat.`, `Dr. Kim saw drusen. ${g} Macula flat.`],
      [`${g} Last pressure right eye?`, g], [`Last pressure ${g} right eye?`, ''], [`Last pressure right eye? Lens ${g} clear.`, `Lens ${g} clear.`], [`Last pressure right eye, lens ${g} clear.`, `lens ${g} clear.`], [`Last pressure right eye? ${g}`, g], [g, g]]) eq(heard(t, true).rest, rest, 'speech without words: ' + t.replace(g, '[?]')); }
  for (const [b, t, want] of [['Last pressure right eye?', 'Sorry, left eye.', 'pressure OS'], ['Last pressure right eye?', 'Left eye.', 'pressure null'], ['Last pressure?', 'Sorry, left eye.', 'pressure OS'], ['Last pressure right eye?', 'And last vision left eye.', 'vision OS'], ['Last pressure right eye.', 'Sorry, last vision.', 'vision null'], ['Last pressure right eye?', 'And left eye.', 'pressure null'],
    ['What was the pressure before the', 'laser.', 'free What was the pressure before the laser.'], ['What was the pressure?', 'before the laser?', 'free What was the pressure before the laser?'], ['Last pressure right eye?', 'Medications.', ''], ['Last pressure right eye?', 'Assessment.', ''], ['What was the pressure before the', 'Lens clear.', '']]) { const q = joined(b, t); eq(q ? `${q.what} ${q.what === 'free' ? q.words : q.eye}` : '', want, `asked together: ${b} ... ${t}`); }
  for (const [t, want] of [['before the laser?', true], ['Sorry, left eye.', true], ['Left eye.', true], ['of the left eye?', true], ['Cornea clear.', false], ['Left eye, corneal ulcer.', false], ['Sorry, trace cell.', false], ['', false]]) eq(!!joined('What was the pressure?', t), want, 'the rest of a question: ' + t);
  // no word is ever lost: what was asked and what is left are the whole
  const S = ['Last pressure right eye?', 'Why was timolol stopped?', 'Cornea clear.', 'Last vision.', 'Left eye.', 'Macula flat both eyes.', 'When was the last laser?', '18 today.', 'Show the last exam.'];
  for (let k = 0; k < 2000; k++) { const t = Array.from({ length: 1 + (k % 4) }, (_, i) => S[(k * 7 + i * i * 5 + (k >> 3) * (i + 1)) % S.length]).join(' '); for (const live of [true, false]) { const { asks, rest } = heard(t, live); const every = (x) => x.toLowerCase().match(/[a-z0-9]+/g).sort().join(' '); eq(every([...asks.map((q) => q.words), rest].join(' ')), every(t), 'nothing lost of: ' + t); if (live && rest) { let at = 0; eq(rest.split(/(?<=[.?]) /).every((x) => { at = t.indexOf(x, at); return at++ >= 0; }), true, 'and in the order it was said: ' + t); } } }
  const lv = (...parts) => parts.flatMap(([secs, x]) => Array(Math.round(secs * 50)).fill(x)), Q = 0.001, V = 0.1, L = 0.01;
  for (const [p, want, why] of [[[[3, Q]], false, 'nobody has spoken yet'], [[[7.1, Q]], true, 'nobody speaks'], [[[1, Q], [1.5, V], [0.5, Q]], false, 'a breath'], [[[1, Q], [1.5, V], [0.95, Q]], false, 'thinking'], [[[1, Q], [1.5, V], [1.25, Q]], true, 'asked'], [[[1, Q], [0.4, V], [1, Q]], false, 'one word, and thinking'],
    [[[1, Q], [0.4, V], [1.85, Q]], true, 'one word was the question'], [[[1, Q], [0.4, V], [1, Q], [1, V], [0.3, Q]], false, 'and goes on'], [[[1, Q], [1.5, V], [0.5, Q], [0.02, V], [0.75, Q]], true, 'a click is no voice'], [[[25.1, V]], true, 'it never gets quiet']]) eq(ended(lv(...p), L), want, 'is the question over: ' + why); }
// ---- small questions about the person (backend/app/who.py), and two scans side by side
for (const q of ['How old is she?', 'When was she first seen?', 'Who saw her last?', 'Who is her primary care doctor?', 'Who referred her?', 'Does she need an interpreter?', 'What insurance does she have?', 'Is she a new patient?']) {
  const said = `Lens clear both eyes. Chart, ${q[0].toLowerCase()}${q.slice(1)}`, f = freely(said); eq([!!f, f && without(said, [f])], [true, 'Lens clear both eyes.'], `asked in the dictation: ${q}`);
  eq(((x) => [x.asks.map((a) => a.what), x.rest])(heard(q, true)), [['free'], ''], `asked by a press: ${q}`); }
for (const s of ['Chart, who saw her last OCT?', 'Chart, who referred her to retina?', 'Chart, who is her surgeon.', 'Chart, who saw her last.', 'Chart, who saw her last left eye?', 'Chart, who referred her, left eye?']) eq(freely(s), null, `it stays in the text: ${s}`);
for (const [q, what, eye] of [['Compare the last two OCTs of the right eye.', 'oct', 'OD'], ['Compare her OCTs', 'oct', null], ['Compare the OCTs, left eye.', 'oct', 'OS'], ['Compare the OCTs right eye', 'oct', 'OD'], ['Compare the visual fields, both eyes.', 'field', 'OU'], ['What did we inject last time, left eye.', 'injection', 'OS'], ['What was injected last time in the right eye?', 'injection', 'OD'], ['Compare the visual fields in the left eye', 'field', 'OS'], ['What was injected last time?', 'injection', null], ['What did we inject at the last visit?', 'injection', null]]) eq(heard(q, true).asks.map((x) => [x.what, x.eye]), [[what, eye]], q), eq(heard(q, true).rest, '', `nothing of it in the note: ${q}`);
// ---- "what changed since the last visit?", "summarize the last three visits" (backend/tests/since_wordings.json)
{ const W = JSON.parse(readFileSync(new URL('../../backend/tests/since_wordings.json', import.meta.url))), N = /^summarize the last (two|three|four|five) visits$/;
  for (const q of W.last) for (const live of [true, false]) eq(heard(q, live).asks.map((x) => x.ask), ['what changed since the last visit'], `asked by a press: ${q}`);
  for (const q of W.visits) eq(heard(q, false).asks.map((x) => N.test(x.ask)), [true], `asked by a press: ${q}`);
  for (const q of W.taken) { const [f] = questions(q); eq([f?.what, f?.ask === 'what changed since the last visit' || N.test(f?.ask ?? ''), f && q.slice(0, f.start).trim()], ['free', true, q.startsWith('Lens') ? 'Lens clear both eyes.' : ''], `taken out of the dictation: ${q}`); }
  for (const q of W.dictated) eq([questions(q).filter((x) => x.what === 'free').length, freely(q)?.ask], [0, undefined], `stays in the text: ${q}`);
  // a finding behind the comma is dictated, also behind a question without a word that asks
  for (const [q, rest] of [['Everything about the right eye, macula flat.', 'macula flat.'], ['Changes since the injection, less fluid.', 'less fluid.'], ['Any changes since the laser, cornea clear.', 'cornea clear.'], ['Everything about the right eye, and the left?', ''], ['Changes since the last visit, right eye?', '']]) eq(((x) => [x.asks.length, x.rest])(heard(q, true)), [1, rest], `press while dictating: ${q}`);
  eq(joined("What's new since the last visit?", 'Sorry, since the laser.')?.words, "What's new since the laser.", 'another day behind "sorry" is offered as the question'); eq(joined('Why was timolol stopped?', 'Sorry, since yesterday more pain.'), null, 'and no complaint is');
  for (const q of ['What changed since December 5, 2025 in the left eye.', 'Any changes since March 10, 2025, in the right eye.', 'What happened between January 3, 2025 and March 4, 2026 in the left eye.']) eq(((x) => [x.asks.map((a) => a.words), x.rest])(heard(q, true)), [[q], ''], `the comma of a date ends nothing: ${q}`);
  eq(heard('What changed since March 10, 2025, cornea clear left eye.', true).rest, 'cornea clear left eye.', 'the next one does');
  for (const [a, b] of [["What's new since the last visit?", 'Sorry, since the laser 20/40 right eye.'], ['Pressure before the laser?', 'Sorry, after.']]) eq(joined(a, b), null, `no question is offered: ${b}`);
  eq(joined('What changed between the last two visits?', 'Sorry, since the laser.')?.words, 'What changed since the laser.', 'another day instead of "between"'); }
{ const f = (q) => { const x = questions(`Chart, ${q}`)[0]; return x ? [x.what, x.eye, !!x.patient] : null; };
  for (const [q, w] of [['show the patient the pressure.', ['pressures', null, true]], ['show her the pressure history, right eye.', ['pressures', 'OD', true]], ['please show the patient her vision.', ['visions', null, true]], ['show him his last OCT, left eye.', ['oct', 'OS', true]], ['show the patient the photos.', ['photo', null, true]], ['show the patient the visual fields.', ['field', null, true]], ['show the patient.', ['patient', null, false]], ['show this to the patient.', ['patient', null, false]], ['can you show the patient the vision?', ['visions', null, true]], ['show the OCT to the patient.', ['oct', null, true]], ['show this patient the OCT, right eye.', ['oct', 'OD', true]], ['back to the chart.', ['close', null, false]], ['close the page.', ['close', null, false]],
    ['show her pressure.', ['pressure', null, false]], ["show the patient's pressure.", ['pressure', null, false]], ['show the last OCT.', ['oct', null, false]]]) eq(f(q), w, `for the patient: ${q}`);
  // notes, lists and allergies are not turned to the patient, and an instruction is dictated
  for (const q of ['show the patient the allergies.', 'show the patient the last visit.', 'show the patient how to use the drops.', 'show her the drop technique.', 'show the patient the medications.', 'show the patient the exit.', 'showed the patient the OCT.', 'show the drops to the patient.', 'go back to latanoprost.', 'show the pressure to the technician.']) eq(f(q), null, `not for the patient: ${q}`);
  eq(heard('Show the patient the pressure.', false).asks.map((a) => [a.what, !!a.patient]), [['pressures', true]], 'by press, too'); eq(heard('Show the patient the OCT of the right eye', true).asks.map((a) => [a.what, a.eye, !!a.patient]), [['oct', 'OD', true]], 'and with an eye'); }

// ---- "catch me up", "what is still open?": the same wordings the server knows (backend/tests/story_wordings.json)
{ const W = JSON.parse(readFileSync(new URL('../../backend/tests/story_wordings.json', import.meta.url)));
  for (const q of [...W.story, ...W.open]) for (const live of [true, false]) {
    eq(((x) => [x.asks.map((a) => a.what), x.rest])(heard(q, live)), [['free'], ''], `one question by press: ${q}`);
    if (live) eq(((x) => [x.asks.map((a) => a.what), x.rest])(heard(`${q.replace(/[^?.]$/, '$&.')} Cornea clear left eye.`, live)), [['free'], 'Cornea clear left eye.'], `and a finding behind it: ${q}`); }
  for (const q of W.taken) { const f = questions(q); eq([f.length, f[0]?.what, without(q, f)], [1, 'free', q.startsWith('Lens') ? 'Lens clear both eyes.' : ''], `taken out of the dictation: ${q}`); }
  // however it was said, the server gets the one wording that it surely knows, and the page shows what was said
  for (const [q, ask] of [['Catch me up. Thank you.', 'catch me up'], ['Um, catch me up', 'catch me up'], ['Wait, catch me up', 'catch me up'], ["I'd like to see the summary", 'catch me up'], ['Catch me up. Left eye.', 'catch me up'], ['Any open items?', 'what is still open'], ['Actually, what is still open?', 'what is still open'], ['What is pending for the patient?', 'what is still open'], ['Last pressure?', undefined]]) for (const live of [true, false]) eq(heard(q, live).asks.map((x) => x.ask), [ask], `asked as: ${q}`);
  for (const q of [...W.story, ...W.open]) eq(!!heard(q, true).asks[0].ask, true, `a wording the server knows: ${q}`);
  for (const q of ['Chart catch me up.', 'Hey chart catch me up.', 'Chart, please catch me up quickly.', 'Chart - catch me up.', 'Chart? Catch me up.', 'Chart, fill me in quickly.', 'Chart, summarize her history.', 'Chart, anything open.', 'Chart, is anything outstanding, no.', 'Chart what is pending.']) eq([questions(q).length, !!unclear(q)], [0, true], `it stays in the text, and the page says so: ${q}`);
  eq(allPassed('Chart, catch me up. Lens clear. Chart, last pressure? Cornea clear. Chart, what is still open?').map((x) => x.words), ['Chart, catch me up.', 'Chart, last pressure?'], 'every question that was passed over is named');
  for (const [q, first] of [['Chart, last pressure? Chart, why did she stop timolol?', 'Chart, last pressure?'], ['Chart, catch me up. Chart, why did she stop timolol?', 'Chart, catch me up.']]) eq([freely(q)?.words, passed(q)?.words], ['Chart, why did she stop timolol?', first], `the first question is not forgotten: ${q}`);
  for (const q of W.dictated) eq([questions(q).filter((x) => x.what === 'free').length, freely(q)], [0, null], `stays in the text: ${q}`); }
// ---- everyday questions: about a kind of entry (the server's own wordings, backend/tests/kinds_wordings.json), about today, and those the page has an answer for
{ const { none, ...K } = JSON.parse(readFileSync(new URL('../../backend/tests/kinds_wordings.json', import.meta.url))); const own = [];
  for (const q of Object.values(K).flat()) { eq(heard(q, false).asks.length, 1, `one question: ${q}`); if (!/\?$/.test(q)) continue;
    const x = heard(q, true), y = heard(`${q} Cornea clear left eye.`, true); if (x.asks[0]?.what !== 'free') own.push(q);
    eq([x.asks.length, x.rest], [1, ''], `one question by press while dictating: ${q}`); eq([y.asks.length, y.rest], [1, 'Cornea clear left eye.'], `and a finding behind it: ${q}`); }
  eq(own, ['Does she have an OCT?', 'Did she have an OCT last time?', 'Has she had a macular OCT?', 'Any visual fields?', 'When was her last visual field?'], 'the page opens the scan itself for these, the server answers all others');
  for (const q of ['Why did she come in last time?', 'What brought her in last time?', 'What did the technician find last time?', 'Is she dilated last time?', 'Chief complaint', 'Reason for visit', 'Workup']) eq(heard(q, false).asks.some((a) => a.what === 'today'), false, `not about today, or a heading: ${q}`);
  const f = (q) => heard(q, false).asks.map((a) => [a.what, a.ask ?? null, a.eye])[0];
  for (const q of ['What did her last exam show?', 'What did the exam show?', 'Last exam findings?', 'What were the last exam findings?', 'What did I find on the last exam?']) eq(f(q)?.[0], 'exam', 'opens the last exam: ' + q);
  for (const [q, w] of [['Compare today with last time', 'what changed since the last visit'], ['Compare to last visit', 'what changed since the last visit'], ['How does today compare to the last visit?', 'what changed since the last visit']]) eq(heard(q, false).asks[0]?.ask, w, 'compared with last time: ' + q);
  for (const [q, w] of [['How thick are her corneas?', 'thickness'], ['How thick is the cornea in the right eye?', 'thickness'], ['What did she react to?', 'allergies']]) eq(heard(q, false).asks[0]?.what, w, w + ': ' + q);
  for (const q of ['Any unread scans?', 'Are there unread reports?', 'Anything to read?', 'Any new results?', 'Do I have anything to sign?']) eq(f(q), ['free', 'what is still open', null], 'what waits: ' + q);
  for (const q of ['Give me the short version', 'What should I check today?', 'What should I check?']) eq(f(q), ['free', 'catch me up', null], 'the whole record on one page: ' + q);
  for (const [q, e, w] of [['Is there an APD in the right eye?', 'OS', 'Is there an APD in the left eye?'], ['macula OD?', 'OS', 'macula OS?'], ['How is the macula in the left eye', 'OD', 'How is the macula in the right eye'], ['Which pressure drops are left?', 'OS', null], ['Any refills left?', 'OD', null],
    ['Which is worse, right eye or left eye?', 'OS', null], ['Was the right eye worse than the other?', 'OS', null], ['Why was timolol stopped?', 'OS', null], ['Did she have laser in both eyes or the right eye?', 'OS', null]]) eq(otherEye(q, e), w, 'the other eye: ' + q);
  for (const [q, e] of [['Is the right eye worse than the left?', 'OS'], ['Was latanoprost od or bid?', 'OS'], ['What did the referring OD say?', 'OS']]) eq(otherEye(q, e), null, 'no other eye: ' + q);
  for (const [t, e] of [['And the left eye?', 'OS'], ['And in the right eye?', 'OD'], ['And the left?', 'OS'], ['Left eye?', 'OS'], ['And the left eye.', 'OS']]) for (const live of [true, false]) { const h = heard(t, live); eq([h.asks[0]?.what, h.asks[0]?.eye, h.rest], ['same', e, ''], 'the same for the other eye: ' + t); }
  eq([heard('And the left eye? Cornea clear.', true).asks[0].what, heard('And the left eye? Cornea clear.', true).rest], ['same', 'Cornea clear.'], 'a finding behind it stays in the text');
  eq(heard('And the left eye. Cornea clear.', true).rest, 'And the left eye. Cornea clear.', 'without a question mark the eye may belong to the finding');
  for (const t of ['Biopsy taken. Results waiting. Last pressure?', 'Lens clear. New images. Was the pressure ever above 30?', 'Outside retina visit. New report. Last vision?']) eq(heard(t, true).rest, t.split('. ').slice(0, 2).join('. ') + '.', 'dictated: ' + t);
  for (const [q, w] of [['Why is she here today?', ['today', null, null]], ['What brings him in?', ['today', null, null]], ['What is the reason for the visit?', ['today', null, null]], ['Her chief complaint?', ['today', null, null]], ['What did the technician write?', ['today', null, null]], ["The tech's notes", ['today', null, null]], ['Is she dilated?', ['today', null, null]], ['Has he been dilated yet?', ['today', null, null]],
    ['Is anything missing in my note?', ['missing', null, null]], ['Is my note complete?', ['missing', null, null]], ['What did the last OCT show?', ['oct', null, null]], ['What did the visual field show last time?', ['field', null, null]], ['Is the pressure at target?', ['pressures', null, null]], ['How is her pressure doing?', ['pressures', null, null]], ['Is the vision worse?', ['visions', null, null]], ['Has her vision dropped?', ['visions', null, null]],
    ['Is she getting worse?', ['free', 'catch me up', null]], ['Is it stable?', ['free', 'catch me up', null]], ['Which eye is worse?', ['free', 'catch me up', null]], ['What should I watch for?', ['free', 'catch me up', null]], ['What should I do next?', ['free', 'what is still open', null]],
    ['Compare both eyes', ['free', 'catch me up', null]], ['Is the left eye worse than the right?', ['free', 'catch me up', null]], ['What is the difference between the eyes?', ['free', 'catch me up', null]], ['What is the highest it has been?', ['highest', null, null]],
    ['Which eye do we inject today?', ['before', null, null]], ['Is she due for a shot today?', ['before', null, null]],
    ['Did the injection help?', ['free', 'what changed since the last injection', null]], ['Did the first injection work?', ['free', 'what changed since the first injection', null]], ['How did she respond to the laser?', ['free', 'what changed since the last laser', null]],
    ['How did the right eye respond to the injection?', ['free', 'what changed since the last injection in the right eye', null]], ['Did the injection in the left eye help?', ['free', 'what changed since the last injection in the left eye', null]], ['How did the cataract surgery go?', ['free', 'what changed since the cataract surgery', null]],
    ['Which eye are we doing today?', ['free', null, null]]]) eq(f(q), w, `everyday: ${q}`);
  // while somebody dictates only whole questions leave the text
  for (const q of ['Chart, why is she here today?', 'Chart, is she dilated?', 'Chart, what brings her in?']) eq([questions(q).map((x) => x.what), without(q, questions(q))], [['today'], ''], q);
  for (const q of ['Chart. Reason for visit: blurry vision.', 'Chart. She is dilated today.', 'Chart, dilated today.', 'Chart. Chief complaint, red eye.', 'Chart, technician notes reviewed.', 'Chart, stable.', 'Chart. Is stable on drops.', 'Chart, dilated exam both eyes.', 'Chart. Why did she come in last time.']) eq([questions(q).length, freely(q)], [0, null], `stays in the text: ${q}`);
  const enc = { date_of_service: '2026-12-25', chief_complaint: 'floaters', findings: { iop_od: '16', va_cc_od: '20/25', va_cc_os: '20/40 -1' }, context: { mixed_up: true } }, a = answer({ what: 'today', eye: null }, enc, { assessment: false, plan: false, back: false }, (d) => d);
  eq([a.say, a.lines], [['look'], ['Reason for this visit: floaters', 'Vision with correction: right eye 20/25, left eye 20/40 -1', 'Pressure: right eye 16, left eye not written', 'Dilating drops: none written down']], 'today, word for word, never aloud');
  eq(answer({ what: 'today', eye: null }, { date_of_service: '2026-12-25', findings: null }, {}, (d) => d).lines, ['Reason for this visit: none written down', 'No measurement is written down yet.', 'Dilating drops: none written down'], 'nothing written yet'); }
// ---- one microphone: a question without "chart" in the middle of the dictation
for (const q of ["What was her last pressure?", "What was the last pressure in the right eye?", "What was his last vision?", "When was her last injection?", "When was the last injection in the left eye?", "What is her highest pressure?", "What was the highest pressure ever?", "What is her target pressure?", "What's the target pressure?", "What's her last pressure, left eye?", "Show me the last OCT.", "Show me the last visual field, right eye.", "Pull up the last OCT.", "Show me the pressure history.", "When did she stop timolol?", "Why did we stop timolol?", "Why was timolol stopped?", "Why was the timolol stopped in the right eye?", "Who saw her last?", "Has she ever had a laser?", "Has she ever been on Diamox?", "Did we ever do an SLT?", "How many injections has she had?", "How many injections has he had in the left eye?", "When was she last here?", "When was her last visual field?", "What changed since the last visit?", "What was the pressure before the laser?", "Was the pressure ever above 30?", "Did she ever have a retinal tear?", "When was cataract surgery done?", "When did she have cataract surgery?", "What did we do last time?", "What did I plan last time?", "When was the first visit?", "And what was the last vision?", "Okay, what was her last pressure?", "When is her next appointment?", "What was the corneal thickness?", "Does she have diabetes on file?", "Do we have a prior OCT?", "Is there a previous visual field?", "What is her pressure history?"]) {
  const t = `Lens clear both eyes. ${q}`, a = asksIn(t); eq([a.length, a[0]?.words, without(t, a)], [1, q, 'Lens clear both eyes.'], 'just asked: ' + q); eq(endsAsking(t), true, 'answered at the pause: ' + q);
  eq(asksIn(`${t} Cornea clear.`), [], 'words follow, so all of it stays: ' + q); eq(asksIn(`Lens clear both eyes, ${q[0].toLowerCase()}${q.slice(1)}`), [], 'no sentence of its own: ' + q);
}
for (const q of ["Is there any pain?", "Does she take her drops?", "Any flashes or floaters?", "How long has this been going on?", "When did it start?", "When did the pain start?", "Did you ever have eye surgery?", "Has she been using the drops?", "When did you last see an eye doctor?", "Is it worse than last time?", "Is that better than the last one?", "What is worse, first or second?", "Which is better, one or two?", "Better one or two?", "Was the first one better?", "Is the first lens clearer?", "How many fingers do you see?", "Can she see the first line?", "Did she ever hurt the eye?", "Has she ever had pain?", "When did she first notice it?", "What was the last line she could read?", "Last pressure right eye?", "Pressure right eye 18?", "Has cataract, right eye?", "Previous laser both eyes?", "Target pressure below 18?", "Is the last line blurry?", "Can she read the first line?"]) for (const t of [q, `Lens clear both eyes. ${q}`]) eq([asksIn(t), endsAsking(t)], [[], false], 'asked of the patient, or dictated: ' + t);
// a reviewer's list, asked of the patient, the family or the technician. Those that could be meant either way (surgery, laser, a missed visit, why a drop was stopped) are answered from the record, and the reply rule below puts them back
for (const q of ["When was the last time she used her drops?", "When did he last eat?", "When did she last see the retina specialist?", "When was the last time he put his drops in?", "When did she fall?", "When did the redness start?", "When did it start?", "When was she diagnosed with diabetes?", "When was his stroke?", "Was that before the surgery?", "Was it worse after the injection?", "Did she have any trouble after the last injection?", "Was she okay after the last injection?", "How was she after the last injection?", "How did she do after the surgery?", "How did he do after the last shot?", "Has she ever had shingles?", "Has she ever smoked?", "Has he ever had a stroke?", "Has she ever worn contacts?", "Did he ever wear a patch as a child?", "Is she still on her blood thinner?", "Does he ever forget his drops?", "Does she ever miss a dose?", "Did she take the drops since the last visit?", "Did she sleep after the surgery?", "Has she been better since the last visit?", "Has the vision changed since the last visit?", "Has the vision been stable since the last visit?", "Has anything changed since the last visit?", "What happened after the injection?", "What happened after the surgery?", "What did they tell her at the last visit?", "What did the other doctor say at the last visit?", "When was his last A1c?", "What was her last A1c?", "What was his last blood sugar?", "What was her last hemoglobin A1c?", "Was the last A1c under seven?", "When was her last physical?", "When was her last period?", "When did she last eat?", "When is her next appointment with the rheumatologist?", "Is the next appointment okay in the morning?", "Was she seen in the emergency room after the fall?", "Who was the last doctor she saw?", "Which eye was first?", "Which eye did they do first?", "Which eye was done last?", "Was the right eye first?", "Was the left eye done first?", "What was the first thing she noticed?", "Was the light better before the drops?", "Is it clearer before the drops?", "Is that first one clearer?", "Is the first one better?", "Is the first or second better?", "Which is better, the first or the second?", "Was the first better?", "Is the last line clear?", "Are the last letters clear?", "What are the last two?", "What is the last one she can see?", "Is the first letter an E?", "Did the vision get worse after the last shot?", "Did the vision come back after the injection?", "Did we dilate her after the pressure check?", "Did we check the pressure before the drops?", "Did we do the pressure before the drops?", "Have we done the pressure after the drops?", "Have we numbed her?", "Have we consented her for the injection?", "Did we give her the last sample?", "Did we send the prescription?", "Did we get the consent?", "Did we give him the drops?", "Have we got the last OCT?", "Why did she come in today?", "Why was she crying?", "Why did he stop driving?", "Why did they send her here?", "When did she stop taking them?", "When did he start the new insulin?", "When was the last dose?", "When did she last take the prednisone?", "When was the last drop?", "When was the accident?", "When did the flashes begin?", "When did the double vision begin?", "When was the baby born?", "When were they last at the eye doctor?", "How long after the surgery did it start?", "Is she sleeping better since the surgery?", "Is he seeing better since the surgery?", "Is she comfortable after the injection?", "Is the vision better after the laser?", "Is the vision back to normal after the surgery?", "Is the vision worse since the last injection?", "What was the vision like before the surgery?", "What was the vision before the accident?", "What was the vision like before the accident?", "Has the pressure been high ever since the steroid?", "Has she had floaters since the injection?", "Has he had headaches since the last visit?", "Does the vision get better after the drops?", "Did the doctor give her drops after the surgery?", "Who drove her home after the last injection?", "Who gives him the drops after the surgery?", "Who was with her at the last visit?", "Was her daughter at the last visit?", "Was the last visit okay?", "How was the last visit?", "How was the last injection?", "How are the drops since the last visit?", "Did the last injection help?", "Did the last injection sting?", "Did the first eye heal well?", "Did her first husband have glaucoma?", "Was the first eye easier?", "What was the target?", "What is the goal?", "What is her goal?", "What is the goal today?", "What is his highest level of education?", "Is the target visible?", "Is the target in focus?", "Can she see the target?", "Was the target moving?", "Is she following the target?", "Is the thickness normal?", "Is the last pressure done?", "Okay, was the last one worse?", "And when was the last time?", "So when was the last one?", "So how was she after the last one?", "Tell him the last pressure was fine?", "Tell her the next appointment is in May?", "Tell the family the first drop stings?", "Tell her the last visit was good.", "Show me the last line.", "Show me the first page of the form.", "Bring up the last chair.", "Pull up the chin rest for the last scan.", "Show me how she did after the surgery.", "Show me the last bottle.", "Pull up the last lid."]) eq(plainly(q), null, 'asked of somebody in the room: ' + q);
for (const t of ['About a month ago.', 'Yes, once.', 'No.', 'I think in March.', 'She said two years ago.', 'Never.', 'Um, yes, left eye.', 'Oh no, never.', 'Because it burned.', 'In 2019.', 'In March.', 'Last week.', 'Two weeks ago.', 'Yesterday.', 'Last Tuesday.', "I don't know.", 'Not that I know of.']) eq(replied(t), true, 'somebody answered: ' + t);
for (const t of ['Cornea clear both eyes.', 'No edema.', 'No APD.', 'No cell or flare.', 'None in the left eye.', 'Not dilated today.', 'Around the disc there is a hemorrhage.', 'About 0.4.', 'Every four weeks.', 'We will start timolol OS.', 'We stopped timolol.', 'Never smoker.', 'Once daily.', 'Twice a day.', 'Since the surgery, better.', 'Left eye.', 'Two weeks postop.', 'In the left eye, trace cell.', 'Pressure is 18.', '']) eq(replied(t), false, 'the dictation goes on: ' + t);
for (const q of ['When did she stop timololol?', 'When did she stop latanaprost?', 'Why was brimonadine stopped?', 'When did she stop Timilaw?', 'When did she stop Timilong?']) eq(plainly(q)?.what, 'free', 'a misheard drug is still a question: ' + q); for (const q of ['When did she stop timing them?', 'When did she stop Timothy?', 'When did she start brimming?', 'When did she stop tobacco?', 'When did she start travelling?', 'When did she stop traveling?', 'When did she start trampoline?', 'When did she stop smoking?', 'When did she start driving?', 'When did she stop working?', 'When did she stop breastfeeding?', 'When did she start coughing?']) eq(plainly(q), null, 'no drug: ' + q);
for (const [q, r] of [['What about the left eye?', 'OS'], ['And how about the right eye?', 'OD']]) eq(other(q)?.eye, r, q); for (const q of ['And the left eye?', 'What about the left eye, any pain?', 'Left eye.']) eq(other(q), null, 'may be a heading: ' + q);
eq(asksIn('Cornea clear. What was her last pressure? When was her last injection?').map((q) => q.words), ['What was her last pressure?', 'When was her last injection?'], 'two in one breath'); eq(plainPassed('Lens clear. What was her last pressure? Cornea clear.').map((q) => q.words), ['What was her last pressure?'], 'the page says that it was not answered');
eq([asksIn('Catch me up.')[0]?.ask, asksIn('What was her last pressure.')[0]?.what, asksIn('Can you pull up the last OCT?')[0]?.what], ['catch me up', 'pressure', 'oct'], 'said without a question mark, or politely');
{ // every dictation the reviewers wrote for the backend: a question is taken out only where one stands
  const dir = new URL('../../backend/tests/', import.meta.url), strs = [], walk = (x) => { if (typeof x === 'string') strs.push(x); else if (x && typeof x === 'object') Object.values(x).forEach(walk); };
  for (const f of readdirSync(dir)) if (f.endsWith('.json') && !/look_up_names|_wordings|hours/.test(f)) walk(JSON.parse(readFileSync(new URL(f, dir))));
  const hit = new Set(); for (const s of strs) for (const t of [s, ...s.split(/(?<=[.?!])\s+/)]) { const r = plainly(t); if (r) hit.add(r.words); }
  eq([strs.length > 40000, [...hit].filter((x) => !/\?$/.test(x))], [true, []], 'no statement of a dictation is a question'); eq(hit.size <= 2, true, 'and hardly any question in them: ' + [...hit].join(' | ')); }
eq(shortClips(['OD', 'injection', 'd:2026-11-07'], '2026-12-26'), ['OD', 'injection', ...dateClips('2026-11-07', '2026-12-26')], 'the short answer aloud: its day as clips'); eq(shortClips(['OD', 'laser', 'd:1987-11-07'], '2026-12-26'), null, 'a year the voice has no clip for: nothing of it is said');
console.log(bad ? `${bad} of ${n} FAILED` : `ok: ${n} checks of the assistant's questions, answers and voice`); process.exit(bad ? 1 : 0);
